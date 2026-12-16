# POS Navigation Shell (`la_recaida_branding_addon_pos_navigation_shell`)

The POS navigation shell is the **frame** of the La Recaída Bar point of sale: the left
module rail, the topbar title strip, the order header that wraps the product/ticket
screens, the three Salon (floor) side panels and the in-POS tools screen. It gives the
native Odoo 20 POS the layout of the Stitch design system **without replacing the sale
logic**: it only patches native OWL components (`Chrome`, `Navbar`, `ProductScreen`,
`TicketScreen`, `FloorScreen`, `PaymentScreen`, `PosStore`, `FloorPlanStore`) and adds
new presentational components on top.

It also owns the **navigation contract** of the terminal: which module the operator is in,
which screen each module opens, and which guards block an operator from taking an order or
charging money when the account is not ready yet.

| Source file | Role |
| --- | --- |
| `static/src/js/pos_sidebar.js` | `LrSidebar`, `LrTopbarTitle`, `LrOrderHeader`, `LrSalonMenu`, `LrSalonCart`, `LrSalonAgenda` + `PosStore` / `TicketScreen` / `PaymentScreen` patches |
| `static/src/js/pos_shell.js` | Component insertion into native screens, floor-view/theme bootstrap, `FloorScreen.resetTable` guard |
| `static/src/js/tools_screen.js` | `LrToolsScreen` + `LR_TOOL_SOURCES` + `pos_pages` registration |
| `static/src/xml/pos_shell.xml`, `tools_screen.xml` | OWL templates and `t-inherit` extensions of native POS templates |

Everything ships in the `point_of_sale._assets_pos` bundle declared in
`extra-addons/la_recaida_branding/__manifest__.py`, together with `tokens.css`,
`components.css`, `branding.css` and `pos_shell.css` (the classes the components emit, e.g.
`lr-sidebar-expanded`, `lr-theme-light`, `lr-no-pay`).

---

## 1. Architecture

```mermaid
flowchart LR
    subgraph NATIVE["Native POS (Odoo 20)"]
        CH["Chrome"]
        NB["Navbar"]
        PS["ProductScreen"]
        TS["TicketScreen"]
        FS["FloorScreen"]
        PAY["PaymentScreen"]
        STORE["PosStore"]
        FPS["FloorPlanStore"]
    end

    subgraph SHELL["Navigation shell (this module)"]
        SIDE["LrSidebar"]
        TOP["LrTopbarTitle"]
        HEAD["LrOrderHeader"]
        SMENU["LrSalonMenu"]
        SCART["LrSalonCart"]
        SAGENDA["LrSalonAgenda"]
        TOOLS["LrToolsScreen"]
    end

    subgraph PATCHES["Runtime patches"]
        P1["pos_shell.js"]
        P2["pos_sidebar.js"]
    end

    P1 --> CH
    P1 --> NB
    P1 --> PS
    P1 --> TS
    P1 --> FS
    P1 --> FPS
    P2 --> STORE
    P2 --> PAY
    P2 --> TS

    CH --> SIDE
    NB --> TOP
    PS --> HEAD
    TS --> HEAD
    FS --> SMENU
    FS --> SCART
    FS --> SAGENDA

    SIDE --> TOOLS
    SIDE --> SMENU

    subgraph SCREENS["Other addons' POS screens"]
        CAT["LrCatalogScreen"]
        ADMIN["LrAdminScreen"]
        EMP["LrEmployeeScreen"]
        INV["LrInventoryScreen"]
        SPLIT["LrSplitScreen"]
    end

    SIDE --> CAT
    SIDE --> ADMIN
    SIDE --> EMP
    SIDE --> INV
    HEAD --> SPLIT
```

### Component insertion map

`pos_shell.js` registers the components on the native classes; `pos_shell.xml` puts them
into the native templates with `<t t-inherit ... t-inherit-mode="extension">`:

| Native component | Injected component | XPath target |
| --- | --- | --- |
| `point_of_sale.Chrome` | `LrSidebar` | `//div[hasclass('pos')]` inside |
| `point_of_sale.Navbar` | `LrTopbarTitle` | before `//div[hasclass('navbar-menu')]` |
| `point_of_sale.ProductScreen` | `LrOrderHeader` | inside `//div[hasclass('leftpane')]` |
| `point_of_sale.TicketScreen` | `LrOrderHeader` + `lrWasSent` badge | inside `leftpane`, after `#order-tags` |
| `pos_restaurant.FloorScreen` | `LrSalonAgenda`, `LrSalonMenu`, `LrSalonCart` | before `//NumpadDropdown` |
| `point_of_sale.PaymentScreen` | "Imprimir cuenta" button | inside `//div[hasclass('center-content')]` |
| `pos_restaurant.floor_screen_element` | table status / checks / actions | inside the `o_fp_table` div |
| `point_of_sale.CategorySelector` | "Todo" category chip | inside the category list |
| `point_of_sale.ProductCard` | unit price label | inside `product-content` |

The floor-plan editor button (`//button[hasclass('edit-plan')]`) is **removed**: layout is
edited in the backend, not on the tablet.

---

## 2. Navigation model

### 2.1 Module rail (`LrSidebar`)

`LrSidebar` owns the module list (`MODULES`), the active-module state and the routing to
each module's POS screen.

```mermaid
stateDiagram-v2
    [*] --> Comandas
    Comandas --> Cuentas: rail "Cuentas"
    Comandas --> Carta: rail "Carta y precios"
    Comandas --> Inventario: rail "Inventario"
    Comandas --> Personal: rail "Personal"
    Comandas --> Configuracion: rail "Configuración"
    Cuentas --> Comandas: rail "Punto de venta"
    Carta --> Comandas: rail "Punto de venta"
    Inventario --> Comandas: rail "Punto de venta"
    Personal --> Comandas: rail "Punto de venta"
    Configuracion --> Comandas: rail "Punto de venta"
    Comandas --> Login: rail "PIN"
    Login --> Comandas: cashier selected
```

Key behaviours (see `pos_sidebar.js::LrSidebar`):

- **Module → screen map.** `go(module)` is the single router entry point:

  | Module key | Navigates to | Fallback |
  | --- | --- | --- |
  | `comandas` ("Punto de venta") | `ProductScreen` with a **bar/take-away** account (an open account without `table_id`, else `pos.addNewOrder()`) | — |
  | `cuentas` | `TicketScreen` | — |
  | `carta` | `LrCatalogScreen` | — |
  | `personal` | `LrEmployeeScreen` | `LrToolsScreen { module }` |
  | `inventario` | `LrInventoryScreen` | `LrToolsScreen { module }` |
  | `configuracion` | `LrAdminScreen { tab: "resumen" }` | — |

  The fallback to `LrToolsScreen` keeps the rail usable when the module that owns the real
  screen is not installed (`pos.router.registeredScreens()` is checked at runtime).

- **Active module is derived from the current screen**, not stored: `FloorScreen` and
  `ProductScreen` → `comandas`, `LrCatalogScreen` → `carta`, `LrAdminScreen` →
  `configuracion`, `LrEmployeeScreen` → `personal`, `LrInventoryScreen` → `inventario`,
  `TicketScreen` → `cuentas`. Legacy session values (`mesas`, `impresion`, `caja`) are
  normalised to `comandas`. The chosen module is persisted in `sessionStorage`
  (`lr_active_module`) through guarded helpers, because a blocked `sessionStorage`
  (private mode, tablet policies) would otherwise break the whole POS bundle at import time.

