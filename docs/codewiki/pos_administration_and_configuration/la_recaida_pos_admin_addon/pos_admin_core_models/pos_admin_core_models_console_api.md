# POS Admin Console API (`pos.config` RPC facade)

Server-side entry point of the in-POS manager console. Every screen of the console
(`LrAdminScreen`, `LrInventoryScreen`) talks to the backend through a set of
`@api.model` methods added to `pos.config` by the `la_recaida_pos_admin` addon.
Because the POS client does not ship a complete `session_info.groups`, the client
cannot decide permissions with `user.hasGroup`; the console therefore asks the ORM
for a capability snapshot (`lr_admin_access`) and calls one `lr_admin_*` method per
action. All guards, coercion and cross-company checks live in this file.

The file is `extra-addons/la_recaida_pos_admin/models/pos_config.py`
(`PosConfig`, `_inherit = "pos.config"`), and it is the base implementation that
other addons extend (`la_recaida_inventory` adds waste, counts and 86 cascades,
`la_recaida_pos_ops` adds reservations and split-check actions).

---

## 1. Purpose and scope

The facade provides four capabilities, all reachable from the POS UI over
`this.orm.call("pos.config", "<method>", [...])`:

| Capability | Representative methods |
|---|---|
| **Authorization probe** | `lr_admin_access` |
| **Terminal overview** | `lr_admin_snapshot`, `lr_system_data` |
| **Operational actions** | drawer open/close, deposit registration, KDS printer CRUD, station routing |
| **Back-office views** | `lr_inventory_data` / `lr_inventory_save`, `lr_reports_data` / `lr_reports_csv` / `lr_reports_pdf`, `lr_session_z`, `lr_config_data` / `lr_config_save` / `lr_config_export` / `lr_config_import` |

It is deliberately *not* a UI model: no new ORM models are declared here, only
methods on the existing `pos.config` plus one new field (`lr_auto_86`). The
related persistence lives in other modules — see
[the session/deposit sub-page](pos_admin_core_models_session_deposit.md) and the
sections below.

---

## 2. Position in the system

```mermaid
flowchart LR
    subgraph Client["POS client (OWL)"]
        AS["LrAdminScreen<br/>admin_screen.js"]
        IS["LrInventoryScreen<br/>inventory_screen.js"]
    end

    subgraph This["la_recaida_pos_admin / pos_config.py"]
        ACCESS["Guard helpers<br/>_lr_admin_is_manager / _viewer / _config"]
        SNAP["lr_admin_snapshot<br/>lr_system_data"]
        OPS["drawer / deposit / printers"]
        INV["lr_inventory_* / 86 recompute"]
        RPT["lr_reports_* / lr_session_z"]
        CFG["lr_config_data / save / export / import"]
    end

    subgraph Deps["Extensions reached from this facade"]
        BRAND["la_recaida_branding<br/>pos.config extensions"]
        CFGMOD["la_recaida_pos_config<br/>res.config.settings CHECK_PARAMS"]
        EMP["la_recaida_employees<br/>lr.pos.cash.drawer, hr.employee roles"]
        KDS["la_recaida_kds<br/>kds.printer, kds_station"]
        INVMOD["la_recaida_inventory<br/>lr.waste, lr.inventory.count, lr.inventory.86"]
        OPSMOD["la_recaida_pos_ops<br/>reservations, split check"]
        AUD["auditlog<br/>auditlog.log"]
    end

    AS --> ACCESS
    AS --> SNAP
    AS --> OPS
    AS --> RPT
    AS --> CFG
    IS --> INV
    ACCESS --> DEP["res.users.lr_is_pos_manager"]
    CFG --> CFGMOD
    OPS --> EMP
    OPS --> KDS
    INV --> INVMOD
    SNAP --> AUD
```

### Declared dependencies

From `extra-addons/la_recaida_pos_admin/__manifest__.py` (version `20.0.1.7.0`):
`point_of_sale`, `stock`, `pos_hr`, `la_recaida_branding`, `la_recaida_kds`,
`la_recaida_pos_config`, `la_recaida_employees`, `la_recaida_pos_ops`, `auditlog`.
The module also loads `data/ir_cron.xml` (the `_cron_lr_auto_86` schedule) and
`data/auditlog_rules.xml`; see [audit rule configuration](../audit_rule_configuration.md).

