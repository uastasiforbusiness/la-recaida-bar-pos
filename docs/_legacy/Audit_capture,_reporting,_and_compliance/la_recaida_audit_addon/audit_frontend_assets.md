# Audit Frontend Assets

Frontend layer of the `la_recaida_audit` addon: the three OWL/JavaScript assets that expose audit
data to humans. They are strictly **read-only views and one fire-and-forget evidence reporter**;
none of them writes audit data on behalf of the operator except the PIN-failure signal, which the
server records as an immutable event.

The module covers:

| Asset | Bundle | Role |
| --- | --- | --- |
| `static/src/js/audit_dashboard.js` (`LrAuditDashboard`) | `web.assets_backend` | Client action `lr_audit_dashboard`: role-aware KPI dashboard for owner / manager |
| `static/src/js/pos_audit_panel.js` | `point_of_sale._assets_pos` | Patches the manager console (`LrAdminScreen`) and the POS rail (`LrSidebar`) to add the "Auditoría" tab + entry |
| `static/src/js/pos_pin_failure.js` (`reportPinFailure`) | `point_of_sale._assets_pos` | Reports failed PIN attempts typed in the POS, since the PIN is compared client-side in Odoo 20 |

Everything these files render comes from `pos.config` and `lr.audit.dashboard` RPC methods
documented in [pos_audit_integration.md](pos_audit_integration.md) and
[audit_review_reporting_and_dashboard_dashboard.md](audit_review_reporting_and_dashboard/audit_review_reporting_and_dashboard_dashboard.md).
This page only describes the client side.

---

## 1. Asset registration

All assets are declared in `extra-addons/la_recaida_audit/__manifest__.py`:

```python
"assets": {
    "web.assets_backend": [
        "la_recaida_audit/static/src/css/audit_dashboard.css",
        "la_recaida_audit/static/src/xml/audit_dashboard.xml",
        "la_recaida_audit/static/src/js/audit_dashboard.js",
    ],
    "point_of_sale._assets_pos": [
        "la_recaida_audit/static/src/css/pos_audit_panel.css",
        "la_recaida_audit/static/src/xml/pos_audit_panel.xml",
        "la_recaida_audit/static/src/js/pos_audit_panel.js",
        "la_recaida_audit/static/src/js/pos_pin_failure.js",
    ],
}
```

Two consequences worth remembering:

* The dashboard is **only** in `web.assets_backend` — it is a back-office action, never loaded in the POS.
* The audit panel and the PIN reporter are **only** in the POS bundle — the POS never pulls the
  dashboard CSS/template.

```mermaid
flowchart LR
    MF["__manifest__.py assets dict"]

    subgraph WEB["web.assets_backend"]
        CSS1["css/audit_dashboard.css"]
        XML1["xml/audit_dashboard.xml"]
        JS1["js/audit_dashboard.js"]
    end

    subgraph POSB["point_of_sale._assets_pos"]
        CSS2["css/pos_audit_panel.css"]
        XML2["xml/pos_audit_panel.xml"]
        JS2["js/pos_audit_panel.js"]
        JS3["js/pos_pin_failure.js"]
    end

    MF --> WEB
    MF --> POSB
    XML1 --> JS1
    CSS1 --> JS1
    XML2 --> JS2
    CSS2 --> JS2
```

---

## 2. Component map and dependencies

