---
name: odoo-pos-20
description: Mapa técnico verificado del POS de Odoo 20 Community (point_of_sale, pos_restaurant, pos_hr) y flujo de verificación obligatoria contra el fuente. Usar al escribir Python, OWL o XML para extra-addons/la_recaida_*, tocar pos.order, pos.session, pagos, propinas, reembolsos, carga de datos del POS, rutas RPC, KDS, impresión o tests del POS.
---

# Odoo 20 POS: mapa técnico verificado + verificación primero

Hechos de este documento verificados el 2026-12-09 contra:
- `odoo/odoo` rama **20.0**, commit `4585e0391b` (fuente real, no blogs).
- `uastasiforbusiness/la-recaida-bar-pos` rama **main**, commit `63d57f5131` (módulos del bar).

La copia local del repo puede diferir de GitHub main: ante duda, re-verifica contra el
fuente local o la BD. Nada de Odoo 17/18/19 mezclado aquí.

## Regla de oro: verificar antes de afirmar

ANTES de usar un modelo, campo, ruta o API:

1. **Fuente local**: `reference/odoo-20.0/addons/<addon>/` (crear/actualizar con
   `scripts/fetch-odoo-src.sh`; solo lectura, gitignored). grep/codegraph sobre el fuente
   manda sobre cualquier recuerdo. CodeGraph tiene un índice propio:
   - CLI: `codegraph explore -p reference/odoo-20.0 "<símbolo o flujo>"`
   - MCP: pasa `--projectPath "$(pwd)/reference/odoo-20.0"` desde la raíz del repo; sin
     esa ruta el MCP consulta el índice raíz y puede no encontrar símbolos de Odoo.
2. **Fallback sin clon**: fuente crudo en
   `https://raw.githubusercontent.com/odoo/odoo/20.0/addons/<addon>/<ruta>`.
3. **BD real (MCP `odoo-db`, solo lectura)**:
   ```sql
   SELECT model, name FROM ir_model WHERE model LIKE 'pos.%' ORDER BY model;
   SELECT name, ttype, relation, required FROM ir_model_fields
   WHERE model = 'pos.order' AND name ILIKE '%tip%';
   SELECT id, name, iface_tax_included, iface_tipproduct, module_pos_hr,
          module_pos_restaurant, journal_id, closing_journal_id
   FROM pos_config WHERE id = 2;
   ```
4. Si no aparece en el fuente ni en la BD, **no existe**: no lo inventes. Declara la
   incertidumbre en el plan en vez de improvisar.

## Modelos y campos verificados (rama 20.0)

### point_of_sale
- `pos.order` (`pos_order.py`): `state` = **draft / cancel / paid / done** ('done' = Posted).
  NO existe estado `invoiced`; la facturación se consulta con `is_singly_invoiced` /
  `is_globally_invoiced`. Importes: `amount_total`, `amount_tax`, `amount_paid`,
  `amount_return`, `amount_difference`. Propina: `is_tipped`, `tip_amount`. Reembolso:
  `is_refund`, `refunded_order_id` (compute vía líneas). `session_id`, `config_id` (stored).
- `pos.order.line` (`pos_order_line.py`): `order_id` (required, ondelete cascade), `qty`,
  `price_unit`, `discount`, `price_subtotal`, `price_subtotal_incl`, `tax_ids`,
  `refunded_qty`, `refunded_orderline_id` / `refund_orderline_ids` (el reembolso se liga
  LÍNEA a LÍNEA, no solo orden a orden).
- `pos.payment` (`pos_payment.py`): `pos_order_id`, `amount`, `payment_method_id`,
  `payment_status` (Char; vacío o `done` = confirmado), `session_id` (stored).
  **El cambio se registra como pago de importe negativo.**
  `amount_paid` = Σ pagos con status vacío/done; `amount_return` = −Σ pagos negativos.
- `pos.payment.method` (`pos_payment_method.py`): `type` = **cash / bank / pay_later**,
  con constraint `type == journal_id.type`; `journal_id`.
- `pos.session` (`pos_session.py`): `state` = **opening_control / opened / closing_control /
  closed**. Caja vía `bank_statement_id` → `account.bank.statement`
  (`balance_start`, `balance_end` calculado, `balance_end_real` contado; los tres stored).
  `opening_balance` / `closing_balance` (related al extracto), `closing_difference`
  (compute = closing − opening), `bank_statement_line_ids`, `get_cash_in_out_list()`,
  `start_at`, `stop_at`, `config_id`, `user_id`.
- `pos.config` (`pos_config.py`): `iface_tax_included` = subtotal/total (default total),
  `journal_id`, `closing_journal_id`, `iface_tipproduct`, `tip_product_id` (producto nativo
  "Tips", `default_code = TIPS`, **sin impuestos** en `point_of_sale_data.xml`),
  `module_pos_restaurant`, `module_pos_hr`, `default_preset_id`.
- `pos.prep.order` / `pos.prep.line` (`pos_prep_order.py`, `pos_prep_line.py`): preparación
  de cocina en el core. `pos.prep.order`: `pos_order_id`, `prep_line_ids`, `uuid`.
  `pos.prep.line`: `prep_order_id`, `pos_order_line_id`, `quantity`, `cancelled`, `uuid`,
  `product_id`, `attribute_value_ids`, combos. Sin selección de estados propia.
  **Revisar antes de extender `la_recaida_kds`: no duplicar lo nativo.**
- `pos.preset` (`pos_preset.py`): presets de configuración por tipo de servicio:
  `pricelist_id`, `fiscal_position_id`, `identification` (none/address/name), `is_return`
  (modo devolución: cantidades negativas).
