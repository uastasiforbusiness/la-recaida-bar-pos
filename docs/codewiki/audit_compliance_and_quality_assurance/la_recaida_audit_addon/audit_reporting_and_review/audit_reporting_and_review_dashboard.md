# Audit Reporting and Review — Role-Based Dashboard

The **dashboard** sub-module of `audit_reporting_and_review` exposes a single read-only,
role-gated OWL client action (`lr_audit_dashboard`) backed by one ORM entry point:
`lr.audit.dashboard.lr_dashboard(role, period)`.

It answers the daily management question *"what happened in the bar, and what looks wrong?"*
without touching POS data: sales, tips, voids, comps, cash-drawer differences, exception
counts, per-employee rankings, a per-day sales series, plus floor/labour/inventory/offline
panels that are **delegated to `lr.audit.report`** so the dashboard, the PDF/CSV export and
the POS manager console can never show different numbers.

| Property | Value |
| --- | --- |
| Addon | `la_recaida_audit` (`extra-addons/la_recaida_audit`) |
| Python component | `extra-addons/la_recaida_audit/models/lr_audit_dashboard.py` → `LrAuditDashboard` |
| Model | `lr.audit.dashboard` (`models.TransientModel`, no persistence) |
| Frontend component | `extra-addons/la_recaida_audit/static/src/js/audit_dashboard.js` → `LrAuditDashboard` |
| Template / CSS | `static/src/xml/audit_dashboard.xml`, `static/src/css/audit_dashboard.css` (asset bundle `web.assets_backend`) |
| Client actions | `action_lr_audit_dashboard_owner`, `action_lr_audit_dashboard_manager` (`views/dashboard_views.xml`) |
| Menus | `menu_lr_audit_dashboard_owner`, `menu_lr_audit_dashboard_manager` (`views/menu.xml`) |
| Route / RPC | `lr.audit.dashboard/lr_dashboard` (single JSON-safe dict) |

---

## 1. Where this module sits

```mermaid
flowchart TD
    subgraph Parent["audit_reporting_and_review"]
        DASH["Dashboard<br/>lr.audit.dashboard"]
        REP["Reports<br/>lr.audit.report"]
        REV["Daily review<br/>lr.audit.review"]
        PACK["Evidence pack<br/>lr.audit.pack"]
    end

    DASH -->|"reuses _lr_labor_data, _lr_floor_data,<br/>_lr_inventory_data, _lr_offline_data"| REP
    DASH -->|"reads state for pending/done counters"| REV

    TAX["audit_taxonomy_and_events<br/>lr.audit.event / lr.audit.kind"]
    OPS["pos_audit_operational_capture<br/>lr.pos.cash.drawer, pos.order, pos.session"]
    SET["company_audit_settings<br/>res.company, pos.config policies"]
    UI["audit_pos_ui_assets<br/>pos_audit_panel, pos_pin_failure"]

    DASH -->|"aggregates events"| TAX
    DASH -->|"sales, tips, drawer difference"| OPS
    DASH -->|"currency, company, role groups"| SET
    UI -->|"mirrors the same response shape"| REP
```

* The **taxonomy** ([audit_taxonomy_and_events](../audit_taxonomy_and_events.md)) is the source of
  every `code`/`severity` the dashboard classifies on.
* The **operational capture** layer
  ([pos_audit_operational_capture](../pos_audit_operational_capture.md)) produces the orders, lines
  and cash drawers the KPIs are computed from.
* **Reports** ([audit_reporting_and_review_reports.md](audit_reporting_and_review_reports.md)) owns the
  heavy section calculators the dashboard calls.
* **Daily review** ([audit_reporting_and_review_daily_review.md](audit_reporting_and_review_daily_review.md))
  contributes `reviews_pending` / `reviews_done`.
* **Company settings** ([company_audit_settings](../company_audit_settings.md)) provide the currency
  used for rounding and the `res.company`/`pos.config` context.
* The POS-side console panel ([audit_pos_ui_assets](../audit_pos_ui_assets.md)) is the in-POS twin of
  this dashboard and intentionally shares the `report` calculators.

---

## 2. Architecture

