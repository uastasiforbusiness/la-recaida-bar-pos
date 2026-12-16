# POS Admin Frontend Screens — Inventory

Deep dive into `LrInventoryScreen`, the single OWL component that renders the **Inventario**
page of the La Recaída POS client. It is the browser side of stock management inside the POS:
on-hand quantity per internal location, minimum-stock thresholds, manual **86** (sold-out)
toggling with recipe-driven cascade/release, waste logging, physical counts, and retry of
failed stock-consumption events.

> **Scope.** This page documents the *client component*, its state machine, template contract
> and the exact RPC surface it uses. The server-side rules (validation, company checks, group
> resolution, stock writes) are documented in the parent pages listed under
> [Related documentation](#10-related-documentation) and are only summarised here.

| Property | Value |
| --- | --- |
| Component | `LrInventoryScreen` (`extra-addons/la_recaida_pos_admin/static/src/js/inventory_screen.js`) |
| OWL template | `la_recaida_pos_admin.LrInventoryScreen` (`static/src/xml/inventory_screen.xml`) |
| Stylesheet | `static/src/css/inventory_screen.css` |
| Addon | `la_recaida_pos_admin` v20.0.1.7.0 (`__manifest__.py`) |
| Asset bundle | `point_of_sale._assets_pos` |
| Registry entry | `registry.category("pos_pages").add("LrInventoryScreen", …)` |
| Route | `/pos/ui/${odoo.pos_config_id}/inventory` |
| Persistence | `static storeOnOrder = false` (standalone page, not attached to an order) |

---

## 1. Module position

`LrInventoryScreen` is one of the two frontend components of `la_recaida_pos_admin`. The parent
page [pos_admin_frontend_screens](../pos_admin_frontend_screens.md) describes the pair and the
shared conventions; this page covers the inventory member only. The sibling console is
documented in [pos_admin_frontend_screens_console](pos_admin_frontend_screens_console.md).

```mermaid
flowchart TB
    subgraph Shell["POS shell — la_recaida_branding"]
        SIDE["LrSidebar<br/>module 'inventario'"]
        FLOOR["FloorScreen"]
        GLYPH["LrGlyph template"]
    end

    subgraph Screen["LrInventoryScreen (this module)"]
        JS["inventory_screen.js<br/>LrInventoryScreen"]
        XML["inventory_screen.xml<br/>OWL template"]
        CSS["inventory_screen.css<br/>layout + --lr-* tokens"]
        ST["proxy state<br/>data / drafts / busy flags"]
        JS --- ST
        JS --- XML
        XML --- CSS
    end

    subgraph RPC["pos.data.orm.call('pos.config', …)"]
        READ["lr_inventory_data"]
        WRITE["lr_inventory_save<br/>lr_inventory_set_auto"]
        C86["lr_inventory_86_impact<br/>lr_inventory_86_cascade<br/>lr_inventory_86_release_impact<br/>lr_inventory_86_release"]
        WAR["lr_waste_log"]
        CNT["lr_count_open / lr_count_save / lr_count_apply"]
        EVT["lr_event_retry"]
    end

    subgraph Server["Server-side authority"]
        ADMIN["la_recaida_pos_admin<br/>pos.config inventory API"]
        INVM["la_recaida_inventory<br/>86 causes, waste, counts, consume events"]
        BRAND["la_recaida_branding<br/>lr_is_pos_manager / lr_day_bounds"]
        STOCK["stock.quant / stock.move / product.template"]
    end

    SIDE -->|"navigate LrInventoryScreen"| JS
    JS -->|"back()"| FLOOR
    XML -->|"t-call"| GLYPH
    ST --> READ
    ST --> WRITE
    ST --> C86
    ST --> WAR
    ST --> CNT
    ST --> EVT
    READ --> ADMIN
    WRITE --> ADMIN
    ADMIN --> INVM
    ADMIN --> BRAND
    INVM --> STOCK
```

`la_recaida_inventory` **extends** the same `pos.config` RPC methods with `super()` (see
[pos_inventory_integration](../../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/pos_inventory_integration.md)),
which is why the component can call a single method (`lr_inventory_data`) and receive both the
base product rows and the recipe/ingredient/event additions.

---

## 2. Component anatomy

### 2.1 Imports and dependencies

```js
import { Component, onMounted, onWillUnmount, proxy } from "@odoo/owl";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { registry } from "@web/core/registry";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";
```

| Dependency | Use |
| --- | --- |
| `usePos()` | `this.pos.config.id` (the active POS), `this.pos.data.orm` (RPC channel), `this.pos.dialog` (confirmation dialogs), `this.pos.accessRight` (logged cashier → `hr.employee`) , `this.pos.navigate` (back to `FloorScreen`) |
| `proxy` | Makes the single `state` object reactive for the template |
| `ConfirmationDialog` | The only modal dialog used (optional 86 cascade / release) |
| `registry` | Registers the component in `pos_pages` |

Unlike `LrAdminScreen`, the component does **not** pre-fetch a permission gate: it calls
`lr_inventory_data` directly and surfaces an `AccessError` (raised by
`_lr_inventory_require_user()` when the user lacks `point_of_sale.group_pos_user`) through the
error banner. Write controls are gated by `state.data.can_edit`, which the server computes from
`_lr_admin_is_manager()`.

### 2.2 Lifecycle

```mermaid
sequenceDiagram
    participant U as Manager
    participant C as LrInventoryScreen
    participant O as pos.data.orm
    participant P as pos.config
    U->>C: open /pos/ui/{config_id}/inventory
    C->>C: setup() — usePos, proxy(state), blankDraft()
    C->>C: onMounted -> load()
    C->>O: call pos.config lr_inventory_data(config_id)
    O->>P: lr_inventory_data — guard group_pos_user
    P-->>C: products, quants, locations, auto_86, can_edit, counts, events, waste_reasons
    C->>C: seed countLocationId = first internal location
    C-->>U: render stats, event card, product table
    Note over C: onWillUnmount clears the 3 s toast timer
```

- `onMounted(() => this.load())` is the only automatic fetch; the screen never polls.
- `onWillUnmount(() => clearTimeout(this._toastTimer))` prevents a toast write on a destroyed
  component.
- `refresh()` (the *Actualizar* button) re-issues `load()` only — it does not reset drafts,
  filters or an open count sheet.

### 2.3 State shape

All view state lives in one reactive object created in `setup()`:

| Key | Type | Meaning |
| --- | --- | --- |
| `data` | `object \| null` | Last `lr_inventory_data` payload |
| `loading` / `error` | `bool` / `string` | Read-model gate (loading → error → data) |
| `query` / `filter` | `string` | Search text and segment filter (`all`, `products`, `ingredients`, `low`, `out`) |
| `toast` | `string` | Transient message, cleared after 3 s |
| `modalOpen` / `saving` | `bool` | Edit (adjust stock / min / 86) modal |
| `draft` | `object` | `templateId`, `productId`, `name`, `locationId`, `quantity`, `currentQuantity`, `minStock`, `is86` |
| `wasteOpen` / `wasteSaving` / `wasteDraft` | `bool` / `object` | Waste modal: `productId`, `locationId`, `qty`, `reason`, `reasonText`, `note` |
| `countOpen` / `countLoading` / `countSaving` | `bool` | Physical-count modal |
| `countLocationId` / `count` | `number` / `object \| null` | Selected location and the server count sheet (`lines[]` augmented with `countedInput`, `touched`) |
| `retrying` | `bool` | Serialised retry of consumption events |

Draft factories `blankDraft()` and `blankWasteDraft()` keep the modal initialisers declarative.

---

## 3. Read model, filtering and presentation

### 3.1 Filter pipeline

`visibleProducts()` is a pure client-side projection over `state.data.products` — no extra RPC
when the filter or the search text changes.

```mermaid
flowchart LR
    ROWS["state.data.products"] --> F0{"state.filter"}
    F0 -->|ingredients| FI["keep is_ingredient"]
    F0 -->|products| FP["drop is_ingredient"]
    F0 -->|low| FL["keep min_stock > 0 and quantity <= min_stock"]
    F0 -->|out| FO["drop available_in_pos or is_ingredient"]
    F0 -->|all| FA["keep all"]
    FI --> Q["query match on name + uom + reason"]
    FP --> Q
    FL --> Q
    FO --> Q
    FA --> Q
    Q --> VIEW["visibleProducts()"]
```

The **86** segment intentionally ignores ingredients: recipe ingredients are not menu items, so
their `available_in_pos = false` is not an outage.

### 3.2 Presentation helpers

| Helper | Behaviour |
| --- | --- |
| `stockState(product)` | `Ingrediente` (ingredient) → `86` (not `available_in_pos`) → `Bajo mínimo` → `Disponible` |
| `stockTone(product)` | Maps the above to the pill classes `lr-inv-pill-out` / `lr-inv-pill-low` / none |
| `formatQty(value)` | Integers print without decimals, otherwise `toFixed(2)` |
| `quantityFor(product, locationId)` | Sums `state.data.quants` for one product in one internal location |
| `wasteProducts()` | Rows with a resolvable `product_id`, i.e. valid waste targets |
| `employeeId()` | Resolves `pos.accessRight.loggedCashier` into an `hr.employee` id, else `false` |
| `pendingEvents()` | `state.data.events` (pending/error `lr.consume.event` rows) |

`quantityFor()` is the reason the payload ships `quants` separately from the aggregated
`products[].quantity`: the table shows the company-wide availability computed by
`_lr_quantities_by_product()`, while the edit modal and the location switcher need the
per-location breakdown.

---

## 4. Write flows

```mermaid
flowchart TB
    subgraph Edit["Edit / 86 modal"]
        E1["openEdit(product)"] --> E2["save()"]
        E2 -->|"lr_inventory_save"| E3["reload + toast"]
        E3 --> E4{"draft.is86 ?"}
        E4 -->|yes| E5["offerCascade86()"]
        E4 -->|no| E6["offerRelease86()"]
    end

    subgraph Quick["Quick 86 toggle"]
        Q1["toggle86(product)"] -->|"lr_inventory_save min_stock + flipped is_86"| Q2["reload + toast"]
        Q2 -->|"was available"| Q3["offerCascade86()"]
        Q2 -->|"was 86"| Q4["offerRelease86()"]
    end

    subgraph Auto["Auto-86"]
        A1["toggleAuto86()"] -->|"lr_inventory_set_auto"| A2["reload + toast"]
    end

    subgraph Waste["Waste modal"]
        W1["openWaste()"] --> W2["saveWaste()"]
        W2 -->|"lr_waste_log"| W3["close + reload + toast with record name"]
    end

    subgraph Count["Physical count modal"]
        C1["openCount(locationId)"] -->|"lr_count_open"| C2["count sheet"]
        C2 --> C3["saveCount(silent)"]
        C3 -->|"lr_count_save"| C4["applyCount()"]
        C4 -->|"saveCount(true) then lr_count_apply"| C5["close + reload"]
    end

    subgraph Events["Consumption events"]
        V1["retryEvent(event)"] -->|"lr_event_retry"| V2["reload + toast by state"]
        V3["retryAll()"] -->|"sequential lr_event_retry per event"| V2
    end
```

### 4.1 Edit modal — quantity, minimum and 86

`openEdit(product)` seeds the draft with the **first** internal location returned by the server
and the product's current quantity **in that location** (`currentQuantity` is kept for the
header line *"Existencia actual"*).

