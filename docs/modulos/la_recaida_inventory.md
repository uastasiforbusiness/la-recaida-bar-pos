# la_recaida_inventory

Ficha derivada del código el 2026-12-16. No se usó la documentación anterior (`docs/_legacy/`).

## 1. Identidad

- Nombre: La Recaída Inventario. Versión: `20.0.3.0.0` (`__manifest__.py:3`).
- `depends` propios: `la_recaida_base`, `la_recaida_kds`, `la_recaida_pos_ops`; externo: `stock` (`:8-13`).
- `post_init_hook` (`:35`). Concern: recetas, consumo al preparar/vender, mermas, conteos y 86 con procedencia.

## 2. Modelos

### 2.1 `lr.recipe` (nuevo)
`models/lr_recipe.py:12-123`

- Campos: `name`, `product_id` (variante vendida, requerido), `active`, `company_id`, `current_version_id` (computado), `version_ids`, `cost_estimated`, `sale_price` (related `lst_price`), `margin`, `margin_pc`, `note` (`:17-61`). Los campos de costo/margen son visibles solo a `group_pos_manager` (`:36-60`).
- Computes: costo de la versión vigente (`:63-66`), margen sobre `product_id.lr_price_net` (`:68-75`), versión publicada (`:77-83`).
- Constraint: una receta activa por producto y compañía (`:85-102`).
- `_lr_published_version()` y `_lr_published_version_for(product, company)` (`:104-123`).

### 2.2 `lr.recipe.version` (nuevo)
`models/lr_recipe.py:126-263`

- Campos: `recipe_id`, `name`, `state` (`draft`/`published`/`archived`), `published_at`, `line_ids`, `note`, `company_id`/`product_id` related stored, `cost_estimated` (`:131-155`).
- Constraint: una sola versión publicada por receta (`:161-174`).
- `create`/`write`: solo el módulo puede fijar `state`/`published_at` mediante el centinela `_LR_RECIPE_TRANSITION`; una versión no borrador no se edita (`:176-220`).
- `unlink`: solo borradores (`:222-225`).
- `action_publish()`: exige ingredientes; rechaza publicar si el producto vendido es almacenable (el descuento nativo de `pos_stock` se duplicaría); archiva la publicada anterior y publica (`:227-257`).
- `action_archive()` (`:259-263`).

### 2.3 `lr.recipe.line` (nuevo)
`models/lr_recipe.py:266-401`

- Campos: `version_id`, `sequence`, `ingredient_id` (almacenable), `qty`, `uom_id`, `waste_pc`, `is_modifier`, `note`, `cost_estimated` (`:271-307`).
- Constraints: cantidad > 0 (`:319-325`), merma 0-100 % (`:327-333`), ingrediente almacenable (`:335-345`), unidad convertible a la del ingrediente por raíz de jerarquía (`:347-360`).
- `create`/`write`/`unlink` solo en versión borrador (`:362-383`).
- `_lr_stock_qty(sold_qty, apply_waste=True)`: cantidad en unidad de stock, con merma y redondeo HALF-UP (`:385-401`).

### 2.4 Costo y disponibilidad de producto
- `product.product` (`models/product_product.py:4-94`): `lr_cost_estimated` y `lr_cost_source` (`recipe`/`standard`/`none`), `lr_price_net` (precio sin IVA usando `compute_all`), `lr_margin`, `lr_margin_pc`. Sin costo el margen queda vacío, no al 100 % (`:81-94`).
- `product.template` (`models/product_template.py:4-17`): `lr_min_stock`, `lr_86_manual`, `lr_86_reason`.

### 2.5 `lr.consume.event` (nuevo)
`models/lr_consume_event.py:12-457`

