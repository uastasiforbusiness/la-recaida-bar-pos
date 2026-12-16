# Inventory Screen (`LrInventoryScreen`)

The **inventory screen** is the OWL page that puts stock control inside the Point of Sale of
La Recaída Bar. A cashier can *look* at on-hand quantities, minimum stock and 86 (sold-out)
markers; only a **encargado** (POS manager) can *change* them: adjust a location's quantity,
set the minimum threshold, mark/unmark 86, register waste, run a physical count and retry
failed consumption events.

The screen lives entirely in `pos.config` RPC methods — the browser never writes `stock.quant`,
`product.template` or `stock.move` directly. Every write is re-validated on the server
(manager check, company check, conflicts, unit of measure) and the screen simply renders the
result or the translated `UserError` message.

Related pages:

- Parent: [POS admin frontend screens](../pos_admin_frontend_screens.md)
- Sibling: [Admin console screen](pos_admin_frontend_screens_admin_console.md)
- Backend it calls: [POS admin backend models](../pos_admin_backend_models.md),
  [console API](../pos_admin_backend_models/pos_admin_backend_models_console_api.md)
- Inventory business logic: [la_recaida_inventory addon](../../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon.md)

---

## 1. Source map

| File | Role |
| --- | --- |
| `extra-addons/la_recaida_pos_admin/static/src/js/inventory_screen.js` | The `LrInventoryScreen` OWL component + `pos_pages` registry entry |
| `extra-addons/la_recaida_pos_admin/static/src/xml/inventory_screen.xml` | QWeb template `la_recaida_pos_admin.LrInventoryScreen` |
| `extra-addons/la_recaida_pos_admin/static/src/css/inventory_screen.css` | `lr-inv-*` styling (imported through the asset bundle) |
| `extra-addons/la_recaida_pos_admin/__manifest__.py` | Bundles the JS/XML/CSS into `point_of_sale._assets_pos` |
| `extra-addons/la_recaida_pos_admin/models/pos_config_inventory.py` | Base `pos.config.lr_inventory_*` RPC methods |
| `extra-addons/la_recaida_inventory/models/pos_config.py` | Extends the same RPCs with ingredients, waste, counts, 86 cascade/release, event retry |
| `extra-addons/la_recaida_pos_admin/data/ir_cron.xml` | `cron_lr_auto_86` every 5 minutes → `pos.config._cron_lr_auto_86()` |

The component registers itself on the POS page registry so it becomes a navigable route:

```js
registry.category("pos_pages").add("LrInventoryScreen", {
    name: "LrInventoryScreen",
    component: LrInventoryScreen,
    route: `/pos/ui/${odoo.pos_config_id}/inventory`,
    params: {},
});
```

`static.storeOnOrder = false` means the page keeps **no state attached to the order**: leaving
the screen discards unsaved drafts (the physical-count panel warns before switching location,
but not before navigating away).

---

## 2. Architecture and dependencies

```mermaid
flowchart TD
    NAV["Sidebar nav item Inventario (la_recaida_branding)"] --> PAGE
    ADMIN["LrAdminScreen.openInventory()"] --> PAGE
    URL["Route /pos/ui/{config_id}/inventory"] --> PAGE

    subgraph PAGE["LrInventoryScreen (OWL component)"]
        ST["proxy state"]
        LOAD["load()"]
        FILTERS["visibleProducts / stockState"]
        EDIT["openEdit / save"]
        C86["toggle86 / offerCascade86 / offerRelease86"]
        WASTE["openWaste / saveWaste"]
        COUNT["openCount / saveCount / applyCount"]
        RETRY["retryEvent / retryAll"]
    end

    PAGE --> ORM["pos.data.orm.call('pos.config', ...)"]
    PAGE --> DIALOG["ConfirmationDialog"]
    PAGE --> POS["usePos(): config, navigate, dialog, accessRight"]
    ORM --> RPC["pos.config LR inventory RPCs"]
    RPC --> INV["la_recaida_inventory models: lr.waste, lr.inventory.count, lr.inventory.86, lr.consume.event"]
    RPC --> STOCK["stock.quant / stock.move (sudo, inventory_mode)"]
    RPC --> TMPL["product.template (lr_min_stock, lr_86_manual, available_in_pos)"]
```

### Imported modules

| Import | Used for |
| --- | --- |
| `@odoo/owl` (`Component`, `onMounted`, `onWillUnmount`, `proxy`) | Component lifecycle and reactive state |
| `@web/core/registry` | Registering the page in the `pos_pages` category |
| `@point_of_sale/app/hooks/pos_hook` (`usePos`) | `pos.config`, `pos.data.orm`, `pos.dialog`, `pos.accessRight`, `pos.navigate` |
| `@web/core/confirmation_dialog/confirmation_dialog` | Confirmation dialogs for the 86 cascade / release offers |

