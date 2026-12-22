import argparse
import json
import resource
import tempfile
import time
from pathlib import Path
from reconcilia.mapping import load_profile
from reconcilia.model import Order
from reconcilia.providers import DemoCRM, DemoERP, CRMClient, ERPClient, start_provider
from reconcilia.store import Store
from reconcilia.service import ReconciliationService

def benchmark(n):
    with tempfile.TemporaryDirectory(prefix="reconcilia-volume-") as d:
        root=Path(d)
        crm_map,erp_map=load_profile(Path("examples/mapping.json"))
        def crm_rows():
            for i in range(n):
                yield Order(f"C{i:07}",f"P{i:07}",f"CLI{i%1000:04}",1000+i,"ARS","SENT")
        def erp_rows():
            for i in range(n):
                if i%100==0: continue
                yield Order(f"E{i:07}",f"P{i:07}",f"CLI{i%1000:04}",1000+i+(1 if i%100==1 else 0),"ARS","RECEIVED")
        started=time.perf_counter()
        crm=DemoCRM(root/"crm.sqlite3",crm_rows(),crm_map)
        erp=DemoERP(root/"erp.sqlite3",erp_rows(),erp_map)
        seed=time.perf_counter()-started
        cs,cu=start_provider(crm)
        es,eu=start_provider(erp)
        try:
            store=Store(root/"control.sqlite3")
            service=ReconciliationService(CRMClient(cu,crm_map),ERPClient(eu,erp_map),store)
            started=time.perf_counter()
            snap=service.scan()
            seconds=time.perf_counter()-started
            oracle={"MATCHED":n-2*(n//100),"MISSING":n//100,"MISMATCH":n//100,"DUPLICATE":0,"ORPHAN":0,"NOT_SENT":0}
            assert snap["counts"]==oracle,(snap["counts"],oracle)
            assert len(snap["rows"])==n
            del snap
            started=time.perf_counter()
            exported=service.export_csv()
            export_seconds=time.perf_counter()-started
            assert len(exported.splitlines())==n+1
            metrics=store.metrics()["latest"]
            result={"references":n,"source_records":n,"destination_records":n-n//100,
                    "counts":oracle,"seed_seconds":round(seed,3),"scan_seconds":round(seconds,3),
                    "export_seconds":round(export_seconds,3),"export_bytes":len(exported.encode()),
                    "scan_metrics":metrics,"sqlite_bytes":sum(p.stat().st_size for p in root.glob("*.sqlite3*")),
                    "peak_rss_bytes_macos":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}
            print(json.dumps(result,ensure_ascii=False),flush=True)
            return result
        finally:
            for server in (cs,es):
                server.shutdown();server.server_close()

if __name__=="__main__":
    parser=argparse.ArgumentParser(description="Medición de volumen aislada en loopback")
    parser.add_argument("sizes",nargs="+",type=int)
    args=parser.parse_args()
    if any(n<=0 or n%100 or n>100000 for n in args.sizes): parser.error("Use múltiplos de 100 hasta 100.000.")
    for n in args.sizes: benchmark(n)