- Campos: `name`, `kind` (`initial`/`delta`/`reversal`/`cancel_waste`), `seq`, `state` (`pending`/`applied`/`error`/`reverted`), `order_id`, `line_id`, `line_uuid`, `station`, `location_id`, `location_dest_id`, `qty_signed`, `consumed_after`, `recipe_id`, `recipe_version_id`, `recipe_snapshot` (Json congelado), `move_ids`, `waste_ids`, `attempts`, `last_error`, `employee_id`, `user_id`, `session_id`, `company_id`, `active` (`:17-91`).
- Constraints: `UNIQUE (line_uuid, kind, seq)` y `qty_signed` no nulo (`:93-100`).
- `_lr_snapshot_from_version`: congela ingredientes por unidad vendida; omite modificadores y cantidades cero (`:105-129`).
- `_lr_snapshot_absolute`: snapshot con cantidades reales ya consumidas para reversas y mermas (`:131-153`).
- `_lr_register(...)`: evento idempotente por línea/tipo/secuencia; si dos tablets chocan, reutiliza el existente tras `IntegrityError` (`:166-217`).
- `_lr_apply()`: bloquea con `try_lock_for_update`, aplica en savepoint y marca `applied` o `error`; nunca propaga el error al KDS ni al cobro (`:222-259`).
- `_lr_build_stock_moves()`: merma documentada para `cancel_waste` y delta negativo; movimientos compensatorios para `reversal`; movimientos normales en el resto (`:281-305`).
- `_lr_create_moves`: `stock.move` nativo con `stock.move.line` y `_action_done()` (`:307-354`).
- `_lr_apply_side_effects`: revierte contador en recall, actualiza `lr_consumed_qty` y refresca 86 (`:380-411`).
- `action_retry` verifica acceso de escritura; `_lr_cron_retry(limit=50)`; `_lr_cron_archive(days=180)` archiva sin borrar movimientos (`:434-457`).

### 2.6 `lr.waste` (nuevo)
`models/lr_waste.py:5-200`

- Campos: `name`, `date`, `product_id`, `qty`, `uom_id`, `location_id`, `reason` (`expired`/`prep`/`spill`/`damage`/`overproduction`/`cancel_after_prep`/`other`), `reason_text`, `note`, `source` (`manual`/`consume`), `order_id`, `line_uuid`, `event_id`, `move_id`, `employee_id`, `user_id`, `company_id` (`:10-72`).
- Constraints: cantidad > 0, "Otro" exige detalle, unidad compatible (`:74-100`).
- `create`: asigna secuencia y unidad, y genera movimiento solo para mermas manuales sin movimiento previo (`:102-117`).
- `write`/`unlink`: bloqueados si ya hay movimiento de stock (`:119-133`).
- `_lr_create_stock_move`: exige ubicación interna y producto almacenable, crea y valida el movimiento a la ubicación de pérdidas (`:148-200`).

### 2.7 `lr.inventory.count` / `lr.inventory.count.line` (nuevos)
`models/lr_inventory_count.py:11-177`, `:180-245`

- Conteo: campos de cabecera (`:16-37`); `create` rechaza nacer aplicado (`:39-56`); la ubicación debe ser interna y de la compañía (`:58-68`); `write` reserva `state`/`applied_at`/`applied_by_id` a `action_apply` y un conteo aplicado solo admite `note` (`:70-86`); `action_apply()` (`:88-100`).
- `_lr_apply_lines()`: compara el stock actual con el esperado, rechaza conteo desactualizado, rechaza productos con varios quants, escribe `inventory_quantity` en modo inventario y llama `action_apply_inventory`, detectando el wizard de conflicto (`:102-177`).
- Línea: `count_id`, `product_id` almacenable, `uom_id`, `expected_qty` (foto), `counted_qty`, `is_counted`, `applied_qty`, `difference`, `reason`, `company_id` (`:185-220`). `counted_qty` marca `is_counted` en create/write; no admite negativos (`:227-245`).

### 2.8 `lr.inventory.86` (nuevo)
`models/lr_inventory_86.py:4-102`

- Causa abierta (`released_at` vacío) de 86 por platillo: `product_tmpl_id`, `source_tmpl_id` (insumo), `kind` (`manual`/`cascade`/`stock`), `reason`, `company_id`, `user_id`, `marked_at`, `released_at` (`:21-63`).
- `_lr_open_for(template)` y `_lr_mark(template, kind, source, reason)`: idempotente por platillo+tipo+insumo (`:65-102`). Varias causas pueden mantener un platillo en 86.

### 2.9 `pos.config`: inventario
`models/pos_config_inventory.py:7-451`