- **Access to the control centre.** The `configuracion` entry is only rendered when
  `state.canConfigure` resolves from `user.hasGroup`: `base.group_system`,
  `la_recaida_pos_config.group_lr_config_viewer` or `point_of_sale.group_pos_manager`.
  This is a UI affordance only — the backend (`pos.config.write`, `LrAdminScreen`
  `lr_admin_access`) re-checks permissions.

- **Rail collapse.** `toggleSidebar()` toggles the `lr-sidebar-expanded` class on
  `document.body` and stores the preference in `localStorage` (`lr_sidebar`). First run
  expands the rail on screens ≥ 1280 px.

- **Lock.** `lock()` calls `pos.resetCashier()` then navigates to `LoginScreen`, and the
  rail hides itself while on `LoginScreen` (`isLogin()`).

- The browser tab title is set to `Uastasi POS`.

### 2.2 Topbar (`LrTopbarTitle`)

`LrTopbarTitle` replaces the navbar's plain title with an operational strip:

- **`title()`** — resolved per screen. Screens that already show their own heading
  (`ProductScreen`, `LrCatalogScreen`, `LrAdminScreen`, `LrEmployeeScreen`,
  `LrInventoryScreen`) return an empty string so the name is not duplicated; `LrToolsScreen`
  reads the module title from `LR_TOOL_SOURCES`; `FloorScreen` shows
  "Salón · comandero"; otherwise "La Recaída Bar".
- **`station()`** — "Comandero" vs "Cajero" derived from the cashier's POS role
  (`_role`, e.g. `supervised` → comandero) when `module_pos_hr` is enabled.
- **`occupancy()`** — only on `FloorScreen`: how many root tables currently hold orders
  (`N de M ocupadas`).
- **Clock / shift** — a 20 s timer refreshes `state.tick` and the shift elapsed label
  computed from `pos.session.start_at`.
- **Cash drawer pill** — every refresh reads `lr.pos.cash.drawer` for the current session
  (`state in ("open", "paused")`, limit 1). Shows `Gaveta: <empleado>`, or `Sin gaveta`
  with the `lr-topbar-warn` class when the session is open but no drawer is active. The
  model itself belongs to `la_recaida_employees`.

---

## 3. The order header and its guards

`LrOrderHeader` is the operational brain of the shell. It renders the account destination,
the order-type gate, the send/pay/split/print actions, and it holds the guards that keep an
account from being sent or charged without a destination.

### 3.1 Destination and type gate

An account has a **destination** when it has a table (`table_id`) or a real
`floating_order_name` set by the user. The automatic name assigned by `preSyncAllOrders`
(`tracking_number` or `pos_reference`) does **not** count (`lrIsAutoName`).

```mermaid
flowchart TD
    A["Account active on ProductScreen"] --> B{"lines and not refund and no table_id and no destination?"}
    B -- no --> Z["Carta unlocked"]
    B -- yes --> C["Type gate visible (modal card)"]
    C --> D{"Operator picks a preset"}
    D -- "Salón (identification none)" --> E["Clear floating name, apply preset, open FloorScreen"]
    D -- "Barra / Para llevar (identification name)" --> F["selectPreset asks client name"]
    F --> G{"Real destination set?"}
    G -- yes --> Z
    G -- no --> H["Clear auto name, revert to previous/default preset"]
    H --> C
    C --> I{"Account already sent to station?"}
    I -- yes --> J["Only pos manager, with mandatory reason"]
    J --> K["lr.pos.operation.lr_log_preset_override"]
    I -- no --> D
```

`lrNeedsTypeChoice()` / `lrNeedsDestination()` drive both the UI and the `PosStore` guards,
so the rule cannot be bypassed through keyboard, scanner, URL or RPC:

| Guard | Location | Effect |
| --- | --- | --- |
| `addLineToCurrentOrder` | `PosStore` patch | warns "Elige el tipo de pedido antes de tomar la comanda." and returns |
| `pay` | `PosStore` patch | blocks when the cashier cannot charge, or when the account lacks a destination |
| `PaymentScreen.setup` | prototype patch | same two rules when the operator reaches the payment screen by URL; redirects to `pos.defaultPage` or back to `ProductScreen` |
| `shouldSelectPreset` | `PosStore` patch | returns `false` so the native preset popup never fires; the gate replaces it |
| `ensureGuestCustomerCount` | `PosStore` patch | takes covers from `table.seats` instead of prompting |
| `setCashier` / `resetCashier` | `PosStore` patch | recompute `lrCanPay` and toggle `body.lr-no-pay` (CSS hides the native pay button, leaving only "Cobrar con PIN") |

### 3.2 Send to station ("Enviar comanda")

"Already sent" state is computed from three independent signals
(`lrOrderWasSent`): a line with `kds_sent_at` (loaded by `la_recaida_kds`), native
`prepLines`, or this device's own record in `sessionStorage` (`lr_sent_order_uuids`).
"Pending changes" come from the shared helpers in `comanda.js` (`pendingLines`,
`pendingQty`, `changedSinceSend`, `legendFromOrder`, `fillLegend`, `LR_SENT_LINES_KEY`,
`LR_SENT_CAP = 40`) — see the sibling page
[order guards and bills](la_recaida_branding_addon_order_guards_and_bills.md) for the
legend algorithm.

```mermaid
sequenceDiagram
    participant U as Operator
    participant H as LrOrderHeader / LrSalonCart
    participant S as PosStore
    participant O as ORM (pos.order)
    participant K as KDS stations

    U->>H: click "Enviar comanda"
    H->>H: sendable? (canSend and pendingChanges and not sending)
    H->>S: sendOrderInPreparationUpdateLastChange(order, byPassPrint true)
    S->>K: delta ticket per station
    H->>S: syncAllOrders(orders [order], force, throw)
    S->>O: write draft order and lines
    O-->>S: kds_sent_at / kds_station on saved lines
    H->>H: lrMarkSentLocally(order) stores legend + uuid in sessionStorage
    H-->>U: notification "Comanda enviada a barra y cocina."
    Note over H: on error, lrNotifyError shows title + hint and the legend is untouched
```

In Salon (`LrSalonCart`) a successful send also calls `pos.setOrder(null)`: the floor plan
becomes the visible screen again and the account stays open on its table.

### 3.3 Charge, print and split

- **`canPay()` / `payWithPin()`** — the payment role list (`cashier`, `manager`,
  `restrictive`) is resolved from `employee.lr_can_pay` when present, else from the POS
  `_role`. When the current cashier cannot charge, the header shows **"Cobrar con PIN"**,
  which asks `pos.selectCashier()` for an employee, validates the agent and, if it can pay,
  switches the session cashier and calls `pos.pay()`. The same rule is enforced server-side
  by `pos.order._lr_check_pay_role` (see
  [order guards and bills](la_recaida_branding_addon_order_guards_and_bills.md)).
- **`printBill()`** — prints through a separate browser window (`lrOpenBillWindow` +
  `lrBillDocument`) so viewing/saving the bill never depends on the printer and never
  mutates the order. Draft accounts are synchronised first and rendered by the
  `pos.order.lr_receipt` server method; non-draft accounts open the native
  `/pos/receipt/<id>` route. A blocked popup shows a readable `ConfirmationDialog`.
  On `PaymentScreen`, the header class is instantiated manually to reuse the same logic.
- **`openSplit()`** — available when the account has ≥ 2 units, the cashier has
  `accessRight.canSplitOrder` and `pos.config.lr_split_enabled` is true. The order is
  synchronised first, then the shell navigates to `LrSplitScreen` (owned by
  `la_recaida_pos_ops`).

### 3.4 Salon panels

