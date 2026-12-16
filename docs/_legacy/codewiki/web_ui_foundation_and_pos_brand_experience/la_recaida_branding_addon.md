# la_recaida_branding_addon

`la_recaida_branding` (version `20.0.2.23.0`) is the **visual identity and POS shell foundation** of the La Recaída Bar stack. It is the lowest layer of the `web_ui_foundation_and_pos_brand_experience` module: every other `la_recaida_*` add-on renders its screens *inside* the shell defined here, and every module delegates its "is this user a POS manager?" question to the single authority this add-on exposes (`res.users.lr_is_pos_manager`).

The add-on owns four responsibilities:

| Responsibility | Where it lives |
| --- | --- |
| Branding, typography, dark/light tokens and CSS bundles | `__manifest__.py` asset bundles, `static/src/css/*` |
| POS module rail (shell), screen title, order header, Salón panels | `static/src/js/pos_sidebar.js`, `pos_shell.js` |
| Catalog ("Carta y precios") screen + its server-side CRUD API | `catalog_screen.js` ↔ `models/pos_config.py` |
| Legible cashier-facing notifications, receipts and pay-role guard | `notify.js`, `models/pos_order.py` |

It is intentionally **not** an accounting, inventory or audit module: it patches the native Odoo 20 Point of Sale, it does not replace its sale logic.

---

## 1. Position in the system

```mermaid
flowchart LR
    subgraph Foundation["web_ui_foundation_and_pos_brand_experience"]
        branding["la_recaida_branding<br/>(this module)"]
        dark["web_dark_mode"]
        resp["web_responsive"]
    end

    subgraph Admin["pos_administration_and_configuration"]
        posadmin["la_recaida_pos_admin"]
        poscfg["la_recaida_pos_config"]
        posstd["la_recaida_pos_standard"]
    end

    subgraph Ops["pos_service_operations_and_workforce_controls"]
        posops["la_recaida_pos_ops"]
        emp["la_recaida_employees"]
    end

    subgraph Inventory["inventory_management_and_kitchen_fulfillment"]
        inv["la_recaida_inventory"]
        kds["la_recaida_kds"]
    end

    subgraph Audit["audit_compliance_and_quality_assurance"]
        audit["la_recaida_audit"]
    end

    branding --> posadmin
    branding --> posops
    branding --> emp
    branding --> poscfg
    branding --> kds
    branding --> inv
    branding --> audit
    emp --> branding
    posops --> branding
    posadmin --> branding
```

Dependency direction, explained:

- **Outbound (branding → others)**: the shell registers the module rail, so the screens of `la_recaida_pos_admin` (`LrAdminScreen`, `LrInventoryScreen`), `la_recaida_pos_ops` (`LrSplitScreen`) and `la_recaida_employees` (`LrEmployeeScreen`) must exist for the rail entries to resolve. The rail *degrades gracefully*: if a screen is not registered on the router it falls back to `LrToolsScreen` (see [la_recaida_branding_addon_pos_shell](la_recaida_branding_addon/la_recaida_branding_addon_pos_shell.md), `LrSidebar.go`).
- **Inbound (others → branding)**: sibling add-ons import the shared JS helpers (`utils.js`, `notify.js`, `comanda.js`) and call the server helpers `res.users.lr_is_pos_manager` and `lr_day_bounds`. The manifest declares no dependency on them, so branding must never import from a sibling — the contract is one-way.

Related pages: [web_ui_foundation_and_pos_brand_experience](../web_ui_foundation_and_pos_brand_experience.md) ·
[web_dark_mode_addon](web_dark_mode_addon.md) · [web_responsive_addon](web_responsive_addon.md) ·
[la_recaida_pos_admin_addon](../pos_administration_and_configuration/la_recaida_pos_admin_addon.md) ·
[la_recaida_employees_addon](../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md) ·
[la_recaida_pos_ops_addon](../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md) ·
[la_recaida_kds_addon](../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md)

---

## 2. Architecture overview

The add-on is split in two symmetrical halves that talk to each other only through RPC methods on `pos.config` and `pos.order`.

