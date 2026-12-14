# POS Config & Audit Panel — `pos_audit_operational_capture_pos_config_panel`

This module is the **manager-facing surface** of the `la_recaida_audit` addon. It extends `pos.config`
with the *audit policy* of each point of sale (void/courtesy alert thresholds, retention years, daily
review flag) and turns that `pos.config` into the **single entry point for reading the audit trail of
one POS**: a read-only JSON panel for the POS console, a CSV export, a PDF export, and the endpoint the
POS client uses to report a failed authorization PIN.

Nothing here writes business data. Every method either reads (`lr.audit.event`, `pos.order`,
`pos.order.line`, `lr.pos.cash.drawer`) or delegates the calculation to `lr.audit.report` so that the
console, the dashboard and the PDF can never disagree on a number.

| Aspect | Value |
| --- | --- |
| Addon | `la_recaida_audit` (`extra-addons/la_recaida_audit`) |
| Files in this module | `models/pos_config.py` (backend), `static/src/js/pos_audit_panel.js`, `static/src/js/pos_pin_failure.js` (client, see [Audit POS UI Assets](../audit_pos_ui_assets.md)) |
| Model extended | `pos.config` (`_inherit`, no new table, no new model) |
| Public RPC surface | `lr_audit_panel`, `lr_audit_export_csv`, `lr_audit_export_pdf`, `lr_audit_report_pin_failure` |
| Security gate | `la_recaida_audit.group_lr_audit_viewer` or `base.group_system`; PIN report: `point_of_sale.group_pos_user` or `base.group_system` |
| Failure policy | **Fail-open for the POS**, **fail-closed for the reader** — scope errors raise, capture never blocks a sale |
| Parent page | [POS Audit Operational Capture](../pos_audit_operational_capture.md) |

---

## 1. Where this module sits

```mermaid
flowchart TB
    subgraph ui["POS client (point_of_sale._assets_pos)"]
        PANELJS["LrAdminScreen patch<br/>pos_audit_panel.js"]
        RAILJS["LrSidebar patch<br/>rail entry 'Auditoria'"]
        PINJS["reportPinFailure()<br/>pos_pin_failure.js"]
    end

    subgraph admin["la_recaida_pos_admin"]
        ADMIN["pos.config.lr_admin_access()<br/>_lr_admin_is_auditor()"]
        SCREEN["LrAdminScreen<br/>admin_screen.js"]
    end

    subgraph this["This module: pos.config (la_recaida_audit)"]
        CFG["Policy fields<br/>thresholds / retention / review"]
        SCOPE["_lr_audit_scope()"]
        PANEL["lr_audit_panel()"]
        CSV["lr_audit_export_csv()"]
        PDF["lr_audit_export_pdf()"]
        PINF["lr_audit_report_pin_failure()"]
    end

    subgraph read["Read-only sources"]
        EVT["lr.audit.event"]
        ORD["pos.order / pos.order.line"]
        DRW["lr.pos.cash.drawer"]
        RPT["lr.audit.report<br/>labor / floor / inventory / offline"]
    end

    PANELJS --> PANEL
    PANELJS --> CSV
    PANELJS --> PDF
    RAILJS -->|"lr_admin_access()"| ADMIN
    ADMIN --> CFG
    PINJS -->|"fire-and-forget"| PINF

    PANEL --> SCOPE
    CSV --> SCOPE
    PDF --> SCOPE
    SCOPE --> CFG

    PANEL --> EVT
    PANEL --> ORD
    PANEL --> DRW
    PANEL --> RPT
    CSV --> EVT
    PDF --> EVT
    PINF -->|"_lr_log('pin_failed')"| EVT
```

The module is one of three children of
[POS Audit Operational Capture](../pos_audit_operational_capture.md):

- [Operation Bridge](pos_audit_operational_capture_operation_bridge.md) — produces `lr.audit.event` rows
  from operations, drawers and PIN attempts.