- Campos: `lr_inventory_enabled` (default `False`), `lr_bar_location_id`, `lr_kitchen_location_id`, `lr_shortage_policy` (`allow_warn`/`block_prep`, default `allow_warn`) (`:10-35`).
- Guardas: recetas (grupo recetas o sistema), ubicación interna de la compañía, usuario POS (`:40-65`).
- `lr_inventory_data(config_id)`: productos vendibles almacenables (500), quants internos (2000), ubicaciones, conteos, eventos pendientes (50) y motivos de merma; añade ingredientes de recetas publicadas (`:70-234`, `:236-275`).
- `lr_waste_log`: merma manual desde el POS con validaciones de producto, ubicación, motivo y detalle (`:280-330`).
- `lr_count_open` / `lr_count_save` / `lr_count_apply` (`:335-451`).

### 2.10 `pos.config`: 86, cascada y liberación
`models/pos_config_86.py:5-238`

- `_lr_86_dependents(template, config)`: platillos con receta publicada que usan el insumo (`:11-36`).
- `lr_inventory_86_impact`, `lr_inventory_86_cascade`: marcan 86 los dependientes y registran la causa (`:52-103`).
- `_lr_86_ingredients_of`, `_lr_86_is_blocked`, `_lr_86_releasable`: liberan solo si no queda causa abierta ni otro insumo bloqueado (`:108-173`).
- `lr_inventory_86_release_impact`, `lr_inventory_86_release`: reactivan con confirmación de encargado, idempotente (`:175-238`).
- `lr_inventory_save`: guarda stock mínimo, ajusta quant (detecta conflicto), marca/desmarca 86 manual y sincroniza causas (`:240-356`).
- `_lr_quantities_by_product`: replica `qty_available` con un `_read_group` sobre quants de almacenes de las compañías activas (`:358-388`).
- `lr_inventory_set_auto`, `_lr_recompute_86`, `_cron_lr_auto_86`: el 86 automático solo aplica a almacenables sin 86 manual y con mínimo > 0; disponible si cantidad > mínimo (`:390-437`).
- `lr_auto_86` (Boolean, default `False`) en `models/pos_config_auto86.py:4-11`.

### 2.11 `pos.config`: eventos y split
`models/pos_config_events.py:11-120`

- `lr_event_retry(config_id, event_id)`: reintenta eventos pendientes/error de la compañía (`:17-33`).
- `lr_split_apply(...)`: aplica el split nativo con el centinela de salto de consumo y rebalancea lo consumido entre la línea original y la copia hija para no generar merma falsa (`:38-62`, `:64-120`).

### 2.12 `pos.order` y `pos.order.line`
- `pos.order.write` (`models/pos_order.py:7-25`): al cancelar registra merma de lo preparado; al quedar `paid`/`done` consume el delta de cada línea y recalcula 86 si aplica.
- `pos.order.line` (`models/pos_order_line.py:23-386`):
  - Campos `lr_consumed_qty`, `lr_consume_event_ids`, `lr_last_consume_event_id` (`:26-37`).
  - Guard de campos técnicos en `create`/`write` (INV-1) y corrección de `company_id` desde la orden (`:39-66`, `:339-352`).
  - `_lr_source_location` por estación o ubicación de origen del POS (`:78-87`).
  - `_lr_consume_current_qty` / `_one`: consume el delta al preparar o vender; positivo descuenta, negativo documenta merma; errores solo al log (`:112-195`).
  - `_lr_reverse_consumption`: recall con movimientos compensatorios (`:197-259`).
  - `_lr_waste_cancelled`: merma de cancelación idempotente con cantidades reales (`:261-318`).
  - `kds_set_state`: consume al pasar a preparación y revierte al volver a `new`; nunca bloquea la transición (`:323-337`).
  - `write`/`unlink`: procesan cambios de cantidad, evento de cancelación y merma antes de borrar (`:339-386`).

### 2.13 Otros
- `stock.move.lr_consume_event_id` (`models/stock_move.py:4-14`).
- `uom.uom._lr_category_root()`: raíz de `parent_path` como categoría en Odoo 20 (`models/uom_uom.py:4-15`).
- `auditlog.rule.lr_ensure_inventory_audit_rules()`: crea o enlaza reglas sin duplicar, útil en bases restauradas (`models/auditlog_rule.py:15-77`).
- `lr.pos.operation.operation_type` amplía con `inventory_split_rebalance`, `inventory_reversal`, `inventory_count` (`models/lr_pos_operation.py:4-18`).

## 3. Vistas, menús y datos

