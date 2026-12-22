import json
import threading
from reconcilia.store import utc
from reconcilia.model import ValidationError

class RecoveryQueue:
    def __init__(self, store, service, start=True):
        self.store, self.service = store, service
        self.stop = threading.Event()
        self.wake = threading.Event()
        with store.connection() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs(
                id INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT UNIQUE NOT NULL,
                reference TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL, runs INTEGER NOT NULL DEFAULT 0, receipt TEXT)""")
            db.execute("UPDATE jobs SET status='QUEUED',updated_at=? WHERE status='RUNNING'", (utc(),))
        self.thread = threading.Thread(target=self.work, name="recovery-queue", daemon=True)
        if start:
            self.thread.start()

    @staticmethod
    def decode(row):
        result=dict(row)
        result["receipt"]=json.loads(result["receipt"]) if result["receipt"] else None
        return result

    def enqueue(self, reference, request_id):
        with self.store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT * FROM jobs WHERE request_id=?", (request_id,)).fetchone()
            if row and row["reference"]!=reference:
                raise ValidationError("La clave identifica otro trabajo.")
            if row is None:
                cur=db.execute("INSERT INTO jobs(request_id,reference,status,created_at,updated_at) VALUES(?,?,'QUEUED',?,?)",
                               (request_id,reference,utc(),utc()))
                row=db.execute("SELECT * FROM jobs WHERE id=?", (cur.lastrowid,)).fetchone()
        self.wake.set()
        return self.decode(row)

    def list(self):
        with self.store.connection() as db:
            rows=db.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT 100").fetchall()
        return [self.decode(r) for r in rows]

    def claim(self):
        with self.store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT * FROM jobs WHERE status='QUEUED' ORDER BY id LIMIT 1").fetchone()
            if row is None: return None
            db.execute("UPDATE jobs SET status='RUNNING',runs=runs+1,updated_at=? WHERE id=?", (utc(),row["id"]))
        return self.decode(row)

    def work(self):
        while not self.stop.is_set():
            job=self.claim()
            if job is None:
                self.wake.wait(.25)
                self.wake.clear()
                continue
            try:
                with self.service.lock:
                    receipt=self.service.recover(job["reference"])
                    try: self.service.scan()
                    except Exception as exc:
                        self.store.log("JOB_SCAN_PENDING",job["reference"],{"reason":str(exc)})
                status={"RECOVERED":"COMPLETED","ALREADY_MATCHED":"COMPLETED",
                        "FAILED":"FAILED","BLOCKED":"BLOCKED"}[receipt["status"]]
            except Exception as exc:
                status="FAILED"
                receipt={"status":"FAILED","detail":{"reason":str(exc)}}
            with self.store.connection() as db:
                db.execute("UPDATE jobs SET status=?,receipt=?,updated_at=? WHERE id=?",
                           (status,json.dumps(receipt,ensure_ascii=False),utc(),job["id"]))

    def close(self):
        self.stop.set()
        self.wake.set()
        if self.thread.is_alive():
            self.thread.join()
