# POS Shell (`la_recaida_branding_addon_pos_shell`)

The **POS shell** sub-module of `la_recaida_branding` dresses Odoo's native Point of Sale as *La Recaída Bar*'s operating surface — sidebar module rail, topbar telemetry, order header with the "tipo de pedido" gate, the Salón (floor) menu/cart/agenda panels — **without replacing any native sales logic**.

It is *shell plus thin guards*: every component here renders chrome and orchestrates native `PosStore` methods. The actual business rules live server-side (see [la_recaida_pos_ops_addon](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md), [la_recaida_employees_addon](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md), [la_recaida_kds_addon](../../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md)) and the client-side patches only make the UI *reflect* those rules early, so a cashier sees a coherent terminal instead of a native Odoo screen in Spanish.

---

## Core components

| File | Exported symbols | Role |
|---|---|---|
| `static/src/js/pos_shell.js` | module-level patches | Injects the shell components into native `Chrome`, `Navbar`, `ProductScreen`, `TicketScreen`, `FloorScreen`; forces floor view / theme from `pos.config`; protects the selected table order on `resetTable()`. |
| `static/src/js/pos_sidebar.js` | `LrSidebar`, `LrTopbarTitle`, `LrOrderHeader`, `LrSalonMenu`, `LrSalonCart`, `LrSalonAgenda` | All shell OWL components **plus** the `PosStore` / `PaymentScreen` / `TicketScreen` guard patches. |
| `static/src/js/comanda.js` | `changedSinceSend`, `pendingLines`, `pendingQty`, `fillLegend`, `legendFromOrder`, `LR_SENT_LINES_KEY`, `LR_SENT_CAP` | Pure functions computing "what changed since the last expedition to station" from a per-device *legend* of sent quantities. |
| `static/src/xml/pos_shell.xml` | OWL templates `la_recaida_branding.Lr*` | Markup for the components above (registered in `point_of_sale._assets_pos` by `__manifest__.py`). |

Templates and CSS (`tokens.css`, `components.css`, `pos_shell.css`, `branding.css`, `notify.css`) are bundled by `__manifest__.py` into the `point_of_sale._assets_pos` asset bundle, so the whole shell loads with the POS app, not the backend.

---

## Architecture

```mermaid
flowchart TB
    subgraph native["Native Odoo POS (point_of_sale + pos_restaurant + pos_hr)"]
        CH["Chrome"]
        NB["Navbar"]
        PS["ProductScreen"]
        TS["TicketScreen"]
        FS["FloorScreen"]
        PAY["PaymentScreen"]
        STORE["PosStore"]
        FPS["FloorPlanStore"]
    end

    subgraph shelljs["pos_shell.js (patch injection)"]
        P1["components: LrSidebar -> Chrome"]
        P2["components: LrTopbarTitle -> Navbar"]
        P3["components: LrOrderHeader -> ProductScreen + TicketScreen"]
        P4["components: LrSalonMenu / LrSalonCart / LrSalonAgenda -> FloorScreen"]
        P5["FloorPlanStore.init: lr_floor_view + lr_theme"]
        P6["FloorScreen.resetTable: keep table order selected"]
    end

    subgraph comps["pos_sidebar.js components"]
        SB["LrSidebar"]
        TB["LrTopbarTitle"]
        OH["LrOrderHeader"]
        SM["LrSalonMenu"]
        SC["LrSalonCart"]
        SA["LrSalonAgenda"]
    end

    subgraph pure["comanda.js pure logic"]
        CH2["changedSinceSend"]
        PL["pendingLines / pendingQty"]
        LF["fillLegend / legendFromOrder"]
    end

    subgraph guards["PosStore / screen guard patches"]
        G1["shouldSelectPreset = false"]
        G2["addLineToCurrentOrder gated by type"]
        G3["pay gated by role + destination"]
        G4["PaymentScreen.setup redirect"]
        G5["setCashier / resetCashier -> lr-no-pay"]
        G6["TicketScreen.lrWasSent"]
    end

    P1 --> CH
    P2 --> NB
    P3 --> PS
    P3 --> TS
    P4 --> FS
    P5 --> FPS
    P6 --> FS

    CH --> SB
    NB --> TB
    PS --> OH
    TS --> OH
    FS --> SM
    FS --> SC
    FS --> SA

    SB -->|"navigate()"| STORE
    OH -->|"sendOrderInPreparation / pay / selectPreset"| STORE
    SC -->|"syncAllOrders / addLineToCurrentOrder"| STORE
    SA -->|"setTableFromUi"| STORE
    OH --> CH2
    SC --> CH2
    CH2 --> PL
    CH2 --> LF
    guards --> STORE
    guards --> PAY

    SB -->|"orgroup + lr.pos.cash.drawer search"| ORM["Odoo ORM (RPC)"]
    SA -->|"pos.config.lr_reservations_data"| ORM
    TB -->|"lr.pos.cash.drawer search"| ORM
    OH -->|"pos.order.lr_receipt"| ORM
    OH -->|"lr.pos.operation.lr_log_preset_override"| ORM
```

