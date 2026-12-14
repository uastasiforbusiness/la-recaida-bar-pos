# Audit Reporting and Review

## Purpose

This module is the **reading and accountability layer** of the `la_recaida_audit` Odoo addon. Where
[Audit Taxonomy and Events](audit_taxonomy_and_events.md) defines the catalog of event types and
[POS Audit Operational Capture](pos_audit_operational_capture.md) writes immutable
`lr.audit.event` records at the moment of sale, this module turns that raw evidence into something a
business owner, a shift manager (`encargado`) or an external auditor can actually use:

| Question asked by the business | Answering component |
| --- | --- |
| "How did the shift / month go? Voids, comps, cash differences, tips, productivity?" | `lr.audit.dashboard` (role-scoped KPI board) |
| "Give me the numbers per employee, signed and exportable" | `lr.audit.report` (CSV + PDF, scheduled e-mail) |
| "Prove the log wasn't edited; hand it to the authority" | `lr.audit.pack` (hash-chained ZIP evidence bundle) |
| "Did somebody review yesterday's exceptions?" | `lr.audit.review` + `lr.audit.review.line` (daily checklist) |

The module is **strictly read-only with respect to the POS**: it never blocks a sale, a void or a cash
closing. It opens new windows on data but delivers primitives ready for JSON (`int`, `float`, `str`,
`bool`) so that a missing catalog entry or an odd event can never break a screen.

## Architecture Overview

The four models in this module share one design rule: **all business arithmetic lives in exactly one
place** (`lr.audit.report`) and the other consumers *re-use* it by instantiating a transient record
instead of re-implementing the query.

```mermaid
flowchart TB
    subgraph capture["Capture layer (other modules)"]
        EV["lr.audit.event<br/>hash-chained, immutable"]
        PO["pos.order / pos.order.line"]
        DR["lr.pos.cash.drawer"]
        WS["lr.waste"]
        SM["stock.move (recipe consumption)"]
        IL["lr.inventory.count.line"]
        AT["hr.attendance"]
    end

    subgraph core["Canonical calculation engine"]
        RPT["lr.audit.report<br/>_lr_data / _lr_labor_data<br/>_lr_floor_data / _lr_inventory_data<br/>_lr_offline_data"]
    end

    subgraph consumers["Consumers"]
        DB["lr.audit.dashboard<br/>owner / manager KPIs"]
        JS["audit_dashboard.js<br/>Odoo client action"]
        POSP["PosConfig.lr_audit_panel<br/>POS manager console"]
        MAIL["_cron_send_delivery<br/>mail.mail + attachments"]
    end

    subgraph evidence["Evidence & accountability"]
        PACK["lr.audit.pack<br/>ZIP + manifest + SHA-256"]
        REV["lr.audit.review<br/>lr.audit.review.line"]
        VER["LrAuditEvent._lr_verify"]
    end

    EV --> RPT
    PO --> RPT
    DR --> RPT
    WS --> RPT
    SM --> RPT
    IL --> RPT
    AT --> RPT

    RPT --> DB
    DB --> JS
    RPT --> POSP
    RPT --> MAIL

    EV --> PACK
    VER --> PACK
    VER --> REV
    EV --> REV
    RPT --> REV

    PACK -. "shares _lr_csv_cell" .-> RPT
```

### Dependency direction

```mermaid
flowchart LR
    E["lr.audit.event"] --> P["lr.audit.pack"]
    E --> V["lr.audit.review"]
    P --> R["lr.audit.report"]
    R --> D["lr.audit.dashboard"]
    E --> R
    CFG["pos.config<br/>thresholds + retention"] --> R
    CFG --> V
    COMP["res.company<br/>lr_audit_delivery_*"] --> R
    COMP --> D
```

Note the two deliberate *reverse* dependencies that keep the code DRY:

* `lr.audit.report` imports `LrAuditPack` only for the shared `_lr_csv_cell()` formula-injection guard
  (`from .lr_audit_pack import LrAuditPack`), so the CSV of the pack and the CSV of the report cannot
  diverge in their text sanitisation.
* `lr.audit.pack` imports `GENESIS_HASH` from `lr_audit_event.py`, so the "64 zeros" root of the hash
  chain has exactly one definition.

## High-Level Functionality by Sub-Module

