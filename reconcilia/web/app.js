"use strict";
const $ = (id) => document.getElementById(id);
let session = "",
  snapshot = null,
  audit = [],
  selected = null,
  pendingCsv = null,
  previewed = false,
  busy = false, jobs = [], batches = [];
const labels = {
  MATCHED: "Conciliado",
  MISSING: "Recuperable",
  MISMATCH: "Diferencia",
  DUPLICATE: "Duplicado",
  NOT_SENT: "Pendiente de envío",
  ORPHAN: "Sólo en ERP",
};
const events = {
  SCAN_COMPLETE: "Conciliación completada",
  SCAN_FAILED: "Consulta pendiente",
  RECOVERY_STARTED: "Recuperación iniciada",
  RECOVERY_COMPLETE: "Recuperación confirmada",
  RECOVERY_ALREADY_MATCHED: "Pedido conciliado",
  RECOVERY_BLOCKED: "Revisión requerida",
  RECOVERY_FAILED: "Recuperación pendiente",
  RETRY: "Reintento programado",
  IMPORT_PREVIEW: "Prevalidación de lote",
  IMPORT_COMMIT: "Migración confirmada",
  ROLLBACK_PREVIEW: "Prevalidación de reversión",
  ROLLBACK_COMMIT: "Reversión registrada",
};
const money = (x) =>
  x
    ? new Intl.NumberFormat("es-AR", {
        style: "currency",
        currency: x.currency,
        currencyDisplay: "code",
      }).format(x.amount_minor / 100)
    : "—";
const date = (x) =>
  new Intl.DateTimeFormat("es-AR", {
    dateStyle: "short",
    timeStyle: "medium",
  }).format(new Date(x));