- [Order & Session Signals](pos_audit_operational_capture_order_session_signals.md) — produces the
  order/session events (`tip_edited`, `drawer_difference` at session close, offline anomalies).
- **This module** — configures the policy of those events per POS and *reads* them back for humans.

---

## 2. Audit policy fields on `pos.config`

Four stored fields, all defined on `pos.config` and mirrored into the Odoo settings screen through
`res.config.settings` related fields (see [Company Audit Settings](../company_audit_settings.md)).

| Field | Type / default | Consumer | Effect |
| --- | --- | --- | --- |
| `lr_audit_void_max_pct` | `Float`, `5.0` | `lr.audit.report._lr_data()` → `void_threshold` / `over_threshold`; panel `thresholds.void_max_pct` | **Alert only.** Rows above the threshold are flagged in the employee exception report and PDF. Never blocks a payment or a void. |
| `lr_audit_comp_max_pct` | `Float`, `4.0` | `lr.audit.report._lr_data()` → `comp_threshold`; panel `thresholds.comp_max_pct` | Alert only, for courtesies. |
| `lr_audit_review_required` | `Boolean`, `True` | daily review cron | Creates the previous day's exception checklist for this POS. Closing the cash session or charging is not blocked by it. |
| `lr_audit_retention_years` | `Integer`, `MIN_RETENTION_YEARS` (5) | `lr.audit.event.create()` → `retention_until`; SQL constraint `_retention_min` | Minimum retention. The event sealer takes `max(config value, MIN_RETENTION_YEARS)`, so lowering the POS value can never shorten retention below the fiscal floor. |

### 2.1 Validation

`_lr_check_audit_policy()` (`@api.constrains` on the three numeric fields) runs on any write through the
ORM (settings screen, POS config form, data migration, `write()` from a script):

- `lr_audit_retention_years < 5` → `ValidationError` ("es el mínimo fiscal del bar").
- `lr_audit_void_max_pct < 0` or `lr_audit_comp_max_pct < 0` → `ValidationError`.

Because the constraint is Python-level only, a **database-level** guard backs it:

```python
_retention_min = models.Constraint(
    "CHECK(lr_audit_retention_years >= 5)",
    "La retención de auditoría no puede ser menor a 5 años.",
)
```

A raw SQL update or a restore without the constraint cannot slip a shorter retention under the model.

```mermaid
flowchart LR
    SET["res.config.settings<br/>related fields"] --> W["pos.config.write()"]
    GUI["POS config form"] --> W
    W --> C1{"retention < 5 ?"}
    C1 -->|yes| ERR1["ValidationError"]
    C1 -->|no| C2{"any threshold < 0 ?"}
    C2 -->|yes| ERR2["ValidationError"]
    C2 -->|no| OK["stored"]
    SQL["raw SQL / restore"] --> DB["CHECK constraint<br/>_retention_min"]
    DB -->|violation| ERR3["IntegrityError"]
```

> The threshold semantics are intentionally *soft*: see §5 of the
> [Operation Bridge](pos_audit_operational_capture_operation_bridge.md) for how compliance is judged
> (`is_compliant` / `missing_approver`) rather than blocked.

---

## 3. The single entry point: `_lr_audit_scope()`

Every public reader — panel, CSV, PDF — begins with the same `@api.model _lr_audit_scope(config_id,
period)`. Centralising it here means a new reader cannot forget a check.

```python
config, start, end, period = self._lr_audit_scope(config_id, period)
```

It returns `(config, start, end, period)` and enforces, in order:

| # | Check | Failure |
| --- | --- | --- |
| 1 | user is in `la_recaida_audit.group_lr_audit_viewer` **or** `base.group_system` | `AccessError` — "Solo un encargado o el dueño puede ver la auditoría del turno." |
| 2 | `config_id` exists | `ValidationError` — "El punto de venta no existe." |
| 3 | `config.company_id in self.env.companies` | `AccessError` — no access to the POS company |
| 4 | `period in PERIOD_LABELS` | silently coerced to `"today"` |

