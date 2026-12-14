# POS Admin Core Models

The **`pos_admin_core_models`** slice of the `la_recaida_pos_admin` Odoo addon is the *server-side
data and business-logic layer* behind the in-POS **manager console** (the `LrAdminScreen` and
`LrInventoryScreen` screens). It extends four core Odoo models — `pos.config`, `pos.session`,
`pos.order` and `product.template` — and adds the `pos.config` **RPC facade** that every console
screen calls over `this.orm.call("pos.config", "<method>", [...])`.

It contains no new ORM models of its own: it is a set of inherited models plus one new stored field
(`lr_auto_86`), a handful of new storage fields (deposit, 86 thresholds), and ~30 `@api.model`
methods exposed as a documented, guard-protected API.

| Aspect | Value |
| --- | --- |
| Addon | `la_recaida_pos_admin` (`extra-addons/la_recaida_pos_admin`, v20.0.1.7.0) |
| Files in this slice | `models/__init__.py`, `models/pos_config.py`, `models/pos_session.py`, `models/pos_order.py`, `models/product_template.py` |
| New models declared | none (only `_inherit`) |
| Consumers | [LrAdminScreen / LrInventoryScreen](pos_admin_frontend_screens.md) |
| Sibling slices | [audit_rule_configuration](audit_rule_configuration.md), [customer_display_controller](customer_display_controller.md) |
| Parent page | [la_recaida_pos_admin addon](../la_recaida_pos_admin_addon.md) |

---

## 1. Purpose and responsibilities

1. **Authorization** — resolve, *server-side*, whether the current user may open, view or manage the
   console, delegating the "who is a POS manager" decision to a single authority
   (`res.users.lr_is_pos_manager()` in
   [la_recaida_branding](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md)).
2. **Terminal snapshot & reports** — aggregate today's sales, open session, floor/table map,
   employees, categories, KDS printers and audit counters for the console's *Resumen*,
   *Reportes* and *Sistema* tabs, with CSV / PDF / Corte Z exports.
3. **Operational actions** — open/close per-employee cash drawers, register bank deposits, CRUD KDS
   printers and receipt printers, route product categories to a KDS station.
4. **Inventory & 86 (out-of-stock) control** — read stock, set minimum thresholds, mark/unmark 86
   manually, and recompute the automatic 86 from quants (cron + on payment).
5. **POS configuration** — read/save the console-editable subset of `pos.config` fields and
   round-trip it through the v1 JSON export/import format.

Everything is **guard-first**: each public method validates the caller, the POS config, the company
and every argument before touching the ORM.

---

## 2. Architecture

### 2.1 Component map

```mermaid
flowchart TB
    subgraph slice["pos_admin_core_models (la_recaida_pos_admin / models)"]
        init["__init__.py<br/>import order"]
        cfg["PosConfig<br/>models/pos_config.py<br/>~30 RPC methods"]
        sess["PosSession<br/>models/pos_session.py<br/>deposit fields + write guard"]
        order["PosOrder<br/>models/pos_order.py<br/>write() -> auto-86 hook"]
        tmpl["ProductTemplate<br/>models/product_template.py<br/>lr_min_stock / lr_86_*"]
    end

    subgraph client["POS client (OWL)"]
        admin["LrAdminScreen<br/>admin_screen.js"]
        inv["LrInventoryScreen<br/>inventory_screen.js"]
    end

    subgraph deps["Dependency modules"]
        brand["la_recaida_branding<br/>lr_is_pos_manager / lr_day_bounds"]
        poscfg["la_recaida_pos_config<br/>res.config.settings CHECK_PARAMS<br/>lr.config.export / import"]
        emp["la_recaida_employees<br/>lr.pos.cash.drawer / hr.employee roles"]
        kds["la_recaida_kds<br/>kds.printer / kds_station / kds_state"]
        inmod["la_recaida_inventory<br/>lr.waste / lr.inventory.count / lr.inventory.86"]
        ops["la_recaida_pos_ops<br/>lr.table.reservation / split check"]
        aud["auditlog<br/>auditlog.log"]
    end

    init --> cfg
    init --> sess
    init --> order
    init --> tmpl
    admin --> cfg
    inv --> cfg
    cfg --> sess
    cfg --> order
    cfg --> tmpl
    cfg --> brand
    cfg --> poscfg
    cfg --> emp
    cfg --> kds
    cfg --> inmod
    cfg --> ops
    cfg --> aud
```