```mermaid
flowchart TB
    subgraph backend["Back-office web client"]
        ACT["ir.actions.client tag=lr_audit_dashboard"]
        COMP["LrAuditDashboard (OWL Component)"]
        TPL["template la_recaida_audit.Dashboard"]
        ACT --> COMP
        COMP --> TPL
    end

    subgraph posclient["POS client bundle"]
        ADMIN["LrAdminScreen (la_recaida_pos_admin)"]
        RAIL["LrSidebar (la_recaida_branding)"]
        PANEL["pos_audit_panel patch"]
        PIN["pos_pin_failure patch"]
        CORE["PosStore.selectCashier / PosAccessRightPlugin.checkPin"]
        PANEL -->|"patch prototype"| ADMIN
        PANEL -->|"patch prototype"| RAIL
        PIN -->|"patch prototype"| CORE
    end

    subgraph server["Server RPC surface"]
        DASHM["lr.audit.dashboard.lr_dashboard"]
        CFG["pos.config: lr_admin_access, lr_audit_panel, lr_audit_export_csv, lr_audit_export_pdf, lr_audit_report_pin_failure"]
    end

    COMP -->|"orm.call"| DASHM
    PANEL -->|"orm.call"| CFG
    PIN -->|"orm.call"| CFG
    DASHM --> REPORT["lr.audit.report data sections"]
    CFG --> REPORT
```

### Cross-module dependencies (JS imports)

| File | Imports | Depends on page |
| --- | --- | --- |
| `audit_dashboard.js` | `@odoo/owl`, `@web/core/registry`, `@web/webclient/actions/action_plugin` | Odoo core only |
| `pos_audit_panel.js` | `@web/core/utils/patch`, `LrAdminScreen` from `@la_recaida_pos_admin/js/admin_screen`, `LrSidebar` from `@la_recaida_branding/js/pos_sidebar` | [pos_admin_frontend_screens.md](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_frontend_screens.md), [la_recaida_branding_addon.md](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md) |
| `pos_pin_failure.js` | `PosAccessRightPlugin` and `PosStore` from `@point_of_sale/app/...` | Odoo `point_of_sale` |

Because `pos_audit_panel.js` patches prototypes of classes owned by other addons, the
`la_recaida_pos_admin` and `la_recaida_branding` modules must be installed (`depends` in the
manifest guarantees it). Renaming `LrAdminScreen`, `LrSidebar`, their `tabs`, `state.tab`,
`_init`, `refresh`, `setTab`, `modules`, `activeModule`, `go`, `_setModule`, `downloadBlob`,
`formatMoney` or `_errorMessage` in those addons **breaks this module at runtime**.

---

## 3. Back-office dashboard — `LrAuditDashboard`

`extra-addons/la_recaida_audit/static/src/js/audit_dashboard.js` registers an OWL component as a
client action:

```javascript
registry.category("actions").add("lr_audit_dashboard", LrAuditDashboard);
```

The tag is referenced by two client actions in `extra-addons/la_recaida_audit/views/dashboard_views.xml`:

| Action XML id | Tag | Context | Menu |
| --- | --- | --- | --- |
| `action_lr_audit_dashboard_owner` | `lr_audit_dashboard` | `{'lr_dashboard_role': 'owner'}` | "Dashboard del dueño" (`group_lr_audit_manager`, `base.group_system`) |
| `action_lr_audit_dashboard_manager` | `lr_audit_dashboard` | `{'lr_dashboard_role': 'manager'}` | "Dashboard del encargado" (`group_lr_audit_viewer`) |

### State and behaviour

* `props = useProps(standardActionServiceProps)` — it is a *client action*, so it receives the
  standard action props (`action`, `updateAction`, …).
* `this.role = this.props.action.context?.lr_dashboard_role || "manager"` — the role is only a
  **request**; the server clamps it in `lr.audit.dashboard._lr_check_role()` (a viewer asking for
  `owner` receives `manager`, an outsider raises `AccessError`). See
  [audit_review_reporting_and_dashboard_dashboard.md](audit_review_reporting_and_dashboard/audit_review_reporting_and_dashboard_dashboard.md).
* Initial period: `month` for the owner, `today` otherwise.
* `onWillStart(() => this.load())` fetches the payload once on mount.
* `setPeriod(period)` short-circuits when the period is unchanged and re-loads otherwise
  (periods offered by the template: `today`, `week`, `month`, `quarter`).
* `load()` wraps the RPC in `try/catch/finally`: the error message is rendered in an
  `alert-danger` block and `state.loading` is always cleared.
* Formatting helpers `fmt()` (2 decimals) and `pct()` (1 decimal + `%`) keep number formatting in
  the client so the server can return plain primitives.

