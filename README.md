# Reconcilia
### Integración de sistemas y migración de datos

Reconcilia controla la transferencia de pedidos entre un CRM y un ERP. Una referencia reportada como enviada puede quedar ausente en destino. El sistema contrasta ambos registros, clasifica el resultado, recupera los pedidos autorizados y conserva evidencia de cada operación.

## Ejecutar

Requisitos: Python 3.9 o superior y un navegador. Bibliotecas de la instalación estándar de Python; persistencia SQLite.

Desde el directorio del proyecto:

```bash
python3 -m reconcilia.app
```

Abrir **http://127.0.0.1:8765**. También se puede ejecutar `Iniciar Reconcilia.command`.

El entorno de laboratorio incluye dos servicios HTTP independientes, con bases separadas y datos sintéticos. Se inicia en loopback y utiliza puertos dinámicos para los proveedores. Los datos se conservan en `.data/`. La presentación se puede ejecutar con un directorio nuevo mediante `python3 -m reconcilia.app --data .data-demo --port 8765`.

## Recorrido de demostración
1. Abrir el panel y pulsar **Conciliar ahora**. El sistema consulta el CRM por REST y el ERP por SOAP, y persiste un corte en SQLite.
2. Seleccionar **PED-1004** (recuperable). Revisar el detalle y pulsar Recuperar. El ERP confirma un registro y el siguiente corte lo muestra conciliado.
3. Seleccionar **PED-1005**. El escenario de laboratorio devuelve dos respuestas HTTP 503 antes de aceptar el pedido; la bitácora registra los reintentos y la recuperación.
4. Seleccionar **PED-1007**. El servicio registra el pedido y devuelve 503. El motor verifica el destino y reconoce la recepción, preservando una sola operación.
5. Revisar **PED-1006**, con diferencia de importe, y **PED-1008**, con dos registros de origen. El panel conserva ambos valores para revisión.
6. Descargar la plantilla CSV, prevalidar el archivo y confirmar la migración. Los registros entran al CRM de laboratorio, luego se concilian. Reimportar el mismo CSV conserva las referencias existentes.
7. Descargar el CSV de resultados y revisar la bitácora. Cerrar y reabrir con el mismo directorio para conservar registros.

## Arquitectura

```text
CRM (REST / JSON) ──► CRMClient ──► Motor de conciliación ◄── ERPClient ◄── ERP (SOAP / XML)
      SQLite                         │          │                        SQLite
                                     │          └──► Recuperación idempotente
      CSV ──► prevalidación ─────────┘                    │
                                     SQLite de control ◄─┘
                                             │
                                         Panel / CSV
```