### 1. Canonical report engine and exports — `lr.audit.report`

**Full documentation:** [audit_reporting_and_review_reports.md](audit_reporting_and_review/audit_reporting_and_review_reports.md)

A `TransientModel` that is both a wizard (pick a date range and optionally one POS, press CSV/PDF) and
the **shared calculation kernel** of the whole module. Its private API is what everybody else calls:

* `_lr_data()` — per-employee rows: sales, tax, net revenue, taxable base, tips, voids, discounts,
  comps, cash-difference, exception counts, missing-approver counts, `void_pct`, plus a `TOTAL` row,
  the list of `alerts`, the `approvals` grouping by approver and the `over_threshold` rows.
* `_lr_labor_data(data)` — hours worked from `hr.attendance` (open shifts clipped to *now*), sales per
  hour, tips per hour, orders per hour.
* `_lr_floor_data()` — table turn-time and guests per table (only orders that have a table; counter and
  bar sales are intentionally excluded).
* `_lr_inventory_data()` — theoretical consumption vs. waste vs. counted adjustment, converted to the
  product's UoM, valued at `standard_price`.
* `_lr_offline_data()` — queue/offline signals derived from `date_order` vs `create_date`, plus repeated
  `uuid`s (possible double charge).

Monetary semantics are fixed and documented in code: the menu price already includes VAT and tips are a
tax-free line inside the total, therefore

```
revenue (venta)  = sales − tips
base   (base gravable) = revenue − tax
tax    (IVA)     = pos.order.amount_tax (computed by core)
```

Two cron entry points complete the sub-module: `_cron_send_delivery()` (per company, daily or Monday-only)
and `_lr_send_delivery(company)`, which builds the report, renders CSV **and** PDF, attaches both and
sends a `mail.mail`, storing `lr_audit_delivery_last_sent` / `lr_audit_delivery_last_error` on the company
so a silent mail-server failure stays visible instead of crashing the cron.

### 2. Evidence pack — `lr.audit.pack`

**Full documentation:** [audit_reporting_and_review_evidence_pack.md](audit_reporting_and_review/audit_reporting_and_review_evidence_pack.md)

A persistent model that serialises a date range (optionally one POS) into a downloadable ZIP containing
`eventos.csv`, `manifiesto.json` and a `LEEME.txt` instruction sheet, and stamps the bundle with its
SHA-256 plus the chain head hash. Buttons exposed in `views/lr_audit_pack_views.xml`:

```mermaid
stateDiagram-v2
    [*] --> draft
    draft --> generated: action_generate
    generated --> verified: action_verify (chain ok)
    generated --> failed: action_verify (chain broken)
    verified --> verified: action_verify (re-check)
    failed --> failed: action_verify (still broken)
    verified --> generated: action_generate (new period/regenerate)
    failed --> generated: action_generate
```

`action_verify()` is the accountability gate: it re-runs `LrAuditEvent._lr_verify()` on the pack's own
domain and, on failure, returns a sticky danger notification naming the first bad event id — telling the
operator **not** to hand the bundle over.

### 3. Daily exception review — `lr.audit.review`

**Full documentation:** [audit_reporting_and_review_daily_review.md](audit_reporting_and_review/audit_reporting_and_review_daily_review.md)

The human-in-the-loop counterpart of the pack. Once per POS per night, the cron
`cron_lr_audit_review` (see `extra-addons/la_recaida_audit/data/ir_cron_data.xml`, daily at 11:00)
calls `_cron_generate_reviews()`, which creates yesterday's review for every `pos.config` with
`lr_audit_review_required` and loads the *not yet claimed* warn/critical events of that day as checklist
lines. A review can only be closed (`action_confirm`) when every line is either ticked or justified by a
note — otherwise a `UserError` reports how many are missing. A day with no exceptions can be closed
unticked and is annotated "Día sin excepciones."

```mermaid
flowchart LR
    CRON["_cron_generate_reviews<br/>daily 11:00"] --> RV["lr.audit.review<br/>(date, config_id)"]
    RV -->|action_load_exceptions| LINES["lr.audit.review.line"]
    EV["lr.audit.event<br/>severity in warn/critical"] --> LINES
    LINES -->|all handled or justified| DONE["state = done<br/>reviewed_at, reviewer_id"]
    LINES -->|unchecked lines| ERR["UserError: missing N"]
    DONE -->|action_reopen| DRAFT["state = draft"]
```