### Render pipeline

```mermaid
sequenceDiagram
    participant U as Usuario
    participant A as Client action
    participant C as LrAuditDashboard
    participant S as lr.audit.dashboard

    U->>A: abre menú "Dashboard del dueño/encargado"
    A->>C: context.lr_dashboard_role = owner|manager
    C->>S: lr_dashboard(role, period)
    S-->>C: role, kpis, panels, top_kinds, employees, series
    C-->>U: KPI grid + barras por día + paneles Salón/Equipo/Inventario
    U->>C: clic en Hoy / Semana / Mes / Trimestre
    C->>S: lr_dashboard(role, newPeriod)
    S-->>C: payload recalculado
```

The template `la_recaida_audit.Dashboard`
(`static/src/xml/audit_dashboard.xml`) consumes, in this order:

1. Header: `role_label`, `period_label`, `date_from`, `date_to` plus the period `btn-group`.
2. Error banner (`state.error`), spinner (`state.loading`) or the data blocks.
3. KPI cards: `kpis.sales/orders/ticket`, `tips`, `voids_amount/voids_count`, `comps_amount`,
   `drawer_difference` (negative values get the `lr-negative` class), `exceptions/critical`.
4. Second KPI row: `sales_per_hour/labor_hours`, `tips_per_hour`, `guests/tables`,
   `avg_turn_minutes/per_guest`, `inventory_variance/inventory_variance_pct`,
   `offline_late/offline_max_lag/offline_skew`.
5. Panels: `series` bars ("Venta por día"), operation mini-grid
   (`waste_count`, `waste_qty`, `consume_count`, `consume_errors`, `reviews_pending`,
   `missing_approver`), `employees` exception list, and the `panels.floor` / `panels.labor` /
   `panels.inventory` tables.

Styling lives in `static/src/css/audit_dashboard.css`, scoped entirely under
`.o_lr_audit_dashboard` (`.lr-kpi`, `.lr-panel`, `.lr-bars`, `.lr-negative`, accent `#e59a24`).

---

## 4. POS audit panel — `pos_audit_panel.js`

A single file with **two** prototype patches plus an inherited XML template. It adds a read-only
"Auditoría" view inside the existing manager console, and a matching entry in the POS rail.

### 4.1 Patch of `LrAdminScreen`

`setup()` appends `{ key: "auditoria", label: "Auditoría" }` to `this.tabs` and extends the shared
`state` with:

| Field | Meaning |
| --- | --- |
| `audit` | last payload from `pos.config.lr_audit_panel` |
| `auditLoading` | RPC in flight |
| `auditError` | message shown inside the panel (never a modal, never a crash) |
| `auditPeriod` | `today` / `week` / `month` |
| `auditExporting` | `"csv"` or `"pdf"` while a download is being built |

Lifecycle hooks chain into the base class:

* `_init()` — after `super._init()`, if `state.canAccess && !state.canView` (an **auditor-only**
  user, resolved server-side through `_lr_admin_is_auditor`) the tab list collapses to the audit tab
  alone and `state.tab` is forced to `"auditoria"`, then `loadAudit()` runs. Otherwise, the panel
  only loads when the tab is already `"auditoria"`.
* `refresh()` and `setTab(tab)` — call `super` first, then `loadAudit()` when the audit tab is
  active, so the console's own refresh button also refreshes audit data.

Methods added:

| Method | RPC | Notes |
| --- | --- | --- |
| `loadAudit()` | `pos.config.lr_audit_panel(configId, auditPeriod)` | Guards on `this.orm` and `pos.config.id`; errors captured via `_errorMessage` |
| `setAuditPeriod(period)` | — | No-op when unchanged, otherwise reload |
| `exportAuditCsv()` / `exportAuditPdf()` | `pos.config.lr_audit_export_csv` / `lr_audit_export_pdf` | Delegates to `_exportAudit(kind)` |
| `_exportAudit(kind)` | see above | Re-entrancy guard on `auditExporting`; decodes the base64 payload with `atob` into a `Uint8Array`, then calls the base-class `downloadBlob(bytes, filename, mimetype)`; success/error notification through `pos.notification` |
| `auditSeverityLabel(severity)` | — | `critical` → "Crítico", `warn` → "Advertencia", anything else → "Informativo" |

