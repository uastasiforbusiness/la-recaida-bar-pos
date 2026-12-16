# POS Admin Console API (`pos.config` RPC surface)

The **Console API** is the server-side half of the manager console that lives inside the POS
(`LrAdminScreen` / `LrInventoryScreen`). It is not a controller: it is a set of
`@api.model` RPC methods added to the core `pos.config` model by the
`la_recaida_pos_admin` addon, called from the browser through the POS ORM service
(`this.orm.call("pos.config", "<method>", [...])`).

Every method follows the same contract:

1. **Resolve and scope the configuration** — `_lr_admin_config(config_id)` validates the id and
   the user's company access.
2. **Check a permission tier** — viewer, manager, POS inventory user, or no check at all
   (the permission probe itself).
3. **Coerce and validate the payload** — every value coming from the browser is cast, range
   checked and, where relevant, re-fetched from the ORM before being written.
4. **Return plain JSON-serialisable data** (dicts/lists/strings/base64) — never recordset ids
   the client would have to re-read.

The addon manifest declares the dependency set that makes these methods meaningful:
`point_of_sale`, `stock`, `pos_hr`, `la_recaida_branding`, `la_recaida_kds`,
`la_recaida_pos_config`, `la_recaida_employees`, `la_recaida_pos_ops`, `auditlog`
(`extra-addons/la_recaida_pos_admin/__manifest__.py`, version `20.0.1.7.0`).

---

## 1. Where the code lives

There is **no single `models/pos_config.py`**. The console API is a *class split*: five files
each declare `class PosConfig(models.Model): _inherit = "pos.config"`, and Odoo merges them
into one registry class. `models/__init__.py` fixes the load order, which matters because
`pos_config_settings.py` imports `CHECK_PARAMS` from `pos_config_admin.py`.

| File | Section | Public console methods |
| --- | --- | --- |
| `models/pos_config_admin.py` | Permissions, helpers, read snapshot, printer & category administration | `lr_admin_access`, `lr_admin_snapshot`, `lr_admin_printer_test`, `lr_admin_printer_save`, `lr_admin_printer_delete`, `lr_receipt_printer_save`, `lr_admin_set_station` |
| `models/pos_config_drawer.py` | Cash drawer and bank deposit actions | `lr_open_drawer_for_employee`, `lr_close_drawer`, `lr_register_deposit` |
| `models/pos_config_inventory.py` | Inventory screen and automatic 86 | `lr_inventory_data`, `lr_inventory_save`, `lr_inventory_set_auto` |
| `models/pos_config_reports.py` | Sales reports, Z cut, CSV/PDF exports | `lr_reports_data`, `lr_session_z`, `lr_reports_csv`, `lr_reports_pdf` |
| `models/pos_config_settings.py` | Full terminal configuration (read, save, export, import) | `lr_config_data`, `lr_config_save`, `lr_config_export`, `lr_config_import` |
| `models/pos_config_system.py` | System / session / audit telemetry | `lr_system_data` |

The sibling files in the same folder contribute the *state* this API reads and writes and are
documented separately:

* `models/pos_session.py` (deposit fields + `lr_register_deposit`) →
  [session deposit controls](pos_admin_backend_models_session_deposit_controls.md)
* `models/product_template.py`, `models/pos_order.py`, `models/auditlog_rule.py`
  (86 thresholds, recompute trigger, audit rule bootstrap) →
  [audit rule bootstrap](pos_admin_backend_models_audit_rule_bootstrap.md)