`save()` posts one atomic intent:

```
lr_inventory_save(config_id, templateId, { location_id, quantity, min_stock, is_86 })
```

Server-side this is the method that (a) writes `product.template.lr_min_stock`, (b) performs an
`stock.quant` inventory adjustment through `action_apply_inventory()` — raising a `UserError`
when the quant is outdated or the reconciliation yields `stock.inventory.conflict` instead of
faking success, and (c) translates `is_86` into `available_in_pos = not is_86`,
`lr_86_manual = is_86` and `lr_86_reason`. The `sudo()` elevation happens **after** the manager
check because `point_of_sale.group_pos_manager` only has read access on products. When
`pos.config.lr_auto_86` is on, `_lr_recompute_86()` runs immediately for the touched template.

`onLocationChange(ev)` re-reads the quantity for the newly selected location from `quants`, so
the manager always adjustments the value they are looking at. `closeModal()` is suppressed while
`saving` is true, preventing a lost-draft race with the in-flight RPC.

### 4.2 The 86 cascade / release dialogs

Neither direction is ever automatic: the component **asks** through a `ConfirmationDialog` and
cancelling leaves only the manually touched product changed.

| Step | RPC | Payload received |
| --- | --- | --- |
| Mark 86 → detect impact | `lr_inventory_86_impact(config_id, templateId)` | `{ products[], count, pending }` |
| Confirm cascade | `lr_inventory_86_cascade(config_id, templateId)` | `{ updated, names }` |
| Reactivate → detect release | `lr_inventory_86_release_impact(config_id, templateId)` | `{ products[], count }` |
| Confirm release | `lr_inventory_86_release(config_id, templateId)` | `{ updated, names }` |

