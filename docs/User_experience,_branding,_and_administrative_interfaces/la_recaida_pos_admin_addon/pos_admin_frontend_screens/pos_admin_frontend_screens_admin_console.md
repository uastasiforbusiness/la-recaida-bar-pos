# Admin Console Screen (`LrAdminScreen`)

> **Path:** `extra-addons/la_recaida_pos_admin/static/src/js/admin_screen.js`
> **Parent module:** [POS Admin Frontend Screens](../pos_admin_frontend_screens.md)
> **Addon:** [la_recaida_pos_admin](../../la_recaida_pos_admin_addon.md) → [La Recaída POS Admin addon](../../la_recaida_pos_admin_addon.md)

## Introduction

`LrAdminScreen` is the **manager console of La Recaída Bar**, delivered as a single OWL page
inside the Point of Sale (`pos_pages` registry). It is the operational control room of the
restaurant: a manager can read the whole state of the POS, act on it (cash drawer, reservations,
printers, configuration, reports, KDS routing) and navigate to the other specialised La Recaída
screens **without ever leaving the POS SPA** or opening the Odoo back office.

The component deliberately holds **no business rules of its own**. Every read and every write is
a single `orm.call("pos.config", "lr_*", [...])` RPC. The server decides permissions, validates
the payload, and returns plain JSON-serialisable dictionaries. This keeps the screen thin and
makes it possible to reuse exactly the same services from tests, scripts and the tour harness.

Key design constraints visible in the code:

| Constraint | Consequence in the component |
|---|---|
| The POS client does not carry full `session_info.groups` | `user.hasGroup` was unreliable for managers, so permissions are asked to the server (`lr_admin_access`) instead of computed client-side |
| Every write must be auditable and permission-checked | No `write()` / `create()` from the browser; only `lr_admin_*`, `lr_config_*`, `lr_inventory_*`, etc. |
| The screen must not be stored on the order | `static storeOnOrder = false` |
| Deep-linkable tabs | Registered in `pos_pages` with the route `/pos/ui/{config_id}/admin/{string:tab}` |
| Copy must be operator-friendly Spanish | `TABS` labels, `stationLabel`, `sessionLabel`, `boolLabel`, `checklistLabel` |

---

## Architecture

### Component position in the SPA

```mermaid
flowchart TB
    subgraph POS["Odoo Point of Sale SPA (point_of_sale._assets_pos)"]
        FLOOR["FloorScreen"]
        ADMIN["LrAdminScreen<br/>(this module)"]
        INV["LrInventoryScreen"]
        CAT["LrCatalogScreen<br/>(branding)"]
        EMP["LrEmployeeScreen<br/>(employees)"]
        SHELL["LrSidebar / LrToolsScreen<br/>(branding shell)"]
    end

    subgraph REG["pos_pages registry"]
        ROUTE["route: /pos/ui/{config}/admin/{string:tab}"]
    end

    ROUTE --> ADMIN
    ADMIN -->|"pos.navigate"| INV
    ADMIN -->|"pos.navigate"| CAT
    ADMIN -->|"pos.navigate"| EMP
    ADMIN -->|"pos.navigate('FloorScreen')"| FLOOR
    SHELL -->|"navigate with tab prop"| ADMIN
    ADMIN -->|"window.open"| KDS["/kds?station=bar o kitchen"]

    ADMIN -->|"orm.call"| PC["pos.config<br/>lr_admin_* / lr_config_* /<br/>lr_reports_* / lr_inventory_*"]
    ADMIN -->|"orm.call"| OPS["pos.config extension<br/>(la_recaida_pos_ops:<br/>lr_checks_*, lr_reservation_*)"]

    PC --> DB[("PostgreSQL")]
    OPS --> DB
```

### Static assets and registration

The component is declared in the addon manifest under `point_of_sale._assets_pos`:

```mermaid
flowchart LR
    MANIFEST["__manifest__.py<br/>assets['point_of_sale._assets_pos']"]
    XML["static/src/xml/admin_screen.xml<br/>t-name: la_recaida_pos_admin.LrAdminScreen"]
    JS["static/src/js/admin_screen.js<br/>class LrAdminScreen"]
    CSS["static/src/css/admin_screen.css<br/>lr-admin-* classes"]
    TESTS["static/tests/tours/operational_options_tour.js<br/>web.assets_tests"]

    MANIFEST --> XML
    MANIFEST --> JS
    MANIFEST --> CSS
    MANIFEST --> TESTS
    JS -->|"static template"| XML
    XML -->|"lr-admin-screen, lr-admin-tabs, lr-admin-card"| CSS
```

### Imports and external dependencies

```mermaid
flowchart LR
    A["admin_screen.js"] --> OWL["@odoo/owl<br/>Component, proxy, t, useProps,<br/>onMounted, onWillUpdateProps"]
    A --> REG["@web/core/registry<br/>registry.category('pos_pages').add(...)"]
    A --> DLG["@web/core/confirmation_dialog<br/>ConfirmationDialog"]
    A --> HOOK["@point_of_sale/app/hooks/pos_hook<br/>usePos"]
    A --> UTILS["@la_recaida_branding/js/utils<br/>errorMessage, toInt"]
    A --> GLYPH["la_recaida_branding.LrGlyph<br/>(OWL sub-template in XML)"]
```

`@la_recaida_branding/js/utils` is the shared helper module documented in
[branding readable feedback](../../la_recaida_branding_addon/la_recaida_branding_addon_readable_feedback.md);
it provides the uniform error text extraction (`error.data.message → error.message → fallback`)
that the console re-exports as `_errorMessage`.

---

## Component anatomy

### Registration

```js
registry.category("pos_pages").add("LrAdminScreen", {
    name: "LrAdminScreen",
    component: LrAdminScreen,
    route: `/pos/ui/${odoo.pos_config_id}/admin/{string:tab}`,
    params: {},
});
```

Because the tab is a route parameter, `props.tab` is propagated on mount
(`state.tab = this.props.tab || "resumen"`) and re-synchronised in `onWillUpdateProps`.
`setTab()` both mutates local state and calls `pos.navigate("LrAdminScreen", { tab })`, so the
browser history and the sidebar shell stay consistent; the tab-specific loader is then invoked
immediately (the `_init()` path only loads the tab that is active on first paint).

### Permissions — three independent flags

The console never guesses permissions; it asks and then obeys:

```mermaid
stateDiagram-v2
    [*] --> Probe: onMounted then _init()
    Probe --> Denied: can_access false
    Probe --> SectionOnly: can_access true, can_view false
    Probe --> Viewer: can_view true, can_manage false
    Probe --> Manager: can_view true, can_manage true

    Denied --> [*]: renders the permissions message
    SectionOnly --> [*]: exits without snapshot (audit-only entry)
    Viewer --> [*]: read-only tabs, no drawer or config writes
    Manager --> [*]: full tabs including writes
```

| Flag | Server source | Used for |
|---|---|---|
| `canAccess` | `lr_admin_access().can_access` = viewer **or** auditor | Gate the whole screen (`lr-admin-denied` message) |
| `canView` | `lr_admin_access().can_view` = manager **or** `ADMIN_VIEWER_GROUP` | Gate `lr_admin_snapshot` and all reads |
| `canManage` | `lr_admin_access().can_manage` = `env.user.lr_is_pos_manager()` | Show the drawer controls, enable save buttons; the server re-checks on every write (`_lr_admin_require_manager`) |

`canManage` is refreshed from the snapshot (`state.data.can_manage`) after every load, so a role
change on the server is picked up on the next refresh without reloading the POS.

The `can_access` / `can_view` split exists so that a user entering the console **only** through
the audit section (a valid section permission) is not shown an error screen — the component just
stops loading.

