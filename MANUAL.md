# Manual de usuario · Reconcilia

## Para qué sirve

Reconcilia permite a una persona de operaciones comprobar qué pedidos fueron transferidos entre CRM y ERP, detectar diferencias y revisar los datos de sucursales antes de recuperar pedidos. La aplicación incluye dos servicios de laboratorio y datos sintéticos, por lo que los ejemplos no modifican sistemas empresariales.

## 1. Iniciar

Abrir la carpeta del proyecto en Terminal y ejecutar:

```sh
python3 -m reconcilia.app --mapping examples/mapping.json
```

Entrar en http://127.0.0.1:8765 desde el navegador de esa computadora. En macOS también se puede abrir Iniciar Reconcilia.command. Se requiere Python 3.9 o superior. Para repetir el laboratorio desde cero sin tocar los datos de otra ejecución, usar otro directorio con `--data /ruta/nueva`.

## 2. Carga inicial

En el panel, buscar Ingesta de sucursales e incremental y pulsar Cargar origen inicial. El proceso procesa dos archivos de sucursales y los eventos de una API de laboratorio; valida formatos, conserva los casos que necesitan corrección y genera una conciliación. Esperar la confirmación.

![Panel antes de cargar](docs/capturas/01-ingesta.png)

## 3. Leer el informe

La primera carga recibe 11 eventos: 8 cargados y 3 rechazados. El informe identifica ambos archivos y sus codificaciones, y registra un 429 tratado con espera. Los importes están en unidades monetarias menores, separados por divisa. La columna origen debe ser igual a cargados + rechazados en cada moneda. El ejemplo ARS totaliza 383700 = 239400 + 144300; USD totaliza 1500 = 1500 + 0. Las filas rechazadas preservan la causa y el texto original. Pulsar Exportar rechazados para descargar el CSV de la última corrida. Para consultar otra corrida, usar su número en `/api/etl/report?run=1` y `/api/etl/rejects.csv?run=1`.

![Informe inicial y rechazados](docs/capturas/02-informe-inicial.png)

## 4. Carga incremental

Pulsar Cargar cambios pendientes después de la carga inicial. Se incorporan dos eventos, una actualización de un pedido existente y una incorporación; el control suma 1499 ARS en unidades menores. Una nueva corrida sin cambios trae cero eventos. El proceso conserva el checkpoint, por lo que no se vuelve a cargar todo el historial.

![Informe incremental](docs/capturas/03-informe-incremental.png)

## 5. Conciliación y recuperación

En Pedidos y diferencias, pulsar Conciliar ahora y filtrar Recuperable. Revisar el detalle, seleccionar una referencia y pulsar Recuperar; confirmar la operación de laboratorio. La cola procesa en segundo plano. Consultar Cola de recuperación y Bitácora. El pedido PED-1005 tiene dos indisponibilidades de prueba antes de aceptarse, PED-1007 registra el pedido antes de perder la respuesta. Las discrepancias y duplicidades se conservan para revisión: no se sobrescriben. Exportar CSV obtiene el último corte.

## 6. Migración CSV y reversión

Migración de pedidos admite el formato de la plantilla descargable, distinto del paquete de sucursales del ejemplo ETL. Seleccionar archivo, prevalidar, confirmar y consultar el lote. Para revertir un lote nuevo que no se propagó al ERP, pulsar Prevalidar reversión, revisar cantidad y confirmar. Si una referencia ya llegó al ERP, el sistema la protege y conserva el lote para revisión.

## 7. Incidencias habituales

- Fecha inválida: consultar el archivo de rechazados, corregir el registro en la fuente según la regla AAAA-MM-DD y preparar una nueva versión del origen. No editar la evidencia histórica.
- Duplicado o identidad conflictiva: verificar referencia comercial y origen antes de corregir. Evitar eliminar registros sin revisar su identidad.
- Límite temporal de API: consultar el informe y mantener el proceso activo durante la espera. Si se agotan los reintentos, reanudar la misma versión cuando el origen vuelva a estar disponible.
- Corte de proceso: iniciar con el mismo directorio de datos y ejecutar la misma fase. El checkpoint confirmado conserva las páginas ya incorporadas.
- Puerto ocupado: cerrar el servidor Reconcilia anterior o iniciar con otro puerto y usar la dirección mostrada.
- Si se completó la carga incremental, volver a utilizar Cargar cambios pendientes, no retroceder el cursor al origen inicial.

La carga inicial y la incremental son escenarios reproducibles de laboratorio. La experiencia con proveedores reales se configura según sus contratos y autorizaciones.
