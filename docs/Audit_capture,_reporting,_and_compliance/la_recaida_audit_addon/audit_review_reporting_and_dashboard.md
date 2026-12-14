# Audit Review, Reporting and Dashboard

`audit_review_reporting_and_dashboard` is the **read-and-report half** of the La Recaída audit addon
(`extra-addons/la_recaida_audit`). It answers three questions that the bar's owner and shift managers
ask every day:

1. *What happened in the POS today that deserves a look?* — a per-employee exception summary
   with void ratios, discounts, comps, drawers, tips and payroll productivity.
2. *Did anyone actually review it?* — a daily checklist that must be checked off, exception by
   exception, before the day is closed administratively.
3. *What is the state of the business right now?* — a role-aware dashboard that mixes audit KPIs
   with floor turnover, labour productivity, inventory variance and offline/queue anomalies.

The sibling branch of this addon, [Audit Catalog and Events](audit_catalog_and_events.md),
**produces** the immutable `lr.audit.event` records (write, hash-chain, catalog). This module
**consumes** them, and never writes to the POS flow: every entry point is read-only or produces a
derived artefact (CSV, PDF, e-mail, checklist rows). It deliberately contains **no blocking logic** —
an audit report that stops a sale or a cash close would be worse than no audit report at all.

## Position in the addon

```mermaid
flowchart TB
    subgraph producers["Event production (other sub-modules)"]
        CAT["Audit Catalog and Events<br/>lr.audit.event / kind / reason / pack"]
        POS["POS Audit Integration<br/>pos.order / pos.session / drawer / operations"]
    end

    subgraph this["audit_review_reporting_and_dashboard"]
        RPT["LrAuditReport<br/>lr.audit.report"]
        DSH["LrAuditDashboard<br/>lr.audit.dashboard"]
        REV["LrAuditReview / LrAuditReviewLine<br/>lr.audit.review"]
    end

    subgraph consumers["Consumers"]
        JS["audit_dashboard.js<br/>(backend client action)"]
        PDF["PDF / CSV download<br/>& mail.mail attachments"]
        CFG["res.config.settings<br/>'send now' button"]
    end

    CAT -->|"events, kinds, severities"| RPT
    CAT -->|"events for checklist lines"| REV
    POS -->|"drawers, orders, tips, offline flags"| RPT
    POS -->|"warn / critical events of the day"| REV
    RPT -->|"reuses _lr_labor_data / _lr_floor_data /<br/>_lr_inventory_data / _lr_offline_data"| DSH
    DSH --> JS
    RPT --> PDF
    RPT --> CFG
```

The POS console (see [POS Audit Integration](pos_audit_integration.md)) calls the *same*
`lr.audit.report` helper methods, so the console, the dashboard and the PDF can never disagree about
a number. That single-source-of-truth contract is the central design rule of this module.

## Sub-modules

| Sub-module | Model(s) | Responsibility |
| --- | --- | --- |
| [Dashboard](audit_review_reporting_and_dashboard/audit_review_reporting_and_dashboard_dashboard.md) | `lr.audit.dashboard` (TransientModel) | Role-aware KPI payload (`owner` / `manager`) for the backend client action, with period selection and two top-8 panels. |
| [Audit Report](audit_review_reporting_and_dashboard/audit_review_reporting_and_dashboard_audit_report.md) | `lr.audit.report` (TransientModel) | The analytical core: per-employee exception table, labour, floor turnover, inventory variance, offline/queue data; CSV and PDF exports; scheduled e-mail delivery. |
| [Daily Review](audit_review_reporting_and_dashboard/audit_review_reporting_and_dashboard_daily_review.md) | `lr.audit.review`, `lr.audit.review.line` | Persistent daily checklist per POS: load the day's exception events, force a `handled` mark or a note, then confirm or reopen. |

## Component interaction

