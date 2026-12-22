import tempfile
import unittest
from pathlib import Path
from reconcilia.app import start_workspace
from reconcilia.model import Order, ValidationError
from reconcilia.providers import DemoCRM, DemoERP, CRMClient, ERPClient, start_provider
from reconcilia.store import Store
from reconcilia.service import ReconciliationService

class MappingAndScaleTests(unittest.TestCase):
    def test_alternate_rest_soap_mapping_and_paged_scan(self):
        from reconcilia.mapping import Mapping
        fields = list(Order.__dataclass_fields__)
        crm_map = Mapping({k:"crm_"+k for k in fields})
        erp_map = Mapping({k:"erp_"+k for k in fields})
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            rows = [Order(f"C{i}",f"P{i:04}", "CLIENT",i,"ARS","SENT") for i in range(2101)]
            crm = DemoCRM(root/"crm.db",rows,mapping=crm_map)
            erp = DemoERP(root/"erp.db",[Order(f"E{i}",f"P{i:04}","CLIENT",i,"ARS","RECEIVED") for i in range(2099)],mapping=erp_map)
            cs,cu = start_provider(crm)
            es,eu = start_provider(erp)
            try:
                service=ReconciliationService(CRMClient(cu,mapping=crm_map),ERPClient(eu,mapping=erp_map),Store(root/"control.db"))
                result=service.scan()
                self.assertEqual(result["counts"]["MATCHED"],2099)
                self.assertEqual(result["counts"]["MISSING"],2)
                self.assertEqual(service.recover("P2100")["status"],"RECOVERED")
                self.assertEqual(service.scan()["counts"]["MATCHED"],2100)
                metrics=service.store.metrics()
                self.assertEqual(metrics["latest"]["references"],2101)
                self.assertGreater(metrics["latest"]["duration_ms"],0)
                self.assertGreater(metrics["latest"]["references_per_second"],0)
            finally:
                for server in (cs,es):
                    server.shutdown();server.server_close()

    def test_mapping_rejects_incomplete_and_colliding_fields(self):
        from reconcilia.mapping import Mapping
        with self.assertRaises(ValidationError):
            Mapping({"reference":"ref"})
        with self.assertRaises(ValidationError):
            Mapping({k:"same" for k in Order.__dataclass_fields__})
