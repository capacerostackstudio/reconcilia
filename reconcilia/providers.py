import json
import csv
import io
import hashlib
import sqlite3
import threading
import uuid
import urllib.request
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from dataclasses import replace
from reconcilia.model import Order, ValidationError, differences
from reconcilia.mapping import Mapping
from reconcilia.contracts import openapi, wsdl

SOAP="http://schemas.xmlsoap.org/soap/envelope/"
NS="urn:reconcilia:erp:v1"
MAX_BODY=4*1024*1024
PAGE_SIZE=1000
MAX_ROWS=1000000
ET.register_namespace("soap",SOAP)
ET.register_namespace("erp",NS)

class ProviderError(RuntimeError):
    def __init__(self,message,transient=False,status=None):
        super().__init__(message)
        self.transient=transient
        self.status=status

class Database:
    def __init__(self,path):
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
    @contextmanager
    def connection(self,immediate=False):
        db=sqlite3.connect(str(self.path),timeout=10)
        db.row_factory=sqlite3.Row
        try:
            db.execute("PRAGMA busy_timeout=10000")
            db.execute("PRAGMA journal_mode=WAL")
            if immediate: db.execute("BEGIN IMMEDIATE")
            with db: yield db
        finally:
            db.close()

class DemoCRM(Database):
    kind="crm"
    def __init__(self,path,orders,mapping=None):
        super().__init__(path)
        self.mapping=mapping or Mapping()
        with self.connection(True) as db:
            db.execute("CREATE TABLE IF NOT EXISTS orders(record_id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY)")
            db.execute("""CREATE TABLE IF NOT EXISTS migration_batches(
                id TEXT PRIMARY KEY, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                records TEXT NOT NULL, status TEXT NOT NULL)""")
            if not db.execute("SELECT 1 FROM meta WHERE key='seed'").fetchone():
                db.executemany("INSERT INTO orders VALUES(?,?)",[(o.record_id,json.dumps(o.as_dict())) for o in orders])
                db.execute("INSERT INTO meta VALUES('seed')")
    def orders(self):
        with self.connection() as db:
            return [Order.from_dict(json.loads(x[0])) for x in db.execute("SELECT payload FROM orders ORDER BY record_id")]
    def page(self,offset,limit):
        with self.connection() as db:
            return [Order.from_dict(json.loads(x[0])) for x in db.execute(
                "SELECT payload FROM orders ORDER BY record_id LIMIT ? OFFSET ?",(limit,offset))]
    def import_csv(self,text,dry_run=True):
        if not isinstance(text,str) or len(text.encode("utf-8"))>1024*1024:
            raise ValidationError("El CSV supera el tamaño permitido de 1 MiB.")
        reader=csv.DictReader(io.StringIO(text.lstrip("\ufeff"),newline=""))
        fields=list(Order.__dataclass_fields__)
        if reader.fieldnames!=fields:
            raise ValidationError("Encabezados CSV incompatibles; consulte la plantilla.")
        pending={}
        for line,row in enumerate(reader,2):
            if line>10001: raise ValidationError("El lote admite hasta 10.000 registros.")
            try:
                if None in row or any(v is None for v in row.values()):
                    raise ValueError("columnas incompletas")
                raw=row["amount_minor"]
                if not raw.isdecimal(): raise ValueError("importe no entero")
                row["amount_minor"]=int(raw)
                order=Order.from_dict(row)
            except (ValidationError,ValueError) as exc:
                raise ValidationError(f"Registro CSV inválido en línea {line}: {exc}") from exc
            if order.record_id in pending:
                raise ValidationError(f"record_id repetido en el lote: {order.record_id}")
            pending[order.record_id]=order
        if not pending: raise ValidationError("El lote CSV no contiene registros.")
        new,unchanged=0,0
        inserted={}
        batch_id=None
        with self.connection(True) as db:
            for rid,order in pending.items():
                existing=db.execute("SELECT payload FROM orders WHERE record_id=?",(rid,)).fetchone()
                if existing:
                    if Order.from_dict(json.loads(existing["payload"])) != order:
                        raise ValidationError(f"El registro {rid} ya existe con otros datos.")
                    unchanged+=1
                else:
                    new+=1
                    if not dry_run:
                        db.execute("INSERT INTO orders VALUES(?,?)",(rid,json.dumps(order.as_dict())))
                        inserted[rid]=order.as_dict()
            if not dry_run:
                batch_id=uuid.uuid4().hex
                db.execute("INSERT INTO migration_batches(id,records,status) VALUES(?,?,'COMMITTED')",
                           (batch_id,json.dumps(inserted,sort_keys=True)))
        return {"accepted":len(pending),"inserted":0 if dry_run else new,"would_insert":new,
                "unchanged":unchanged,"dry_run":dry_run,"batch_id":batch_id}

    def batches(self):
        with self.connection() as db:
            rows=db.execute("SELECT * FROM migration_batches ORDER BY rowid DESC LIMIT 100").fetchall()
        return [{"id":r["id"],"created_at":r["created_at"],"status":r["status"],
                 "inserted":len(json.loads(r["records"]))} for r in rows]

    def rollback(self,batch_id,destination_refs,dry_run=True):
        with self.connection(True) as db:
            batch=db.execute("SELECT * FROM migration_batches WHERE id=?",(batch_id,)).fetchone()
            if batch is None: raise ValidationError("Lote desconocido.")
            records=json.loads(batch["records"])
            if batch["status"]=="REVERSED":
                return {"batch_id":batch_id,"status":"REVERSED","removed":0,"would_remove":0,"dry_run":dry_run}
            for rid,expected in records.items():
                current=db.execute("SELECT payload FROM orders WHERE record_id=?",(rid,)).fetchone()
                if current is None or json.loads(current["payload"])!=expected:
                    raise ProviderError("El registro cambió desde la importación: "+rid,False,409)
                if expected["reference"] in destination_refs:
                    raise ProviderError("La referencia ya tiene registro en ERP: "+expected["reference"],False,409)
            if not dry_run:
                db.executemany("DELETE FROM orders WHERE record_id=?",[(rid,) for rid in records])
                db.execute("UPDATE migration_batches SET status='REVERSED' WHERE id=?",(batch_id,))
            return {"batch_id":batch_id,"status":"COMMITTED" if dry_run else "REVERSED",
                    "removed":0 if dry_run else len(records),"would_remove":len(records),"dry_run":dry_run}