### Reactive state (OWL `proxy`)

One flat `proxy` object holds everything the template renders. Grouped by purpose:

| Group | Keys | Notes |
|---|---|---|
| Navigation / shell | `tab`, `tabs` | `tabs` mirrors the module-level `TABS` constant |
| Data | `data` | Raw `lr_admin_snapshot` payload (config, today, session, counts, floors, employees, categories, printers, receipt_printers, checklist, drawer, close_checklist, system, can_manage) |
| Generic status | `loading`, `error` | For the snapshot |
| Permissions | `canAccess`, `canView`, `canManage` | See above |
| Salon | `reservations`, `reservationsLoading`, `reservationsError`, `reservationOpen`, `reservationDraft`, `reservationSaving`, `checks*` | `checks`, `checksLoading`, `checksError` are created lazily by `loadChecks()` |
| Printing | `printerOpen`, `printerDraft`, `receiptOpen`, `receiptDraft`, `categorySaving` | `categorySaving` holds the category id being updated (debounces the inline station `<select>`) |
| Reports | `reports`, `reportsPeriod`, `reportsLoading`, `reportsError`, `depositDrafts`, `depositBusy` | `depositDrafts` is a `{sessionId: text}` map, one pending deposit amount per session row |
| Settings | `config`, `configLoading`, `configError`, `configSaving` | `config.values` is mutated in place by `setConfigField` |
| System | `system`, `systemLoading`, `systemError`, `systemQuery` | `systemQuery` filters `system.audit` client-side |
| Cash drawer | `drawerEmployeeId`, `drawerCounted`, `drawerBusy`, `drawerError` | |

Every loader follows the same shape (`XLoading = true` → try `orm.call` → assign → catch into
`XError` using `_errorMessage` → `finally XLoading = false`). This uniformity is what allows
`refresh()` to re-run exactly the loaders relevant to the active tab.

---

## Tab structure and RPC map

The nine tabs are declared in the module-level `TABS` constant and each one maps to a distinct
set of server services. The template (`admin_screen.xml`) renders one `<section>` per tab, all
sharing the header (back button, title, "Actualizar") and the tab strip.

```mermaid
flowchart LR
    ROOT["LrAdminScreen"]

    ROOT --> T1["resumen<br/>Resumen"]
    ROOT --> T2["salon<br/>Salón"]
    ROOT --> T3["carta<br/>Carta"]
    ROOT --> T4["impresion<br/>Impresión"]
    ROOT --> T5["cobros<br/>Cobros"]
    ROOT --> T6["personal<br/>Personal"]
    ROOT --> T7["reportes<br/>Reportes"]
    ROOT --> T8["ajustes<br/>Ajustes"]
    ROOT --> T9["sistema<br/>Sistema"]

    T1 --> S1["lr_admin_snapshot<br/>lr_open_drawer_for_employee<br/>lr_close_drawer"]
    T2 --> S2["lr_reservations_data<br/>lr_checks_data<br/>lr_reservation_create<br/>lr_reservation_cancel<br/>lr_reservation_no_show<br/>lr_checks_combine, lr_checks_undo"]
    T3 --> S3["pos.navigate -> LrCatalogScreen"]
    T4 --> S4["lr_config_data (para la URL/valores)<br/>lr_admin_printer_save / _delete / _test<br/>lr_receipt_printer_save<br/>lr_admin_set_station"]
    T5 --> S5["(resumen + reportes: cobros del turno<br/>y depósitos)"]
    T6 --> S6["pos.navigate -> LrEmployeeScreen<br/>(datos del snapshot: employees)"]
    T7 --> S7["lr_reports_data<br/>lr_reports_csv, lr_reports_pdf<br/>lr_session_z<br/>lr_register_deposit"]
    T8 --> S8["lr_config_data<br/>lr_config_save<br/>lr_config_export, lr_config_import"]
    T9 --> S9["lr_system_data"]
```