```mermaid
flowchart TD
    subgraph Browser["POS client (OWL)"]
        Admin["LrAdminScreen"]
        Inv["LrInventoryScreen"]
    end

    subgraph Addon["la_recaida_pos_admin / models"]
        Perm["pos_config_admin.py<br/>guards + snapshot + printers"]
        Drawer["pos_config_drawer.py<br/>drawer + deposit actions"]
        InvMod["pos_config_inventory.py<br/>inventory + 86"]
        Rep["pos_config_reports.py<br/>reports + Z + csv/pdf"]
        Cfg["pos_config_settings.py<br/>config read/save/import"]
        Sys["pos_config_system.py<br/>system telemetry"]
    end

    subgraph Core["Odoo registry: single pos.config class"]
        PC["pos.config"]
    end

    subgraph Deps["Downstream models"]
        Sess["pos.session"]
        Order["pos.order"]
        DrawerM["lr.pos.cash.drawer"]
        Printer["kds.printer / pos.printer"]
        Prod["product.template"]
        Quant["stock.quant"]
        Cat["pos.category"]
        Audit["auditlog.log"]
        Param["ir.config_parameter"]
    end

    Admin --> PC
    Inv --> PC
    Browser --> PC
    PC --> Perm
    PC --> Drawer
    PC --> InvMod
    PC --> Rep
    PC --> Cfg
    PC --> Sys
    Perm --> Sess
    Perm --> Order
    Perm --> DrawerM
    Perm --> Printer
    Perm --> Audit
    Perm --> Param
    InvMod --> Prod
    InvMod --> Quant
    Rep --> Order
    Rep --> Sess
    Cfg --> Param
    Sys --> Sess
    Sys --> Audit
    Perm --> Cat
```

---

## 2. Permission model

The console has a **three-tier** model resolved entirely on the server. The POS client does not
receive a complete `session_info.groups`, so `user.hasGroup` on the browser side is unreliable
for managers; the ORM is the only authority.

| Tier | Predicate | Backing group |
| --- | --- | --- |
| Manager (write everything) | `_lr_admin_is_manager()` | `res.users.lr_is_pos_manager()` → `point_of_sale.group_pos_manager` **or** `base.group_system` |
| Viewer (read the console) | `_lr_admin_is_viewer()` | manager **or** `la_recaida_pos_config.group_lr_config_viewer` |
| Section access (audit tab) | `_lr_admin_is_auditor()` | extension point, returns `False` here |

`ADMIN_MANAGER_GROUP` (`la_recaida_pos_config.group_lr_config_manager`) is imported for
reference but **deliberately does not decide anything** — the single authority is
`res.users.lr_is_pos_manager`, defined in the branding addon
([branding addon](../../la_recaida_branding_addon.md)). Any other `la_recaida_*` module
re-uses it instead of redefining the check.

`lr_admin_access(config_id=None)` is the only un-gated entry point (it still calls
`_lr_admin_config`, so company scoping applies). It answers the client what it may render:

```python
{"can_access": can_view or auditor, "can_view": can_view, "can_manage": is_manager}
```

`can_access=True, can_view=False` is the signal for "entered through a section permission
(auditor) but not through the console" — the frontend stops at that point.

```mermaid
flowchart TD
    Start["Client calls a console method"] --> Resolve{"_lr_admin_config(config_id)"}
    Resolve -->|not an int| E1["UserError: punto de venta no válido"]
    Resolve -->|missing record| E2["UserError: no existe"]
    Resolve -->|company not in env.companies| E3["AccessError: sin acceso a la compañía"]
    Resolve --> Guard{"Which guard?"}
    Guard -->|"_lr_admin_require_manager"| M{"user.lr_is_pos_manager()"}
    Guard -->|"_lr_admin_require_viewer"| V{"manager or group_lr_config_viewer"}
    Guard -->|"_lr_inventory_require_user"| U{"point_of_sale.group_pos_user"}
    M -->|False| E4["AccessError: necesitas permisos de encargado"]
    V -->|False| E5["AccessError: no tienes permisos para abrir la consola"]
    U -->|False| E6["AccessError: no tienes acceso al inventario del POS"]
    M -->|True| Body["Validate payload, run ORM logic"]
    V -->|True| Body
    U -->|True| Body
    Body --> Out["Return plain dict / str / base64"]
```

Note that `lr_admin_snapshot` and the reports are **viewer**-gated but the test
`test_cashier_denied_on_manager_methods` asserts an `AccessError` for a plain POS user
(`group_pos_user`) on those reads — a plain cashier is neither manager nor viewer.

---

## 3. Request lifecycle