---

## `pos_shell.js` — injection and layout decisions

The module patches the native POS *in place*, so no screen is reimplemented:

```mermaid
flowchart LR
    A["pos.config.lr_floor_view"] -->|"value kanban or grid"| B["FloorPlanStore.init()"]
    B --> C["this.storedFloorPlanStyle = view"]
    D["pos.config.lr_theme"] -->|"light"| E["document.body.classList lr-theme-light"]
    F["document.body"] --> G["lr-sidebar-expanded (LrSidebar)"]
    F --> H["lr-no-pay (permission patch)"]
```

* **Floor view precedence.** `FloorPlanStore.init(pos)` runs *before* the store reads `localStorage`, so the manager's `lr_floor_view` setting beats the tablet's stored preference. Both values come from [PosConfig](../../pos_administration_and_configuration/la_recaida_pos_admin_addon.md) (`pos.config.lr_floor_view`, validated server-side to `kanban` or `grid`).
* **`FloorScreen.resetTable`.** The native implementation calls `setOrder(null)` on mount, which emptied the Salón cart as soon as the user returned to the floor plan. The patch keeps the order selected when it has a `table_id`, is not finalized and the POS is not in transfer mode; it then re-marks the order as pending (`addPendingOrder`) if dirty and calls `syncAllOrders()`.
* Table state labels (`lrTableStatus`, `lrTableTotal`, `lrTableMeta`) are **not** defined here — they come from `la_recaida_pos_ops/static/src/js/floor_reservation.js`. This module only paints them.

---

## `LrSidebar` — module rail

The rail replaces the native "apps" entry point with a fixed set of operating modules.

```mermaid
flowchart TB
    subgraph rail["LrSidebar rail (MODULES const)"]
        M1["comandas - Punto de venta (Venta)"]
        M2["cuentas - Cuentas (Venta)"]
        M3["carta - Carta y precios (Venta)"]
        M4["inventario - Inventario (Operacion)"]
        M5["personal - Personal (Operacion)"]
        M6["configuracion - Consola de encargado (Sistema)"]
    end

    M1 -->|"navigate ProductScreen"| PS["ProductScreen with floating order"]
    M2 --> TS["TicketScreen"]
    M3 --> CS["LrCatalogScreen"]
    M4 -->|"screen registered?"| INV["LrInventoryScreen"]
    M4 -->|"not installed"| TL["LrToolsScreen"]
    M5 -->|"screen registered?"| EMP["LrEmployeeScreen"]
    M5 -->|"not installed"| TL
    M6 -->|"canConfigure"| ADM["LrAdminScreen tab=resumen"]
```

Notable behaviours:

* **Permission gating** — `configuracion` is only listed when `user.hasGroup()` succeeds for any of `base.group_system`, `la_recaida_pos_config.group_lr_config_viewer`, `point_of_sale.group_pos_manager`. Failures are swallowed (`catch(() => {})`), so a broken RPC simply hides the module instead of breaking the rail.
* **Active module resolution** — driven by the current router screen, not by stored state: `FloorScreen`/`ProductScreen` → `comandas`, `LrCatalogScreen` → `carta`, `LrAdminScreen` → `configuracion`, `LrEmployeeScreen` → `personal`, `LrInventoryScreen` → `inventario`, `TicketScreen` → `cuentas`. This is the "module fusion" rule: the floor plan is a view *of* Punto de venta, not its own module.
* **Legacy key normalization** — stored values `mesas`, `impresion` and `caja` collapse to `comandas` on load, so old tablets do not lose their place after an update.
* **Counter entry point** — clicking `comandas` **never** drags a table order into the counter: if the current order is a table order, it resumes an open floating (non-table) draft or creates a new order. The type gate then re-asks Salón / Barra / Para llevar.
* **Gated navigation to optional screens** — `personal` and `inventario` check `pos.router.registeredScreens()` and fall back to `LrToolsScreen` (owned by [la_recaida_branding_addon_pos_screens](la_recaida_branding_addon_pos_screens.md)) when the richer screen is not installed.
* **Operator lock** — the PIN button calls `pos.resetCashier()` then navigates to `LoginScreen`; the PIN interaction itself is enhanced in [la_recaida_branding_addon_readable_errors](la_recaida_branding_addon_readable_errors.md).
* **Storage hardening** — `lrSessionGet` / `lrSessionSet` wrap `sessionStorage` in `try/catch`, and the `localStorage` read for `lr_sidebar` is also guarded. A blocked storage (private mode, tablet MDM policy) must not throw during bundle import.
* `document.title` is set to `Uastasi POS` on setup.

---

## `LrTopbarTitle` — topbar telemetry

Rendered inside the native `Navbar`; refreshes on a **20 s** timer (`onWillUnmount` clears it).

| Element | Source | Notes |
|---|---|---|
| Screen title | `title()` map over the router screen | Screens with their own header (`ProductScreen`, `LrCatalogScreen`, `LrAdminScreen`, `LrEmployeeScreen`, `LrInventoryScreen`) return `""` so the name appears once. `LrToolsScreen` takes its title from `LR_TOOL_SOURCES[module].title`. |
| Station badge | `pos.accessRight.cashier._role` + `pos.config.module_pos_hr` | `supervised` → *Comandero*, anything else → *Cajero*. Hidden when `pos_hr` is off. |
| Occupation pill | `pos.getActiveOrdersOnTable(t)` over root tables | Only on `FloorScreen`: `"N de M ocupadas"`. |
| Clock + shift age | `Date.now()` and `pos.session.start_at` | `start_at` is parsed as UTC (`replace(" ", "T") + "Z"`); negative or NaN elapsed renders nothing. |
| Cash drawer pill | `orm.searchRead("lr.pos.cash.drawer", [session_id, state in (open, paused)], limit 1)` | `Sin gaveta` in warning tone when the session is open but no drawer is active; the pill is suppressed entirely when the session is not `opened`. |

---

## `LrOrderHeader` — order header, type gate and actions

The header is injected into both `ProductScreen` and `TicketScreen`, so the right-hand panel always shows destination, order label, guests and the action row.

### Destination model

```mermaid
flowchart TB
    O["pos.order"] --> A{"has table_id?"}
    A -->|"yes"| D1["Destination = Mesa N"]
    A -->|"no"| B{"floating_order_name present?"}
    B -->|"no"| D2["Nueva cuenta (no destination)"]
    B -->|"yes"| C{"is it the auto name?"}
    C -->|"tracking_number or pos_reference"| D2
    C -->|"real customer name"| D3["Destination = name"]
```

* `lrIsAutoName()` explicitly rejects the opaque name that `preSyncAllOrders` assigns on sync — the UI must never present it as a customer.
* `lrNeedsDestination(order)` = order has lines and is not a refund.
* `lrNeedsTypeChoice(order)` = not finalized, not a refund, no table, no real destination. This is the "type gate".
* `lrClearFloatingName()` writes `floating_order_name = ""` over RPC when the order is already synced, otherwise mutates the local record.

### Type gate (Salón / Barra / Para llevar)

`PosStore.shouldSelectPreset()` is patched to `false` so the native preset popup never appears; the gate component takes over. The gate is **mandatory** on a new order without destination (`needsTypeChoice()`) and can be reopened manually via the current-type button (`showTypes()` hides it on tables, finalized orders and inside `TicketScreen`).

```mermaid
sequenceDiagram
    participant U as Operador
    participant G as LrOrderHeader (choosePreset)
    participant P as PosStore
    participant O as lr.pos.operation

    U->>G: click preset
    G->>G: already same preset? close gate unless name is missing
    G->>G: lrOrderWasSent(order)?
    alt order already sent to station
        G->>U: require group_pos_manager
        G->>U: TextInputPopup for mandatory reason
    end
    G->>P: lrClearFloatingName() when name must be cleared
    G->>P: selectPreset(preset, order, false)
    P-->>G: order (may have been transferred to another open check)
    alt preset needs a name and none was captured
        G->>P: revert to previous preset (or default)
    end
    alt override reason captured
        G->>O: lr_log_preset_override(order id, reason)
    end
    G->>G: Salón -> navigate FloorScreen, Barra/Para llevar -> unlock menu
```