### Concrete cross-module dependencies used by this file

| Imported / called symbol | Provider |
|---|---|
| `lr_day_bounds` | `la_recaida_branding.models.lr_dates` — converts local day bounds to naive UTC |
| `CHECK_PARAMS` (as `_LR_CHECK_PARAMS_BY_FIELD`) | `la_recaida_pos_config.models.res_config_settings` |
| `res.users.lr_is_pos_manager()` | `la_recaida_branding.models.res_users` — single authority for "is POS manager" |
| `lr.pos.cash.drawer` (`_lr_active_for_session`, `_lr_expected_at`, `lr_open_drawer`, `lr_close`) | [la_recaida_employees](../../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md) |
| `pos.session.lr_deposit_*`, `lr_register_deposit` | `la_recaida_pos_admin/models/pos_session.py` — see [session deposit](pos_admin_core_models_session_deposit.md) |
| `hr.employee.lr_pos_employee_save`, `_lr_remove_pos_roles` | [la_recaida_employees](../../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md) |
| `kds.printer`, `pos.category.kds_station`, `pos.order.line.kds_state/kds_sent_at/...` | [la_recaida_kds](../../../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md) |
| `stock.quant`, `stock.location`, `stock.warehouse`, `product.template.is_storable` | Odoo `stock` |
| `auditlog.log` | [auditlog](../../../audit_compliance_and_quality_assurance/auditlog_addon.md) |
| `res.config.settings.lr_build_config_payload`, `lr.config.import` wizard | [la_recaida_pos_config](../../la_recaida_pos_config_addon.md) |
| `pos.config.lr_theme`, `lr_floor_view`, `lr_cash_float_amount`, `lr_drawer_*`, `lr_require_open_drawer` | [la_recaida_pos_config](../../la_recaida_pos_config_addon.md) |

---

## 3. Permission model

Authorization is expressed in three tiers, resolved on the server and returned as
booleans so the client can render the right UI:

```mermaid
flowchart TD
    U["RPC call from POS console"] --> C["_lr_admin_config(config_id)"]
    C -->|"not an int"| E1["UserError: punto de venta no valido"]
    C -->|"no record"| E2["UserError: punto de venta no existe"]
    C -->|"company not in env.companies"| E3["AccessError"]
    C --> OK["config record"]
    OK --> Q{"which guard?"}
    Q -->|"_lr_admin_require_viewer"| V{"lr_is_pos_manager OR<br/>group_lr_config_viewer"}
    Q -->|"_lr_admin_require_manager"| M{"lr_is_pos_manager"}
    Q -->|"lr_admin_access only"| A["return can_access / can_view / can_manage"]
    V -->|"false"| EA["AccessError"]
    M -->|"false"| EA
    V -->|"true"| PASS["execute method"]
    M -->|"true"| PASS
```

- **Manager** = `_lr_admin_is_manager()` → `env.user.lr_is_pos_manager()`. The
  authoritative definition lives in `la_recaida_branding` (`point_of_sale.group_pos_manager`
  or `base.group_system`). The `ADMIN_MANAGER_GROUP`
  (`la_recaida_pos_config.group_lr_config_manager`) constant is kept only for
  reference: it no longer decides anything.
- **Viewer** = manager **or** `la_recaida_pos_config.group_lr_config_viewer`.
- **Auditor** = `_lr_admin_is_auditor()`, an extension point that returns `False`
  here. It only affects `can_access`, so a module (e.g. the audit addon) can let
  a user open the console *only* for its own tab without granting `can_view`.
- **Inventory read** uses a weaker guard, `_lr_inventory_require_user()` →
  `point_of_sale.group_pos_user`; writes inside inventory still require the
  manager guard.

`lr_admin_access(config_id=None)` is the single probe the client uses on mount. It
always resolves the config first (so a foreign company is rejected even before the
permission question), then returns:

```json
{ "can_access": true, "can_view": true, "can_manage": false }
```

