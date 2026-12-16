# Plan — inventario completo y eficiente (La Recaída)

| | |
|---|---|
| **Documento** | Plan de completitud y eficiencia de `la_recaida_inventory` |
| **Fecha** | 2026-12-11 |
| **Estado del módulo** | `20.0.1.1.0`, instalado en `odoo_pos`, piloto configurado y **nunca ejercitado** |
| **Base verificada** | BD `odoo_pos` (solo lectura) + fuente Odoo 20.0 del contenedor + código del repo |
| **Plan padre** | `PLAN_INVENTARIO_POS_LA_RECAIDA.md` · diseño: `BLUEPRINT_INVENTARIO_POS_LA_RECAIDA.md` |
| **Complementa** | `docs/pendientes-inventario.md` (fases 6–7). Este documento reordena ese trabajo y añade el cierre de bucles y la eficiencia. |
| **Referencias** | `docs/pos-invariantes.md`, `AGENTS.md`, skills `odoo-pos-20`, `pos-restaurante`, `odoo-guidelines` |

---

## 1. Resumen ejecutivo

1. El motor de inventario **está construido pero no probado con operación real**: en producción hay 5 recetas publicadas y el POS 2 con inventario activo, pero **0 eventos de consumo, 0 mermas, 0 conteos y 0 movimientos ligados**. Nadie ha preparado una línea desde que se activó.
2. Lo que falta para que sea **completo** no es el consumo (ya existe), sino: recepción de mercancía, transferencias almacén → barra/cocina, mínimos por ubicación, mermas/conteos dentro del POS, reporte de variación teórico vs. real y control de lotes/caducidad.
3. Lo que falta para que sea **eficiente** está identificado en código: un `stock.move` + `_action_done()` **por ingrediente** en cada evento, búsqueda de receta por línea, consola que carga hasta 2 000 quants y recorre productos en O(n·m), y RPCs sin UI que hoy solo viven en el backend.
4. **Dos módulos de Odoo sin activar bloquean la completitud**: `purchase` + `purchase_stock`. Sin ellos no hay proveedor → orden → recepción → costo, solo ajustes de inventario. `mrp`, `stock_landed_costs` y `sale_stock`/`pos_sale` **no** deben activarse (justificación en §4).
5. Orden propuesto: **P0** ejercitar y cerrar bucles → **P1** recepción y transferencias → **P2** UI del POS y reportes → **P3** lotes/valoración y endurecimiento de rendimiento. Ninguna fase toca `point_of_sale`, `stock` ni addons de terceros.

---

## 2. Línea base verificada (2026-12-11)

### 2.1 Módulos de Odoo relevantes

| Estado | Módulos | Consecuencia para el inventario |
|---|---|---|
| **Instalados** | `stock 20.0.1.1`, `stock_account 20.0.1.1`, `pos_stock 20.0.1.0`, `account`, `l10n_mx`, `barcodes`, `stock_sms`, `auditlog`, `spreadsheet_dashboard_stock_account`, `point_of_sale`, `pos_restaurant`, `pos_hr`, `pos_self_order` | Hay quants, movimientos, ubicaciones, lotes (`stock.lot`), reglas de reabastecimiento (`stock.warehouse.orderpoint`), scrap y `stock.picking.batch` **dentro de `stock`** (en 20 no es módulo aparte). |
| **NO instalados** | `purchase`, `purchase_stock`, `mrp`, `product_expiry`, `stock_landed_costs`, `sale_stock`, `pos_sale` | Sin compras ni recepciones guiadas, sin caducidades/FEFO, sin fabricación, sin canal de venta con stock. |

### 2.2 Configuración viva del POS 2

- `lr_inventory_enabled = true`, `lr_shortage_policy = allow_warn`, `lr_auto_86 = true`, `lr_split_enabled = true`.
- Ubicaciones: **Barra (764)** y **Cocina (765)**, ambas internas bajo `WH/Stock`; destino de consumo **Consumo La Recaída (763)**, `usage = production`.
- 5 recetas publicadas (v1): Chelada Litro (3 ingredientes), Chelada Medio (3), Hamburguesa (4), Quesadilla (2), Salmón (3).
- Los 5 productos vendidos son **no almacenables** con estación `bar`/`kitchen` correcta: el disparador de consumo sí está cableado.
- Datos: 28 plantillas almacenables (ingredientes) y 200 no almacenables; 10 quants; 3 pickings y 5 movimientos en total.
- **Volumen real del motor:** `lr.consume.event = 0`, `lr.waste = 0`, `lr.inventory.count = 0`, `stock_move.lr_consume_event_id IS NOT NULL = 0`.
- Categorías de producto **sin** `property_cost_method` ni `property_valuation` definidos → valoración estándar/periódica por defecto: ningún movimiento genera asiento.