> **Note on ownership.** `lr_checks_data`, `lr_checks_combine` and `lr_checks_undo` are *not*
> implemented in the admin addon: they live in the split-check service of
> [la_recaida_pos_ops](../../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_split_check.md),
> and `lr_reservations_*` in its
> [table service](../../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_table_service.md).
> The console only consumes them. Everything else is served by the
> [console API backend models](../pos_admin_backend_models/pos_admin_backend_models_console_api.md).

### Complete RPC inventory

| RPC on `pos.config` | Trigger in the UI | Server permission |
|---|---|---|
| `lr_admin_access` | `_init()` — always first | any internal user with access to the config |
| `lr_admin_snapshot` | `load()`, `refresh()`, after any write | `_lr_admin_require_viewer` |
| `lr_open_drawer_for_employee` | Resumen → "Abrir gaveta de empleado" | manager |
| `lr_close_drawer` | Resumen → "Contar y cerrar gaveta" | manager |
| `lr_register_deposit` | Reportes → deposit row | manager |
| `lr_reservations_data` / `lr_reservation_create` / `_cancel` / `_no_show` | Salón | manager for writes |
| `lr_checks_data` / `lr_checks_combine` / `lr_checks_undo` | Salón → cuentas abiertas | manager |
| `lr_config_data` | Ajustes / Impresión (`loadConfig()`) | `_lr_admin_require_viewer` |
| `lr_config_save` | Ajustes → "Guardar" | manager |
| `lr_config_export` / `lr_config_import` | Ajustes → exportar / importar JSON | manager |
| `lr_admin_printer_save` / `_delete` / `_test` | Impresión → impresoras KDS | manager |
| `lr_receipt_printer_save` | Impresión → impresoras de recibo | manager |
| `lr_admin_set_station` | Impresión / Carta → `kds_station` select | manager |
| `lr_reports_data` | Reportes (periodo `today`/`week`/`month`) | `_lr_admin_require_viewer` |
| `lr_reports_csv` / `lr_reports_pdf` | Reportes → exportar | `_lr_admin_require_viewer` |
| `lr_session_z` | Reportes → "Corte Z" | `_lr_admin_require_viewer` |
| `lr_system_data` | Sistema | `_lr_admin_require_viewer` |

---

## Data flows

### Initialisation and lazy per-tab loading

```mermaid
sequenceDiagram
    autonumber
    participant U as Manager
    participant C as LrAdminScreen
    participant R as pos.config (ORM)

    U->>C: open /pos/ui/{config}/admin/{tab}
    C->>C: onMounted -> _init()
    C->>R: lr_admin_access(config_id)
    R-->>C: {can_access, can_view, can_manage}
    alt can_access = false
        C-->>U: "No tienes permisos para abrir la consola"
    else can_view = false
        C-->>U: (blank body, no error)
    else can_view = true
        C->>R: lr_admin_snapshot(config_id)
        R-->>C: config, today, session, counts,<br/>floors, employees, categories,<br/>printers, checklist, drawer,<br/>close_checklist, system, can_manage
        C->>C: state.loading = false
        alt tab = salon
            C->>R: lr_reservations_data + lr_checks_data
        else tab = reportes
            C->>R: lr_reports_data(config, "today")
        else tab = ajustes | impresion
            C->>R: lr_config_data(config)
        else tab = sistema
            C->>R: lr_system_data(config)
        end
    end
```

The snapshot is the **only** heavy call on entry; the remaining tabs fetch their data on demand,
so opening the console from the POS floor stays fast. `refresh()` re-runs the snapshot **and**
the loader of the active tab, which is the same set of calls `setTab()` performs.

### Tab switch

```mermaid
sequenceDiagram
    participant U as Manager
    participant C as LrAdminScreen
    participant P as pos.router
    participant R as pos.config

    U->>C: click tab "Reportes"
    C->>C: setTab("reportes")
    C->>P: navigate("LrAdminScreen", {tab: "reportes"})
    C->>R: lr_reports_data(config_id, state.reportsPeriod)
    R-->>C: totals, payments, employees,<br/>products, hourly, kds, sessions
    C-->>U: render Reportes section
```