The `can_manage` flag is also re-sent inside `lr_admin_snapshot()["can_manage"]` and
as `can_edit` in `lr_config_data` / `lr_inventory_data`, so the UI stays consistent
after a role change without a reload.

---

## 4. Shared helpers

These private helpers are the invariant layer reused by every public method:

| Helper | Responsibility |
|---|---|
| `_lr_admin_config(config_id)` | coerce id to int, `exists()`, company membership check. Raises `UserError` for malformed/missing ids and `AccessError` for foreign companies. |
| `_lr_admin_today_bounds()` | today ± 1 day in the **user timezone**, converted to naive UTC by `lr_day_bounds` (Odoo stores naive UTC). |
| `_lr_admin_checklist(config)` | reads `la_recaida.pos_config.check.<key>.<config_id>` boolean params (`ir.config_parameter`, sudo). |
| `_lr_drawer_data(session)` | serialises the active `lr.pos.cash.drawer`; returns **`False`** (not `{}`) when there is none, because an empty dict is truthy in JS and would render "Gaveta: undefined". |
| `_lr_close_checklist(config, session)` | builds the close-of-shift pending list (see below). |
| `_lr_quantities_by_product(product_ids)` | one `stock.quant._read_group` over the view locations of `env.companies`, inactive quants included, rounded per product UoM — an explicit replication of `product.product.qty_available` so the console does not trigger one compute per product. |
| `_lr_csv_cell(value)` | CSV-injection guard: prefixes a quote when a text cell starts with `=`, `+`, `-`, `@`. |

### `CHECK_PARAMS` mapping

`CHECK_PARAMS` is derived from `res.config.settings` so both surfaces share one
source of truth:

```python
CHECK_PARAMS = {
    field.removeprefix("lr_check_"): param
    for field, param in _LR_CHECK_PARAMS_BY_FIELD.items()
}
```

The resulting keys are `printers`, `test_sale`, `pins`, `reports`; each is stored
as the boolean parameter `la_recaida.pos_config.check.<key>.<config_id>`. The same
parameters are read/written by the settings wizard's `_compute_lr_checks` /
`_lr_write_check`, which is why the console can toggle them through
`lr_config_save({... "checklist": {...}})` without duplicating the naming scheme.

### Close-of-shift checklist

`_lr_close_checklist` returns a list of `{key, label, severity, count, detail, ok}`
items and **never blocks**: only the core blocks, and only for draft orders.
Items emitted, in order:

| key | severity | meaning |
|---|---|---|
| `session` | `error` | no open session (single item returned early, `ok: False`) |
| `draft_orders` | `error` | draft orders in the session — "el nucleo bloquea el cierre con borradores" |
| `drawer` | `warning` | active cash drawer still to be counted |
| `clocked_in` | `warning` | `hr.attendance` rows without `check_out` for employees logged in the session |
| `tipped_paid` | `warning` | paid orders with `tip_amount > 0` |
| `paid_pending` | `info` | paid orders that will close with the session |
| `deposit` | `warning`/`info` | bank deposit: required-but-unregistered on a closed session, or "se registra al cerrar" while open |

---

## 5. RPC surface

### 5.1 Access

| Method | Guard | Returns |
|---|---|---|
| `lr_admin_access(config_id=None)` | config resolution only | `{can_access, can_view, can_manage}` |

### 5.2 Session, drawer and deposits

Thin orchestration over `lr.pos.cash.drawer` and `pos.session`; the state machines
themselves are documented in the employees and
[session deposit](pos_admin_core_models_session_deposit.md) pages.

| Method | Guard | Behaviour |
|---|---|---|
| `lr_open_drawer_for_employee(config_id, employee_id)` | manager | requires an `opened` session on the config; delegates to `lr.pos.cash.drawer.lr_open_drawer(session.id, employee_id)`; returns freshly serialised drawer data |
| `lr_close_drawer(config_id, drawer_id, counted_amount)` | manager | verifies the drawer belongs to the config, then calls `drawer.with_context(lr_pos_manager_console=True).lr_close(counted_amount)`; returns `{id, state, expected_amount, counted_amount, difference_amount}` |
| `lr_register_deposit(config_id, session_id, amount, note=False)` | manager | verifies the session belongs to the config, then `session.lr_register_deposit(...)`; returns deposit fields plus `day_complete` |