### Cross-cutting behaviour

- **Data source guard**: if `pos.data?.orm` is missing the screen stops at
  `loading = false` with *"El servicio de datos del POS no está disponible."* instead of throwing.
- **Error normalisation**: `errorMessage()` unwraps `error.data.message` →
  `error.data.arguments[0]` → `error.message` → fallback string, so the server's translated
  `UserError`/`AccessError` text reaches the operator verbatim.
- **Toast**: `showToast()` sets a message for 3 s; the timer is cleared on unmount.
- **Re-entrancy guards**: `state.saving`, `state.wasteSaving`, `state.countLoading`,
  `state.countSaving`, `state.retrying` prevent double submissions from a touch screen.
- **Navigation**: `back()` calls `pos.navigate("FloorScreen")`.

---

## 3. RPC surface consumed by the screen

All calls go through `orm.call("pos.config", method, args)` with the current
`this.pos.config.id` as the first argument.

| Method | Guard on server | Purpose in the UI |
| --- | --- | --- |
| `lr_inventory_data(config_id)` | `group_pos_user` | Full snapshot: products, quants, locations, `auto_86`, `can_edit`, counts, pending events, waste reasons |
| `lr_inventory_save(config_id, template_id, vals)` | manager | Save quantity at a location, minimum stock and/or 86 flag |
| `lr_inventory_86_impact(config_id, template_id)` | manager | Read-only: dishes whose published recipe uses this template |
| `lr_inventory_86_cascade(config_id, template_id)` | manager | Mark dependent dishes 86 (confirmed by the operator) |
| `lr_inventory_86_release_impact(config_id, template_id)` | manager | Read-only: dishes that could be reactivated by this ingredient |
| `lr_inventory_86_release(config_id, template_id)` | manager | Reactivate dishes whose **only** open 86 cause was this ingredient |
| `lr_inventory_set_auto(config_id, enabled)` | manager | Toggle `pos.config.lr_auto_86` (auto-86 by minimum stock) |
| `lr_waste_log(config_id, vals)` | manager | Create an `lr.waste` (manual) which moves stock to the loss location |
| `lr_count_open(config_id, location_id)` | manager | Create an `lr.inventory.count` draft sheet for a location |
| `lr_count_save(config_id, count_id, lines)` | manager | Persist counted quantities and reasons |
| `lr_count_apply(config_id, count_id)` | manager | Apply the sheet through native inventory adjustments |
| `lr_event_retry(config_id, event_id)` | manager | Re-apply a pending/error `lr.consume.event`, returns its new state |

The manager/viewer rules themselves (`_lr_admin_require_manager`,
`_lr_inventory_require_user`, `_lr_admin_config`) are documented in
[console API](../pos_admin_backend_models/pos_admin_backend_models_console_api.md); the
inventory domain models in
[consumption and 86 tracking](../../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/inventory_consumption_and_86_tracking.md)
and
[counting, waste and stock adjustments](../../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/inventory_counting_waste_and_stock_adjustments.md).

### Payload returned by `lr_inventory_data`

```text
products[]  { id, product_id, name, quantity, min_stock, available_in_pos,
              manual_86, reason, uom, tracking, is_ingredient? }
quants[]    { product_id:[id,name], location_id:[id,name], quantity, reserved_quantity }
locations[] { id, name, complete_name }              # internal locations of the company
auto_86     bool                                     # pos.config.lr_auto_86
can_edit    bool                                     # server-resolved manager flag
counts      { products, low_stock, out_of_stock, locations, ingredients?, events? }
events[]    { id, name, kind, kind_label, state, station, attempts, last_error, order }
waste_reasons[] { value, label }                     # lr.waste.reason selection
```

The base payload comes from `la_recaida_pos_admin`; the `events`, `waste_reasons`,
`is_ingredient` rows, extra quants and the `ingredients`/`events` counters are appended by the
`la_recaida_inventory` override. **The UI must therefore tolerate a base payload without those
keys** (it uses `?.`/`|| []` everywhere).

---

## 4. Component state model