`setTab` returns early when the tab is unchanged, so a double click cannot trigger duplicate
RPCs; the route change also keeps the tab in the URL so a page refresh restores the same view.

### Cash drawer close (Resumen)

```mermaid
sequenceDiagram
    autonumber
    participant U as Manager
    participant C as LrAdminScreen
    participant R as pos.config
    participant D as lr.pos.cash.drawer
    participant S as pos.session

    U->>C: type counted amount, click "Contar y cerrar gaveta"
    C->>C: closeDrawer() — needs drawer.id and a numeric amount
    C->>R: lr_close_drawer(config_id, drawer_id, counted)
    R->>R: _lr_admin_require_manager()
    R->>D: drawer.with_context(lr_pos_manager_console=True).lr_close(counted)
    D-->>R: state, expected, counted, difference
    R-->>C: {id, state, expected_amount, counted_amount, difference_amount}
    C->>C: clear state.drawerCounted
    C->>R: lr_admin_snapshot(config_id)
    C-->>U: refreshed KPIs and close checklist
    Note over C,R: errors surface inside the card<br/>(state.drawerError), not as a toast
```

The drawer open path mirrors it: the employee `<select>` is only rendered when no drawer exists
and the session is `opened`; `openDrawer()` refuses to call the server without an employee id.

### Configuration save, export and import (Ajustes / Impresión)

```mermaid
sequenceDiagram
    autonumber
    participant U as Manager
    participant C as LrAdminScreen
    participant R as pos.config

    U->>C: edit fields, click "Guardar"
    C->>C: saveConfig() -> payload = {...values, checklist}
    C->>R: lr_config_save(config_id, payload)
    R->>R: _lr_admin_require_manager() + field whitelist + range checks
    R-->>C: true
    C->>R: lr_config_data(config_id)
    C->>R: lr_admin_snapshot(config_id)
    C-->>U: toast "Configuración guardada."

    U->>C: "Exportar"
    C->>R: lr_config_export(config_id)
    R-->>C: JSON string
    C->>C: Blob and anchor download la_recaida_pos_config_{id}.json

    U->>C: pick a .json file
    C->>C: FileReader.readAsText
    C->>R: lr_config_import(config_id, text)
    R-->>C: true
    C->>R: lr_config_data + lr_admin_snapshot
    C-->>U: toast "Configuración importada."
```

Three client-side details matter here:

* **Logo handling** — `setTicketLogo()` rejects non-images and files over 2 MB before reading,
  then stores the file as a `data:` URL in `config.values.custom_logo` (plus
  `custom_logo_name`). `ticketLogoUrl()` re-adds the `data:image/png;base64,` prefix when the
  stored value is raw base64, which is how the server returns it. `clearTicketLogo()` blanks both
  fields. The server re-validates the base64 and the 2 MB limit.
* **Multi-selects** — `setConfigMulti()` converts `selectedOptions` to `Number` arrays;
  `configSelected(field, id)` reads the same array, so membership tests in the template stay
  in sync.
* **Checklist flags** — `toggleChecklist(key)` flips a boolean in `config.checklist`, sent back
  inside the payload; the server persists them as `ir.config_parameter` booleans scoped by config.

### Reports, exports and the Z cut

```mermaid
flowchart TD
    P["setReportsPeriod('today' | 'week' | 'month')"] --> L["loadReports()"]
    L --> D["lr_reports_data(config_id, period)"]
    D --> V["Render: totals, payments,<br/>employees, top products,<br/>hourly, KDS metrics, sessions"]

    V --> CSV["exportReportsCsv()<br/>lr_reports_csv -> text/csv download"]
    V --> PDF["exportReportsPdf()<br/>lr_reports_pdf -> base64 -> Uint8Array<br/>-> application/pdf download"]
    V --> Z["printZ(session)<br/>lr_session_z -> HTML 80 mm<br/>-> window.open + print()"]
    V --> DEP["registerDeposit(session)<br/>lr_register_deposit -> reload reports + snapshot"]
```

