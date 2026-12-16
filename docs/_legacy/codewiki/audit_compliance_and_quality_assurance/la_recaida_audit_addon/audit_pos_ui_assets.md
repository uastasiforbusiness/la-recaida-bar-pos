# Audit POS UI Assets

Front-end assets of the `la_recaida_audit` add-on: the back-office audit dashboard
(`lr_audit_dashboard` client action) and the two POS surfaces — the read-only
**Auditoría** tab injected into the manager console plus its sidebar entry, and the
**wrong-PIN telemetry** patch.

This page documents *only* the JavaScript/OWL/template/CSS layer and the RPC
contract it consumes. Business logic lives elsewhere:

| Concern | Documented in |
| --- | --- |
| Audit dashboard aggregation (`lr.audit.dashboard.lr_dashboard`) | [dashboard model](audit_reporting_and_review/audit_reporting_and_review_dashboard.md) |
| POS panel payload, CSV/PDF export, PIN report (`pos.config.lr_audit_*`) | [POS operational capture / config panel](pos_audit_operational_capture/pos_audit_operational_capture_pos_config_panel.md) |
| Audit event model written by the PIN report (`lr.audit.event`) | [audit taxonomy and events](audit_taxonomy_and_events.md) |
| Groups and record rules granting access | [company audit settings](company_audit_settings.md) |
| Parent add-on overview | [la_recaida_audit add-on](../la_recaida_audit_addon.md) |

---

## 1. Purpose and scope

The add-on exposes audit information in two very different runtime contexts, and the
assets are split accordingly:

1. **Back office (`web.assets_backend`) — the dashboard.** A single OWL client action
   registered under the tag `lr_audit_dashboard`. It is role-aware (owner vs. manager),
   read-only, and rendered from primitives returned by `lr.audit.dashboard.lr_dashboard`.
2. **Point of Sale (`point_of_sale._assets_pos`) — the panel and the PIN beacon.**
   Odoo 20 POS ships a separate, smaller asset bundle; these files are loaded there
   only. Two of them are *monkey patches* (`patch()`) of components owned by other
   add-ons, one is a template extension, and one is a fire-and-forget RPC reporter.

### Design invariants (non-negotiable)

| Invariant | Where it is enforced |
| --- | --- |
| Every POS surface is **read-only** — no write RPC, no edit/delete button | `pos_audit_panel.js` only calls `lr_audit_panel`, `lr_audit_export_csv`, `lr_audit_export_pdf`, `lr_admin_access` |
| A failure in any audit UI must **never** break the sale or the login | Errors are captured into local state (`state.auditError`) or swallowed (`catch(() => {})`) |
| The **server** decides permissions — the POS does not ship full `session_info.groups` | `pos.config.lr_admin_access` + `_lr_admin_is_auditor()` (see §5) |
| The PIN is **never** stored, hashed or sent | `reportPinFailure()` sends only the `pos.config` id |
| The panel and the dashboard must show the **same numbers** | Both delegate to `lr.audit.report` helpers on the server (see the report model page) |

---

## 2. Asset registration

Declared in `extra-addons/la_recaida_audit/__manifest__.py`:

| Bundle | File | Role |
| --- | --- | --- |
| `web.assets_backend` | `static/src/css/audit_dashboard.css` | KPI cards, bar rows, semantic dots |
| `web.assets_backend` | `static/src/xml/audit_dashboard.xml` | OWL template `la_recaida_audit.Dashboard` |
| `web.assets_backend` | `static/src/js/audit_dashboard.js` | `LrAuditDashboard` client action |
| `point_of_sale._assets_pos` | `static/src/css/pos_audit_panel.css` | Audit-specific POS styles (44 px touch targets, sticky table header) |
| `point_of_sale._assets_pos` | `static/src/xml/pos_audit_panel.xml` | `t-inherit` extension of `la_recaida_pos_admin.LrAdminScreen` |
| `point_of_sale._assets_pos` | `static/src/js/pos_audit_panel.js` | Patches `LrAdminScreen` and `LrSidebar` |
| `point_of_sale._assets_pos` | `static/src/js/pos_pin_failure.js` | Patches `PosStore` and `PosAccessRightPlugin` |

