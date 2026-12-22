from collections import Counter
import csv
import hashlib
import io
import threading
import time
from reconcilia.model import Order, STATUS, reconcile
from reconcilia.providers import ProviderError

def csv_safe(value):
    text=str(value)
    return "'"+text if text.startswith(("=","+","-","@","\t","\r")) else text

class ReconciliationService:
    def __init__(self,crm,erp,store,max_attempts=3,retry_delay=0.025):
        self.crm,self.erp,self.store=crm,erp,store
        self.max_attempts=max(1,min(int(max_attempts),5))
        self.retry_delay=retry_delay
        self.lock=threading.RLock()

    def _compare(self):
        return reconcile(self.crm.orders(),self.erp.orders())

    def scan(self):
        with self.lock:
            started=time.perf_counter()
            try: rows=self._compare()
            except ProviderError as ex:
                self.store.log("SCAN_FAILED",detail={"message":str(ex)})
                self.store.scan_metric("FAILED",(time.perf_counter()-started)*1000,0)
                raise
            counts=Counter(r["status"] for r in rows)
            result=self.store.snapshot(rows,{k:counts.get(k,0) for k in STATUS})
            self.store.scan_metric("COMPLETED",(time.perf_counter()-started)*1000,len(rows))
            return result

    def _row(self,reference):
        return next((r for r in self._compare() if r["reference"]==reference),None)

    def recover(self,reference):
        with self.lock:
            try: row=self._row(reference)
            except ProviderError as exc:
                return self.store.recovery(reference,"FAILED",0,{"reason":str(exc)})
            if not row or row["status"] not in ("MISSING","MATCHED"):
                return self.store.recovery(reference,"BLOCKED",0,{"reason":row["status"] if row else "UNKNOWN"})
            if row["status"]=="MATCHED":
                return self.store.recovery(reference,"ALREADY_MATCHED",0,{"reason":"El pedido ya está conciliado."})
            source=Order.from_dict(row["source"][0])
            key="reconcilia-v1-"+hashlib.sha256(reference.encode()).hexdigest()
            self.store.log("RECOVERY_STARTED",reference,{"key":key,"source_record":source.record_id})
            for attempt in range(1,self.max_attempts+1):
                try:
                    saved=self.erp.create(source,key)
                    follow=self._row(reference)
                    if not follow or follow["status"]!="MATCHED":
                        return self.store.recovery(reference,"FAILED",attempt,{"reason":"Confirmación posterior no conciliada."})
                    return self.store.recovery(reference,"RECOVERED",attempt,{"erp_record":saved.record_id,"key":key,"verification":"MATCHED"})
                except ProviderError as ex:
                    try: current=self._row(reference)
                    except ProviderError: current=None
                    if current and current["status"]=="MATCHED":
                        return self.store.recovery(reference,"RECOVERED",attempt,{"erp_record":current["destination"][0]["record_id"],"key":key,"verification":"MATCHED","reconciled_after_error":True})
                    if current and current["status"] not in ("MISSING","MATCHED"):
                        return self.store.recovery(reference,"BLOCKED",attempt,{"reason":current["status"]})
                    if not ex.transient or attempt==self.max_attempts:
                        return self.store.recovery(reference,"FAILED",attempt,{"reason":str(ex)})
                    self.store.log("RETRY",reference,{"attempt":attempt,"status":ex.status})
                    time.sleep(self.retry_delay*2**(attempt-1))

    def export_csv(self):
        snapshot=self.store.latest() or self.scan()
        output=io.StringIO(newline="")
        writer=csv.writer(output)
        writer.writerow(["reference","status","crm_count","erp_count","crm_amount_minor","erp_amount_minor","currency","differences","snapshot_id"])
        for row in snapshot["rows"]:
            a,b=row["source"],row["destination"]
            writer.writerow([csv_safe(row["reference"]),row["status"],len(a),len(b),
                a[0]["amount_minor"] if len(a)==1 else "",b[0]["amount_minor"] if len(b)==1 else "",
                (a or b)[0]["currency"],";".join(row["differences"]),snapshot["id"]])
        return output.getvalue()