`downloadBlob()` is the shared download helper for CSV/PDF/JSON exports: it builds a `Blob`,
creates an object URL, clicks a synthetic anchor, removes it and revokes the URL.

`printZ()` deserves a note: it builds an **HTML document for an 80 mm roll** entirely in the
browser (`@page { size: 80mm auto; margin: 3mm; }`), escaping every interpolated value through
`escapeHtml()` before writing it into `win.document`. It refuses to fail silently — if the popup
is blocked it raises a danger notification asking the operator to allow popups. The data itself
(orders, totals, payments, logged employees, deposit state) comes from `lr_session_z`, documented
in the
[audit report](../../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon/audit_review_reporting_and_dashboard/audit_review_reporting_and_dashboard_audit_report.md)
and [console API](../pos_admin_backend_models/pos_admin_backend_models_console_api.md) pages.

### System tab and client-side audit filtering

`lr_system_data` returns environment facts (`odoo_version`, `database`, `config_id`),
`audit_today`, `backup_last`, the last/current session, the last sale, the open terminals and the
four employee role lists. The audit rows are only returned when the user is a system
administrator; otherwise `can_view_audit` is `false` and the table stays empty.

`filteredAudit()` then filters those rows **locally** — no extra RPC per keystroke — joining
`date`, `user`, `model`, `method`, `record` and `res_id` into one haystack. This keeps the
"search inside the audit log" interaction instant while the server remains the authority for
what may be shown.

---

## Inter-screen navigation

```mermaid
flowchart LR
    ADMIN["LrAdminScreen"] -->|"back()"| FLOOR["FloorScreen"]
    ADMIN -->|"openCarta()"| CATALOG["LrCatalogScreen"]
    ADMIN -->|"openStaff()"| EMPS["LrEmployeeScreen"]
    ADMIN -->|"openInventory()"| INV["LrInventoryScreen<br/>(ver página hermana)"]
    ADMIN -->|"openKds('bar' o 'kitchen')"| KDS["/kds?station=...<br/>(nueva pestaña)"]
    SHELL["LrSidebar / LrToolsScreen"] -->|"navigate('LrAdminScreen', {tab})"| ADMIN
```

* `openInventory()` is the documented bridge to the
  [inventory screen](pos_admin_frontend_screens_inventory.md); the console exposes it as a quick
  action on the Resumen tab, and the inventory screen in turn offers `back()` to the floor.
* `openKds()` opens the kitchen display in a **new browser tab** (the KDS is a separate HTTP
  surface served by the KDS controller, see
  [Kitchen fulfillment and peripheral printing](../../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md)).
* `openCarta()` and `openStaff()` hand off to screens owned by other addons
  ([branding catalog console](../../la_recaida_branding_addon/la_recaida_branding_addon_catalog_console.md)
  and [employee POS frontend](../../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon/employee_pos_frontend.md)).

---

## Printing tab specifics

The printing tab manages **two different models**, and the component keeps them apart:

| Concept | Draft helper | RPC | Notes |
|---|---|---|---|
| KDS station printer (`kds.printer`) | `blankPrinter()` / `openPrinterNew()` / `openPrinterEdit()` | `lr_admin_printer_save`, `lr_admin_printer_delete`, `lr_admin_printer_test` | Validated server-side: name required, `station` ∈ `bar`/`kitchen`, IP must parse with `ipaddress.ip_address`, port 1–65535 |
| Receipt printer (`pos.printer`) | `blankReceiptPrinter()` / `openReceiptEdit()` | `lr_receipt_printer_save` | `openReceiptEdit` is the only entry point: the server requires the printer to already be linked to `config.receipt_printer_ids`, so the console edits existing receipt printers rather than creating new ones |
| Category → station routing (`pos.category.kds_station`) | inline `<select>` | `lr_admin_set_station` | On error `setCategoryStation()` reloads the snapshot so the select falls back to the persisted value |