function el(tag, text, cls) {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  if (cls) n.className = cls;
  return n;
}
function notice(text, alert = false) {
  $("notice").textContent = text;
  $("notice").classList.toggle("alert", alert);
}
async function api(path, data) {
  const response = await fetch(
    path,
    data === undefined
      ? {}
      : {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRF-Token": session,
          },
          body: JSON.stringify(data),
        },
  );
  if (!response.ok) {
    let message;
    try {
      message = (await response.json()).error;
    } catch {}
    throw new Error(message || "No se pudo completar la operación.");
  }
  return response.json();
}
function setBusy(value) {
  busy = value;
  $("scan").disabled = value;
  $("etl-initial").disabled = value;
  $("etl-incremental").disabled = value;
  $("preview").disabled = value || !pendingCsv;
  $("import").disabled = value || !previewed;
  renderRows();
  renderOperations();
}
function update(state) {
  snapshot = state.snapshot;
  audit = state.audit || [];
  jobs = state.jobs || [];
  batches = state.batches || [];
  const etl=state.etl, sums=$("etl-sums"), rejects=$("etl-rejects");
  sums.replaceChildren(); rejects.replaceChildren();
  if (etl) {
    $("etl-summary").textContent="Corrida #"+etl.id+" · "+(etl.status==="COMPLETED"?"Completada":"En curso")+" · Origen: "+etl.source+
      " · Cargados: "+etl.loaded+" · Rechazados: "+etl.rejected+" · Control: "+(etl.balanced?"cuadra":"revisar")+
      " · Reintentos 429: "+etl.rate_limits+" · Archivos: "+etl.files.map(f=>f.name+" ("+f.encoding+")").join(", ");
    for (const [currency,amounts] of Object.entries(etl.sums)) {
      const tr=el("tr"); tr.append(el("td",currency),el("td",amounts.source),el("td",amounts.loaded),el("td",amounts.rejected)); sums.append(tr);
    }
    for (const row of etl.rejects) {
      const tr=el("tr"); tr.append(el("td",row.source),el("td",row.location||row.locator),el("td",row.reason)); rejects.append(tr);
    }
  }
  const m = state.metrics || {}, last = m.latest;
  $("monitoring").textContent = last ?
    last.references.toLocaleString("es-AR")+" referencias · "+last.duration_ms.toLocaleString("es-AR")+" ms · "+
    last.references_per_second.toLocaleString("es-AR")+" referencias/s · "+
    (m.scans.COMPLETED||0)+" cortes completados · "+(m.scans.FAILED||0)+" cortes pendientes" :
    "Generá una conciliación para registrar las métricas.";
  const map = $("mapping"); map.replaceChildren();
  for (const [field,crm] of Object.entries((state.mapping||{}).crm||{})) {
    const tr=el("tr");
    tr.append(el("td",field),el("td",crm),el("td",state.mapping.erp[field]));
    map.append(tr);
  }
  render();
  if (state.receipt) {
    let r = state.receipt;
    notice(
      r.status === "RECOVERED"
        ? r.reference + " · recepción confirmada en el ERP."
        : r.status === "ALREADY_MATCHED"
          ? r.reference + " · ya está conciliado."
          : r.reference + " · queda en revisión.",
      !["RECOVERED", "ALREADY_MATCHED"].includes(r.status),
    );
  }
}
function render() {
  if (!snapshot) return;
  const c = snapshot.counts;
  $("matched").textContent = c.MATCHED;
  $("missing").textContent = c.MISSING;
  $("review").textContent = c.MISMATCH + c.DUPLICATE + c.ORPHAN + c.NOT_SENT;
  $("total").textContent = snapshot.rows.length;
  $("scan-date").textContent = date(snapshot.created_at);
  $("snapshot-id").textContent = "Corte #" + snapshot.id;
  renderRows();
  renderDetails();
  renderAudit();
  renderOperations();
}
function renderRows() {
  if (!snapshot) return;
  const q = $("query").value.toUpperCase(),
    f = $("filter").value;
  const rows = snapshot.rows.filter(
    (r) => (!f || r.status === f) && r.reference.toUpperCase().includes(q),
  );
  const list = $("orders");
  list.replaceChildren();
  for (const r of rows) {
    const tr = el("tr"),
      ref = el("td"),
      button = el("button", r.reference, "ref-button");
    button.type = "button";
    button.onclick = () => {
      selected = r.reference;
      renderDetails();
    };
    ref.append(button);
    tr.append(ref);
    tr.append(
      el(
        "td",
        r.source.length === 1
          ? money(r.source[0])
          : r.source.length + " registro(s)",
      ),
    );
    tr.append(
      el(
        "td",
        r.destination.length === 1
          ? money(r.destination[0])
          : r.destination.length + " registro(s)",
      ),
    );
    const status = el("td");
    status.append(
      el("span", labels[r.status] || r.status, "status " + r.status),
    );
    tr.append(status);
    const action = el("td");
    if (r.recoverable) {
      const b = el("button", "Recuperar", "smallbutton");
      b.disabled = busy;
      b.onclick = () => recover(r.reference);
      action.append(b);
    } else {
      const b = el("button", "Ver detalle", "smallbutton");
      b.onclick = () => {
        selected = r.reference;
        renderDetails();
      };
      action.append(b);
    }
    tr.append(action);
    list.append(tr);
  }
  if (!rows.length) {
    const tr = el("tr"),
      td = el("td", "Sin referencias para este filtro.");
    td.colSpan = 5;
    tr.append(td);
    list.append(tr);
  }
  $("table-count").textContent =
    rows.length + " de " + snapshot.rows.length + " referencias";
}
function renderDetails() {
  const d = $("detail"),
    r = snapshot && snapshot.rows.find((r) => r.reference === selected);
  d.replaceChildren();
  if (!r) {
    d.append(el("p", "Seleccioná un pedido para revisar sus campos."));
    return;
  }
  d.append(
    el("h2", r.reference),
    el("span", labels[r.status], "status " + r.status),
  );
  let fields = el("div", undefined, "detail-fields");
  for (const [name, items] of [
    ["Origen CRM", r.source],
    ["Destino ERP", r.destination],
  ]) {
    let x = el("div", undefined, "detail-card");
    x.append(el("label", name), el("strong", items.length + " registro(s)"));
    fields.append(x);
  }
  d.append(fields);
  for (const [name, items] of [
    ["Origen CRM", r.source],
    ["Destino ERP", r.destination],
  ]) {
    let block = el("div", undefined, "detail-item");
    block.append(el("h3", name));
    if (!items.length) block.append(el("p", "Sin registro asociado."));
    for (const order of items) {
      let dl = el("dl");
      for (const [k, v] of [
        ["Registro", order.record_id],
        ["Cliente", order.customer_ref],
        ["Importe", money(order)],
        ["Moneda", order.currency],
        [
          "Estado",
          {
            SENT: "Enviado",
            RECEIVED: "Recibido",
            DRAFT: "Borrador",
            CANCELLED: "Cancelado",
          }[order.status] || order.status,
        ],
      ])
        dl.append(el("dt", k), el("dd", v));
      block.append(dl);
    }
    d.append(block);
  }
  if (r.differences.length) {
    const fields = el("div", undefined, "detail-item");
    fields.append(
      el("h3", "Campos para revisión"),
      el(
        "p",
        r.differences
          .map(
            (x) =>
              ({
                amount_minor: "Importe",
                customer_ref: "Cliente",
                currency: "Moneda",
                status: "Estado",
              })[x] || x,
          )
          .join(", "),
      ),
    );
    d.append(fields);
  }
  if (r.recoverable) {
    const b = el("button", "Recuperar pedido", "button primary");
    b.disabled = busy;
    b.onclick = () => recover(r.reference);
    d.append(el("div", undefined, "detail-item"), b);
  }
}
function renderAudit() {
  const list = $("audit");
  list.replaceChildren();
  for (const event of audit) {
    const tr = el("tr");
    tr.append(
      el("td", date(event.created_at)),
      el("td", event.reference || "Corte general"),
      el("td", events[event.event] || event.event),
      el(
        "td",
        Object.entries(event.detail || {})
          .map(
            ([k, v]) =>
              k + ": " + (typeof v === "object" ? JSON.stringify(v) : v),
          )
          .join(" · "),
      ),
    );
    list.append(tr);
  }
}
function renderOperations() {
  const jobBody = $("jobs"), batchBody = $("batches");
  jobBody.replaceChildren();
  batchBody.replaceChildren();
  const status = {QUEUED:"En cola", RUNNING:"Procesando", COMPLETED:"Completado",
    FAILED:"Revisión pendiente", BLOCKED:"Revisión requerida"};
  for (const job of jobs) {
    const tr = el("tr");
    tr.append(el("td","#"+job.id),el("td",job.reference),
      el("td",status[job.status] || job.status),el("td",job.runs),
      el("td",job.receipt ? "#" + (job.receipt.id || "—") + " · " + (job.receipt.status || "") : "Pendiente"));
    jobBody.append(tr);
  }
  for (const batch of batches) {
    const tr = el("tr"), action = el("td");
    const button = el("button","Prevalidar reversión","smallbutton");
    button.disabled = busy || batch.status === "REVERSED";
    button.onclick = () => rollback(batch.id);
    action.append(button);
    tr.append(el("td",batch.id.slice(0,12)),el("td",batch.created_at),
      el("td",batch.inserted),el("td",batch.status==="REVERSED"?"Revertido":"Confirmado"),action);
    batchBody.append(tr);
  }
  for (const [body, count, message] of [[jobBody,jobs.length,"Los trabajos aparecerán aquí."],
    [batchBody,batches.length,"Los lotes confirmados aparecerán aquí."]]) {
    if (!count) { const tr=el("tr"),td=el("td",message); td.colSpan=5; tr.append(td); body.append(tr); }
  }
}
async function rollback(batch_id) {
  if (busy) return;
  setBusy(true);
  try {
    const preview=await api("/api/rollback",{batch_id,dry_run:true});
    if (!window.confirm("¿Revertir " + preview.would_remove + " registros incorporados por este lote?")) return;
    const result=await api("/api/rollback",{batch_id,dry_run:false});
    update(await api("/api/state"));
    notice("Reversión confirmada · "+result.removed+" registros retirados del CRM.");
  } catch(e) { notice(e.message,true); }
  finally { setBusy(false); renderOperations(); }
}
async function recover(reference) {
  if (
    busy ||
    !window.confirm(
      "¿Recuperar " +
        reference +
        " en el ERP de laboratorio? La referencia se verificará antes de escribir.",
    )
  )
    return;
  setBusy(true);
  selected = reference;
  notice("Validando y recuperando " + reference + "…");
  try {
    const job = await api("/api/jobs", {reference, request_id: crypto.randomUUID()});
    update(await api("/api/state"));
    notice(reference + " · trabajo #" + job.id + " registrado en la cola.");
  } catch (e) {
    notice(e.message, true);
  } finally {
    setBusy(false);
    renderDetails();
  }
}
async function runETL(version) {
  if(busy) return;
  setBusy(true);
  notice("Procesando fuentes y confirmando el checkpoint…");
  try { update(await api("/api/etl/run",{version})); notice("Informe ETL disponible."); }
  catch(e) { notice(e.message,true); }
  finally {setBusy(false);}
}
$("etl-initial").onclick=()=>runETL(1);
$("etl-incremental").onclick=()=>runETL(2);
$("scan").onclick = async () => {
  setBusy(true);
  notice("Consultando CRM y ERP…");
  try {
    update(await api("/api/scan", {}));
    notice(
      "Conciliación actualizada. Los pedidos quedan agrupados por referencia.",
    );
  } catch (e) {
    notice(e.message, true);
  } finally {
    setBusy(false);
  }
};
$("query").oninput = renderRows;
$("filter").onchange = renderRows;
$("csv-file").onchange = async () => {
  const file = $("csv-file").files[0];
  previewed = false;
  pendingCsv = null;
  $("import-result").textContent = "Seleccioná un archivo válido.";
  if (file && file.size <= 1024 * 1024) {
    pendingCsv = await file.text();
    $("import-result").textContent = file.name + " · listo para prevalidación.";
  } else if (file) {
    $("import-result").textContent = "El lote excede 1 MiB.";
  }
  setBusy(false);
};
$("preview").onclick = async () => {
  if (!pendingCsv) return;
  setBusy(true);
  try {
    const r = await api("/api/import", { csv: pendingCsv, dry_run: true });
    previewed = true;
    $("import-result").textContent =
      r.accepted +
      " registros validados · " +
      r.would_insert +
      " por incorporar · " +
      r.unchanged +
      " existentes.";
  } catch (e) {
    previewed = false;
    $("import-result").textContent = e.message;
  } finally {
    setBusy(false);
  }
};
$("import").onclick = async () => {
  if (
    !previewed ||
    !window.confirm(
      "¿Confirmar migración del lote validado al CRM de laboratorio?",
    )
  )
    return;
  setBusy(true);
  try {
    const r = await api("/api/import", { csv: pendingCsv, dry_run: false });
    previewed = false;
    pendingCsv = null;
    $("csv-file").value = "";
    $("import-result").textContent =
      r.inserted + " registros incorporados · " + r.unchanged + " existentes.";
    update(await api("/api/scan", {}));
    notice("Lote importado y conciliación actualizada.");
  } catch (e) {
    $("import-result").textContent = e.message;
  } finally {
    setBusy(false);
  }
};
(async () => {
  try {
    session = (await api("/api/session")).token;
    update(await api("/api/state"));
    setInterval(async () => {
      if (!busy && jobs.some(j => ["QUEUED","RUNNING"].includes(j.status))) {
        try { update(await api("/api/state")); } catch(e) { notice(e.message,true); }
      }
    }, 700);
    notice(
      "Servicios conectados. Seleccioná Conciliar ahora para generar un nuevo corte.",
    );
  } catch (e) {
    notice(e.message, true);
  }
})();
