# POS Admin Frontend Screens

In-POS back-office surfaces of the `la_recaida_pos_admin` addon: the **manager console**
(`LrAdminScreen`) and the **inventory screen** (`LrInventoryScreen`). These two OWL components
are the only browser-side code shipped by the addon; everything they display or mutate is
resolved server-side through `pos.config` RPC methods.

| Property | Value |
| --- | --- |
| Addon | `la_recaida_pos_admin` (v20.0.1.7.0) |
| Code files | 2 JavaScript OWL components + 2 XML templates + 2 CSS sheets |
| Bundle | `point_of_sale._assets_pos` (loaded **inside the POS**, not the web backend) |
| Routes | `/pos/ui/<config_id>/admin/{string:tab}` and `/pos/ui/<config_id>/inventory` |
| Registry category | `pos_pages` |

---

## 0. Sub-module documentation

This module is made of two independent OWL screens, each documented in depth on its own page:

| Sub-module page | Component | File | Scope |
| --- | --- | --- | --- |
| [pos_admin_frontend_screens_console](pos_admin_frontend_screens/pos_admin_frontend_screens_console.md) | `LrAdminScreen` | `static/src/js/admin_screen.js` | Manager console: nine tabs, permission gate, drawer/deposit, reservations, split checks, printers, config editor + export/import, reports, Z-cut, system/audit panel |
| [pos_admin_frontend_screens_inventory](pos_admin_frontend_screens/pos_admin_frontend_screens_inventory.md) | `LrInventoryScreen` | `static/src/js/inventory_screen.js` | Inventory: stock listing and filters, min-stock, manual 86 with recipe cascade/release, waste logging, physical counts, consumption-event retry |

The present page is the **overview**: it covers how the two screens are packaged, routed and
bound to the server, and how they fit into the rest of the POS. The detailed walk-throughs of
each screen's state, template branches and RPC calls live in the two sub-module pages above.

---

## 1. Purpose

The screens give a shift manager everything needed to run the point of sale **without leaving
the POS client** and without opening the Odoo backend:

- **`LrAdminScreen`** — read/write console split in nine tabs: *Resumen, Salón, Carta,
  Impresión, Cobros, Personal, Reportes, Ajustes, Sistema*. It exposes shift KPIs, the
  end-of-shift checklist, cash-drawer open/close, bank-deposit registration, table
  reservations, split-check combine/undo, KDS/printer management, receipt-printer tuning,
  full `pos.config` editing with JSON export/import, sales reports (CSV/PDF) and the Z-cut
  printout, plus a system/audit panel. → see
  [pos_admin_frontend_screens_console](pos_admin_frontend_screens/pos_admin_frontend_screens_console.md)
- **`LrInventoryScreen`** — stock surface: on-hand quantity per location, minimum-stock
  thresholds, manual **86** (sold-out) toggling with recipe-driven cascade/release, waste
  logging, physical counts, and retry of failed stock-consumption events. → see
  [pos_admin_frontend_screens_inventory](pos_admin_frontend_screens/pos_admin_frontend_screens_inventory.md)

Both screens are **thin**. They hold no business rules: validation, company checks, group
checks and stock writes all live in `pos.config.lr_*` methods
(see [pos_admin_core_models](pos_admin_core_models.md),
[audit_rule_configuration](audit_rule_configuration.md), and the inventory/ops addons
referenced in §5).

> **Hard rule enforced in the browser:** the client never writes stock, never writes
> `pos.config` directly through the ORM data layer, and never decides permissions with
> `user.hasGroup`. Every mutation is an explicit RPC call.

---

## 2. Architecture

### 2.1 Layer position

```mermaid
flowchart TB
    subgraph Browser["POS Client (point_of_sale._assets_pos)"]
        SB["LrSidebar<br/>la_recaida_branding"]
        ADM["LrAdminScreen<br/>admin_screen.js"]
        INV["LrInventoryScreen<br/>inventory_screen.js"]
        TPL["admin_screen.xml / inventory_screen.xml"]
        CSS["admin_screen.css / inventory_screen.css"]
        UTIL["errorMessage / toInt<br/>la_recaida_branding/js/utils"]
        SB -->|"navigate LrAdminScreen tab=resumen"| ADM
        SB -->|"navigate LrInventoryScreen"| INV
        ADM --- TPL
        INV --- TPL
        ADM --- CSS
        INV --- CSS
        ADM --> UTIL
    end

    subgraph RPC["RPC layer (pos.data.orm.call)"]
        CFG["pos.config<br/>lr_admin_* / lr_inventory_* / lr_config_* / lr_reports_*"]
    end

    subgraph Backend["Server-side authority"]
        ADMIN["la_recaida_pos_admin<br/>console API + snapshot"]
        INVMOD["la_recaida_inventory<br/>86 cascade / waste / count / events"]
        OPS["la_recaida_pos_ops<br/>reservations / split checks"]
        EMP["la_recaida_employees<br/>lr.pos.cash.drawer / roles"]
        KDS["la_recaida_kds<br/>kds.printer"]
        BRAND["la_recaida_branding<br/>lr_is_pos_manager / lr_day_bounds"]
        AUD["auditlog + base.group_system"]
    end

    ADM -->|"orm.call"| CFG
    INV -->|"orm.call"| CFG
    CFG --> ADMIN
    CFG --> INVMOD
    CFG --> OPS
    CFG --> EMP
    CFG --> KDS
    ADMIN --> BRAND
    ADMIN --> AUD
    INV -.->|"stock.quant / product.template"| INVMOD
```

