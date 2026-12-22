import sqlite3
import json
from datetime import datetime, timezone
from contextlib import contextmanager
from pathlib import Path

def utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")

class Store:
    def __init__(self,path):
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connection() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS snapshots(
              id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL,
              counts TEXT NOT NULL, rows TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS audit(
              id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL,
              reference TEXT, event TEXT NOT NULL, detail TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS recoveries(
              id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL,
              reference TEXT NOT NULL, status TEXT NOT NULL,
              attempts INTEGER NOT NULL, detail TEXT NOT NULL
            );
            """)

    @contextmanager
    def connection(self):
        db=sqlite3.connect(str(self.path),timeout=10)
        db.row_factory=sqlite3.Row
        try:
            db.execute("PRAGMA busy_timeout=10000")
            db.execute("PRAGMA journal_mode=WAL")
            with db:
                yield db
        finally:
            db.close()

    def log(self,event,reference=None,detail=None):
        with self.connection() as db:
            db.execute("INSERT INTO audit(created_at,reference,event,detail) VALUES(?,?,?,?)",
                (utc(),reference,event,json.dumps(detail or {},ensure_ascii=False,sort_keys=True)))

    def snapshot(self, rows, counts):
        created=utc()
        with self.connection() as db:
            cur=db.execute("INSERT INTO snapshots(created_at,counts,rows) VALUES(?,?,?)",
                (created,json.dumps(counts,sort_keys=True),json.dumps(rows,ensure_ascii=False,sort_keys=True)))
            sid=cur.lastrowid
            db.execute("INSERT INTO audit(created_at,reference,event,detail) VALUES(?,?,?,?)",
                (created,None,"SCAN_COMPLETE",json.dumps({"snapshot_id":sid,"counts":counts},sort_keys=True)))
        return {"id":sid,"created_at":created,"rows":rows,"counts":counts}

    def latest(self):
        with self.connection() as db:
            row=db.execute("SELECT * FROM snapshots ORDER BY id DESC LIMIT 1").fetchone()
        if not row: return None
        return {"id":row["id"],"created_at":row["created_at"],"counts":json.loads(row["counts"]),"rows":json.loads(row["rows"])}

    def audit(self,limit=200):
        with self.connection() as db:
            rows=db.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?",(min(max(int(limit),1),1000),)).fetchall()
        return [{**dict(x),"detail":json.loads(x["detail"])} for x in rows]

    def recovery(self,reference,status,attempts,detail):
        with self.connection() as db:
            cur=db.execute("INSERT INTO recoveries(created_at,reference,status,attempts,detail) VALUES(?,?,?,?,?)",
                (utc(),reference,status,attempts,json.dumps(detail,ensure_ascii=False,sort_keys=True)))
            rid=cur.lastrowid
            event={"RECOVERED":"RECOVERY_COMPLETE","ALREADY_MATCHED":"RECOVERY_ALREADY_MATCHED",
                   "BLOCKED":"RECOVERY_BLOCKED","FAILED":"RECOVERY_FAILED"}[status]
            db.execute("INSERT INTO audit(created_at,reference,event,detail) VALUES(?,?,?,?)",
                (utc(),reference,event,json.dumps({"recovery_id":rid,"attempts":attempts,**detail},ensure_ascii=False,sort_keys=True)))
        return {"id":rid,"reference":reference,"status":status,"attempts":attempts,"detail":detail}