> **Load-order note.** The POS assets patch components imported from
> `@la_recaida_pos_admin/js/admin_screen` and `@la_recaida_branding/js/pos_sidebar`.
> Those add-ons must be installed (they are in `depends`), otherwise the `patch()`
> calls fail at asset-bundle evaluation time, before any screen renders.

---

## 3. Architecture

```mermaid
flowchart TD
    MAN["__manifest__.py assets dict"] --> BK["web.assets_backend"]
    MAN --> POS["point_of_sale._assets_pos"]

    BK --> DJ["audit_dashboard.js"]
    BK --> DX["audit_dashboard.xml"]
    BK --> DC["audit_dashboard.css"]

    POS --> PJ["pos_audit_panel.js"]
    POS --> PX["pos_audit_panel.xml"]
    POS --> PC["pos_audit_panel.css"]
    POS --> PF["pos_pin_failure.js"]

    DJ --> ACT["client action tag lr_audit_dashboard"]
    DJ --> DASH["lr.audit.dashboard.lr_dashboard"]

    PJ --> PATCHA["patch LrAdminScreen.prototype"]
    PJ --> PATCHS["patch LrSidebar.prototype"]
    PJ --> PCONF["pos.config.lr_audit_panel / lr_audit_export_csv / lr_audit_export_pdf"]
    PJ --> PAC["pos.config.lr_admin_access"]

    PF --> PATCHST["patch PosStore.selectCashier"]
    PF --> PATCHPR["patch PosAccessRightPlugin.checkPin"]
    PF --> PPIN["pos.config.lr_audit_report_pin_failure"]

    PX --> EXT["t-inherit la_recaida_pos_admin.LrAdminScreen"]
    EXT --> PATCHA
```

### Coupling with neighbouring add-ons

```mermaid
flowchart LR
    AUI["audit_pos_ui_assets"]
    AUI -->|"patch target"| ADM["la_recaida_pos_admin: LrAdminScreen"]
    AUI -->|"patch target"| BRD["la_recaida_branding: LrSidebar"]
    AUI -->|"template inherit"| ADM
    AUI -->|"PATCHES odoo core"| CORE["point_of_sale: PosStore, PosAccessRightPlugin"]
    AUI -->|"orm.call"| MODEL["pos.config / lr.audit.dashboard"]
    ADM -->|"lr_admin_access hook _lr_admin_is_auditor"| MODEL2["la_recaida_audit/models/pos_config.py"]
```

Related pages: [POS admin frontend screens](../../pos_administration_and_configuration/la_recaida_pos_admin_addon/pos_admin_frontend_screens.md),
[branding add-on](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md),
[auditlog add-on](../auditlog_addon.md) (technical log rendered by the console's
"Sistema" tab, not by these assets).

---

## 4. Back office — `LrAuditDashboard` client action

File: `static/src/js/audit_dashboard.js`, template `la_recaida_audit.Dashboard`,
style `.o_lr_audit_dashboard`.

### 4.1 Registration and entry points

The component is registered in the `actions` category under the tag
`lr_audit_dashboard`:

```js
registry.category("actions").add("lr_audit_dashboard", LrAuditDashboard);
```

Two `ir.actions.client` records in `views/dashboard_views.xml` reuse that tag, each
injecting the role through the action context:

| Action XML id | Name | Context | Menu |
| --- | --- | --- | --- |
| `action_lr_audit_dashboard_owner` | Dashboard del dueño | `{'lr_dashboard_role': 'owner'}` | `menu_lr_audit_dashboard_owner` (groups: `group_lr_audit_manager`, `base.group_system`) |
| `action_lr_audit_dashboard_manager` | Dashboard del encargado | `{'lr_dashboard_role': 'manager'}` | `menu_lr_audit_dashboard_manager` (group: `group_lr_audit_viewer`) |