```mermaid
sequenceDiagram
    participant U as Encargado
    participant R as LrSidebar
    participant A as LrAdminScreen
    participant P as Audit patch
    participant S as pos.config

    U->>R: clic en el rail
    R->>S: lr_admin_access(configId)
    S-->>R: can_access, can_view, can_manage
    R->>A: navigate LrAdminScreen tab=auditoria
    A->>P: _init() then _init of base
    P->>S: lr_audit_panel(configId, today)
    S-->>P: kpis, thresholds, events, employees, panels
    P-->>A: state.audit
    U->>P: exportAuditCsv()
    P->>S: lr_audit_export_csv(configId, auditPeriod)
    S-->>P: filename, mimetype, content (base64), count
    P->>U: descarga + notificación de eventos exportados
```

### 4.2 Patch of `LrSidebar`

The rail gets a contextual "Auditoría" entry (`icon: "search"`, `group: "Sistema"`):

* `setup()` grabs the `orm` service and adds `state.canAudit = false` plus an
  `_auditAsked` one-shot flag.
* `modules()` lazily triggers `_checkAuditAccess()` at most once, then appends the entry only when
  `state.canAudit` is true — the rail is **never** allowed to fail because of audit calls:
  `_checkAuditAccess()` swallows errors and falls back to `false`.
* `_checkAuditAccess()` asks the server (`pos.config.lr_admin_access`) instead of using
  `user.hasGroup`, because the POS session does not carry the full group set of
  `lr_is_pos_manager`. The response flag `can_access` is a **union** of console viewers and the
  auditor group (see `_lr_admin_is_auditor()` in
  [pos_audit_integration.md](pos_audit_integration.md)).
* `activeModule()` returns `"auditoria"` when the current screen is `LrAdminScreen` and the router
  params carry `tab === "auditoria"`; otherwise it defers to the base implementation.
* `go("auditoria")` stores the module in the rail state and navigates to
  `LrAdminScreen` with `{ tab: "auditoria" }`.

### 4.3 Template extension

`static/src/xml/pos_audit_panel.xml` inherits the console template in extension mode:

```xml
<t t-name="la_recaida_audit.LrAdminScreenAudit"
   t-inherit="la_recaida_pos_admin.LrAdminScreen"
   t-inherit-mode="extension">
    <xpath expr="//main[@class='lr-admin-main']" position="inside">
        <section t-if="this.state.tab === 'auditoria'" ...>
```

Sections rendered, each conditional on data availability:

1. Header with period buttons (`Hoy` / `Semana` / `Mes`) and `CSV` / `PDF` buttons disabled while
   `auditExporting` is set.
2. Status (`auditLoading`) / error (`auditError`) rows, then KPI grid (`events`, `critical` +
   `warn`, `missing_approver`, `voids_amount` with `thresholds.void_max_pct`, `comps_amount` with
   `thresholds.comp_max_pct`, `tips`, `drawer_difference`, `sales`) and a second operation row
   (`sales_per_hour/labor_hours`, `tips_per_hour`, `guests/tables`, `avg_turn_minutes/per_guest`,
   `inventory_variance/inventory_variance_pct`, `offline_late/offline_max_lag/offline_skew`).
3. "Últimos eventos" table (max 60 rows, server-capped) with per-row severity class
   `lr-audit-row-<severity>`, a "Sin aprobador" badge on `missing_approver`, and an empty-state row.
4. Optional cards: "Excepciones por empleado", "Salón" (`panels.floor`), "Equipo"
   (`panels.labor`), "Inventario" (`panels.inventory`).
5. Footer hint pointing operators to Odoo → *Auditoría La Recaída* for the full detail and the
   evidence pack.