`deletePrinter()` is the only destructive action in the screen and is therefore wrapped in a
`ConfirmationDialog` that names the printer and explains the consequence ("las comandas dejarán
de imprimirse en ella"). The dialog text uses the interpolated printer name — this is the only
place the component deliberately does **not** escape, because the string is written to the dialog
`body` prop, not to HTML.

---

## Error handling and feedback

Two channels are used, chosen by blast radius:

```mermaid
flowchart TD
    E["RPC throws"] --> Q{"Is it the snapshot,<br/>config, reports, system<br/>or reservations?"}
    Q -->|"yes"| INL["Inline error<br/>state.error / configError /<br/>reportsError / systemError /<br/>reservationsError"]
    Q -->|"no (drawer)"| DRAWER["state.drawerError<br/>rendered inside the close card"]
    Q -->|"no (action)"| TOAST["pos.notification.add(msg,{type:'danger'})"]

    E2["Action succeeds"] --> TOAST2["pos.notification.add(msg,{type:'success'})"]
```

* **Blocking reads** (snapshot, config, reports, system, reservations) render an inline message
  in the section body so the manager sees what failed and can press "Actualizar".
* **Drawer operations** render their error inside the close-of-shift card (`lr-close-error`),
  keeping the checklist visible.
* **Discrete actions** (printer save/delete/test, reservation create/cancel/no-show, config
  save/export/import, report exports, Z cut) use `pos.notification` toasts.
* Every message passes through `_errorMessage(error)` (from
  `@la_recaida_branding/js/utils`), which prefers the server's translated `data.message`,
  falls back to `error.message`, and finally to
  `"No se pudo cargar la consola del POS."`.
* If `pos.data.orm` is unavailable, both `_init()` and `load()` short-circuit with
  `"El servicio de datos del POS no está disponible."` — the console never throws on a missing
  ORM service.
* All buttons that mutate state are `disabled` while their `*Busy`/`*Saving` flag is set
  (`drawerBusy`, `configSaving`, `reservationSaving`, `depositBusy`, `categorySaving`,
  `state.loading`), and the corresponding handlers return early on re-entry.

---

## Data contract highlights

The template is a straight projection of the `lr_admin_snapshot` payload, so it is worth knowing
its shape:

| Key | Consumers in the component |
|---|---|
| `config` | Header title (`config.name`), `formatMoney` currency symbol (`config.currency`) |
| `today` | KPIs: `sales`, `orders`, `average_ticket`, `payments[]` |
| `session` | "Estado del turno" card: `state`, `name`, `start_at`, `orders`, `total_payments`, `cash_balance` |
| `counts` | Mini-grid: `tables`, `products`, `categories`, `employees`, `printers`, `pending_kds` |
| `floors` | Salón tab: floors with `tables[]` (`id`, `number`, `seats`) |
| `employees` | Drawer employee `<select>` |
| `categories` | Printing/Carta station `<select>` (`id`, `name`, `kds_station`), `kdsCategoryCount()` |
| `printers`, `receipt_printers` | Printing tab lists |
| `checklist` | Boolean flags (`_lr_admin_checklist`) |
| `drawer` | `false` when there is none (deliberately `False`, not `{}`, so the UI never renders `undefined`) |
| `close_checklist` | Resumen "Cierre de turno" list; each item has `key`, `label`, `severity`, `count`, `detail`, `ok`; `checklistLabel()` maps it to `OK` / `Bloquea` / `Aviso` / `Info` |
| `system` | `odoo_version`, `database`, `audit_logs`, `backup_last` |
| `can_manage` | Re-synchronises `state.canManage` |

The severity vocabulary is meaningful: `error` corresponds to the single check that actually
blocks the shift close (draft orders), while `warning` and `info` items are advisory only. The
mapping lives in `checklistLabel()`.

---

## Testing and verification

* `static/tests/tours/operational_options_tour.js` is shipped in `web.assets_tests` by the
  manifest, giving the operational-options path a tour. The Python side is covered by
  `tests/test_admin_services.py` (services behind the console),
  `tests/test_inventory_conflict.py` (the stale-count conflict surfaced to
  `LrInventoryScreen`) and `tests/test_customer_display.py`.
* End-to-end coverage of the POS screens is run with Playwright from `qa/package.json`
  (`npm run test:screens` → `specs/screens.spec.mjs`; `npm run test:inventario` for the
  inventory screen). Write-performing specs are gated behind `QA_ALLOW_WRITES=1`.
* The admin permission model and the audit-rule bootstrap are exercised through the backend
  modules described in
  [audit rule bootstrap](../pos_admin_backend_models/pos_admin_backend_models_audit_rule_bootstrap.md)
  and [session deposit controls](../pos_admin_backend_models/pos_admin_backend_models_session_deposit_controls.md).
  For a broken audit-rule link on a restored database, the recovery path is
  `scripts/fix_auditlog_rules.py` (see
  [odoo operations and data scripts](../../../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts.md)).

---

## Maintenance notes and known caveats

1. **Never move a validation into the client.** The screen only checks what is cheap
   (non-empty name, numeric amount, employee chosen). Range checks, IP parsing, base64 logo
   limits, role delegation and company scoping all live in `pos.config`. Adding a rule here
   without adding it there leaves an unguarded RPC.
2. **`refresh()` re-reads everything relevant to the tab.** Any new stateful tab must add its
   loader to `refresh()`, `setTab()` **and** `_init()`; these three lists are kept in sync
   manually.
3. **`checks`, `checksLoading` and `checksError` are created lazily** by `loadChecks()` and are
   not part of the initial `state` object. The template tolerates the missing keys, but any
   guard written against them should treat `undefined` as "not loaded".
4. **`depositDrafts` is keyed by session id** and never trimmed; the deposits are only submitted
   through `registerDeposit(session)`, which requires a parseable float.
5. **Receipt printers are edited, not created**, because `lr_receipt_printer_save` demands the
   printer to be already linked to the config (see the printing table above).
6. **Audit rows are system-administrator only.** A POS manager without `base.group_system`
   receives an empty `audit` array and `can_view_audit = false`; the tab must not imply
   otherwise.
7. **`pos.config` RPC surface is the contract.** If a method is renamed in the backend, the
   corresponding `orm.call` here breaks at runtime; the complete inventory table above is the
   checklist to update.

---

## Related documentation

* [POS Admin Frontend Screens](../pos_admin_frontend_screens.md) — parent page, shared conventions
* [Inventory Screen](pos_admin_frontend_screens_inventory.md) — sibling screen reached from Resumen
* [POS Admin Backend Models](../pos_admin_backend_models.md) — the services this screen calls
  * [Console API](../pos_admin_backend_models/pos_admin_backend_models_console_api.md)
  * [Session deposit controls](../pos_admin_backend_models/pos_admin_backend_models_session_deposit_controls.md)
  * [Audit rule bootstrap](../pos_admin_backend_models/pos_admin_backend_models_audit_rule_bootstrap.md)
* [Customer display controller](../customer_display_controller.md) — the URL edited in Ajustes
* [La Recaída POS Admin addon](../../la_recaida_pos_admin_addon.md) — manifest, hooks, assets
* [Branding readable feedback](../../la_recaida_branding_addon/la_recaida_branding_addon_readable_feedback.md) — `errorMessage`, `toInt`, notifications
* [POS navigation shell](../../la_recaida_branding_addon/la_recaida_branding_addon_pos_navigation_shell.md) — how the console is opened from the sidebar