```mermaid
sequenceDiagram
    participant JS as POS console (panel)
    participant CFG as pos.config (this module)
    participant EVT as lr.audit.event
    participant RPT as lr.audit.report

    JS->>CFG: lr_audit_panel(config_id, period)
    CFG->>CFG: _lr_audit_scope(config_id, period)
    alt not auditor and not system
        CFG-->>JS: AccessError (rendered inside the panel)
    else allowed
        CFG->>CFG: _lr_audit_period_bounds(period)
        CFG->>EVT: search(company + config + occurred_at range)
        CFG->>EVT: _read_group by kind_id (amount:sum)
        CFG->>CFG: _read_group pos.order / pos.order.line / lr.pos.cash.drawer
        CFG->>RPT: new({date_from, date_to, company_id, config_id})
        RPT-->>CFG: _lr_labor_data / _lr_floor_data / _lr_inventory_data / _lr_offline_data
        CFG-->>JS: JSON dict of primitives
    end
```

### 3.1 Period bounds

`_lr_audit_period_bounds(period)` uses `fields.Date.context_today(self)` — the **user's** timezone — and
returns a `[start, end]` datetime pair:

| `period` | `start_date` | `end` |
| --- | --- | --- |
| `today` | today | `time.max` of today |
| `week` | Monday of the current week (`today - weekday()`) | `time.max` of today |
| `month` | first day of the current month | `time.max` of today |

Labels live in `PERIOD_LABELS` (`"Hoy"`, `"Esta semana"`, `"Este mes"`) and are returned to the client as
`period_label`, so the POS never hard-codes Spanish strings for the selector.

### 3.2 Console access: `_lr_admin_is_auditor()`

The `pos.config` console permissions live in
[La Recaida POS Admin Addon](../../../pos_administration_and_configuration/la_recaida_pos_admin_addon.md):
`lr_admin_access()` returns `can_access = can_view or _lr_admin_is_auditor()`. The base
`_lr_admin_is_auditor()` returns `False` and is documented there as an **extension point**. This module
implements it:

```python
def _lr_admin_is_auditor(self):
    """El grupo de auditoría abre la consola directo en su pestaña."""
    return self.env.user.has_group("la_recaida_audit.group_lr_audit_viewer")
```

```mermaid
flowchart TD
    U["POS user opens console"] --> A["pos.config.lr_admin_access(config_id)"]
    A --> V{"lr_is_pos_manager() or<br/>ADMIN_VIEWER_GROUP ?"}
    V -->|yes| R1["can_view = True, can_access = True"]
    V -->|no| AUD{"_lr_admin_is_auditor()<br/>(this module)"}
    AUD -->|"group_lr_audit_viewer"| R2["can_view = False, can_access = True"]
    AUD -->|no| R3["can_access = False<br/>no console, no rail entry"]
    R2 --> TAB["Console boots with the<br/>'Auditoria' tab only"]
```

The result is that a **pure auditor** (member of `group_lr_audit_viewer`, not a POS manager) lands
straight in the read-only Audit tab, while the other console tabs are never rendered — the client
permission model is described in [POS Admin Frontend Screens](../../../pos_administration_and_configuration/la_recaida_pos_admin_addon/pos_admin_frontend_screens.md).

---

## 4. `lr_audit_panel()` — the read-only console payload

Signature: `lr_audit_panel(self, config_id, period="today")` → `dict` of JSON-ready primitives.

Design rule: **a missing catalog entry or a weird event must not break the POS render.** Every value
returned is a primitive (str / int / float / bool / list of dicts); no recordset or recordset
method crosses the RPC boundary.

### 4.1 KPIs