Both menus hang from `point_of_sale.menu_point_root` → `menu_lr_audit_root`
("Auditoría La Recaída"), defined in `views/menu.xml`.

### 4.2 Component lifecycle

```mermaid
sequenceDiagram
    participant U as User
    participant A as "Actions registry"
    participant C as "LrAuditDashboard"
    participant O as "orm service"
    participant M as "lr.audit.dashboard"

    U->>A: open client action tag lr_audit_dashboard
    A->>C: instantiate with standardActionServiceProps
    C->>C: role = action.context.lr_dashboard_role or manager
    C->>C: state.period = month if role is owner else today
    C->>C: onWillStart triggers load
    C->>O: call lr.audit.dashboard.lr_dashboard role, period
    O->>M: lr_dashboard role, period
    M-->>O: JSON primitives kpis, panels, top_kinds, employees, series
    O-->>C: data
    C->>C: state.data assigned, loading false
    U->>C: setPeriod week
    C->>O: call lr_dashboard role, week
```

Key details:

- **Props**: `props = useProps(standardActionServiceProps)` — the action descriptor is
  the only input, so the same component serves both menu entries.
- **Role default period**: `owner` starts on `month` (company-wide view), `manager`
  starts on `today` (its own POS day). This mirrors the server default in
  `lr.audit.dashboard.lr_dashboard()`.
- **Period switching**: `setPeriod(period)` short-circuits identical periods and
  re-issues the RPC; the four buttons (Hoy / Semana / Mes / Trimestre) are in the
  template.
- **Error handling**: any ORM exception is stored in `state.error` and rendered as an
  `alert alert-danger`; the loading spinner is always cleared in `finally`.
- **Formatting helpers**: `fmt(value)` → two decimals; `pct(value)` → one decimal plus
  `%`. Financial values arrive already rounded by the server's currency, so the client
  never re-derives money.
- **Role escalation guard**: the client only *asks* for a role; `_lr_check_role()` on
  `lr.audit.dashboard` downgrades an `owner` request from a plain viewer to `manager`
  and raises `AccessError` when the user has no audit group at all.

### 4.3 Payload the template consumes

`lr.audit.dashboard.lr_dashboard()` returns JSON-safe primitives only
(`role`, `role_label`, `period`, `period_label`, `date_from`, `date_to`, `currency`,
`kpis`, `panels`, `top_kinds`, `employees`, `series`). The template binds:

| Block | Keys used |
| --- | --- |
| KPI row 1 | `kpis.sales`, `orders`, `ticket`, `tips`, `voids_amount`, `voids_count`, `comps_amount`, `drawer_difference`, `exceptions`, `critical` |
| KPI row 2 | `kpis.sales_per_hour`, `labor_hours`, `tips_per_hour`, `guests`, `tables`, `avg_turn_minutes`, `per_guest`, `inventory_variance`, `inventory_variance_pct`, `offline_late`, `offline_max_lag`, `offline_skew` |
| "Venta por día" | `series[].label`, `.amount`, `.pct` (bar width) |
| "Operación" | `kpis.waste_count`, `waste_qty`, `consume_count`, `consume_errors`, `reviews_pending`, `missing_approver`, `employees[]` |
| "Salón" / "Personal" / "Inventario" | `panels.floor[]`, `panels.labor[]`, `panels.inventory[]` |

Negative cash differences render with the `.lr-negative` class. Severity dots use
`.lr-dot-info` / `.lr-dot-warn` / `.lr-dot-critical`.

For the meaning of every KPI, see
[the dashboard model page](audit_reporting_and_review/audit_reporting_and_review_dashboard.md);
for how the same numbers are produced for the PDF, see
[audit reports](audit_reporting_and_review/audit_reporting_and_review_reports.md).