```mermaid
sequenceDiagram
    participant M as Manager
    participant S as LrInventoryScreen
    participant P as pos.config
    M->>S: click 86 on an ingredient
    S->>P: lr_inventory_86_impact(config_id, templateId)
    P-->>S: products, count, pending
    alt pending = 0
        S-->>M: nothing to offer (silent)
    else pending > 0
        S->>M: ConfirmationDialog "Marcar platillos relacionados"
        M-->>S: confirm / cancel
        S->>P: lr_inventory_86_cascade(config_id, templateId)
        P-->>S: updated, names
        S->>P: lr_inventory_data(config_id)
        S-->>M: toast "N platillo(s) marcados como 86"
    end
```

- `offerCascade86()` only names the dependents that are **still** `available_in_pos`, so the
  dialog lists exactly the dishes the customer will lose.
- `offerRelease86()` returns early when `impact.count` is 0. The backend computes releasability
  from open `lr.inventory.86` causes, so a dish is never offered back while another ingredient
  is blocked (see [recipe_consumption_and_stock_integration](../../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/recipe_consumption_and_stock_integration.md)).
- Both dialogs re-`load()` on success so the table, the stats counters and the event card stay
  coherent.

### 4.3 Auto-86 toggle

`toggleAuto86()` sends `lr_inventory_set_auto(config_id, !state.data.auto_86)`. Enabling it
triggers an immediate server-side recomputation over every template with `lr_min_stock > 0`;
afterwards the `cron_lr_auto_86` scheduled action declared in
`extra-addons/la_recaida_pos_admin/data/ir_cron.xml` keeps availability in sync. The checkbox is
rendered only when `can_edit` is true.