```mermaid
flowchart LR
    subgraph backend["Backend (read paths)"]
        A["lr.audit.dashboard.lr_dashboard(role, period)"]
        B["lr.audit.report._lr_data()"]
        C["_lr_labor_data()"]
        D["_lr_floor_data()"]
        E["_lr_inventory_data()"]
        F["_lr_offline_data()"]
        G["action_export_csv()"]
        H["action_export_pdf()"]
    end

    subgraph data["Data sources"]
        O["pos.order / pos.order.line"]
        EV["lr.audit.event"]
        DR["lr.pos.cash.drawer"]
        WS["lr.waste"]
        CE["lr.consume.event"]
        SM["stock.move (lr_consume_event_id)"]
        CL["lr.inventory.count.line"]
        AT["hr.attendance"]
        TB["restaurant.table"]
    end

    A --> B
    A --> C
    A --> D
    A --> E
    A --> F
    B --> O
    B --> EV
    B --> AT
    C --> AT
    D --> TB
    D --> O
    E --> SM
    E --> WS
    E --> CL
    F --> O
    A --> DR
    A --> WS
    A --> CE
    G --> B
    G --> C
    G --> D
    G --> E
    G --> F
    H --> B
    H --> C
    H --> D
    H --> E
    H --> F
```

## Access model

Two security groups defined in `extra-addons/la_recaida_audit/security/la_recaida_audit_security.xml`
gate this module:

```mermaid
flowchart TD
    SM["base.group_system<br/>(owner / superuser)"] --> OWNER["role = owner<br/>whole company, default period = month"]
    MGR["la_recaida_audit.group_lr_audit_manager"] --> OWNER
    VWR["la_recaida_audit.group_lr_audit_viewer"] --> MGRV["role = manager<br/>default period = today"]
    PPM["point_of_sale.group_pos_manager<br/>implies group_lr_audit_viewer"] --> MGRV
    NONE["any other user"] --> ERR["AccessError"]
```

`LrAuditDashboard._lr_check_role()` derives the effective role from the caller's groups instead of
trusting the `role` argument coming from the client: a viewer is always downgraded to `manager`,
and a manager/system user can pick either. Users with neither group get an `AccessError`.
The roles themselves are the module-level constants `ROLES = {owner, manager}` with the Spanish
labels *Dueño / gerencia* and *Encargado*.

The manager role is a **scope** label, not a POS filter: `lr_dashboard()` always searches the whole
company and only uses the role to choose the default period and the label shown in the UI.

## Period resolution

`_lr_period_bounds(period)` is the single calendar helper used by the dashboard:

| `period` | `start_date` | Label |
| --- | --- | --- |
| `today` (default for `manager`) | today | Hoy |
| `week` | Monday of the current week | Esta semana |
| `month` (default for `owner`) | 1st of the current month | Este mes |
| `quarter` | 1st day of the current quarter | Este trimestre |

It returns `(start_datetime, end_datetime, start_date, end_date)`; the datetimes are used for
`occurred_at` / `date_order` domains, the dates for `lr.audit.review.date` and for the
`lr.audit.report` transient record the dashboard builds to reuse the report analytics.

## Shared analytics contract

The dashboard does not re-implement the analytics. It builds an *unsaved* `lr.audit.report`
record with the resolved period and company and calls the report helpers directly:

```python
report = self.env["lr.audit.report"].new({...})
labor = report._lr_labor_data(report._lr_data())
floor = report._lr_floor_data()
inventory = report._lr_inventory_data()
offline = report._lr_offline_data()
```

Consequences worth remembering when maintaining this module:

* Any new "extra" KPI must be added to `_lr_data()` / `_lr_*_data()` in
  [Audit Report](audit_review_reporting_and_dashboard/audit_review_reporting_and_dashboard_audit_report.md)
  and then simply surfaced in the dashboard payload — never computed twice.
* The report methods must stay **side-effect free and defensive**: they are called on a virtual
  record with `config_id = False`, so they may not assume a POS configuration exists, and they must
  return zeroed structures rather than raise when an optional feature (e.g. `restaurant.table`) is
  absent.
* The dashboard finds the same data sources as the POS console (`lr.pos.cash.drawer`, `lr.waste`,
  `lr.consume.event`, `lr.audit.review`), so a fixture change there propagates to both views.

## Scheduled automation

Three crons in `extra-addons/la_recaida_audit/data/ir_cron_data.xml` interact with this module:

| Cron | Schedule | Entry point | Effect |
| --- | --- | --- | --- |
| `cron_lr_audit_review` | daily (next call 11:00) | `lr.audit.review._cron_generate_reviews()` | Creates yesterday's checklist for every POS with `lr_audit_review_required` and loads the pending exception events. |
| `cron_lr_audit_delivery` | daily (next call 07:30) | `lr.audit.report._cron_send_delivery()` | Builds and mails yesterday's (or the last week's) CSV + PDF to the company's configured recipients. |
| `cron_lr_audit_offline_scan` | hourly | `pos.order._lr_audit_scan_offline()` | Owned by the POS integration sub-module; produces the offline events that `_lr_offline_data()` reads. |