class DemoERP(Database):
    kind="erp"
    def __init__(self,path,orders,mapping=None):
        super().__init__(path)
        self.mapping=mapping or Mapping()
        self.failures={}
        self.failure_lock=threading.Lock()
        with self.connection(True) as db:
            db.execute("CREATE TABLE IF NOT EXISTS orders(reference TEXT PRIMARY KEY, payload TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS receipts(key TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, reference TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY)")
            if not db.execute("SELECT 1 FROM meta WHERE key='seed'").fetchone():
                db.executemany("INSERT INTO orders VALUES(?,?)",[(o.reference,json.dumps(o.as_dict())) for o in orders])
                db.execute("INSERT INTO meta VALUES('seed')")
    def orders(self):
        with self.connection() as db:
            return [Order.from_dict(json.loads(x[0])) for x in db.execute("SELECT payload FROM orders ORDER BY reference")]
    def page(self,offset,limit):
        with self.connection() as db:
            return [Order.from_dict(json.loads(x[0])) for x in db.execute(
                "SELECT payload FROM orders ORDER BY reference LIMIT ? OFFSET ?",(limit,offset))]
    def arm_failure(self,reference,mode,count):
        if mode not in ("before","after") or type(count) is not int or count<0:
            raise ValueError("Modo de escenario inválido.")
        with self.failure_lock:
            self.failures[(reference,mode)]=count
    def _fail(self,reference,mode):
        with self.failure_lock:
            k=(reference,mode)
            count=self.failures.get(k,0)
            if count:
                self.failures[k]=count-1
                raise ProviderError("Indisponibilidad transitoria del servicio ERP.",True,503)
    def create(self,order,key):
        self._fail(order.reference,"before")
        fingerprint=hashlib.sha256(json.dumps({k:getattr(order,k) for k in ("reference","customer_ref","amount_minor","currency")},sort_keys=True,separators=(",",":")).encode()).hexdigest()
        with self.connection(True) as db:
            previous=db.execute("SELECT * FROM receipts WHERE key=?",(key,)).fetchone()
            if previous and previous["fingerprint"]!=fingerprint:
                raise ProviderError("Clave de idempotencia en conflicto.",False,409)
            existing=db.execute("SELECT payload FROM orders WHERE reference=?",(order.reference,)).fetchone()
            if existing:
                saved=Order.from_dict(json.loads(existing["payload"]))
                if differences(order,saved):
                    raise ProviderError("El pedido existe con datos distintos.",False,409)
            else:
                saved=replace(order,record_id="ERP-"+hashlib.sha256(order.reference.encode()).hexdigest()[:24],status="RECEIVED")
                db.execute("INSERT INTO orders VALUES(?,?)",(saved.reference,json.dumps(saved.as_dict())))
            db.execute("INSERT OR IGNORE INTO receipts VALUES(?,?,?)",(key,fingerprint,order.reference))
        self._fail(order.reference,"after")
        return saved

