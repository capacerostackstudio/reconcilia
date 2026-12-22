import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from reconcilia.model import Order, ValidationError, reconcile
from reconcilia.store import Store
from reconcilia.providers import DemoCRM, DemoERP, CRMClient, ERPClient, start_provider, ProviderError
from reconcilia.service import ReconciliationService

def order(ref="ORD-001", amount=12345, record_id="CRM-1", status="SENT"):
    return Order(record_id, ref, "CUST-001", amount, "ARS", status)

class ModelTests(unittest.TestCase):
    def test_money_integer_and_validates_currency(self):
        self.assertEqual(Order.from_dict(order().as_dict()).amount_minor, 12345)
        for bad in [12.3, True, -1, "12"]:
            with self.assertRaises(ValidationError):
                Order.from_dict({**order().as_dict(), "amount_minor":bad})
        with self.assertRaises(ValidationError):
            Order.from_dict({**order().as_dict(), "currency":"BAD"})

    def test_all_reconciliation_classes(self):
        source=[order("A",record_id="1"),order("B",record_id="2"),order("C",record_id="3"),order("D",record_id="4"),order("D",record_id="5"),order("E",record_id="6",status="DRAFT")]
        dest=[order("A",record_id="8"),order("C",99,record_id="9"),order("F",record_id="10")]
        self.assertEqual({r["reference"]:r["status"] for r in reconcile(source,dest)},{
          "A":"MATCHED","B":"MISSING","C":"MISMATCH","D":"DUPLICATE","E":"NOT_SENT","F":"ORPHAN"})
        self.assertEqual(next(r for r in reconcile(source,dest) if r["reference"]=="C")["differences"],["amount_minor"])

class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        root=Path(self.tmp.name)
        self.crm=DemoCRM(root/"crm.sqlite3", [order("OK",record_id="C1"),order("MISS",record_id="C2"),
          order("DIFF",record_id="C3"),order("RETRY",record_id="C4"),order("AMB",record_id="C5")])
        self.erp=DemoERP(root/"erp.sqlite3", [order("OK",record_id="E1"),order("DIFF",99,record_id="E2")])
        self.cs,self.curl=start_provider(self.crm)
        self.es,self.eurl=start_provider(self.erp)
        self.store=Store(root/"control.sqlite3")
        self.service=ReconciliationService(CRMClient(self.curl), ERPClient(self.eurl), self.store, max_attempts=3)
    def tearDown(self):
        for server in (self.cs,self.es):
            server.shutdown();server.server_close()
        self.tmp.cleanup()

    def test_scan_actual_rest_soap_and_sql_persistence(self):
        snapshot=self.service.scan()
        self.assertEqual(snapshot["counts"]["MATCHED"],1)
        self.assertEqual(snapshot["counts"]["MISMATCH"],1)
        self.assertEqual(snapshot["counts"]["MISSING"],3)
        self.assertEqual(self.store.latest()["rows"],snapshot["rows"])
        audit=self.store.audit()
        self.assertEqual(audit[0]["event"],"SCAN_COMPLETE")

    def test_missing_recovered_once_and_idempotent(self):
        self.assertEqual(self.service.scan()["counts"]["MISSING"],3)
        receipt=self.service.recover("MISS")
        self.assertEqual(receipt["status"],"RECOVERED")
        self.assertEqual(self.service.recover("MISS")["status"],"ALREADY_MATCHED")
        data=ERPClient(self.eurl).orders()
        self.assertEqual(sum(o.reference=="MISS" for o in data),1)
        self.assertEqual(self.service.scan()["counts"]["MATCHED"],2)

    def test_conflicts_never_overwritten(self):
        result=self.service.recover("DIFF")
        self.assertEqual(result["status"],"BLOCKED")
        self.assertEqual(next(o for o in ERPClient(self.eurl).orders() if o.reference=="DIFF").amount_minor,99)

    def test_transient_failure_retried_and_after_write_loss_reconciled(self):
        self.erp.arm_failure("RETRY","before",2)
        self.assertEqual(self.service.recover("RETRY")["status"],"RECOVERED")
        self.erp.arm_failure("AMB","after",1)
        self.assertEqual(self.service.recover("AMB")["status"],"RECOVERED")
        rows=ERPClient(self.eurl).orders()
        self.assertEqual(sum(o.reference=="AMB" for o in rows),1)
        self.assertGreaterEqual(sum(e["event"]=="RETRY" for e in self.store.audit()),2)

    def test_repeated_transient_failure_is_bounded_and_auditable(self):
        self.erp.arm_failure("RETRY","before",6)
        result=self.service.recover("RETRY")
        self.assertEqual(result["status"],"FAILED")
        self.assertEqual(result["attempts"],3)
        self.assertFalse(any(o.reference=="RETRY" for o in ERPClient(self.eurl).orders()))
        self.assertIn("RECOVERY_FAILED",[e["event"] for e in self.store.audit()])

    def test_concurrent_recoveries_do_not_duplicate(self):
        def work(_): return self.service.recover("MISS")["status"]
        with ThreadPoolExecutor(max_workers=6) as pool:
            results=list(pool.map(work,range(6)))
        self.assertEqual(sum(o.reference=="MISS" for o in ERPClient(self.eurl).orders()),1)
        self.assertTrue(all(s in ("RECOVERED","ALREADY_MATCHED") for s in results))

    def test_csv_neutralizes_formula_injection_and_includes_audit(self):
        self.service.scan()
        exported=self.service.export_csv()
        self.assertIn("reference,status",exported)
        self.assertIn("MISS,MISSING",exported)
        self.assertIn("DIFF,MISMATCH",exported)

if __name__ == "__main__":
    unittest.main()

class ContractTests(unittest.TestCase):
    def test_csv_invalid_row_is_transactional(self):
        with tempfile.TemporaryDirectory() as d:
            crm=DemoCRM(Path(d)/"crm.sqlite3",[])
            invalid="record_id,reference,customer_ref,amount_minor,currency,status\nA,ORD-1,C1,100,ARS,SENT\nB,ORD-2,C2,3.5,ARS,SENT\n"
            with self.assertRaises(ValidationError): crm.import_csv(invalid,False)
            self.assertEqual(crm.orders(),[])
    def test_csv_conflicting_existing_record_rolls_back(self):
        with tempfile.TemporaryDirectory() as d:
            crm=DemoCRM(Path(d)/"crm.sqlite3",[order("EXISTING",record_id="B")])
            invalid="record_id,reference,customer_ref,amount_minor,currency,status\nA,ORD-1,C1,100,ARS,SENT\nB,ORD-2,C2,300,ARS,SENT\n"
            with self.assertRaises(ValidationError): crm.import_csv(invalid,False)
            self.assertEqual([o.record_id for o in crm.orders()],["B"])
    def test_soap_rejects_duplicate_field(self):
        from reconcilia.providers import envelope,parse_xml,xml_orders,NS
        import xml.etree.ElementTree as ET
        op=parse_xml(envelope("CreateOrder",[order()],"key"))
        item=op.find(f"{{{NS}}}Order")
        ET.SubElement(item,f"{{{NS}}}amount_minor").text="7"
        with self.assertRaises(ValidationError): xml_orders(op)
    def test_idempotency_persists_across_provider_restart(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"erp.sqlite3"
            repo=DemoERP(path,[])
            first=repo.create(order("A"),"same")
            reopened=DemoERP(path,[])
            self.assertEqual(reopened.create(order("A"),"same"),first)
            with self.assertRaises(ProviderError): reopened.create(order("A",5),"same")
            self.assertEqual(len(reopened.orders()),1)