The delivery cron is also reachable on demand from the settings screen
(`res.config.settings.action_lr_audit_send_now()`), which calls `_lr_send_delivery()` and reports the
result through a notification.

```mermaid
sequenceDiagram
    participant Cron as ir.cron (07:30)
    participant Rpt as lr.audit.report
    participant Comp as res.company
    participant Mail as mail.mail
    Cron->>Rpt: _cron_send_delivery()
    Rpt->>Comp: search(lr_audit_delivery_enabled = True)
    loop each company
        Rpt->>Rpt: _lr_send_delivery(company)
        Rpt->>Rpt: action_export_csv() + action_export_pdf()
        Rpt->>Mail: create with CSV and PDF attachments
        Mail->>Mail: send()
        alt send failed or state = exception
            Rpt->>Comp: write lr_audit_delivery_last_error
        else ok
            Rpt->>Comp: write lr_audit_delivery_last_sent
        end
    end
```

Failure is recorded on the company record (`lr_audit_delivery_last_error`, truncated to 500 chars)
instead of propagating, so a missing mail server never breaks the cron.

## Related modules

* [la_recaida_audit_addon](../la_recaida_audit_addon.md) — the addon overview, manifest and asset bundles.
* [Audit Catalog and Events](audit_catalog_and_events.md) — `lr.audit.event` / `lr.audit.kind` /
  `lr.audit.reason` / `lr.audit.pack`, i.e. everything this module aggregates.
* [POS Audit Integration](pos_audit_integration.md) — produces the POS-side events and the
  `lr_audit_offline` / `lr_audit_sync_lag_minutes` fields read by `_lr_offline_data()`, and hosts the
  in-POS console that mirrors the dashboard payload.
* [Audit Company Configuration](audit_company_configuration.md) — `res.company` delivery fields and
  the `res.config.settings` proxy used by the "send now" action.
* [Audit Frontend Assets](audit_frontend_assets.md) — `static/src/js/audit_dashboard.js`, the OWL
  client action that calls `lr.audit.dashboard.lr_dashboard`.
* [auditlog addon](../auditlog_addon.md) — the generic technical audit log; orthogonal to this
  business-level audit trail.
* [Inventory addon](../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon.md) —
  source of `lr.waste`, `lr.consume.event`, `lr.inventory.count.line` and the consume `stock.move`
  rows used by `_lr_inventory_data()`.
* [Employees addon](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon.md) —
  source of `lr.pos.cash.drawer` and the approver/PIN logic behind the `pin_failed` events.

## Configuration surface consumed here

This module reads (but does not define) the following POS settings:

| Field | Model | Used by |
| --- | --- | --- |
| `lr_audit_void_max_pct` | `pos.config` | `_lr_data()` → `over_threshold` alert section in the PDF |
| `lr_audit_comp_max_pct` | `pos.config` | `_lr_data()` → `comp_threshold` value |
| `lr_audit_review_required` | `pos.config` | `_cron_generate_reviews()` |
| `lr_audit_delivery_enabled` / `_emails` / `_period` | `res.company` | delivery cron and "send now" |
| `lr_audit_delivery_last_sent` / `_last_error` | `res.company` | delivery feedback shown in settings |

## Design invariants

1. **Read-only.** Nothing in this module mutates a POS document. The only writes are to transient
   report/dashboard records and to the review checklists.
2. **No raw SQL and no hand-built queries.** All aggregation goes through `search()`,
   `_read_group()` and `mapped()` so multi-company and record rules stay in force.
3. **Primitive JSON payloads.** Dashboard and panel builders return plain `dict[str, str | float | list]`
   values; an incomplete catalog can degrade a number to zero but can never break a render.
4. **Never trusting the client.** The dashboard recomputes the role from groups; the review keeps the
   `UNIQUE(date, config_id)` and `UNIQUE(review_id, event_id)` constraints so a checklist cannot be
   duplicated by a double click or a cron re-run.
5. **Exception totals are additive across reviewers.** The review loads only exception events
   (`severity in warn/critical`) that are not already attached to another review, so the same event
   cannot be swept twice.