### 2.2 Screen registration

Both components register themselves into the POS page registry and are `storeOnOrder = false`
(they do not survive an order switch, they are standalone pages reachable from the sidebar rail).

```js
registry.category("pos_pages").add("LrAdminScreen", {
    name: "LrAdminScreen",
    component: LrAdminScreen,
    route: `/pos/ui/${odoo.pos_config_id}/admin/{string:tab}`,
    params: {},
});

registry.category("pos_pages").add("LrInventoryScreen", {
    name: "LrInventoryScreen",
    component: LrInventoryScreen,
    route: `/pos/ui/${odoo.pos_config_id}/inventory`,
    params: {},
});
```

`LrAdminScreen` accepts a `tab` route parameter (`props = useProps({ tab: t.string() })`), so
deep links such as `.../admin/reportes` land directly on a section. Navigating between tabs
calls `this.pos.navigate("LrAdminScreen", { tab })` and `onWillUpdateProps` syncs an external
props change into `state.tab`.

### 2.3 Screen graph

```mermaid
flowchart LR
    FLOOR["FloorScreen<br/>(Salón)"] --> ADMIN["LrAdminScreen"]
    FLOOR --> INV["LrInventoryScreen"]
    ADMIN -->|"back()"| FLOOR
    INV -->|"back()"| FLOOR
    ADMIN -->|"openCarta()"| CAT["LrCatalogScreen<br/>la_recaida_branding"]
    ADMIN -->|"openStaff()"| STF["LrEmployeeScreen<br/>la_recaida_employees"]
    ADMIN -->|"openInventory()"| INV
    ADMIN -->|"openKds(station)"| KDSWEB["/kds?station=bar|kitchen"]
    ADMIN -->|"openCustomerDisplay()"| CD["/lr/customer-display/<id>/<token>"]
    ADMIN -->|"printZ()"| PRINT["window.open + window.print()"]
```

`LrSidebar` (in `la_recaida_branding`) maps `LrAdminScreen` → module **configuracion** and
`LrInventoryScreen` → module **inventario**, and falls back to `LrToolsScreen` when the screen
is not registered (i.e. when the addon is not installed). See
[la_recaida_branding_addon_pos_shell](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_pos_shell.md).

---

## 3. State model and conventions

Both screens use a single `proxy(...)` **`state`** object created in `setup()` and rendered
through a static OWL template (`la_recaida_pos_admin.LrAdminScreen` /
`la_recaida_pos_admin.LrInventoryScreen`). Conventions:

| Convention | Implementation |
| --- | --- |
| Loading gate | `state.loading` → `state.error` → `state.data` (mutually exclusive branches in the template) |
| Optimistic-free writes | Every mutation awaits the RPC, then re-calls the relevant `load()` |
| Non-blocking feedback | `this.pos.notification.add(msg, { type: "success" \| "danger" })` for transient messages |
| Explicit confirmations | `this.pos.dialog.add(ConfirmationDialog, {...})` for destructive/cascading actions |
| Stock/message feedback | `showToast()` with a 3 s timer (`_toastTimer`, cleared in `onWillUnmount`) |
| Error normalisation | `errorMessage(error, fallback)` from `@la_recaida_branding/js/utils` — unwraps `error.data.message` first, then `error.message`. `LrInventoryScreen` inlines an equivalent `errorMessage()` that also unwraps `error.data.arguments[0]` |
| Integer coercion | `toInt(value, fallback)` (branding util) in the console; `parseInt(x, 10) \|\| 0` in the inventory |
| Busy guards | `configSaving`, `reservationSaving`, `drawerBusy`, `depositBusy`, `countSaving`, `wasteSaving`, `retrying`, `saving` prevent double submits |
| Template escaping | OWL `t-out` everywhere; manual `escapeHtml()` only for the generated Z-cut HTML document |

---

## 4. `LrAdminScreen` — the manager console

**File:** `extra-addons/la_recaida_pos_admin/static/src/js/admin_screen.js`

### 4.1 Permission gate

The POS client does not carry the complete `session_info.groups`, so `user.hasGroup` is
unreliable for manager detection. The screen therefore asks the server first:

```js
const access = await this.orm.call("pos.config", "lr_admin_access", [this.pos.config.id]);
// { can_access, can_view, can_manage }
```

- `can_access = false` → the template renders *"No tienes permisos para abrir la consola de
  encargado."* and no further RPC is issued.
- `can_access && !can_view` → the user arrived through an **audit-section** permission only
  (extension point `_lr_admin_is_auditor`); the snapshot is **not** loaded.
- `can_view` → `lr_admin_snapshot` is loaded, which also refreshes `can_manage`.

`can_manage` drives every write control in the template. Server-side, the same distinction is
re-checked by `_lr_admin_require_viewer()` / `_lr_admin_require_manager()`, so a tampered
client cannot escalate. Details of the group resolution live in
[pos_admin_core_models_console_api](pos_admin_core_models/pos_admin_core_models_console_api.md).

### 4.2 Lazy loading per tab

```mermaid
sequenceDiagram
    participant U as Manager
    participant S as LrAdminScreen
    participant C as pos.config (RPC)
    U->>S: open /pos/ui/{id}/admin/{tab}
    S->>C: lr_admin_access(config_id)
    C-->>S: can_access, can_view, can_manage
    S->>C: lr_admin_snapshot(config_id)
    C-->>S: config, today, session, counts, floors, employees, categories, printers, checklist, drawer, close_checklist, system
    alt tab = salon
        S->>C: lr_reservations_data(config_id)
        S->>C: lr_checks_data(config_id)
    else tab = reportes
        S->>C: lr_reports_data(config_id, period)
    else tab = ajustes or impresion
        S->>C: lr_config_data(config_id)
    else tab = sistema
        S->>C: lr_system_data(config_id)
    end
```

`setTab(tab)` and `refresh()` re-issue the same per-tab calls, so the panel always reflects
current server state (no client-side cache).

### 4.3 Tab reference

| Tab key | Label | Primary data source | Writes available |
| --- | --- | --- | --- |
| `resumen` | Resumen | `lr_admin_snapshot` (KPIs, shift state, quick links, `close_checklist`, `drawer`) | `lr_open_drawer_for_employee`, `lr_close_drawer` |
| `salon` | Salón | `lr_reservations_data`, `lr_checks_data` | `lr_reservation_create`, `lr_reservation_cancel`, `lr_reservation_no_show`, `lr_checks_combine`, `lr_checks_undo` |
| `carta` | Carta | snapshot (`categories`) | `lr_admin_set_station` (KDS station per `pos.category`) |
| `impresion` | Impresión | `lr_config_data` + snapshot (`printers`, `receipt_printers`) | `lr_admin_printer_save/delete/test`, `lr_receipt_printer_save`, `lr_config_save` |
| `cobros` | Cobros | snapshot (`today.payments`, `config.payment_methods`) | — (read, plus config edit through Ajustes) |
| `personal` | Personal | snapshot (`employees`, `counts.employees`) | navigation to `LrEmployeeScreen` |
| `reportes` | Reportes | `lr_reports_data(config_id, period)` | `lr_register_deposit`, `lr_reports_csv`, `lr_reports_pdf`, `lr_session_z` |
| `ajustes` | Ajustes | `lr_config_data` | `lr_config_save`, `lr_config_export`, `lr_config_import` |
| `sistema` | Sistema | `lr_system_data` | — (read-only diagnostics + audit table) |

### 4.4 Cash drawer and bank deposit (Resumen / Reportes)

```mermaid
stateDiagram-v2
    [*] --> SinGaveta
    SinGaveta --> Abierta: lr_open_drawer_for_employee(config_id, employee_id)
    Abierta --> PorContar: lr_close_drawer(config_id, drawer_id, counted_amount)
    PorContar --> [*]: expected / counted / difference returned
```

- `openDrawer()` requires a selected employee (`state.drawerEmployeeId`); the server resolves
  the open `pos.session` and delegates to `lr.pos.cash.drawer.lr_open_drawer`.
- `closeDrawer()` requires `state.data.drawer.id` and a parseable counted amount; delegates to
  `drawer.lr_close(counted)` with the `lr_pos_manager_console` context.
- `registerDeposit(session)` (Reportes tab) posts `lr_register_deposit(config_id, session_id,
  amount)`, which is only valid on a **closed** session and only for managers
  (`pos.session.lr_register_deposit`). The deposit fields are additionally write-protected in
  `pos.session.write` — see
  [pos_admin_core_models_session_deposit](pos_admin_core_models/pos_admin_core_models_session_deposit.md).
- The snapshot's `drawer` value is **`false`** (not `{}`) when there is no drawer, so the
  template can branch on truthiness without rendering `Gaveta: undefined`.