### 4. Role-scoped dashboard — `lr.audit.dashboard`

**Full documentation:** [audit_reporting_and_review_dashboard.md](audit_reporting_and_review/audit_reporting_and_review_dashboard.md)

The `lr_dashboard(role, period)` server method returns the whole board as one JSON-safe dictionary, and the
OWL client action (`extra-addons/la_recaida_audit/static/src/js/audit_dashboard.js`, registered through
the manifest under `web.assets_backend`) renders it. Services are in
[Audit POS UI Assets](audit_pos_ui_assets.md).

`_lr_check_role` is the access gate and the **only** place where roles are resolved:

| Caller group | Effective role | Default period |
| --- | --- | --- |
| `base.group_system` or `la_recaida_audit.group_lr_audit_manager` | as requested (owner by default) | `month` (owner) |
| `la_recaida_audit.group_lr_audit_viewer` | forced to `manager` | `today` |
| anything else | `AccessError` | — |

Periods are `today`, `week`, `month`, `quarter`, resolved by `_lr_period_bounds()`; the dashboard then
re-uses the report engine (via `self.env["lr.audit.report"].new({...})`) for labor, floor, inventory and
offline sections — the source comment states the intent explicitly: *"si se duplicara aquí, el dashboard y
el PDF podrían dar números distintos"*.

## Cross-Cutting Design Rules

These rules explain most of the code shape and are worth preserving in any change:

```mermaid
flowchart TB
    A["Read-only & non-blocking"] --> A1["report/dashboard only SELECT<br/>no custom SQL anywhere"]
    A --> A2["catalog gaps return empty recordset,<br/>never an exception"]
    B["Single source of truth"] --> B1["arithmetic lives in lr.audit.report"]
    B --> B2["CSV sanitising lives in LrAuditPack._lr_csv_cell"]
    B --> B3["GENESIS_HASH lives in lr_audit_event"]
    C["Money correctness"] --> C1["revenue = sales - tips"]
    C --> C2["base = revenue - tax<br/>tips stay outside the taxable base"]
    D["Print-safety"] --> D1["formula injection guard on<br/>= + - @ prefixed strings"]
    D --> D2["round in the company currency"]
```

* **No blocking side effects.** Both report and dashboard are pure reads. `hr.attendance` is read with
  `sudo()` on purpose (documented in `_lr_labor_data`) because attendance rules restrict a user to their
  own records while the report is a management artefact.
* **Export safety.** `_lr_csv_cell()` prefixes `'` to strings starting with `=`, `+`, `-` or `@`, and
  every CSV is written UTF-8 with BOM (`utf-8-sig`), `;` delimiter — the format expected by Excel in the
  Spanish locale used by the venue.
* **Multi-company.** Every query is filtered by `company_id`; `lr.audit.review.company_id` is a *stored
  related* on `config_id.company_id` so the record rule `[('company_id','in',company_ids)]` in
  `security/ir.access.csv` works without a join.
* **Uniqueness.** `lr.audit.review` has `UNIQUE(date, config_id)` (one review per POS per day) and
  `lr.audit.review.line` has `UNIQUE(review_id, event_id)` (an event cannot be claimed twice).

## Data Flow of a Reporting Request

```mermaid
sequenceDiagram
    participant U as Owner / Manager
    participant UI as Dashboard or Report wizard
    participant DB as lr.audit.dashboard
    participant RP as lr.audit.report
    participant M as POS / inventory / HR data

    U->>UI: open "Dashboard del dueño"
    UI->>DB: lr_dashboard(role="owner", period="month")
    DB->>DB: _lr_check_role + _lr_period_bounds
    DB->>M: read_group on pos.order, lr.audit.event, cash drawers, waste, consume
    DB->>RP: new({date_from, date_to, company_id})
    RP-->>DB: _lr_labor_data / _lr_floor_data / _lr_inventory_data / _lr_offline_data
    DB-->>UI: JSON-safe dict (kpis, panels, top_kinds, employees, series)
    UI-->>U: KPIs + panels rendered by audit_dashboard.js
```

## Interplay with Cron Jobs and Configuration