| KPI | Source | Notes |
| --- | --- | --- |
| `events` | `len(events)` | all events of the POS in the period |
| `critical` / `warn` | filtered on `severity` | `severity` is the stored related of `kind_id.severity` |
| `missing_approver` | `events.filtered("missing_approver")` | compliance flag computed in `lr.audit.event` |
| `voids_amount` | `_read_group` sum, kinds `void`, `void_after_payment`, `line_deleted_sent` | the three "void" codes |
| `comps_amount` | `_read_group` sum, kind `comp` | |
| `tips` | `pos.order.line` with `lr_is_tip = True`, `lr_order_date` in period | rounded with `config.currency_id.round` |
| `drawer_difference` | `lr.pos.cash.drawer` closed in the period (`closed_at`), `state = "closed"` | **read from the drawers, not from the events** (see the note in the [Operation Bridge](pos_audit_operational_capture_operation_bridge.md) about the two `drawer_difference` sources) |
| `sales` | `pos.order` in state `paid` / `done` / `invoiced` | |
| `sales_per_hour`, `tips_per_hour`, `labor_hours` | `lr.audit.report._lr_labor_data()` | hours from `hr.attendance` |
| `tables`, `guests`, `avg_turn_minutes`, `per_guest` | `lr.audit.report._lr_floor_data()` | orders with a table only |
| `inventory_variance`, `inventory_variance_pct` | `lr.audit.report._lr_inventory_data()` | theoretical vs. counted adjustment |
| `offline_late`, `offline_max_lag`, `offline_skew` | `lr.audit.report._lr_offline_data()` | queue / clock evidence |

### 4.2 Payload shape

```text
{
  period, period_label, currency, can_view: true,
  kpis:      { ...14 metric keys + 12 extras },
  panels:    { floor: [...6], labor: [...6], inventory: [...6] },
  thresholds:{ void_max_pct, comp_max_pct },
  events:    [ {id, name, time, kind, severity, employee, approver,
                order, reason, amount, missing_approver} x 60 ],
  employees: [ {name, count, amount} x 8 ]
}
```

- `events` is sorted `occurred_at desc, id desc` and **capped at 60 rows**; `time` is formatted as
  `"%d/%m %H:%M"` in the user's timezone. `reason` falls back to `reason_note` when there is no typed
  reason.
- `employees` comes from `_read_group(event_domain, ["employee_id"], ["id:count", "amount:sum"])`,
  sorted by count descending and capped at 8; events without an employee appear as `"Sin empleado"`.
- `panels` are trimmed views of the report sections (6 rows each) — the full series stay in the
  dashboard and the exports.

```mermaid
flowchart LR
    S["_lr_audit_scope()"] --> Q1["lr.audit.event<br/>search + 2 _read_groups"]
    S --> Q2["pos.order _read_group<br/>amount_total:sum"]
    S --> Q3["pos.order.line _read_group<br/>lr_is_tip"]
    S --> Q4["lr.pos.cash.drawer _read_group<br/>difference_amount:sum"]
    S --> Q5["lr.audit.report (TransientModel, new)"]
    Q5 --> R1["_lr_data()"]
    Q5 --> R2["_lr_labor_data()"]
    Q5 --> R3["_lr_floor_data()"]
    Q5 --> R4["_lr_inventory_data()"]
    Q5 --> R5["_lr_offline_data()"]
    Q1 --> J["JSON dict"]
    Q2 --> J
    Q3 --> J
    Q4 --> J
    R1 --> J
    R2 --> J
    R3 --> J
    R4 --> J
    R5 --> J
    J --> T["render in POS console"]
```

> `_lr_data()` is passed as the argument to `_lr_labor_data()`: the labour section needs the
> per-employee sales/tips rows already computed by the report model, so the console and the PDF share
> exactly the same arithmetic. Full definitions of those helpers belong to
> [Audit Reporting & Review](../audit_reporting_and_review.md).

### 4.3 Why the delegation matters

`lr.audit.report` is instantiated with `new({date_from, date_to, company_id, config_id})`, i.e. **in
memory, never saved**, and scoped to the same POS and period as the panel. The console therefore shows
the same numbers as the dashboard (company-wide) and the PDF (export), only narrowed to one POS.