The end-of-shift `close_checklist` is server-computed (`_lr_close_checklist`) and rendered with
`checklistLabel()` mapping `severity` → `Bloquea` / `Aviso` / `Info` / `OK`. Only *draft orders*
are blocking; the other items are warnings/informational.

### 4.5 Reservations (Salón tab)

- `loadReservations()` → `lr_reservations_data` returns `{ tables, reservations, can_manage }`.
  `reservationForTable(tableId)` binds a table row to its active reservation.
- `openReservation(table)` seeds `reservationDraft` with `blankReservation()` (`partySize: 2`,
  `duration: 90`, `startAt` = now + 30 min formatted as a local
  `YYYY-MM-DDTHH:mm` string via `defaultReservationStart()`).
- `saveReservation()` validates the non-empty customer name client-side, then calls
  `lr_reservation_create(config_id, tableId, { partner_name, party_size, start_at, duration,
  phone, note })`. Server-side this goes through `la_recaida_pos_ops`
  (`lr.table.reservation`, slot-conflict assertion, manager check) — see
  [la_recaida_pos_ops_addon](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md).
- `cancelReservation` / `noShowReservation` call `lr_reservation_cancel` /
  `lr_reservation_no_show`.

### 4.6 Split-check combine / undo (Salón tab)

`loadChecks()` → `lr_checks_data` returns draft orders of the open session with `can_combine`
(child without payments) and `has_children` flags.

- `combineCheck(check)` → `lr_checks_combine(config_id, check.id, check.root_id)`.
- `undoCheck(check)` → `lr_checks_undo(config_id, check.root_id || check.id)`.

Both are manager-only and gated on `lr_split_enabled` server-side. The inventory module
rebalances recipe consumption after a split (`_lr_split_rebalance_consumption`) — see
[recipe_consumption_and_stock_integration](../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/recipe_consumption_and_stock_integration.md).

### 4.7 Printing (Impresión tab)

Two distinct printer families are edited with the same modal pattern (`printerDraft` /
`receiptDraft`, `*Open` flags, `set*Field`, `save*`, `close*`):

| Family | Model | RPC | Fields |
| --- | --- | --- | --- |
| Station / KDS printers | `kds.printer` | `lr_admin_printer_save`, `lr_admin_printer_delete`, `lr_admin_printer_test` | `name`, `station` (`bar`\|`kitchen`), `ip`, `port` (default 9100), `auto_print`, `active` |
| Receipt printers | `pos.printer` | `lr_receipt_printer_save` | `name`, `printer_ip`, `use_lna`, `use_cashdrawer`, `paper_size`, `timeout` |

- The KDS printer RPCs take the printer id **without** `config_id` (printers are company-wide);
  the receipt-printer RPC does take `config_id` because the printer must be in
  `config.receipt_printer_ids`.
- `deletePrinter(printer)` opens a `ConfirmationDialog` whose `confirm` callback issues
  `lr_admin_printer_delete(printer.id)`.
- `testPrinter(printerId)` → `lr_admin_printer_test`.
- `setCategoryStation(category, ev)` → `lr_admin_set_station(category.id, station)` and rolls
  back the UI by re-loading the snapshot on error.
- `kdsCategoryCount()` and `stationLabel()` support the tab's summary badges.

Validation (IP syntax, port range 1–65535, station enum, paper size against the field
selection, timeout 1000–60000) is performed **server-side**; the client only enforces the
printer name being non-empty.

### 4.8 Ajustes: config editor, export and import

`loadConfig()` → `lr_config_data` returns three blocks:

- `values` — the current scalar/m2m values of `pos.config` plus derived display fields
  (`customer_display_url`, `currency`, `company`, `journal`, …).
- `selections` — translated choices for `session_closing_mode`, `iface_tax_included`,
  `lr_theme`, `lr_floor_view`.
- `options` — available `payment_methods`, `journals`, `pricelists`, `tip_products`, `floors`,
  `employees`.
- plus `checklist` (boolean deployment checks stored in `ir.config_parameter`) and `can_edit`.

Client helpers:

| Helper | Behaviour |
| --- | --- |
| `setConfigField(field, value)` | sets `state.config.values[field]` |
| `setConfigMulti(field, ev)` | reads `ev.target.selectedOptions` into an array of numbers |
| `configSelected(field, id)` | membership test for multi-selects |
| `toggleChecklist(key)` | flips `state.config.checklist[key]` |
| `ticketLogoUrl()` | returns a usable `data:` URL whether `custom_logo` is raw base64 or already a data URL |
| `setTicketLogo(ev)` | `FileReader.readAsDataURL`; rejects non-`image/*` and files > 2 MB with a danger notification; stores both `custom_logo` and `custom_logo_name` |
| `clearTicketLogo()` | blanks both logo fields |
| `openCustomerDisplay()` | `window.open` on `values.customer_display_url` — the tokenised public URL served by [customer_display_controller](customer_display_controller.md) |