### 4.4 Waste logging

Client-side pre-checks mirror the server validations but are not a substitute for them:

1. product, location and `qty > 0` must be present;
2. a reason must be chosen from `state.data.waste_reasons` (the `lr.waste.reason` selection,
   delivered by the payload);
3. when the reason is `other`, `reasonText` must be non-blank.

The RPC is `lr_waste_log(config_id, { product_id, location_id, qty, reason, reason_text, note,
employee_id })`; the returned `{ id, name }` is quoted in the confirmation toast
(*"Merma <name> registrada."*). `employee_id` comes from the logged cashier, which keeps the
waste attributable to a real employee. The model, its `source = "manual"` marker and the stock
effect are documented in
[inventory_control_and_availability](../../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/inventory_control_and_availability.md).

### 4.5 Physical count workflow

```mermaid
stateDiagram-v2
    [*] --> Cerrado
    Cerrado --> Abriendo: openCount(locationId)
    Abriendo --> Edicion: lr_count_open ok
    Abriendo --> Cerrado: error -> toast
    Edicion --> Edicion: onCountedInput marks line.touched
    Edicion --> Edicion: saveCount(false) keeps local inputs
    Edicion --> Aplicando: applyCount()
    Aplicando --> Cerrado: saveCount(true) + lr_count_apply ok
    Aplicando --> Edicion: validation or RPC error
```

- `openCount(locationId = null)` falls back to `state.countLocationId`, then to the first internal
  location, and refuses with a toast when there is none. Each server line is decorated with
  `countedInput: ""` and `touched: false`.
- `onCountedInput(line, ev)` sets `line.touched = ev.target.value.trim() !== ""`, so **blank
  fields are "not counted"**, not "counted as zero".
- `touchedCountLines()` is the only source of lines sent to `lr_count_save`, with
  `{ line_id, counted_qty, reason }`.
- After a save the component re-attaches the local `countedInput` / `touched` of each line by
  id, so a partial save does not wipe what the manager is still typing.
- `onCountLocationChange(ev)` refuses to switch location while touched lines exist and asks the
  manager to save first.
- `applyCount()` calls `saveCount(true)` (silent) before `lr_count_apply`, guaranteeing the
  applied sheet matches the on-screen values; on success the modal closes, `load()` runs and a
  toast confirms. Server-side applying also triggers `_lr_recompute_86()` when `lr_auto_86` is
  enabled and logs an `inventory_count` operation.

### 4.6 Retrying failed consumption events

Consumption events (`lr.consume.event`) are applied asynchronously and **never block payment or
the KDS**: a failing event is marked `error` with `attempts` and `last_error`. The card is
rendered only when `can_edit` is true and `pendingEvents()` is non-empty, and explains that the
stock discount is re-attemptable.