```mermaid
sequenceDiagram
    autonumber
    participant UI as LrAdminScreen
    participant ORM as POS ORM service
    participant CFG as pos.config console API
    participant DB as pos.order / pos.session / auditlog.log

    UI->>ORM: call pos.config lr_admin_access with config id
    ORM->>CFG: lr_admin_access(config_id)
    CFG-->>UI: can_access, can_view, can_manage
    alt can_view is false
        UI->>UI: show nothing, stop loading
    else can_view is true
        UI->>ORM: call pos.config lr_admin_snapshot with config id
        ORM->>CFG: lr_admin_snapshot(config_id)
        CFG->>CFG: _lr_admin_require_viewer then _lr_admin_config
        CFG->>DB: today orders, open session, floors, employees
        DB-->>CFG: recordsets
        CFG-->>UI: config, today, session, counts, checklists, system
        UI->>ORM: call pos.config lr_reports_data with config id and period
        ORM->>CFG: lr_reports_data(config_id, period)
        CFG->>DB: orders, payments, lines, kds timestamps
        CFG-->>UI: totals, payments, employees, products, hourly, kds, sessions
    end
```

Tab-specific loads follow the same pattern: `salon` also calls
`hr.employee.lr_pos_employee_directory` (see
[employee operations](../../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon/pos_employee_operations.md)),
`reportes` calls `lr_reports_data` / `lr_session_z`, `ajustes` and `impresion` call
`lr_config_data`, `sistema` calls `lr_system_data`.

---

## 4. API reference

### 4.1 Permission probe and helpers (`pos_config_admin.py`)

| Method | Guard | Returns / effect |
| --- | --- | --- |
| `lr_admin_access(config_id=None)` | company scope only | `{"can_access", "can_view", "can_manage"}` |
| `_lr_admin_config(config_id)` | company scope | `pos.config` record; raises `UserError` on bad id / missing record, `AccessError` on foreign company |
| `_lr_admin_today_bounds()` | — | `(start, end)` UTC-naive datetimes from `lr_day_bounds(env.user.tz, today, today+1)` |
| `_lr_admin_checklist(config)` | — | `{key: bool}` read from `ir.config_parameter` keys `<param>.<config_id>` |
| `_lr_admin_is_manager()` / `_lr_admin_is_viewer()` / `_lr_admin_is_auditor()` | — | tier predicates; `_lr_admin_is_auditor` is the documented extension point |
| `_lr_admin_require_manager()` / `_lr_admin_require_viewer()` | — | raise `AccessError` with a user-facing message |

`CHECK_PARAMS` is derived from the same source as the backend wizard
(`res.config.settings.CHECK_PARAMS` in `la_recaida_pos_config`), stripping the `lr_check_`
field prefix. That keeps the in-POS checklist and the Odoo form field showing the same
`ir.config_parameter` value
([control center](../../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_config_addon/la_recaida_pos_config_control_center.md)).

### 4.2 Read snapshot — `lr_admin_snapshot(config_id=None)`

Viewer-gated. One round trip feeds the eight read-only console tabs.

| Section | Contents |
| --- | --- |
| `config` | `CONFIG_FIELDS` plus `id`, `name`, `company`, `currency`, `journal`, `closing_journal`, `module_pos_restaurant`, `module_pos_hr`, `payment_methods` |
| `today` | `sales`, `orders`, `average_ticket`, `payments[]` (one row per payment method of the config, including zero rows) |
| `session` | `state`, `name`, `start_at`, `orders`, `total_payments`, `cash_balance` (`current_cash_register_balance`) |
| `counts` | `products`, `categories`, `tables`, `employees`, `printers`, `pending_kds` |
| `floors` | active floors with active tables (`id`, `number`, `seats`) |
| `employees` | first 100 active employees of the config company (`name`, `job_id`, `work_phone`, `active`) |
| `categories` | `pos.category` rows with `kds_station` |
| `printers` | `kds.printer` rows (`station`, `ip`, `port`, `auto_print`, `active`) |
| `receipt_printers` | the config's `pos.printer` rows limited to receipt-relevant fields |
| `checklist` | onboarding checklist booleans |
| `drawer` | `False` or the active drawer summary |
| `close_checklist` | shift-close advisory items (see below) |
| `system` | `odoo_version`, `database`, `audit_logs`, `backup_last` |
| `can_manage` | mirror of the manager tier, so the UI can hide write buttons |