Presets are ordered by the business sequence `Salón`, `Barra`, `Para llevar` (any extra preset keeps m2m order at the end). Re-selecting `Salón` on an order with no table navigates straight to the floor plan.

### Action row

| Button | Guard | Effect |
|---|---|---|
| **Mesas** | `showTables()` — on `ProductScreen`, tables exist, and order is empty or already has a table | `navigate("FloorScreen")`. Hidden when a floating order already has lines, so the check is not left loose. |
| **Imprimir cuenta** | `showBill()` — lines present, not `cancel`, screen is neither `FloorScreen` nor `TicketScreen` | Draft: `syncAllOrders(force)` then `pos.order.lr_receipt` → rendered in a popup window. Paid/done: opens `/pos/receipt/<id>?company_id=<id>`. Popup blocked → `ConfirmationDialog` explaining how to allow popups. |
| **Cobrar** | `showPay()` — lines present, not finalized | `pos.pay()` when `lrCanPay(pos)`, otherwise the button flips to *Cobrar con PIN* and `payWithPin()` runs. |
| **Dividir** | `canSplit()` — Σ line qty ≥ 2, `accessRight.canSplitOrder`, `config.lr_split_enabled` | Syncs the order, then `navigate("LrSplitScreen", { orderUuid })` (split UI in [la_recaida_pos_ops_addon](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md)). |
| **Enviar comanda** | `sendable()` — `canSend()` and `pendingChanges()` | See below. |

`payWithPin()` opens `pos.selectCashier()` (native PIN popup from `pos_hr`), rejects the employee when `lrCanPayEmployee(employee)` is false, otherwise `setCashier()` and `pay()`.

### Send comanda

```mermaid
sequenceDiagram
    participant U as Operador
    participant H as LrOrderHeader / LrSalonCart
    participant C as comanda.js
    participant P as PosStore
    participant S as Servidor

    U->>H: Enviar comanda
    H->>C: changedSinceSend(order, legend)
    C-->>H: true (new or increased lines, or cancellations)
    H->>P: sendOrderInPreparationUpdateLastChange(order, byPassPrint)
    P->>S: syncAllOrders(orders, force, throw)
    S-->>P: kds_sent_at stamped lines
    H->>H: lrMarkSentLocally(order)
    H->>U: notification "Comanda enviada a barra y cocina."
    Note over H,S: On error: lrNotifyError with hint that only new lines print
```

`LrSalonCart.sendComanda()` is identical except that it ends with `pos.setOrder(null)`, returning the operator to the floor plan while the check stays open on its table.

---

## `comanda.js` — the sent-lines legend

Native `missingRecursive` discards records that already exist during sync, so a freshly sent line does not carry `kds_sent_at` in local memory. The device therefore keeps a **legend** of *sent quantity per line uuid*, keyed by order uuid, in `sessionStorage` under `LR_SENT_LINES_KEY` (`lr_sent_order_lines`), capped at `LR_SENT_CAP = 40` orders.

```mermaid
flowchart TB
    subgraph legend["Legend state per order uuid"]
        L1["{ line uuid: qty sent }"]
    end

    L1 --> N["needsSend(line, legend)"]
    N -->|"qty <= 0 or kds_station === false"| NO["false (never sent / Sin comanda)"]
    N -->|"uuid not in legend"| S1["!line.kds_sent_at"]
    N -->|"uuid in legend"| S2["qty > sent"]

    N --> PL["pendingLines()"]
    PL --> PQ["pendingQty() = sum(qty - sent)"]

    L1 --> CS["changedSinceSend()"]
    CS -->|"pendingLines not empty"| T["true"]
    CS -->|"legend uuid missing or qty decreased"| T
    CS -->|"otherwise"| F["false"]

    L1 --> FL["fillLegend(order, legend)"]
    FL -->|"server line has kds_sent_at"| FL2["adopt server qty and persist"]

    LO["legendFromOrder(order)"] --> L1N["only lines with uuid, kds_station !== false, qty > 0 and course fired"]
```

