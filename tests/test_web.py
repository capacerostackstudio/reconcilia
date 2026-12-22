import json
import tempfile
import urllib.request
import urllib.error
import unittest
from pathlib import Path
from reconcilia.app import start_workspace

class WebTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.runtime=start_workspace(Path(self.tmp.name),port=0)
        self.base=self.runtime.url
        self.token=self.get_json("/api/session")["token"]
    def tearDown(self):
        self.runtime.close()
        self.tmp.cleanup()
    def get_json(self,path):
        return json.loads(urllib.request.urlopen(self.base+path,timeout=5).read())
    def post(self,path,data,token=True):
        headers={"Content-Type":"application/json","Origin":self.base}
        if token: headers["X-CSRF-Token"]=self.token
        return json.loads(urllib.request.urlopen(urllib.request.Request(self.base+path,data=json.dumps(data).encode(),headers=headers,method="POST"),timeout=10).read())
    def test_browser_endpoints_use_actual_workspace(self):
        page=urllib.request.urlopen(self.base+"/").read().decode()
        self.assertIn("Reconcilia",page)
        state=self.post("/api/scan",{})
        self.assertGreater(state["snapshot"]["counts"]["MISSING"],0)
        row=next(r for r in state["snapshot"]["rows"] if r["status"]=="MISSING")
        result=self.post("/api/recover",{"reference":row["reference"]})
        self.assertEqual(result["receipt"]["status"],"RECOVERED")
        self.assertEqual(self.get_json("/api/state")["snapshot"]["counts"]["MISSING"],state["snapshot"]["counts"]["MISSING"]-1)
        self.assertIn(b"reference,status",urllib.request.urlopen(self.base+"/api/export.csv").read())
    def test_write_protection(self):
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.post("/api/scan",{},token=False)
        self.assertEqual(cm.exception.code,403)
    def test_import_preview_commit_and_reconciliation(self):
        raw="record_id,reference,customer_ref,amount_minor,currency,status\nCSV-100,CSV-100,CL-100,35000,ARS,SENT\n"
        preview=self.post("/api/import",{"csv":raw,"dry_run":True})
        self.assertEqual(preview["accepted"],1)
        self.assertFalse(any(r["reference"]=="CSV-100" for r in self.post("/api/scan",{})["snapshot"]["rows"]))
        self.assertEqual(self.post("/api/import",{"csv":raw,"dry_run":False})["inserted"],1)
        self.assertEqual(self.post("/api/import",{"csv":raw,"dry_run":False})["unchanged"],1)
        state=self.post("/api/scan",{})
        self.assertEqual(next(r for r in state["snapshot"]["rows"] if r["reference"]=="CSV-100")["status"],"MISSING")
        self.assertEqual(self.post("/api/recover",{"reference":"CSV-100"})["receipt"]["status"],"RECOVERED")