Two subtleties worth preserving:

* `_lr_drawer_data(session)` returns **`False`, not `{}`**, when there is no active drawer.
  An empty dict is truthy in JavaScript, which made the client render
  `Gaveta: undefined`.
* `pending_kds` counts lines in `new`/`preparing`/`ready` whose order belongs to an **opened**
  session of this config only.

#### Close checklist (`_lr_close_checklist`)

`_lr_close_checklist(config, session)` produces advisory items that **warn but do not block**
(the only hard blocker is drafts, which the core itself refuses to close):

| Key | Severity | Condition |
| --- | --- | --- |
| `draft_orders` | `error` | `pos.order` in `draft` inside the session |
| `drawer` | `warning` | an active (`open`/`paused`) drawer exists |
| `clocked_in` | `warning` | `hr.attendance` still open for an employee logged in the session |
| `tipped_paid` | `warning` | paid orders with `tip_amount > 0` |
| `paid_pending` | `info` | paid orders that will be closed with the session |
| `deposit` | `warning` / `info` | closed session with `lr_drawer_deposit_required` and no bank deposit registered |

When there is no open session and none closed, the whole checklist collapses to a single
`{"key": "session", "severity": "error"}` item.

### 4.3 Cash drawer and deposit (`pos_config_drawer.py`)

| Method | Guard | Behaviour |
| --- | --- | --- |
| `lr_open_drawer_for_employee(config_id, employee_id)` | manager | Opens a drawer for the employee on the config's **open** session via `lr.pos.cash.drawer.lr_open_drawer`, returns the drawer summary |
| `lr_close_drawer(config_id, drawer_id, counted_amount)` | manager | Re-fetches the drawer, asserts it belongs to the config, closes it with the `lr_pos_manager_console` context so the drawer model treats the caller as an authorised manager. Returns `id`, `state`, `expected_amount`, `counted_amount`, `difference_amount` |
| `lr_register_deposit(config_id, session_id, amount, note=False)` | manager | Delegates to `pos.session.lr_register_deposit`, returns `id`, `deposit_amount`, `deposit_registered`, `deposit_date`, `day_complete` |

The deposit write is additionally protected on the session itself (manager-only, closed
sessions immutable) — see
[session deposit controls](pos_admin_backend_models_session_deposit_controls.md).
The drawer semantics (single active drawer per session, expected amount computation) belong to
[employee operations](../../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon/pos_employee_operations.md).

### 4.4 Printers and KDS stations (`pos_config_admin.py`)

| Method | Guard | Validation |
| --- | --- | --- |
| `lr_admin_printer_test(printer_id)` | manager | Calls `kds.printer.print_test()` which itself requires `group_pos_manager`; returns `True` |
| `lr_admin_printer_save(printer_id, vals)` | manager | name required; `station` ∈ `bar`/`kitchen`; `ip` via `ipaddress.ip_address`; `port` 1–65535 (default 9100); `company_id` forced to `env.company` |
| `lr_admin_printer_delete(printer_id)` | manager | unlinks an existing `kds.printer` |
| `lr_receipt_printer_save(config_id, printer_id, vals)` | manager | printer must be in `config.receipt_printer_ids`; `printer_ip` ≤ 200 chars, no scheme, no whitespace, optional `host:port` with port 1–65535; `paper_size` must be in the field selection; `timeout` 1000–60000 ms |
| `lr_admin_set_station(category_id, station)` | manager | `station` ∈ `bar`/`kitchen`/`none`; writes `pos.category.kds_station` |

Printer network constraints (private range only) are enforced at model level by
`kds.printer._check_network_target`; the console validates first so the user gets a friendly
message. See
[KDS printing](../../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon/la_recaida_kds_addon_printing.md).

### 4.5 Inventory and automatic 86 (`pos_config_inventory.py`)

