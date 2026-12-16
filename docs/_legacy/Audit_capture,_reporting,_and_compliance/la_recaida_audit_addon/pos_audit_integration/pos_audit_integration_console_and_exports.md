# POS Audit Console and Exports

The **POS audit console and exports** slice of `la_recaida_audit` exposes the audit trail *inside the Point of Sale*. It is the read-only surface a shift manager (or the owner) opens from the POS console while the restaurant is running: a summary of the shift's exceptions, plus CSV/PDF downloads of the same data, without leaving the till.

Its responsibilities are narrow and deliberately asymmetric:

| Capability | Entry point | Writes? |
|---|---|---|
| Shift audit panel (KPIs, event list, floor/labor/inventory panels) | `pos.config.lr_audit_panel(config_id, period)` | No |
| CSV export of the period's events | `pos.config.lr_audit_export_csv(config_id, period)` | No |
| PDF export of the period's events | `pos.config.lr_audit_export_pdf(config_id, period)` | No |
| Record a wrong POS/authorizer PIN | `pos.config.lr_audit_report_pin_failure(config_id)` | Yes — appends one immutable `lr.audit.event` |
| Per-POS audit policy (thresholds, retention) | fields on `pos.config` + `_lr_check_audit_policy` | Configuration only |
| POS-side tab and rail entry | `static/src/js/pos_audit_panel.js`, `pos_pin_failure.js` | No |

Everything the panel and the downloads show comes from the module's own forensic primitives — the immutable event log, the reconciliation computed by `lr.audit.report`, the cash-drawer records and the tip lines. This page documents only the **POS console boundary**; the underlying event model, the hash chain and the report engine are documented elsewhere (see [References](#references)).

---

## Where this module sits

```mermaid
flowchart TD
    subgraph Client["POS client bundle (point_of_sale._assets_pos)"]
        TabPatch["pos_audit_panel.js<br/>LrAdminScreen patch: tab Auditoria"]
        RailPatch["pos_audit_panel.js<br/>LrSidebar patch: rail entry"]
        PinJS["pos_pin_failure.js<br/>reportPinFailure"]
    end

    subgraph ConfigModel["pos.config (this module)"]
        PanelRPC["lr_audit_panel"]
        ExportCSV["lr_audit_export_csv"]
        ExportPDF["lr_audit_export_pdf"]
        PinRPC["lr_audit_report_pin_failure"]
        Scope["_lr_audit_scope<br/>permission + period"]
        Bounds["_lr_audit_period_bounds"]
        Policy["lr_audit_* policy fields"]
    end

    subgraph Backing["Backing models"]
        Event["lr.audit.event"]
        Report["lr.audit.report (TransientModel)"]
        Order["pos.order"]
        Line["pos.order.line"]
        Drawer["lr.pos.cash.drawer"]
    end

    subgraph Host["Host console (other addon)"]
        AdminScreen["LrAdminScreen<br/>la_recaida_pos_admin"]
        AdminAccess["pos.config.lr_admin_access /<br/>_lr_admin_is_auditor"]
    end

    TabPatch --> AdminScreen
    TabPatch --> PanelRPC
    TabPatch --> ExportCSV
    TabPatch --> ExportPDF
    RailPatch --> AdminAccess
    PinJS --> PinRPC

    PanelRPC --> Scope
    ExportCSV --> Scope
    ExportPDF --> Scope
    Scope --> Bounds
    Scope --> Policy

    PanelRPC --> Event
    PanelRPC --> Report
    PanelRPC --> Order
    PanelRPC --> Line
    PanelRPC --> Drawer
    ExportCSV --> Event
    ExportPDF --> Event
    PinRPC --> Event
```

The addon manifest (`extra-addons/la_recaida_audit/__manifest__.py`) registers `pos_audit_panel.js`, its QWeb template and CSS under `point_of_sale._assets_pos`; the same file array also ships `pos_pin_failure.js`. `la_recaida_audit` depends on `point_of_sale`, `pos_hr`, `auditlog`, `la_recaida_branding`, `la_recaida_pos_ops`, `la_recaida_pos_admin`, `la_recaida_employees`, `la_recaida_kds` and `la_recaida_inventory`.

