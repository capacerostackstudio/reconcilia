import json
import re
from reconcilia.model import Order, ValidationError

class Mapping:
    def __init__(self, fields=None):
        canonical = set(Order.__dataclass_fields__)
        if fields is None:
            fields = {k:k for k in Order.__dataclass_fields__}
        if (not isinstance(fields,dict) or set(fields)!=canonical
            or any(not isinstance(v,str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}",v)
                   for v in fields.values()) or len(set(fields.values()))!=len(canonical)):
            raise ValidationError("El mapa requiere seis nombres de campo XML/JSON válidos y únicos.")
        self.fields=dict(fields)

    def encode(self, order):
        return {self.fields[k]:v for k,v in order.as_dict().items()}

    def decode(self, data, xml=False):
        if not isinstance(data,dict) or set(data)!=set(self.fields.values()):
            raise ValidationError("Campos externos incompatibles con el mapa.")
        canonical={k:data[v] for k,v in self.fields.items()}
        if xml:
            try: canonical["amount_minor"]=int(canonical["amount_minor"])
            except (TypeError,ValueError) as exc: raise ValidationError("Importe SOAP inválido.") from exc
        return Order.from_dict(canonical)

def load_profile(path=None):
    if path is None:
        return Mapping(),Mapping()
    with open(path,encoding="utf-8") as f:
        profile=json.load(f)
    if not isinstance(profile,dict) or set(profile)!={"crm","erp"}:
        raise ValidationError("El perfil requiere exactamente los mapas crm y erp.")
    return Mapping(profile["crm"]),Mapping(profile["erp"])
