# Audit Review Reporting & Dashboard — Role-Aware Audit Dashboard

## Overview

This sub-module documents the **role-aware audit dashboard** of the La Recaída audit add-on: the
transient model `lr.audit.dashboard`
([`extra-addons/la_recaida_audit/models/lr_audit_dashboard.py`](../../../../repo/extra-addons/la_recaida_audit/models/lr_audit_dashboard.py))
plus its OWL client action
([`static/src/js/audit_dashboard.js`](../../../../repo/extra-addons/la_recaida_audit/static/src/js/audit_dashboard.js)).

The dashboard answers one question — *"what happened in this POS / this company during this period,
and who should look at it?"* — and returns a **single flat JSON payload** of KPIs, panels, leaderboards
and a daily sales series. It is the entry point of the whole *Auditoría La Recaída* menu and the
first thing the owner (dueño) or the shift manager (encargado) sees in the morning.

Two design rules drive the implementation and are worth remembering before reading any line of code:

1. **Read-only and non-blocking.** The dashboard never writes business data, never raises for
   missing catalogue entries, and never uses hand-written SQL (repository finding *I20* — no raw SQL).
   It returns only JSON-native primitives (`str`, `int`, `float`, `bool`, `list`, `dict`), so a
   partial data set renders instead of breaking the view.
2. **One calculation, several surfaces.** Every derived metric (labour hours, table turnover,
   inventory variance, offline lag) is **not** recomputed here: the dashboard instantiates a virtual
   `lr.audit.report` record and calls its shared section builders, so the dashboard, the PDF/CSV
   report and the POS console can never show different numbers.

Sibling pages cover the other two surfaces that reuse those builders:
[daily review](audit_review_reporting_and_dashboard_daily_review.md) and
[audit report](audit_review_reporting_and_dashboard_audit_report.md). The parent module page is
[Audit review, reporting and dashboard](../audit_review_reporting_and_dashboard.md).

---

## Position in the system

```mermaid
flowchart TB
    subgraph UI["Odoo web client (assets_backend)"]
        CA["Client actions<br/>lr_audit_dashboard (tag)"]
        OWL["LrAuditDashboard<br/>OWL Component"]
        TPL["QWeb template<br/>la_recaida_audit.Dashboard"]
        CSS["audit_dashboard.css"]
    end

    subgraph BACK["la_recaida_audit backend"]
        DASH["lr.audit.dashboard<br/>(TransientModel)"]
        REP["lr.audit.report<br/>(shared section builders)"]
        REV["lr.audit.review<br/>(daily checklist)"]
    end

    subgraph DATA["Data read by the dashboard"]
        PO["pos.order + pos.order.line"]
        EV["lr.audit.event / lr.audit.kind"]
        DR["lr.pos.cash.drawer"]
        WS["lr.waste"]
        CE["lr.consume.event"]
        SM["stock.move"]
        IC["lr.inventory.count.line"]
        HA["hr.attendance"]
        RC["res.company / res.currency"]
    end

    CA --> OWL
    OWL --> TPL
    OWL --> CSS
    OWL -->|"orm.call lr_dashboard(role, period)"| DASH
    DASH -->|"_lr_check_role"| DASH
    DASH -->|"_lr_period_bounds"| DASH
    DASH -->|"new() virtual record"| REP
    DASH --> PO
    DASH --> EV
    DASH --> DR
    DASH --> WS
    DASH --> CE
    DASH --> REV
    DASH --> RC
    REP --> SM
    REP --> IC
    REP --> HA
    REP --> WS
    REP --> PO
    REP --> EV
```

The dashboard is deliberately **read-only consumer**: it sits on top of the events catalogue
([audit catalog and events module](../audit_catalog_and_events.md)) and the POS audit capture
([POS audit integration](../pos_audit_integration.md)) and adds *no* new persistent model of its
own. `lr.audit.dashboard` is a `TransientModel` with **zero fields** — its entire contract is the
`lr_dashboard()` method.

