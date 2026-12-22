import argparse
import fcntl
import hmac
import json
import secrets
import threading
import urllib.parse
import urllib.error
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from reconcilia.model import Order, ID, ValidationError
from reconcilia.providers import DemoCRM, DemoERP, CRMClient, ERPClient, start_provider, ProviderError
from reconcilia.store import Store
from reconcilia.service import ReconciliationService
from reconcilia.jobs import RecoveryQueue
from reconcilia.mapping import load_profile
from reconcilia.contracts import openapi, wsdl
from reconcilia.etl import Pipeline, start_feed

MAX_POST=2*1024*1024
WEB=Path(__file__).parent/"web"
TEMPLATE="record_id,reference,customer_ref,amount_minor,currency,status\nCSV-001,PED-2001,CLI-010,129900,ARS,SENT\nCSV-002,PED-2002,CLI-011,285000,ARS,SENT\n"

def fixture():
    def o(id,ref,customer,amount,status="SENT"):
        return Order(id,ref,customer,amount,"ARS",status)
    crm=[
        o("CRM-001","PED-1001","CLI-001",159900),
        o("CRM-002","PED-1002","CLI-002",389000),
        o("CRM-003","PED-1003","CLI-003",76500),
        o("CRM-004","PED-1004","CLI-004",182000),
        o("CRM-005","PED-1005","CLI-005",49000),
        o("CRM-006","PED-1006","CLI-006",245000),
        o("CRM-007","PED-1007","CLI-007",310500),
        o("CRM-008","PED-1008","CLI-008",68000),
        o("CRM-009","PED-1008","CLI-008",68000),
        o("CRM-010","PED-1009","CLI-009",198500,"DRAFT"),
    ]
    erp=[
        o("ERP-001","PED-1001","CLI-001",159900,"RECEIVED"),
        o("ERP-002","PED-1002","CLI-002",389000,"RECEIVED"),
        o("ERP-003","PED-1003","CLI-003",76500,"RECEIVED"),
        o("ERP-006","PED-1006","CLI-006",245100,"RECEIVED"),
        o("ERP-011","PED-1010","CLI-010",15900,"RECEIVED"),
    ]
    return crm,erp

class Workspace:
    def __init__(self,server,providers,url,service,queue,lease):
        self.server,self.providers,self.url,self.service,self.queue,self.lease=server,providers,url,service,queue,lease
    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.queue.close()
        for s in self.providers:
            s.shutdown()
            s.server_close()
        self.lease.close()