Money formatting and error text reuse `formatMoney()` / `_errorMessage()` from `LrAdminScreen`, so
the currency symbol always matches the POS.

### 4.4 Styling and accessibility

`static/src/css/pos_audit_panel.css` only adds what the console (`lr-admin-*` classes) does not
provide, all scoped under `.pos`:

* 44 px minimum tap targets for period/export buttons (ticket 15" screen), with a visible
  `:focus-visible` outline.
* Sticky table headers, tabular figures for numeric cells, wrapping long reason text.
* Severity shown as **text plus colour** (WCAG 1.4.1) — `lr-audit-sev-critical`,
  `lr-audit-sev-warn`.
* `.lr-audit-sr` screen-reader-only captions for every table, and `role="status"` /
  `role="alert"` on the loading and error rows.

---

## 5. PIN failure reporter — `pos_pin_failure.js`

In Odoo 20 the POS compares the cashier/approval PIN **in the browser**, so the server never sees a
wrong PIN. This file closes the gap: it detects a failed comparison and reports it.

```mermaid
sequenceDiagram
    participant U as Operador
    participant S as PosStore / PosAccessRightPlugin
    participant P as reportPinFailure
    participant C as pos.config

    U->>S: teclea un PIN incorrecto
    S->>S: super.selectCashier / super.checkPin
    S-->>P: resultado falsy
    P->>C: lr_audit_report_pin_failure(configId)
    C-->>P: true o false
    Note over P: catch vacio, el fallo del reporte no se propaga
    S-->>U: login/cobro continúa sin bloquearse
```

`reportPinFailure(source)`:

* Reads `orm` from `source.data.orm` and `configId` from `source.config.id`; returns silently if
  either is missing (works both for `PosStore`, which owns `data`, and for `PosAccessRightPlugin`,
  which does not).
* Calls `pos.config.lr_audit_report_pin_failure` **fire-and-forget**:
  `orm.call(...).catch(() => {})`. The comment in the source is explicit: a failed report must never
  break the login or the payment.

Two patches:

| Target | Method | Condition |
| --- | --- | --- |
| `PosStore.prototype` | `selectCashier(pin, login, list)` | `pin` truthy **and** result falsy |
| `PosAccessRightPlugin.prototype` | `checkPin(employee, pin)` | result falsy |

The server-side handler (`pos.config.lr_audit_report_pin_failure`) requires
`point_of_sale.group_pos_user` (or `base.group_system`), validates the POS company, and logs a
`pin_failed` event with `reason_note="PIN incorrecto en el POS"` and `origin="pos"`. **No PIN and no
hash are ever sent or stored** — the client does not even pass the typed value. Behaviour is covered
by `extra-addons/la_recaida_audit/tests/test_tip_pin_hooks.py`
(`test_wrong_pin_in_the_pos_is_recorded`, `test_reporting_a_pin_failure_does_not_require_a_valid_pos`).

---

## 6. Permission resolution as seen by the client

```mermaid
flowchart TD
    START["Cliente POS pide permiso"] --> ACC["pos.config.lr_admin_access(config_id)"]
    ACC --> V{"_lr_admin_is_viewer()"}
    V -->|True| FULL["can_view=True, can_access=True"]
    V -->|False| AUD{"_lr_admin_is_auditor override de la_recaida_audit"}
    AUD -->|"group_lr_audit_viewer"| AUDONLY["can_access=True, can_view=False"]
    AUD -->|False| NONE["can_access=False"]
    FULL --> TABS["consola completa + pestaña Auditoría"]
    AUDONLY --> ONLY["solo pestaña Auditoría (rail: entrada visible)"]
    NONE --> HIDE["sin entrada en el rail"]
```

The `_lr_admin_is_auditor()` hook lives in `extra-addons/la_recaida_audit/models/pos_config.py` and
returns `True` for `la_recaida_audit.group_lr_audit_viewer`. Everything else in the permission chain
belongs to `la_recaida_pos_admin` — see
[pos_audit_integration.md](pos_audit_integration.md).

On the back-office side, the dashboard decides access **inside the RPC**, never in the browser:

```mermaid
flowchart TD
    REQ["lr_dashboard(role, period)"] --> G1{"base.group_system o<br/>group_lr_audit_manager"}
    G1 -->|True| OW["role solicitado (owner por defecto)"]
    G1 -->|False| G2{"group_lr_audit_viewer"}
    G2 -->|True| MG["manager (fuerza el rol)"]
    G2 -->|False| AE["AccessError"]
```

---

## 7. Design invariants

These are the rules a maintainer must not break when editing these files:

1. **Read-only.** No asset in this module issues a write RPC except
   `lr_audit_report_pin_failure`, which is evidence capture, not user editing of audit data.
2. **Never break the sale.** Every POS-side call is defensive: an audit RPC failure shows an inline
   message (`auditError`), a notification, or nothing at all — it never throws out of
   `selectCashier`, `checkPin`, `modules()`, `setTab()`, `refresh()` or `_init()`.
3. **Server is the authority.** The client never decides permissions; it asks
   `lr_admin_access` / lets `lr_dashboard` clamp the role.
4. **Primitive-only payloads.** Both server methods return JSON-ready primitives so a missing
   catalogue, a deleted employee or an empty period renders as an empty card instead of a crash.
5. **One source of numbers.** The client renders `lr.audit.report` sections computed server-side, so
   the POS panel, the back-office dashboard and the PDF export cannot disagree
   ([audit_review_reporting_and_dashboard_audit_report.md](audit_review_reporting_and_dashboard/audit_review_reporting_and_dashboard_audit_report.md)).

---

## 8. Tests and verification

| Test file | What it protects |
| --- | --- |
| `extra-addons/la_recaida_audit/tests/test_audit_dashboard.py` | Role clamping of `lr_dashboard`: a viewer asking for `owner` gets `manager`, an outsider raises `AccessError` — the exact contract the `LrAuditDashboard` component relies on |
| `extra-addons/la_recaida_audit/tests/test_tip_pin_hooks.py` | `pin_failed` kind is seeded; `lr_audit_report_pin_failure` records the event, never mentions "hash", and returns `False` for an invalid POS |

The frontend assets themselves are not covered by JS unit tests; the repository ships browser-level
QA suites (`qa/package.json` scripts such as `test:screens`, `test:writes`, `report`) plus the
manual checklist in `scripts/ui_check.sh` for POS visual verification. See
[Engineering,_deployment,_recovery,_and_data_lifecycle.md](../../Engineering,_deployment,_recovery,_and_data_lifecycle.md).

---

## 9. Related pages

* [la_recaida_audit_addon.md](../la_recaida_audit_addon.md) — addon overview and module map.
* [pos_audit_integration.md](pos_audit_integration.md) — `pos.config.lr_audit_panel`,
  `lr_audit_export_csv/pdf`, `lr_audit_report_pin_failure`, `_lr_admin_is_auditor`.
* [audit_review_reporting_and_dashboard_dashboard.md](audit_review_reporting_and_dashboard/audit_review_reporting_and_dashboard_dashboard.md)
  — `lr.audit.dashboard.lr_dashboard` payload and role rules.
* [audit_review_reporting_and_dashboard_audit_report.md](audit_review_reporting_and_dashboard/audit_review_reporting_and_dashboard_audit_report.md)
  — the shared data sections (`_lr_labor_data`, `_lr_floor_data`, `_lr_inventory_data`, `_lr_offline_data`).
* [audit_catalog_and_events.md](audit_catalog_and_events.md) — `lr.audit.event` / `lr.audit.kind`
  (severities rendered by `auditSeverityLabel`).
* [audit_company_configuration.md](audit_company_configuration.md) — the manifest's `assets` block
  and the configuration fields the panel displays as thresholds.
* [pos_admin_frontend_screens.md](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_frontend_screens.md)
  — `LrAdminScreen`, the host of the audit tab.
* [la_recaida_branding_addon.md](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md)
  — `LrSidebar`, the host of the rail entry.