---

## Components

| Layer | Component | File | Responsibility |
|---|---|---|---|
| Backend | `LrAuditDashboard` (`lr.audit.dashboard`) | `models/lr_audit_dashboard.py` | Role gating, period resolution, KPI/panel assembly |
| Backend (delegated) | `LrAuditReport` (`lr.audit.report`) | `models/lr_audit_report.py` | `_lr_data`, `_lr_labor_data`, `_lr_floor_data`, `_lr_inventory_data`, `_lr_offline_data` |
| Frontend | `LrAuditDashboard` (OWL) | `static/src/js/audit_dashboard.js` | Loads payload, period switcher, number formatting |
| Frontend | `la_recaida_audit.Dashboard` | `static/src/xml/audit_dashboard.xml` | KPI cards, bar series, operation panel, floor/labour/inventory tables |
| Frontend | `audit_dashboard.css` | `static/src/css/audit_dashboard.css` | `.lr-kpi`, `.lr-panel`, `.lr-bars`, `.lr-table` styling |
| Config | `ir.actions.client` records | `views/dashboard_views.xml` | Two actions passing `lr_dashboard_role` in context |
| Config | Menu entries | `views/menu.xml` | "Dashboard del dueño" / "Dashboard del encargado" under *Auditoría La Recaída* |
| Security | `group_lr_audit_viewer`, `group_lr_audit_manager`, `group_lr_audit_external` | `security/la_recaida_audit_security.xml` | Role mapping consumed by `_lr_check_role` |

Detailed coverage of the delegated builders lives in
[audit report](audit_review_reporting_and_dashboard_audit_report.md); the review counters come from
[daily review](audit_review_reporting_and_dashboard_daily_review.md); frontend asset packaging is
described in [audit frontend assets](../audit_frontend_assets.md).

---

## Role and period resolution

### Role gating (`_lr_check_role`)

The client sends the role it *believes* it has; the server never trusts it and **clamps it down**
to what the user's groups allow:

```mermaid
flowchart TD
    A["lr_dashboard(role, period)"] --> B["_lr_check_role(role)"]
    B --> C{"has_group base.group_system<br/>or group_lr_audit_manager?"}
    C -->|yes| D{"role in ROLES?"}
    D -->|yes| E["role as requested"]
    D -->|no| F["OWNER ('owner')"]
    C -->|no| G{"has_group group_lr_audit_viewer?"}
    G -->|yes| H["forced MANAGER ('manager')"]
    G -->|no| I["AccessError:<br/>Solo el dueño o un encargado<br/>pueden ver este dashboard."]
```

Notes:

* `ROLES = {OWNER: "Dueño / gerencia", MANAGER: "Encargado"}` — the labels are returned in the
  payload as `role_label` and rendered as the page title.
* A user in `group_lr_audit_viewer` (which `point_of_sale.group_pos_manager` implies by default, see
  `security/la_recaida_audit_security.xml`) **can never escalate** to `owner` even if the action
  context asks for it.
* `base.group_system` (superuser-equivalent administrator) is always treated as owner-level.

### Period resolution (`_lr_period_bounds`)

```mermaid
flowchart LR
    P["period"] --> T{"period == 'today'?"}
    T -->|"or anything unknown"| S1["start = today"]
    P --> W{"'week'"}
    W --> S2["start = today - weekday()<br/>(Monday)"]
    P --> M{"'month'"}
    M --> S3["start = today.replace(day=1)"]
    P --> Q{"'quarter'"}
    Q --> S4["start = first day of<br/>the current 3-month block"]
    S1 --> R["Return (start_dt, end_dt,<br/>start_date, end_date)"]
    S2 --> R
    S3 --> R
    S4 --> R
```

`end_date` is always *today* (never "end of period"), and `end_dt` is built with `time.max` so the
whole current day is included. The default period depends on the resolved role:
`owner → month`, `manager → today` (this mirrors the French-summary style intent of the bar: the
owner looks at the month, the manager looks at *their* shift).