def envelope(operation, orders=None, key=None, mapping=None, offset=None, limit=None):
    mapping=mapping or Mapping()
    root=ET.Element(f"{{{SOAP}}}Envelope")
    body=ET.SubElement(root,f"{{{SOAP}}}Body")
    op=ET.SubElement(body,f"{{{NS}}}{operation}")
    if key is not None: ET.SubElement(op,f"{{{NS}}}IdempotencyKey").text=key
    if offset is not None: ET.SubElement(op,f"{{{NS}}}Offset").text=str(offset)
    if limit is not None: ET.SubElement(op,f"{{{NS}}}Limit").text=str(limit)
    for order in orders or []:
        node=ET.SubElement(op,f"{{{NS}}}Order")
        for field,value in mapping.encode(order).items():
            ET.SubElement(node,f"{{{NS}}}{field}").text=str(value)
    return ET.tostring(root,encoding="utf-8",xml_declaration=True)

def parse_xml(raw):
    if len(raw)>MAX_BODY or b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValidationError("Documento XML fuera de contrato.")
    try:
        root=ET.fromstring(raw)
        body=root.find(f"{{{SOAP}}}Body")
        if root.tag!=f"{{{SOAP}}}Envelope" or body is None or len(body)!=1:
            raise ValidationError("Sobre SOAP inválido.")
        return body[0]
    except ET.ParseError as ex:
        raise ValidationError("XML inválido.") from ex

def xml_orders(op,mapping=None):
    mapping=mapping or Mapping()
    orders=[]
    for element in op.findall(f"{{{NS}}}Order"):
        obj={}
        for child in element:
            if not child.tag.startswith(f"{{{NS}}}") or len(child):
                raise ValidationError("Campo SOAP inválido.")
            field=child.tag.removeprefix(f"{{{NS}}}")
            if field in obj:
                raise ValidationError("Campo SOAP repetido.")
            obj[field]=child.text
        orders.append(mapping.decode(obj,xml=True))
    return orders

def fetch(url,body=None,headers=None):
    req=urllib.request.Request(url,data=body,headers=headers or {},method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req,timeout=5) as reply:
            raw=reply.read(MAX_BODY+1)
            if len(raw)>MAX_BODY: raise ProviderError("Respuesta excede el límite permitido.")
            return raw
    except urllib.error.HTTPError as ex:
        try: detail=ex.read(1024).decode("utf-8","replace")
        finally: ex.close()
        raise ProviderError(f"HTTP {ex.code}: {detail}",ex.code in (408,429,500,502,503,504),ex.code) from ex
    except (urllib.error.URLError,TimeoutError,ConnectionError) as ex:
        raise ProviderError("No se obtuvo respuesta del proveedor.",True) from ex

def validate_page(offset,limit):
    if not 0<=offset<=MAX_ROWS or not 1<=limit<=PAGE_SIZE:
        raise ValidationError("Paginación fuera de límites.")

def collect_pages(get_page):
    result=[]
    seen=set()
    for offset in range(0,MAX_ROWS+1,PAGE_SIZE):
        page=get_page(offset,PAGE_SIZE)
        if len(page)>PAGE_SIZE:
            raise ProviderError("Página excede el contrato.")
        for order in page:
            if order.record_id in seen:
                raise ProviderError("Identidad repetida entre páginas.")
            seen.add(order.record_id)
        result.extend(page)
        if len(result)>MAX_ROWS:
            raise ProviderError("Volumen fuera del límite de lectura.")
        if len(page)<PAGE_SIZE: return result
    raise ProviderError("Paginación incompleta.")

class CRMClient:
    def __init__(self,base,mapping=None):
        self.base=base.rstrip("/")
        self.mapping=mapping or Mapping()
    def _page(self,offset,limit):
        try:
            data=json.loads(fetch(self.base+f"/api/v1/orders?offset={offset}&limit={limit}",headers={"Accept":"application/json"}))
            if not isinstance(data,dict) or not isinstance(data.get("orders"),list):
                raise ValidationError("Respuesta REST inválida.")
            return [self.mapping.decode(x) for x in data["orders"]]
        except (json.JSONDecodeError,ValidationError) as ex:
            raise ProviderError("Contrato REST inválido.") from ex
    def orders(self):
        return collect_pages(self._page)

class ERPClient:
    def __init__(self,base,mapping=None):
        self.base=base.rstrip("/")
        self.mapping=mapping or Mapping()
    def _call(self,op,orders=(),key=None,offset=None,limit=None):
        raw=fetch(self.base+"/soap",envelope(op,orders,key,self.mapping,offset,limit),{"Content-Type":"text/xml; charset=utf-8","SOAPAction":f'"{NS}/{op}"'})
        try:
            node=parse_xml(raw)
            if node.tag!=f"{{{NS}}}{op}Response":
                raise ValidationError("Respuesta SOAP inesperada.")
            return xml_orders(node,self.mapping)
        except ValidationError as ex:
            raise ProviderError("Contrato SOAP inválido.") from ex
    def orders(self):
        return collect_pages(lambda offset,limit:self._call("ListOrdersPage",offset=offset,limit=limit))
    def create(self,order,key):
        results=self._call("CreateOrder",[order],key)
        if len(results)!=1 or results[0].reference!=order.reference or differences(order,results[0]):
            raise ProviderError("El comprobante del ERP no coincide con el pedido.")
        return results[0]

