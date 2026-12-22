# Guía de presentación técnica

**Problema:** La confirmación de salida desde el CRM no acredita que un pedido se encuentre en el ERP. El equipo de operaciones necesita identificar referencias pendientes y recuperarlas de manera trazable.

**Solución:** Reconcilia integra dos interfaces de proveedores, normaliza el contrato de pedido y genera cortes SQL persistentes. Las referencias pendientes se recuperan con una clave de idempotencia y una verificación posterior.

**Mostrar en vivo:** un pedido conciliado, una diferencia de importe, un pedido recuperable, el escenario de respuesta transitoria, la importación CSV y el resultado descargable.

**Decisiones a explicar:** referencia comercial versus identificadores técnicos; importes enteros en unidades menores; política de reintento; efecto de una respuesta interrumpida tras una escritura; transacción de importación; evidencia persistente.

**Cambio pequeño para practicar:** agregar un estado de filtro (interfaz web), ajustar el límite de intentos de forma explícita y volver a correr los tests, incorporar una moneda al conjunto admitido y comprobar la validación con un test. El material debe ser comprendido y revisado por la persona que lo presenta.

**Entorno:** datos sintéticos, tres servicios locales, adaptadores definidos para extender a proveedores empresariales autorizados.

## Continuidad operativa y reversión

La cola SQL conserva cada trabajo y su resultado. Un reinicio reanuda los trabajos interrumpidos; si el ERP había confirmado la escritura, la conciliación evita duplicarla. El registro de migraciones identifica exactamente los registros incorporados por lote. Una reversión prevalidada conserva los registros originales y retira atómicamente las nuevas filas intactas que aún no llegaron al ERP.

## Adaptabilidad y medición

La demostración admite perfiles de mapeo independientes para JSON y XML: una referencia externa del CRM corresponde a la referencia del documento ERP a través de un modelo canónico. El monitoreo registra latencia y cantidad de referencias por corte. La medición de volumen utiliza fuentes SQLite aisladas y las mismas interfaces HTTP paginadas del producto.