---

## 5. Exports: CSV and PDF

Both exports share `_lr_audit_export_rows(config, start, end)`, so the two formats cannot diverge.

### 5.1 Row projection

| Column (CSV) | Event field | Notes |
| --- | --- | --- |
| Evento | `name` | sequence number of the event |
| Fecha | `occurred_at` | `"%Y-%m-%d %H:%M"` in the user's timezone |
| Tipo | `kind_id.name` | translated kind name |
| Gravedad | `severity` label | label from `lr.audit.kind._fields["severity"].selection` |
| Empleado / Autorizó | `employee_id` / `approver_id` | empty when unset |
| Cuenta | `order_id` | |
| Motivo | `reason_id.name` | typed reason only (the PDF shows `reason_note` fallback) |
| Nota | `reason_note` | newlines collapsed to spaces |
| Importe / Moneda | `amount`, `currency_id` | |
| Cumple | `is_compliant` | `"si"` / `"no"` |

### 5.2 CSV

`lr_audit_export_csv(config_id, period)` builds a `;`-delimited file with a header block
(company, POS, period, `Desde`/`Hasta`), encoded **UTF-8 with BOM** (`utf-8-sig`) so Excel on Windows
reads the accents.

Every text cell goes through `_lr_audit_cell()`, which prefixes a `'` to any string starting with
`=`, `+`, `-` or `@` — the CSV-injection guard. The same pattern is used by the admin reports
(`pos.config._lr_csv_cell`) and the audit pack.

### 5.3 PDF

`lr_audit_export_pdf(config_id, period)` uses **ReportLab** (imported lazily inside the method, so a
missing optional dependency only breaks the export, not the module load):

- `landscape(A4)`, orange `#e59a24` header row, 8 pt font;
- columns: Hora, Tipo, Gravedad, Empleado, Autorizó, Cuenta, Motivo, Importe (currency symbol applied);
- **first 500 rows only**, with an explicit trailing paragraph
  `"Se muestran 500 de <n> eventos. Usa el CSV para el detalle completo."` — the cap is always disclosed;
- a closing line with the total event count and "Documento de solo lectura".

### 5.4 Return contract (client download)

Both exports return:

```text
{ "filename": "auditoria_<period>_<YYYY-MM-DD>_<config_id>.<suffix>",
  "mimetype": "text/csv;charset=utf-8" | "application/pdf",
  "content":  "<base64>",
  "count":    <rows> }
```

`_lr_audit_filename()` builds the name from the period, the user-local date and the `pos.config` id —
one file per POS per period, so downloads from different terminals never collide. The client decodes the
base64 into a `Blob` and downloads it (§7).

```mermaid
sequenceDiagram
    participant UI as Auditor (POS console)
    participant CFG as pos.config
    participant EVT as lr.audit.event

    UI->>CFG: lr_audit_export_csv(config_id, "week")
    CFG->>CFG: _lr_audit_scope() -- access + company + bounds
    CFG->>EVT: _lr_audit_events(config, start, end)
    EVT-->>CFG: ordered events
    CFG->>CFG: _lr_audit_export_rows() -> _lr_audit_cell() per text field
    CFG-->>UI: {filename, mimetype, content: base64, count}
    UI->>UI: atob -> Uint8Array -> downloadBlob()
    UI->>UI: notification "Auditoria exportada (N eventos)"
```

---

## 6. `lr_audit_report_pin_failure()` — the client-reported PIN event

The POS compares the authorization PIN **locally**, so the server never sees the attempt. This
`@api.model` endpoint is the only way to evidence it.

```python
@api.model
def lr_audit_report_pin_failure(self, config_id):
```

| Step | Behaviour |
| --- | --- |
| Permission | `point_of_sale.group_pos_user` **or** `base.group_system`; otherwise returns `False` (never raises) |
| Scope | config must exist and belong to `self.env.companies`; otherwise `False` |
| Event | `lr.audit.event._lr_log("pin_failed", config_id=..., session_id=current_session_id, reason_note="PIN incorrecto en el POS", origin="pos")` |
| Return | `True` when the event was requested |