def start_provider(provider,port=0):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def respond(self,status,body,ctype):
            self.send_response(status)
            self.send_header("Content-Type",ctype)
            self.send_header("Content-Length",str(len(body)))
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            self.wfile.write(body)
        def error(self,status,message):
            self.respond(status,json.dumps({"error":message}).encode(),"application/json; charset=utf-8")
        def allowed_host(self):
            return self.headers.get("Host")==f"127.0.0.1:{self.server.server_port}"
        def do_GET(self):
            if not self.allowed_host():
                self.error(403,"Origen local requerido.");return
            path=urllib.parse.urlsplit(self.path)
            base=f"http://127.0.0.1:{self.server.server_port}"
            if provider.kind=="crm" and path.path=="/openapi.json":
                self.respond(200,json.dumps(openapi(provider.mapping,base),ensure_ascii=False).encode(),"application/json; charset=utf-8")
            elif provider.kind=="erp" and path.path=="/soap" and path.query=="wsdl":
                self.respond(200,wsdl(provider.mapping,base),"text/xml; charset=utf-8")
            elif provider.kind=="crm" and path.path=="/api/v1/orders":
                try:
                    params=urllib.parse.parse_qs(path.query,strict_parsing=True)
                    offset=int(params.get("offset",["0"])[0])
                    limit=int(params.get("limit",[str(PAGE_SIZE)])[0])
                    validate_page(offset,limit)
                    orders=provider.page(offset,limit) if path.query else provider.page(0,PAGE_SIZE+1)
                    if not path.query and len(orders)>PAGE_SIZE:
                        self.error(413,"Use la lectura paginada para más de 1.000 registros.");return
                    self.respond(200,json.dumps({"orders":[provider.mapping.encode(o) for o in orders]}).encode(),"application/json; charset=utf-8")
                except (ValidationError,ValueError): self.error(400,"Paginación inválida.")
            elif self.path=="/health": self.respond(200,b'{"ready":true}',"application/json")
            else: self.error(404,"Ruta desconocida.")
        def do_POST(self):
            if provider.kind!="erp" or self.path!="/soap":
                self.error(404,"Ruta desconocida."); return
            if not self.allowed_host() or self.headers.get("Origin"):
                self.error(403,"Solicitud fuera del canal de integración.");return
            if self.headers.get("Content-Type","").split(";")[0]!="text/xml":
                self.error(415,"Content-Type SOAP requerido.");return
            try:
                length=int(self.headers.get("Content-Length","0"))
                if not 0<length<=MAX_BODY: raise ValidationError("Longitud de solicitud inválida.")
                node=parse_xml(self.rfile.read(length))
                expected=node.tag.removeprefix(f"{{{NS}}}")
                if self.headers.get("SOAPAction")!=f'"{NS}/{expected}"':
                    raise ValidationError("Acción SOAP incompatible.")
                if node.tag==f"{{{NS}}}ListOrders":
                    orders=provider.page(0,PAGE_SIZE+1)
                    if len(orders)>PAGE_SIZE:
                        self.error(413,"Use ListOrdersPage para más de 1.000 registros.");return
                    result=envelope("ListOrdersResponse",orders,mapping=provider.mapping)
                elif node.tag==f"{{{NS}}}ListOrdersPage":
                    offset=int(node.findtext(f"{{{NS}}}Offset",default="-1"))
                    limit=int(node.findtext(f"{{{NS}}}Limit",default="0"))
                    validate_page(offset,limit)
                    result=envelope("ListOrdersPageResponse",provider.page(offset,limit),mapping=provider.mapping)
                elif node.tag==f"{{{NS}}}CreateOrder":
                    orders=xml_orders(node,provider.mapping)
                    key=node.findtext(f"{{{NS}}}IdempotencyKey")
                    if len(orders)!=1 or not key or len(key)>128: raise ValidationError("Pedido o clave inválida.")
                    result=envelope("CreateOrderResponse",[provider.create(orders[0],key)],mapping=provider.mapping)
                else: raise ValidationError("Operación SOAP desconocida.")
                self.respond(200,result,"text/xml; charset=utf-8")
            except ProviderError as ex:
                self.error(ex.status or 502,str(ex))
            except (ValidationError,ValueError):
                self.error(400,"Solicitud inválida.")
    server=ThreadingHTTPServer(("127.0.0.1",port),Handler)
    server.daemon_threads=True
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return server,f"http://127.0.0.1:{server.server_port}"