`models/__init__.py` fixes the import order — `pos_config` → `product_template` → `pos_order` →
`pos_session` → `auditlog_rule` — because the API in `pos_config.py` calls methods and reads fields
declared by the later modules.

### 2.2 Request path of a console action

```mermaid
sequenceDiagram
    participant UI as LrAdminScreen / LrInventoryScreen
    participant RPC as pos.config RPC facade
    participant G as Guard helpers
    participant M as Target model (session / order / product)
    participant X as Extension module

    UI->>RPC: orm.call("pos.config", "lr_admin_access", [config_id])
    RPC->>G: _lr_admin_config(config_id)
    G-->>RPC: config or AccessError / UserError
    RPC-->>UI: {can_access, can_view, can_manage}

    UI->>RPC: orm.call("pos.config", "lr_<area>_<action>", [...])
    RPC->>G: _lr_admin_require_viewer() / _require_manager()
    RPC->>RPC: coerce & validate every argument
    RPC->>M: ORM read / write (sudo when needed)
    M->>X: inherited behaviour (drawer, recipe, split, KDS)
    RPC-->>UI: JSON-ready dict / list / str
```

### 2.3 Where the guards come from

| Guard | Source | Notes |
| --- | --- | --- |
| `res.users.lr_is_pos_manager()` | [la_recaida_branding](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md) | Single authority: `point_of_sale.group_pos_manager` **or** `base.group_system`. |
| `_lr_admin_is_manager()` / `_lr_admin_is_viewer()` | `pos_config.py` | Manager, or member of `la_recaida_pos_config.group_lr_config_viewer`. |
| `_lr_admin_is_auditor()` | `pos_config.py` | Extension point: overridden by the audit addon to grant its own tab. |
| `_lr_admin_config(config_id)` | `pos_config.py` | Int coercion, existence, and `config.company_id in env.companies`. |
| `_lr_inventory_require_user()` | `pos_config.py` | `point_of_sale.group_pos_user` gate for the inventory screen. |

> **Design rule:** the POS client does not receive a complete `session_info.groups`, so *no*
> permission is ever decided in JavaScript. `user.hasGroup` lies for managers inside the POS; the
> console always asks `lr_admin_access` first.

---

## 3. Sub-module documentation

This slice splits into two documented pages.

### 3.1 Console API — [`pos_admin_core_models_console_api.md`](pos_admin_core_models/pos_admin_core_models_console_api.md)

The bulk of the slice: `models/pos_config.py` (`PosConfig`, `_inherit = "pos.config"`). It exposes
the complete RPC surface and holds all validation, cross-company checks and defensive coercions.

| Area | Key methods |
| --- | --- |
| Permissions | `lr_admin_access`, `_lr_admin_require_viewer`, `_lr_admin_require_manager`, `_lr_admin_config` |
| Terminal snapshot | `lr_admin_snapshot`, `_lr_admin_checklist`, `_lr_close_checklist`, `_lr_drawer_data` |
| Drawer & deposit actions | `lr_open_drawer_for_employee`, `lr_close_drawer`, `lr_register_deposit` |
| KDS / receipt printers | `lr_admin_printer_test`, `lr_admin_printer_save`, `lr_admin_printer_delete`, `lr_receipt_printer_save`, `lr_admin_set_station` |
| Inventory & 86 | `lr_inventory_data`, `lr_inventory_save`, `lr_inventory_set_auto`, `_lr_recompute_86`, `_cron_lr_auto_86`, `_lr_quantities_by_product` |
| Reports & Corte Z | `lr_reports_data`, `lr_reports_csv`, `lr_reports_pdf`, `lr_session_z`, `_lr_reports_bounds`, `_lr_csv_cell` |
| Configuration | `lr_config_data`, `lr_config_save`, `lr_config_export`, `lr_config_import`, `_lr_config_ids`, `_lr_config_selection` |
| System & audit | `lr_system_data` (audit rows only for `base.group_system`) |