| Method | Guard | Notes |
| --- | --- | --- |
| `lr_inventory_data(config_id)` | `group_pos_user` | Read model for `LrInventoryScreen` |
| `lr_inventory_save(config_id, template_id, vals)` | manager | Accepts `min_stock`, `location_id` + `quantity`, `is_86` |
| `lr_inventory_set_auto(config_id, enabled)` | manager | Toggles `pos.config.lr_auto_86` and immediately recomputes |
| `_lr_recompute_86(templates, quantities=None)` | internal | Recomputes `available_in_pos` from quants |
| `_cron_lr_auto_86()` | cron | Entry point of `data/ir_cron.xml`, every 5 minutes |
| `_lr_quantities_by_product(product_ids)` | internal | Single `_read_group` over `stock.quant`, replicating core `qty_available` |

`lr_inventory_data` returns `products[]` (id, first variant id, name, quantity, `min_stock`,
`available_in_pos`, `manual_86`, `reason`, `uom`, `tracking`), `quants[]`, `locations[]`,
`auto_86`, `can_edit`, and `counts` (`products`, `low_stock`, `out_of_stock`, `locations`).
The product domain is: active, `sale_ok`, not a service, `is_storable`, and either
`available_in_pos` or having POS categories (limit 500).

Write-path rules that the API enforces:

* Template writes are performed **in `sudo()` after the manager check**, because
  `point_of_sale.group_pos_manager` only has read access on products.
* `min_stock` and `quantity` must be ≥ 0.
* The target location must be `internal` and belong to the config's company.
* The product must have a variant and `is_storable`, otherwise stock cannot be adjusted.
* A stale quant (`quant.is_outdated`) is rejected, and if
  `quant.action_apply_inventory()` returns the `stock.inventory.conflict` wizard the API raises
  a `UserError` explaining that the count is outdated — it **never fakes success**.
* `is_86` writes the triple `available_in_pos = not is_86`, `lr_86_manual = is_86`,
  `lr_86_reason = "Marcado en el POS"`.

```mermaid
flowchart TD
    A["lr_inventory_save(config_id, template_id, vals)"] --> B["_lr_admin_require_manager"]
    B --> C["_lr_admin_config, then sudo().browse(template)"]
    C --> D{"min_stock in vals?"}
    D -->|yes| D1["validate >= 0 and write lr_min_stock"]
    D -->|no| E
    D1 --> E{"location_id in vals?"}
    E -->|yes| E1["validate internal location, storable product"]
    E1 --> E2{"quant.is_outdated?"}
    E2 -->|yes| E3["UserError: actualiza la cantidad"]
    E2 -->|no| E4["write inventory_quantity then action_apply_inventory"]
    E4 --> E5{"conflict wizard returned?"}
    E5 -->|yes| E6["UserError: recuento desactualizado"]
    E5 -->|no| F
    E -->|no| F{"is_86 in vals?"}
    F -->|yes| F1["write available_in_pos, lr_86_manual, lr_86_reason"]
    F -->|no| G
    F1 --> G{"config.lr_auto_86 and not lr_86_manual?"}
    G -->|yes| G1["config._lr_recompute_86(template)"]
    G -->|no| H["return True"]
    G1 --> H
```

`_lr_recompute_86` deliberately skips non-storable templates: a service product never has
quants and would otherwise be pulled from the POS as "out of stock". The cron path
(`_cron_lr_auto_86`) batches the quantity lookup once for all configs.

Because `la_recaida_inventory` also inherits `pos.config`, it **extends this same API** with
`super()` calls: it adds pending consumption events, ingredient rows, waste logging
(`lr_waste_log`), counts (`lr_count_*`) and cascading 86 (`lr_inventory_86_cascade`,
`lr_inventory_86_release`). See
[POS inventory integration](../../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/pos_inventory_integration.md)
for that layer.

### 4.6 Reports and Z cut (`pos_config_reports.py`)

