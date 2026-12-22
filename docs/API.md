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
