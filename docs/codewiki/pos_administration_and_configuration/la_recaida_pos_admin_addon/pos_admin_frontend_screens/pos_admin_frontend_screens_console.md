# POS Admin Console Screen (`LrAdminScreen`)

`LrAdminScreen` is the **manager console that lives inside the Point of Sale**: a single Owl screen
(`extra-addons/la_recaida_pos_admin/static/src/js/admin_screen.js`) that turns `pos.config` into a
self-service back office for the terminal, so a shift lead never has to leave the POS to reach the
Odoo backend.

It is a pure *presentation + orchestration* layer: every read and every write is delegated to
`@api.model` methods on `pos.config` through `pos.data.orm`. No business rule, no permission check
and no field validation lives in the browser — the concept of "who may see what" is resolved
server-side by [`lr_admin_access`](../pos_admin_core_models/pos_admin_core_models_console_api.md).

---

## 1. Purpose and design constraints

| Constraint | How the screen honours it |
| --- | --- |
| Never leave the POS | Screen is registered in the `pos_pages` registry and reached by `pos.navigate("LrAdminScreen", {tab})` |
| No trust in the client | `can_access` / `can_view` / `can_manage` are computed by the ORM (`la_recaida_pos_admin/models/pos_config.py`) and re-checked on every RPC |
| No `user.hasGroup` in the POS | The POS does not ship a complete `session_info.groups`, so the screen asks the server instead of guessing locally |
| Order-independent | `static storeOnOrder = false` — the console is a "module", not part of an order flow |
| Consistent look and error text | Glyphs from `la_recaida_branding.LrGlyph`, `errorMessage` / `toInt` from `@la_recaida_branding/js/utils`, sidebar rail entry from [`pos_sidebar.js`](../../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_pos_shell.md) |

---

## 2. Component architecture

```mermaid
flowchart TB
    subgraph POS["POS client (OWL)"]
        SIDEBAR["LrSidebar module 'configuracion'"]
        ADMIN["LrAdminScreen<br/>admin_screen.js"]
        TPL["QWeb template<br/>la_recaida_pos_admin.LrAdminScreen"]
        ORM["pos.data.orm"]
        CHILD["Other POS screens<br/>LrCatalogScreen / LrEmployeeScreen /<br/>LrInventoryScreen / FloorScreen"]
        EXT["New browser window<br/>/kds  ·  /lr/customer-display"]
    end

    subgraph SERVER["Odoo server"]
        CFG["pos.config<br/>lr_admin_* · lr_config_* · lr_reports_*<br/>lr_checks_* · lr_reservations_* · lr_receipt_printer_save"]
        OPS["pos.config (la_recaida_pos_ops)<br/>split check + reservations"]
        SESSION["pos.session<br/>lr_register_deposit"]
        KDS["KdsController / LrCustomerDisplay"]
        AUDIT["lr.audit.event · auditlog.log"]
    end

    SIDEBAR -->|"navigate LrAdminScreen {tab}"| ADMIN
    ADMIN --> TPL
    ADMIN --> ORM
    ORM --> CFG
    ORM --> OPS
    CFG --> SESSION
    CFG --> AUDIT
    ADMIN -->|"pos.navigate"| CHILD
    ADMIN -->|"window.open"| EXT
    EXT --> KDS
```

### Source-level dependencies

```mermaid
flowchart LR
    ADMIN["admin_screen.js::LrAdminScreen"] --> OWL["@odoo/owl<br/>Component proxy useProps"]
    ADMIN --> REG["@web/core/registry<br/>category pos_pages"]
    ADMIN --> CONF["@web/core/confirmation_dialog"]
    ADMIN --> HOOK["usePos · pos.data.orm · pos.notification · pos.dialog"]
    ADMIN --> UTILS["@la_recaida_branding/js/utils<br/>errorMessage · toInt"]
    ADMIN --> XML["static/src/xml/admin_screen.xml"]
    ADMIN --> CSS["static/src/css/admin_screen.css"]
    ADMIN -.->|"injected tab"| AUDITUI["la_recaida_audit<br/>pos_audit_panel.js"]
```

Both JS, XML and CSS assets are bundled into `point_of_sale._assets_pos` by
`extra-addons/la_recaida_pos_admin/__manifest__.py`; the same manifest registers
`static/tests/tours/*` under `web.assets_tests`.

---

## 3. Registration and navigation

```mermaid
sequenceDiagram
    participant U as Shift lead
    participant SB as LrSidebar
    participant R as POS router
    participant S as LrAdminScreen
    participant C as pos.config (RPC)

    U->>SB: tap "Configuración"
    SB->>R: navigate("LrAdminScreen", {tab: "resumen"})
    R->>S: mount with props.tab
    S->>C: lr_admin_access(config_id)
    C-->>S: {can_access, can_view, can_manage}
    alt can_view
        S->>C: lr_admin_snapshot(config_id)
        C-->>S: snapshot payload
        S-->>U: render active tab
    else not can_access
        S-->>U: "No tienes permisos para abrir la consola de encargado."
    end
```