```mermaid
sequenceDiagram
    participant S as LrInventoryScreen
    participant P as pos.config
    S->>P: lr_event_retry(config_id, event.id)
    P-->>S: event.state (applied | error)
    S->>P: lr_inventory_data(config_id)
    S-->>S: toast "Evento X aplicado" / "volvió a quedar en error"
    Note over S: retryAll() awaits each call in turn,<br/>counting applied vs still-failing
```

`retryAll()` iterates sequentially — deliberately **not** `Promise.all` — so stock writes stay
deterministic; per-event exceptions are counted as failures instead of aborting the batch, and a
single summary toast reports *"N eventos aplicados, M siguen en error."* `state.retrying`
disables both buttons for the whole batch.

---

## 5. Template contract

The template `la_recaida_pos_admin.LrInventoryScreen` binds directly to the members above; this
table is the quick reference when changing either side.

| Region | Template element | Bound handler(s) |
| --- | --- | --- |
| Header | back glyph (`t-call la_recaida_branding.LrGlyph`), *Actualizar* | `back()`, `refresh()` |
| Toolbar | search input, 5-segment filter, auto-86 checkbox, *Registrar merma*, *Conteo físico* | `onQueryInput`, `setFilter`, `toggleAuto86`, `openWaste`, `openCount` |
| Stats | 4 cards from `data.counts` (`products`, `low_stock`, `out_of_stock`, `locations`) | — |
| Event card | table of `pendingEvents()` + *Reintentar todos* | `retryAll`, `retryEvent` |
| Product table | `visibleProducts()` rows, pill from `stockState`/`stockTone`, *Editar* / *86* | `openEdit`, `toggle86`, `formatQty` |
| Edit modal | location select, quantity, min stock, 86 checkbox, *Guardar* | `onLocationChange`, `onQuantityInput`, `onMinStockInput`, `save`, `closeModal` |
| Waste modal | product, location, qty, reason, conditional *other* text, note | `onWasteProductChange`, `onWasteLocationChange`, `onWasteQtyInput`, `onWasteReasonChange`, `saveWaste`, `closeWaste` |
| Count modal | location select, count table with counted/reason inputs, *Guardar* / *Aplicar conteo* | `onCountLocationChange`, `onCountedInput`, `saveCount`, `applyCount`, `closeCount` |
| Toast | `div.lr-inv-toast` rendered from `state.toast` | — |

All write buttons are wrapped in `t-if="this.state.data.can_edit"`; the quick-86 button adds
`and !product.is_ingredient`, matching the server rule that ingredients are never sold directly.
The CSS sheet carries layout only and reuses the shared `--lr-*` branding tokens and
`components.css` primitives — see
[web_ui_foundation_and_pos_brand_experience](../../../web_ui_foundation_and_pos_brand_experience.md).

---

## 6. Error handling and concurrency

| Concern | Implementation |
| --- | --- |
| Error normalisation | `errorMessage(error)` unwraps `error.data.message`, then `error.data.arguments[0]`, then `error.message`, falling back to *"No se pudo cargar el inventario."* |
| Missing data service | `load()` short-circuits with *"El servicio de datos del POS no está disponible."* when `pos.data.orm` is absent |
| Non-blocking reads | A failed `load()` clears `state.data` so the template shows the error banner instead of stale rows |
| Blocking writes | `save()`, `saveWaste()`, `retryEvent()`, `retryAll()` return immediately while their busy flag is set |
| Modal guards | `closeModal()` / `closeWaste()` / `closeCount()` ignore clicks while `saving` / `wasteSaving` / `countSaving` |
| Cascading writes | A failing cascade/release RPC is reported through `showToast`, leaving the manual 86 already saved |
| Count integrity | `applyCount()` aborts if the sheet is empty or `saveCount(true)` fails |
| Event retries | `retryEvent()` is skipped while `retrying`; `retryAll()` counts per-event failures |
| Toast lifecycle | `_toastTimer` cleared on unmount so no state write happens after destroy |

---

## 7. Failure-mode matrix