```mermaid
flowchart LR
    subgraph Client["Web client (OWL)"]
        ACT["ir.actions.client<br/>tag: lr_audit_dashboard<br/>context: lr_dashboard_role"]
        CMP["LrAuditDashboard component<br/>state: loading / error / period / data"]
        TPL["QWeb template<br/>la_recaida_audit.Dashboard"]
    end

    subgraph Server["Oracle / ORM"]
        REG["registry category 'actions'<br/>lr_audit_dashboard"]
        EP["lr.audit.dashboard.lr_dashboard(role, period)"]
        GUARD["_lr_check_role(role)"]
        BOUNDS["_lr_period_bounds(period)"]
        AGG["KPI aggregation<br/>_read_group only, no raw SQL"]
        DEL["Delegated sections → lr.audit.report<br/>(as a transient 'calculator' record)"]
    end

    ACT --> REG --> CMP
    CMP --> TPL
    CMP -->|"orm.call('lr.audit.dashboard','lr_dashboard',[role, period])"| EP
    EP --> GUARD
    EP --> BOUNDS
    EP --> AGG
    EP --> DEL
    EP -->|"JSON-safe dict"| CMP
```

### Server component: `LrAuditDashboard`

`LrAuditDashboard` is a `TransientModel`, so no row is ever persisted and no one can mutate
audit data through it. It has three public members and one public entry point:

| Member | Purpose |
| --- | --- |
| `_lr_check_role(role)` | Resolves the effective role or raises `AccessError`. |
| `_lr_period_bounds(period)` | Turns `today`/`week`/`month`/`quarter` into `(start, end, start_date, end_date)` datetimes. |
| `lr_dashboard(role=MANAGER, period=None)` | Builds and returns the whole dashboard payload. |

#### Role resolution

```mermaid
flowchart TD
    START["lr_dashboard(role, period)"] --> U{"user in base.group_system<br/>or group_lr_audit_manager?"}
    U -->|"yes"| OWN["role = requested role<br/>if it is in ROLES, else 'owner'"]
    U -->|"no"| V{"user in<br/>group_lr_audit_viewer?"}
    V -->|"yes"| MGR["role = 'manager'<br/>(requested role ignored)"]
    V -->|"no"| ERR["raise AccessError:<br/>'Solo el dueño o un encargado<br/>pueden ver este dashboard.'"]
    OWN --> PER
    MGR --> PER
    PER["period = arg or<br/>owner → 'month', manager → 'today'"]
    PER --> BOUNDS["_lr_period_bounds(period)"]
```

Two notes on how the roles map to Odoo groups:

* `manager` (Encargado) is granted by `la_recaida_audit.group_lr_audit_viewer`, which
  `point_of_sale.group_pos_manager` implies (`security/la_recaida_audit_security.xml`), so every
  POS manager gets the dashboard.
* `owner` (Dueño / gerencia) requires `group_lr_audit_manager` or `base.group_system`. A
  manager-role user asking for `role='owner'` is **downgraded** to `manager` silently — the
  server never trusts the client-supplied `role`.
* Additional record-rule rows in `security/ir.access.csv` grant `lr.audit.dashboard` CRUD to the
  viewer and manager groups, and company-scoped rules (`[('company_id','in',company_ids)]`
  style) exist for the underlying audit models used by the aggregation.

#### Period bounds

`_lr_period_bounds` is computed with `fields.Date.context_today(self)` (user timezone aware and
multi-company safe).

| `period` | `start_date` | Range covered |
| --- | --- | --- |
| `today` (default for `manager`) | today | today 00:00:00 → today 23:59:59 |
| `week` | Monday of the current week | Monday → today |
| `month` (default for `owner`) | 1st of the month | 1st → today |
| `quarter` | 1st day of the current quarter | quarter start → today |
| anything else | today | today |

The returned pair is `(datetime start, datetime end)` used for `date_order` / `occurred_at` /
`closed_at` filters, and `(date start_date, date end_date)` used as the `date_from` / `date_to`
of the delegated `lr.audit.report` calculator.

---

## 3. Request lifecycle

