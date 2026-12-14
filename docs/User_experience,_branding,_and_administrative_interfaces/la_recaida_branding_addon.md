# La Recaída Branding (`la_recaida_branding`)

Odoo 20 addon that gives the restaurant POS its **visual identity, its module shell and
its cash-desk rules**. It is the *base* addon of the `la_recaida_*` family: almost every
other La Recaída addon declares `la_recaida_branding` in its `depends`, and every one of
them delegates the "is this user a POS manager?" question to the function defined here.

The addon does not replace the native POS business logic. It **patches** it: OWL
components are extended with `patch()`, native screens are composed with extra
components, and the only large server-side surface is the product-catalog console used
by the "Carta y precios" module of the POS rail.

- **Technical name:** `la_recaida_branding`
- **Version:** `20.0.2.23.0` (see `extra-addons/la_recaida_branding/__manifest__.py`)
- **Depends:** `point_of_sale`, `pos_restaurant`, `pos_hr`, `l10n_mx`, `stock`, `hr`
- **Category:** Point of Sale — **License:** LGPL-3

---

## 1. What the addon is responsible for

| Concern | Where it lives | Sub-module |
|---|---|---|
| Single source of truth for "POS manager" (`res.users.lr_is_pos_manager`) | `models/res_users.py` | [catalog console](la_recaida_branding_addon/la_recaida_branding_addon_catalog_console.md) |
| In-POS product catalog console (list, create, edit, archive) | `models/pos_config.py`, `static/src/js/catalog_screen.js` | [catalog console](la_recaida_branding_addon/la_recaida_branding_addon_catalog_console.md) |
| Pay-role guard on `pos.order` + printable bill (`lr_receipt`) | `models/pos_order.py` | [order guards and bills](la_recaida_branding_addon/la_recaida_branding_addon_order_guards_and_bills.md) |
| Comanda "what is still unsent" tracking | `static/src/js/comanda.js` | [order guards and bills](la_recaida_branding_addon/la_recaida_branding_addon_order_guards_and_bills.md) |
| Module rail, topbar, order header, Salón panels, sales-floor agenda, generic tool screens | `static/src/js/pos_sidebar.js`, `pos_shell.js`, `tools_screen.js` | [POS navigation shell](la_recaida_branding_addon/la_recaida_branding_addon_pos_navigation_shell.md) |
| Human-readable notices and RPC error translation | `static/src/js/notify.js`, `utils.js` | [readable feedback](la_recaida_branding_addon/la_recaida_branding_addon_readable_feedback.md) |
| Cash/payment display fixes and the PIN unlock screen | `static/src/js/payment_feedback.js`, `login_pin.js` | [readable feedback](la_recaida_branding_addon/la_recaida_branding_addon_readable_feedback.md) |

---

## 2. Architecture

### 2.1 Layers

```mermaid
flowchart TB
    subgraph BE["Backend — Odoo ORM models"]
        RESUSERS["res.users<br/>lr_is_pos_manager()"]
        POSCFG["pos.config<br/>lr_catalog_data / lr_catalog_save<br/>lr_catalog_archive"]
        POSORD["pos.order<br/>_lr_check_pay_role(), lr_receipt()"]
        PRINTREC["lr.pos.receipt.print<br/>lr_can_print_receipt()"]
        PRODT["product.template<br/>lr_pos_archived"]
        DATES["lr_dates.lr_day_bounds()"]
    end

    subgraph FE["Frontend — point_of_sale._assets_pos / customer_display_assets"]
        SHELL["pos_shell.js + pos_sidebar.js<br/>LrSidebar, LrTopbarTitle,<br/>LrOrderHeader, LrSalon*"]
        CATALOG["catalog_screen.js<br/>LrCatalogScreen"]
        TOOLS["tools_screen.js<br/>LrToolsScreen"]
        NOTIFY["notify.js<br/>lrExplainError / lrNotify"]
        UTILS["utils.js<br/>errorMessage + service-worker guard"]
        FEED["payment_feedback.js + login_pin.js"]
        COMANDA["comanda.js<br/>changedSinceSend / legend"]
    end

    CATALOG -->|"ORM calls: lr_catalog_*"| POSCFG
    SHELL -->|"ORM call: lr_receipt"| POSORD
    SHELL --> COMANDA
    SHELL --> NOTIFY
    CATALOG --> UTILS
    CATALOG --> NOTIFY
    TOOLS --> UTILS
    POSCFG --> RESUSERS
    POSORD --> RESUSERS
```

