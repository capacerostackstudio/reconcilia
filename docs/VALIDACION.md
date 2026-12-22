# Evidencia de validación

Fecha: 22/12/2026. Entorno local macOS, Python 3.9.6. Tres servicios HTTP en loopback y SQLite con datos sintéticos.

## Regresión
16 casos de pruebas automatizadas superados:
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