```mermaid
sequenceDiagram
    participant U as User (dueño / encargado)
    participant A as Client action lr_audit_dashboard
    participant C as LrAuditDashboard (OWL)
    participant D as lr.audit.dashboard
    participant R as lr.audit.report (calculator)
    participant M as POS / audit models

    U->>A: open menu (context lr_dashboard_role)
    A->>C: mount component
    C->>C: setup() role = context role or manager#59; period = month|today
    C->>D: orm.call lr_dashboard(role, period) on onWillStart
    D->>D: _lr_check_role(role)
    D->>D: _lr_period_bounds(period)
    D->>M: pos.order, pos.order.line, lr.audit.event,<br/>lr.pos.cash.drawer, lr.waste, lr.consume.event, lr.audit.review
    M-->>D: recordsets / _read_group rows
    D->>R: new({date_from, date_to, company_id, config_id: False})
    R-->>D: _lr_labor_data, _lr_floor_data, _lr_inventory_data, _lr_offline_data
    D-->>C: JSON-safe dict (kpis, panels, top_kinds, employees, series)
    C->>C: state.data = result#59; loading = false
    U->>C: click Hoy / Semana / Mes / Trimestre
    C->>D: setPeriod() → load() → same RPC with new period
```

Error handling on the client is deliberately non-blocking: `load()` wraps the RPC in
`try / catch`, stores `error.message` in `state.error`, and the template renders an
`alert-danger` block instead of a broken screen. `loading` is always cleared in `finally`.

---

## 4. Response contract

`lr_dashboard` returns a single flat dictionary built exclusively from JSON primitives — the
template never touches a recordset, so a missing catalogue entry or an empty period cannot
break the render.

```mermaid
flowchart TD
    OUT["lr_dashboard() return value"]
    OUT --> ENV["envelope<br/>role, role_label, period, period_label,<br/>date_from, date_to, currency"]
    OUT --> KPI["kpis (base + extras merged)"]
    OUT --> PAN["panels<br/>floor / labor / inventory (top 6 each)"]
    OUT --> TOP["top_kinds (top 8)"]
    OUT --> EMP["employees (top 8)"]
    OUT --> SER["series (per-day bars)"]

    KPI --> BASE["base: sales, orders, ticket, tips,<br/>voids_amount, voids_count, comps_amount,<br/>exceptions, critical, missing_approver,<br/>drawer_difference, waste_count, waste_qty,<br/>consume_count, consume_errors,<br/>reviews_pending, reviews_done"]
    KPI --> EXTRA["extras: labor_hours, sales_per_hour,<br/>tips_per_hour, tables, guests,<br/>avg_turn_minutes, per_guest,<br/>inventory_variance, inventory_variance_pct,<br/>offline_late, offline_late_amount,<br/>offline_max_lag, offline_skew"]
```

### Metric sources

| KPI | Source model | Notes |
| --- | --- | --- |
| `sales`, `orders`, `ticket` | `pos.order` | `state in ('paid','done','invoiced')`, `date_order` inside bounds, company scoped. `ticket = sales / orders` (0 when no orders). |
| `tips` | `pos.order.line` | Lines flagged `lr_is_tip`, summed on `price_subtotal_incl`. |
| `voids_amount`, `voids_count` | `lr.audit.event` | Kind codes `void`, `void_after_payment`, `line_deleted_sent`. |
| `comps_amount` | `lr.audit.event` | Kind code `comp`. |
| `exceptions`, `critical` | `lr.audit.event` | `severity in ('warn','critical')` / `== 'critical'`. |
| `missing_approver` | `lr.audit.event` | Computed flag on the event (no approver when one is required). |
| `drawer_difference` | `lr.pos.cash.drawer` | Closed drawers, `closed_at` in bounds. |
| `waste_count`, `waste_qty` | `lr.waste` | `date` in bounds. |
| `consume_count`, `consume_errors` | `lr.consume.event` | `create_date` in bounds; errors are `state == 'error'`. |
| `reviews_pending`, `reviews_done` | `lr.audit.review` | `date >= start_date`, `state` `draft` / `done`. |
| `top_kinds` | `lr.audit.event` `_read_group` | Grouped by `kind_id`, top 8 by count then code; carries `name`, `code`, `severity`, `count`, `amount`. |
| `employees` | `lr.audit.event` `_read_group` | Only `warn`/`critical` events, grouped by `employee_id`, top 8; events without an employee are dropped. |
| `series` | `pos.order` `_read_group` by `date_order:day` | Sorted by day, `label` = `dd/mm`, `pct` = percentage of the max day (max guarded to `1.0` to avoid division by zero). |

All monetary values pass through a local `money()` helper that applies
`company.currency_id.round`, so the payload is always in the company currency and rounded
consistently. The currency symbol is exposed as `currency` (falling back to `"$"`).

### Delegated panels and extras

