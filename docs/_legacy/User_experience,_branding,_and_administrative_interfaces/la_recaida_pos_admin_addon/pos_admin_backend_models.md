# POS Admin Backend Models (`la_recaida_pos_admin/models`)

The **backend models** module is the server side of the *consola de encargado* (manager console) that
La Recaída Bar runs **inside the Point of Sale**. It owns two things and nothing else:

1. **State** added to core Odoo models — the bank deposit of a closed session, the per-product
   minimum stock / *86 automático* flags, and the derived "business day complete" flag.
2. **The RPC surface** called by the console screens — a set of `@api.model` methods on
   `pos.config` that return JSON-ready snapshots, reports and configuration, and validate every
   write coming from the browser.

There are **no controllers, no views, no assets and no security XML** in this module: the HTTP
endpoint lives in [customer display controller](customer_display_controller.md) and the OWL screens
in [POS admin frontend screens](pos_admin_frontend_screens.md). This page describes what the
screens talk to.

| Aspect | Detail |
| --- | --- |
| Addon | `la_recaida_pos_admin` v20.0.1.7.0 (`extra-addons/la_recaida_pos_admin/__manifest__.py`) |
| Depends on | `point_of_sale`, `stock`, `pos_hr`, `la_recaida_branding`, `la_recaida_kds`, `la_recaida_pos_config`, `la_recaida_employees`, `la_recaida_pos_ops`, `auditlog` |
| Models touched | `pos.config` (RPC surface), `pos.session`, `product.template`, `pos.order`, `auditlog.rule` |
| Data files | `data/ir_cron.xml` (86 cron, every 5 min), `data/auditlog_rules.xml` (idempotent rule bootstrap) |
| Install hook | `hooks.py::post_init_hook` |
| Addon page | [La Recaída POS Admin addon](../la_recaida_pos_admin_addon.md) |

---

## 1. Architecture

```mermaid
flowchart TD
    subgraph client["POS client (OWL, sibling module)"]
        AdminScreen["LrAdminScreen"]
        InvScreen["LrInventoryScreen"]
    end

    subgraph addon["la_recaida_pos_admin (this module)"]
        subgraph models["models/"]
            API["pos.config<br/>console RPC surface"]
            Sess["pos.session<br/>deposit + day complete"]
            Tmpl["product.template<br/>lr_min_stock / 86 flags"]
            Order["pos.order<br/>recompute 86 on paid"]
            Rule["auditlog.rule<br/>lr_ensure_pos_audit_rules"]
        end
        Hooks["hooks.py<br/>post_init_hook"]
        Cron["data/ir_cron.xml<br/>cron_lr_auto_86"]
        RulesXml["data/auditlog_rules.xml<br/>function call"]
    end

    subgraph deps["dependent addons"]
        Branding["la_recaida_branding<br/>lr_is_pos_manager, lr_day_bounds"]
        PosConfigAddon["la_recaida_pos_config<br/>CHECK_PARAMS, lr.config.import/export"]
        Employees["la_recaida_employees<br/>lr.pos.cash.drawer, roles"]
        Kds["la_recaida_kds<br/>kds.printer, kds_state"]
        Ops["la_recaida_pos_ops<br/>reservations, tables"]
        Audit["la_recaida_audit<br/>_lr_admin_is_auditor override"]
        Auditlog["auditlog<br/>auditlog.rule / auditlog.log"]
    end

    AdminScreen -->|"orm.call"| API
    InvScreen -->|"orm.call"| API
    API --> Sess
    API --> Tmpl
    API --> Employees
    API --> Kds
    API --> Ops
    API --> PosConfigAddon
    API --> Branding
    API --> Auditlog
    API -.->|"extension point"| Audit
    Order -->|"recompute"| API
    Tmpl --> Order
    Cron --> API
    Hooks --> Rule
    RulesXml --> Rule
    Rule --> Auditlog
```

### 1.1 The `pos.config` class split

There is **no single `models/pos_config.py`**. The console API is a *class split*: six files each
declare `class PosConfig(models.Model): _inherit = "pos.config"` and Odoo merges them into one
registry class. `models/__init__.py` fixes the load order — it matters because
`pos_config_settings.py` imports `CHECK_PARAMS` from `pos_config_admin.py`.