### 2.3 Hechos de código que condicionan el plan

| # | Hecho (verificado) | Efecto |
|---|---|---|
| C1 | `lr_consume_event._lr_create_moves()` crea **un `stock.move` por ingrediente** y llama `_action_done()` una vez por evento, sin picking. | ~3–4 movimientos por línea preparada. Con el estimado del blueprint (~400 líneas/día) son ~1 600 movimientos/día sin documento agrupador. |
| C2 | `_lr_consume_current_qty_one()` ejecuta `_lr_published_version_for()` (un `search`) por **cada línea** y cada cambio. | N+1 en la transición del KDS y en cada `write` de `qty`. |
| C3 | La consola del POS solo llama `lr_inventory_data`, `lr_inventory_save` y `lr_inventory_set_auto`. | `lr_count_open/save/apply`, `lr_waste_log` y `lr_event_retry` **no tienen UI**: mermas, conteos y reintentos obligan a salir al backend. |
| C4 | `lr.inventory.count._lr_apply_lines()` usa `quants[:1]` y compara contra la suma de quants. | Con más de un quant (lote, paquete, dos ubicaciones hijas) escribe en el quant equivocado. |
| C5 | `lr_inventory_save` escribe `inventory_quantity` directo, sin hoja de conteo ni motivo. | Ajuste de stock indistinguible de un conteo auditado; contradice el criterio de "todo movimiento rastreable". |
| C6 | `_lr_inventory_require_recipe_manager()` está definida y **nunca se llama**; el grupo `group_lr_recipe_manager` solo protege menús de backend. | El grupo existe, pero no hay RPC de recetas: editar una receta exige el backend. |
| C7 | `lr_min_stock` vive en `product.template` (global), no por ubicación; `stock.warehouse.orderpoint` está disponible y sin usar. | No hay nivel par por barra/cocina ni sugerencia de compra. |
| C8 | El consumo exige `kds_station`; este se calcula de `product.pos_categ_ids.kds_station`. | Un producto con receta sin categoría de estación **nunca consume**, en silencio. |
| C9 | `pos.order.line.write` dispara consumo con cualquier `qty` distinta, y `lr_kds_event == "cancel"` genera merma; `partial_cancel` no se distingue. | La cancelación parcial queda como merma `prep`, no `cancel_after_prep` (documentado pero no exacto). |
| C10 | `try_lock_for_update()` existe en el ORM 20 (`odoo/orm/models.py:5093`); `stock.warehouse.orderpoint` y `stock.picking.batch` viven en `stock`. | La idempotencia y las piezas nativas que propone el plan existen en esta versión. |

---

## 3. Definición de "completo" y "eficiente"

**Completo** (todas deben cumplirse):

1. Toda existencia entra por **recepción** (proveedor o traspaso), nunca por ajuste silencioso.
2. El consumo se dispara al preparar y cubre **todas** las líneas vendidas con receta, sin huecos por estación.
3. Merma, conteo y reintento se operan **desde el POS**, con motivo, responsable y auditoría.
4. Los mínimos son **por ubicación** y producen sugerencia de compra y 86 automático.
5. Existe un reporte de **variación teórico vs. real** por ingrediente y periodo, con umbral.
6. Cualquier diferencia se explica por recepción, consumo, merma o conteo; nada queda huérfano.
7. Recetas versionadas, con costo y margen actualizados con el último costo de compra.
8. Cero eventos `pending`/`error` al cierre de sesión; el KDS y el cobro nunca se bloquean.

**Eficiente** (medible, no asumido):

| Métrica | Objetivo | Cómo se mide |
|---|---|---|
| Latencia de la transición KDS → consumo | p95 < 300 ms añadidos | log de tiempos en `_lr_consume_current_qty` antes/después |
| Documentos por evento | 1 picking (N líneas) | conteo de `stock.picking` ligados a eventos |
| Payload de la consola | < 1 s y < 500 filas por carga | tiempo de `lr_inventory_data` con datos del piloto |
| Backlog de reintentos | 0 al cierre | `search_count(state in pending/error)` |
| Cobertura de consumo | 100 % de líneas preparadas con receta | eventos vs. líneas `kds_state != new` con receta |

---

## 4. Funcionalidades de Odoo: activar o no

