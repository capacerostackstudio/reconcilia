# Evidencia de validación

Fecha: 22/12/2026. Entorno local macOS, Python 3.9.6. Tres servicios HTTP en loopback y SQLite con datos sintéticos.

## Regresión
20 casos de pruebas automatizadas superados (16 de base y 4 operativos):
- Contrato de pedido e importes enteros, seis clases de conciliación.
- REST y SOAP sobre HTTP, persistencia de cortes.
- Recuperación repetida y concurrencia, conservación de discrepancias.
- Reintento acotado, verificación posterior a pérdida de confirmación.
- Validación de CSV y rollback atómico, registro persistente de idempotencia.
- Rechazo de campo SOAP repetido y protección de escrituras del panel.
- Recorrido API del panel e importación con prevalidación.

## Safari — recorrido verificado
Corte inicial: 10 referencias, 3 conciliadas, 3 recuperables y 4 para revisión.

| Referencia | Operación | Intentos | Resultado |
|---|---|---:|---|
| PED-1004 | Recuperación directa | 1 | Conciliado |
| PED-1005 | Recuperación con respuestas HTTP 503 | 3 | Conciliado |
| PED-1007 | Confirmación por lectura tras respuesta 503 posterior a la escritura | 1 | Conciliado |

Corte final: 6 referencias conciliadas, 0 recuperables y 4 para revisión. El ERP contiene 8 registros y 8 referencias distintas. La bitácora registra el recibo y las comprobaciones de cada operación. Los valores de negocio permanecen trazables.

Repetición: ejecutar la aplicación con un directorio de datos independiente y seguir la guía de presentación.

## Controles operativos adicionales

- Cola SQL: repetición de solicitud con la misma clave, rechazo de conflicto, tres intentos de recuperación sobre SOAP y confirmación persistente.
- Reinicio: trabajo reclamado, escritura ERP confirmada y cierre de proceso antes de registrar el trabajo; al reabrir, segundo procesamiento y un solo registro ERP.
- Exclusión: un segundo servidor sobre el mismo directorio de datos se rechaza.
- Reversión: prevalidación, retirada de una fila nueva, preservación de la fila original, repetición sin retirada adicional y protección de una referencia ya recibida en ERP.