The `lr_pos_manager_console` context key is the explicit break-glass that lets the
cash-drawer ownership check accept a manager operating from the console instead of
the drawer owner (see `LrPosCashDrawer._lr_check_owner_or_manager`).

### 5.3 Overview snapshot

`lr_admin_snapshot(config_id=None)` — viewer guard. This is the largest read of the
console and returns a single JSON document:

```mermaid
sequenceDiagram
    participant UI as LrAdminScreen
    participant CFG as pos.config (console API)
    participant DB as ORM models
    UI->>CFG: lr_admin_access(config_id)
    CFG-->>UI: can_access, can_view, can_manage
    UI->>CFG: lr_admin_snapshot(config_id)
    CFG->>CFG: _lr_admin_config, _lr_admin_today_bounds
    CFG->>DB: pos.order paid/done in [start, end)
    CFG->>DB: pos.session opened (or last closed)
    CFG->>DB: restaurant.floor / table, hr.employee, pos.category, kds.printer
    CFG->>DB: product.template count, pos.order.line kds_state count
    CFG->>DB: auditlog.log count (base.group_system only)
    CFG-->>UI: config, today, session, counts, floors, employees, categories, printers, receipt_printers, checklist, drawer, close_checklist, system, can_manage
```

Payload contract:

| Key | Content |
|---|---|
| `config` | `config.read(CONFIG_FIELDS)` plus `id`, `name`, `company`, `currency`, `journal`, `closing_journal`, `module_pos_restaurant`, `module_pos_hr`, `payment_methods` |
| `today` | `sales`, `orders`, `average_ticket`, `payments` (one row per configured payment method, `type` included) |
| `session` | `state`, `name`, `start_at`, `orders`, `total_payments`, `cash_balance` |
| `counts` | `products`, `categories`, `tables`, `employees`, `printers`, `pending_kds` |
| `floors` | active floors with their active tables (`number`, `seats`) |
| `employees` | first 100 active employees of the config company (`name`, `job_id`, `work_phone`, `active`) |
| `categories` / `printers` / `receipt_printers` | `pos.category` (`kds_station`), `kds.printer`, and the config's `pos.printer` list |
| `checklist` | `_lr_admin_checklist` |
| `drawer` | `_lr_drawer_data(open session)` or `False` |
| `close_checklist` | `_lr_close_checklist(config, open session or last closed session)` |
| `system` | `odoo_version`, `database`, `audit_logs`, `backup_last` |
| `can_manage` | manager flag |

`CONFIG_FIELDS` (the whitelist exported in the snapshot) is intentionally narrow:
`iface_tax_included`, `session_closing_mode`, `session_closing_daily_hour`,
`lr_cash_float_amount`, `lr_drawer_require_note`, `lr_drawer_deposit_required`,
`lr_drawer_block_clocked_in`, `lr_require_open_drawer`, `iface_print_auto`,
`limit_categories`, `restrict_price_control`, `lr_theme`, `lr_floor_view`,
`receipt_header`, `receipt_footer`.

`audit_logs` is counted **only** when the `auditlog` model is installed *and* the
user has `base.group_system` (comment mark "M-2": a POS manager must not see audit
metadata of other companies or non-POS models). `backup_last` comes from the
`la_recaida.backup.last` system parameter written by `scripts/backup_odoo.sh`
(see [runtime deployment](../../../runtime_deployment_and_operational_resilience.md)).

### 5.4 Printers and KDS stations

| Method | Guard | Validation | Side effect |
|---|---|---|---|
| `lr_admin_printer_test(printer_id)` | manager | id coercion, `exists()` | `kds.printer.print_test()` |
| `lr_admin_printer_save(printer_id, vals)` | manager | `name` non-empty; `station` ∈ {`bar`, `kitchen`}; `ip` parsed with `ipaddress.ip_address`; `port` coerced and bounded to 1–65535 | create or `write` on `kds.printer`, returning the id |
| `lr_admin_printer_delete(printer_id)` | manager | id coercion, `exists()` | `unlink()` |
| `lr_receipt_printer_save(config_id, printer_id, vals)` | manager | printer must be in `config.receipt_printer_ids`; `printer_ip` non-empty, ≤200 chars, no `://`, no whitespace, optional `host:port` with port 1–65535; `paper_size` must be a valid `pos.printer` selection key; `timeout` in 1000–60000 ms | `write` on `pos.printer` |
| `lr_admin_set_station(category_id, station)` | manager | `station` ∈ {`bar`, `kitchen`, `none`}; category must exist | writes `pos.category.kds_station` |