| File | Responsibility |
| --- | --- |
| `models/pos_config_admin.py` | Permission tiers, config resolution helpers, today bounds, checklist, read snapshot, printer and KDS-station administration |
| `models/pos_config_drawer.py` | Cash-drawer state for the console, close-of-shift checklist, drawer open/close, deposit registration |
| `models/pos_config_inventory.py` | `lr_auto_86` flag, inventory screen data/save, automatic 86 recompute and its cron entry point |
| `models/pos_config_reports.py` | Sales reports for today/week/month, Z cut per session, CSV and PDF exports |
| `models/pos_config_settings.py` | Full terminal configuration read/save and JSON export/import |
| `models/pos_config_system.py` | System, session, terminal and audit telemetry |

Because all six are the same Odoo model, methods call each other freely
(`lr_reports_data` calls `_lr_admin_require_viewer`, `pos.order` calls `_lr_recompute_86`, ...).
Details are in the sub-module page
[Console API](pos_admin_backend_models/pos_admin_backend_models_console_api.md).

---

## 2. Sub-module documentation

| Sub-module page | Scope | Models |
| --- | --- | --- |
| [Console API](pos_admin_backend_models/pos_admin_backend_models_console_api.md) | Permission tiers, snapshot, drawer/deposit actions, inventory + auto-86, reports/Z-cut/CSV/PDF, configuration, system telemetry | `pos.config` (six mixin files) |
| [Session deposit controls](pos_admin_backend_models/pos_admin_backend_models_session_deposit_controls.md) | Deposit bookkeeping on closed sessions and the closure-immutability guard | `pos.session` |
| [Audit rule bootstrap and auto-86 models](pos_admin_backend_models/pos_admin_backend_models_audit_rule_bootstrap.md) | Idempotent `auditlog.rule` / xmlid bootstrap, model registration, 86 threshold fields and the paid-order recompute hook | `auditlog.rule`, `product.template`, `pos.order`, `models/__init__.py` |

---

## 3. Security model

All authorisation is decided **server-side**, because the POS client does not receive the full
`session_info.groups` payload and therefore cannot use `user.hasGroup` to gate the console.

```mermaid
flowchart TD
    Call["console RPC call<br/>config_id"] --> Resolve["_lr_admin_config(config_id)<br/>int cast, exists, company in env.companies"]
    Resolve --> Tier{"which tier?"}
    Tier -->|"probe only"| Access["lr_admin_access<br/>can_access / can_view / can_manage"]
    Tier -->|"read"| Viewer["_lr_admin_require_viewer"]
    Tier -->|"write"| Manager["_lr_admin_require_manager"]
    Tier -->|"inventory screen"| PosUser["_lr_inventory_require_user<br/>point_of_sale.group_pos_user"]
    Viewer --> Decide{"lr_is_pos_manager<br/>or group_lr_config_viewer"}
    Manager --> DecideM{"lr_is_pos_manager"}
    DecideM -->|"no"| Deny["AccessError"]
    Decide -->|"no"| Deny
    Decide -->|"yes"| Run["run and return JSON"]
    DecideM -->|"yes"| Run
    PosUser -->|"yes"| Run
    PosUser -->|"no"| Deny
```

Key rules:

* **Single manager authority.** `_lr_admin_is_manager()` delegates to
  `res.users.lr_is_pos_manager()` defined in
  [la_recaida_branding](../la_recaida_branding_addon.md)
  (`point_of_sale.group_pos_manager` or `base.group_system`). No `la_recaida_*` module re-defines
  that check; `la_recaida_pos_config.group_lr_config_manager` no longer decides anything.
* **Viewer tier.** `_lr_admin_is_viewer()` = manager **or**
  `la_recaida_pos_config.group_lr_config_viewer`; it gates every read endpoint
  (`lr_admin_snapshot`, `lr_reports_data`, `lr_session_z`, `lr_config_data`, `lr_system_data`).
* **Auditor tier is an extension point.** `_lr_admin_is_auditor()` returns `False` here and is
  overridden by [la_recaida_audit](../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon.md)
  so the audit group opens the console directly on its own tab.