| Component | Visible when | Purpose |
| --- | --- | --- |
| `LrSalonMenu` | `FloorScreen`, table open, not finalized, menu not hidden | Search + category chips + product grid to add lines; uses `pos.productsToDisplay`, `canAddProductToCurrentOrder`, `addLineToCurrentOrder` |
| `LrSalonCart` | `FloorScreen`, table open, not finalized | Only what was ordered: ± quantity, guest pill (`pos.setCustomerCount`), print bill, send comanda, close panel (`pos.setOrder(null)`) |
| `LrSalonAgenda` | `FloorScreen` with no table open | Reservation agenda for the selected service date |

Shared UI state `salonUi.menuHidden` survives navigation (persisted as
`lr_salon_menu_hidden`) so hiding the menu never closes the table. `qtyStr()` unwraps Odoo
20's `line.quantityStr` object (`{qtyStr, ...}`) to avoid rendering `[object Object]`;
`changeQty()` removes the line at zero.

`LrSalonAgenda` polls `pos.config.lr_reservations_data` every 120 s (short reservation
window) and writes the returned `tables` rows back onto the local `restaurant.table`
records (`lr_reservation_state`, `lr_reservation_label`, `lr_reservation_party_size`,
`lr_floor_state`, `lr_floor_state_note`). **"Sentar"** (`checkIn`) refuses a table that
already has an open account, then opens it through `pos.setTableFromUi(table)`, sets the
party size, registers the pending order and syncs. The backend side lives in
[table service](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_table_service.md).

### 3.5 Floor plan patches (`pos_shell.js`)

- `FloorPlanStore.prototype.init` applies the control-centre settings **before** the store
  reads `localStorage`, so the manager's choice wins over the tablet's local preference:
  `pos.config.lr_floor_view` → `storedFloorPlanStyle` (`kanban` / `grid`) and
  `pos.config.lr_theme` → the `lr-theme-light` class on `document.body`.
- `FloorScreen.prototype.resetTable` is overridden so the native `setOrder(null)` does not
  wipe the cart when returning to the plan with an open, unfinalized table: the order stays
  selected, is registered as pending when dirty, and `syncAllOrders()` is called.
  Native behaviour is kept when there is no table, the order is finalized, or the POS is in
  order-transfer mode.

Table tile state (`lrTableStatus`, `lrTableDot`, `lrTableTotal`, `lrTableMeta`,
`lrTableChecks`, `lrSetTableState`) is **computed** by
`la_recaida_pos_ops/static/src/js/floor_reservation.js`; the branding template only paints
it. This page therefore does not duplicate that logic.

---

## 4. In-POS tools screen (`LrToolsScreen`)

`LrToolsScreen` exists so the rail never abandons the cash session: it reads data straight
from the ORM into a simple table.

```mermaid
flowchart LR
    RAIL["LrSidebar rail click"] --> NAV["pos.navigate('LrToolsScreen', { module })"]
    NAV --> REG["pos_pages registry: route /pos/ui/{pos_config_id}/module/{string:module}"]
    REG --> SCR["LrToolsScreen"]
    SCR --> SRC{"LR_TOOL_SOURCES[module]"}
    SRC -->|inventario| Q1["stock.quant (internal locations, limit 300)"]
    SRC -->|personal| Q2["hr.employee.public (order name, limit 200)"]
    Q1 --> ROWS["searchRead via pos.data.orm (KeepLast)"]
    Q2 --> ROWS
    ROWS --> TABLE["Client-side filter on joined cells"]
```

- Each entry of `LR_TOOL_SOURCES` declares `title`, `hint`, `model`, `fields`, `domain`,
  `order`, `limit`, `empty` message, column labels and a `row(record)` mapper that returns
  `{ id, tone, cells }`. Adding a module means adding one entry.
- Requests go through `KeepLast`, so changing module mid-flight discards the stale answer;
  `onWillUpdateProps` reloads when the `module` prop changes and clears the search box.
- Unknown modules fall back to the `inventario` source; missing ORM access shows a readable
  error instead of an empty table; `back()` returns to `FloorScreen`.
