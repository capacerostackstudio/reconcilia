import tempfile
import unittest
from pathlib import Path
from reconcilia.providers import DemoCRM

class ETLTests(unittest.TestCase):
    def test_ingest_encodings_rejects_incremental_and_resume(self):
        from reconcilia.etl import Pipeline, start_feed
        with tempfile.TemporaryDirectory() as d:
            crm=DemoCRM(Path(d)/"crm.db",[])
            p=Pipeline(crm)
            server,url=start_feed(1)
            try:
                import time
                started=time.monotonic()
                with self.assertRaises(InterruptedError):
                    p.run(url,interrupt_after_pages=1)
                self.assertGreaterEqual(time.monotonic()-started,1)
                report=p.run(url)
                self.assertTrue(report["balanced"])
                self.assertEqual(report["source"],11)
                self.assertEqual(report["rejected"],3)
                self.assertEqual(len(crm.orders()),8)
                self.assertEqual(report["rate_limits"],1)
                self.assertIn("WINDOWS-1252",str(report["files"]))
            finally:
                server.shutdown();server.server_close()
            server,url=start_feed(2)
            try:
                report=p.run(url)
                self.assertEqual(report["source"],2)
                self.assertEqual(report["loaded"],2)
                self.assertEqual(len(crm.orders()),9)
                self.assertEqual(next(o for o in crm.orders() if o.reference=="API-001").amount_minor,999)
                self.assertTrue(report["balanced"])
                self.assertEqual(p.run(url)["source"],0)
            finally:
                server.shutdown();server.server_close()

    def test_actual_process_kill_same_as_uninterrupted(self):
        import subprocess
        import sys
        import time
        import json
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            ready=root/"ready"
            interrupted=root/"interrupted"
            complete=root/"complete"
            cmd=[sys.executable,"-m","scripts.etl"]
            child=subprocess.Popen(cmd+["--data",str(interrupted),"--checkpoint-ready",str(ready)],
                                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            try:
                deadline=time.monotonic()+10
                while not ready.exists() and time.monotonic()<deadline and child.poll() is None:
                    time.sleep(.05)
                self.assertTrue(ready.exists())
                child.kill(); child.wait(timeout=5)
                self.assertNotEqual(child.returncode,0)
            finally:
                if child.poll() is None:
                    child.kill();child.wait()
            for path in (interrupted,complete):
                subprocess.run(cmd+["--data",str(path)],check=True,capture_output=True,timeout=20)
            self.assertEqual(DemoCRM(interrupted/"crm.sqlite3",[]).orders(),
                             DemoCRM(complete/"crm.sqlite3",[]).orders())
            a,b=(json.loads((path/"informe-etl.json").read_text()) for path in (interrupted,complete))
            for key in ("source","loaded","rejected","sums","unknown_amounts","balanced","rejects","files"):
                self.assertEqual(a[key],b[key],key)

    def test_panel_reports_and_incremental_exports(self):
        import json
        import urllib.request
        import csv
        import io
        from reconcilia.app import start_workspace
        with tempfile.TemporaryDirectory() as d:
            app=start_workspace(Path(d),port=0)
            try:
                base=app.url
                def read(path): return urllib.request.urlopen(base+path,timeout=10).read()
                token=json.loads(read("/api/session"))["token"]
                def run(version):
                    req=urllib.request.Request(base+"/api/etl/run",data=json.dumps({"version":version}).encode(),
                         headers={"Content-Type":"application/json","Origin":base,"X-CSRF-Token":token})
                    return json.load(urllib.request.urlopen(req,timeout=10))
                initial=run(1)
                report=initial["etl"]
                self.assertEqual(report["source"],11)
                self.assertEqual(report["sums"]["ARS"],{"source":383700,"loaded":239400,"rejected":144300})
                self.assertEqual(report["sums"]["USD"],{"source":1500,"loaded":1500,"rejected":0})
                self.assertEqual(len(initial["snapshot"]["rows"]),18)
                inc=run(2)
                self.assertEqual(inc["etl"]["source"],2)
                self.assertEqual(inc["etl"]["sums"]["ARS"],{"source":1499,"loaded":1499,"rejected":0})
                previous=json.loads(read("/api/etl/report?run="+str(report["id"])))
                self.assertEqual(previous["source"],11)
                rejects=list(csv.DictReader(io.StringIO(read("/api/etl/rejects.csv?run="+str(report["id"])).decode())))
                self.assertEqual(len(rejects),3)
                self.assertTrue(all(".csv:" in r["location"] for r in rejects))
            finally:
                app.close()