* Registry entry: `registry.category("pos_pages").add("LrAdminScreen", { component, route: "/pos/ui/${odoo.pos_config_id}/admin/{string:tab}" })`.
  The `{string:tab}` param makes each section deep-linkable and reload-safe.
* `useProps({ tab: t.string() })` + `onWillUpdateProps` keep `state.tab` in sync when the URL
  changes, and `setTab()` re-navigates so the URL and the rendered section never drift.
* `back()` returns to `FloorScreen`; `openCarta()`, `openStaff()`, `openInventory()` jump to
  `LrCatalogScreen`, `LrEmployeeScreen` and `LrInventoryScreen`.
* `openKds(station)` and `openCustomerDisplay()` open a **second window** (`/kds?station=…` and
  the token-url returned by `lr_config_data`), which is how the console drives the kitchen and
  the customer-facing TV without leaving its own screen.

The sidebar only shows the "Configuración" module when the user holds `base.group_system`,
`la_recaida_pos_config.group_lr_config_viewer` or `point_of_sale.group_pos_manager`; that is a
*convenience* gate, the authoritative gate remains `lr_admin_access`.

---

## 4. Reactive state model

The component keeps a single `proxy({...})` state object. Keys are grouped by concern:

| Group | Keys |
| --- | --- |
| Shell | `tab`, `data`, `loading`, `error` |
| Permissions | `canAccess`, `canView`, `canManage` |
| KDS printers | `printerOpen`, `printerDraft` |
| Receipt printers | `receiptOpen`, `receiptDraft` |
| Salón | `reservations*`, `reservationOpen`, `reservationDraft`, `reservationSaving`, `categorySaving` |
| Cobros / drawer | `drawerEmployeeId`, `drawerCounted`, `drawerBusy`, `drawerError`, `depositDrafts`, `depositBusy` |
| Reportes | `reports`, `reportsPeriod`, `reportsLoading`, `reportsError` |
| Ajustes | `config`, `configLoading`, `configError`, `configSaving` |
| Sistema | `system`, `systemLoading`, `systemError`, `systemQuery` |

> **Maintainer note:** the split-check state (`checks`, `checksLoading`, `checksError`) is *not*
> declared in the initial proxy — it is attached lazily by `loadChecks()`. The template reads
> `this.state.checks` with a truthiness guard, so it renders correctly, but a new key added to the
> draft literal is the safer pattern if you extend this screen.

Draft helpers keep modal forms pure data objects and reset them on close:
`blankPrinter()`, `blankReceiptPrinter()`, `blankReservation()` (defaults the reservation start to
"now + 30 minutes" in local `datetime-local` format).

---

## 5. Tabs and the RPCs they drive

| Tab | `key` | RPCs used | Notes |
| --- | --- | --- | --- |
| Resumen | `resumen` | `lr_admin_snapshot`, `lr_open_drawer_for_employee`, `lr_close_drawer` | KPIs, shift state, quick links, close-checklist, cash drawer lifecycle |
| Salón | `salon` | `lr_reservations_data`, `lr_reservation_create`, `lr_reservation_cancel`, `lr_reservation_no_show`, `lr_checks_data`, `lr_checks_combine`, `lr_checks_undo` | Floors/tables, active reservations, open checks with combine/undo-split |
| Carta | `carta` | `lr_admin_set_station` (writes), snapshot (reads) | Per-category KDS destination (`bar` / `kitchen` / `none`), shortcut to the catalog screen |
| Impresión | `impresion` | `lr_admin_printer_save`, `lr_admin_printer_delete`, `lr_admin_printer_test`, `lr_receipt_printer_save`, `lr_config_data` | `kds.printer` records plus the linked `pos.printer` receipt printer of the config |
| Cobros | `cobros` | `lr_admin_snapshot` (payments), `lr_register_deposit` | Payment mix of the day and bank deposit registration |
| Personal | `personal` | snapshot (employees) | Read-only staff list, shortcut to `LrEmployeeScreen` |
| Reportes | `reportes` | `lr_reports_data`, `lr_reports_csv`, `lr_reports_pdf`, `lr_session_z`, `lr_register_deposit` | Period `today` / `week` / `month`, CSV & PDF downloads, 80 mm Z cut |
| Ajustes | `ajustes` | `lr_config_data`, `lr_config_save`, `lr_config_export`, `lr_config_import` | Full `pos.config` form, checklist params, logo upload, JSON backup/restore |
| Sistema | `sistema` | `lr_system_data` | Version, database, last backup, open terminals, roles, audit tail with client-side filter |