| Server condition | Client-visible result |
| --- | --- |
| User lacks `point_of_sale.group_pos_user` | `AccessError` from `lr_inventory_data` → red banner, no data |
| User is a cashier (viewer) | Data loads with `can_edit = false` → read-only table, no write buttons |
| Quant changed since the count | `UserError` from `lr_inventory_save` → toast asking to refresh the quantity |
| `action_apply_inventory()` yields a conflict wizard | `UserError` mentioning Inventario > Ajustes de inventario |
| Product not storable | `UserError` surfaced as a toast; `lr_waste_log` rejects the same way |
| Product/location of another company | `AccessError` surfaced as a toast |
| Waste reason `other` without text | Client pre-check toast (server enforces the same rule) |
| No internal locations | `openCount()` toast *"No hay ubicaciones internas para contar."* |
| Consumption event still failing | Retry toast *"El evento X volvió a quedar en error."*, row keeps `attempts` / `last_error` |
| Popup/ORM failure | Any unexpected error is funnelled through `errorMessage()` |

---

## 8. Where the numbers come from

| Payload key | Producer | Notes |
| --- | --- | --- |
| `products[]` | `la_recaida_pos_admin.lr_inventory_data` + `la_recaida_inventory` extension | Base rows cover `sale_ok`, non-service, storable templates that are either `available_in_pos` or in a POS category (limit 500). The extension appends published-recipe ingredients and flags `is_ingredient` |
| `products[].quantity` | `_lr_quantities_by_product()` | One `_read_group` over quants under the company warehouses, inactive quants included, rounded per product UoM |
| `quants[]` | both | Per product/location rows used by `quantityFor()` and the location switcher |
| `locations[]` | admin | Internal `stock.location` of the POS company |
| `auto_86` | admin | `pos.config.lr_auto_86` |
| `can_edit` | admin | `_lr_admin_is_manager()` (single authority: `lr_is_pos_manager()`) |
| `counts` | both | `products`, `low_stock`, `out_of_stock`, `locations`, plus `ingredients`, `events` |
| `events[]` | inventory | Up to 50 `lr.consume.event` in `pending`/`error` for the company with `kind_label`, `station`, `attempts`, `last_error` (truncated to 300 chars), `order` |
| `waste_reasons[]` | inventory | `lr.waste.reason` selection as `{ value, label }` |

Permission and company-scope resolution (`_lr_admin_config`, `_lr_admin_require_manager`) is
documented in
[pos_admin_core_models_console_api](../pos_admin_core_models/pos_admin_core_models_console_api.md).

---

## 9. Testing and assets

- The component ships inside the `point_of_sale._assets_pos` bundle declared in
  `extra-addons/la_recaida_pos_admin/__manifest__.py`, together with
  `admin_screen.xml`, `inventory_screen.xml` and both CSS sheets.
- Odoo tours for the screen live under
  `extra-addons/la_recaida_pos_admin/static/tests/tours/*` and are bundled into
  `web.assets_tests`.
- The Playwright harness exposes an inventory spec entry point:
  `npm run test:inventario` → `playwright test specs/inventario.spec.mjs` (see
  `qa/package.json`). Because the screen mutates stock, write-oriented specs are guarded behind
  `QA_ALLOW_WRITES=1`. QA conventions are described in
  [qa_and_audit](../../../audit_compliance_and_quality_assurance/qa_and_audit.md).

---

## 10. Related documentation

- Parent screen pair: [pos_admin_frontend_screens](../pos_admin_frontend_screens.md)
- Sibling console component: [pos_admin_frontend_screens_console](pos_admin_frontend_screens_console.md)
- Server-side console API, permission resolution and company scoping:
  [pos_admin_core_models](../pos_admin_core_models.md),
  [pos_admin_core_models_console_api](../pos_admin_core_models/pos_admin_core_models_console_api.md)
- Audit rules installed alongside the addon:
  [audit_rule_configuration](../audit_rule_configuration.md)
- POS inventory backend (86 causes, waste, counts, consume events):
  [pos_inventory_integration](../../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/pos_inventory_integration.md),
  [inventory_control_and_availability](../../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/inventory_control_and_availability.md),
  [recipe_consumption_and_stock_integration](../../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/recipe_consumption_and_stock_integration.md)
- Manager role authority used by `can_edit`:
  [employee_master_and_access](../../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon/employee_master_and_access.md)
- POS shell, sidebar navigation and readable errors:
  [la_recaida_branding_addon_pos_shell](../../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_pos_shell.md),
  [la_recaida_branding_addon_readable_errors](../../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_readable_errors.md)
- Theming tokens and shared components:
  [web_ui_foundation_and_pos_brand_experience](../../../web_ui_foundation_and_pos_brand_experience.md)
- QA harness: [qa_and_audit](../../../audit_compliance_and_quality_assurance/qa_and_audit.md)
- Section index: [pos_administration_and_configuration](../../../pos_administration_and_configuration.md)