The explicit IP/port validation here is the console-side mitigation for the
`kds.printer` model, which itself accepts any `ip`/`port` (SSRF finding recorded in
`audit_findings.json`). It rejects unparsable addresses and out-of-range ports, but
does **not** block private/link-local ranges.

### 5.5 Inventory and 86

```mermaid
flowchart TD
    START["lr_inventory_save(config_id, template_id, vals)"] --> G1["_lr_admin_require_manager"]
    G1 --> C1["_lr_admin_config + template coercion + company check"]
    C1 --> B1{"min_stock in vals?"}
    B1 -->|yes| W1["validate >= 0, write lr_min_stock (sudo)"]
    B1 -->|no| B2
    W1 --> B2{"location_id in vals?"}
    B2 -->|yes| Q1["validate location internal + company"]
    Q1 --> Q2["find stock.quant for product/location"]
    Q2 --> Q3{"quant.is_outdated?"}
    Q3 -->|yes| ERR1["UserError: el inventario cambio desde el conteo"]
    Q3 -->|no| Q4["write or create inventory_quantity, then action_apply_inventory"]
    Q4 --> Q5{"result is stock.inventory.conflict?"}
    Q5 -->|yes| ERR2["UserError: recuento desactualizado"]
    Q5 -->|no| B3
    B2 -->|no| B3{"is_86 in vals?"}
    B3 -->|yes| W2["write available_in_pos / lr_86_manual / lr_86_reason"]
    B3 -->|no| B4
    W2 --> B4{"config.lr_auto_86 and not manual?"}
    B4 -->|yes| R1["_lr_recompute_86(template)"]
    B4 -->|no| DONE["return True"]
    R1 --> DONE
```

| Method | Guard | Notes |
|---|---|---|
| `lr_inventory_data(config_id)` | `point_of_sale.group_pos_user` + config | up to 500 storable saleable templates (available in POS or with a POS category), 2000 quants, internal locations of the company. Rows carry `quantity`, `min_stock`, `available_in_pos`, `manual_86`, `reason`, `uom`, `tracking`. Counts: `products`, `low_stock`, `out_of_stock`, `locations`. `can_edit` mirrors the manager flag. |
| `lr_inventory_save(config_id, template_id, vals)` | manager | writes minimum stock, adjusts a quant in inventory mode and applies it, and/or toggles manual 86. **All product/quant writes are `sudo()` after the manager check**, because `point_of_sale.group_pos_manager` only has read access on products. |
| `lr_inventory_set_auto(config_id, enabled)` | manager | sets `lr_auto_86`; when enabled, recomputes every active template with `lr_min_stock > 0` |
| `_cron_lr_auto_86()` | scheduled | iterates all configs with `lr_auto_86`, computing the quantities **once** for the whole template set and reusing them per config |
| `_lr_recompute_86(templates, quantities=None)` | internal | selects storable, non-manual templates with `lr_min_stock > 0` and sets `available_in_pos = quantity > lr_min_stock`. Non-storable products are excluded on purpose: they have no quants and would be taken out of the POS. |

`_lr_recompute_86` is also triggered from the `pos.order` write hook defined in
`la_recaida_pos_admin/models/pos_order.py` (when an order reaches `paid`/`done` and
the config has `lr_auto_86`), and from the inventory count apply in
`la_recaida_inventory`. `lr_inventory_save` is extended by
`la_recaida_inventory` to record 86 provenance in `lr.inventory.86`; the cascade
and release endpoints (`lr_inventory_86_impact`, `lr_inventory_86_cascade`,
`lr_inventory_86_release_impact`, `lr_inventory_86_release`), the waste log and the
count endpoints (`lr_waste_log`, `lr_count_open`, `lr_count_save`, `lr_count_apply`)
belong to that module — see
[inventory control and availability](../../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/inventory_control_and_availability.md).

