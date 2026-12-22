import base64
import csv
from datetime import date
import hashlib
import io
import json
import re
from pathlib import Path
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
from reconcilia.model import Order, ValidationError
from reconcilia.store import utc

FIXTURES=Path(__file__).resolve().parents[1]/"examples"/"etl"
FIELDS=list(Order.__dataclass_fields__)+["date","note"]

def feed_rows(version):
    rows=[]
    for i in range(1,5):
        rows.append(dict(record_id=f"A{i}",reference=f"API-{i:03}",customer_ref=f"CLI-{i:03}",
                         amount_minor=100*i,currency="ARS",status="SENT",date="2026-12-14",note="API"))
    if version==2:
        rows.extend([{**rows[0],"amount_minor":999},{**rows[0],"record_id":"A5","reference":"API-005","amount_minor":500}])
    return rows

def encode_cursor(value):
    return base64.urlsafe_b64encode(str(value).encode()).decode().rstrip("=")

def decode_cursor(value):
    if not value: return 0
    try:
        n=int(base64.urlsafe_b64decode(value+"="*(-len(value)%4)).decode())
        if n<0 or n>1000000: raise ValueError()
        return n
    except (ValueError,TypeError) as exc: raise ValidationError("Cursor inválido.") from exc

def start_feed(version):
    records=feed_rows(version)
    failures=set()
    lock=threading.Lock()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def send_json(self,status,body,extra=None):
            raw=json.dumps(body,ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(raw)))
            for k,v in (extra or {}).items(): self.send_header(k,v)
            self.end_headers(); self.wfile.write(raw)
        def do_GET(self):
            if self.headers.get("Host")!=f"127.0.0.1:{self.server.server_port}":
                return self.send_json(403,{"error":"Origen local requerido."})
            path=urllib.parse.urlsplit(self.path)
            if path.path!="/changes": return self.send_json(404,{"error":"Ruta desconocida."})
            query=urllib.parse.parse_qs(path.query)
            try:
                cursor=query.get("cursor",[""])[0]
                offset=decode_cursor(cursor)
                if offset>len(records): raise ValidationError("Cursor fuera de corte.")
            except ValidationError as exc: return self.send_json(400,{"error":str(exc)})
            with lock:
                if offset==0 and offset not in failures:
                    failures.add(offset)
                    return self.send_json(429,{"error":"Límite temporal del laboratorio."},{"Retry-After":"1"})
            end=min(offset+2,len(records))
            return self.send_json(200,{"records":[{"sequence":i+1,"data":records[i]} for i in range(offset,end)],
                "cursor":encode_cursor(end),"has_more":end<len(records),"watermark":len(records)})
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return server,f"http://127.0.0.1:{server.server_port}"

def read_file(path):
    raw=path.read_bytes()
    try: text=raw.decode("utf-8-sig"); encoding="UTF-8"
    except UnicodeDecodeError: text=raw.decode("cp1252",errors="strict"); encoding="WINDOWS-1252"
    reader=csv.DictReader(io.StringIO(text,newline=""))
    if reader.fieldnames!=FIELDS: raise ValidationError("Encabezados ETL incompatibles.")
    return encoding,hashlib.sha256(raw).hexdigest(),list(reader)