### Lazy loading

`_init()` loads only what the active tab needs, and `setTab()` / `refresh()` replicate the same
fan-out. This keeps the first paint cheap and avoids calling manager-only RPCs (for example
`lr_checks_data`, which requires a manager *and* `lr_split_enabled`) from a viewer session.

```mermaid
flowchart LR
    INIT["_init / setTab / refresh"] --> SNAP["load() → lr_admin_snapshot"]
    INIT -->|tab salon| RES["loadReservations() + loadChecks()"]
    INIT -->|tab reportes| REP["loadReports()"]
    INIT -->|tab ajustes or impresion| CONF["loadConfig()"]
    INIT -->|tab sistema| SYS["loadSystem()"]
```

---

## 6. Write paths and permission gates

Every mutation goes through `this.orm.call("pos.config", "<method>", [...])`. The server side
raises `AccessError` for callers without the required group, and the screen surfaces the message
through `pos.notification.add(...)` (never a silent failure).

```mermaid
flowchart TD
    A["Manager action in console"] --> B{"state.canManage?"}
    B -->|no| H["Control hidden / disabled by template"]
    B -->|yes| C["orm.call pos.config lr_*"]
    C --> D{"_lr_admin_require_manager<br/>lr_is_pos_manager()"}
    D -->|fail| E["AccessError → danger notification"]
    D -->|ok| F["Model validation<br/>UserError on bad input"]
    F -->|fail| E
    F -->|ok| G["Reload affected slices<br/>+ success notification"]
```

| Write | Method | Server guard beyond the manager check |
| --- | --- | --- |
| Open drawer for an employee | `lr_open_drawer_for_employee` | Requires an `opened` session on that config |
| Count and close drawer | `lr_close_drawer` | Drawer must belong to the config; compares against expected cash |
| Register bank deposit | `lr_register_deposit` | Session must belong to the config and be `closed` (`pos.session.lr_register_deposit`) |
| Save / delete / test KDS printer | `lr_admin_printer_*` | IP via `ipaddress`, port `1..65535`, station in `bar`/`kitchen` |
| Save receipt printer | `lr_receipt_printer_save` | Printer must already be linked in `config.receipt_printer_ids`; `printer_ip` scheme/host/port validation, paper size against the field selection, timeout `1000..60000 ms` |
| Category KDS station | `lr_admin_set_station` | Station in `bar`/`kitchen`/`none` |
| Combine / undo split | `lr_checks_combine`, `lr_checks_undo` | Manager + `lr_split_enabled` + same table + draft/no payments (see [`la_recaida_pos_ops_addon`](../../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md)) |
| Reservation create / cancel / no-show | `lr_reservation_*` | Manager + table inside the config floors + slot availability |
| Save configuration | `lr_config_save` | Field-by-field allow-list, numeric ranges, base64 logo validation, M2M existence checks, role lists delegated to `hr.employee` |
| Import configuration | `lr_config_import` | JSON shape, `format == "la_recaida_pos_config.v1"`, payload `pos.config.id` must equal the current config, 8 MB cap |

`lr_config_save` builds a `write_vals` diff before writing: unchanged values are skipped, M2M
fields use `Command.set`, and Image fields are compared as base64 so the ticket logo is not
rewritten on every save.

---

## 7. Special flows

### 7.1 Z cut printing (`printZ`)

`lr_session_z` returns primitives for the session; the screen assembles an 80 mm HTML document
(`@page size: 80mm auto`), escapes **every** dynamic value with `escapeHtml`, opens a small popup
and calls `win.print()` after 300 ms. If the browser blocks popups the user gets an explicit
"Permite las ventanas emergentes para imprimir" notification.

### 7.2 Report downloads

```mermaid
sequenceDiagram
    participant S as LrAdminScreen
    participant C as pos.config
    participant B as Browser

    S->>C: lr_reports_csv(config_id, period)
    C-->>S: CSV text (cells neutralised against formulas)
    S->>B: downloadBlob("reporte_<period>_<cfg>.csv")
    S->>C: lr_reports_pdf(config_id, period)
    C-->>S: base64 PDF (ReportLab)
    S->>B: atob → Uint8Array → downloadBlob(..., "application/pdf")
```

Both exports reuse the same server-side aggregation as `lr_reports_data`, so the on-screen numbers,
the CSV and the PDF cannot diverge.

### 7.3 Configuration backup (export / import)

* **Export** — `lr_config_export` returns the JSON produced by
  `res.config.settings.lr_build_config_payload()` (`format: la_recaida_pos_config.v1`, containing
  `pos.config`, `kds.printer`, `pos.category` and the checklist `ir.config_parameter` rows). The
  screen saves it as `la_recaida_pos_config_<configId>.json`.