Rules worth knowing when extending this:

* **Station-less products never queue.** A line with `kds_station === false` ("Sin comanda") is excluded from pending computation, so it can never keep the send button armed.
* **Unfired courses stay pending.** `courseFired(line)` returns false when `line.course_id` exists and `fired` is false; `legendFromOrder()` therefore leaves those lines out of the legend — they are the next comanda.
* **Decreases count as changes.** `changedSinceSend()` also returns true when a legend entry no longer has a matching line or the quantity dropped, because that means a partial cancellation must be printed.
* The "already sent" badge additionally accepts native `prepLines` and a local `lr_sent_order_uuids` set (see `lrOrderWasSent`), because the KDS signal can lag.

---

## Salón panels (`FloorScreen`)

Three components are injected into `FloorScreen` and are all mutually exclusive by their `visible()` predicates:

| Component | Visible when | Purpose |
|---|---|---|
| `LrSalonAgenda` | `FloorScreen` and no table order is open | Reservations agenda for the selected service date. |
| `LrSalonMenu` | `FloorScreen`, an open table order, not finalized, and the menu is not hidden | Product catalogue panel (search, top-level categories, `pos.productsToDisplay`). |
| `LrSalonCart` | `FloorScreen` and an open table order not finalized | Only what the guest ordered: qty ±, total, send comanda, print bill. **Never charges and never navigates to Punto de venta.** |

### Cart specifics

* `qtyStr(line)` unwraps Odoo 20's `quantityStr` object (`line.quantityStr?.qtyStr ?? line.getQuantity()`), otherwise templates render `[object Object]`.
* `changeQty(line, delta)` removes the line when the quantity reaches 0, otherwise `line.setQuantity()`.
* `setGuests()` delegates to `pos.setCustomerCount()`; opening a table presets the guest count from `table.seats` (see `ensureGuestCustomerCount` patch).
* `toggleMenu()` flips a module-level `salonUi` proxy and persists `lr_salon_menu_hidden`; hiding the menu never closes the table.
* `printBill()` mirrors the header behaviour (sync + `lr_receipt` + popup window).

### Agenda specifics

```mermaid
sequenceDiagram
    participant A as LrSalonAgenda
    participant C as pos.config (server)
    participant P as PosStore

    A->>C: orm.call("pos.config", "lr_reservations_data", [config.id])
    C-->>A: { tables: [...], reservations: [...] }
    A->>A: applyTableStates(rows) -> writes lr_reservation_* / lr_floor_state on restaurant.table models
    Note over A: reload every 120 s, or on demand with the refresh button
    A->>P: checkIn(reservation) -> setTableFromUi(table)
    P-->>A: order on that table
    A->>P: setCustomerCount(party_size) + addPendingOrder + syncAllOrders
```

* The reservation window is short, so table card data is refreshed client-side from the payload; local POS data was loaded at session start.
* `checkIn()` refuses when the table already has an unfinalized order, and guards against double-click with `state.checkingId`.
* Agenda-only helpers such as `lrRawNow` live in the ops module (`floor_reservation.js`) — this module consumes the computed fields, never the clock.
* Server-side reservation validation, cancellation and no-show live in `pos.config` ([la_recaida_pos_ops_addon](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md)); the agenda is read-only apart from seating.

---

## `PosStore`, `TicketScreen` and `PaymentScreen` patches

All the guard patches share one design rule: **the UI refuses early and explains, the server enforces**. Each client check has a server twin (see the cross-reference table below).

```mermaid
flowchart TB
    subgraph client["Client guards (pos_sidebar.js)"]
        A1["shouldSelectPreset() = false"]
        A2["ensureGuestCustomerCount(): seats, once"]
        A3["addLineToCurrentOrder(): blocked by type gate"]
        A4["pay(): blocked by role and by missing destination"]
        A5["PaymentScreen.setup(): same two guards by URL"]
        A6["setCashier / resetCashier -> body.lr-no-pay"]
        A7["TicketScreen.lrWasSent(order)"]
    end

    subgraph server["Server counterparts"]
        B1["pos.order._lr_check_pay_role()"]
        B2["hr.employee.lr_can_pay capability"]
        B3["lr.pos.operation.lr_log_preset_override()"]
        B4["pos.config.lr_reservations_data()"]
        B5["pos.order.lr_receipt()"]
    end

    A4 --> B1
    A4 --> B2
    A5 --> B1
    A7 --> B5
    A1 --> B3
```