| Method | Guard | Returns |
| --- | --- | --- |
| `lr_reports_data(config_id, period="today")` | viewer | `period`, `currency`, `totals`, `payments[]`, `employees[]`, `products[]` (top 10), `hourly[]`, `kds`, `sessions[]` (last 10) |
| `lr_session_z(config_id, session_id)` | viewer | Per-session Z-cut: `session`, `totals`, `payments[]`, `currency`, `company`, `config` |
| `lr_reports_csv(config_id, period="today")` | viewer | `;`-delimited CSV string |
| `lr_reports_pdf(config_id, period="today")` | viewer | base64-encoded A4 PDF (ReportLab) |

`_lr_reports_bounds(period)` maps `today` / `week` (today − 6 days) / `month` (1st of month) to
UTC-naive bounds using `lr_day_bounds` with the user's timezone; unknown values fall back to
`today`. Only `paid` and `done` orders count.

The KDS block derives throughput metrics from the timestamps written by the KDS addon
(`kds_sent_at`, `kds_started_at`, `kds_ready_at`): `lines`, `prepared`, `ready`, `late`
(ready more than 10 minutes after send), `avg_prep`, `avg_ready`.

`_lr_csv_cell` prefixes text cells starting with `=`, `+`, `-` or `@` with a single quote to
neutralise spreadsheet formula injection — the report is meant to be opened in Excel.

### 4.7 Terminal configuration (`pos_config_settings.py`)

| Method | Guard | Notes |
| --- | --- | --- |
| `lr_config_data(config_id)` | viewer | `values`, `selections`, `options`, `checklist`, `can_edit` |
| `lr_config_save(config_id, vals)` | manager | Whitelist-based; diffs before writing |
| `lr_config_export(config_id)` | manager | JSON string built by `res.config.settings.lr_build_config_payload()` |
| `lr_config_import(config_id, payload)` | manager | Validates format, applies through the `lr.config.import` wizard |

`lr_config_data` returns a large `values` dict (closing mode, drawer rules, price control, print
options, receipt header/footer, custom receipt info, logo as base64, pricelist, tip product,
theme, floor view, journals, payment methods, floors and the four employee role lists) plus:

* `customer_display_url` — `/lr/customer-display/<config_id>/<access_token>`, the public screen
  served by the addon's controller
  ([customer display controller](../customer_display_controller.md)).
* `selections` — portal-friendly labels for `session_closing_mode`, `iface_tax_included`,
  `lr_theme`, `lr_floor_view`. `_lr_config_selection` resolves callable core selections through
  `_description_selection`-style resolution and overlays the Spanish labels.
* `options` — the picklists for payment methods, journals (`sale`/`cash`/`bank`), pricelists,
  tip products, floors and (first 300) employees.

`lr_config_save` treats the payload as untrusted and rebuilds a `clean` dict:

| Group | Validation |
| --- | --- |
| Selections | value must be in the allowed tuple, else `UserError` |
| `session_closing_daily_hour` | float in `[0, 24]` |
| Booleans (18 fields) | coerced with `bool()` |
| `lr_cash_float_amount` | ≥ 0, rounded with the config currency |
| Text fields | truncated to 4000 chars for `receipt_*`, 128 chars otherwise |
| `custom_logo` | accepts a data URL, strips the prefix, base64-`validate=True`, rejects empty or > 2 MB payloads |
| Relational singletons | re-fetched with `exists()`, empty values become `False` |
| M2M (`payment_method_ids`, `floor_ids`) | ids re-fetched; count mismatch ⇒ `UserError` |
| Employee role lists | **delegated, not written** |

The role lists are the most important design decision in this method. Writing
`manager_employee_ids` etc. directly would bypass the capability presets owned by
`la_recaida_employees`. Instead the API diffs old vs new ids and calls
`hr.employee.lr_pos_employee_save(config.id, employee.id, {"name": ..., "role": role})` for
additions and `hr.employee._lr_remove_pos_roles(config, employee)` for removals, so the unique
authority keeps the capability presets consistent.

Finally the method diffs against the current record and only writes changed values; `Image`
fields are compared in base64 so the logo is not rewritten on every save. The
`checklist` sub-dict is written straight to `ir.config_parameter` with `set_bool`.