def start_workspace(root,port=8765,mapping_path=None):
    crm_mapping,erp_mapping=load_profile(mapping_path)
    root=Path(root)
    root.mkdir(parents=True,exist_ok=True)
    lease=(root/".worker.lock").open("a")
    try: fcntl.flock(lease,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        lease.close()
        raise RuntimeError("Este espacio de trabajo ya tiene un proceso activo.")
    source,target=fixture()
    crm=DemoCRM(root/"crm.sqlite3",source,mapping=crm_mapping)
    erp=DemoERP(root/"erp.sqlite3",target,mapping=erp_mapping)
    erp.arm_failure("PED-1005","before",2)
    erp.arm_failure("PED-1007","after",1)
    cs,curl=start_provider(crm)
    es,eurl=start_provider(erp)
    store=Store(root/"reconcilia.sqlite3")
    service=ReconciliationService(CRMClient(curl,crm_mapping),ERPClient(eurl,erp_mapping),store)
    queue=RecoveryQueue(store,service,start=False)
    pipeline=Pipeline(crm)
    session=secrets.token_urlsafe(32)
    def state(snapshot=None,receipt=None):
        response={"etl":pipeline.report(),"metrics":store.metrics(),"mapping":{"crm":crm_mapping.fields,"erp":erp_mapping.fields},"jobs":queue.list(),"snapshot":snapshot or store.latest(),"audit":store.audit(100),"batches":crm.batches(),
                  "providers":{"crm":"REST","erp":"SOAP","storage":"SQLite","environment":"Laboratorio local"}}
        if receipt is not None: response["receipt"]=receipt
        return response
    if store.latest() is None: service.scan()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def send_bytes(self,status,body,ctype,filename=None):
            self.send_response(status)
            self.send_header("Content-Type",ctype)
            self.send_header("Content-Length",str(len(body)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("X-Frame-Options","DENY")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            if filename: self.send_header("Content-Disposition",f'attachment; filename="{filename}"')
            self.end_headers()
            self.wfile.write(body)
        def json(self,status,data):
            self.send_bytes(status,json.dumps(data,ensure_ascii=False).encode("utf-8"),"application/json; charset=utf-8")
        def allowed_host(self):
            return self.headers.get("Host")==f"127.0.0.1:{self.server.server_port}"
        def authorized(self):
            origin=f"http://127.0.0.1:{self.server.server_port}"
            return self.allowed_host() and self.headers.get("Origin")==origin and hmac.compare_digest(self.headers.get("X-CSRF-Token",""),session)
        def do_GET(self):
            if not self.allowed_host():
                self.json(403,{"error":"Origen local requerido."});return
            parsed=urllib.parse.urlsplit(self.path)
            path=parsed.path
            static={"/":("index.html","text/html; charset=utf-8"),"/app.js":("app.js","text/javascript; charset=utf-8"),"/styles.css":("styles.css","text/css; charset=utf-8")}
            if path in static:
                name,ctype=static[path]
                self.send_bytes(200,(WEB/name).read_bytes(),ctype)
            elif path=="/api/session": self.json(200,{"token":session})
            elif path=="/api/state": self.json(200,state())
            elif path=="/api/metrics": self.json(200,store.metrics())
            elif path in ("/api/etl/report","/api/etl/rejects.csv"):
                try:
                    run=urllib.parse.parse_qs(parsed.query).get("run",[None])[0]
                    run=int(run) if run is not None else None
                    report=pipeline.report(run)
                    if run is not None and report is None:
                        return self.json(404,{"error":"Corrida desconocida."})
                    if path.endswith("/report"): self.json(200,report)
                    else: self.send_bytes(200,pipeline.rejects_csv(run).encode("utf-8"),"text/csv; charset=utf-8","rechazados-etl.csv")
                except ValueError: self.json(400,{"error":"Corrida inválida."})
            elif path=="/contracts/crm.openapi.json":
                self.json(200,openapi(crm_mapping,curl))
            elif path=="/contracts/erp.wsdl":
                self.send_bytes(200,wsdl(erp_mapping,eurl),"text/xml; charset=utf-8","erp.wsdl")
            elif path=="/api/export.csv":
                self.send_bytes(200,service.export_csv().encode("utf-8"),"text/csv; charset=utf-8","reconcilia-resultados.csv")
            elif path=="/api/template.csv":
                self.send_bytes(200,TEMPLATE.encode("utf-8"),"text/csv; charset=utf-8","plantilla-pedidos.csv")
            elif path=="/health": self.json(200,{"ready":True,"services":["CRM REST","ERP SOAP","Reconcilia"]})
            else: self.json(404,{"error":"Ruta desconocida."})
        def do_POST(self):
            if not self.authorized():
                self.json(403,{"error":"Sesión local requerida."});return
            try:
                if self.headers.get("Content-Type","").split(";")[0]!="application/json":
                    raise ValidationError("Formato de solicitud inválido.")
                length=int(self.headers.get("Content-Length","0"))
                if not 0<length<=MAX_POST: raise ValidationError("Tamaño de solicitud inválido.")
                data=json.loads(self.rfile.read(length))
                if not isinstance(data,dict): raise ValidationError("Objeto JSON requerido.")
                if self.path=="/api/scan":
                    self.json(200,state(service.scan()))
                elif self.path=="/api/recover":
                    reference=data.get("reference")
                    if not isinstance(reference,str) or not ID.fullmatch(reference): raise ValidationError("Referencia inválida.")
                    receipt=service.recover(reference)
                    self.json(200,state(service.scan(),receipt))
                elif self.path=="/api/etl/run":
                    version=data.get("version")
                    if type(version) is not int or version not in (1,2):
                        raise ValidationError("Seleccione una versión de origen.")
                    with service.lock:
                        source,base=start_feed(version)
                        try:
                            result=pipeline.run(base,version=version)
                        finally:
                            source.shutdown();source.server_close()
                        service.scan()
                    self.json(200,state())
                elif self.path=="/api/jobs":
                    reference,request_id=data.get("reference"),data.get("request_id")
                    if not all(isinstance(v,str) and ID.fullmatch(v) for v in (reference,request_id)):
                        raise ValidationError("Referencia o identificador inválido.")
                    self.json(202,queue.enqueue(reference,request_id))
                elif self.path=="/api/rollback":
                    batch_id=data.get("batch_id")
                    if not isinstance(batch_id,str) or not ID.fullmatch(batch_id) or type(data.get("dry_run")) is not bool:
                        raise ValidationError("Identificador de lote o modo inválido.")
                    with service.lock:
                        result=crm.rollback(batch_id,{o.reference for o in service.erp.orders()},data["dry_run"])
                        store.log("ROLLBACK_PREVIEW" if data["dry_run"] else "ROLLBACK_COMMIT",detail=result)
                        if not data["dry_run"]: service.scan()
                    self.json(200,result)
                elif self.path=="/api/import":
                    if type(data.get("dry_run")) is not bool: raise ValidationError("Indique prevalidación o confirmación.")
                    with service.lock:
                        result=crm.import_csv(data.get("csv"),data["dry_run"])
                        store.log("IMPORT_PREVIEW" if data["dry_run"] else "IMPORT_COMMIT",detail=result)
                    self.json(200,result)
                else: self.json(404,{"error":"Ruta desconocida."})
            except (ValidationError,ValueError,UnicodeError) as exc:
                self.json(400,{"error":str(exc)})
            except urllib.error.HTTPError as exc:
                self.json(409 if exc.code==400 else 503,{"error":"El origen requiere revisión. El checkpoint confirmado se conserva."})
            except ProviderError as exc:
                self.json(409 if exc.status==409 else 503,{"error":str(exc) if exc.status==409 else "Proveedor temporalmente indisponible. La última conciliación se conserva."})
    try:
        server=ThreadingHTTPServer(("127.0.0.1",port),Handler)
    except Exception:
        for p in (cs,es):
            p.shutdown();p.server_close()
        lease.close()
        raise
    server.daemon_threads=True
    queue.thread.start()
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return Workspace(server,[cs,es],f"http://127.0.0.1:{server.server_port}",service,queue,lease)

def main():
    parser=argparse.ArgumentParser(description="Reconcilia · integración y migración de datos")
    parser.add_argument("--data",type=Path,default=Path(".data"))
    parser.add_argument("--port",type=int,default=8765)
    parser.add_argument("--mapping",type=Path,default=None,help="Perfil JSON de campos CRM y ERP")
    args=parser.parse_args()
    runtime=start_workspace(args.data,args.port,args.mapping)
    print(f"Reconcilia disponible en {runtime.url}",flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt: pass
    finally: runtime.close()

if __name__=="__main__":main()
