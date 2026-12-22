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