* **Company scoping.** `_lr_admin_config()` rejects ids that are not integers, do not exist, or
  belong to a company outside `env.companies`. Cross-record writes (`drawer`, `session`,
  `receipt printer`, `product`, `stock location`) re-verify that the record belongs to the same
  POS / company before touching it.
* **Elevated reads are explicit.** Lists of employees, quants, locations and printers are read with
  `.sudo()` in read-only `search_read` calls, but writes that the POS user could not legally do
  (`product.template` thresholds, `ir.config_parameter` checklist) are always preceded by a manager
  check and commented as such in the code.
* **Transversal audit data is admin-only.** Both `lr_admin_snapshot` and `lr_system_data` only
  query `auditlog.log` when `base.group_system` is present and the model exists in the registry —
  a POS manager must not see metadata of other companies or non-POS models.

---

## 4. Data model at a glance

```mermaid
erDiagram
    POS_CONFIG ||--o{ POS_SESSION : "has sessions"
    POS_CONFIG ||--o{ POS_ORDER : "has orders"
    POS_CONFIG ||--|| LR_AUTO86 : "lr_auto_86 flag"
    POS_SESSION ||--o{ LR_POS_CASH_DRAWER : "drawer per employee"
    POS_SESSION }o--|| RES_USERS : "lr_deposit_by_id"
    POS_ORDER }o--|| PRODUCT_TEMPLATE : "lines"
    PRODUCT_TEMPLATE ||--|| LR_STOCK86 : "lr_min_stock, lr_86_manual, lr_86_reason"
    POS_CONFIG ||--o{ KDS_PRINTER : "station routing"
    AUDITLOG_RULE ||--o| IR_MODEL_DATA : "xmlid noupdate"
```

| Model | Added by this module | Purpose |
| --- | --- | --- |
| `pos.config` | `lr_auto_86` + ~25 RPC methods | Console API and automatic-86 switch |
| `pos.session` | `lr_deposit_amount`, `lr_deposit_registered`, `lr_deposit_date`, `lr_deposit_by_id`, `lr_deposit_note`, `lr_day_complete`, `lr_register_deposit()` | Bank deposit of a closed session, closure immutability |
| `product.template` | `lr_min_stock`, `lr_86_manual`, `lr_86_reason` | Per-product 86 threshold and manual override |
| `pos.order` | `write()` hook | Recompute 86 when an order reaches `paid` / `done` |
| `auditlog.rule` | `lr_ensure_pos_audit_rules()` | Idempotent creation/linking of the eight POS audit rules |

