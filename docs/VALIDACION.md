# Evidencia de validación

Fecha: 22/12/2026. Entorno local macOS, Python 3.9.6. Tres servicios HTTP en loopback y SQLite con datos sintéticos.

## Regresión
22 casos de pruebas automatizadas superados (20 anteriores y 2 de mapeo y volumen paginado):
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

## Mapeo y volumen (22/12/2026)

Fuentes locales SQLite independientes; campos CRM JSON y ERP XML diferentes, modelo canónico, consultas paginadas HTTP de 1.000 registros. Se valida el resultado contra un oráculo de conteos y la cantidad de registros del CSV. Los tiempos corresponden a una pasada local con datos sintéticos, no a servidores de terceros.

| Referencias | Conciliadas | Faltantes | Diferencias | Conciliación y persistencia | Exportación CSV |
|---:|---:|---:|---:|---:|---:|
| 10.000 | 9.800 | 100 | 100 | 0,468 s | 0,027 s |
| 100.000 | 98.000 | 1.000 | 1.000 | 4,997 s | 0,437 s |

100.000 referencias: 100.000 filas CRM y 99.000 filas ERP consultadas (199.000 registros fuente/destino), CSV 4.092.185 bytes, SQLite total 75.943.936 bytes y pico RSS del proceso de 504.594.432 bytes (macOS, incluye ambas mediciones). Datos de medición en `docs/benchmark-20261222.jsonl`.

## Contratos y demostración automatizada

23/23 pruebas superadas. El contrato OpenAPI se contrastó con las claves reales REST del perfil activo. El WSDL se contrastó con sus tres operaciones, nombres XML y dirección real del proveedor; una solicitud CreateOrder se validó con el XSD mediante xmllint.

La demostración `python3 -m scripts.demo` usa un entorno temporal con CRM y ERP separados: 3 recuperaciones (1, 3 y 1 intentos, incluida confirmación posterior a respuesta perdida), 2 filas CSV incorporadas y revertidas, repetición de reversión sin retirada adicional, 10 referencias exportadas (6 conciliadas, 4 para revisión). Los 8 registros ERP se conservaron distintos.

## Núcleo oficial del reto práctico

Pruebas ETL locales: ingesta de dos archivos reales con encodings distintos, tres rechazos, 11 eventos y una respuesta HTTP 429 con Retry-After respetado, reanudación, dos eventos incrementales, corrida posterior de cero eventos. La prueba de interrupción termina un subproceso real mediante SIGKILL después de confirmar la primera página; compara los pedidos SQL, conteos, sumas y rechazos con una corrida ininterrumpida. El informe HTTP histórico y el archivo CSV de rechazados se verificaron de extremo a extremo.

Capturas reales del recorrido inicial y posterior en el manual: generadas sobre una instancia HTTP aislada usando un navegador de pruebas. El conjunto conserva los mismos cuatro casos de revisión de base, más los pedidos incorporados por el ETL.

Regresión final ampliada: 26/26 casos, más demostración de conciliación original. El recorrido visual independiente confirmó 11 eventos y 2 incrementales; cada captura corresponde a una respuesta real del servidor del laboratorio. La prueba contabiliza de forma independiente ARS 383700 = 239400 + 144300, y USD 1500 = 1500 + 0. El 429 demoró al menos un segundo antes de la primera página confirmada. Se conservaron los commits anteriores sin aplastarlos.