The module consumes configuration that is edited elsewhere and documented in
[Company Audit Settings](company_audit_settings.md):

| Setting | Model / field | Effect here |
| --- | --- | --- |
| Void threshold (%) | `pos.config.lr_audit_void_max_pct` | Populates `over_threshold` in `_lr_data()` and the PDF "Por encima del umbral de voids" table |
| Comp threshold (%) | `pos.config.lr_audit_comp_max_pct` | Returned as `comp_threshold` for the exception report |
| Daily review required | `pos.config.lr_audit_review_required` | Drives `_cron_generate_reviews()` |
| Delivery enabled / e-mails / period | `res.company.lr_audit_delivery_*` | Drives `_cron_send_delivery()` |
| Retention years | `pos.config.lr_audit_retention_years` | Read when events are sealed (>= 5 years, see [Audit Taxonomy and Events](audit_taxonomy_and_events.md)) |

Cron registrations (`extra-addons/la_recaida_audit/data/ir_cron_data.xml`):

| Cron | Model | Schedule | Method |
| --- | --- | --- | --- |
| `cron_lr_audit_review` | `lr.audit.review` | daily 11:00 | `_cron_generate_reviews()` |
| `cron_lr_audit_delivery` | `lr.audit.report` | daily 07:30 | `_cron_send_delivery()` |
| `cron_lr_audit_offline_scan` | `pos.order` | hourly | `_lr_audit_scan_offline()` (capture side, see [POS Audit Operational Capture](pos_audit_operational_capture.md)) |

## Menus and Permissions

`views/menu.xml` places the whole tree under *Point of Sale → Auditoría La Recaída*, visible to
`group_lr_audit_viewer` and `group_lr_audit_external`. Reporting entries relevant to this module:

* *Dashboard del dueño* — `group_lr_audit_manager` or `base.group_system`; client action tag
  `lr_audit_dashboard` with `context={'lr_dashboard_role': 'owner'}`
  (`views/dashboard_views.xml`).
* *Dashboard del encargado* — `group_lr_audit_viewer`, context `manager`.
* *Revisión diaria* — `action_lr_audit_review`.
* *Resumen de auditoría (PDF/CSV)* — `action_lr_audit_report` (`target: new` form wizard).
* *Paquetes de evidencia* — `action_lr_audit_pack` (`list,form`).

Access rights come from `security/ir.access.csv`: viewers get read on packs, reviews and review lines;
managers get full CRUD; the transient report and dashboard grant CRUD to both viewer and external groups;
and a `company_ids`-based record rule accompanies every model for multi-company isolation.

```mermaid
flowchart TB
    ROOT["Auditoría La Recaída<br/>group_lr_audit_viewer + group_lr_audit_external"]
    ROOT --> DBO["Dashboard del dueño<br/>group_lr_audit_manager / base.group_system"]
    ROOT --> DBM["Dashboard del encargado<br/>group_lr_audit_viewer"]
    ROOT --> RPTM["Resumen de auditoría (PDF/CSV)"] --> RPT["lr.audit.report wizard"]
    ROOT --> RVM["Revisión diaria"] --> RV["lr.audit.review"]
    ROOT --> PKM["Paquetes de evidencia"] --> PK["lr.audit.pack"]
```

## Related Documentation

* Parent addon overview: [La Recaída Audit Addon](../la_recaida_audit_addon.md)
* Audit area overview: [Audit, Compliance and Quality Assurance](../../audit_compliance_and_quality_assurance.md)
* Event catalog, hash chain and retention: [Audit Taxonomy and Events](audit_taxonomy_and_events.md)
* Capture of events at the counter: [POS Audit Operational Capture](pos_audit_operational_capture.md)
* Settings consumed by this module: [Company Audit Settings](company_audit_settings.md)
* Dashboard/console OWL assets: [Audit POS UI Assets](audit_pos_ui_assets.md)
* Generic Odoo audit trail addon backing the technical log: [Auditlog Addon](../auditlog_addon.md)
* Generic QA harness and findings: [QA and Audit](../qa_and_audit.md)
* Sources of the derived metrics: [La Recaída Inventory Addon](../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon.md)
  (waste, counts, recipe consumption) and
  [La Recaída Employees Addon](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md)
  (attendance, cash drawers, approvers).