### 3.2 Session deposit, auto-86 data & order hook — [`pos_admin_core_models_session_deposit.md`](pos_admin_core_models/pos_admin_core_models_session_deposit.md)

The persistence half of the same features:

* `PosSession` — the five `lr_deposit_*` fields, the stored `lr_day_complete` compute, the
  `write()` guard (manager-only + immutability after close, bypassed only by the unforgeable
  in-process sentinel `_LR_DEPOSIT_INTERNAL`) and `lr_register_deposit()` (finding **A-2**).
* `ProductTemplate` — `lr_min_stock`, `lr_86_manual`, `lr_86_reason`, the data consumed by
  `_lr_recompute_86`.
* `PosOrder` — `write()` hook that recomputes the automatic 86 when an order reaches
  `paid` / `done`.
* `models/__init__.py` — the import order that makes the whole slice load correctly.

---

## 4. Data model added by this slice

```mermaid
erDiagram
    POS_CONFIG ||--o{ POS_SESSION : "sessions"
    POS_SESSION ||--o{ POS_ORDER : "orders"
    POS_ORDER ||--o{ POS_ORDER_LINE : "lines"
    POS_ORDER_LINE }o--|| PRODUCT_TEMPLATE : "product"
    POS_CONFIG ||--|| PRODUCT_TEMPLATE : "auto-86 policy (lr_auto_86)"
    POS_SESSION ||--o| CASH_DRAWER : "lr.pos.cash.drawer"
    POS_CONFIG ||--o{ KDS_PRINTER : "kds.printer"
    POS_CONFIG ||--o{ POS_PRINTER : "receipt_printer_ids"

    POS_CONFIG {
        boolean lr_auto_86 "owned here"
        float lr_cash_float_amount "read/written by console"
        boolean lr_drawer_deposit_required "policy for checklist"
    }
    POS_SESSION {
        monetary lr_deposit_amount
        boolean lr_deposit_registered
        datetime lr_deposit_date
        many2one lr_deposit_by_id
        text lr_deposit_note
        boolean lr_day_complete "compute, stored"
    }
    PRODUCT_TEMPLATE {
        float lr_min_stock
        boolean lr_86_manual
        char lr_86_reason
        boolean available_in_pos "flipped by 86 logic"
    }
```

**Field ownership summary**

| Field | Model | Owner | Written by |
| --- | --- | --- | --- |
| `lr_auto_86` | `pos.config` | this slice | `lr_inventory_set_auto` (manager only) |
| `lr_deposit_amount`, `lr_deposit_registered`, `lr_deposit_date`, `lr_deposit_by_id`, `lr_deposit_note` | `pos.session` | this slice | `lr_register_deposit()` only |
| `lr_day_complete` | `pos.session` | this slice | compute (`state`, `lr_deposit_registered`) |
| `lr_min_stock`, `lr_86_manual`, `lr_86_reason` | `product.template` | this slice | `lr_inventory_save` / `_lr_recompute_86` / recipe cascade |
| `lr_theme`, `lr_floor_view`, `lr_menu_filter`, `lr_cash_float_amount`, `lr_drawer_*` | `pos.config` | [la_recaida_pos_config](../la_recaida_pos_config_addon.md), [la_recaida_employees](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md) | console `lr_config_save` (delegating) |

---

## 5. The automatic 86 loop (cross-slice flow)

The 86 feature is deliberately split: **data** on `product.template` and the trigger on `pos.order`
live in [`pos_admin_core_models_session_deposit.md`](pos_admin_core_models/pos_admin_core_models_session_deposit.md),
while the **algorithm** lives in
[`pos_admin_core_models_console_api.md`](pos_admin_core_models/pos_admin_core_models_console_api.md).

