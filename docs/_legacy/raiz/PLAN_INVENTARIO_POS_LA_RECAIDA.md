# Plan de desarrollo: inventario POS de La Recaída

> **Blueprint técnico:** el diseño detallado (modelos, constraints, algoritmo de deltas, matriz de permisos, tests T1–T20, riesgos y checklist de go-live) vive en `BLUEPRINT_INVENTARIO_POS_LA_RECAIDA.md`. Las decisiones pendientes de este plan fueron **ratificadas por el dueño el 2026-12-10** con los valores propuestos; quedan cerradas en la sección 14 del blueprint (D1–D8).
>
> **Estado y plan de completitud (2026-12-11):** el piloto está configurado pero nunca se ejercitó (0 eventos de consumo, 0 conteos). El trabajo restante — recepción, transferencias, UI de mermas/conteos en el POS, reportes de variación y eficiencia — se prioriza en [`docs/historico/plan-inventario-completo.md`](docs/historico/plan-inventario-completo.md), que reordena las fases 6–7 de `docs/pendientes-inventario.md` y decide qué módulos de Odoo activar.

## Objetivo

Crear `la_recaida_inventory`, integrado con el inventario nativo de Odoo 20 y conectado al POS, KDS y consola de encargado. El sistema debe controlar recetas, ingredientes, consumo, mermas, conteos, mínimos y trazabilidad sin duplicar movimientos cuando haya reintentos, concurrencia o trabajo offline, y sin interferir con el flujo nativo de stock del POS (`pos_stock`) ni con los flujos vivos del bar (división de cuenta, recall, cancelación parcial).

## Verificaciones técnicas contra el fuente de Odoo 20

Hechos verificados (rama 20.0, commit `4585e0391b`; `pos_stock`, `stock_account` y `uom` contra GitHub 20.0) que condicionan el diseño:

- `point_of_sale` solo no mueve stock: ajusta `qty_available` directamente. La cadena de instalación es automática: `la_recaida_inventory` depende de `stock` → `stock_account` (`auto_install`) → **`pos_stock` (`auto_install`)**. Con `pos_stock` activo, toda venta POS de un producto `is_storable=True` genera picking/movimientos nativos, en tiempo real o al cierre de sesión según `company.point_of_sale_update_stock_quantities`.
- El picking del POS (`_create_picking_from_pos_order_lines`) no expande BOMs/kits: `mrp` nativo no sirve para el consumo al preparar.
- El core 20 trae `pos.prep.order`/`pos.prep.line` y cursos nativos: la integración se hace solo con `la_recaida_kds`; no se engancha la preparación nativa para no consumir dos veces.
- Las unidades nativas ya incluyen `ml` (referencia de Volumen), `L`, `g`, `kg`, `Units` y `Pack of 6`: reutilizarlas, no duplicarlas.
- El bar ya tiene: `lr_split_apply` (división con `operation_uuid` idempotente, `la_recaida_pos_ops`), `lr_kds_event` (`cancel`/`partial_cancel`), estados KDS `new/preparing/ready/done` con recall (`preparing → new`), pantalla de conteo con `stock.quant` y wizard `stock.inventory.conflict` (`la_recaida_pos_admin`), y 86 automático (`lr_auto_86`, `lr_min_stock`, recalculado al crear la orden).

## Decisiones previas

Confirmadas por el dueño el 2026-12-10; el valor vigente de cada una está en la sección 14 del blueprint (D1–D8). Resumen:

- Qué productos tendrán rastreo: solo ingredientes; los productos de venta no se rastrean (D1, D8). Piloto: cerveza litro/medio litro + 3 alimentos.
- Estrategia de tipo de producto (D1, confirmado): los productos de venta siguen siendo consumibles no storable y solo los ingredientes pasan a storable. Así `pos_stock` no genera picking de venta y no hay doble descuento (el terminado por picking nativo y los ingredientes por receta).
- `point_of_sale_update_stock_quantities = closing` (D2, por higiene; irrelevante con D1).
- Ubicaciones (D5, confirmado): almacén, barra y cocina como ubicaciones internas; el `kds_station` de la línea (bar/kitchen) mapea a la ubicación origen vía `pos.config`.
- Cuándo se consume el ingrediente (confirmado): al pasar la línea a "En preparación" en el KDS.
- Recall "En preparación" → "Por preparar" (D3, confirmado): revierte el consumo con un evento `reversal` y movimientos compensatorios.
- Cancelación parcial y delta negativo (D6, confirmado): merma proporcional con motivo (`prep` / `cancel_after_prep`); sin devolución automática a stock; nunca se ignora en silencio.
- Stock insuficiente (D4, confirmado): permitir negativo con aviso (`allow_warn`). La transición del KDS y el cobro nunca se bloquean (ver Fase 4).
- Cancelaciones: antes de preparar no consumen; después de preparar registran merma ligada a la orden y al evento.
- Usuarios (D7, confirmado): matriz del blueprint §9.1; recetas solo el grupo nuevo `group_lr_recipe_manager` + admin; conteos y mermas desde encargado (`group_pos_manager`).
- Unidades y equivalencias: sobre las nativas (`ml`, `L`, `g`, `kg`, `Units`, `Pack of 6`); crear solo las que falten (p. ej. "pieza", "botella").
- Valoración contable durante el piloto (confirmado): ingredientes con valoración manual/standard para no generar un asiento por movimiento; la valoración en tiempo real se decide en Fase 6.
- No usar `mrp` nativo (confirmado): el POS de Odoo 20 no expande BOMs y mrp no ofrece versión congelada por orden, consumo al preparar, deltas con signo ni merma con motivo. Justificación completa en el blueprint §4 (R2).

La carta debe conservar litro y medio litro como productos distintos.

## Arquitectura

- `la_recaida_inventory`: modelos, reglas, recetas, consumo, mermas y reportes.
- `la_recaida_pos_admin`: pantallas para consultar y administrar inventario; el dominio de conteo existente se extiende a ingredientes no vendidos en POS.
- `la_recaida_kds`: punto de integración para iniciar el consumo al preparar.
- Odoo `stock`: fuente oficial de existencias, ubicaciones y movimientos.
- `pos_stock` (auto-instalado vía `stock_account`): se verifica en Fase 0 el comportamiento que agrega al POS; con productos de venta no storable no genera pickings de venta.
- `auditlog`: auditoría de cambios sensibles.

La pantalla nunca modificará cantidades directamente. Todas las operaciones pasarán por métodos del servidor con permisos, compañía, ubicación y producto validados.

## Fases

Detalle técnico por fase en el blueprint: modelos y campos §5, lógica de consumo y deltas §6, hooks e interfaces §7, seguridad §9, valoración §10, pruebas T1–T20 §12, despliegue §13.

### Fase 0: decisiones y auditoría

1. Documentar las decisiones de negocio. **Hecho:** blueprint §14, D1–D8 ratificadas por el dueño (2026-12-10).
2. Revisar el flujo actual de órdenes, KDS, cancelaciones, reembolsos y división de cuenta (`lr_split_apply`). **Hecho:** blueprint §4 (R3–R6) y §6.3–§6.4.
3. Verificar modelos y métodos contra el fuente local de Odoo 20, incluidos `pos_stock`, `stock_account`, `pos.prep.order`/`pos.prep.line` y `mrp`. **Hecho:** blueprint §4; queda pendiente el reporte de `pos_stock` sobre la BD real (checklist §13 paso 2).
4. Documentar la decisión de no usar `mrp` nativo y de no enganchar `pos.prep.*`. **Hecho:** blueprint §2 y §4 (R2, R10).
5. Identificar ubicaciones y productos del piloto (D5, D8).
6. Definir la matriz de permisos. **Hecho:** blueprint §9.1 (ratificada).

**Salida:** documento de decisiones, diagrama del flujo, lista del piloto y reporte del impacto de `pos_stock` verificado en la base actual. Diseño técnico: blueprint §3–§8.

### Fase 1: base del addon

1. Crear el módulo, manifiesto, imports y seguridad.
2. Crear modelos de receta, líneas de receta, versión de receta y configuración de inventario.
3. Añadir campos de unidad, cantidad, rendimiento y vigencia; reutilizar unidades nativas y crear solo las que falten.
4. Crear el evento de consumo con restricción única a nivel de base de datos (por línea, tipo de evento y delta) y manejo de la carrera entre escrituras simultáneas.
5. Crear vistas de backend y menús para encargados.
6. Crear datos de demostración mínimos, con ingredientes en valoración manual durante el piloto.

**Salida:** módulo instalable con recetas versionadas, permisos funcionando y unicidad garantizada en base de datos.

### Fase 2: unidades y recetas

