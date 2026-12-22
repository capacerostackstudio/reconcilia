import xml.etree.ElementTree as ET
from reconcilia.model import Order, CURRENCIES

NS="urn:reconcilia:erp:v1"
WSDL="http://schemas.xmlsoap.org/wsdl/"
XSD="http://www.w3.org/2001/XMLSchema"
SOAP_BINDING="http://schemas.xmlsoap.org/wsdl/soap/"
STATES=["SENT","DRAFT","RECEIVED","CANCELLED"]

def openapi(mapping,base):
    properties={}
    for field,name in mapping.fields.items():
        if field=="amount_minor":
            schema={"type":"integer","minimum":0,"maximum":10**12}
        elif field=="currency":
            schema={"type":"string","enum":sorted(CURRENCIES)}
        elif field=="status":
            schema={"type":"string","enum":STATES}
        else:
            schema={"type":"string","pattern":"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$"}
        properties[name]=schema
    error={"description":"Solicitud fuera del contrato o volumen que requiere paginación",
           "content":{"application/json":{"schema":{"type":"object","properties":{"error":{"type":"string"}},"required":["error"]}}}}
    def response(description,schema):
        return {"description":description,"content":{"application/json":{"schema":schema}}}
    order_schema={"type":"object","additionalProperties":False,
                  "required":list(properties),"properties":properties}
    page_schema={"type":"object","required":["orders"],"properties":{
        "orders":{"type":"array","maxItems":1000,"items":{"$ref":"#/components/schemas/Order"}}}}
    list_operation={"operationId":"listOrders","summary":"Consultar pedidos de origen",
        "parameters":[{"name":"offset","in":"query","schema":{"type":"integer","minimum":0,"maximum":1000000,"default":0}},
                      {"name":"limit","in":"query","schema":{"type":"integer","minimum":1,"maximum":1000,"default":1000}}],
        "responses":{"200":response("Página de pedidos",page_schema),"400":error,"403":error,"413":error}}
    health_schema={"type":"object","required":["ready"],"properties":{"ready":{"type":"boolean"}}}
    return {"openapi":"3.0.3","info":{"title":"Reconcilia CRM REST","version":"1.0.0"},
            "servers":[{"url":base}],
            "paths":{"/api/v1/orders":{"get":list_operation},
                     "/health":{"get":{"operationId":"health","responses":{"200":response("Servicio disponible",health_schema)}}}},
            "components":{"schemas":{"Order":order_schema}}}

def wsdl(mapping,base):
    for prefix,namespace in [("wsdl",WSDL),("xsd",XSD),("soap",SOAP_BINDING)]:
        ET.register_namespace(prefix,namespace)
    def sub(parent,namespace,tag,**attributes):
        return ET.SubElement(parent,f"{{{namespace}}}{tag}",attributes)
    root=ET.Element(f"{{{WSDL}}}definitions",{"name":"ReconciliaERP","targetNamespace":NS,"xmlns:tns":NS})
    types=sub(root,WSDL,"types")
    schema=sub(types,XSD,"schema",targetNamespace=NS,elementFormDefault="qualified")
    order=sub(schema,XSD,"complexType",name="OrderType")
    seq=sub(order,XSD,"sequence")
    for field in Order.__dataclass_fields__:
        sub(seq,XSD,"element",name=mapping.fields[field],type="xsd:long" if field=="amount_minor" else "xsd:string")
    operations={"ListOrders":[],"ListOrdersPage":[("Offset","xsd:nonNegativeInteger"),("Limit","xsd:positiveInteger")],
                "CreateOrder":[("IdempotencyKey","xsd:string"),("Order","tns:OrderType")]}
    for op,fields in operations.items():
        for suffix in ("","Response"):
            name=op+suffix
            element=sub(schema,XSD,"element",name=name)
            complex_type=sub(element,XSD,"complexType")
            sequence=sub(complex_type,XSD,"sequence")
            if suffix:
                sub(sequence,XSD,"element",name="Order",type="tns:OrderType",
                    minOccurs="1" if op=="CreateOrder" else "0",maxOccurs="1" if op=="CreateOrder" else "1000")
            else:
                for field,kind in fields:
                    sub(sequence,XSD,"element",name=field,type=kind)
            message=sub(root,WSDL,"message",name=name+"Message")
            sub(message,WSDL,"part",name="parameters",element="tns:"+name)
    port_type=sub(root,WSDL,"portType",name="ERPPortType")
    binding=sub(root,WSDL,"binding",name="ERPBinding",type="tns:ERPPortType")
    sub(binding,SOAP_BINDING,"binding",style="document",transport="http://schemas.xmlsoap.org/soap/http")
    for op in operations:
        operation=sub(port_type,WSDL,"operation",name=op)
        sub(operation,WSDL,"input",message="tns:"+op+"Message")
        sub(operation,WSDL,"output",message="tns:"+op+"ResponseMessage")
        bound=sub(binding,WSDL,"operation",name=op)
        sub(bound,SOAP_BINDING,"operation",soapAction=NS+"/"+op)
        for direction in ("input","output"):
            sub(sub(bound,WSDL,direction),SOAP_BINDING,"body",use="literal")
    service=sub(root,WSDL,"service",name="ERPService")
    port=sub(service,WSDL,"port",name="ERPPort",binding="tns:ERPBinding")
    sub(port,SOAP_BINDING,"address",location=base+"/soap")
    return ET.tostring(root,encoding="utf-8",xml_declaration=True)