---

## 5. POS — the Auditoría tab and sidebar entry

File: `static/src/js/pos_audit_panel.js` (two independent `patch()` calls) plus the
template extension `static/src/xml/pos_audit_panel.xml`.

### 5.1 Patch 1 — `LrAdminScreen`

| Aspect | Behaviour |
| --- | --- |
| Tabs | Appends `{ key: "auditoria", label: "Auditoría" }` to `this.tabs` after `super.setup()` |
| State added | `audit`, `auditLoading`, `auditError`, `auditPeriod` (default `today`), `auditExporting` |
| `_init()` | If the user has `canAccess` but **not** `canView`, the tab list collapses to audit only and `state.tab` is forced to `auditoria` — a pure auditor lands directly on their tab |
| Lazy loading | `loadAudit()` runs on `_init`, on `refresh`, on `setTab("auditoria")` and on `setAuditPeriod` |
| Data source | `orm.call("pos.config", "lr_audit_panel", [configId, auditPeriod])` |
| Guard | Returns immediately when `this.orm` or `this.pos.config.id` is missing |
| Failures | Caught, `state.audit` reset to `null`, message kept in `state.auditError` (uses the console's `_errorMessage()` helper) |

#### Exports

`exportAuditCsv()` / `exportAuditPdf()` both funnel into `_exportAudit(kind)`:

1. Skip if `state.auditExporting` is already set (single-flight guard, disables both
   buttons through `t-att-disabled`).
2. Call `pos.config.lr_audit_export_csv` / `lr_audit_export_pdf` with the **currently
   displayed period**, so the download always matches what the panel shows.
3. Base64-decode `result.content` into a `Uint8Array` and hand it to the console's
   existing `downloadBlob(bytes, result.filename, result.mimetype)`.
4. Notify `Auditoría exportada (N eventos).` on success, or the error message as a
   `danger` notification on failure.

```mermaid
sequenceDiagram
    participant U as Encargado
    participant S as "LrAdminScreen + patch"
    participant O as "orm service"
    participant PC as "pos.config"
    U->>S: click CSV
    S->>S: auditExporting = csv
    S->>O: call lr_audit_export_csv configId, auditPeriod
    O->>PC: _lr_audit_scope + _lr_audit_export_rows
    PC-->>O: filename, mimetype, base64 content, count
    O-->>S: result
    S->>S: atob to Uint8Array then downloadBlob
    S->>U: success notification with event count
    S->>S: auditExporting reset in finally
```

> Formula-injection safety is **server-side**: `_lr_audit_cell()` prefixes any text
> cell starting with `=`, `+`, `-` or `@` with an apostrophe, and the CSV is written
> with `;` delimiters and a UTF-8 BOM. The client just downloads bytes.

#### Severity labels

`auditSeverityLabel(severity)` maps `critical` → "Crítico", `warn` → "Advertencia",
anything else → "Informativo". The template never prints raw severity codes.

### 5.2 Patch 2 — `LrSidebar` (rail entry)

The tab alone stayed buried in "Configuración", so the rail gets its own entry
`{ key: "auditoria", icon: "search", title: "Auditoría del turno", group: "Sistema" }`.

| Method | Behaviour |
| --- | --- |
| `setup()` | Grabs the `orm` service, sets `state.canAudit = false`, `_auditAsked = false` |
| `modules()` | On the first call, kicks off `_checkAuditAccess()` (once, flagged by `_auditAsked`) and appends the entry when `state.canAudit` is true |
| `activeModule()` | Returns `auditoria` when the router is on `LrAdminScreen` **and** `currentScreenParams().tab === "auditoria"`; otherwise defers to the base rail logic |
| `go(module)` | For `auditoria`: `_setModule("auditoria")` then `navigate("LrAdminScreen", { tab: "auditoria" })` |
| `_checkAuditAccess()` | `orm.call("pos.config", "lr_admin_access", [configId])`; `canAudit = Boolean(access?.can_access)`; on any error → `false` |

```mermaid
flowchart TD
    A["Rail renders modules()"] --> B{"_auditAsked already?"}
    B -->|"no, first render"| C["_checkAuditAccess: lr_admin_access"]
    C --> D{"access.can_access?"}
    D -->|"true"| E["state.canAudit = true"]
    D -->|"false"| F["state.canAudit = false"]
    C -->|"exception"| F
    B -->|"yes"| G{"state.canAudit?"}
    E --> G
    F --> G
    G -->|"true"| H["append Auditoría entry to rail"]
    G -->|"false"| I["rail unchanged"]
```

#### Why `can_access` and not `hasGroup`

`pos.config.lr_admin_access` (`la_recaida_pos_admin`) returns
`can_access = can_view or _lr_admin_is_auditor()`. `can_view` requires the console
viewer/manager groups; `_lr_admin_is_auditor()` is an **extension point** that
`la_recaida_audit/models/pos_config.py` overrides to
`env.user.has_group("la_recaida_audit.group_lr_audit_viewer")`.

Consequently:

- A user holding only the audit viewer group (no console groups) gets
  `can_access = true`, `can_view = false` → the rail shows the entry, and `_init()`
  collapses the console to the audit tab alone.
- The POS cannot evaluate these groups client-side (the session does not carry them),
  which is why the check is an RPC and not `user.hasGroup`.

See [POS admin core models](../../pos_administration_and_configuration/la_recaida_pos_admin_addon/pos_admin_core_models.md)
for the `lr_admin_access` contract.

### 5.3 Template extension

`static/src/xml/pos_audit_panel.xml` inherits `la_recaida_pos_admin.LrAdminScreen`
with `t-inherit-mode="extension"` and inserts, inside `//main[@class='lr-admin-main']`,
a `<section t-if="this.state.tab === 'auditoria'">` containing:

- a period group (Hoy / Semana / Mes) bound to `state.auditPeriod` and
  `setAuditPeriod()`, with `aria-pressed` for assistive tech;
- CSV / PDF buttons reading `state.auditExporting` (`Generando...` while busy, disabled
  in both cases);
- a `role="status"` loading message and a `role="alert"` error message;
- KPI cards (`kpis.events`, `critical`, `warn`, `missing_approver`, `voids_amount` with
  `thresholds.void_max_pct`, and the remaining KPIs), event table and employee
  breakdown.

Because it is an *extension* of the console template, the audit section appears only
where the console already renders — the patch does not add a new screen or route.
The console's own `LrAdminScreen` template and lifecycle are documented in
[POS admin frontend screens](../../pos_administration_and_configuration/la_recaida_pos_admin_addon/pos_admin_frontend_screens.md).

### 5.4 Styles

`static/src/css/pos_audit_panel.css` deliberately adds only what the audit event
needs — card, table, pill and button come from the console's `lr-admin-*` classes.
Notable rules:

- `.lr-audit-period` / `.lr-audit-export`: `min-height: 44px; min-width: 64px` for a 15"
  touch screen (WCAG 2.5.8 asks for 24 px);
- `:focus-visible` outline for keyboard users;
- sticky `thead th` on `.lr-admin-table` so the event list stays readable while
  scrolling;
- enlarged body font for the 15" tablet.

---

## 6. POS — wrong-PIN telemetry

File: `static/src/js/pos_pin_failure.js`.

In Odoo 20 the POS PIN is compared **client-side**, so the server never observes a
failed attempt. This file closes that audit gap with two patches and one reporter.

```mermaid
sequenceDiagram
    participant C as Cashier
    participant ST as "PosStore + patch"
    participant PL as "PosAccessRightPlugin + patch"
    participant R as reportPinFailure
    participant O as "orm service"
    participant PC as "pos.config"
    participant EV as "lr.audit.event"

    C->>ST: selectCashier with a PIN
    ST-->>ST: super.selectCashier returns falsy
    ST->>R: reportPinFailure(this)
    R->>O: call lr_audit_report_pin_failure configId
    O->>PC: permission check and _lr_log pin_failed
    PC->>EV: create event with kind pin_failed
    O-->>R: resolves or rejects
    R-->>R: rejection swallowed by catch
    C->>PL: checkPin employee, pin
    PL-->>PL: super.checkPin returns falsy
    PL->>R: reportPinFailure(this)
```

Implementation notes:

- **`reportPinFailure(source)`** reads `source.data.orm` and `source.config.id`; if
  either is missing it returns silently. The call is fire-and-forget:
  `orm.call(...).catch(() => {})`. Nothing is awaited, nothing is rendered, nothing is
  blocked. Only the `pos.config` id travels — no PIN, no employee, no hash.
- **`PosStore.selectCashier(pin, login, list)`** reports only when `pin` is truthy and
  the result is falsy, so login-by-barcode/PIN-less flows are not reported.
- **`PosAccessRightPlugin.checkPin(employee, pin)`** reports on any falsy result,
  covering the plugin path used by screens that re-validate a PIN.

Server side (`pos.config.lr_audit_report_pin_failure`) the call returns `False`
without raising when the caller lacks `point_of_sale.group_pos_user` /
`base.group_system`, when the config does not exist, or when it belongs to another
company. Otherwise it writes one `lr.audit.event` with kind code `pin_failed`,
`origin="pos"` and the note `"PIN incorrecto en el POS"`, attaching the current
session when there is one. See
[POS config panel](pos_audit_operational_capture/pos_audit_operational_capture_pos_config_panel.md)
and [audit taxonomy and events](audit_taxonomy_and_events.md) for `_lr_log`.

---

## 7. End-to-end data flow

```mermaid
flowchart LR
    subgraph BO["Back office"]
        W["Dashboard action"] --> DJ["LrAuditDashboard"]
    end
    subgraph POSB["POS bundle"]
        TAB["Auditoría tab"] --> PJ1["pos_audit_panel.js"]
        RAIL["Rail entry"] --> PJ1
        LOGIN["PIN screen"] --> PF["pos_pin_failure.js"]
    end

    DJ -->|"lr_dashboard role, period"| DASH["lr.audit.dashboard"]
    PJ1 -->|"lr_audit_panel config, period"| CFG["pos.config"]
    PJ1 -->|"lr_audit_export_csv / pdf"| CFG
    PJ1 -->|"lr_admin_access"| ACC["pos.config.lr_admin_access"]
    PF -->|"lr_audit_report_pin_failure"| CFG

    DASH --> REP["lr.audit.report helpers"]
    CFG --> REP
    REP --> EVT["lr.audit.event"]
    REP --> ORD["pos.order / pos.order.line"]
    REP --> DRW["lr.pos.cash.drawer"]
    REP --> INV["lr.waste / lr.consume.event"]
    CFG --> EVT
```

Every widget on screen today is fed by one of the four RPCs in the POS bundle plus the
single `lr_dashboard` RPC in the back office. Because both consumers call the same
`lr.audit.report` helpers (`_lr_data`, `_lr_labor_data`, `_lr_floor_data`,
`_lr_inventory_data`, `_lr_offline_data`), the dashboard, the console panel and the
exported PDF/CSV cannot drift apart.

---

## 8. Extending these assets

| Goal | Place to change | Notes |
| --- | --- | --- |
| Add a new KPI to the dashboard | `lr.audit.dashboard.lr_dashboard()` **and** `audit_dashboard.xml` | Add the key server-side first; the template reads plain primitives |
| Add a period to the dashboard | `_lr_period_bounds()`, the `period_label` map, and the button group in `audit_dashboard.xml` | `LR` periods must match the label map, otherwise the label falls back to the raw key |
| Add a period to the POS panel | `PERIOD_LABELS` + `_lr_audit_period_bounds()` in `models/pos_config.py`, plus the buttons in `pos_audit_panel.xml` | The client sends the period string verbatim |
| Add a new POS audit surface | New `patch()` on the target component in `pos_audit_panel.js`; keep the read-only rule | Extend an existing template with `t-inherit-mode="extension"` rather than shipping a new screen |
| Give another group access to the POS tab | Override `_lr_admin_is_auditor()` in `models/pos_config.py` | Do **not** add client-side `user.hasGroup` checks — the POS does not carry the groups |
| Change export format | `lr_audit_export_csv` / `lr_audit_export_pdf` in `models/pos_config.py` | Keep the `{filename, mimetype, content, count}` envelope; `_exportAudit()` depends on it |

---

## 9. Verification

- **Automated (Python)**: `extra-addons/la_recaida_audit/tests/test_audit_dashboard.py`
  covers the RPC behind the dashboard (role resolution, period bounds, KPI payload);
  `tests/test_tip_pin_hooks.py` covers the PIN-failure path reported from the client.
  Related suites: `tests/test_audit_report.py`, `tests/test_audit_event.py`.
- **Manual smoke check (POS)**: open the rail as a user with
  `group_lr_audit_viewer` → the **Auditoría** entry must appear; open it → the console
  must collapse to the audit tab only; switch Hoy/Semana/Mes → the KPIs and event table
  refresh; press CSV and PDF → a file matching the displayed period downloads and the
  notification reports the event count.
- **Manual smoke check (back office)**: open "Dashboard del dueño" and "Dashboard del
  encargado" from the *Auditoría La Recaída* menu; switch all four period buttons;
  a user with no audit group must receive the `AccessError` message rendered as an
  alert.
- **Regression rule**: if you break any audit UI, the sale must still complete. Any new
  code in this module's POS assets must keep its RPC calls unawaited-and-swallowed
  (`reportPinFailure`) or state-scoped (`loadAudit`, `_exportAudit`).
- **Static UI check**: `scripts/ui_check.sh` lints the POS screen stylesheets for
  literal colours and duplicated `--lr-*` variables. Note that
  `audit_dashboard.css` (back office, `.o_lr_audit_dashboard`, accent `#e59a24`) is **not**
  in that script's `screens` array, so its literal colours are currently unchecked.

---

## 10. Quick reference

| Symbol | File | Type |
| --- | --- | --- |
| `LrAuditDashboard` | `static/src/js/audit_dashboard.js` | OWL `Component`, registered as client action `lr_audit_dashboard` |
| `la_recaida_audit.Dashboard` | `static/src/xml/audit_dashboard.xml` | OWL template |
| `reportPinFailure` | `static/src/js/pos_pin_failure.js` | fire-and-forget RPC reporter |
| `LrAdminScreen` patch | `static/src/js/pos_audit_panel.js` | adds tab, loading, exports |
| `LrSidebar` patch | `static/src/js/pos_audit_panel.js` | adds the rail entry and its access check |
| `la_recaida_audit.LrAdminScreenAudit` | `static/src/xml/pos_audit_panel.xml` | template extension of the manager console |
| `pos.config.lr_audit_panel` | `models/pos_config.py` | read-only JSON panel payload |
| `pos.config.lr_audit_export_csv` / `_pdf` | `models/pos_config.py` | base64 file envelope for the downloads |
| `pos.config.lr_audit_report_pin_failure` | `models/pos_config.py` | writes the `pin_failed` event |
| `pos.config.lr_admin_access` | `la_recaida_pos_admin/models/pos_config.py` | console/audit permission contract |
| `lr.audit.dashboard.lr_dashboard` | `models/lr_audit_dashboard.py` | back-office dashboard payload |