---

## Backend surface: `pos.config`

The whole POS-facing API lives on an `_inherit = "pos.config"` extension in `extra-addons/la_recaida_audit/models/pos_config.py`. Keeping it on `pos.config` (rather than a new model or a controller) means the client reaches it through the standard POS ORM service, and the *point of sale* is always the first argument.

### RPC methods

| Method | Decorator | Args | Returns |
|---|---|---|---|
| `lr_audit_panel` | `@api.model` | `config_id`, `period` (`today`/`week`/`month`) | JSON-ready dict (see below) |
| `lr_audit_export_csv` | `@api.model` | `config_id`, `period` | `{filename, mimetype, content, count}` |
| `lr_audit_export_pdf` | `@api.model` | `config_id`, `period` | `{filename, mimetype, content, count}` |
| `lr_audit_report_pin_failure` | `@api.model` | `config_id` | `bool` |

`content` in both export envelopes is Base64; the browser decodes it into a `Blob` and downloads it (see [Frontend](#frontend-console-tab-and-rail-entry)).

### Policy fields

| Field | Type | Default | Effect |
|---|---|---|---|
| `lr_audit_void_max_pct` | Float | `5.0` | Alert threshold for the void-rate report. Never blocks a charge or a void. |
| `lr_audit_comp_max_pct` | Float | `4.0` | Alert threshold for the per-employee exception report. |
| `lr_audit_review_required` | Boolean | `True` | The nightly cron creates the daily exception checklist for this POS. |
| `lr_audit_retention_years` | Integer | `MIN_RETENTION_YEARS` (5) | Minimum retention for this POS's audit events. |

Guarded by two layers:

* `@api.constrains(...) _lr_check_audit_policy` — raises `ValidationError` when retention is below the fiscal minimum or a threshold is negative.
* A database constraint on the model: `CHECK(lr_audit_retention_years >= 5)`.

`lr_audit_retention_years` is read by `lr.audit.event.create` to compute each event's `retention_until`, so the policy configured here is what actually drives retention. The four fields are also exposed in Settings via related fields on `res.config.settings` ([audit_company_configuration.md](../audit_company_configuration.md)).

---

## Scope resolution: permission, POS and period

Every read endpoint funnels through one gatekeeper, `_lr_audit_scope(config_id, period)`, so the panel and both downloads can never disagree about *what* they are allowed to show.

```mermaid
flowchart TD
    Start(["RPC call: config_id + period"]) --> Group{"user has<br/>group_lr_audit_viewer<br/>or base.group_system?"}
    Group -- no --> Deny["AccessError:<br/>Solo un encargado o el dueño<br/>puede ver la auditoría del turno"]
    Group -- yes --> Exists{"pos.config exists?"}
    Exists -- no --> Invalid["ValidationError:<br/>El punto de venta no existe"]
    Exists -- yes --> Comp{"config.company_id in env.companies?"}
    Comp -- no --> Deny2["AccessError:<br/>sin acceso a la compañía del POS"]
    Comp -- yes --> Period{"period in<br/>PERIOD_LABELS?"}
    Period -- no --> Normalize["force period = today"]
    Period -- yes --> Bounds["_lr_audit_period_bounds(period)"]
    Normalize --> Bounds
    Bounds --> Out(["return config, start, end, period"])
```

`_lr_audit_period_bounds` computes the window from `fields.Date.context_today`:

* `week` → from the current week's Monday (`today - timedelta(days=today.weekday())`),
* `month` → from the first day of the current month,
* anything else → today only.

The window is widened to `datetime.combine(start_date, time.min)` … `datetime.combine(today, time.max)` so the comparison against `occurred_at` includes the whole day.

`PERIOD_LABELS` (`today` → "Hoy", `week` → "Esta semana", `month` → "Este mes") is the single source for human labels; the panel echoes the generated `period_label` back to the client.

> **Permission split with the console.** `_lr_admin_is_auditor()` is the extension point that `la_recaida_pos_admin` leaves open (`def _lr_admin_is_auditor(self): return False`). This module overwrites it to return `user.has_group("la_recaida_audit.group_lr_audit_viewer")`, which makes the audit tab reachable for a pure auditor who is *not* a console viewer. See [Frontend](#frontend-console-tab-and-rail-entry) and [pos_admin_frontend_screens.md](../../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_frontend_screens.md).

Security groups are declared in `extra-addons/la_recaida_audit/security/la_recaida_audit_security.xml`: `group_lr_audit_viewer` is implied by `point_of_sale.group_pos_manager`, and `group_lr_audit_manager` implies the viewer group.

---

## The panel: `lr_audit_panel`

```python
data = env["pos.config"].lr_audit_panel(config_id, period)
```

The method is strictly read-only ("No escribe nada") and returns *primitives only* — numbers, strings, booleans and lists of dicts — so a broken catalog row or an unexpected event can never break the POS render.

### Response shape

```
{
  period, period_label, currency, can_view: True,
  kpis: {
    events, critical, warn, missing_approver,          # from the period's events
    voids_amount, comps_amount, tips,
    drawer_difference, sales,
    sales_per_hour, tips_per_hour, labor_hours,        # from lr.audit.report labor data
    tables, guests, avg_turn_minutes, per_guest,       # from floor data
    inventory_variance, inventory_variance_pct,        # from inventory data
    offline_late, offline_max_lag, offline_skew,       # from offline/queue data
  },
  panels: { floor: [...6], labor: [...6], inventory: [...6] },
  thresholds: { void_max_pct, comp_max_pct },
  events: [ ...60 most recent events, newest first ],
  employees: [ ...8 rows sorted by event count ],
}
```

### How each figure is computed

```mermaid
flowchart LR
    Scope["_lr_audit_scope"] --> EvSearch["lr.audit.event.search<br/>company + config + occurred_at window"]
    EvSearch --> KPIs["kpis.events / critical / warn /<br/>missing_approver"]
    EvSearch --> KindGroup["_read_group by kind_id<br/>amount:sum"]
    KindGroup --> VoidsComps["voids_amount / comps_amount<br/>classified by kind.code"]
    EvSearch --> EmpGroup["_read_group by employee_id<br/>id:count, amount:sum"]
    EmpGroup --> Top8["employees (top 8)"]
    EvSearch --> Rows["events (first 60, formatted time/kind/reason)"]

    Orders["pos.order._read_group<br/>state in paid/done/invoiced"] --> Sales["kpis.sales"]
    Tips["pos.order.line._read_group<br/>lr_is_tip = True"] --> TipSum["kpis.tips"]
    Drawers["lr.pos.cash.drawer._read_group<br/>state = closed, closed_at in window"] --> DrawerDiff["kpis.drawer_difference"]

    Scope --> Report["lr.audit.report (new, unsaved)<br/>date_from/date_to/company/config"]
    Report --> Labor["_lr_labor_data"]
    Report --> Floor["_lr_floor_data"]
    Report --> Inv["_lr_inventory_data"]
    Report --> Off["_lr_offline_data"]
    Labor --> Extras["extras + panels.labor"]
    Floor --> Extras
    Inv --> Extras
    Off --> Extras
```

Notable details:

* **Void/comp classification is data-driven.** `kind_groups` is grouped on `kind_id`; the codes are looked up from the kinds carried by the fetched events. `void`, `void_after_payment` and `line_deleted_sent` roll up into `voids_amount`; `comp` rolls up into `comps_amount`. A kind missing from the catalog therefore counts toward nothing instead of crashing the panel.
* **The exception panels are not re-implemented.** The panel instantiates the transient `lr.audit.report` with `date_from`/`date_to` derived from the same window, `company_id` and `config_id`, then calls `_lr_data()`, `_lr_labor_data()`, `_lr_floor_data()`, `_lr_inventory_data()` and `_lr_offline_data()`. That is the explicit design intent: *the console, the dashboard and the PDF must not be able to produce different numbers.* The report engine is documented in [audit_review_reporting_and_dashboard.md](../audit_review_reporting_and_dashboard.md).
* **Money is rounded with the POS currency** (`config.currency_id.round`) and formatted with `config.currency_id.symbol or "$"`.
* **Truncation is explicit.** `events` carries at most 60 rows, `employees` 8, and each panel 6, while the KPI counters (`len(events)`, counts) always reflect the whole period.
* **Times are localized** with `fields.Datetime.context_timestamp(self, event.occurred_at)` and formatted `%d/%m %H:%M` for the panel; the exports use `%Y-%m-%d %H:%M`.

---

## Exports

Both exports share the row builder `_lr_audit_export_rows(config, start, end)`, which iterates `_lr_audit_events(...)` in `occurred_at asc, id asc` order and produces one dict per event (name, localized moment, kind, severity label, employee, approver, order, reason, note, amount, currency, and a `compliant` flag rendered as `si`/`no`). Using the same row builder is what keeps CSV and PDF aligned with each other.

```mermaid
sequenceDiagram
    participant M as LrAdminScreen (POS)
    participant C as pos.config (server)
    participant E as lr.audit.event
    participant F as File bytes

    M->>C: orm.call lr_audit_export_csv [config_id, period]
    C->>C: _lr_audit_scope(config_id, period)
    C->>E: search company + config + occurred_at window
    E-->>C: events (ascending)
    C->>C: _lr_audit_export_rows -> neutralize cells
    C->>F: StringIO with #59; delimiter, utf-8-sig BOM
    C-->>M: {filename, mimetype, content: base64, count}
    M->>M: atob -> Uint8Array -> Blob -> anchor click
    M->>M: notification "Auditoria exportada (N eventos)"
```

### CSV (`lr_audit_export_csv`)

* Delimiter `;`, line terminator `\n`, encoded `utf-8-sig` (BOM so Excel opens the accents correctly).
* Four header lines (title + company, point of sale, period label, `Desde`/`Hasta` with localized timestamps), a blank line, then the column header:
  `Evento, Fecha, Tipo, Gravedad, Empleado, Autorizo, Cuenta, Motivo, Nota, Importe, Moneda, Cumple`.
* Newlines inside `reason_note` are flattened to spaces so a note cannot break the row structure.
* Amounts are formatted `:.2f`; `compliant` is `si`/`no`.
* Each text cell passes through `_lr_audit_cell`, which prefixes a single quote to any value starting with `=`, `+`, `-` or `@` — CSV/formula-injection neutralization. Operator-entered free text (reason notes, employee and order names) is the untrusted input here.
* Returns `count` = number of exported event rows, used by the client notification.

### PDF (`lr_audit_export_pdf`)

* Rendered with ReportLab into an in-memory buffer, `pagesize=landscape(A4)`, 28 pt top/bottom margins.
* Title `La Recaida Bar - Auditoria del turno`, then a line with the point of sale, period label and localized time window.
* Column table: `Hora, Tipo, Gravedad, Empleado, Autorizo, Cuenta, Motivo, Importe`, header shaded `#e59a24`, right-aligned amount column, thin grey grid.
* **Hard cap of 500 rows**; when exceeded, a trailer paragraph says so and points the reader to the CSV for the full detail. A trailer also states the total event count and that the document is read-only.

### File naming

`_lr_audit_filename(config, period, suffix)` produces `auditoria_{period}_{YYYY-MM-DD}_{config.id}.{csv|pdf}`, with the date taken from `fields.Date.context_today`. The config id is in the name, so two tills' downloads never collide.

### Export envelope contract

```json
{
  "filename": "auditoria_month_2024-06-30_7.csv",
  "mimetype": "text/csv;charset=utf-8",
  "content": "<base64>",
  "count": 143
}
```

The client-side contract is intentionally coarse: any `AccessError`/`ValidationError` from `_lr_audit_scope` surfaces as a danger notification, never as a stuck export button (the `auditExporting` flag is reset in a `finally` block).

---

## PIN failure reporting

PIN verification happens *locally in the POS*, so the server never sees a failed attempt unless the client tells it. `lr_audit_report_pin_failure(config_id)` closes that gap:

* Guard: caller must have `point_of_sale.group_pos_user` or `base.group_system`; the config must exist and belong to one of `env.companies`. Failures return `False` rather than raising — the endpoint is called fire-and-forget.
* It appends an `lr.audit.event` with kind `pin_failed`, `origin="pos"`, note `"PIN incorrecto en el POS"`, the config's company, and the current session when one is open.
* **The PIN itself is never stored**, not even hashed.

The client side (`pos_pin_failure.js`) exported `reportPinFailure(source)` reads `source.data.orm` and `source.config.id`, calls the RPC and swallows any rejection with `.catch(() => {})` — the comment in the source is explicit that a failed audit report must never break the login or a charge.

The server-side mirror of this flow lives in `hr.employee._lr_approver_from_pin` (an invalid *authorization* PIN typed by a manager while approving an operation), which logs the same `pin_failed` kind with note `"PIN de autorizacion incorrecto"`. Both entry points are covered in [pos_audit_integration_operation_events.md](pos_audit_integration_operation_events.md).

---

## Frontend: console tab and rail entry

`extra-addons/la_recaida_audit/static/src/js/pos_audit_panel.js` contains two `patch()` calls, no new screen.

### `LrAdminScreen` patch

`LrAdminScreen` is the manager console from `la_recaida_pos_admin` (tabs: resumen, salon, reportes, ajustes, impresion, sistema — see [pos_admin_frontend_screens.md](../../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_frontend_screens.md)). The patch:

1. Appends `{ key: "auditoria", label: "Auditoría" }` to `this.tabs` in `setup()` and adds the state keys `audit`, `auditLoading`, `auditError`, `auditPeriod` (default `"today"`), `auditExporting`.
2. In `_init()`, after the host has resolved `lr_admin_access`:
   * if `canAccess && !canView`, it **replaces** the tab list with the audit tab alone and sets `tab = "auditoria"` — this is the pure-auditor path (`_lr_admin_is_auditor()` true, console viewer false);
   * if the active tab is `auditoria`, it calls `loadAudit()`.
3. Re-loads on `refresh()` and on `setTab("auditoria")`.
4. Adds `loadAudit()`, `setAuditPeriod(period)`, `exportAuditCsv()`, `exportAuditPdf()`, `_exportAudit(kind)` and `auditSeverityLabel(severity)` (`critical` → "Crítico", `warn` → "Advertencia", else "Informativo").

`loadAudit()` calls `orm.call("pos.config", "lr_audit_panel", [config.id, auditPeriod])` and, on error, stores `null` plus the message in `auditError` instead of propagating — the panel's failure is contained to the panel.

`_exportAudit(kind)` calls the matching RPC with **the same period the panel is showing**, decodes Base64, and downloads through the host's `downloadBlob(...)`. A guard (`!!this.state.auditExporting`) prevents concurrent downloads.

The rendered markup is delivered by the QWeb extension template `la_recaida_audit.LrAdminScreenAudit`, which inherits `la_recaida_pos_admin.LrAdminScreen` and injects a `<section>` inside `//main[@class='lr-admin-main']` when `state.tab === 'auditoria'`. It renders: the period buttons (Hoy/Semana/Mes), CSV and PDF buttons, a loading/error region, two rows of KPI cards (events, critical, missing approver, voids with threshold, comps with threshold, tips, drawer difference, sales; then sales/hour, tips/hour, guests, average turnover, inventory variance, queue/offline), the "Últimos eventos" table with a "Sin aprobador" badge, the "Excepciones por empleado" list, and the floor/team/inventory panels. Section captions and `aria-live`/`role="alert"` attributes are part of the template.

### `LrSidebar` patch

Because a tab hidden in "Configuración" was undiscoverable, the patch also adds a rail entry:

* `setup()` grabs the `orm` service and initializes `canAudit = false`.
* `modules()` triggers a single `_checkAuditAccess()` and appends `AUDIT_ENTRY` (`key: "auditoria"`, icon `"search"`, `group: "Sistema"`) when the user is allowed.
* `_checkAuditAccess()` asks the **server** — `orm.call("pos.config", "lr_admin_access", [config.id])` — and stores `Boolean(access.can_access)`. This is deliberate: the POS bundle does not carry the full group list, so `user.hasGroup` would misreport for managers. Any exception results in "no entry" (the rail must never break the till).
* `go("auditoria")` navigates to `LrAdminScreen` with `{ tab: "auditoria" }`, and `activeModule()` reports `"auditoria"` when the router is on that tab and param.

```mermaid
sequenceDiagram
    participant U as User
    participant S as LrSidebar (patched)
    participant A as LrAdminScreen (patched)
    participant C as pos.config (server)

    U->>S: open console rail
    S->>C: lr_admin_access(config.id)
    C-->>S: {can_access, can_view, can_manage}
    S->>S: canAudit = can_access
    U->>S: click Auditoria
    S->>A: navigate LrAdminScreen {tab: auditoria}
    A->>C: lr_audit_panel(config.id, today)
    C-->>A: panel payload
    A->>A: render KPI cards + event table
```

---

## Design invariants

These are the rules the module is built around; they are worth preserving in any change.

1. **Read-only by construction.** The panel and both exports perform no writes. They call `search` and `_read_group` only. The unique write path in this slice is `lr_audit_report_pin_failure`, which appends an event (and events are immutable: `write` and `unlink` raise `AccessError` in `lr.audit.event`).
2. **Audit never blocks the till.** A missing audit kind returns an empty recordset from `_lr_log`; export and PIN-report failures are surfaced as notifications or swallowed; the rail entry disappears on error. `lr_audit_panel` returns primitives so a malformed catalog cannot raise during render.
3. **One set of numbers.** Console, dashboard and PDF all read the `lr.audit.report` primitives — no duplicated aggregation.
4. **Thresholds alert, they do not police.** `lr_audit_void_max_pct` / `lr_audit_comp_max_pct` are display-only; neither blocks a charge, a void, nor closing the session (stated in the field help texts).
5. **Company scoping is enforced server-side** in `_lr_audit_scope`, and every read is filtered by `config.company_id` as well as `config.id`.
6. **Untrusted text is neutralized** in the CSV (`_lr_audit_cell`) and flattened before writing.

---

## Related configuration and deployment

* The panel and exports depend on no extra infrastructure: `reportlab` is imported lazily inside `lr_audit_export_pdf`, mirroring the lazy import in `lr.audit.report.action_export_pdf`.
* The cron that creates the daily review checklist (driven by `lr_audit_review_required`) and the nightly email delivery are declared in `data/ir_cron_data.xml` / company settings; the container and scheduling side is described in [repository_tooling_and_config.md](../../../Engineering,_deployment,_recovery,_and_data_lifecycle/repository_tooling_and_config.md).
* End-to-end browser checks against the POS live in the Playwright suite under `qa/` (`qa/package.json`); there is no dedicated spec for the audit tab, so the panel is exercised indirectly via the screen and write specs.

---

## References

* Parent module: [pos_audit_integration.md](../pos_audit_integration.md)
* Sibling slices: [pos_audit_integration_operation_events.md](pos_audit_integration_operation_events.md) (cash drawer, operations, session reconciliation, PIN failures on the server) · [pos_audit_integration_order_and_tip_forensics.md](pos_audit_integration_order_and_tip_forensics.md) (order/line/tip forensics used here as data sources)
* Addon overview: [la_recaida_audit_addon.md](../../la_recaida_audit_addon.md)
* Event catalog and immutability/hash chain: [audit_catalog_and_events.md](../audit_catalog_and_events.md)
* `lr.audit.report`, review checklist, dashboard: [audit_review_reporting_and_dashboard.md](../audit_review_reporting_and_dashboard.md)
* Settings and company-level delivery options: [audit_company_configuration.md](../audit_company_configuration.md)
* POS asset bundle and QWeb templates: [audit_frontend_assets.md](../audit_frontend_assets.md)
* Host console (`LrAdminScreen`, `lr_admin_access`): [pos_admin_frontend_screens.md](../../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_frontend_screens.md)
* Cross-model technical audit trail (`auditlog`): [auditlog_addon.md](../../auditlog_addon.md)