The dashboard never re-implements the operational section math. It instantiates a throw-away
`lr.audit.report` record via `.new({date_from, date_to, company_id, config_id: False})` and
calls the report's section calculators:

```mermaid
flowchart LR
    D["lr.audit.dashboard"] --> CALC["lr.audit.report.new(...)<br/>in-memory calculator, config_id = False"]
    CALC --> L["_lr_labor_data(_lr_data())<br/>→ hours, sales/h, tips/h"]
    CALC --> F["_lr_floor_data()<br/>→ tables, guests, avg minutes, per guest"]
    CALC --> I["_lr_inventory_data()<br/>→ variance value and % of theoretical cost"]
    CALC --> O["_lr_offline_data()<br/>→ late syncs, amount, max lag, clock skew"]
    L --> P["panels.labor + extras"]
    F --> P2["panels.floor + extras"]
    I --> P3["panels.inventory + extras"]
    O --> P4["extras.offline_*"]
```

Design rationale (mirrored in the source comment): *duplicating the computation here would let
the dashboard and the PDF disagree*. The `config_id: False` argument means the dashboard is
**company-wide**, while the POS console panel passes a real `pos.config` and therefore gets the
same sections scoped to one point of sale. Each panel is truncated to the first 6 rows and
values are rounded to keep the payload small and display-ready.

The full definitions of the labour, floor, inventory and offline sections are documented in
[audit_reporting_and_review_reports.md](audit_reporting_and_review_reports.md).

---

## 5. Frontend component

```mermaid
flowchart TD
    P["props.action.context.lr_dashboard_role"] --> R["this.role<br/>owner | manager (default manager)"]
    R --> PER["initial state.period<br/>owner → month, manager → today"]
    PER --> W["onWillStart(load)"]
    W --> CALL["orm.call('lr.audit.dashboard','lr_dashboard',[role, period])"]
    CALL --> OK["state.data"]
    CALL --> KO["state.error"]
    OK --> V["template la_recaida_audit.Dashboard"]
    V --> PERIODS["period buttons<br/>Hoy / Semana / Mes / Trimestre"]
    PERIODS -->|"setPeriod(period)"| CALL
```

| Detail | Implementation |
| --- | --- |
| Registration | `registry.category("actions").add("lr_audit_dashboard", LrAuditDashboard)` — the tag used by both `ir.actions.client` records. |
| Role transport | `context.lr_dashboard_role` set declaratively in `views/dashboard_views.xml`; never editable by the user in the UI. |
| Reactive state | `proxy({loading, error, period, data})` from `@odoo/owl`. |
| Formatting helpers | `fmt(value)` → 2 decimals, `pct(value)` → 1 decimal + `%`. |
| Period switching | `setPeriod` short-circuits on the same period and re-runs the whole RPC (no client-side filtering, so figures always come from the server). |
| Assets | Bundled into `web.assets_backend` by `extra-addons/la_recaida_audit/__manifest__.py`. |

Template sections visible to the user: two KPI rows (sales, tips, voids, comps, cash-drawer
difference, exceptions / sales-per-hour, tips-per-hour, guests, average rotation, inventory
variance, offline), a "Venta por día" bar chart driven by `series`, an "Operación" mini-grid
(waste, consumption, pending reviews, missing approver), an "Excepciones por empleado" list,
and three tables fed by `panels.floor`, `panels.labor` and `panels.inventory`.

---

## 6. Access control and wiring

```mermaid
flowchart LR
    GRP1["base.group_system<br/>(Administrator)"] --> O["owner"]
    GRP2["la_recaida_audit.group_lr_audit_manager"] --> O
    GRP2 --> M["manager"]
    GRP3["la_recaida_audit.group_lr_audit_viewer<br/>(implied by point_of_sale.group_pos_manager)"] --> M
    O --> MEO["menu_lr_audit_dashboard_owner<br/>groups: manager + system"]
    O --> ACTO["action_lr_audit_dashboard_owner<br/>context lr_dashboard_role = owner"]
    M --> MEM["menu_lr_audit_dashboard_manager<br/>groups: viewer"]
    M --> ACTM["action_lr_audit_dashboard_manager<br/>context lr_dashboard_role = manager"]
```

* Both menus live under **Auditoría La Recaída** (`menu_lr_audit_root`, sequence 0) inside the
  Point of Sale app (`views/menu.xml`).