* **Pay permission** — `LR_PAY_ROLES = ["cashier", "manager", "restrictive"]`. `lrCanPayEmployee()` prefers the effective capability `employee.lr_can_pay` (loaded by `la_recaida_employees._load_pos_data_fields`) and falls back to `employee._role`. `lrApplyPayPermission()` toggles the `lr-no-pay` body class, which CSS uses to remove the native payment button from the DOM — so the only way to charge from a comandero is the PIN path, which switches the cashier.
* **Destination guard on `pay()` and on `PaymentScreen.setup()`** — a check without table or real name cannot be charged even by typing the URL; `setup()` redirects back to `ProductScreen`. Refunds (`order.isRefund`) are exempt.
* **`ensureGuestCustomerCount()`** sets `customer_count` from `table.seats` once per order (`order.uiState.guestSetted`) and only for unsynced table orders — the operator adjusts it later from the cart pill.
* `TicketScreen.lrWasSent(order)` exposes `lrOrderWasSent()` so the accounts list can render the "Enviada" badge (template lives in the branding asset bundle; see [la_recaida_branding_addon_order_pay_role_and_receipts](la_recaida_branding_addon_order_pay_role_and_receipts.md) for the `pos.order` side).
* `PaymentScreen.printBill()` is overridden to delegate to a throwaway `LrOrderHeader` instance, reusing the same receipt pipeline instead of duplicating it.

---

## Persistence keys

| Key | Store | Written by | Meaning |
|---|---|---|---|
| `lr_sidebar` | `localStorage` | `toggleSidebar()` | `expanded` / `collapsed`; default is expanded on viewports ≥ 1280 px. |
| `lr_active_module` | `sessionStorage` | `_setModule()` | Last rail module, normalized on read. |
| `lr_sent_order_lines` | `sessionStorage` | `lrSaveLegends()` | Legend `{ order uuid: { line uuid: qty } }`, trimmed to the last `LR_SENT_CAP` orders. |
| `lr_sent_order_uuids` | `sessionStorage` | `lrMarkSentLocally()` | Orders sent from this device, used for the "Enviada" badge. |
| `lr_salon_menu_hidden` | `sessionStorage` | `toggleMenu()` | `1` when the Salón menu panel is collapsed. |

Every access goes through a `try/catch` helper (`lrSessionGet` / `lrSessionSet` or an inline guard): a locked-down browser degrades to in-memory preferences instead of throwing.

---

## Dependencies and neighbouring modules

```mermaid
flowchart LR
    SHELL["pos_shell (this module)"]
    SHELL --> BRAND["la_recaida_branding core<br/>manifest, assets, tokens, notify, utils"]
    SHELL --> CAT["catalog_backoffice<br/>LrCatalogScreen, pos.config settings"]
    SHELL --> SCREENS["pos_screens<br/>LrToolsScreen + LR_TOOL_SOURCES"]
    SHELL --> ERR["readable_errors<br/>login_pin, notify, payment_feedback"]
    SHELL --> OPS["la_recaida_pos_ops<br/>reservations, split, table state, lr.pos.operation"]
    SHELL --> EMP["la_recaida_employees<br/>lr_can_pay, roles, cash drawer"]
    SHELL --> KDS["la_recaida_kds<br/>kds_station, kds_sent_at, courses"]
    SHELL --> ADMIN["la_recaida_pos_admin<br/>lr_theme, lr_floor_view, LrAdminScreen"]
    SHELL --> CFG["la_recaida_pos_config<br/>menu filtering, config export"]
```