`saveConfig()` posts a single payload `{ ...values, checklist }` to `lr_config_save`, then
reloads config **and** snapshot. The server only writes fields whose value actually changed
(image fields are compared in base64 to avoid rewriting the logo on every save), and delegates
role-list edits (`manager_employee_ids`, `cashier_employee_ids`, `supervised_employee_ids`,
`restrictive_employee_ids`) to `hr.employee.lr_pos_employee_save` /
`_lr_remove_pos_roles` so `la_recaida_employees` remains the single authority.

`exportConfig()` calls `lr_config_export` (JSON produced by
`res.config.settings.lr_build_config_payload()`), and downloads it through the shared
`downloadBlob()` helper as `la_recaida_pos_config_<id>.json`. `importConfig(ev)` reads the
selected file as UTF-8 text and posts it to `lr_config_import`; the server re-validates size
(8 MB), JSON syntax, `format == "la_recaida_pos_config.v1"` and that the file's `pos.config.id`
matches the current POS before delegating to the `lr.config.import` wizard. See
[la_recaida_pos_config_addon](../la_recaida_pos_config_addon.md) for the wizard and payload
format.

### 4.9 Reportes: aggregates, CSV, PDF and Z-cut

```mermaid
sequenceDiagram
    participant S as LrAdminScreen
    participant C as pos.config
    S->>C: lr_reports_data(config_id, period)
    Note over C: period in today | week | month<br/>bounds via lr_day_bounds(user tz)
    C-->>S: totals, payments, employees, products (top 10), hourly, kds, sessions (last 10)
    S->>C: lr_reports_csv(config_id, period)
    C-->>S: ';'-delimited CSV text -> downloadBlob
    S->>C: lr_reports_pdf(config_id, period)
    C-->>S: base64 PDF (reportlab) -> atob -> Uint8Array -> downloadBlob
    S->>C: lr_session_z(config_id, session.id)
    C-->>S: session, totals, payments, currency
    Note over S: builds an 80 mm HTML doc, window.open + window.print()
```

- `setReportsPeriod(period)` short-circuits if unchanged, then reloads.
- `exportReportsCsv()` / `exportReportsPdf()` use `downloadBlob(content, filename, type)`.
- `printZ(session)` renders a self-contained HTML document (80 mm `@page`, monospace,
  `La Recaída Bar` header, totals table, payment breakdown, employees list, deposit status)
  and opens it in a popup sized `380x680`, printing after 300 ms. Every dynamic value passes
  through `escapeHtml()`. If the popup is blocked the user is told to allow pop-ups.
- The server neutralises spreadsheet formulas in CSV text cells (`_lr_csv_cell` prefixes a
  quote to cells starting with `=`, `+`, `-`, `@`).

### 4.10 Sistema tab

`loadSystem()` → `lr_system_data` returns:

- `system` — `odoo_version`, `database`, `config_id`, `audit_today`, `backup_last`.
- `session` / `last_sale` — open and most-recent shift, last paid order.
- `terminals` — one row per open session (user, employee, start, orders, payments).
- `roles` — manager / cashier / supervised / restrictive employee names.
- `audit` + `can_view_audit` — up to 100 most recent `auditlog.log` rows. This block is
  **only populated for `base.group_system` users**; a POS manager cannot see cross-company
  audit metadata (finding "M-2"). See
  [auditlog_addon_log_models](../../audit_compliance_and_quality_assurance/auditlog_addon/auditlog_addon_log_models.md).

`onSystemQuery(ev)` + `filteredAudit()` filter the returned rows client-side across
`date, user, model, method, record, res_id` (no extra RPC).

---

## 5. `LrInventoryScreen` — stock inside the POS

**File:** `extra-addons/la_recaida_pos_admin/static/src/js/inventory_screen.js`

### 5.1 Data contract

`load()` → `lr_inventory_data(config_id)`. The base implementation lives in
`la_recaida_pos_admin`; `la_recaida_inventory` **extends** it (via `super()`) with
ingredient rows, waste reasons, and pending consumption events. The payload the screen consumes:

| Key | Produced by | Contents |
| --- | --- | --- |
| `products[]` | admin + inventory | `id`, `product_id`, `name`, `quantity`, `min_stock`, `available_in_pos`, `manual_86`, `reason`, `uom`, `tracking`, `is_ingredient` |
| `quants[]` | admin + inventory | `product_id`, `location_id`, `quantity`, `reserved_quantity` |
| `locations[]` | admin | internal `stock.location` records (`name`, `complete_name`) |
| `auto_86` | admin | `pos.config.lr_auto_86` |
| `can_edit` | admin | `_lr_admin_is_manager()` |
| `checklist` / `counts` | admin + inventory | `products`, `low_stock`, `out_of_stock`, `locations`, plus `ingredients`, `events` |
| `events[]` | inventory | pending/error `lr.consume.event` rows with `kind_label`, `station`, `attempts`, `last_error`, `order` |
| `waste_reasons[]` | inventory | `lr.waste.reason` selection as `{ value, label }` |

