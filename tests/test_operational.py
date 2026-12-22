import unittest
import time
import urllib.error
from tests import test_web

class OperationalTests(unittest.TestCase):
    setUp = test_web.WebTests.setUp
    tearDown = test_web.WebTests.tearDown
    get_json = test_web.WebTests.get_json
    post = test_web.WebTests.post

    def wait_job(self, job_id):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            job = next(j for j in self.get_json("/api/state")["jobs"] if j["id"] == job_id)
            if job["status"] in ("COMPLETED", "FAILED", "BLOCKED"):
                return job
            time.sleep(.03)
        self.fail("El trabajo no llegó a estado terminal.")

    def test_queue_deduplicates_submission_and_recovers_real_order(self):
        payload = {"reference":"PED-1005", "request_id":"recovery-001"}
        first = self.post("/api/jobs", payload)
        second = self.post("/api/jobs", payload)
        self.assertEqual(first["id"], second["id"])
        job = self.wait_job(first["id"])
        self.assertEqual(job["status"], "COMPLETED")
        self.assertEqual(job["receipt"]["attempts"], 3)
        self.assertEqual(self.get_json("/api/state")["snapshot"]["counts"]["MISSING"], 2)
        with self.assertRaises(urllib.error.HTTPError):
            self.post("/api/jobs", {"reference":"PED-1007", "request_id":"recovery-001"})

    def test_batch_rollback_preserves_existing_and_rejects_propagated(self):
        raw = "record_id,reference,customer_ref,amount_minor,currency,status\nCRM-001,PED-1001,CLI-001,159900,ARS,SENT\nCSV-101,CSV-101,CL-100,35000,ARS,SENT\n"
        batch = self.post("/api/import", {"csv":raw,"dry_run":False})
        self.assertEqual(batch["inserted"], 1)
        self.assertEqual(batch["unchanged"], 1)
        preview = self.post("/api/rollback", {"batch_id":batch["batch_id"],"dry_run":True})
        self.assertEqual(preview["would_remove"], 1)
        result = self.post("/api/rollback", {"batch_id":batch["batch_id"],"dry_run":False})
        self.assertEqual(result["removed"],1)
        self.assertEqual(self.post("/api/rollback", {"batch_id":batch["batch_id"],"dry_run":False})["removed"],0)
        refs = {r["reference"] for r in self.get_json("/api/state")["snapshot"]["rows"]}
        self.assertIn("PED-1001",refs)
        self.assertNotIn("CSV-101",refs)
        batch2 = self.post("/api/import", {"csv":raw,"dry_run":False})
        self.post("/api/recover", {"reference":"CSV-101"})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.post("/api/rollback", {"batch_id":batch2["batch_id"],"dry_run":False})
        self.assertEqual(cm.exception.code,409)
        self.assertIn("CSV-101",{r["reference"] for r in self.get_json("/api/state")["snapshot"]["rows"]})

    def test_interrupted_job_reopens_without_duplicate_erp_write(self):
        from pathlib import Path
        from reconcilia.app import start_workspace
        self.runtime.queue.close()
        job = self.runtime.queue.enqueue("PED-1004", "interrupted-001")
        self.assertEqual(self.runtime.queue.claim()["id"], job["id"])
        self.assertEqual(self.runtime.service.recover("PED-1004")["status"], "RECOVERED")
        self.runtime.close()
        self.runtime = start_workspace(Path(self.tmp.name), port=0)
        self.base = self.runtime.url
        self.token = self.get_json("/api/session")["token"]
        result = self.wait_job(job["id"])
        self.assertEqual(result["runs"],2)
        self.assertEqual(result["receipt"]["status"],"ALREADY_MATCHED")
        self.assertEqual(sum(o.reference=="PED-1004" for o in self.runtime.service.erp.orders()),1)

    def test_workspace_excludes_second_worker(self):
        from pathlib import Path
        from reconcilia.app import start_workspace
        with self.assertRaises(RuntimeError):
            start_workspace(Path(self.tmp.name), port=0)