Deliberate properties:

- **The PIN is not part of the payload** — no value, no hash, not even its length. The event records the
  fact, the POS, the open session and the fixed note.
- **Fail-open.** The endpoint returns `False` for any unusable input instead of raising, and the client
  (`reportPinFailure()`) fires it without awaiting the result. A rejected PIN can never break the login
  or the sale.
- It complements the server-side `pin_failed` emitted by the
  [Operation Bridge](pos_audit_operational_capture_operation_bridge.md) when an approval attempt
  resolved to no manager (that one carries the `hr.employee` actor; this one is the terminal's report and
  leaves `origin = "pos"`).

---

## 7. POS client integration

### 7.1 Console tab — `pos_audit_panel.js`

The addon patches two components of other addons (no new screen, no new route):

```mermaid
flowchart LR
    subgraph patch1["patch(LrAdminScreen.prototype)"]
        P1["setup(): push tab {key:'auditoria'}"]
        P2["_init(): auditor-only tabs + loadAudit()"]
        P3["setTab() / refresh(): reload when tab active"]
        P4["loadAudit(): orm.call pos.config.lr_audit_panel"]
        P5["setAuditPeriod(period)"]
        P6["exportAuditCsv() / exportAuditPdf()"]
        P7["auditSeverityLabel(severity)"]
    end

    subgraph patch2["patch(LrSidebar.prototype)"]
        S1["modules(): add 'Auditoria' when canAudit"]
        S2["_checkAuditAccess(): orm.call lr_admin_access"]
        S3["go('auditoria') -> navigate LrAdminScreen{tab}"]
        S4["activeModule(): reflect current tab"]
    end
```

Behavioural details worth knowing when maintaining it:

- **Auditor-only console.** In `_init()`, if `state.canAccess && !state.canView`, the tab list becomes
  `[AUDIT_TAB]` and `state.tab = "auditoria"`. That is exactly the case produced by
  `_lr_admin_is_auditor()`-driven `lr_admin_access()` (§3.2).
- **Period is client state, server truth.** `state.auditPeriod` (default `"today"`) is sent with both
  the panel call and the export calls, so a download always matches what is on screen.
- **Single-flight export.** `state.auditExporting` guards against a second click while a download is in
  flight.
- **Errors stay inside the panel.** `loadAudit()` catches into `state.auditError` and the tab renders
  the message; `_exportAudit()` surfaces failures as a `danger` notification. No error path reaches the
  payment flow.
- **The rail entry is permission-probed.** `modules()` triggers `_checkAuditAccess()` once
  (`_auditAsked`) and only adds the entry when `access.can_access` is true; a failing call sets
  `canAudit = false` (silently no entry).

### 7.2 PIN failure — `pos_pin_failure.js`

`reportPinFailure(source)` reads `source.data.orm` and `source.config.id` and calls
`pos.config.lr_audit_report_pin_failure` with `.catch(() => {})`. It is a no-op when either is missing.

---

## 8. Data-flow summary

```mermaid
flowchart TB
    subgraph capture["Capture (other modules)"]
        OPS["lr.pos.operation"] --> LOG["lr.audit.event._lr_log()"]
        DRW["lr.pos.cash.drawer"] --> LOG
        SES["pos.session.close_session_from_ui()"] --> LOG
        ORD["pos.order.write() tip_amount"] --> LOG
        OFF["_lr_audit_scan_offline()"] --> LOG
        PINF["lr_audit_report_pin_failure()<br/>(this module)"] --> LOG
    end

    LOG --> EVT["lr.audit.event<br/>immutable + hash chain"]

    subgraph policy["Policy (this module)"]
        F1["lr_audit_void_max_pct"]
        F2["lr_audit_comp_max_pct"]
        F3["lr_audit_retention_years"]
        F4["lr_audit_review_required"]
    end

    F3 -->|"retention_until"| EVT
    F1 --> RPTD["lr.audit.report._lr_data()<br/>over_threshold"]
    F2 --> RPTD
    F4 --> REV["daily review cron"]

    EVT --> PANEL2["lr_audit_panel()"]
    EVT --> EXP["lr_audit_export_csv() / _pdf()"]
    RPTD --> PANEL2
    RPTD --> REPORTPDF["lr.audit.report.action_export_pdf()"]
    PANEL2 --> CONSOLE["POS console: tab + rail"]
    EXP --> CONSOLE
```