Read access requires `point_of_sale.group_pos_user`; every write requires
`_lr_admin_require_manager()`.

### 5.2 Filtering and presentation helpers

```mermaid
flowchart LR
    ROWS["state.data.products"] --> F{"filter"}
    F -->|all| ALL["rows"]
    F -->|products| P["!is_ingredient"]
    F -->|ingredients| I["is_ingredient"]
    F -->|low| L["min_stock > 0 and quantity <= min_stock"]
    F -->|out| O["not available_in_pos and not is_ingredient"]
    ALL --> Q["query match on name, uom, reason"]
    P --> Q
    I --> Q
    L --> Q
    O --> Q
    Q --> VIEW["visibleProducts()"]
```

- `stockState(product)` → `Ingrediente` / `86` / `Bajo mínimo` / `Disponible`;
  `stockTone()` maps those to `lr-inv-pill-out` / `lr-inv-pill-low`.
- `quantityFor(product, locationId)` sums the `quants` of one product in one location, used
  both for the edit modal and by `onLocationChange()` when the manager switches location.
- `formatQty()` prints integers without decimals.
- `employeeId()` resolves the logged cashier into an `hr.employee` id (or `false`) for waste
  traceability.

### 5.3 Edit modal and 86 toggling

`openEdit(product)` seeds `state.draft` with the current quantity for the first internal
location; `save()` posts `lr_inventory_save(config_id, templateId, { location_id, quantity,
min_stock, is_86 })`.

`toggle86(product)` posts the same RPC with only `min_stock` and `is_86 =
product.available_in_pos` (i.e. it flips the flag), which the server translates to
`available_in_pos = not is_86`, `lr_86_manual = is_86`, `lr_86_reason`.

```mermaid
stateDiagram-v2
    [*] --> Disponible
    Disponible --> Och6: toggle86 / save with is_86 = true
    Och6 --> Disponible: toggle86 / save with is_86 = false
    Disponible --> Och6: cron _cron_lr_auto_86 or stock move<br/>when lr_auto_86 = true and qty <= lr_min_stock
    Och6 --> Disponible: _lr_recompute_86 when qty > lr_min_stock<br/>(only if not lr_86_manual)
```

### 5.4 Recipe-driven cascade and release (the 86 graph)

Marking an ingredient 86 never cascades silently; the screen **offers** the cascade through a
confirmation dialog.

```mermaid
sequenceDiagram
    participant M as Manager
    participant S as LrInventoryScreen
    participant C as pos.config
    M->>S: toggle 86 on ingredient
    S->>C: lr_inventory_save(config_id, templateId, { min_stock, is_86: true })
    S->>C: lr_inventory_86_impact(config_id, templateId)
    C-->>S: { products, count, pending }
    alt pending > 0
        S->>M: ConfirmationDialog "Marcar platillos relacionados"
        M-->>S: confirm
        S->>C: lr_inventory_86_cascade(config_id, templateId)
        C-->>S: { updated, names }
    end
```

- `offerCascade86()` only shows products that are currently `available_in_pos` (the ones that
  would actually be lost from the menu).
- `offerRelease86()` is the inverse: after reactivating an ingredient it calls
  `lr_inventory_86_release_impact` and confirms `lr_inventory_86_release`. The backend computes
  releasability from open `lr.inventory.86` causes, so a dish is never released while another
  ingredient is still blocked.
- `toggleAuto86()` flips `pos.config.lr_auto_86` through `lr_inventory_set_auto`; enabling it
  triggers an immediate recomputation across all templates with `lr_min_stock > 0`, and the
  periodic `ir.cron` record `cron_lr_auto_86` (every 5 minutes, `data/ir_cron.xml`) keeps it in
  sync afterwards.

The full recipe/cause model is documented in
[recipe_consumption_and_stock_integration](../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/recipe_consumption_and_stock_integration.md).

### 5.5 Waste logging

`openWaste()` seeds `wasteDraft` (`productId`, `locationId` from the first location, `qty: 0`,
first available reason). `saveWaste()` performs client-side pre-checks — product, location and
`qty > 0`; a reason; and a free-text description when the reason is `other` — then calls
`lr_waste_log(config_id, { product_id, location_id, qty, reason, reason_text, note,
employee_id })`, which creates an `lr.waste` record with `source = "manual"` and returns
`{ id, name }` so the toast can quote the record name. Model and validations live in
[inventory_control_and_availability](../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/inventory_control_and_availability.md).

### 5.6 Physical count workflow