| Módulo | Decisión | Por qué | Cuándo |
|---|---|---|---|
| **`purchase` + `purchase_stock`** | **ACTIVAR** | Es la única vía nativa a proveedor → orden → recepción → costo. Sin ellos solo quedan ajustes de inventario o transferencias hechas a mano, y `standard_price` se queda congelado a mano. `purchase_stock` añade el costo de entrada y la recepción contra la orden. No requiere facturación (fuera de alcance). | P1 |
| **`product_expiry`** | **ACTIVAR si se adoptan lotes** | Aporta `use_expiration_date`, `expiration_date` en lote y la estrategia FEFO. Sin él, un ingrediente perecedero solo puede rastrearse por lote sin caducidad. Activar el módulo es inocuo; el costo real es operar lotes en recepción y conteo. | P3 |
| **`mrp`** | **NO** | El picking del POS no expande BOMs y `mrp` no ofrece versión congelada por orden, consumo al preparar ni deltas con signo. Además, si un producto de venta pasara a almacenable habría doble descuento (picking + receta). | — |
| **`stock_landed_costs`** | **NO** | Bar sin importaciones ni contenedores; no hay costo de flete que prorratear. | — |
| **`sale_stock` / `pos_sale`** | **NO** | No hay canal de venta con reserva de stock; el POS es el único canal. | — |
| **Valoración `real_time` (`stock_account`)** | **NO global; sí evaluar por categoría** | Hoy ninguna categoría tiene método/valoración: cero asientos. Pasar todo a `real_time` generaría un asiento por movimiento (~1 600/día) y degradaría el cierre. Alternativa: costo estándar actualizado en cada recepción (peso del último costo) y revisar `real_time` solo para una categoría "Licor" tras medir. | P3 (medición) |
| **`stock_sms`** (ya instalado) | **NO usar para mínimos** | Es confirmación de entrega al cliente, no alerta de stock. Para mínimos: reglas de reabastecimiento + 86 + dashboard. | — |
| **`barcodes`** (ya instalado) | **USAR** | Recepción y conteo por escaneo desde la consola. | P1/P2 |
| **`spreadsheet_dashboard_stock_account`** (ya instalado) | **USAR como superficie de reportes** | Evita construir un motor de reportes propio para variación y costo. | P2 |
| **`stock` nativo** | **USAR más** | `stock.warehouse.orderpoint` (mínimos por ubicación), `stock.scrap` (merma nativa), `stock.picking.batch` (traspaso diario), `stock.lot` (lotes). | P1–P3 |
| **`pos_stock`** (ya instalado) | **Mantener, verificar D1** | Con los 5 productos de venta no almacenables no genera picking de venta; confirmar que ningún producto de venta se marque almacenable (constraint ya existe al publicar receta). | P0 |

---

## 5. Trabajo por prioridad

### P0 — Confiabilidad: que el motor exista de verdad (2–3 días)

**Objetivo:** salir de "0 eventos" con evidencia y cerrar los bucles que hoy fallan en silencio.

1. **Ejercitar el piloto** en `odoo_pos_staging` y luego en una sesión controlada de producción:
   preparar una línea de cada receta, cambiar cantidad hacia arriba y hacia abajo, recall, cancelación
   total y parcial, dividir cuenta después de preparar, y cerrar sesión. Revisar: eventos `applied`,
   movimientos, mermas, `lr_consumed_qty`, 86 y `pending = 0`.
   *Verificación:* `SELECT kind, state, count(*) FROM lr_consume_event GROUP BY 1,2;`
2. **Conteos con varios quants (C4):** aplicar por quant exacto o rechazar la hoja cuando la suma no
   cuadre con un único quant; nunca escribir en `quants[:1]` cuando hay más. Test con dos quants del
   mismo producto en la misma ubicación.
3. **Ajuste directo vs. conteo (C5):** el cambio de cantidad de la consola pasa por
   `lr.inventory.count` (abrir hoja → aplicar) o exige motivo y registra `lr.pos.operation`. Sin esto,
   el reporte de variación de P2 nace contaminado.
4. **Cobertura de consumo (C8):** health check en la consola que liste productos vendibles con receta
   publicada y sin `kds_station`; bloquear la publicación de receta sin estación.
5. **Endurecer RPCs:** validar que `employee_id` de `lr_waste_log` sea de la compañía y de la sesión
   (o del empleado logueado); validar config/compañía en los tres RPC de conteo (ya parcialmente hecho).
6. **Cancelación parcial (C9):** mapear `partial_cancel` a `cancel_after_prep` con merma de las
   unidades canceladas, y test que lo distinga de un delta negativo normal.

**Criterio de salida:** un turno completo produce eventos aplicados sin duplicados, mermas con motivo,
conteo aplicado sin conflicto, y `pending/error = 0`.

### P1 — Flujo completo de existencias (4–6 días)