- `pos.printer` (`pos_printer.py`): `printer_type`, `use_type` = **preparation / receipt**,
  `product_categories_ids`, `pos_config_ids`, `printer_ip`, `use_lna`, `use_cashdrawer`,
  `paper_size`. Impresión nativa por red: comparar con `kds.printer` antes de duplicar.
- `pos.bill` (`pos_bill.py`): denominaciones de caja (`name`, `value`, `pos_config_ids`).
- `pos.note` (`pos_note.py`): notas predefinidas (`name`, `sequence`, `color`).
- `pos.load.mixin` (`pos_load_mixin.py`): carga de datos al frontend con
  `_load_pos_data_domain(data)`, `_load_pos_data_fields(config)`, `_load_pos_data_read(...)`.
  **Un campo Python nuevo NO llega al frontend si no se agrega a `_load_pos_data_fields`.**
  Ejemplo real del core: `pos_restaurant/models/pos_category.py` hace
  `return super()._load_pos_data_fields(config) + ['course_id']`.
- `account.tax.compute_all` existe en 20 (`addons/account/models/account_tax.py`) y acepta
  `handle_price_include=True` para precios con impuesto incluido: único cálculo de
  impuestos válido.

### pos_restaurant
- `restaurant.floor` y `restaurant.table` (ambos en `pos_restaurant.py`): floor con
  `name`, `pos_config_ids`, `table_ids`, `sequence`, `active`, `floor_plan_layout` (Json);
  table con `floor_id`, `table_number`, `seats`, `parent_id`, `parent_side`, `active`,
  `floor_plan_layout`. **La mesa NO tiene estado de ocupación almacenado**: se deriva de
  las órdenes (`pos.order.duration` es compute).
- `pos.order` extendido: `table_id`, `customer_count`, `course_ids`, `duration` (compute).
  No hay método de división (`split`) en los modelos: la división es lógica del frontend.
- `pos.course` (`pos_course.py`): `name`, `sequence`, `category_ids`
  (`pos.category.course_id`). `restaurant.order.course` (`restaurant_order_course.py`):
  `course_id`, `fired`, `fired_date`, `uuid`, `index`, `order_id`, `line_ids`
  (`pos.order.line.course_id`). Cursos/tiempos nativos: "fired" = enviado a preparación.
- `pos_hr`: `hr.employee.pin` (se carga hasheado sha1), `pos.order.employee_id` (Cashier)
  y `cashier` (compute stored). Login por PIN con `module_pos_hr`.

### Módulos del bar (verificados en GitHub main @ 63d57f5131)
- `la_recaida_kds`: `pos.order.line.kds_state` = **new / preparing / ready / done**,
  `kds_sent_at`, `kds_done_at`; `pos.order.write()` pasa a `done` las líneas con estación
  cuando `state` cambia a paid/done (el hook también menciona `invoiced`, valor que NO
  existe en la selección 20: rama muerta heredada, limpiar al tocar ese archivo).
  `kds.printer`: IP, puerto 9100, `COLS = 48`, codepage PC437 (`ESC t 0`), socket con
  timeout 3 s; `OSError` → `_logger.warning` (no bloquea). Tests en `tests/test_kds.py`.
- `auditlog` (OCA vendorizado): `auditlog.rule` con `model_name` (stored) y
  `state` = **draft / confirmed**.

## Frontend POS (OWL)

Estructura real en 20: `addons/point_of_sale/static/src/app/` con `store/`, `services/`,
`screens/`, `components/`, `models/`, `plugins/`, `hooks/`, `pos_app.js`,
`service_worker.js`, `customer_display/`.

- Extender SIEMPRE por patch/registro desde `la_recaida_*` (patrón de
  `la_recaida_branding`), nunca editando el core. XML con `xpath` sobre templates del core.
- Campo nuevo en el servidor → agregarlo a la carga (`pos.load.mixin`, ver arriba) o el
  frontend nunca lo ve. Error #1 al extender el POS.
- Tras cambiar JS/XML/SCSS, Odoo regenera el bundle; forzar si hace falta (procedimiento
  documentado en el README del repo: borrar `ir_attachment` de
  `point_of_sale.assets_prod%` y reiniciar Odoo).

## Rutas y RPC

- UI del POS: `/pos/ui/<config_id>` y `/pos/ui/<config_id>/<subpath>` (aliases legacy
  `/pos/web` y `/pos/ui` siguen existiendo en `controllers/main.py`).
- RPC: `type='jsonrpc'` (no `json`), p. ej. `/pos/ping`. Validar ids recibidos y escapar
  todo contenido contra XSS en servidor y cliente (patrón ya usado en `la_recaida_kds`).

## Tests

- Python: `docker compose exec odoo odoo -d odoo_pos --test-tags /<modulo> --stop-after-init`.
- Tours JS del POS: `addons/point_of_sale/static/tests/pos/tours/` (plantillas reales del
  core 20) + `data/point_of_sale_tour.xml`. Tour mínimo del bar: abrir sesión → mesa →
  orden bebidas+alimentos → envío KDS → pago mixto → cierre con arqueo.
- Cada invariante automatizable de `docs/pos-invariantes.md` debe terminar en un test.

## Trampas de versión (17/18/19 → 20)

- Estados de `pos.order`: solo draft/cancel/paid/done. Código que espera `posted` o
  `invoiced` como estado está mal en 20.
- Caja de sesión: ya no son los campos `cash_register_*` de versiones viejas; ahora es
  `bank_statement_id` + `account.bank.statement` (ver arriba).
- Carga al frontend: `_load_pos_data_fields` del mixin, no los loaders antiguos.
- OCA/pos 20.0 casi vacío (solo `pos_config_logo` según el README del repo, dic-2026):
  no asumir que un módulo OCA de la 19 existe para la 20.
- Snippets de blogs con OWL 1, rutas viejas o campos renombrados: no copiar; verificar.