def normalize(raw):
    if not isinstance(raw,dict) or set(raw)!=set(FIELDS):
        raise ValidationError("Campos requeridos incompletos.")
    try:
        if not isinstance(raw["date"],str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",raw["date"]): raise ValueError()
        date.fromisoformat(raw["date"])
    except (TypeError,ValueError) as exc: raise ValidationError("Fecha inválida; se requiere AAAA-MM-DD.") from exc
    clean={k:raw[k] for k in Order.__dataclass_fields__}
    if isinstance(clean["amount_minor"],str):
        if not clean["amount_minor"].isdecimal(): raise ValidationError("Importe no entero.")
        clean["amount_minor"]=int(clean["amount_minor"])
    return Order.from_dict(clean)

class Pipeline:
    def __init__(self,crm):
        self.crm=crm
        with crm.connection(True) as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS etl_runs(id INTEGER PRIMARY KEY, started TEXT NOT NULL, ended TEXT,
                watermark INTEGER, status TEXT NOT NULL, rate_limits INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS etl_files(digest TEXT PRIMARY KEY,name TEXT NOT NULL,encoding TEXT NOT NULL,run_id INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS etl_checkpoint(id INTEGER PRIMARY KEY CHECK(id=1), cursor TEXT NOT NULL);
            INSERT OR IGNORE INTO etl_checkpoint VALUES(1,'');
            CREATE TABLE IF NOT EXISTS etl_owned(reference TEXT PRIMARY KEY,record_id TEXT UNIQUE NOT NULL,source TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS etl_events(id INTEGER PRIMARY KEY,run_id INTEGER NOT NULL, source TEXT NOT NULL,
                locator TEXT NOT NULL, raw TEXT NOT NULL, status TEXT NOT NULL, reason TEXT,
                currency TEXT, amount INTEGER, UNIQUE(source,locator));
            """)
    def _event(self,db,run,source,locator,raw,allow_update=False):
        if db.execute("SELECT 1 FROM etl_events WHERE source=? AND locator=?",(source,locator)).fetchone():
            raise ValidationError("Evento repetido fuera del checkpoint.")
        currency=raw.get("currency")
        amount=raw.get("amount_minor")
        if isinstance(amount,str) and amount.isdecimal(): amount=int(amount)
        if type(amount) is not int or not 0<=amount<=10**12: amount=None
        if currency not in ("ARS","USD","EUR","BRL","MXN","CLP","COP","CRC"): currency=None
        reason=None
        try:
            order=normalize(raw)
            owned=db.execute("SELECT * FROM etl_owned WHERE reference=? OR record_id=?",(order.reference,order.record_id)).fetchall()
            current=db.execute("SELECT payload FROM orders WHERE record_id=?",(order.record_id,)).fetchone()
            if owned:
                if not allow_update or len(owned)!=1 or owned[0]["source"]!=source or owned[0]["record_id"]!=order.record_id or owned[0]["reference"]!=order.reference:
                    raise ValidationError("Referencia o identidad duplicada.")
                if not current: raise ValidationError("Identidad administrada sin registro.")
                db.execute("UPDATE orders SET payload=? WHERE record_id=?",(json.dumps(order.as_dict()),order.record_id))
            else:
                if current or db.execute("SELECT 1 FROM orders WHERE json_extract(payload,'$.reference')=?",(order.reference,)).fetchone():
                    raise ValidationError("Referencia existente fuera de esta fuente.")
                db.execute("INSERT INTO orders VALUES(?,?)",(order.record_id,json.dumps(order.as_dict())))
                db.execute("INSERT INTO etl_owned VALUES(?,?,?)",(order.reference,order.record_id,source))
            status="LOADED"
        except ValidationError as exc:
            status="REJECTED"; reason=str(exc)
        db.execute("INSERT INTO etl_events(run_id,source,locator,raw,status,reason,currency,amount) VALUES(?,?,?,?,?,?,?,?)",
                   (run,source,locator,json.dumps(raw,ensure_ascii=False),status,reason,currency,amount))
    def run(self,url,interrupt_after_pages=None,version=None):
        with self.crm.connection(True) as db:
            row=db.execute("SELECT id,watermark FROM etl_runs WHERE status='RUNNING' ORDER BY id DESC LIMIT 1").fetchone()
            cursor=decode_cursor(db.execute("SELECT cursor FROM etl_checkpoint WHERE id=1").fetchone()[0])
            if version==1 and (cursor>4 or (row and row["watermark"]==6)):
                raise ValidationError("Utilice el origen incremental para conservar el checkpoint actual.")
            if version==2 and cursor<4:
                raise ValidationError("Complete la carga inicial antes de solicitar cambios.")
            if version==2 and row and row["watermark"]==4:
                raise ValidationError("Reanude primero la corrida inicial.")
            run=row["id"] if row else db.execute("INSERT INTO etl_runs(started,status) VALUES(?,'RUNNING')",(utc(),)).lastrowid
        for path in sorted(FIXTURES.glob("*.csv")):
            encoding,digest,rows=read_file(path)
            with self.crm.connection(True) as db:
                if db.execute("SELECT 1 FROM etl_files WHERE digest=?",(digest,)).fetchone(): continue
                for idx,raw in enumerate(rows,2):
                    self._event(db,run,"FILE",f"{digest}:{idx}",raw)
                db.execute("INSERT INTO etl_files VALUES(?,?,?,?)",(digest,path.name,encoding,run))
        pages=0
        while True:
            with self.crm.connection() as db:
                cursor=db.execute("SELECT cursor FROM etl_checkpoint WHERE id=1").fetchone()[0]
            page=self._get(url,cursor,run)
            offset=decode_cursor(cursor)
            new=decode_cursor(page["cursor"])
            if new!=offset+len(page["records"]) or new>page["watermark"] or page["has_more"]!=(new<page["watermark"]):
                raise ValidationError("Página inconsistente.")
            with self.crm.connection(True) as db:
                previous=db.execute("SELECT watermark FROM etl_runs WHERE id=?",(run,)).fetchone()[0]
                if previous is not None and previous!=page["watermark"]: raise ValidationError("El corte de origen cambió durante la corrida.")
                db.execute("UPDATE etl_runs SET watermark=? WHERE id=?",(page["watermark"],run))
                for idx,record in enumerate(page["records"],offset+1):
                    if record["sequence"]!=idx: raise ValidationError("Secuencia fuera de orden.")
                    self._event(db,run,"API",str(idx),record["data"],allow_update=True)
                db.execute("UPDATE etl_checkpoint SET cursor=? WHERE id=1",(page["cursor"],))
            pages+=1
            if interrupt_after_pages and pages==interrupt_after_pages:
                raise InterruptedError("Checkpoint confirmado antes de interrumpir.")
            if not page["has_more"]: break
        with self.crm.connection(True) as db:
            db.execute("UPDATE etl_runs SET status='COMPLETED',ended=? WHERE id=?",(utc(),run))
        return self.report(run)
    def _get(self,url,cursor,run):
        for attempt in range(3):
            try:
                with urllib.request.urlopen(url+"/changes?"+urllib.parse.urlencode({"cursor":cursor}),timeout=5) as res:
                    return json.load(res)
            except urllib.error.HTTPError as exc:
                if exc.code!=429: raise
                with self.crm.connection(True) as db:
                    db.execute("UPDATE etl_runs SET rate_limits=rate_limits+1 WHERE id=?",(run,))
                retry=exc.headers.get("Retry-After",""); exc.close()
                if attempt==2: raise ValidationError("Límite de reintentos alcanzado.")
                if not retry.isdecimal() or int(retry)>30: raise ValidationError("Retry-After requiere revisión.")
                time.sleep(int(retry))
        raise ValidationError("Respuesta pendiente.")
    def report(self,run=None):
        with self.crm.connection() as db:
            run=run if run is not None else db.execute("SELECT MAX(id) FROM etl_runs").fetchone()[0]
            if run is None: return None
            row=db.execute("SELECT * FROM etl_runs WHERE id=?",(run,)).fetchone()
            if row is None: return None
            state=dict(row)
            events=[dict(r) for r in db.execute("SELECT * FROM etl_events WHERE run_id=? ORDER BY id",(run,))]
            files=[dict(r) for r in db.execute("SELECT digest,name,encoding FROM etl_files WHERE run_id=? ORDER BY name",(run,))]
        file_names={r["digest"]:r["name"] for r in files}
        loaded=sum(r["status"]=="LOADED" for r in events); rejected=len(events)-loaded
        sums={}; unknown={"source":0,"loaded":0,"rejected":0}
        for r in events:
            k=r["status"].lower()
            if r["amount"] is None or r["currency"] is None:
                unknown["source"]+=1; unknown[k]+=1; continue
            group=sums.setdefault(r["currency"],{"source":0,"loaded":0,"rejected":0})
            group["source"]+=r["amount"]; group[k]+=r["amount"]
        return {**state,"source":len(events),"loaded":loaded,"rejected":rejected,"files":files,"sums":sums,"unknown_amounts":unknown,
                "balanced":len(events)==loaded+rejected and all(s["source"]==s["loaded"]+s["rejected"] for s in sums.values()),
                "rejects":[{"source":r["source"],"locator":r["locator"],"location":(file_names.get(r["locator"].split(":")[0],"archivo")+":"+r["locator"].split(":")[-1] if r["source"]=="FILE" else r["locator"]),"raw":json.loads(r["raw"]),"reason":r["reason"]} for r in events if r["status"]=="REJECTED"]}
    def rejects_csv(self,run=None):
        report=self.report(run)
        output=io.StringIO(newline="")
        writer=csv.writer(output)
        writer.writerow(["source","location","locator","reason","raw"])
        for r in (report or {}).get("rejects",[]):
            writer.writerow([r["source"],r["location"],r["locator"],r["reason"],json.dumps(r["raw"],ensure_ascii=False)])
        return output.getvalue()