- When the dedicated screens are installed, the rail opens `LrEmployeeScreen` /
  `LrInventoryScreen` instead (see
  [pos admin frontend screens](../la_recaida_pos_admin_addon/pos_admin_frontend_screens.md)).

---

## 5. Dependencies and integration points

| Dependency | Used for | Documentation |
| --- | --- | --- |
| `point_of_sale`, `pos_restaurant`, `pos_hr` | native components patched, `preset_id`, `floor_ids`, cashier selection | manifest `depends` |
| `la_recaida_pos_config` | `pos.config.lr_theme`, `lr_floor_view`, `group_lr_config_viewer` | [control center](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_config_addon/la_recaida_pos_config_control_center.md) |
| `la_recaida_pos_ops` | `lr_reservations_data`, `lr_table_set_state`, `lr.pos.operation.lr_log_preset_override`, `lr_split_enabled`, `lr_can_manage_tables`, floor tile helpers, `LrSplitScreen` | [split check](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_split_check.md), [operation audit](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_operation_audit_and_notices.md) |
| `la_recaida_employees` | `lr.pos.cash.drawer`, `hr.employee.lr_can_pay`, POS roles | [pos employee operations](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon/pos_employee_operations.md) |
| `la_recaida_kds` | `kds_sent_at`, `kds_station`, `prepLines` used to detect "already sent" | [KDS board and state](../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon/la_recaida_kds_addon_board_and_state.md) |
| `la_recaida_pos_admin` | `LrAdminScreen`, `LrInventoryScreen` targets | [pos admin backend models](../la_recaida_pos_admin_addon/pos_admin_backend_models.md) |
| branding siblings | `notify.js` (`lrNotifyError`), `comanda.js`, `catalog_screen.js` (`LrCatalogScreen`), `payment_feedback.js` | [readable feedback](la_recaida_branding_addon_readable_feedback.md), [catalog console](la_recaida_branding_addon_catalog_console.md) |

### RPC surface used by the shell

| Call | Purpose |
| --- | --- |
| `pos.order.lr_receipt(order_id)` | pre-bill HTML for a draft account |
| `pos.config.lr_reservations_data(config_id)` | reservation agenda + table states |
| `lr.pos.operation.lr_log_preset_override(order_id, reason)` | audited type change after sending |
| `lr.pos.cash.drawer` searchRead | cash-drawer pill in the topbar |
| `stock.quant` / `hr.employee.public` searchRead | `LrToolsScreen` data |

### Terminals, UI markers and QA

The shell exposes stable DOM markers used by the Playwright suite
(`qa/package.json`: `test:screens`, `test:inventario`, `test:personal`):

- `[data-lr-module="<key>"]` on every rail item
- `[data-lr-screen="tools"]` on `LrToolsScreen`
- class hooks on `document.body`: `lr-sidebar-expanded`, `lr-theme-light`, `lr-no-pay`

---

## 6. Design rules worth preserving

1. **The shell never replaces sale logic.** Navigation, labels and guards only; the state
   machines stay in `PosStore` and the native screens.
2. **No destination → no carta, no cobro.** `lrNeedsTypeChoice` / `lrHasDestination` are the
   single source of truth, reused by the UI, the `PosStore` patch and `PaymentScreen`.
3. **A sent account cannot be re-typed silently.** A POS manager must give a reason, which
   is logged in `lr.pos.operation` (`preset_override`).
4. **Storage failures are not fatal.** Every `localStorage`/`sessionStorage` access is
   wrapped: a locked store degrades to in-memory preferences.
5. **One title per screen.** Screens with their own heading return an empty topbar title.
6. **The floor plan is not edited on the tablet.** The `edit-plan` button is removed; tables
   are arranged in the backend.
7. **Branding does not compute table state.** `lrTable*` helpers live in
   `la_recaida_pos_ops`; the templates only render them.