### 2.2 Dependency direction inside the module

```mermaid
flowchart LR
    utils["utils.js"] --> notify["notify.js"]
    notify --> sidebar["pos_sidebar.js"]
    comanda["comanda.js"] --> sidebar
    tools["tools_screen.js"] --> sidebar
    sidebar --> shell["pos_shell.js"]
    sidebar --> catalog["catalog_screen.js"]
    sidebar --> feedback["payment_feedback.js"]
```

`pos_sidebar.js` is the hub of the front end: it imports `LR_TOOL_SOURCES` from
`tools_screen.js`, the notice helpers from `notify.js` and the comanda legend helpers
from `comanda.js`. `catalog_screen.js` only depends on the small `utils.js` helpers, so
it stays loadable on its own.

### 2.3 How the assets are bundled

The manifest declares three JS/CSS bundles that all derive from the single POS
registration point (`extra-addons/la_recaida_branding/__manifest__.py`):

| Bundle | Content | Purpose |
|---|---|---|
| `point_of_sale._assets_pos` | design tokens, `components.css`, `notify.css`, `branding.css`, `pos_shell.css`, XML templates and every JS file of the module | the POS terminal UI |
| `point_of_sale.customer_display_assets` | `tokens.css`, `components.css`, `branding.css` | the customer-facing display keeps the same identity |
| `web.assets_backend` / `web.assets_frontend` / `web.assets_tests` | `backend.css`, `fonts.css`, `login.css`, tours | back-office chrome, login page, tour tests |

Server-side data files loaded by the manifest:

- `views/lr_actions.xml` — direct backend shortcuts `lr-inventario` (against `stock.quant`)
  and `lr-personal` (against `hr.employee.public`). The POS rail no longer opens them
  (see `LrToolsScreen`), but the routes are kept for encargados.
- `views/pos_title_views.xml` — replaces the POS `<title>` with **"Uastasi POS"**.
- `views/pos_receipt_views.xml` — binds the server action **"Imprimir cuenta"** to
  `pos.order`, executing `records[:1].lr_receipt()`.
- `static/src/xml/pos_shell.xml` (+ `components.xml`, `notify.xml`, `catalog_screen.xml`,
  `tools_screen.xml`, `payment_feedback.xml`) — the OWL templates matching the components
  documented below.

The addon is served from the host `extra-addons` folder, bind-mounted into the Odoo
container at `/mnt/extra-addons` by `docker-compose.yml` (services `odoo` and `odoo-dev`);
no build step is required beyond the regular Odoo asset regeneration.

---

## 3. Sub-module documentation

### 3.1 Catalog console — [documentation](la_recaida_branding_addon/la_recaida_branding_addon_catalog_console.md)

The "Carta y precios" screen of the POS and the server API behind it. `pos.config`
exposes four `@api.model` RPC endpoints — `lr_catalog_data`, `lr_catalog_save`,
`lr_catalog_archive` plus the shared permission/validation helpers — so that a POS manager
can maintain the catalog without ever leaving the cash session and without widening the
`product.template` ACLs (the write is elevated with `sudo()` **after** the server-side
permission check).

Core elements:

- `PosConfig.lr_catalog_data/save/archive` — validation, per-company scoping, image size
  cap (`MAX_IMAGE_BYTES = 2 MB`), barcode uniqueness, `standard_price` visible only to
  managers, refusal to archive a product that has an open order line.
- `ProductTemplate.lr_pos_archived` — marks a product archived *from the POS* so the
  console can list and reactivate it (search includes archived POS products).
- `ResUsers.lr_is_pos_manager()` — the **single authority** for the manager check
  (`point_of_sale.group_pos_manager` or `base.group_system`); every `la_recaida_*` addon
  delegates to it.
- `lr_dates.lr_day_bounds()` — converts a local date range into naive-UTC datetimes for
  Odoo `Datetime` fields (used by day-bounded reports elsewhere in the family).
- `LrCatalogScreen` (JS) — the OWL screen registered under `pos_pages` at
  `/pos/ui/<config_id>/catalog`.

### 3.2 Order guards and bills — [documentation](la_recaida_branding_addon/la_recaida_branding_addon_order_guards_and_bills.md)

Cash-desk rules enforced on `pos.order` and the comanda state machine in the browser.

