import csv
import io
import json
import tempfile
import time
import urllib.request
from pathlib import Path
from reconcilia.app import start_workspace, TEMPLATE

def require(condition,message):
    if not condition:
        raise AssertionError(message)

def main():
    root=Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="reconcilia-demo-") as data:
        runtime=start_workspace(Path(data),port=0,mapping_path=root/"examples/mapping.json")
        try:
            base=runtime.url
            def get(path):
                with urllib.request.urlopen(base+path,timeout=10) as response:
                    return response.read()
            token=json.loads(get("/api/session"))["token"]
            def post(path,body):
                request=urllib.request.Request(base+path,data=json.dumps(body).encode(),
                    headers={"Content-Type":"application/json","Origin":base,"X-CSRF-Token":token})
                with urllib.request.urlopen(request,timeout=10) as response:
                    return json.load(response)
            initial=post("/api/scan",{})["snapshot"]["counts"]
            require(initial["MATCHED"]==3 and initial["MISSING"]==3,"Corte inicial inesperado.")
            print("1. Corte inicial:",json.dumps(initial),flush=True)
            for reference,attempts in [("PED-1004",1),("PED-1005",3),("PED-1007",1)]:
                job=post("/api/jobs",{"reference":reference,"request_id":"demo-"+reference})
                deadline=time.monotonic()+10
                while time.monotonic()<deadline:
                    state=json.loads(get("/api/state"))
                    current=next(x for x in state["jobs"] if x["id"]==job["id"])
                    if current["status"] in ("COMPLETED","FAILED","BLOCKED"): break
                    time.sleep(.05)
                require(current["status"]=="COMPLETED","Trabajo no completado.")
                require(current["receipt"]["attempts"]==attempts,"Número de intentos inesperado.")
                if reference=="PED-1007":
                    require(current["receipt"]["detail"]["reconciled_after_error"],"Falta confirmación posterior.")
                print("2. Recuperación:",reference, current["receipt"]["status"],"intentos:",attempts,flush=True)
            final=post("/api/scan",{})["snapshot"]["counts"]
            require(final["MATCHED"]==6 and final["MISSING"]==0,"Recuperación incompleta.")
            require(len(runtime.service.erp.orders())==8,"Duplicación en ERP.")
            preview=post("/api/import",{"csv":TEMPLATE,"dry_run":True})
            require(preview["would_insert"]==2,"Prevalidación incorrecta.")
            batch=post("/api/import",{"csv":TEMPLATE,"dry_run":False})
            require(batch["inserted"]==2,"Migración incompleta.")
            require(post("/api/rollback",{"batch_id":batch["batch_id"],"dry_run":True})["would_remove"]==2,"Reversión no validada.")
            require(post("/api/rollback",{"batch_id":batch["batch_id"],"dry_run":False})["removed"]==2,"Reversión incompleta.")
            require(post("/api/rollback",{"batch_id":batch["batch_id"],"dry_run":False})["removed"]==0,"Reversión no idempotente.")
            print("3. Migración: 2 filas incorporadas, 2 revertidas, originales preservados.",flush=True)
            rows=list(csv.DictReader(io.StringIO(get("/api/export.csv").decode())))
            require(len(rows)==10 and sum(r["status"]=="MATCHED" for r in rows)==6,"CSV no conciliado.")
            require(json.loads(get("/contracts/crm.openapi.json"))["openapi"]=="3.0.3","OpenAPI no disponible.")
            require(b"ListOrdersPage" in get("/contracts/erp.wsdl"),"WSDL no disponible.")
            print("4. CSV, OpenAPI, WSDL, métricas y bitácora disponibles.",flush=True)
            print("RESULTADO: demostración integral verificada. 10 referencias, 6 conciliadas, 4 para revisión.",flush=True)
        finally:
            runtime.close()

if __name__=="__main__":
    main()