`date_from`/`date_to` are echoed back as ISO strings and also used to instantiate the virtual
`lr.audit.report` record (with `config_id = False`, i.e. all POS of the company).

---

## `lr_dashboard()` — payload contract

`lr_dashboard(role=MANAGER, period=None)` is an `@api.model` method; the front end calls it through
`orm.call("lr.audit.dashboard", "lr_dashboard", [role, period])`.

### Top-level keys

| Key | Type | Meaning |
|---|---|---|
| `role` / `role_label` | `str` | Resolved role code and its Spanish label |
| `period` / `period_label` | `str` | `today` / `week` / `month` / `quarter` and label |
| `date_from` / `date_to` | `str` | ISO dates of the computed window |
| `currency` | `str` | `company.currency_id.symbol or "$"` |
| `kpis` | `dict` | Flat KPI map (see below) |
| `panels` | `dict` | `floor`, `labor`, `inventory` — top 6 rows each |
| `top_kinds` | `list[dict]` | Top 8 event kinds by count (`name`, `code`, `severity`, `count`, `amount`) |
| `employees` | `list[dict]` | Top 8 employees by warn/critical event count |
| `series` | `list[dict]` | Daily sales: `label` (`dd/mm`), `amount`, `pct` (0–100 vs. best day) |

### KPI map

| Source | Keys |
|---|---|
| `pos.order` (state in `paid`/`done`/`invoiced`, `date_order` in window) | `sales`, `orders`, `ticket` |
| `pos.order.line` where `lr_is_tip` | `tips` |
| `lr.audit.event` grouped by `kind.code` | `voids_amount`, `voids_count`, `comps_amount`, `exceptions`, `critical`, `missing_approver` |
| `lr.pos.cash.drawer` (closed, `closed_at` in window) | `drawer_difference` |
| `lr.waste` | `waste_count`, `waste_qty` |
| `lr.consume.event` | `consume_count`, `consume_errors` |
| `lr.audit.review` (from `date_from` onward) | `reviews_pending`, `reviews_done` |
| `lr.audit.report._lr_labor_data` | `labor_hours`, `sales_per_hour`, `tips_per_hour` |
| `lr.audit.report._lr_floor_data` | `tables`, `guests`, `avg_turn_minutes`, `per_guest` |
| `lr.audit.report._lr_inventory_data` | `inventory_variance`, `inventory_variance_pct` |
| `lr.audit.report._lr_offline_data` | `offline_late`, `offline_late_amount`, `offline_max_lag`, `offline_skew` |

The voids code set is `("void", "void_after_payment", "line_deleted_sent")` and `comp` is the
courtesy code — the same constants used by `pos.config.lr_audit_panel()`, so the console and the
dashboard agree on what counts as a void.

Monetary values are rounded through `currency.round()` inside a local `money()` helper; list-type
KPI values (`waste_qty`, `reviews_pending`, …) are plain counts (`len(...)`), safe to send to JSON.

### Deliberate non-duplication

```mermaid
sequenceDiagram
    participant JS as LrAuditDashboard (OWL)
    participant M as lr.audit.dashboard
    participant R as lr.audit.report (virtual)
    participant DB as PostgreSQL

    JS->>M: orm.call lr_dashboard(role, period)
    M->>M: _lr_check_role(role)
    M->>M: _lr_period_bounds(period)
    M->>DB: pos.order / pos.order.line read_group
    M->>DB: lr.audit.event search + read_group
    M->>DB: lr.pos.cash.drawer, lr.waste, lr.consume.event, lr.audit.review
    M->>R: new({date_from, date_to, company_id, config_id: False})
    R->>DB: hr.attendance, stock.move, lr.inventory.count.line
    R-->>M: labor / floor / inventory / offline dicts
    M->>M: merge kpis = own KPIs | extras
    M-->>JS: flat JSON payload
    JS->>JS: render KPIs, series, panels
```