1. Definir unidades de stock y unidades de receta sobre las nativas (`ml`, `L`, `g`, `kg`, `Units`).
2. Implementar conversiones explícitas y redondeo según la precisión de la unidad.
3. Asociar recetas a productos de venta.
4. Asociar ingredientes de modificadores cuando aplique.
5. Congelar la versión de receta que use una orden.
6. Calcular costo estimado de receta desde los costos de inventario, marcado como estimado hasta que la Fase 6 aporte costos reales (con `standard_price` en 0 el estimado no es usable).

**Salida:** una venta puede identificar exactamente qué ingredientes y cantidades debe consumir.

### Fase 3: consumo idempotente

1. Crear un evento de consumo relacionado con la orden y línea POS, con clave estable (uuid) que sobreviva la división de cuenta, siguiendo el patrón de `operation_uuid` de `lr_split_apply`.
2. Guardar la versión de receta usada.
3. Generar movimientos nativos de inventario, agrupados por evento (un movimiento con varias líneas cuando aplique) para limitar el volumen de registros y asientos.
4. Añadir una clave única por línea, tipo de evento y delta para evitar duplicados por reintento o por concurrencia entre tablets.
5. Registrar estados: pendiente, aplicado, error y revertido.
6. Crear una operación de recuperación para reintentar errores.
7. Consumir solo deltas nuevos de la orden, con signo: el delta positivo consume; el delta negativo después de preparar aplica la regla decidida (merma o devolución), nunca se ignora en silencio.

**Salida:** preparar una línea descuenta ingredientes una sola vez y deja trazabilidad completa.

### Fase 4: integración con KDS y POS

1. Integrar el evento con la transición a "En preparación".
2. Un fallo de consumo nunca bloquea la transición del KDS ni el cobro: registra warning, deja el evento en "pendiente" y se reintenta por la recuperación (patrón de `kds_printer`).
3. No consumir una línea que se cancela antes de preparación.
4. Registrar merma si se cancela después de preparación, incluida la cancelación parcial (`lr_kds_event = partial_cancel`) con merma proporcional.
5. Definir y aplicar el comportamiento del recall ("En preparación" → "Por preparar") sobre el consumo ya aplicado.
6. División de cuenta después de preparar: los eventos siguen a la línea original por la clave estable; las líneas copiadas a la orden hija no re-consumen ni pierden trazabilidad.
7. No devolver automáticamente ingredientes ya preparados en un reembolso.
8. Mantener el cobro operativo aunque falle una impresora o un movimiento recuperable.
9. Verificar que reintentos, reconexiones y deltas no dupliquen consumo.
10. Recalcular el 86 automático también al aplicar eventos de consumo (hoy solo se recalcula al crear la orden).

**Salida:** flujo completo orden → KDS → consumo → recall/cancelación/división/reembolso.

### Fase 5: conteos, mermas y mínimos

1. Reutilizar la validación existente contra conteos desactualizados (`stock.quant` en `inventory_mode` + wizard `stock.inventory.conflict`).
2. Extender el dominio y la pantalla de conteo (`lr_inventory_data`): hoy solo lista productos vendibles en POS; los ingredientes que no se venden deben aparecer y poder contarse.
3. Registrar conteo esperado, contado, diferencia, motivo y empleado.
4. Definir la política de conteos: día y hora fijos, fuera del horario de servicio o con el consumo congelado durante el conteo; mayor frecuencia para categorías de alto valor (licor), estilo ABC.
5. Registrar mermas por caducidad, preparación, derrame, daño, sobreproducción u otro motivo.
6. Añadir mínimos y niveles par por ubicación.
7. Crear alertas de stock bajo.
8. Conectar el 86 automático solo cuando la disponibilidad sea confiable.

**Salida:** el encargado puede corregir diferencias con auditoría y sin sobrescribir movimientos históricos; los ingredientes son visibles y contables desde la consola del POS.

### Fase 6: compras y trazabilidad

1. Crear solicitudes y órdenes de compra revisables.
2. Registrar recepciones y cantidades realmente recibidas.
3. Añadir lotes y caducidades para ingredientes que lo necesiten.
4. Implementar transferencias entre almacén, barra y cocina.
5. Añadir costos por lote y método de valoración definido por la configuración de Odoo; al decidir entre valoración manual y en tiempo real, evaluar el volumen de asientos contables por movimiento de consumo.