- Menús: "Inventario La Recaída" con Recetas, Costeo de barra, Eventos de consumo, Mermas y Conteos (`views/menu.xml:3-24`).
- Vistas de recetas, mermas, conteos y eventos (`views/lr_*_views.xml`), y página "Inventario" en la configuración del POS (`views/pos_config_views.xml:3-44`).
- Secuencias `lr.consume.event`, `lr.waste`, `lr.inventory.count` (`data/ir_sequence_data.xml:3-35`).
- Ubicación virtual de consumo, uso `production` (`data/stock_location_data.xml:2-12`).
- Crons: 86 automático cada 5 min, reintento de consumo cada 5 min, archivado mensual de eventos a 180 días (`data/ir_cron_data.xml:3-29`).
- Reglas de auditoría enlazadas por función (`data/auditlog_rules.xml:8`).

## 4. Frontend

`point_of_sale._assets_pos` (`__manifest__.py:28-34`):
- `static/src/js/inventory_screen.js:15-696`: componente `LrInventoryScreen` registrado en `pos_pages` (`:696`); edición de producto/mínimo/86, cascada y liberación, mermas, conteos y reintento de eventos.
- `static/src/xml/inventory_screen.xml:4`: plantilla `la_recaida_inventory.LrInventoryScreen`.

## 5. Seguridad

Grupo `group_lr_recipe_manager` (implica `pos_manager`) y ACL de los modelos en `seguridad.md`. El módulo eleva con `sudo` después de validar encargado/compañía en los RPC de escritura (`pos_config_86.py:230-238`, `:255-263`). Los sentinelas de servidor (`_LR_SKIP_CONSUME`, `_LR_RECIPE_TRANSITION`, `_LR_COUNT_APPLY`) impiden que un cliente los reproduzca por JSON-RPC.

## 6. Tests

- `test_recipe.py` (7): snapshot congelado, conversiones ml→L y kg→g, merma, versión publicada inmutable y única, rechazo de producto almacenable, ingrediente almacenable.
- `test_consume_event.py` (8): idempotencia en reintentos y duplicados, delta positivo/negativo, negativo permitido, evento aplicado no se reaplica, ubicación por estación, modificadores no consumen.
- `test_kds_integration.py` (11): cancelar antes/después de preparar, merma proporcional, recall reversible, venta con KDS apagado, sin doble consumo, KDS rechazado no consume, reembolso no repone, fallo de movimiento no bloquea KDS.
- `test_split_integration.py` (3): split parcial rebalancea sin merma y permite preparar la hija; split total conserva eventos.
- `test_86_cascade.py` (9), `test_86_provenance.py` (9), `test_86_release.py` (10): cascada, idempotencia, causas, liberación con y sin otras causas, permisos.
- `test_count.py` (4) y `test_inventory_conflict.py` (2): aplicar conteo, varios quants, conteo desactualizado, conflicto fresco.
- `test_cost_report.py` (7): costo de versión publicada, margen sobre precio neto, producto sin receta, IVA incluido, receta archivada.
- `test_security.py` (4): grupo implica manager, cajero lee pero no edita, no cambia cantidades, encargado registra merma.
- `test_pos_stock_coexistence.py` (2): producto almacenable sin receta usa solo stock del POS y no puede publicar receta.

## 7. Observaciones

1. El consumo y la merma son best-effort: cualquier excepción se registra y no bloquea KDS ni cobro (`pos_order_line.py:121-127`, `:333-336`, `lr_consume_event.py:245-258`).
2. Los eventos quedan en `error` y se reintentan por cron o desde la consola (`lr_consume_event.py:440-447`).
3. El costo de receta es estimado con el costo actual de ingredientes, no contabilidad (`lr_recipe.py:149-155`).
4. Publicar una receta de un producto almacenable se rechaza para no duplicar el descuento de `pos_stock` (`lr_recipe.py:235-244`).
5. El 86 automático nunca revierte un 86 manual (`pos_config_86.py:406-410`).
6. `lr_inventory_data` limita a 500 productos y 2000 quants (`pos_config_inventory.py:88`, `:103`).
7. Las cantidades de 86 automático se leen de almacenes de `env.companies`, no solo de la compañía del POS (`pos_config_86.py:366-372`).
8. La cancelación después de preparar no repone stock: documenta merma (`lr_consume_event.py:287-290`).