```mermaid
flowchart TB
    subgraph Client["POS frontend (point_of_sale._assets_pos)"]
        shell["pos_shell.js<br/>patch Chrome/Navbar/ProductScreen/FloorScreen"]
        sidebar["pos_sidebar.js<br/>LrSidebar, LrTopbarTitle,<br/>LrOrderHeader, LrSalonMenu/Cart/Agenda"]
        screens["catalog_screen.js / tools_screen.js<br/>LrCatalogScreen, LrToolsScreen"]
        comanda["comanda.js<br/>pending/sent legend"]
        notify["notify.js<br/>lrNotify, lrExplainError"]
        utils["utils.js<br/>errorMessage, initial, SW guard"]
        surface["payment_feedback.js / login_pin.js<br/>cash & PIN surfaces"]
    end

    subgraph Server["Odoo backend (models/)"]
        cfg["pos.config<br/>lr_catalog_data / lr_catalog_save / lr_catalog_archive"]
        order["pos.order<br/>_lr_check_pay_role, lr_receipt"]
        prod["product.template<br/>lr_pos_archived"]
        users["res.users<br/>lr_is_pos_manager"]
        dates["lr_dates.lr_day_bounds"]
    end

    sidebar --> comanda
    sidebar --> notify
    sidebar --> utils
    screens --> utils
    screens --> cfg
    surface --> utils
    notify --> utils
    cfg --> users
    order --> users
    order --> cfg
    sidebar --> order
```

### 2.1 Server side (Python)

| File | Component | Role |
| --- | --- | --- |
| `models/res_users.py` | `ResUsers.lr_is_pos_manager` | Single authority for "encargado" (`point_of_sale.group_pos_manager` or `base.group_system`). No `la_recaida_*` module redefines it. |
| `models/pos_config.py` | `PosConfig.lr_catalog_*` | Validated CRUD for the Cartas screen: manager-only writes, per-company product checks, barcode uniqueness, 2 MB image cap, default sale tax on create, archive/reactivate guard. |
| `models/pos_order.py` | `PosOrder` | Pay-role guard on `create`/`write` of `payment_ids`; `lr_receipt()` renders the pre-cuenta (draft) or delegates to the fiscal receipt (paid). `PosOrderReceiptPrint` exposes the manager flag the POS asks for without leaking user lists. |
| `models/product_template.py` | `ProductTemplate.lr_pos_archived` | Flag that lets archived products be *listed and reactivated* from the POS catalog. |
| `models/lr_dates.py` | `lr_day_bounds` | Shared helper converting local `[start, end)` day limits into naive UTC for Odoo `Datetime` fields (used by `la_recaida_employees` for attendance/sales day bounds). |

### 2.2 Client side (OWL / Odoo 20)

| File | Responsibility |
| --- | --- |
| `pos_shell.js` | Patches `Chrome`, `Navbar`, `ProductScreen`, `TicketScreen`, `FloorScreen` and `FloorPlanStore.init` to inject the shell, the order header and the Salón panels; applies `lr_floor_view` / `lr_theme` from `pos.config`. |
| `pos_sidebar.js` | The actual OWL components: module rail, topbar title (clock, shift, cash-drawer pill, table occupancy), order header (type gate, bill, pay, split, send comanda), Salón menu/cart/agenda, plus `PosStore` guards. |
| `catalog_screen.js` | `LrCatalogScreen` — full CRUD UI over `pos.config.lr_catalog_*`. |
| `tools_screen.js` | `LrToolsScreen` — read-only stock (`stock.quant`) and staff (`hr.employee.public`) listings used as fallbacks when a module screen is absent. |
| `comanda.js` | Pure logic computing which lines are still pending, the pending quantity delta and whether the order changed since the last send. |
| `notify.js` | `lrNotify` / `lrNotifyError` / `lrExplainError` — turns server errors into bar language with title, reason and fix, and registers Odoo `error_handlers`. |
| `utils.js` | `errorMessage`, `toInt`, `initial` and the service-worker registration guard that keeps the POS usable on untrusted certificates. |
| `payment_feedback.js` | Patch so change is always displayed positive and the confirmation screen shows received cash and change. |
| `login_pin.js` | Patch to the PIN screen: direct PIN field, Enter submit and a touch submit button for tablets. |

---

## 3. Packaging: manifest and asset bundles

`extra-addons/la_recaida_branding/__manifest__.py` declares `depends: ["point_of_sale", "pos_restaurant", "pos_hr", "l10n_mx", "stock", "hr"]` and distributes the frontend across four bundles:

```mermaid
flowchart LR
    manifest["__manifest__.py"]
    manifest --> tests["web.assets_tests<br/>static/tests/tours/*"]
    manifest --> backend["web.assets_backend<br/>css/backend.css"]
    manifest --> frontend["web.assets_frontend<br/>css/fonts.css, login.css"]
    manifest --> pos["point_of_sale._assets_pos<br/>css tokens/components/notify/branding/pos_shell<br/>xml templates + all js modules"]
    manifest --> cdisp["point_of_sale.customer_display_assets<br/>css tokens/components/branding"]
    manifest --> data["data: views/lr_actions.xml,<br/>pos_title_views.xml, pos_receipt_views.xml"]
```

Notes that matter when maintaining the module:

- **Load order is significant.** Inside `point_of_sale._assets_pos`, `utils.js` is listed first and `pos_shell.js` / `login_pin.js` last, so the shared helpers exist before the patches run and `utils.js` executes before `point_of_sale/main.js` calls `navigator.serviceWorker.register()`.
- `views/pos_title_views.xml` replaces the browser title with **"Uastasi POS"**, which `LrSidebar.setup()` also sets via `document.title`.
- `views/pos_receipt_views.xml` exposes the server action **"Imprimir cuenta"** (`pos.order.lr_receipt()`) in the backend list/form of `pos.order`.
- `views/lr_actions.xml` keeps two legacy backend links (`lr-inventario`, `lr-personal`); the POS rail no longer uses them.
- The add-on is mounted into Odoo through `./extra-addons:/mnt/extra-addons` in [docker-compose.yml](../../docker-compose.yml); `config/odoo-entrypoint.sh` only injects the master password and does not affect add-on loading.

---

## 4. Sub-modules

| Sub-module page | Scope | Core files |
| --- | --- | --- |
| [la_recaida_branding_addon_catalog_backoffice](la_recaida_branding_addon/la_recaida_branding_addon_catalog_backoffice.md) | Manager authority (`res.users.lr_is_pos_manager`), the `pos.config.lr_catalog_*` API, the `product.template.lr_pos_archived` flag and the manifest/bundle layout | `models/pos_config.py`, `models/product_template.py`, `models/res_users.py`, `__manifest__.py` |
| [la_recaida_branding_addon_order_pay_role_and_receipts](la_recaida_branding_addon/la_recaida_branding_addon_order_pay_role_and_receipts.md) | Server-side pay-role enforcement on `pos.order`, pre-cuenta / fiscal receipt rendering, `lr_day_bounds` | `models/pos_order.py`, `models/lr_dates.py`, `models/__init__.py` |
| [la_recaida_branding_addon_pos_shell](la_recaida_branding_addon/la_recaida_branding_addon_pos_shell.md) | The POS shell: module rail, topbar, order header with type gate, Salón menu/cart/agenda, `PosStore` guards and the comanda legend | `static/src/js/pos_sidebar.js`, `pos_shell.js`, `comanda.js` |
| [la_recaida_branding_addon_pos_screens](la_recaida_branding_addon/la_recaida_branding_addon_pos_screens.md) | In-POS screens registered on `pos_pages`: catalog editor and read-only tool listings | `static/src/js/catalog_screen.js`, `tools_screen.js` |
| [la_recaida_branding_addon_readable_errors](la_recaida_branding_addon/la_recaida_branding_addon_readable_errors.md) | Cashier-facing notifications, RPC error explanation and error handlers, shared utils and the small payment/PIN surface patches that depend on them | `static/src/js/notify.js`, `utils.js`, `payment_feedback.js`, `login_pin.js` |

---

## 5. Core behavioural contracts

These are the invariants other modules (and the QA suite) rely on. They are described in detail in the sub-module pages; they are summarised here because they cut across files.

### 5.1 Single manager authority

```mermaid
flowchart TD
    ask["Any la_recaida_* module needs 'is encargado?'"]
    ask --> authority["res.users.lr_is_pos_manager()"]
    authority --> g1{"has_group<br/>point_of_sale.group_pos_manager?"}
    authority --> g2{"has_group<br/>base.group_system?"}
    g1 -->|yes| allow["True"]
    g2 -->|yes| allow
    g1 -->|no| g2
    g2 -->|no| deny["False"]
```

`base.group_system` is the deliberate "break glass" path. Every other add-on (`la_recaida_pos_admin`, `la_recaida_pos_config`, `la_recaida_employees`, `la_recaida_inventory`) calls this method rather than re-implementing the check.

### 5.2 Order type gate (no orphan tabs)

A new order in the "Punto de venta" module has no destination until it gets a table (`preset.identification == "none"`) or a real customer name (`preset.identification == "name"`). The automatic tracking number that `preSyncAllOrders` writes is explicitly **not** a destination.

```mermaid
sequenceDiagram
    participant C as Cashier
    participant H as LrOrderHeader
    participant S as PosStore
    participant R as pos.order (server)

    C->>S: open Punto de venta module
    S->>H: render order header
    H->>H: lrNeedsTypeChoice(order)?
    H-->>C: type gate blocks the catalog
    C->>H: choose Salón / Barra / Para llevar
    alt Salón
        H->>S: navigate FloorScreen (assign table)
    else Barra / Para llevar
        H->>S: selectPreset prompts for customer name
        S-->>H: name kept or reverted
    end
    H->>R: lr.pos.operation.lr_log_preset_override (only if already sent + manager)
```