`lr_config_import` guards the payload: must be a string, ≤ 8 MB raw, valid JSON, `format ==
"la_recaida_pos_config.v1"`, and `pos.config.id` must match the target terminal — so a backup
from another POS cannot be replayed. The rest of the backup/restore pipeline is documented in
[config backup and restore](../../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_config_addon/la_recaida_pos_config_backup_restore.md).

### 4.8 System telemetry (`pos_config_system.py`)

`lr_system_data(config_id)` (viewer) returns:

* `system` — `odoo_version`, `database`, `config_id`, `audit_today`, `backup_last`
  (`ir.config_parameter` key `la_recaida.backup.last`, written by the backup script).
* `session` — current open session state/name plus the last session's name/state/start.
* `last_sale` — name, date, amount of the most recent paid/done order.
* `terminals[]` — every open session of the config with its user, employee, start, orders and
  payments.
* `roles` — the four role lists as name arrays.
* `audit[]` and `can_view_audit`.

The audit block is **gated twice**: the model must exist in the registry
(`"auditlog.log" in self.env.registry`) **and** the user must hold `base.group_system`.
Finding **M-2** in `audit_findings.json` is the reason: a POS manager must not see audit
metadata about other companies or non-POS models. When the gate fails the API returns an empty
list and `can_view_audit: false` rather than an error. The audit log model itself is documented
in [auditlog log storage](../../../Audit_capture,_reporting,_and_compliance/auditlog_addon/auditlog_addon_log_storage.md).

---

## 5. Cross-module contracts

| Contract | Provided by | Consumed by |
| --- | --- | --- |
| `res.users.lr_is_pos_manager()` | branding | every tier predicate in this API |
| `lr_day_bounds(tz, start, end)` | branding `models/lr_dates.py` | `_lr_admin_today_bounds`, `_lr_reports_bounds` |
| `CHECK_PARAMS` | `la_recaida_pos_config` settings | checklist read and write |
| `res.config.settings.lr_build_config_payload()` | `la_recaida_pos_config` | `lr_config_export` |
| `lr.config.import` wizard | `la_recaida_pos_config` | `lr_config_import` |
| `lr.pos.cash.drawer._lr_active_for_session`, `_lr_expected_at`, `lr_open_drawer`, `lr_close` | `la_recaida_employees` | drawer block of the snapshot, drawer actions |
| `hr.employee.lr_pos_employee_save`, `_lr_remove_pos_roles` | `la_recaida_employees` | role lists in `lr_config_save` |
| `pos.session.lr_register_deposit`, `lr_deposit_*`, `lr_day_complete` | this addon (`pos_session.py`) | snapshot, checklist, reports, Z cut |
| `pos.session` write guard `lr_deposit_internal` | this addon | protects deposit immutability (finding A-2) |
| `kds.printer.print_test`, `pos.category.kds_station`, `pos.order.line.kds_*` | `la_recaida_kds` | printer admin, station admin, KDS metrics |
| `product.template.lr_min_stock` / `lr_86_manual` / `lr_86_reason` | this addon (`product_template.py`) | inventory read/write, recompute |
| `pos.order.write` → `_lr_recompute_86` | this addon (`pos_order.py`) | automatic 86 after a paid order |
| `super().lr_inventory_data` / `super().lr_inventory_save` | `la_recaida_inventory` | ingredient rows, counts, cascade 86 |
| `lr_catalog_data` / `lr_catalog_save` (catalog tab) | branding catalog console | `LrAdminScreen` "carta" tab |

`_lr_admin_is_auditor()` is intentionally `False`; the audit addon may override it to grant
section-only access, which is exactly the `can_access=True, can_view=False` case the frontend
handles.

The automatic-86 recompute is triggered from outside the console too: `pos.order.write` calls
`config._lr_recompute_86(templates)` whenever an order transitions to `paid`/`done` and the
config has `lr_auto_86`, and `data/ir_cron.xml` runs `model._cron_lr_auto_86()` every 5 minutes.
Both reuse `_lr_quantities_by_product`, so the console path, the order hook and the cron all
agree on how stock is measured.

---

## 6. Security invariants