7. **Activar `purchase` + `purchase_stock`** y configurar proveedores, listas de precios de compra y
   recepción en Barra/Cocina. La recepción actualiza `standard_price` (último costo) para que el costo
   de receta deje de ser un número manual.
8. **Transferencias internas** almacén → barra → cocina (picking interno, opcionalmente
   `stock.picking.batch` para el surtido diario). El consumo sigue saliendo de la ubicación de estación.
9. **Reabastecimiento nativo (C7):** reglas `stock.warehouse.orderpoint` por ingrediente y ubicación
   (mínimo, máximo, múltiplo). `lr_min_stock` se conserva **solo** como umbral de 86; la sugerencia de
   compra sale del orderpoint. Script idempotente que migre los mínimos actuales a orderpoints.
10. **Recepción desde el POS:** RPC de encargado que escanea el código del ingrediente, captura
    cantidad y crea/completa el picking de entrada contra la orden de compra abierta (o entrada directa
    si no hay orden). Guard de manager, compañía y ubicación; auditoría.
11. **Scrap nativo para merma manual** (opcional): evaluar reemplazar el movimiento propio de
    `lr.waste` por `stock.scrap` para heredar sus vistas y su motivo catalogado; solo si no rompe el
    enlace `lr.waste → stock.move`.

**Criterio de salida:** proveedor → recepción → traspaso → consumo → merma trazable de punta a punta,
sin ajustes manuales para cargar mercancía.

### P2 — POS completo y reportes (4–6 días)

12. **Consola de inventario con pestañas:** Almacén (existe), Recetas, Mermas, Conteos, Eventos.
    Cablear los RPC existentes (`lr_waste_log`, `lr_count_open/save/apply`, `lr_event_retry`) con
    `this.orm.call`; targets ≥ 42 px, toasts de error claros, sin escrituras locales.
13. **Recetas desde la consola:** listar versiones, crear borrador, editar líneas, publicar y archivar,
    usando el grupo `group_lr_recipe_manager` y `_lr_inventory_require_recipe_manager()` (C6), con
    auditoría. Es la pieza que hoy obliga a volver al backend.
14. **Reporte de variación:** teórico (recetas × ventas) − merma esperada vs. real (movimientos +
    conteos), por ingrediente, estación y periodo; umbral configurable (p. ej. 5 % en licor) y
    exportación XLSX/PDF. Construirlo como dashboard/vista, no como motor nuevo.
15. **Costo y margen:** costo estimado actual (ya existe) contra costo real de la última recepción;
    margen por receta ya está en `lr.recipe`.

**Criterio de salida:** el encargado opera merma, conteo, receta, reintento y reporte sin salir del POS.

### P3 — Trazabilidad fina y eficiencia (4–6 días)

16. **Lotes y caducidad:** `tracking = lot` en ingredientes perecederos, `product_expiry`, FEFO por
    categoría, `lot_id` propagado de la recepción al movimiento de consumo y conteo por lote.
17. **Eficiencia** (§6): un picking por evento, caché de receta, consola en una sola `_read_group`,
    índices, métrica de backlog.
18. **Decisión de valoración:** medir asientos/día con `real_time` en una categoría de prueba durante
    una semana; decidir solo con el dato.

---

## 6. Eficiencia: puntos calientes y cambios concretos

| # | Punto caliente | Cambio propuesto | Efecto esperado (medir antes/después) |
|---|---|---|---|
| E1 | Un `stock.move` + `_action_done()` por ingrediente (C1) | Un `stock.picking` por evento (origen estación, destino consumo) con una línea por ingrediente y una sola validación | Menos registros, un documento por comanda, trazabilidad legible |
| E2 | Búsqueda de receta por línea (C2) | Resolver la versión una vez por producto/compañía en el lote de líneas y reutilizarla; en deltas, leer `recipe_version_id` del último evento aplicado | Elimina N+1 en la transición del KDS |
| E3 | Consola carga 2 000 quants y recorre productos en O(n·m) | Una `_read_group` por producto/ubicación para los ingredientes y merge con diccionario; paginación | Carga < 1 s con el catálogo completo |
| E4 | Sin índices de periodo | Índices en `lr.waste(date)`, `lr.inventory.count(date)`, `lr.consume.event(state, create_date)` | Reportes por rango sin scan completo |
| E5 | Hook de `write` recorre líneas en cada sincronización | Salida temprana si no hay `qty` ni `lr_kds_event`; agrupar por orden | Menos trabajo en el sync del POS |
| E6 | Reintentos limitados a 50 cada 5 min, sin alerta | Contador de backlog en la consola y alerta al cierre si > umbral | Fugas de consumo visibles el mismo día |
| E7 | Eventos archivados a 180 días (cron mensual) | Mantener, pero conservar agregados para reportes anuales | Reportes históricos sin cargar eventos |