**Salida:** flujo proveedor → recepción → ubicación → consumo → merma.

### Fase 7: reportes

1. Consumo teórico por ventas.
2. Consumo real por movimientos.
3. Variación teórico versus físico, con umbral de alerta (p. ej. revisión obligatoria si la variación supera el 5% en licor; práctica estándar de la industria de bar).
4. Costo y porcentaje de costo por platillo.
5. Mermas por motivo, producto, ubicación y empleado.
6. Productos bajo mínimo y sugerencias de compra.
7. Historial auditable por orden y línea, incluidos splits y recalls.

**Salida:** reportes para operación, compras y control de costos.

## Flujo recomendado

```mermaid
flowchart LR
    A["Línea enviada a KDS"] --> B["Pasa a En preparación"]
    B --> C["Congelar receta"]
    C --> D["Crear evento idempotente"]
    D --> E["Movimiento nativo Odoo"]
    E --> F["Registrar aplicado"]
    E -->|fallo| Z["Evento pendiente, KDS no se bloquea"] --> W["Recuperación reintenta"] --> E
    X["Cambio de cantidad"] --> D2["Evento con delta con signo"] --> E
    G["Cancelación antes de preparar"] --> H["Sin consumo"]
    I["Cancelación después de preparar"] --> J["Registrar merma"]
    M["Cancelación parcial después de preparar"] --> J
    K["Recall: En preparación a Por preparar"] --> L["Revertir consumo según decisión"]
    N["División de cuenta"] --> O["Eventos siguen a la línea por clave estable"]
```

## Pruebas obligatorias

Mapeo a archivos de test, tipo e invariante ligada: blueprint §12 (T1–T20).

- Dos reintentos del mismo evento no duplican consumo.
- Dos llamadas simultáneas al mismo evento (dos tablets) no duplican consumo.
- Un cambio de cantidad descuenta solo el delta.
- Un delta negativo después de preparar aplica la regla definida (merma o devolución) y no deja eventos huérfanos.
- La receta queda congelada en la orden.
- Cancelar antes de preparar no crea consumo.
- Cancelar después de preparar registra merma.
- Cancelar parcialmente después de preparar registra merma proporcional.
- El recall ("En preparación" → "Por preparar") revierte el consumo según la decisión documentada.
- Dividir la cuenta después de preparar no re-consume ni pierde trazabilidad.
- Un reembolso no repone ingredientes preparados.
- Un conteo desactualizado se rechaza.
- Los ingredientes no vendidos en POS aparecen en la pantalla de conteo.
- Las conversiones de unidad conservan cantidades.
- La política de stock insuficiente se aplica de forma consistente.
- Los permisos impiden que un cajero edite recetas o ajustes.
- El flujo mesa → KDS → cobro → cierre sigue funcionando.
- Las operaciones siguen siendo idempotentes después de reconexión offline.
- Un fallo de consumo no bloquea la transición del KDS ni el cobro.
- Vender un producto storable sin receta no genera doble movimiento con `pos_stock` activo.

## Despliegue

Checklist operacional detallada (con verificación `pos_stock` y rollback): blueprint §13.

1. Desarrollar y probar en una base de pruebas.
2. Verificar el estado de `pos_stock` y el valor de `point_of_sale_update_stock_quantities` antes de habilitar el consumo.
3. Cargar pocos productos y existencias iniciales vía el propio mecanismo de conteo (`inventory_mode` + `action_apply_inventory`), para que el primer conteo quede auditado.
4. Ejecutar un piloto con bebidas y alimentos representativos.
5. Comparar consumo teórico contra conteo físico.
6. Corregir unidades, recetas y mermas.
7. Activar por categorías o ubicaciones; definir el tratamiento de las líneas ya en preparación al momento de la activación (sin consumo retroactivo).
8. Hacer respaldo antes de habilitar el consumo automático.
9. Revisar reportes durante el primer cierre de sesión.

## Criterio de terminado

Cada movimiento debe poder rastrearse a una orden, línea o acción de encargado; ningún reintento ni escritura simultánea puede duplicarlo; los conteos desactualizados deben rechazarse; las mermas deben tener motivo y responsable; splits, recalls y cancelaciones parciales deben dejar el consumo consistente; y el inventario no debe romper las invariantes de ventas, KDS, pagos, reembolsos o cierre de caja, ni introducir doble descuento vía `pos_stock`.