1. **Server-side authorisation only.** Every method re-checks permissions; the `can_manage`
   flag sent to the browser is informational, never trusted.
2. **Company scoping.** `_lr_admin_config` raises `AccessError` when the config's company is not
   in `env.companies`; product/location/count lookups repeat the same check.
3. **Object ownership checks.** Drawers and sessions must belong to the config passed in, and
   printers to the config's `receipt_printer_ids`.
4. **`sudo()` is used narrowly and after the guard** — product templates, quants, `hr.employee`
   reads, `auditlog.log`, `ir.config_parameter`. Each call site carries a comment explaining
   which group is missing the permission.
5. **Nothing is written that was not re-validated** — the "clean dict" pattern in
   `lr_config_save` and the per-field validation in `lr_inventory_save`.
6. **Failures are surfaced, not swallowed.** Stale counts, conflict wizards, missing printers and
   out-of-range ports raise `UserError` with actionable Spanish text.
7. **The audit tab is `base.group_system` only** (finding M-2) and degrades to an empty list
   instead of leaking metadata.

---

## 7. Verification

`tests/test_admin_services.py` (tagged `post_install`, `-at_install`) pins the behaviour this
page describes:

| Test | Pins |
| --- | --- |
| `test_read_surfaces` | `lr_admin_snapshot`, `lr_catalog_data`, `lr_inventory_data`, `lr_reports_data`, `lr_system_data`, `lr_config_data` all answer for a manager |
| `test_cashier_denied_on_manager_methods` | a `group_pos_user` gets `AccessError` on snapshot, catalog save, inventory save, config save, receipt printer save, reports and system |
| `test_cashier_can_read_inventory` / `test_cashier_can_read_catalog` | the POS user tier reads inventory and catalog with `can_edit: false` |
| `test_close_checklist_and_drawer_from_console` | the exact six checklist keys, severities and `ok` flags, drawer open/close via the console, deposit refusal before the session is closed, `day_complete`, and that the `lr_deposit_internal` context cannot be forged by a non-manager |
| `test_pos_manager_can_save_operational_display_options` | `lr_config_data` → `lr_config_save` round trip for display options |
| `test_ticket_format_card_uses_core_fields` | receipt fields map onto real core `pos.config` fields, logo data URL accepted |
| `test_pos_manager_can_import_config` | export/import round trip restores the configuration |
| `test_audit_rules_cover_sensitive_models` | audit rules exist for `pos.config`, `pos.order`, `pos.session`, `hr.employee`, `kds.printer`, `lr.table.reservation`, `lr.pos.operation`, `lr.pos.cash.drawer` |

Related test files in the same addon: `tests/test_inventory_conflict.py` (stale-count
conflict handling), `tests/test_customer_display.py` and `tests/test_operational_options_tour.py`
(tour-driven console coverage, wired through `web.assets_tests` in the manifest).

---

## 8. Related pages

* Addon overview — [la_recaida_pos_admin addon](../../la_recaida_pos_admin_addon.md)
* Parent module — [POS admin backend models](../pos_admin_backend_models.md)
* Siblings — [audit rule bootstrap](pos_admin_backend_models_audit_rule_bootstrap.md),
  [session deposit controls](pos_admin_backend_models_session_deposit_controls.md)
* Clients — [POS admin frontend screens](../pos_admin_frontend_screens.md),
  [customer display controller](../customer_display_controller.md)
* Dependencies — [branding addon](../../la_recaida_branding_addon.md),
  [catalog console](../../la_recaida_branding_addon/la_recaida_branding_addon_catalog_console.md),
  [POS configuration control center](../../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_config_addon/la_recaida_pos_config_control_center.md),
  [menu schedule](../../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_config_addon/la_recaida_pos_config_menu_schedule.md),
  [employee operations](../../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon/pos_employee_operations.md),
  [POS inventory integration](../../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/pos_inventory_integration.md),
  [KDS printing](../../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon/la_recaida_kds_addon_printing.md),
  [auditlog log storage](../../../Audit_capture,_reporting,_and_compliance/auditlog_addon/auditlog_addon_log_storage.md)