While the gate is open, `PosStore.addLineToCurrentOrder` refuses to add lines, and `PosStore.pay` / `PaymentScreen.setup` refuse to charge an order without destination (refunds are exempt).

### 5.3 Comanda state (what is still pending)

`comanda.js` keeps a per-device legend `{order uuid: {line uuid: sent qty}}` in `sessionStorage` (capped at 40 orders). A line needs sending when it has a `kds_station`, a positive quantity and either it was never sent (`legend` missing and no `kds_sent_at`) or its quantity exceeds the legend. Lines whose KDS course has not been fired yet stay pending. The server contract comes from `la_recaida_kds` (`pos.order.line.kds_sent_at`, `kds_station` — see [la_recaida_kds_addon](../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md)); branding only reads it.

```mermaid
flowchart LR
    l["order line"] --> s{"kds_station === false?"}
    s -->|yes| skip["never sent"]
    s -->|no| q{"qty > 0?"}
    q -->|no| skip
    q -->|yes| leg{"legend has uuid?"}
    leg -->|no| sent{"kds_sent_at set?"}
    sent -->|yes| done["already sent"]
    sent -->|no| pending["pending"]
    leg -->|yes| cmp{"qty > legend qty?"}
    cmp -->|yes| pending
    cmp -->|no| done
```

### 5.4 Notifications are decoupled from storage

`notify.js` exposes `setNoticeRecorder(recorder)`; the branding module never persists notices. `la_recaida_pos_ops` registers the recorder that writes the notice log (`buildPayload` in `extra-addons/la_recaida_pos_ops/static/src/js/notice_log.js`), which is the seam between the two modules.

### 5.5 Error presentation

`notify.js` registers two `error_handlers`:

| Handler | Sequence | Behaviour |
| --- | --- | --- |
| `lr-readable-server-errors` | 20 | For `RPCError`, if a rule matches an error we already know from the bar, it is shown via `lrNotifyError` and the handler returns `true` (native dialog suppressed). Unmatched errors are recorded and fall through to the native dialog. |
| `lr-record-client-errors` | 90 | Non-RPC client failures are only recorded; the native POS dialog stays in charge. |

Every notification carries **title (what happened)**, **message (why, in bar language)** and **hint (how to fix it)**; technical detail goes to the browser console for the encargado or support.

---

## 6. Integration points consumed by sibling modules

| Consumer | Contract it relies on |
| --- | --- |
| `la_recaida_pos_admin` | Registers `LrAdminScreen` / `LrInventoryScreen`; the rail maps `LrAdminScreen → configuracion`, `LrInventoryScreen → inventario`. Uses `errorMessage` from `utils.js`. |
| `la_recaida_employees` | Registers `LrEmployeeScreen`; the rail maps it to `personal`. The shell reads `employee.lr_can_pay` and `employee._role` to decide whether the session can charge (`lr-no-pay` body class hides the native pay button). Server-side, `PosOrder._lr_check_pay_role` mirrors the same role list. |
| `la_recaida_pos_ops` | Supplies `pos.config.lr_reservations_data` (consumed by `LrSalonAgenda`) and the table state fields `lr_reservation_*` / `lr_floor_state*` that `LrSalonAgenda.applyTableStates` copies into the POS model. Registers the notice recorder. |
| `la_recaida_kds` | Supplies `kds_sent_at` / `kds_station` on `pos.order.line`, which `comanda.js` and `lrOrderWasSent` read to decide "ya enviada a estación". |
| `la_recaida_pos_config` | Supplies `pos.config.lr_theme`, `lr_floor_view` (applied in `FloorPlanStore.init`) and `lr_split_enabled` (gates the "Dividir" button). |
| All modules | `res.users.lr_is_pos_manager()` as the only manager predicate. |

---

## 7. Testing and verification

- `static/tests/tours/*` is bundled into `web.assets_tests` and drives the browser through the shell. The repository QA harness that runs these tours against a live instance is documented in [qa_and_audit](../audit_compliance_and_quality_assurance/qa_and_audit.md) (`qa/package.json`).
- The manual smoke script for the POS UI is `scripts/ui_check.sh` (see [runtime_deployment_configuration](../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md)).
- Known findings and their status are tracked in `audit_findings.json`, described in [qa_and_audit](../audit_compliance_and_quality_assurance/qa_and_audit.md).

---

## 8. Summary

`la_recaida_branding` is the **substrate** of the POS experience: it owns the visual tokens and the shell that every other `la_recaida_*` screen is rendered inside, the single definition of "encargado", the server-validated catalog editor, the pay-role guard and the legible error language. Everything else in the stack plugs into it through registered `pos_pages` screens, the `setNoticeRecorder` seam, the `lr_is_pos_manager` authority and the `pos.order` / `pos.order.line` fields it reads.