```mermaid
stateDiagram-v2
    [*] --> Loading
    Loading --> Loaded: lr_inventory_data OK
    Loading --> LoadError: RPC throws
    Loaded --> Refresh: refresh(), after any write
    Refresh --> Loaded
    Loaded --> EditModal: openEdit(product)
    EditModal --> Loaded: closeModal()
    EditModal --> Saving: save()
    Saving --> CascadeOffer: is_86 true and impact.pending
    Saving --> ReleaseOffer: is_86 false and impact.count
    Saving --> Loaded: lr_inventory_save OK
    CascadeOffer --> Loaded: confirm lr_inventory_86_cascade
    ReleaseOffer --> Loaded: confirm lr_inventory_86_release
    Loaded --> WasteModal: openWaste()
    WasteModal --> Loaded: saveWaste() OK
    Loaded --> CountPanel: openCount(location)
    CountPanel --> CountPanel: saveCount() / onCountedInput
    CountPanel --> Loaded: applyCount() OK
    CountPanel --> LoadError: lr_count_* throws
```

`state` is created with `proxy({...})`; nested `draft` / `wasteDraft` objects are replaced
wholesale (`blankDraft()`, `blankWasteDraft()`) to keep reactivity predictable.

---

## 5. Process flows

### 5.1 Initial load and refresh

```mermaid
sequenceDiagram
    participant U as Operator
    participant C as LrInventoryScreen
    participant O as pos.data.orm
    participant S as pos.config

    U->>C: open page (/pos/ui/{id}/inventory)
    C->>C: onMounted -> load()
    C->>O: call pos.config.lr_inventory_data(config.id)
    O->>S: lr_inventory_data(config_id)
    S-->>O: products, quants, locations, counts, events, waste_reasons, can_edit
    O-->>C: payload
    C->>C: state.data = payload, default countLocationId = locations[0].id
    C-->>U: stats + table + (if can_edit) toolbars
    U->>C: Actualizar
    C->>O: lr_inventory_data(...)
```

### 5.2 Edit quantity / minimum / 86 with recipe cascade

```mermaid
sequenceDiagram
    participant U as Manager
    participant C as LrInventoryScreen
    participant S as pos.config

    U->>C: Editar (openEdit)
    C->>C: quantityFor(product, locations[0].id) from quants
    U->>C: location / quantity / minStock / is86
    C->>S: lr_inventory_save(config_id, template_id, {location_id, quantity, min_stock, is_86})
    alt product is 86
        C->>S: lr_inventory_86_impact(config_id, template_id)
        S-->>C: {products, count, pending}
        opt pending > 0
            C->>U: ConfirmationDialog "Marcar platillos relacionados"
            U->>C: confirm
            C->>S: lr_inventory_86_cascade(config_id, template_id)
            S-->>C: {updated, names}
        end
    else product is released
        C->>S: lr_inventory_86_release_impact(config_id, template_id)
        S-->>C: {products, count}
        opt count > 0
            C->>U: ConfirmationDialog "Reactivar platillos relacionados"
            U->>C: confirm
            C->>S: lr_inventory_86_release(config_id, template_id)
        end
    end
    C->>S: lr_inventory_data(config_id)
    C-->>U: toast + refreshed table
```

Key rules:

- **The cascade is never automatic.** Cancelling the dialog leaves only the ingredient /
  product marked, exactly as the operator requested.
- The release offer is symmetric: it only proposes dishes whose *only* remaining open 86 cause
  was the ingredient just reactivated (the server filters out dishes still blocked by another
  ingredient or by a manual 86).
- When the quick **86 / Reactivar** button in the row is used, `toggle86()` sends
  `is_86: product.available_in_pos`, i.e. the inverted current state, keeping `min_stock`
  untouched.
- The checkbox **86 automático por mínimo** calls `lr_inventory_set_auto`, which flips
  `pos.config.lr_auto_86` server-side.

### 5.3 Waste (merma)

```mermaid
sequenceDiagram
    participant U as Manager
    participant C as LrInventoryScreen
    participant S as pos.config
    participant W as lr.waste

    U->>C: Registrar merma
    C->>C: wasteDraft = first storable product, first location, first reason
    U->>C: product / location / qty / reason (+ reasonText if "other") / note
    C->>C: validate qty > 0, location, reason, reasonText for "other"
    C->>S: lr_waste_log(config_id, {..., employee_id})
    S->>W: create(source="manual") -> stock.move to loss location
    W-->>S: {id, name}
    S-->>C: {id, name}
    C->>S: lr_inventory_data(config_id)
    C-->>U: toast "Merma LR/..." 
```

`employeeId()` reads `pos.accessRight?.loggedCashier` and only forwards it when the cashier
model is `hr.employee` (i.e. when `pos_hr` login is active); otherwise `employee_id` is `false`
and the waste is attributed to the user. The product list offered is restricted to rows that
have a `product_id`, and the reasons come from `data.waste_reasons` so the UI never hardcodes
the `lr.waste.reason` selection.