- `PosOrder._lr_check_pay_role()` — on `create`/`write`, rejects any x2many command that
  alters `payment_ids` when the acting employee's POS role is not a paying role
  (`cashier`, `manager`, `restrictive`). The identity is resolved **from the authenticated
  user**, not from the client-supplied `current_cashier_id` context key, and it fails
  closed (`"none"` → denied). The method deliberately keeps its own name so it does not
  shadow `la_recaida_employees`' `_lr_check_pay_capability`.
- `PosOrder.lr_receipt()` — renders a printable *pre-cuenta* for draft orders (HTML, served
  to a separate browser window), delegates paid/done orders to the native receipt
  (manager only), and refuses cancelled orders.
- `lr.pos.receipt.print.lr_can_print_receipt()` — lets the front end ask about the
  reprint permission without listing users.
- `comanda.js` — `changedSinceSend()`, `pendingLines()`, `pendingQty()`, `legendFromOrder()`
  and `fillLegend()` compute which lines still have to go to a station, using the per-device
  legend stored in `sessionStorage`.
- `LrOrderHeader` (JS) — the header of the order panel: destination, type gate, guests,
  "Mesas", "Imprimir cuenta", "Cobrar" / "Cobrar con PIN", "Dividir", "Enviar comanda",
  plus the manager-only preset override with a logged reason.

### 3.3 POS navigation shell — [documentation](la_recaida_branding_addon/la_recaida_branding_addon_pos_navigation_shell.md)

The visual shell that makes the POS look like the design system, plus the Salón
(floor service) panels. Everything is done with `patch()` over native screens, never by
replacing sales logic.

- `pos_shell.js` — patches `FloorPlanStore.init` (applies `lr_floor_view` / `lr_theme`
  before the local preference is read), and composes `Chrome`, `Navbar`, `ProductScreen`,
  `TicketScreen` and `FloorScreen` with the La Recaída components. Also keeps the selected
  table order alive when the floor plan re-mounts.
- `LrSidebar` — the module rail (Punto de venta, Cuentas, Carta y precios, Inventario,
  Personal, Configuración), collapsing preference in `localStorage`, session preference in
  `sessionStorage`, and group-aware visibility of "Configuración".
- `LrTopbarTitle` — screen title, station badge (Comandero / Cajero), table occupancy,
  clock and shift elapsed time, and the open/absent cash-drawer pill (polled every 20 s).
- `LrSalonMenu`, `LrSalonCart`, `LrSalonAgenda` — the three panels shown on the floor
  screen when a table is open or when no table is selected.
- `LrToolsScreen` — generic read-only data screen driven by `LR_TOOL_SOURCES`
  (`stock.quant` for Inventario, `hr.employee.public` for Personal), registered at
  `/pos/ui/<config_id>/module/{module}`.
- `PosStore` patches — `shouldSelectPreset()` (no native popup), `ensureGuestCustomerCount()`
  (seats from the table), `addLineToCurrentOrder()` and `pay()` (type gate and
  destination enforcement), `setCashier()`/`resetCashier()` (recompute pay permission and
  toggle the `lr-no-pay` body class), and the `PaymentScreen` route guard.

### 3.4 Readable feedback — [documentation](la_recaida_branding_addon/la_recaida_branding_addon_readable_feedback.md)

Turns raw Odoo errors into a message a bartender can act on, and fixes two native payment
display bugs.

- `notify.js` — `cleanText()`, `lrErrorText()`, `lrExplainError()` (a rule table mapping
  known failures to *title / message / hint*), `lrNotify()`, `lrNotifyError()`, the
  pluggable notice recorder (`setNoticeRecorder`), and two `error_handlers` registry
  entries that intercept `RPCError`s already known to the rule table and record everything
  else.
- `utils.js` — `errorMessage()`, `toInt()`, `initial()`, and a guard around
  `navigator.serviceWorker.register()` so a rejected registration (self-signed certificate,
  flaky network) cannot block the PIN screen.
- `payment_feedback.js` — patches `PaymentScreenStatus` so the change is always displayed
  as a positive amount, and `FeedbackScreen` so the confirmation lists the payments
  actually received plus the change to return.
- `login_pin.js` — patches `LoginScreen`: opens the PIN pad directly when `pos_hr` is
  active, adds its own `Enter` handler, and injects a touch-friendly submit button watched
  by a scoped `MutationObserver`.

---

## 4. Cross-cutting behaviour

### 4.1 Permission model