Field-level details and invariants live in the sub-module pages linked in
[§2](#2-sub-module-documentation).

---

## 5. Automatic 86 (out of stock) loop

The *86 automático* keeps `available_in_pos` in sync with real stock without ever reverting a
manual 86.

```mermaid
flowchart LR
    Cron["ir.cron every 5 min<br/>_cron_lr_auto_86"] --> Recompute["pos.config._lr_recompute_86"]
    Paid["pos.order.write state=paid/done"] --> Recompute
    Save["lr_inventory_save"] --> Recompute
    Toggle["lr_inventory_set_auto true"] --> Recompute
    Recompute --> Filter{"is_storable<br/>and not lr_86_manual<br/>and lr_min_stock > 0"}
    Filter -->|"no"| Skip["untouched"]
    Filter -->|"yes"| Compare{"quantity > lr_min_stock"}
    Compare -->|"true"| On["available_in_pos = True"]
    Compare -->|"false"| Off["available_in_pos = False"]
```

* Quantities are computed by `_lr_quantities_by_product()`, which re-implements
  `product.product.qty_available` with a single `_read_group` over `stock.quant` under the
  warehouses of `env.companies`, inactives included, rounded per product UoM.
* A manual 86 (`lr_86_manual = True`, set through `lr_inventory_save`) is never reverted by the
  automatic check; the console exposes the reason string `lr_86_reason`.
* Non-storable products are excluded so that services and menu items without quants are not pulled
  out of the POS.

---

## 6. Session deposit and closure immutability

`pos.session` gets a five-field deposit record plus a stored computed `lr_day_complete`
(`state == "closed" and lr_deposit_registered`). Two invariants are enforced in `write()`:
only a manager may touch deposit fields, and a `closed` session's deposit can only be written
through the sanctioned `lr_register_deposit()` path (guarded by an internal context marker).
The console wrapper `pos.config.lr_register_deposit()` validates POS/session ownership first.

The deposit row also drives the close-of-shift checklist produced by `_lr_close_checklist()`,
where only *draft orders* are blocking (`severity: error`) — drawer, clocked-in employees, tips and
the deposit are warnings/infos, as documented in
[Session deposit controls](pos_admin_backend_models/pos_admin_backend_models_session_deposit_controls.md).

---

## 7. Install, upgrade and scheduled behaviour

| Trigger | Entry point | Behaviour |
| --- | --- | --- |
| Module install | `hooks.py::post_init_hook(env)` | Calls `auditlog.rule.lr_ensure_pos_audit_rules()`. Any exception is logged, never raised, so a broken audit configuration cannot block an installation. |
| Module upgrade (`-u`) | `data/auditlog_rules.xml` → `<function model="auditlog.rule" name="lr_ensure_pos_audit_rules"/>` | Idempotent re-link of the eight rules; a `<record>` would violate `auditlog_rule_model_uniq` on restored databases whose rules have no xmlid. |
| Every 5 minutes | `data/ir_cron.xml` → `cron_lr_auto_86` | `model._cron_lr_auto_86()` recomputes 86 for every `pos.config` with `lr_auto_86` enabled, computing quantities once for all configurations. |
| Manual repair | `scripts/fix_auditlog_rules.py` | Out-of-band fix referenced by the install hook log message; see [odoo operations and data scripts](../../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts.md). |

```mermaid
sequenceDiagram
    participant Odoo as Odoo module loader
    participant Hook as post_init_hook
    participant Xml as data/auditlog_rules.xml
    participant Rule as auditlog.rule
    participant Data as ir.model.data

    Odoo->>Hook: install addon
    Hook->>Rule: lr_ensure_pos_audit_rules()
    Rule->>Rule: search rule by model_id.model
    Rule-->>Rule: create rule if missing (state confirmed, log create/write/unlink)
    Rule->>Data: link xmlid noupdate=True under la_recaida_pos_admin
    Odoo->>Xml: on every upgrade
    Xml->>Rule: same function, no duplicates
```

---

## 8. Dependencies and how this module fits

| Dependency | What this module uses | See |
| --- | --- | --- |
| `la_recaida_branding` | `res.users.lr_is_pos_manager()` (single manager authority), `lr_day_bounds()` for user-timezone day windows | [la_recaida_branding_addon](../la_recaida_branding_addon.md) |
| `la_recaida_pos_config` | `CHECK_PARAMS` (checklist keys shared with `res.config.settings`), `lr_build_config_payload()`, `lr.config.import` wizard, viewer group, config fields (`lr_theme`, `lr_floor_view`, drawer flags) | [la_recaida_pos_config_addon](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_config_addon.md) |
| `la_recaida_employees` | `lr.pos.cash.drawer` lifecycle (`lr_open_drawer`, `lr_close`, `_lr_active_for_session`, `_lr_expected_at`), role lists written through `hr.employee.lr_pos_employee_save` / `_lr_remove_pos_roles` | [la_recaida_employees_addon](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon.md) |
| `la_recaida_kds` | `kds.printer` CRUD and `print_test()`, `pos.category.kds_station`, `kds_state` / `kds_sent_at` / `kds_ready_at` metrics | [la_recaida_kds_addon](../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md) |
| `la_recaida_pos_ops` | Reservations panel data, tables and floors, `lr_pos_operation` audit trail | [la_recaida_pos_ops_addon](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon.md) |
| `la_recaida_audit` | Overrides `_lr_admin_is_auditor()` so the audit group can enter the console; supplies `lr.audit.*` data consumed by the audit tab | [la_recaida_audit_addon](../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon.md) |
| `auditlog` | `auditlog.rule` (bootstrap) and `auditlog.log` (system telemetry, admin-only) | [auditlog_addon](../../Audit_capture,_reporting,_and_compliance/auditlog_addon.md) |
| `stock` | `stock.quant` reads and `action_apply_inventory()` count application, `stock.inventory.conflict` handling | [la_recaida_inventory_addon](../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon.md) |
| `pos_hr` | `session.logged_employee_ids`, employee roles on the config | [la_recaida_employees_addon](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon.md) |

Consumers of this module:

* [POS admin frontend screens](pos_admin_frontend_screens.md) — `LrAdminScreen` and
  `LrInventoryScreen` are thin: every number they display and every write they perform crosses the
  RPC surface documented here.
* [customer display controller](customer_display_controller.md) — the customer-facing screen URL
  built by `lr_config_data()` (`/lr/customer-display/<config_id>/<access_token>`).

---

## 9. Conventions worth knowing before changing this code

* **Return plain JSON.** Endpoints return dicts/lists/strings/base64 — never recordsets or record
  ids the client would have to re-read. `False` is returned instead of `{}` where the client tests
  truthiness (see `_lr_drawer_data`, which would otherwise render `undefined` fields).
* **Validate everything from the browser.** Ids are cast and re-fetched with `.exists()`; ranges
  (hour `0..24`, port `1..65535`, timeout `1000..60000`, logo ≤ 2 MB, text lengths) are checked
  server-side; M2M selections are compared before `Command.set` to avoid needless writes.
* **Diffs before writing.** `lr_config_save` compares current values (including base64 comparison
  for `Image` fields) so unchanged fields are not rewritten.
* **Delegation instead of bypass.** Role lists on `pos.config` are manipulated through
  `hr.employee` helpers so capabilities are preserved, not overwritten.
* **Error surface.** Permission failures raise `AccessError`; malformed input raises `UserError`
  with a translated message via `self.env._(...)`.
* **CSV safety.** `_lr_csv_cell()` prefixes `=`, `+`, `-`, `@` with a quote so exported names cannot
  be interpreted as spreadsheet formulas.
* **PDF is optional at runtime.** `reportlab` is imported inside `lr_reports_pdf` so a missing
  dependency fails the call, not the module import.
* **Never block the POS.** Nothing in the console path is allowed to raise on cosmetic data: audit
  counts degrade to `0`, printer/checklist queries are wrapped by plain conditionals, and the
  install hook swallows audit-bootstrap errors.

---

## 10. Tests

| File | Covers |
| --- | --- |
| `tests/test_admin_services.py` | Read surfaces succeed for a manager (`lr_admin_snapshot`, `lr_inventory_data`, `lr_reports_data`, `lr_system_data`, `lr_config_data`); cashiers are denied on manager endpoints with `AccessError` but can read inventory/reports data without write permission |
| `tests/test_inventory_conflict.py` | A stale count must fail: when `stock.quant.action_apply_inventory()` returns the `stock.inventory.conflict` wizard, `lr_inventory_save` raises `UserError` instead of reporting success |
| `tests/test_customer_display.py` | Customer display payload / endpoint behaviour (controller module) |
| `tests/test_operational_options_tour.py` | Tours exercising the console options end to end (`static/tests/tours/*` are loaded in `web.assets_tests`) |

Browser-side quality assurance for these screens is driven from `qa/package.json`
(`test:screens`, `test:inventario`, `test:writes`, ...); see
[user experience, branding and administrative interfaces](../../User_experience,_branding,_and_administrative_interfaces.md).

---

## 11. Related pages

* Parent addon: [La Recaída POS Admin addon](../la_recaida_pos_admin_addon.md)
* Siblings: [customer display controller](customer_display_controller.md) ·
  [POS admin frontend screens](pos_admin_frontend_screens.md)
* Sub-modules: [Console API](pos_admin_backend_models/pos_admin_backend_models_console_api.md) ·
  [Session deposit controls](pos_admin_backend_models/pos_admin_backend_models_session_deposit_controls.md) ·
  [Audit rule bootstrap and auto-86 models](pos_admin_backend_models/pos_admin_backend_models_audit_rule_bootstrap.md)