The virtual record is created with `report = self.env["lr.audit.report"].new({...})` — an
**in-memory** record, so no transient row is written to the database for a dashboard refresh.

---

## Frontend client action

`static/src/js/audit_dashboard.js` extends `Component`, uses `useProps(standardActionServiceProps)`
and registers the QWeb template `la_recaida_audit.Dashboard`. State shape:

```text
{ loading: bool, error: str, period: 'today'|'week'|'month'|'quarter', data: object|null }
```

* `setup()` reads `props.action.context.lr_dashboard_role` (default `"manager"`), picks the initial
  period (`owner → month`, otherwise `today`) and triggers `onWillStart(() => this.load())`.
* `load()` calls the ORM, stores the payload or the error message, and always clears `loading`
  (`try/finally`).
* `setPeriod(period)` short-circuits when the period is unchanged (no redundant RPC).
* `fmt()` → `toFixed(2)`; `pct()` → one-decimal percentage string.

Two `ir.actions.client` records with `tag = lr_audit_dashboard` are defined in
`views/dashboard_views.xml`; the role travels in the action context:

| Action id | Menu | `context` | Menu groups |
|---|---|---|---|
| `action_lr_audit_dashboard_owner` | *Dashboard del dueño* (sequence 0) | `{'lr_dashboard_role': 'owner'}` | `group_lr_audit_manager`, `base.group_system` |
| `action_lr_audit_dashboard_manager` | *Dashboard del encargado* (sequence 0) | `{'lr_dashboard_role': 'manager'}` | `group_lr_audit_viewer` |

Both live under the root menu `menu_lr_audit_root` (*Auditoría La Recaída*), itself a child of
`point_of_sale.menu_point_root`.

The template renders, from top to bottom:

1. Header with `role_label`, `period_label` and the date window, plus the **Hoy / Semana / Mes /
   Trimestre** button group.
2. Six KPI cards (ventas, propinas, voids, cortesías, diferencia de caja, excepciones).
3. Six more KPI cards fed by the delegated sections (venta por hora, propina por hora, comensales,
   rotación media, variación de inventario, cola y offline).
4. A bar-chart panel for the `series` (width driven by `row.pct`) next to an *Operación* mini-grid
   (mermas, consumos, revisiones pendientes, sin aprobador) and the exceptions-per-employee list.
5. Three tables — salón, mano de obra, inventario — fed by `panels`, with explicit empty states
   ("Sin cuentas con mesa en el periodo.", "Sin ventas en el periodo.", …).

Error and loading states are first-class: `t-if="this.state.error"` renders a red alert with the
raw message (including the `AccessError` text when a non-auditor opens the action by URL), and a
spinner covers the fetch.

---

## Process flow: what the manager sees in the morning

```mermaid
flowchart LR
    A["Manager opens<br/>Dashboard del encargado"] --> B["Role clamped to manager<br/>period defaults to 'today'"]
    B --> C["KPIs of the shift:<br/>sales, tips, voids, comps,<br/>drawer difference, exceptions"]
    C --> D["Panels:<br/>floor turnover, labour productivity,<br/>inventory variance, offline lag"]
    D --> E["Reviews pending counter<br/>(lr.audit.review, state = draft)"]
    E --> F{"reviews_pending > 0?"}
    F -->|yes| G["Open Revisión diaria<br/>to clear the checklist"]
    F -->|no| H["Shift audited"]
```

`reviews_pending` / `reviews_done` are counted on `lr.audit.review` records whose `date >=
start_date` for the company; the checklist itself is built by the cron
`cron_lr_audit_review → model._cron_generate_reviews()` (see `data/ir_cron_data.xml` and the
[daily review page](audit_review_reporting_and_dashboard_daily_review.md)).

---

## Security model