```mermaid
flowchart TB
    A["openCount(locationId)"] -->|"lr_count_open"| B["state.count = { id, location_id, lines[] }"]
    B --> C["onCountedInput(line, ev)<br/>line.touched = non-empty input"]
    C --> D["saveCount(silent)"]
    D -->|"lr_count_save(config_id, count.id, touched lines)"| E["count refreshed, untouched inputs preserved"]
    E --> F["applyCount()"]
    F --> G{"touched lines?"}
    G -->|no| T1["toast: captura al menos una cantidad"]
    G -->|yes| H["saveCount(true) then lr_count_apply"]
    H --> I["close modal + load() + toast 'Conteo aplicado'"]
```

- Only **touched** lines are sent; the component re-attaches local `countedInput` / `touched`
  values to the server response so the manager can keep typing after a partial save.
- `onCountLocationChange(ev)` refuses to switch location while there are unsaved touched lines
  and shows *"Guarda el conteo actual antes de cambiar de ubicación."*
- `applyCount()` saves silently first, so the applied count always matches what is on screen.

### 5.7 Retrying failed consumption events

`pendingEvents()` returns `state.data.events`. `retryEvent(event)` →
`lr_event_retry(config_id, event.id)` and reports `applied` vs. error. `retryAll()` iterates
sequentially (one RPC per event, no `Promise.all`, to avoid concurrent stock writes) and
summarises *"N eventos aplicados, M siguen en error."*

The card is rendered only when `can_edit` and there are pending events, and explains that
payment/KDS were **not** blocked — the stock discount is simply re-attemptable.

---

## 6. RPC contract summary

Every call is `this.pos.data.orm.call("pos.config", "<method>", [args...])`.

| Method | Implemented in | Guard | Purpose |
| --- | --- | --- | --- |
| `lr_admin_access` | `la_recaida_pos_admin` | none (resolves) | `{ can_access, can_view, can_manage }` |
| `lr_admin_snapshot` | `la_recaida_pos_admin` | viewer | Console read model |
| `lr_open_drawer_for_employee` | `la_recaida_pos_admin` | manager | Open cash drawer |
| `lr_close_drawer` | `la_recaida_pos_admin` | manager | Count and close drawer |
| `lr_register_deposit` | `la_recaida_pos_admin` | manager | Register bank deposit on a closed session |
| `lr_admin_printer_save` / `_delete` / `_test` | `la_recaida_pos_admin` | manager | `kds.printer` CRUD + test print |
| `lr_receipt_printer_save` | `la_recaida_pos_admin` | manager | `pos.printer` tuning |
| `lr_admin_set_station` | `la_recaida_pos_admin` | manager | `pos.category.kds_station` |
| `lr_config_data` / `lr_config_save` | `la_recaida_pos_admin` | viewer / manager | Full `pos.config` editor |
| `lr_config_export` / `lr_config_import` | `la_recaida_pos_admin` | manager | JSON backup / restore |
| `lr_reports_data` | `la_recaida_pos_admin` | viewer | Sales aggregates |
| `lr_reports_csv` / `lr_reports_pdf` | `la_recaida_pos_admin` | viewer | Report exports |
| `lr_session_z` | `la_recaida_pos_admin` | viewer | Z-cut data |
| `lr_system_data` | `la_recaida_pos_admin` | viewer (+`base.group_system` for audit rows) | Diagnostics |
| `lr_inventory_data` | `la_recaida_pos_admin` + `la_recaida_inventory` | pos user | Inventory read model |
| `lr_inventory_save` | `la_recaida_pos_admin` + `la_recaida_inventory` | manager | Quantity / min stock / 86 |
| `lr_inventory_set_auto` | `la_recaida_pos_admin` | manager | Auto-86 toggle |
| `lr_inventory_86_impact` / `_cascade` | `la_recaida_inventory` | manager | Ingredient → dish cascade |
| `lr_inventory_86_release_impact` / `_release` | `la_recaida_inventory` | manager | Dish reactivation |
| `lr_waste_log` | `la_recaida_inventory` | manager | Create `lr.waste` |
| `lr_count_open` / `lr_count_save` / `lr_count_apply` | `la_recaida_inventory` | manager | `lr.inventory.count` workflow |
| `lr_event_retry` | `la_recaida_inventory` | manager | Re-apply `lr.consume.event` |
| `lr_reservations_data` / `lr_reservation_create` / `_cancel` / `_no_show` | `la_recaida_pos_ops` | manager (create/cancel/no-show) | Table reservations |
| `lr_checks_data` / `lr_checks_combine` / `lr_checks_undo` | `la_recaida_pos_ops` | manager | Split-check combine / undo |

---

## 7. Assets, styling and packaging

Declared in `extra-addons/la_recaida_pos_admin/__manifest__.py`:

```python
"assets": {
    "web.assets_tests": ["la_recaida_pos_admin/static/tests/tours/*"],
    "point_of_sale._assets_pos": [
        "la_recaida_pos_admin/static/src/xml/admin_screen.xml",
        "la_recaida_pos_admin/static/src/xml/inventory_screen.xml",
        "la_recaida_pos_admin/static/src/js/admin_screen.js",
        "la_recaida_pos_admin/static/src/js/inventory_screen.js",
        "la_recaida_pos_admin/static/src/css/admin_screen.css",
        "la_recaida_pos_admin/static/src/css/inventory_screen.css",
    ],
}
```

- Both CSS sheets state explicitly that they only carry **layout**; headers, buttons, cards,
  tables, pills, fields and dialogs come from the shared branding `components.css` and the
  `--lr-*` custom properties (`--lr-bg`, `--lr-text`, `--lr-muted`, `--lr-line-2`,
  `--lr-tile`, `--lr-control-h`). Re-using the branding tokens keeps the console visually
  identical to the rest of the POS shell — see
  [web_ui_foundation_and_pos_brand_experience](../../web_ui_foundation_and_pos_brand_experience.md).
- Both templates reuse the shared `la_recaida_branding.LrGlyph` template for the back arrow.
- Browser tours live under `static/tests/tours/*` and are bundled into `web.assets_tests`;
  the QA harness entry points are in `qa/package.json` (`npm run test:screens`,
  `test:inventario`).

---

## 8. Design notes and known constraints

1. **The browser never decides permissions.** `_init()` deliberately asks the server instead of
   calling `user.hasGroup`, because the POS session payload omits part of the group list and
   manager detection through `hasGroup` returned false negatives.
2. **The browser never writes stock or products directly.** `product.template` writes are
   `sudo()`-elevated server-side *after* the manager check, because
   `point_of_sale.group_pos_manager` only has read access on products. The client only ever
   sends intent.
3. **No implicit cascade on 86.** Both directions (mark 86, release) require an explicit
   `ConfirmationDialog`; cancelling leaves only the ingredient changed.
4. **No `undefined` in the UI.** The snapshot returns `false` (not an empty dict) for absent
   drawer/values because `{}` is truthy in JavaScript and would render missing properties.
5. **Escaped output only.** OWL `t-out` covers the templates; `escapeHtml()` covers the
   hand-built Z-cut HTML; `_lr_csv_cell()` covers spreadsheet formula injection.
6. **Tabs are routes.** `state.tab` and the `{string:tab}` route parameter stay in sync, so the
   browser back/forward buttons move between sections.
7. **Sequential RPCs for stock retries.** `retryAll()` awaits each `lr_event_retry` in turn
   rather than firing them in parallel, so consumption is re-applied deterministically.
8. **`LrAdminScreen` has no `tab` in its route params object**, but the route pattern accepts
   `{string:tab}`; `props.tab` is validated by `useProps({ tab: t.string() })` and defaults to
   `resumen` when absent.

---

## 9. Related documentation

- Parent addon: [la_recaida_pos_admin_addon](../la_recaida_pos_admin_addon.md)
- Server-side console API and permission resolution:
  [pos_admin_core_models](pos_admin_core_models.md),
  [pos_admin_core_models_console_api](pos_admin_core_models/pos_admin_core_models_console_api.md)
- Session deposit model and write protection:
  [pos_admin_core_models_session_deposit](pos_admin_core_models/pos_admin_core_models_session_deposit.md)
- Audit rule bootstrap used by `_init()`'s post-install hook:
  [audit_rule_configuration](audit_rule_configuration.md)
- Customer display page opened from the Ajustes tab:
  [customer_display_controller](customer_display_controller.md)
- POS shell, sidebar and sibling screens:
  [la_recaida_branding_addon_pos_shell](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_pos_shell.md),
  [la_recaida_branding_addon_pos_screens](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_pos_screens.md),
  [la_recaida_branding_addon_readable_errors](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_readable_errors.md)
- Inventory backend consumed by the inventory screen:
  [inventory_control_and_availability](../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/inventory_control_and_availability.md),
  [recipe_consumption_and_stock_integration](../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/recipe_consumption_and_stock_integration.md),
  [pos_inventory_integration](../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/pos_inventory_integration.md)
- Reservations and split checks:
  [la_recaida_pos_ops_addon](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md)
- Cash drawer and employee role lists:
  [pos_employee_operations](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon/pos_employee_operations.md),
  [employee_pos_frontend](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon/employee_pos_frontend.md)
- Config export/import wizard and `CHECK_PARAMS`:
  [la_recaida_pos_config_addon](../la_recaida_pos_config_addon.md)
- Audit log rows shown in the Sistema tab:
  [auditlog_addon_log_models](../../audit_compliance_and_quality_assurance/auditlog_addon/auditlog_addon_log_models.md)
- KDS screens opened from the console:
  [la_recaida_kds_addon](../../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md)
- Section index: [pos_administration_and_configuration](../../pos_administration_and_configuration.md)