```mermaid
flowchart LR
    subgraph triggers["Recompute triggers"]
        cron["ir.cron _cron_lr_auto_86<br/>every 5 minutes"]
        pay["pos.order -> paid / done<br/>PosOrder.write"]
        save["lr_inventory_save<br/>min_stock / is_86"]
        auto["lr_inventory_set_auto"]
        count["lr.inventory.count apply<br/>(la_recaida_inventory)"]
    end

    subgraph core["pos_admin_core_models"]
        recomp["PosConfig._lr_recompute_86"]
        qty["_lr_quantities_by_product<br/>stock.quant _read_group"]
        fields["product.template<br/>available_in_pos / lr_86_manual"]
    end

    cron --> recomp
    pay --> recomp
    save --> recomp
    auto --> recomp
    count --> recomp
    recomp --> qty
    recomp --> fields
    fields --> pos["POS product list<br/>LrInventoryScreen"]
```

Invariants enforced on every path:

* `lr_86_manual = True` products are **never** auto-reverted (a manager's override wins).
* Non-storable products (`is_storable = False`) are never treated as exhausted — they have no quants.
* `available_in_pos` becomes `quantity > lr_min_stock`, aggregated across the template's variants.

---

## 6. How this slice fits into the wider system

| Direction | Module / page | Relationship |
| --- | --- | --- |
| Base | [la_recaida_pos_config](../la_recaida_pos_config_addon.md) | Supplies `CHECK_PARAMS` (checklist keys → `ir.config_parameter`), the admin-field write guard on `pos.config`, and the `lr.config.export` / `lr.config.import` wizards used by `lr_config_export` / `lr_config_import`. |
| Base | [la_recaida_branding](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md) | `lr_is_pos_manager()` (role authority) and `lr_day_bounds()` (timezone-correct day window used by the snapshot and reports). |
| Base | [la_recaida_employees](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md) | `lr.pos.cash.drawer` (drawer open/pause/close, `_lr_expected_at`), employee roles, capability checks, approvals. |
| Base | [la_recaida_kds](../../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md) | `kds.printer`, `pos.category.kds_station`, `pos.order.line.kds_state/kds_*_at` — read by the snapshot and report KPIs. |
| Base | [la_recaida_pos_ops](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md) | Adds `lr_reservations_data`, `lr_checks_data`, `lr_checks_combine`, `lr_checks_undo` to the same `pos.config` facade (consumed by the console's *Salón* tab). |
| Base | [la_recaida_inventory](../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon.md) | **Overrides** `lr_inventory_data`, `lr_inventory_save` and adds `lr_waste_log`, `lr_count_open/save/apply`, `lr_event_retry`, `lr_inventory_86_impact/cascade/release`. |
| Base | [auditlog](../../audit_compliance_and_quality_assurance/auditlog_addon.md) | `auditlog.log` rows surfaced in *Sistema* — **only** for `base.group_system` (finding M-2). Rule bootstrap lives in [audit_rule_configuration](audit_rule_configuration.md). |
| Consumed by | [pos_admin_frontend_screens](pos_admin_frontend_screens.md) | `LrAdminScreen` and `LrInventoryScreen` are thin clients of every method documented here. |
| Consumed by | [customer_display_controller](customer_display_controller.md) | Uses the same `pos.config.access_token` that `lr_config_data` exposes as `customer_display_url`. |
| Operated by | [operational scripts — POS data and session fixes](../../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_pos_data_and_session_fixes.md) | `close_pos_session.py` / `cleanup_pos_session.py` close sessions without a deposit; `backfill_employee_caps.py` restores role capabilities. |
| Verified by | [qa_and_audit](../../audit_compliance_and_quality_assurance/qa_and_audit.md) | `audit_findings.json` records findings **A-2** (deposit write) and **M-2** (audit visibility) enforced here. |

### 6.1 Extension chain on `pos.config`

Because four addons inherit the same model, the console API is a *layered* facade. Later addons
`super()` into methods declared here, so the guards written in this slice always run first:

```mermaid
flowchart TD
    A["la_recaida_pos_admin<br/>lr_inventory_data / lr_inventory_save<br/>_lr_admin_config / _lr_admin_require_manager"] --> B["la_recaida_inventory<br/>super().lr_inventory_data()<br/>+ events, waste_reasons, ingredients"]
    A --> C["la_recaida_pos_ops<br/>lr_reservations_* / lr_checks_*"]
    B --> D["LrInventoryScreen"]
    C --> E["LrAdminScreen (Salón tab)"]
    A --> F["LrAdminScreen (all other tabs)"]
```

---

## 7. Security model summary

```mermaid
flowchart LR
    u["Caller"] --> a{"has group<br/>point_of_sale.group_pos_user?"}
    a -- no --> x1["AccessError"]
    a -- yes --> b{"lr_is_pos_manager()?"}
    b -- yes --> m["Manager: snapshot, config save,<br/>printers, drawers, deposits, inventory write"]
    b -- no --> c{"group_lr_config_viewer?"}
    c -- yes --> v["Viewer: snapshot, reports, config read,<br/>inventory read"]
    c -- no --> d{"_lr_admin_is_auditor()?"}
    d -- yes --> au["Audit tab only (can_access, can_view = False)"]
    d -- no --> x2["AccessError: sin permisos"]
```

Additional hardening present in this slice:

* **Cross-company ownership** — every id that arrives from the client (`config_id`, `session_id`,
  `drawer_id`, `template_id`, `location_id`, `reservation_id`) is re-checked against
  `config.company_id`; mismatches raise `AccessError`.
* **`sudo()` after the guard** — writes to `product.template`, `stock.quant` and `stock.location`
  are elevated only *after* the manager check, because `point_of_sale.group_pos_manager` has read
  access only on products.
* **No client-side context trust** — the only privileged contexts (`lr_deposit_internal`,
  `lr_pos_manager_console`) are either an in-process sentinel or are re-validated
  server-side with `lr_is_pos_manager()`.
* **CSV injection** — `_lr_csv_cell()` prefixes `=`, `+`, `-`, `@` with `'` before exporting.
* **Input limits** — logo ≤ 2 MB base64, config import payload ≤ 8 MB JSON, receipt text fields
  truncated (4000 / 128 chars), IP validated with `ipaddress.ip_address`, port 1–65535, printer
  timeout 1000–60000 ms.

---

## 8. Maintenance notes

* **Adding a console action** — add the `lr_*` method to `pos_config.py`, start it with
  `self._lr_admin_require_viewer()` or `_lr_admin_require_manager()`, then `self._lr_admin_config()`,
  then coerce every incoming argument. Expose nothing that the UI could use to bypass a guard.
* **Adding a checklist key** — register it in `CHECK_PARAMS` in
  [la_recaida_pos_config](../la_recaida_pos_config_addon.md) (`res.config.settings`); this slice
  derives `CHECK_PARAMS` from it, so `_lr_admin_checklist` and `lr_config_save` pick it up.
* **Adding a deposit field** — append the name to `_LR_DEPOSIT_FIELDS` in `pos_session.py`; the
  write guard and the closed-session lock extend automatically. Keep `copy=False`.
* **Never** move permission decisions into JavaScript, and never put a new "admin" group check here
  — route it through `lr_is_pos_manager()`.
* **Reportlab** (`lr_reports_pdf`) is imported lazily inside the method so a missing dependency only
  breaks the PDF export, never module loading.

### Related pages

* [la_recaida_pos_admin addon](../la_recaida_pos_admin_addon.md) — the parent addon overview
* [POS Admin Console API](pos_admin_core_models/pos_admin_core_models_console_api.md)
* [Session deposit & auto-86 support](pos_admin_core_models/pos_admin_core_models_session_deposit.md)
* [POS admin frontend screens](pos_admin_frontend_screens.md)
* [POS administration and configuration](../../pos_administration_and_configuration.md)