### 5.6 Reports and Z cut

`_lr_reports_bounds(period)` normalises the period: `week` = today − 6 days,
`month` = first day of the month, anything else = `today`. Bounds are computed with
`lr_day_bounds` in the user timezone so a 23:30 sale lands on the right day.

`lr_reports_data(config_id, period)` (viewer guard) aggregates paid/done orders of
the config within the bounds:

| Key | Aggregation |
|---|---|
| `totals` | `orders`, `sales`, `taxes`, `average_ticket` |
| `payments` | per payment method, sorted by amount desc |
| `employees` | per `order.employee_id` (`0` / "Sin empleado" bucket), amount + order count |
| `products` | top 10 lines by `price_subtotal_incl` |
| `hourly` | orders and amount per local hour |
| `kds` | from lines with `kds_sent_at`: `lines`, `prepared`, `ready`, `late` (>600 s), `avg_prep`, `avg_ready` |
| `sessions` | last 10 sessions with balances, deposit fields and `day_complete` |

Export methods reuse the same payload:

| Method | Guard | Output |
|---|---|---|
| `lr_reports_csv(config_id, period)` | viewer | `;`-delimited string produced with `csv.writer`; every text cell passes `_lr_csv_cell` to neutralise formula injection |
| `lr_reports_pdf(config_id, period)` | viewer | base64-encoded A4 PDF built with `reportlab` (totals, payment methods, top products, KDS metrics) |
| `lr_session_z(config_id, session_id)` | viewer | per-session Z-cut document: session header (balances, difference, deposit, `day_complete`, logged employees), totals, payments, currency, company, config |

The client renders the Z cut as printable 80 mm HTML from `lr_session_z`; the PDF
is generated server-side only for the period report.

### 5.7 Configuration console

`lr_config_data(config_id)` (viewer) returns `{values, selections, options, checklist, can_edit}`:

- `values` — the editable field set of `pos.config` (closing mode/hour, cash
  float, drawer flags, tax display, receipts, logo, pricelists, tip product,
  theme, floor view, journals, payment methods, floors, role lists) plus
  `customer_display_url = /lr/customer-display/<id>/<access_token>` and
  company contact data.
- `selections` — labels resolved through `_lr_config_selection`, which translates
  the core selection labels into Spanish for `session_closing_mode`,
  `iface_tax_included`, `lr_theme` and `lr_floor_view`.
- `options` — active payment methods, journals of the company, pricelists, tip
  products (limit 300), floors, employees (limit 300).
- `checklist` — same `CHECK_PARAMS` booleans as the snapshot.

`lr_config_save(config_id, vals)` (manager) is a **whitelist validator**: it never
writes `vals` directly but builds a `clean` dict field by field, then writes only
the fields whose value actually changed.

```mermaid
sequenceDiagram
    participant UI as LrAdminScreen
    participant CFG as pos.config.lr_config_save
    participant PARAM as ir.config_parameter
    participant EMP as hr.employee
    UI->>CFG: lr_config_save(config_id, values + checklist)
    CFG->>CFG: validate selections, hour 0-24, booleans, currency-rounded cash float
    CFG->>CFG: truncate text fields (4000 header/footer, 128 rest)
    CFG->>CFG: decode custom_logo base64, reject > 2 MB
    CFG->>CFG: resolve journal_id, closing_journal_id, pricelist_id, tip_product_id
    CFG->>CFG: verify payment_method_ids / floor_ids exist as a set
    CFG->>EMP: diff role lists, call lr_pos_employee_save / _lr_remove_pos_roles
    CFG->>CFG: config.write(changed values only, Command.set for m2m)
    CFG->>PARAM: set_bool for each checklist key
    CFG-->>UI: True
```

Details worth knowing when maintaining it:

- **Role lists are not written here.** `manager_employee_ids`,
  `cashier_employee_ids`, `supervised_employee_ids` and `restrictive_employee_ids`
  are resolved as *set differences* and delegated to
  `hr.employee.lr_pos_employee_save(config_id, employee_id, {name, role})` and
  `hr.employee._lr_remove_pos_roles(config, employee)`, because the employees
  module is the single authority that also applies capability presets.
- **The ticket logo** arrives as a browser data URL, is stripped of the
  `data:...;base64,` prefix, validated with `base64.b64decode(..., validate=True)`,
  rejected above 2 MB, and stored in the core `custom_logo` image field with
  `custom_logo_name` (≤64 chars). On the comparison step, `Image` fields are read
  as base64 (`to_base64`) so an unchanged logo does not rewrite the field on every
  save.
- **M2M fields** (`payment_method_ids`, `floor_ids`) are diffed and written with
  `Command.set` only when the id sets differ.
- **The checklist** block, when present, writes the boolean parameters of
  `CHECK_PARAMS` for that config id.

| Method | Guard | Behaviour |
|---|---|---|
| `lr_config_export(config_id)` | manager | instantiates `res.config.settings` with `pos_config_id` and returns `lr_build_config_payload()` serialised as pretty JSON (format `la_recaida_pos_config.v1`) |
| `lr_config_import(config_id, payload)` | manager | validates string payload, ≤ 8 MB, valid JSON, `format == "la_recaida_pos_config.v1"`, and `pos.config.id == config_id`; then creates a `lr.config.import` wizard with the raw bytes and calls `action_import()` |

### 5.8 System and audit

`lr_system_data(config_id)` (viewer) feeds the "Sistema" tab:

| Key | Content |
|---|---|
| `system` | `odoo_version`, `database`, `config_id`, `audit_today`, `backup_last` |
| `session` | current open session (`state`, `name`) and last session (`name`, `state`, `start`) |
| `last_sale` | last paid/done order (`name`, `date`, `amount`) |
| `audit` | up to 100 recent `auditlog.log` rows (`date`, `user`, `model`, `method`, `record`, `res_id`, `changes`) — **empty unless the user has `base.group_system`** |
| `can_view_audit` | the group result, so the UI can explain the empty list |
| `terminals` | other open sessions of the same config (`user`, `employee`, `start`, `orders`, `payments`) |
| `roles` | employee names per role list |
| `currency` | config currency symbol |

---

## 6. Console boot flow (client ↔ server)

```mermaid
sequenceDiagram
    participant UI as LrAdminScreen._init
    participant API as pos.config
    UI->>API: lr_admin_access(config_id)
    API-->>UI: can_access, can_view, can_manage
    alt can_access is false
        UI->>UI: stop, show no-permission state
    else can_view is false (auditor-only entry)
        UI->>UI: stop, another tab owns the section
    else
        UI->>API: lr_admin_snapshot(config_id)
        API-->>UI: overview payload
        opt tab == salon
            UI->>API: lr_reservations_data, lr_checks_data
        end
        opt tab in (ajustes, impresion)
            UI->>API: lr_config_data(config_id)
        end
        opt tab == reportes
            UI->>API: lr_reports_data(config_id, period)
        end
        opt tab == sistema
            UI->>API: lr_system_data(config_id)
        end
    end
```

The `salon` tab calls `lr_reservations_data`, `lr_checks_data`,
`lr_checks_combine` and `lr_checks_undo`, which are **not** defined in this file:
they come from the `pos_ops` extension of `pos.config` — see
[la_recaida_pos_ops](../../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md).
The inventory screen likewise calls inventory-specific endpoints implemented in
`la_recaida_inventory`. This module only owns the shared guards those extensions
reuse (`_lr_admin_config`, `_lr_admin_require_manager`, `_lr_admin_require_viewer`,
`_lr_quantities_by_product`).

---

## 7. Validation and error conventions

Every public method follows the same sequence, which keeps the error surface
predictable for the OWL client (which renders `error.data.message`):

1. **Guard first** (`_lr_admin_require_manager` / `_lr_admin_require_viewer`), so a
   user without rights never learns whether the id exists.
2. **Config resolution** via `_lr_admin_config` (type coercion + `exists()` +
   company membership).