| Group | Defined in | Effect on the dashboard |
|---|---|---|
| `base.group_system` | Odoo core | Owner-level payload, any period |
| `la_recaida_audit.group_lr_audit_manager` | `security/la_recaida_audit_security.xml` | Requested role honoured (owner by default) |
| `la_recaida_audit.group_lr_audit_viewer` | idem (implied by `point_of_sale.group_pos_manager`) | Forced `manager` role |
| `la_recaida_audit.group_lr_audit_external` | idem | Menu visibility only; dashboard raises `AccessError` |

Two layers protect the data:

* **UI layer** — menu items are group-restricted, so a plain POS user does not see the dashboard.
* **Server layer** — `_lr_check_role()` raises `AccessError` for anyone who is neither auditor nor
  administrator, regardless of how the client action was reached.

Because the delegated builders read `hr.attendance` and the inventory models with `sudo()`, the
*record rules* of those modules do not apply inside the report — the dashboard is a management view
for users who already see tips and cash differences. This trade-off is documented in
`_lr_labor_data()`'s docstring and is the same one used by the report and the POS console.

The dashboard performs **no writes**; it cannot create or alter audit events (those are immutable —
see [audit catalog and events](../audit_catalog_and_events.md)).

---

## Extending the dashboard

| Goal | Where to change |
|---|---|
| New KPI from existing models | Add to the `kpis` dict in `lr_dashboard()`; use `Event._read_group` / `Order._read_group` instead of looping over recordsets where possible |
| New derived metric shared with the PDF | Add a section builder to `LrAuditReport` (`_lr_*_data`) and expose its `totals` in `extras` — never recompute the arithmetic in the dashboard |
| New panel table | Add a key under `panels` and a matching table in `static/src/xml/audit_dashboard.xml` |
| New period | Extend `_lr_period_bounds()` **and** the `period_label` map, then add a button in the QWeb template |
| New role | Extend `ROLES` and the clamping logic in `_lr_check_role()`, plus one `ir.actions.client` + menuitem pair |
| Different default period | The `period = period or (...)` line in `lr_dashboard()` and the `state.period` initialiser in `audit_dashboard.js` must be kept in sync |

Pitfalls worth flagging for maintainers:

* **Do not "optimise" the two event loops into one SQL query.** The module is under the no-raw-SQL
  policy (finding *I20*); `_read_group` and `.filtered()` are the sanctioned tools.
* `top_kinds` and `employees` sorts use `(-count, code)` / `(-count, name)` tuples so results are
  deterministic across refreshes.
* `series` is scaled against the *maximum day of the requested window* (`max_series or 1.0`), which
  means bar widths are comparable inside a view but not across periods.
* The dashboard loads `pos.order` recordsets into memory twice (`orders` for sales, then again
  inside `_lr_data()` via the virtual report). This is O(orders in window) — safe for a bar's month
  but a candidate for rework if the window grows to a year, and it is the reason the payload is
  limited to the current period.
* `lr_dashboard()` mutates nothing, so it is safe to call from a scheduled action or a test without
  cleanup; only the `lr.audit.report.new()` in-memory record and its delegated `.sudo()` reads are
  involved.

---

## Related documentation

* [Audit review, reporting and dashboard](../audit_review_reporting_and_dashboard.md) — parent module
* [Daily review](audit_review_reporting_and_dashboard_daily_review.md) — the checklist whose counters feed `reviews_pending` / `reviews_done`
* [Audit report](audit_review_reporting_and_dashboard_audit_report.md) — shared `_lr_*_data` builders, PDF/CSV export, scheduled e-mail delivery
* [Audit catalog and events](../audit_catalog_and_events.md) — `lr.audit.event` / `lr.audit.kind` / `lr.audit.reason`
* [Audit company configuration](../audit_company_configuration.md) — company-level delivery settings
* [Audit frontend assets](../audit_frontend_assets.md) — asset bundle registration for the dashboard JS/CSS/XML
* [POS audit integration — console and exports](../pos_audit_integration/pos_audit_integration_console_and_exports.md) — the POS-side panel that mirrors the same KPI sections
* [Audit capture, reporting and compliance](../../../Audit_capture,_reporting,_and_compliance.md) — top-level capability overview