* **Import** — the file is read as text and sent verbatim to `lr_config_import`, which validates it
  and delegates to the `lr.config.import` wizard (documented in the
  [`la_recaida_pos_config_addon`](../../la_recaida_pos_config_addon.md) page).

### 7.4 Ticket logo

`setTicketLogo` enforces `image/*` and 2 MB *on the client* for immediate feedback, converts the
file with `FileReader.readAsDataURL` and stores it in `config.values.custom_logo`; the server
decodes the base64 again and re-validates before writing the core `custom_logo` / `custom_logo_name`
fields. `ticketLogoUrl()` normalises both the data-URL and the raw-base64 shapes for preview.

### 7.5 Desktop shortcuts

`printZ`, `focus`/`open` of KDS and customer display all use `window.open`, so they are inherently
blocked if the browser denies popups — the console tells the user instead of failing silently.

---

## 8. Extension points

The console is designed to be extended by other La Recaída addons without editing it:

* **`pos.config._lr_admin_is_auditor()`** — default `False`; the audit addon overrides it to let
  `la_recaida_audit.group_lr_audit_viewer` open the screen (`can_access = True` while
  `can_view` stays `False`). The screen deliberately stops after reading permissions in that case,
  leaving the body free for the audit panel
  ([`la_recaida_audit_addon`](../../../audit_compliance_and_quality_assurance/la_recaida_audit_addon.md),
  [`pos_audit_operational_capture_pos_config_panel`](../../../audit_compliance_and_quality_assurance/la_recaida_audit_addon/pos_audit_operational_capture/pos_audit_operational_capture_pos_config_panel.md)).
* **`lr_checks_*` / `lr_reservations_*`** — implemented by `la_recaida_pos_ops`; the console only
  renders them.
* **Snapshot composition** — `lr_admin_snapshot` already folds in drawer data
  ([`pos_admin_core_models_session_deposit`](../pos_admin_core_models/pos_admin_core_models_session_deposit.md)),
  KDS counts, audit counters (only for `base.group_system`) and the close-checklist produced by
  `_lr_close_checklist`.
* **Inventory** — the heavy inventory/86 UI is a sibling screen, not a tab; see
  [`pos_admin_frontend_screens_inventory`](pos_admin_frontend_screens_inventory.md).

---

## 9. Error handling conventions

* Single funnel: `_errorMessage(error)` → `errorMessage(error, fallback)` from the branding utils,
  which prefers `error.data.message`, then `error.message`, then a Spanish fallback.
* Read paths set `state.error` (or the per-section `*Error` keys) and re-render the message block;
  write paths use `pos.notification.add(msg, { type: "danger" })` and keep the modal open so the
  user does not lose typed data.
* Destructive actions (delete printer) go through `ConfirmationDialog` with an explicit confirm
  callback; the callback contains the RPC and its own error handling.
* Loading flags (`*Loading`, `*Busy`, `*Saving`) double as re-entrancy guards so a double click
  cannot post the same mutation twice.

---

## 10. Related documentation

* Parent: [`pos_admin_frontend_screens`](../pos_admin_frontend_screens.md)
* Sibling: [`pos_admin_frontend_screens_inventory`](pos_admin_frontend_screens_inventory.md)
* Addon overview: [`la_recaida_pos_admin_addon`](../../la_recaida_pos_admin_addon.md)
* Server API consumed by this screen: [`pos_admin_core_models_console_api`](../pos_admin_core_models/pos_admin_core_models_console_api.md)
* Drawer, deposits and session close: [`pos_admin_core_models_session_deposit`](../pos_admin_core_models/pos_admin_core_models_session_deposit.md)
* Audit rules installed by the addon: [`audit_rule_configuration`](../audit_rule_configuration.md)
* Customer display opened from the console: [`customer_display_controller`](../customer_display_controller.md)
* Branding shell, readable errors and quick actions: [`la_recaida_branding_addon`](../../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md)
* KDS pages opened in a second window: [`la_recaida_kds_addon`](../../../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md)
* Split-check backend behind the Salón tab: [`la_recaida_pos_ops_addon`](../../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md)

## 11. Verification

* `extra-addons/la_recaida_pos_admin/tests/test_admin_services.py` exercises the `pos.config`
  services the screen consumes.
* `extra-addons/la_recaida_pos_admin/tests/test_operational_options_tour.py` drives the
  console through the tours shipped in `static/tests/tours/*` (asset bundle `web.assets_tests`).
* Repository-wide smoke checks (`scripts/ui_check.sh`, `qa/package.json` scripts) run against the
  local stack defined in `docker-compose.yml`.