| Dependency | What the shell consumes |
|---|---|
| `la_recaida_branding` | Asset bundle registration (`__manifest__.py`), `tokens.css` / `pos_shell.css`, `lrNotifyError`, `errorMessage`, `LrGlyph` template. |
| [catalog_backoffice](la_recaida_branding_addon_catalog_backoffice.md) | `pos.config.lr_*` settings and `LrCatalogScreen` route used by the rail. |
| [pos_screens](la_recaida_branding_addon_pos_screens.md) | `LR_TOOL_SOURCES` (topbar titles and the fallback tool screen). |
| [readable_errors](la_recaida_branding_addon_readable_errors.md) | PIN login screen behaviour and error copy used by every `catch` in this module. |
| [order_pay_role_and_receipts](la_recaida_branding_addon_order_pay_role_and_receipts.md) | `pos.order.lr_receipt`, `lr_check_label`, and the server-side pay-role guard the client mirrors. |
| [la_recaida_pos_ops_addon](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md) | `lr.pos.operation.lr_log_preset_override`, `pos.config.lr_reservations_data`, `lr_split_enabled`, `LrSplitScreen`, table state fields. |
| [la_recaida_employees_addon](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md) | `hr.employee.lr_can_pay`, role presets, `lr.pos.cash.drawer` read by the topbar. |
| [la_recaida_kds_addon](../../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md) | `kds_station`, `kds_sent_at`, `course_id.fired` — the fields the legend is built from. |
| [la_recaida_pos_admin_addon](../../pos_administration_and_configuration/la_recaida_pos_admin_addon.md) | `lr_theme`, `lr_floor_view`, `LrAdminScreen` (`tab: resumen`) and `LrInventoryScreen`. |
| [la_recaida_pos_config_addon](../../pos_administration_and_configuration/la_recaida_pos_config_addon.md) | Menu availability filtering (`lrMenuIsCurrent`) and configuration export/import surfaced through the rail. |
| [la_recaida_audit_addon](../../audit_compliance_and_quality_assurance/la_recaida_audit_addon.md) | Audit of the operational actions the shell triggers (`lr.pos.operation` is audited). |

---

## Verification

* `scripts/ui_check.sh` (`working_dir=repo`) guards the CSS side of the shell: `extra-addons/la_recaida_branding/static/src/css/pos_shell.css` must contain no literal colours (everything comes from `tokens.css`) and must not re-declare `--lr-*` screen variables. `!important` usage is reported, not enforced.
* `qa/package.json` (`working_dir=repo`) exposes the Playwright suites that exercise the shell end to end — `test:screens` covers the rail/panel layout, `test:writes` covers charging and splitting flows that the `pay()` / `openSplit()` guards gate.
* `__manifest__.py` registers `la_recaida_branding/static/tests/tours/*` in `web.assets_tests`, so the OWL tours run with the standard test bundle.
* Manual smoke path: open a table → add from `LrSalonMenu` → send comanda → confirm the floor plan returns with the check still open → reopen the table and confirm `LrSalonCart.pendingChanges()` is `false` (nothing to re-send) until a line changes.

---

## Design notes and gotchas

1. **`kds_station` is server-computed.** A newly captured line has no `kds_station`, which is treated as "pending"; `false` means "Sin comanda" and is excluded. Do not derive it on the client.
2. **The legend is per device and per session.** Two tablets working the same table keep independent legends; the server's `kds_sent_at` is adopted through `fillLegend()` on the next sync, which is what heals the divergence.
3. **Never treat the auto-generated name as a destination.** `lrIsAutoName()` exists because `preSyncAllOrders` writes `tracking_number` / `pos_reference` into `floating_order_name`; forgetting this check re-creates the "orphan tab" bug the destination rule was introduced to fix.
4. **`lrOrderWasSent()` is a heuristic union.** `kds_sent_at`, native `prepLines` and the local uuid set are checked in that order; only the union makes the "already sent" badge reliable across sync latency.
5. **Renaming `lr_no_pay` requires a CSS change.** `body.lr-no-pay` is the mechanism that hides the native pay button; the class name is a contract between `pos_sidebar.js` and the POS stylesheet.
6. **Salón never charges.** `LrSalonCart` deliberately has no pay affordance; adding one would break the role model enforced by [la_recaida_branding_addon_order_pay_role_and_receipts](la_recaida_branding_addon_order_pay_role_and_receipts.md) and `la_recaida_employees`.
7. **Module rail ids appear in `data-lr-module`.** Automated checks (and the Playwright specs) select rail items by that attribute; changing a `key` in `MODULES` breaks them.

See the parent page [la_recaida_branding_addon](../la_recaida_branding_addon.md) for the add-on overview and [web_ui_foundation_and_pos_brand_experience](../../web_ui_foundation_and_pos_brand_experience.md) for the surrounding UI module.