Ninguna de estas cifras se declara como mejora hasta medirla con el piloto cargado.

---

## 7. Fases, esfuerzo y criterio de salida

| Fase | Contenido | Esfuerzo | Salida |
|---|---|---|---|
| P0 | Ejercitar piloto, conteos multi-quant, ajuste vs. conteo, cobertura de estación, RPCs, cancelación parcial | 2–3 días | Turno completo sin eventos pendientes ni duplicados |
| P1 | `purchase` + `purchase_stock`, recepción con costo, transferencias, orderpoints, recepción en POS | 4–6 días | Mercancía entra solo por recepción/traspaso |
| P2 | Pestañas de consola, recetas en POS, reporte de variación, costo real | 4–6 días | Encargado opera todo desde el POS |
| P3 | Lotes/caducidad, picking por evento, caché, índices, decisión de valoración | 4–6 días | Trazabilidad por lote y consumo medido |

Orden obligatorio: P0 antes de P1 (sin línea base no se puede distinguir una regresión de un fallo
preexistente); P1 antes de P2 (el reporte de variación necesita recepciones reales para tener sentido).

---

## 8. Pruebas obligatorias (además de T1–T20 del blueprint)

- Conteo con dos quants del mismo producto/ubicación: aplica sin escribir en el quant equivocado.
- Ajuste de stock desde la consola sin hoja de conteo: se rechaza o queda auditado con motivo.
- Producto con receta y sin estación KDS: no se publica la receta y el health check lo lista.
- Cancelación parcial: merma con `cancel_after_prep` y cantidad de las unidades canceladas.
- Recepción desde POS: cantidad, costo, ubicación, compañía y permiso de encargado; doble envío no
  duplica la recepción.
- Orderpoint: mínimos migrados equivalen a `lr_min_stock`; el 86 sigue reaccionando al consumo.
- Variación: consumo teórico de una receta conocida vs. movimientos reales, con merma intercalada.
- Regresión: KDS, split, cobro y cierre de sesión siguen intactos con el inventario activo.
- Rendimiento: tiempo de `kds_set_state` y de `lr_inventory_data` con el piloto completo, antes/después.

---

## 9. Riesgos

| Riesgo | Impacto | Mitigación |
|---|---|---|
| Activar `purchase` en producción | Menús nuevos y permisos para usuarios no técnicos | Instalar en staging primero; permisos solo a administración/encargado |
| `-u` del módulo con datos vivos | Bloqueo de caja | Solo con confirmación y respaldo previo (`scripts/backup_odoo.sh`) |
| Cambiar conteos a hoja obligatoria | Fricción en hora pico | Conteo rápido de 86 se mantiene; solo las cantidades exigen hoja |
| Migrar mínimos a orderpoints | 86 y sugerencias divergen | Script idempotente + comparación antes/después de `available_in_pos` |
| Recepción en POS mal validada | Stock inflado o de otra compañía | RPC con manager, compañía, ubicación interna y auditoría |
| `real_time` mal medido | Cierre de sesión lento | Solo categoría de prueba, una semana, decisión con datos |
| Lotes sin FEFO | Producto viejo antes que nuevo | `removal_strategy_id = fefo` en categorías perecederas |

---

## 10. Fuera de alcance

- Facturación de compras y conciliación con proveedor (solo recepción y costo).
- `mrp`, producción, escandallo de subrecetas y manufactura.
- Reserva de stock para venta en línea (`sale_stock`, `pos_sale`).
- Bloqueo de venta por falta de stock en el frontend (D4 sigue en `allow_warn`).
- Costeo contable por capas FIFO/AVCO para todo el catálogo.
- Cambios en `point_of_sale`, `stock` o addons de terceros.

---

## 11. Checklist de go-live por fase

1. Suite `/la_recaida_inventory` verde en staging; `ruff`, `ty`, `oxlint`, `lsp diagnostics` limpios.
2. Confirmar por SQL que ningún producto de venta quedó `is_storable = true` (D1).
3. Respaldo antes de cualquier `-u` o instalación de módulo.
4. Ejercitar un turno piloto y revisar: eventos `applied`, `pending = 0`, mermas con motivo,
   conteo aplicado, 86 coherente.
5. Revisar el reporte de variación del primer cierre; documentar el umbral acordado con el dueño.
6. Rollback: desactivar `lr_inventory_enabled` detiene el consumo sin desinstalar; la recepción y las
   transferencias son nativas y no dependen del módulo.