```mermaid
flowchart LR
    USER["Authenticated res.users"] --> CHECK{"lr_is_pos_manager()"}
    CHECK -->|"group_pos_manager or group_system"| MANAGER["Manager: catalog write,<br/>reprint bills, change preset after send"]
    CHECK -->|"group_pos_user only"| READER["User: catalog read,<br/>no cost column, no writes"]
    CHECK -->|"no POS group"| DENY["AccessError"]
```

The manager check is implemented once (`models/res_users.py`) and called from
`pos_config.py` (`_lr_catalog_is_manager`, `_lr_pos_require_manager`),
`pos_order.py` (`_lr_actor_employee`, `lr_receipt`) and the front end
(`pos_sidebar.js` preset override, guarded with a `user.hasGroup` call).

Payment authorisation is a separate axis: the POS **role** of the logged employee
(`cashier` / `manager` / `restrictive` can pay; `supervised` — the *comandero* — takes
orders and fires comandas but cannot charge). It is enforced twice, defensively:
server-side in `PosOrder._lr_check_pay_role()` and client-side in
`lrCanPay()` / the `PaymentScreen` route guard.

### 4.2 The "type gate" of a ticket

A new order without a table or a real customer name has no destination, so the card is
locked until the operator picks Salón, Barra or Para llevar. The chain is:

```mermaid
flowchart TB
    NEW["New order (no table, no real name)"] --> GATE["LrOrderHeader type gate overlay"]
    GATE --> P1["selectPreset: Salón"]
    GATE --> P2["selectPreset: Barra / Para llevar"]
    P1 --> FLOOR["FloorScreen: assign table"]
    P2 --> NAME{"real name written?"}
    NAME -->|"yes"| OPEN["Catalog unlocked: add lines"]
    NAME -->|"no / auto name"| REVERT["Preset reverted, gate stays"]
    OPEN --> SENT["Send comanda"]
    SENT --> OVERRIDE{"preset changed later?"}
    OVERRIDE -->|"manager + reason"| LOG["lr.pos.operation.lr_log_preset_override"]
    OVERRIDE -->|"otherwise"| BLOCK["Blocked"]
```

`shouldSelectPreset()` is patched to `false` so the native popup never asks; the gate
component asks instead, and `addLineToCurrentOrder()` refuses to add a line while a type
is still pending.

### 4.3 Comanda tracking

`comanda.js` keeps a per-order, per-line legend of *sent quantities* in
`sessionStorage` (`LR_SENT_LINES_KEY`, capped at `LR_SENT_CAP = 40` orders) because the
POS client does not refresh the local lines after a sync. A line is pending when it has no
`sent` entry and no `kds_sent_at`, or when its quantity grew; lines flagged
`kds_station === false` ("Sin comanda") are never pending. `pos_sidebar.js` wraps this into
`lrPendingQty`, `lrChangedSinceSend`, `lrMarkSentLocally` and `lrOrderWasSent`, which drive
the "Enviar comanda" button, the "Comanda enviada" badge in `TicketScreen` and the manager
override rule.

---

## 5. Relationship with the other La Recaída addons

```mermaid
flowchart TB
    BRAND["la_recaida_branding<br/>(this addon)"]
    POSCFG["la_recaida_pos_config"] --> BRAND
    POSOPS["la_recaida_pos_ops"] --> BRAND
    POSADMIN["la_recaida_pos_admin"] --> BRAND
    EMP["la_recaida_employees"] --> BRAND
    INV["la_recaida_inventory"] --> BRAND
    KDS["la_recaida_kds"] --> BRAND
    AUDIT["la_recaida_audit"] --> BRAND

    BRAND -->|"lr_is_pos_manager()"| EMP
    POSOPS -->|"registers setNoticeRecorder"| BRAND
    BRAND -->|"lr_reservations_data, lr_log_preset_override"| POSOPS
    BRAND -->|"LrAdminScreen / LrInventoryScreen routes"| POSADMIN
    BRAND -->|"kds_sent_at / kds_station"| KDS
    BRAND -->|"lr.pos.cash.drawer"| EMP
```

The addon is explicitly designed as a *leaf* in the dependency graph — the comments in
`notify.js`, `pos_shell.js` and `utils.js` state that it must not import from the sibling
addons, so it uses injection hooks instead:

| Hook used by this addon | Provided by | Documentation |
|---|---|---|
| `setNoticeRecorder()` registers a notice persister | `la_recaida_pos_ops` (`notice.js`) | [pos ops — operation audit and notices](../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_operation_audit_and_notices.md) |
| `pos.config.lr_reservations_data()` feeds `LrSalonAgenda` | `la_recaida_pos_ops` (`reservation.py`) | [pos ops — table service](../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_table_service.md) |
| `lr.pos.operation.lr_log_preset_override()` records a type override | `la_recaida_pos_ops` | [pos ops — operation audit and notices](../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_operation_audit_and_notices.md) |
| `lr.split` screen `LrSplitScreen` and `pos.config.lr_split_enabled` | `la_recaida_pos_ops` | [pos ops — split check](../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_split_check.md) |
| `lr_floor_view`, `lr_theme`, `group_lr_config_viewer` | `la_recaida_pos_config` | [POS config addon](../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_config_addon/la_recaida_pos_config_addon_control_center.md) |
| `LrAdminScreen`, `LrInventoryScreen` (rail destinations) | `la_recaida_pos_admin` | [POS admin addon](la_recaida_pos_admin_addon.md) |
| `LrEmployeeScreen`, `lr_can_pay`, `_lr_check_pay_capability`, `lr.pos.cash.drawer` | `la_recaida_employees` | [employees addon](../Workforce_and_inventory_resource_controls/la_recaida_employees_addon.md) |
| `kds_sent_at`, `kds_station` on order lines | `la_recaida_kds` | [KDS addon](../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md) |

Existing rail entries degrade gracefully when a sibling addon is absent:
`LrSidebar.go()` checks `router.registeredScreens()` for `LrEmployeeScreen` and
`LrInventoryScreen` and falls back to `LrToolsScreen` with its own read-only data source.

The two other addons in this wiki section are unrelated to this one at code level:

- [Web Dark Mode addon](web_dark_mode_addon.md) — dark theme for the *backend*.
- [Web Responsive addon](web_responsive_addon.md) — responsive back-office chrome and app menu.

---

## 6. Typical flows

### 6.1 Editing the catalog from the POS

```mermaid
sequenceDiagram
    participant M as Encargado
    participant S as LrCatalogScreen
    participant C as pos.config (server)
    participant P as product.template

    M->>S: open "Carta y precios"
    S->>C: lr_catalog_data(config_id)
    C->>C: _lr_catalog_require_user() + _lr_catalog_config()
    C->>P: search readable products
    C-->>S: products, categories, taxes, can_edit
    M->>S: edit price / barcode / categories / image
    S->>C: lr_catalog_save(config_id, product_id, vals)
    C->>C: _lr_catalog_require_manager()
    C->>P: sudo().write(clean) or create
    C-->>S: product id
    S->>S: reload + _syncPosMemory()
```

### 6.2 Printing the bill / pre-cuenta

```mermaid
flowchart LR
    BTN["Imprimir cuenta button"] --> DRAFT{"order.state"}
    DRAFT -->|"draft"| SYNC["pos.syncAllOrders(force)"]
    SYNC --> RPC["pos.order.lr_receipt()"]
    RPC --> WIN["Separate browser window<br/>(print on load)"]
    DRAFT -->|"paid / done"| MGR{"lr_is_pos_manager()?"}
    MGR -->|"yes"| NATIVE["Native action_pos_order_receipt()"]
    MGR -->|"no"| ERR["AccessError"]
    DRAFT -->|"cancel"| NONE["UserError: nothing to print"]
```

---

## 7. Extending the addon

- **A new rail module that only lists data:** add an entry to `LR_TOOL_SOURCES` in
  `static/src/js/tools_screen.js` (model, domain, fields, columns, row mapper) and to
  `MODULES` in `pos_sidebar.js`. `LrToolsScreen` handles search, refresh, empty and error
  states.
- **A new POS page:** register it in `registry.category("pos_pages")` like
  `LrCatalogScreen` and `LrToolsScreen`, and map its screen name in
  `LrSidebar.activeModule()` / `LrTopbarTitle.title()`.
- **A new readable error:** append a rule to the `RULES` array in
  `static/src/js/notify.js`; keep specific rules above generic ones.
- **A new manager-only action:** call `self.env.user.lr_is_pos_manager()` on the server and
  `user.hasGroup("point_of_sale.group_pos_manager")` on the client — never re-implement the
  check.
- **Persisting notices:** call `setNoticeRecorder(fn)` once from a dependent front-end
  module; do not import the persister into this addon.
