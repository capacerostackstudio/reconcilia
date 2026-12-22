import json
import unittest
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory
from reconcilia.app import start_workspace

class PublishedContractsTests(unittest.TestCase):
    def test_runtime_documents_match_active_provider_mapping(self):
        with TemporaryDirectory() as d:
            app=start_workspace(Path(d),port=0,mapping_path=Path("examples/mapping.json"))
            try:
                crm=app.service.crm.base
                erp=app.service.erp.base
                spec=json.load(urllib.request.urlopen(crm+"/openapi.json"))
                props=spec["components"]["schemas"]["Order"]["properties"]
                actual=json.load(urllib.request.urlopen(crm+"/api/v1/orders?offset=0&limit=1"))["orders"][0]
                self.assertEqual(set(props),set(actual))
                self.assertEqual(spec["servers"][0]["url"],crm)
                root=ET.fromstring(urllib.request.urlopen(erp+"/soap?wsdl").read())
                ns={"wsdl":"http://schemas.xmlsoap.org/wsdl/","xsd":"http://www.w3.org/2001/XMLSchema","soap":"http://schemas.xmlsoap.org/wsdl/soap/"}
                types=root.find("wsdl:types/xsd:schema",ns)
                self.assertEqual({n.attrib["name"] for n in types.findall("xsd:complexType[@name='OrderType']/xsd:sequence/xsd:element",ns)},
                                 set(app.service.erp.mapping.fields.values()))
                self.assertEqual(root.find("wsdl:service/wsdl:port/soap:address",ns).attrib["location"],erp+"/soap")
                self.assertEqual({op.attrib["name"] for op in root.findall("wsdl:portType/wsdl:operation",ns)},{"ListOrders","ListOrdersPage","CreateOrder"})
            finally:
                app.close()