---

## 9. Failure policy and edge cases

| Situation | Behaviour |
| --- | --- |
| Non-auditor opens the console | `lr_admin_access()` → `can_access: False`; the rail entry is not added and the tab is not reachable. Direct RPC calls still hit `_lr_audit_scope()` and raise `AccessError`. |
| `config_id` of another company | `_lr_audit_scope()` raises `AccessError`; the PIN report returns `False`. |
| Unknown `period` from the client | coerced to `"today"`, never raises. |
| `lr.audit.kind` catalog incomplete | the panel iterates event `kind_id`s defensively (`kind_codes.get(kind.id, "")`); an unmapped kind simply adds nothing to `voids_amount` / `comps_amount`. `_lr_log()` returns an empty recordset instead of failing — see [Audit Taxonomy & Events](../audit_taxonomy_and_events.md). |
| No `hr.attendance` for the period | `labor_hours`, `sales_per_hour`, `tips_per_hour` are `0.0`; the export PDF/CSV of `lr.audit.report` prints the explicit "no attendance hours" notice. |
| No table orders (counter/bar only) | `_lr_floor_data()` returns empty rows; the panel reports `tables = 0`, `guests = 0`. |
| > 60 events in the period | the panel returns the 60 newest; the exports carry the full set (PDF up to 500). |
| ReportLab missing | only `lr_audit_export_pdf()` fails; the module, the panel and the CSV keep working (the import is inside the method). |
| Long/invalid `reason_note` in export | newlines replaced by spaces; formula-leading text neutralised by `_lr_audit_cell()`. |
| PIN report fails (network, permissions) | client `.catch(() => {})`; the login/sale continues. |

---

## 10. Related documentation

- [POS Audit Operational Capture](../pos_audit_operational_capture.md) — parent module (all seven files).
- [Operation Bridge](pos_audit_operational_capture_operation_bridge.md) — how each event is produced.
- [Order & Session Signals](pos_audit_operational_capture_order_session_signals.md) — order/session events.
- [Audit Taxonomy & Events](../audit_taxonomy_and_events.md) — `lr.audit.kind` codes, severities,
  `is_compliant` / `missing_approver`, immutability and hash chain, `MIN_RETENTION_YEARS`.
- [Audit Reporting & Review](../audit_reporting_and_review.md) — `lr.audit.report` (the shared
  computation this module delegates to), `lr.audit.dashboard`, `lr.audit.pack`, `lr.audit.review`.
- [Company Audit Settings](../company_audit_settings.md) — the same policy fields in the settings form,
  plus the company-level delivery configuration.
- [Audit POS UI Assets](../audit_pos_ui_assets.md) — the client files, their OWL/asset registration and
  `point_of_sale._assets_pos` bundle.
- [La Recaida POS Admin Addon](../../../pos_administration_and_configuration/la_recaida_pos_admin_addon.md)
  and [POS Admin Frontend Screens](../../../pos_administration_and_configuration/la_recaida_pos_admin_addon/pos_admin_frontend_screens.md)
  — the console this module extends and the `_lr_admin_is_auditor()` extension point.
- [La Recaida Employees Addon](../../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md)
  — `hr.attendance`, `lr.pos.cash.drawer`, the PIN approval flow behind `pin_failed`.
- [QA and Audit](../../qa_and_audit.md) — the browser test suite that exercises the POS console.