- **model.py:** contrato de pedido, importes en unidades menores enteras, agrupación por referencia y clasificación.
- **providers.py:** conectores REST/SOAP, validación de contratos, persistencia de los servicios de laboratorio, creación idempotente.
- **service.py:** comparación, cortes, reintentos acotados, recuperación y exportación.
- **store.py:** persistencia transaccional de cortes, bitácora y comprobantes de recuperación.
- **app.py:** servidor local, autorización de sesión para operaciones, API y arranque.
- **web/**: interfaz accesible y adaptable a pantalla de escritorio o móvil.

### Modelo de estados

| Estado | Evidencia | Siguiente acción |
|---|---|---|
| Conciliado | Una referencia en cada sistema, mismos campos | Conservar evidencia |
| Recuperable | CRM enviado, sin registro en ERP | Recuperar y verificar |
| Diferencia | La referencia existe en ambos, valores distintos | Revisar mapeo y valores |
| Duplicado | Más de un registro para una referencia | Resolver identidad |
| Pendiente de envío | CRM en borrador/cancelado | Revisar origen |
| Sólo en ERP | Referencia presente en destino | Revisar origen |

Se compara cliente, importe exacto y moneda. El identificador técnico del proveedor se preserva separado de la referencia comercial.

### Integridad y recuperación
- El ERP usa una restricción única de referencia y guarda la clave de idempotencia junto con una huella del contenido.
- La recuperación consulta ambos sistemas previamente; las discrepancias y duplicados quedan en revisión.
- Ante error de comunicación se consulta el resultado antes de reintentar. Tres intentos como máximo, con espera incremental.
- El CSV valida estructura, referencias, moneda, importe y duplicados. La incorporación se realiza dentro de una transacción SQLite.
- Los endpoints de escritura del panel requieren origen local y token de sesión. El protocolo SOAP comprueba su contrato y acción. Los archivos de exportación protegen celdas frente a fórmulas.

## Pruebas

```bash
python3 -m unittest discover -v
python3 -m py_compile reconcilia/*.py tests/*.py
node --check reconcilia/web/app.js
```

Las pruebas de integración ejercitan HTTP por loopback, REST/JSON, SOAP/XML y SQLite con directorios temporales. Para la ejecución local es necesario que el entorno permita sockets loopback.

## Integración con proveedores empresariales

Para incorporar un CRM o ERP real, se adaptan los contratos de `CRMClient` y `ERPClient` a los endpoints, esquemas, autenticación y políticas del proveedor autorizado. Se conserva el motor de conciliación y se verifica idempotencia, límites y recuperación en un entorno de pruebas del cliente. El entorno incluido demuestra el circuito completo utilizando servicios de laboratorio independientes.

Consulte [contratos de API](docs/API.md) y [guía de presentación](docs/PRESENTACION.md).

### Operación y continuidad

El panel incluye una cola persistente de recuperación (FIFO, un worker por directorio de datos), estados y comprobantes, recuperación de trabajos interrumpidos al reiniciar y claves de solicitud idempotentes. El historial de migraciones permite prevalidar y confirmar la reversión atómica del lote CRM; conserva los registros preexistentes, el historial y las referencias que ya llegaron a ERP. Estas últimas requieren una operación de compensación separada y autorizada.

### Configuración y rendimiento

Perfil alternativo de integración: `python3 -m reconcilia.app --mapping examples/mapping.json`. El panel muestra los nombres de campos efectivos de CRM REST y ERP SOAP, junto con métricas persistentes de conciliación.

Medición reproducible de volumen en bases temporales independientes: `python3 -m scripts.benchmark 10000 100000`. Consulta ambos proveedores mediante HTTP paginado, guarda la conciliación y exporta CSV, con un oráculo independiente de cantidades esperadas. No modifica las bases de la demostración.

## Contratos y demostración automática

- CRM: OpenAPI 3.0.3 generado a partir del mapa de campos activo.
- ERP: WSDL 1.1 document/literal con XSD integrado y operación paginada.
- Ambos documentos se descargan desde el panel de Reconcilia, con las direcciones de los proveedores del entorno abierto.

Ejecutar la demostración integral en un directorio temporal aislado:

```bash
python3 -m scripts.demo
```

También se incluye `Demostrar Reconcilia.command` para macOS. La demostración verifica aserciones sobre las solicitudes reales, la cola, reintentos, reconciliación tras pérdida de respuesta, migración y reversión, CSV y contratos; conserva intacta la demostración interactiva.

Los contratos de referencia están en `docs/contracts/`. El paquete ZIP incluye código, pruebas, documentación, perfiles y comandos; al extraerlo, ejecutar desde su carpeta con Python 3.9+ en macOS o Linux. No requiere instalar dependencias adicionales.

## Reto práctico New World LATAM · núcleo obligatorio

Las fuentes de pedidos de sucursales de `examples/etl/` son datos sintéticos. Los archivos se detectan con UTF-8 estricto (admite BOM), y si la decodificación falla, Windows-1252 estricto; su procedencia, codificación y huella SHA-256 se registran. El formato canónico de fecha es AAAA-MM-DD, con validación de calendario. Se rechaza la fila inválida, conservando el texto de origen; no se corrige por una fecha ficticia. Referencia e ID comercial son claves únicas para la ingesta: los duplicados de archivos y cruces con pedidos que pertenecen a otra fuente se rechazan. Sólo los cambios de la misma identidad administrada por la API actualizan su registro. No se fusionan clientes por nombre. Los importes son enteros en unidades menores y cada suma de control se separa por moneda; un monto desconocido queda explícitamente contabilizado sin inventar importe.

El servicio simulado `/changes` devuelve eventos de cambio ordenados, cursor y marca superior de corte. La versión inicial tiene cuatro eventos; la versión incremental contiene un cambio y un nuevo pedido. El checkpoint y los eventos de cada página se confirman en una sola transacción de la base del CRM. Si se interrumpe, la corrida se reanuda sin volver a contabilizar páginas confirmadas; el cliente respeta Retry-After entero en segundos, hasta 30 segundos, y limita a tres intentos. Las corridas conservan todos sus eventos de origen, cargados y rechazados. Las sumas corresponden al importe recibido en eventos de esa corrida (un cambio cuenta como un evento cargado), no al saldo acumulado de la tabla.

### Matriz de evidencia

| Punto del núcleo | Dónde se demuestra |
|---|---|
| 1. Archivos y API | Panel Ingesta de sucursales, `reconcilia/etl.py`, `tests/test_etl.py` |
| 2. Datos sucios y codificaciones | `examples/etl/`, reglas anteriores, archivo de rechazados; 3 rechazos verificados |
| 3. Cursor, 429 y Retry-After | `start_feed`, `Pipeline._get`, test de ingesta y registro de límites |
| 4. Corte y reanudación | Prueba `test_actual_process_kill_same_as_uninterrupted`: termina realmente un subproceso tras confirmar una página, reabre y compara datos, rechazos y cifras de control |
| 5. Incremental | Primera corrida 11 eventos; segunda 2 (1 actualización + 1 alta), tercera 0; prueba de ingesta |
| 6. Informe y rechazados | `/api/etl/report?run=ID`, `/api/etl/rejects.csv?run=ID`, exportación CLI, prueba del panel |
| 7. Pruebas y arranque | `python3 -m unittest discover -v`, `python3 -m reconcilia.app --mapping examples/mapping.json`, manual |

### Uso de IA

Se utilizó ChatGPT (agente Dot de OpenAI) para asistencia en el diseño, implementación, revisión, generación de datos sintéticos, automatización de pruebas y documentación de este reto. El código y los resultados se ejecutaron localmente y se conservó el historial real. Un ejemplo de revisión de la propuesta: después de una primera versión de conciliación, cuestioné si la validación de 100.000 referencias realmente cubría la migración solicitada; al consultar el núcleo oficial se distinguió la comparación masiva de la ingesta incremental por cursor, y se amplió el diseño con archivos sucios, checkpoint transaccional, rechazos auditables y una prueba de interrupción real. La revisión automatizada detectó además una colisión de nombre en el generador WSDL; se corrigió y se volvió a validar. La declaración de asistencia es parte explícita del proyecto.