* Group definitions and the `group_pos_manager` implication are in
  `extra-addons/la_recaida_audit/security/la_recaida_audit_security.xml`.
* Model access rows for `lr.audit.dashboard` and the company-scoped rules for
  `lr.audit.event`, `lr.audit.review`, `lr.audit.pack`, `lr.audit.kind`, `lr.audit.reason` are in
  `extra-addons/la_recaida_audit/security/ir.access.csv`.

The menu grants access, but the **real** gate is `_lr_check_role`, which raises `AccessError`
for any user outside the three groups and, on top of that, re-derives the role server-side.

---

## 7. Design invariants

1. **Read-only.** `lr_dashboard` performs no `create`, `write` or `unlink`. Combined with the
   `TransientModel` base, there is no path from the dashboard to audit evidence. Event
   immutability itself lives in
   [audit_taxonomy_and_events](../audit_taxonomy_and_events.md).
2. **No raw SQL.** Every aggregation uses `search` / `_read_group` with ORM domains, consistent
   with the addon-wide rule.
3. **JSON-safe output.** Only `dict`, `list`, `str`, `bool`, `int` and rounded `float` values are
   returned; the template can render a partial payload.
4. **Single source of truth for section math.** Labour, floor, inventory and offline numbers are
   produced by `lr.audit.report`, never re-derived here.
5. **Server-side authorisation.** The role coming from the client context is validated and
   possibly downgraded; it is never trusted as-is.

---

## 8. Behaviour worth knowing when maintaining this code

* **Scope of `manager`.** Despite the docstring wording ("el encargado ve el día de su POS"),
  the implementation filters only by `company_id` — there is no `config_id` restriction. The
  per-POS scoping lives in the POS console panel
  (`pos.config.lr_audit_panel`), not in this dashboard. Changing the dashboard to per-POS scope
  means adding a `config_id` filter to `order_domain`, `event_domain`, the drawer, waste,
  consume and review searches, and passing that `config_id` to the `lr.audit.report`
  calculator.
* **Event classification by kind `code`.** Voids and comps are recognised through hard-coded
  code tuples (`void`, `void_after_payment`, `line_deleted_sent`, `comp`). If the catalogue in
  `data/lr_audit_kind_data.xml` is renamed, the KPI silently drops to zero — the
  `codes`/`kind_codes` lookup tolerates unknown ids without raising.
* **Empty-period safety.** `series` guards the max with `or 1.0`; `ticket` guards divisions by
  order count; `top_kinds`/`employees` skip rows whose grouped value is falsy; the currency
  symbol falls back to `"$"`.
* **Mixed currency semantics.** `drawer_difference` is a plain sum of `difference_amount` mapped
  values; it is not passed through `money()` before the `kpis` dict, unlike the other monetary
  KPIs. Acceptable inside one currency company, but a note for multi-currency work.
* **Cost of the call.** The endpoint performs full `search()` calls for orders, events, drawers,
  waste, consumption and reviews (then `_read_group` re-aggregations), so a `quarter` period on
  a busy bar loads the whole recordset in memory. It is a management screen loaded on demand,
  not a hot path; the POS console uses the cheaper single-config variant.
* **Review date window.** Reviews are filtered by `date >= start_date` only (no upper
  bound), so future-dated reviews would be counted.

---

## 9. Related modules

* Parent module: [audit_reporting_and_review.md](../audit_reporting_and_review.md)
* Sibling sections:
  [Reports](audit_reporting_and_review_reports.md) ·
  [Daily review](audit_reporting_and_review_daily_review.md) ·
  [Evidence pack](audit_reporting_and_review_evidence_pack.md)
* Addon overview: [la_recaida_audit_addon.md](../../la_recaida_audit_addon.md)
* Data producers: [pos_audit_operational_capture](../pos_audit_operational_capture.md) ·
  [audit_taxonomy_and_events](../audit_taxonomy_and_events.md)
* Settings / groups: [company_audit_settings](../company_audit_settings.md)
* POS twin console: [audit_pos_ui_assets](../audit_pos_ui_assets.md)
* Quality assurance harness that exercises the reporting surface:
  [qa_and_audit](../../qa_and_audit.md) (`qa/package.json`, `audit_findings.json`)
* Module-level context: [audit_compliance_and_quality_assurance.md](../../../audit_compliance_and_quality_assurance.md)
