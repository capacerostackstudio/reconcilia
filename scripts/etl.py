import argparse
import fcntl
import json
from pathlib import Path
import threading
from reconcilia.etl import Pipeline,start_feed
from reconcilia.providers import DemoCRM

def main():
    parser=argparse.ArgumentParser(description="Ingesta incremental Reconcilia")
    parser.add_argument("--data",type=Path,required=True)
    parser.add_argument("--version",type=int,choices=(1,2),default=1)
    parser.add_argument("--checkpoint-ready",type=Path)
    args=parser.parse_args()
    args.data.mkdir(parents=True,exist_ok=True)
    with (args.data/".worker.lock").open("a") as lease:
        fcntl.flock(lease,fcntl.LOCK_EX|fcntl.LOCK_NB)
        crm=DemoCRM(args.data/"crm.sqlite3",[])
        pipeline=Pipeline(crm)
        server,url=start_feed(args.version)
        try:
            report=pipeline.run(url,interrupt_after_pages=1 if args.checkpoint_ready else None,version=args.version)
            (args.data/"informe-etl.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
            (args.data/f"informe-etl-{report['id']}.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
            (args.data/"rechazados-etl.csv").write_text(pipeline.rejects_csv(),encoding="utf-8")
            (args.data/f"rechazados-etl-{report['id']}.csv").write_text(pipeline.rejects_csv(),encoding="utf-8")
            print(json.dumps(report,ensure_ascii=False),flush=True)
        except InterruptedError:
            if not args.checkpoint_ready: raise
            args.checkpoint_ready.write_text("checkpoint confirmed")
            threading.Event().wait()
        finally:
            server.shutdown();server.server_close()
if __name__=="__main__":
    main()
