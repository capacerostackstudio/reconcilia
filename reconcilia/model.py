from dataclasses import asdict, dataclass
from collections import defaultdict
import re

class ValidationError(ValueError):
    pass

STATUS = ("MATCHED", "MISSING", "MISMATCH", "DUPLICATE", "NOT_SENT", "ORPHAN")
CURRENCIES = frozenset(("ARS", "USD", "EUR", "BRL", "MXN", "CLP", "COP", "CRC"))
FIELDS = ("customer_ref", "amount_minor", "currency")
ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")

@dataclass(frozen=True)
class Order:
    record_id: str
    reference: str
    customer_ref: str
    amount_minor: int
    currency: str
    status: str

    def __post_init__(self):
        for name in ("record_id", "reference", "customer_ref"):
            if not isinstance(getattr(self,name), str) or not ID.fullmatch(getattr(self,name)):
                raise ValidationError(f"Identificador inválido: {name}")
        if type(self.amount_minor) is not int or not 0 <= self.amount_minor <= 10**12:
            raise ValidationError("Importe inválido; use unidades monetarias menores enteras.")
        if self.currency not in CURRENCIES:
            raise ValidationError("Moneda no admitida.")
        if self.status not in ("SENT", "DRAFT", "RECEIVED", "CANCELLED"):
            raise ValidationError("Estado de origen inválido.")

    @classmethod
    def from_dict(cls, value):
        if not isinstance(value, dict) or set(value) != set(cls.__dataclass_fields__):
            raise ValidationError("El registro no coincide con el esquema de pedidos.")
        return cls(**value)

    def as_dict(self):
        return asdict(self)

def differences(source, destination):
    return [name for name in FIELDS if getattr(source, name) != getattr(destination, name)]

def reconcile(source, destination):
    left, right = defaultdict(list), defaultdict(list)
    for o in source:
        left[o.reference].append(o)
    for o in destination:
        right[o.reference].append(o)
    rows = []
    for key in sorted(left.keys() | right.keys()):
        a, b = left[key], right[key]
        delta = []
        if len(a)>1 or len(b)>1:
            status="DUPLICATE"
        elif not a:
            status="ORPHAN"
        elif a[0].status != "SENT":
            status="NOT_SENT" if not b else "MISMATCH"
            if b: delta=["status"]
        elif not b:
            status="MISSING"
        else:
            delta=differences(a[0],b[0])
            status="MISMATCH" if delta else "MATCHED"
        rows.append({"reference":key, "status":status,
                     "source":[x.as_dict() for x in a],
                     "destination":[x.as_dict() for x in b], "differences":delta,
                     "recoverable":status=="MISSING"})
    return rows