3. **Argument coercion** in a `try/except (TypeError, ValueError)` that raises
   `UserError` with a user-facing Spanish message — never a raw traceback.
4. **Ownership checks** for referenced records (`pos.session.config_id == config`,
   `lr.pos.cash.drawer.config_id == config`, `printer in config.receipt_printer_ids`,
   `template.company_id == config.company_id`, `location.company_id`).
5. **Range/format validation** (`0 <= hour <= 24`, cash float ≥ 0, timeout
   1000–60000, port 1–65535, station enumerations, base64 logo ≤ 2 MB).
6. **Targeted `AccessError`** for cross-company access and permission denials;
   `UserError` for invalid data.

Two deliberate "optimistic concurrency" signals exist in the quant path: a
`stock.quant.is_outdated` check and a `stock.inventory.conflict` detection after
`action_apply_inventory()`. Both raise a `UserError` that tells the operator to
reload the count instead of pretending the adjustment succeeded.

```mermaid
stateDiagram-v2
    [*] --> Guard
    Guard --> Config: permitted
    Guard --> Error: AccessError
    Config --> Coerce: config exists and in company
    Config --> Error: UserError / AccessError
    Coerce --> Validate
    Validate --> Write: valid
    Validate --> Error: UserError
    Write --> [*]: payload or True
    Error --> [*]
```

---

## 8. Extension points

| Hook | Purpose |
|---|---|
| `_lr_admin_is_auditor()` | let an addon grant `can_access` (but not `can_view`) to its own tab |
| `_lr_admin_config(config_id)` | required by every extension to resolve and authorise the terminal |
| `_lr_admin_require_manager()` / `_lr_admin_require_viewer()` | reusable guards for extension methods |
| `_lr_quantities_by_product(product_ids)` | batched availability for any extension that needs `qty_available` |
| `_lr_recompute_86(templates, quantities=None)` | recompute automatic 86 from a set of templates |
| `lr_inventory_data` / `lr_inventory_save` | overridden by `la_recaida_inventory` (ingredients, pending events, waste reasons, 86 provenance) |
| `pos.config` methods defined elsewhere that share this facade's contract | `lr_reservations_*`, `lr_checks_*`, `lr_split_*` (pos_ops); `lr_waste_log`, `lr_count_*`, `lr_inventory_86_*`, `lr_event_retry` (inventory) |

When adding a new console endpoint, keep the shape used here: `@api.model`, first
parameter `config_id`, guard → `_lr_admin_config` → coercion → ownership →
validation, returning plain JSON-serialisable data.

---

## 9. Related documentation

- [POS admin addon overview](../../la_recaida_pos_admin_addon.md) — module tree, hooks, assets
- [POS admin core models](../pos_admin_core_models.md) — the model set this file belongs to
- [Session and deposit model extensions](pos_admin_core_models_session_deposit.md) — `lr_deposit_*`, `lr_day_complete`
- [Audit rule configuration](../audit_rule_configuration.md) — `auditlog.rule` bootstrap referenced by `lr_system_data`
- [POS admin frontend screens](../pos_admin_frontend_screens.md) — the OWL components that call these RPCs
- [Customer display controller](../customer_display_controller.md) — the public endpoint whose URL is exposed in `lr_config_data`
- [la_recaida_pos_config](../../la_recaida_pos_config_addon.md) — `CHECK_PARAMS`, export/import wizards, `lr_theme`, drawer settings
- [la_recaida_pos_standard](../../la_recaida_pos_standard_addon.md) — standard/preset configuration values consumed by the console
- [la_recaida_employees](../../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md) — cash drawer, roles, capability presets of the role lists
- [la_recaida_kds](../../../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md) — `kds.printer`, `kds_station`, KDS metrics used in reports
- [la_recaida_inventory](../../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon.md) — stock adjustments, counts, waste, 86 cascades
- [la_recaida_branding](../../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md) — `lr_is_pos_manager`, `lr_day_bounds`
- [auditlog](../../../audit_compliance_and_quality_assurance/auditlog_addon.md) — `auditlog.log` records surfaced in the System tab
- [Runtime deployment](../../../runtime_deployment_and_operational_resilience.md) — `la_recaida.backup.last` parameter reported by the console