### 5.4 Physical count (conteo físico)

```mermaid
sequenceDiagram
    participant U as Manager
    participant C as LrInventoryScreen
    participant S as pos.config

    U->>C: Conteo físico (openCount)
    C->>S: lr_count_open(config_id, location_id)
    S-->>C: count {id, location_id, state, lines[]}
    C->>C: each line gets countedInput="" and touched=false
    U->>C: type counted quantities
    U->>C: Guardar (saveCount)
    C->>S: lr_count_save(config_id, count_id, touched lines)
    S-->>C: refreshed count (touched flags preserved locally)
    U->>C: Aplicar conteo (applyCount)
    C->>S: lr_count_save(...) silently
    C->>S: lr_count_apply(config_id, count_id)
    S->>S: validate freshness, apply via stock.quant.action_apply_inventory
    C->>S: lr_inventory_data(config_id)
    C-->>U: toast "Conteo aplicado al inventario."
```

Details worth remembering:

- Only lines the operator actually typed into (`touched`) are submitted; `applyCount()` refuses
  when nothing is counted.
- `onCountLocationChange()` blocks switching location while touched lines exist, so a partially
  captured sheet is never silently dropped.
- After `lr_count_save` the returned lines keep the local `countedInput`/`touched` values, so the
  panel does not lose what the operator typed.
- Conflicts are surfaced, not swallowed: if stock moved since the sheet was opened, the server
  raises a `UserError` (see `tests/test_inventory_conflict.py`) and the toast shows it.

### 5.5 Retrying failed consumption events

```mermaid
sequenceDiagram
    participant U as Manager
    participant C as LrInventoryScreen
    participant S as pos.config

    Note over C: pendingEvents() lists data.events (pending/error, max 50)
    U->>C: Reintentar (one event)
    C->>S: lr_event_retry(config_id, event.id)
    S-->>C: new state, applied or other
    C->>S: lr_inventory_data(config_id)
    C-->>U: toast with outcome
    U->>C: Reintentar todos
    loop each pending event, sequentially
        C->>S: lr_event_retry(config_id, event.id)
    end
    C-->>U: toast "N aplicados, M siguen en error."
```

Retries are intentionally sequential (`for ... await`) and counted client-side; consumption
events are designed so the POS payment and the KDS are never blocked by a stock error — the
screen is the recovery surface. See
[consumption and 86 tracking](../../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/inventory_consumption_and_86_tracking.md)
for event semantics (`pending` / `applied` / `error` / `reverted`).

---

## 6. Client-side derived behaviour

### Filters

`visibleProducts()` filters `data.products` by the active segment and the search box:

| Filter | Condition |
| --- | --- |
| `all` | no restriction |
| `products` | `!product.is_ingredient` |
| `ingredients` | `product.is_ingredient` |
| `low` | `min_stock > 0 && quantity <= min_stock` |
| `out` | `!available_in_pos && !is_ingredient` (a 86 that is a sellable product) |

The search box matches case-insensitively over `name`, `uom` and `reason` concatenated.

### Status pill

`stockState()` / `stockTone()` map a row to a label and CSS class, in this precedence:

1. `is_ingredient` → **Ingrediente** (neutral)
2. `!available_in_pos` → **86** (`lr-inv-pill-out`)
3. `min_stock > 0 && quantity <= min_stock` → **Bajo mínimo** (`lr-inv-pill-low`)
4. otherwise → **Disponible**

### Quantity display

`formatQty()` prints integers without decimals and everything else with two.
`quantityFor(product, locationId)` sums `data.quants` matching the product variant and
location, so the edit panel opens with the *location-specific* on-hand value while the table
shows the company-wide quantity computed by the server.

---

## 7. Permissions and security model

```mermaid
flowchart LR
    POSUSER["POS user (point_of_sale.group_pos_user)"] -->|lr_inventory_data| READ["Read-only view: table, filters, stats"]
    MANAGER["Encargado (user.lr_is_pos_manager())"] -->|can_edit true| WRITE["Edit, 86, cascade/release, auto-86, waste, count, retry"]
    NOTAUTH["Unauthenticated / other company"] -->|AccessError| DENY["Error surfaced in state.error or toast"]
```

- **Read** requires `point_of_sale.group_pos_user` plus access to the config's company
  (`_lr_admin_config`).
- **Write** requires the manager authority; the base payload also returns `can_edit`, and the
  QWeb template hides the toolbar, the auto-86 checkbox, the row buttons and the events card
  when it is false. This is a *presentation* guard only — each RPC re-checks on the server.
