# Contratos de integración

## Pedido v1

| Campo | Tipo | Ejemplo |
|---|---|---|
| record_id | identificador de proveedor único | CRM-004 |
| reference | referencia comercial | PED-1004 |
| customer_ref | identificador de cliente | CLI-004 |
| amount_minor | entero, 0 a 10^12 | 182000 |
| currency | moneda admitida | ARS |
| status | SENT, DRAFT, RECEIVED, CANCELLED | SENT |

Todos los importes se almacenan como enteros en unidades monetarias menores para conservar precisión.

## CRM REST

`GET /api/v1/orders` devuelve JSON `{"orders":[...]}`. El adaptador valida cada pedido contra el contrato v1.

## ERP SOAP 1.1

POST `/soap`, Content-Type `text/xml; charset=utf-8`, espacio de nombres `urn:reconcilia:erp:v1`.
- ListOrders: lista de pedidos persistidos.
- CreateOrder: IdempotencyKey y un Order. Devuelve CreateOrderResponse con referencia e identificador de recepción confirmados.

Una clave se vincula a una huella del pedido; las solicitudes repetidas con el mismo contenido retornan el registro existente. Las diferencias de contenido requieren revisión.

## API del panel local

GET /health · GET /api/session · GET /api/state · GET /api/export.csv · GET /api/template.csv
POST /api/scan · POST /api/recover · POST /api/import

Las operaciones POST reciben JSON y comprueban origen y encabezado X-CSRF-Token. El panel publica el token local en /api/session.

- /api/scan: objeto vacío; devuelve snapshot, audit y providers.
- /api/recover: {"reference":"PED-1004"}; devuelve receipt, snapshot y audit.
- /api/import: {"csv":"...", "dry_run":true}; devuelve accepted, would_insert, inserted y unchanged.

Los estados HTTP indican el resultado de transporte; el estado de negocio se verifica en snapshot y receipt.

## Cola de recuperación persistente

`POST /api/jobs` recibe `{"reference":"PED-1005","request_id":"recovery-001"}` y devuelve HTTP 202 con el trabajo persistido. Reutilizar el identificador devuelve el mismo trabajo; vincularlo con otra referencia devuelve HTTP 400. Consultar `GET /api/state` para ver hasta 100 trabajos recientes, con estado, ejecuciones y comprobantes. Un único worker por directorio procesa la cola FIFO; al reiniciar, los trabajos interrumpidos vuelven a estar disponibles. Las recuperaciones utilizan la conciliación y la idempotencia del ERP; los resultados fallidos quedan visibles para revisión y un nuevo trabajo explícito.

## Reversión de importaciones

La confirmación de `POST /api/import` devuelve `batch_id` y registra únicamente los registros nuevos en la misma transacción SQL. `GET /api/state` incluye el historial de lotes. `POST /api/rollback` recibe `{"batch_id":"…","dry_run":true}` para prevalidar, o `dry_run:false` para confirmar. La reversión elimina exclusivamente las filas nuevas intactas del lote, preserva las existentes y conserva el historial. Si algún registro cambió o su referencia ya existe en ERP, toda la operación se conserva y devuelve HTTP 409; la resolución posterior requiere una compensación autorizada en el proveedor ERP, fuera del alcance de este laboratorio. Los controles se verifican nuevamente al confirmar. La repetición de una reversión confirmada retira cero filas.

## Mapeo de campos y monitoreo

El perfil JSON indicado mediante `--mapping examples/mapping.json` define dos mapas biyectivos (CRM JSON y ERP XML), desde los seis nombres canónicos hacia los nombres del proveedor. El adaptador interpreta y emite los campos correspondientes, conservando la validación monetaria, identidad y estados. Si no se indica un perfil, se utilizan los nombres canónicos. El panel muestra la configuración activa.

Los adaptadores consultan páginas de hasta 1.000 registros por solicitud; la lectura comprueba identidades duplicadas y un máximo de 1.000.000 de registros por proveedor. CRM: `GET /api/v1/orders?offset=0&limit=1000`; ERP: operación SOAP `ListOrdersPage` con `Offset` y `Limit`. La consistencia de lectura del laboratorio se apoya en el bloqueo del servicio durante las operaciones de escritura. Un proveedor externo requeriría un contrato de paginación consistente (corte o cursor de versión) antes de migrar datos de producción.

`GET /api/metrics` devuelve los últimos 20 cortes medidos, su duración, referencias, tasa de procesamiento y contadores de resultados de conciliación y recuperación. Las métricas se guardan en SQLite; las duraciones incluyen llamadas a ambos proveedores, comparación y persistencia del corte.

## Contratos descargables

CRM: `/openapi.json` en el proveedor REST; el panel ofrece `/contracts/crm.openapi.json`.
ERP: `/soap?wsdl` en el proveedor SOAP; el panel ofrece `/contracts/erp.wsdl`.
Los contratos se generan desde el perfil activo, con la dirección real loopback. WSDL document/literal documenta las operaciones exitosas; los errores del laboratorio se reportan mediante estados HTTP y JSON. Los límites de negocio, identidad y validación monetaria se verifican también en el adaptador.