- The 86 cascade/release writes on `product.template` are elevated with `sudo` **after** the
  manager check, because `point_of_sale.group_pos_manager` only has read access on products.
- Waste, counts and events are validated to belong to the config's company and to internal
  locations.

---

## 8. UI structure (QWeb template)

| Block | Rendered when | Contents |
| --- | --- | --- |
| Header | always | Back to POS, title "Inventario", `Actualizar` |
| Toolbar | always | Search input, filter segments, auto-86 checkbox, `Registrar merma` / `Conteo físico` |
| Stats | data loaded | Productos, Bajo mínimo, 86/agotados, Ubicaciones |
| Events card | `can_edit` and events exist | Event table with per-row and bulk retry |
| Products table | filtered rows exist | Product, Existencia, Mínimo, Estado pill, Editar / 86 |
| Edit panel | `modalOpen` | Location, counted quantity, minimum stock, 86 checkbox |
| Waste panel | `wasteOpen` | Product, location, quantity, reason (+ detail for `other`), note |
| Count panel | `countOpen` | Location selector, per-line expected/counted, save/apply |

A11y notes baked into the markup: `aria-label` on the back button, search input and both
panels; `role="group"` on the filter segment; the root carries `data-lr-screen="inventory"`,
which the QA suite selects on.

---

## 9. Integration points

- **Navigation entry**: the sidebar item *Inventario* in
  [POS navigation shell](../../la_recaida_branding_addon/la_recaida_branding_addon_pos_navigation_shell.md)
  and `LrAdminScreen.openInventory()` in the
  [admin console](pos_admin_frontend_screens_admin_console.md).
- **Automatic 86 by stock**: `pos.config.lr_auto_86` is toggled here; the periodic recompute
  runs from `cron_lr_auto_86` (`data/ir_cron.xml`, every 5 minutes) calling
  `_cron_lr_auto_86()` on every config with the flag on; immediate recomputes happen inside
  `lr_inventory_save`, `lr_count_apply` and after a consumption event.
- **Recipes**: the ingredient rows and the 86 cascade/release depend on published recipe
  versions — see
  [recipes, catalog and units](../../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/inventory_recipes_catalog_and_units.md).
- **Employees**: waste attribution uses the `pos_hr` cashier —
  [la_recaida_employees](../../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon.md).
- **Audit**: 86 marks, count applications and waste creation feed the audit trail —
  [la_recaida_audit](../../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon.md).
- **KDS**: consumption events originate from order lines moving to preparation —
  [la_recaida_kds](../../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md).

---

## 10. Testing

| Layer | Where | What it covers |
| --- | --- | --- |
| Backend unit | `extra-addons/la_recaida_pos_admin/tests/test_inventory_conflict.py` | Outdated count raises `UserError` instead of a silent success; a fresh count applies and clears `inventory_quantity_set` |
| E2E read-only | `qa/specs/inventario.spec.mjs` (`npm run test:inventario` in `qa/package.json`) | The page loads at `/pos/ui/2/inventory`, `.lr-inv-screen` is visible, no `.lr-inv-error`, the *Bajo stock* filter toggles, no console errors |

The Playwright spec is deliberately **read-only**: it never registers waste, counts or 86
changes (writes live in the `test:writes` script set, see
[repository tooling and config](../../../Engineering,_deployment,_recovery,_and_data_lifecycle/repository_tooling_and_config.md)
for the QA scripts list).

---

## 11. Behaviours to preserve when changing this screen

1. **No direct model writes.** All mutations must go through `pos.config` RPCs so the manager
   and company checks, the `stock.quant` inventory-mode reuse and the `lr.inventory.86` cause
   ledger stay authoritative.
2. **Never report a failed inventory apply as success.** `lr_inventory_save` and
   `lr_count_apply` must propagate `UserError` (outdated count, multi-lot quants, conflict
   wizard) to the toast.
3. **Cascade/release are opt-in.** Any change that makes the 86 cascade automatic would hide
   from the manager which dishes left the menu.
4. **Ingredient rows are read-mostly.** They are merged into the same table with
   `is_ingredient: true`; the template hides the 86 quick button for them, and the `out` filter
   excludes them because ingredients are not sellable POS products.
5. **`can_edit` is a UI hint, not a permission.** Server guards remain the source of truth.
6. **Keep the payload tolerant.** `la_recaida_inventory` extends the base snapshot; the
   component must render fine if `events` / `waste_reasons` / `quants` are missing.
7. **Guards on re-entrancy.** Every async handler keeps its `saving` / `retrying` flag; touch
   terminals double-fire events.
