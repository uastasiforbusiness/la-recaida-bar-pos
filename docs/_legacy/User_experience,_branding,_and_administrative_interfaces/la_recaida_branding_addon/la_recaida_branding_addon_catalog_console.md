# La Recaída Branding — Catalog Console (Carta y precios)

## Introduction

This page documents the **catalog console** of the `la_recaida_branding` Odoo addon
(`extra-addons/la_recaida_branding`): the in-POS screen where a manager edits the bar's
menu ("la carta") — names, prices, cost, barcode, photo, POS categories, taxes,
availability — without leaving the Point of Sale and without touching the Odoo backend.

The slice is made of five components:

* `static/src/js/catalog_screen.js` — the OWL screen `LrCatalogScreen`, registered in the
  `pos_pages` registry under the route `/pos/ui/<config_id>/catalog`.
* `models/pos_config.py` — the server-side RPC surface
  (`lr_catalog_data`, `lr_catalog_save`, `lr_catalog_archive`) plus the permission and
  validation helpers behind it.
* `models/product_template.py` — the `lr_pos_archived` flag that makes
  catalog-archived products listable (and therefore reactivatable) again.
* `models/res_users.py` — `lr_is_pos_manager()`, the single authority on "is this user a
  POS manager?" used by every `la_recaida_*` addon.
* `models/lr_dates.py` — `lr_day_bounds()`, the addon's shared helper that converts a
  user-local date range into UTC-naive `datetime` bounds for Odoo domains.

The rest of the addon (order guards, readable feedback helpers, the POS navigation shell)
is documented in the sibling pages:
[la_recaida_branding_addon_order_guards_and_bills.md](la_recaida_branding_addon_order_guards_and_bills.md),
[la_recaida_branding_addon_readable_feedback.md](la_recaida_branding_addon_readable_feedback.md),
[la_recaida_branding_addon_pos_navigation_shell.md](la_recaida_branding_addon_pos_navigation_shell.md).
The addon-level overview lives in [../la_recaida_branding_addon.md](../la_recaida_branding_addon.md).

---

## Component Inventory

| Component | File | Kind | Responsibility |
| --- | --- | --- | --- |
| `LrCatalogScreen` | `static/src/js/catalog_screen.js` | OWL component (`pos_pages` entry) | Grid + editor for the menu; calls the `pos.config` RPCs |
| Template | `static/src/xml/catalog_screen.xml` | OWL template (`la_recaida_branding.LrCatalogScreen`) | Markup of the grid, filters, editor panel and toast (shipped through the asset bundle) |
| `PosConfig` (catalog RPCs) | `models/pos_config.py` | `pos.config` extension | `lr_catalog_data`, `lr_catalog_save`, `lr_catalog_archive` + helpers |
| `ProductTemplate` | `models/product_template.py` | `product.template` extension | `lr_pos_archived` boolean |
| `ResUsers` | `models/res_users.py` | `res.users` extension | `lr_is_pos_manager()` — delegating authority check |
| `lr_day_bounds` | `models/lr_dates.py` | Python helper | Local-day → UTC-naive `datetime` bounds |
| Asset bundling | `__manifest__.py` | Python dict | Adds `catalog_screen.js` / `catalog_screen.xml` to `point_of_sale._assets_pos` |

`catalog_screen.js` imports two helpers from `@la_recaida_branding/js/utils`
(`errorMessage`, `initial`); both are documented in
[la_recaida_branding_addon_readable_feedback.md](la_recaida_branding_addon_readable_feedback.md).

---

## Architecture

```mermaid
flowchart TB
    subgraph POS["POS front-end (point_of_sale._assets_pos)"]
        SB["LrSidebar<br/>module 'carta'"]
        SCR["LrCatalogScreen<br/>catalog_screen.js"]
        TPL["catalog_screen.xml<br/>la_recaida_branding.LrCatalogScreen"]
        MEM["pos.models['product.template']<br/>in-memory POS cache"]
    end

    subgraph RPC["RPC surface (pos.config)"]
        DATA["lr_catalog_data(config_id)"]
        SAVE["lr_catalog_save(config_id, product_id, vals)"]
        ARCH["lr_catalog_archive(config_id, product_id, archive)"]
        CFG["_lr_catalog_config()<br/>_lr_catalog_require_manager()<br/>_lr_catalog_require_user()"]
    end

    subgraph Auth["Authority"]
        USR["res.users.lr_is_pos_manager()"]
    end

    subgraph Models["Odoo models touched"]
        PT["product.template<br/>+ lr_pos_archived"]
        PC["pos.category"]
        TAX["account.tax"]
        POL["pos.order.line"]
        RC["res.company<br/>(sale tax, currency)"]
    end

    SB -->|navigate LrCatalogScreen| SCR
    SCR --> TPL
    SCR --> DATA
    SCR --> SAVE
    SCR --> ARCH
    SCR -.->|_syncPosMemory| MEM
    DATA --> CFG
    SAVE --> CFG
    ARCH --> CFG
    CFG --> USR
    DATA --> PT
    DATA --> PC
    DATA --> TAX
    DATA --> RC
    SAVE --> PT
    SAVE --> PC
    SAVE --> TAX
    ARCH --> PT
    ARCH --> POL
```

### Design intent

1. **The server is the permission boundary.** The screen renders a read-only editor when
   `can_edit` is false, but every write RPC re-checks `lr_is_pos_manager()` and raises
   `AccessError`. Hiding the buttons is convenience, not security.
2. **No ACL widening.** `product.template` is read-only for POS managers, so the two
   write RPCs (`lr_catalog_save`, `lr_catalog_archive`) perform their validated write with
   `sudo()` *after* checking company scope and manager role — see the comment in
   `lr_catalog_save`. Product/product-stock ACLs are never modified.
3. **Per-company, never global.** A product with an empty `company_id` (a global product)
   is rejected with `AccessError` for both edit and archive; a product of another company
   is rejected as well.
4. **The POS cache is patched, not reloaded.** After a successful save/archive the screen
   calls `_syncPosMemory()` so the already-loaded `pos.models["product.template"]` record
   reflects the new name/price/availability without a page reload.

---

## Permission Model

`res.users.lr_is_pos_manager()` (`models/res_users.py`) is the only definition of
"manager" in the `la_recaida_*` family:

```python
def lr_is_pos_manager(self, user=None):
    user = user or self
    if not user:
        return False
    return user.has_group("point_of_sale.group_pos_manager") or user.has_group(
        "base.group_system"
    )
```

`base.group_system` is the deliberate "break-glass" path: an administrator is always a POS
manager. Other addons (`pos.order` payment guards, archive checks, screen controllers)
delegate here instead of re-defining the rule — see
[la_recaida_branding_addon_order_guards_and_bills.md](la_recaida_branding_addon_order_guards_and_bills.md).

| Capability | Requirement | Enforced by |
| --- | --- | --- |
| List the menu (`lr_catalog_data`) | `point_of_sale.group_pos_user` | `_lr_catalog_require_user()` |
| See a specific POS | `config.company_id in env.companies` | `_lr_catalog_config()` |
| See product **cost** (`standard_price`) | POS manager | field omission when `can_edit` is false |
| Create / edit a product (`lr_catalog_save`) | POS manager | `_lr_catalog_require_manager()` |
| Archive / reactivate (`lr_catalog_archive`) | POS manager | `_lr_catalog_require_manager()` |
| Edit or archive a global or foreign-company product | never | explicit `AccessError` in both RPCs |

```mermaid
flowchart LR
    A["RPC call"] --> B{"group_pos_user?"}
    B -->|no| ERR1["AccessError:<br/>'No tienes acceso al punto de venta.'"]
    B -->|yes| C{"config exists and<br/>company in env.companies?"}
    C -->|missing| ERR2["UserError:<br/>'El punto de venta no existe.'"]
    C -->|foreign| ERR3["AccessError:<br/>'No tienes acceso a la compañía...'"]
    C -->|ok| D{"write RPC?"}
    D -->|no| OK["return payload with can_edit"]
    D -->|yes| E{"lr_is_pos_manager()?"}
    E -->|no| ERR4["AccessError:<br/>'Solo un encargado puede modificar la carta.'"]
    E -->|yes| F{"product is global or<br/>of another company?"}
    F -->|yes| ERR5["AccessError"]
    F -->|no| G["validate + write (sudo)"]
```

---

## Backend RPC Surface

All three RPCs are `@api.model` methods on `pos.config` and are called from the browser
through `this.pos.data.orm.call("pos.config", "<method>", [...])`.

### Shared helpers

| Helper | Behaviour |
| --- | --- |
| `_lr_catalog_is_manager()` | `self.env.user.lr_is_pos_manager()` |
| `_lr_catalog_require_manager()` | raises `AccessError` when the caller is not a POS manager |
| `_lr_catalog_require_user()` | raises `AccessError` unless `point_of_sale.group_pos_user` |
| `_lr_catalog_config(config_id)` | coerces `config_id` to `int`, ensures the record exists and its company belongs to `env.companies` |
| `_lr_pos_require_manager()` / `_lr_pos_config(config_id)` | aliases of the two checks above, kept for the other `la_recaida_*` consoles |
| `_lr_catalog_image(image)` | accepts a base64 string or an `image_128` dict (`{"content": ...}`) and returns a `data:<mime>;base64,...` URL; sniffs SVG / PNG / JPEG / WebP from the first decoded bytes, defaulting to `image/png` |
| `_lr_catalog_int_ids(value)` | coerces a list of ids to sorted, de-duplicated `int`s; raises `UserError` on anything else |

### `lr_catalog_data(config_id)` — read

Returns everything the screen needs in one round trip:

```text
{
  products: [{id, name, list_price, barcode, available_in_pos, active,
              lr_pos_archived, pos_categ_ids, taxes_id, image,
              standard_price?}],
  categories: [{id, name, sequence}],
  taxes: [{id, name, amount}],
  default_tax_ids: [int],
  currency: "$",
  can_edit: bool
}
```

Product selection domain (fields as written in `models/pos_config.py`, evaluated in Polish
notation):

```text
sale_ok = True
AND type != "service"
AND (
      ( active = True AND ( available_in_pos = True OR pos_categ_ids != False ) )
      OR lr_pos_archived = True
    )
```

The search runs with `active_test=False` and `limit=500`, ordered by `name, id`. The
`lr_pos_archived` branch is what makes an archived product still visible so it can be
reactivated from the console; products archived from the backend (never flagged) stay
invisible.

Other notes:

* `standard_price` (cost) is inserted into the field list **only** when `can_edit` is true,
  so a cashier's payload never carries cost data.
* Taxes are filtered to `type_tax_use = "sale"`, the config's company and `active = True`,
  ordered `amount desc, id`.
* `default_tax_ids` — the company sale tax (`res.company.account_sale_tax_id`) — pre-fills
  the editor for new products.
* `currency` comes from `config.currency_id.symbol`, falling back to `"$"`.

### `lr_catalog_save(config_id, product_id, vals)` — create or update

Validation, in order:

1. Manager + config resolution + `vals` must be a `dict`.
2. When `product_id` is given: it must exist, must have a `company_id` (global products are
   refused) and that company must be the config's company.
3. `name` is mandatory (stripped); `list_price` / `standard_price` must coerce to a
   non-negative `float`.
4. `barcode` is stripped; when non-empty a duplicate check runs against `product.template`
   excluding the edited product.
5. `available_in_pos` is coerced with `bool()`.
6. `image_1920` accepts a `data:` URL or a raw base64 payload; the content is re-validated
   with `base64.b64decode(..., validate=True)` and capped at `MAX_IMAGE_BYTES`
   (2 MiB). An empty value on an existing product clears the image.
7. `pos_categ_ids` — every id must exist (`pos.category`); written with `Command.set`.
8. `taxes_id` — every id must exist, be `type_tax_use = "sale"` and belong to the config's
   company; written with `Command.set`.
9. Existing product → `product.write(clean)`; new product → defaults are injected
   (`type="consu"`, `is_storable=True`, `sale_ok=True`, `available_in_pos` default `True`,
   `company_id = config.company_id`, and the company sale tax when `taxes_id` was omitted)
   and `product.create(clean)` runs.

The method returns the affected `product.template` id.

> Maintainers: the duplicate-barcode check runs with the default context, so it only sees
> **active** products. A catalog-archived product keeps its barcode and does not block a
> re-use of that code.

### `lr_catalog_archive(config_id, product_id, archive=True)` — soft archive

* Manager + config resolution; the product must exist and belong to the config's company
  (global products refused).
* `archive=True`: refuses with `UserError` when the product appears on a **draft**
  `pos.order.line` ("No puedes archivar un producto con una orden abierta"), then writes
  `{active: False, available_in_pos: False, lr_pos_archived: True}` with `sudo()`.
* `archive=False`: writes `{active: True, available_in_pos: True, lr_pos_archived: False}`.

The product is never deleted: history, recipes and stock links survive; it simply leaves
the POS menu.

```mermaid
stateDiagram-v2
    [*] --> Active: created / listed
    Active --> Active: lr_catalog_save (price, name, photo)
    Active --> OutOfStock: toggle available_in_pos
    OutOfStock --> Active: toggle available_in_pos
    Active --> Archived: lr_catalog_archive(True)<br/>no draft order lines
    OutOfStock --> Archived: lr_catalog_archive(True)
    Archived --> Active: lr_catalog_archive(False)
```

### `models/product_template.py`

| Field | Type | Notes |
| --- | --- | --- |
| `lr_pos_archived` | `Boolean`, default `False` | "Archivado desde el POS". Marks products archived through the console so `lr_catalog_data` keeps listing them for reactivation. |

### `models/lr_dates.py::lr_day_bounds`

```python
def lr_day_bounds(tz_name, start_date, end_date) -> tuple[datetime, datetime]:
    """Convierte [start_date, end_date) locales a UTC naive."""
```

Odoo stores `Datetime` values as naive UTC; business day boundaries, however, are expressed
in the user's timezone. `lr_day_bounds` converts the half-open local range
`[start_date, end_date)` into the UTC-naive pair to use directly in a search domain, using
`zoneinfo.ZoneInfo(tz_name or "UTC")`. It is the addon's shared helper for
day-bucketed filtering (catalog RPCs do not call it; report/dashboard code in other
`la_recaida_*` addons does). Keep it as the single place where that conversion happens
rather than inlining `datetime.combine(...)` arithmetic.

---

## Front-end: `LrCatalogScreen`

### Registration and navigation

```js
registry.category("pos_pages").add("LrCatalogScreen", {
    name: "LrCatalogScreen",
    component: LrCatalogScreen,
    route: `/pos/ui/${odoo.pos_config_id}/catalog`,
    params: {},
});
```

* `static storeOnOrder = false` — the screen keeps its own state; nothing is serialised on
  the current order.
* Entry point: the sidebar module **"carta"** (`LrSidebar.go("carta")` →
  `pos.navigate("LrCatalogScreen")`), and `activeModule()` maps `LrCatalogScreen` back to
  the `carta` module. See
  [la_recaida_branding_addon_pos_navigation_shell.md](la_recaida_branding_addon_pos_navigation_shell.md).
* `back()` returns to `FloorScreen`.
* The asset bundle entry is `point_of_sale._assets_pos` in
  `extra-addons/la_recaida_branding/__manifest__.py`, which ships the JS, the XML template
  and the CSS tokens the screen relies on.

### State

```
products, categories, taxes, defaultTaxIds, currency, canEdit,
selectedId, isNew, activeCategoryId, availFilter, query,
saving, loading, toast, draft
```

`draft` mirrors the editor form (`id, name, list_price, standard_price, barcode,
available_in_pos, active, categoryIds, taxIds, image, newImage`) and is rebuilt by
`selectProduct()` / `startNewProduct()` from the server payload — never mutated directly on
the products list.

### Filters

`getFilteredProducts()` applies three filters on the client:

| Filter | Logic |
| --- | --- |
| Category tab | `activeCategoryId === 0` (Todo) or the product's `pos_categ_ids` contains it |
| Availability (`availFilter`) | `all` / `active` (`available_in_pos`) / `out` (`!available_in_pos`) / `archived` (only `!active` products, which are also `!available_in_pos` because archiving clears the flag) |
| Search (`query`) | substring of `name`, of the **rounded** `list_price`, or of `barcode` |

### Editor behaviour

* Everything is disabled when `canEdit` is false; the header shows a "Solo lectura" pill.
* Price stepper: `adjustPrice(±5)` clamps at 0 and rounds to two decimals.
* Photo: `onImage` rejects files larger than 2 MiB client-side (same limit the server
  enforces) and reads the file as a data URL; only the base64 part (`newImage`) is sent.
* `saveDraft()` builds the payload (`name`, `list_price`, `barcode`, `available_in_pos`,
  `pos_categ_ids`, `taxes_id`, and — for managers only — `standard_price`, plus
  `image_1920` when a new image was picked), guards on empty name, then calls
  `lr_catalog_save`. On success it reloads the catalog, syncs the POS memory and toasts
  "Producto creado." / "Cambios guardados.".
* `archiveProduct()` opens a `ConfirmationDialog` and calls `lr_catalog_archive` with
  `archive = Boolean(draft.active)`.
* `showToast()` writes `state.toast` and clears it after 3 s (`_toastTimer` cleared on
  unmount).
* Errors are always surfaced through `errorMessage(error, fallback)` so the user sees the
  server's Spanish message rather than a stack trace.

### POS memory sync

```js
_syncPosMemory(productId, vals) {
    const posRecord = this.pos.models["product.template"]?.get(productId);
    ...
}
```

Only `name`, `list_price` and `available_in_pos` are patched on the in-memory record.
Category, tax and image changes are re-read from the server by `loadCatalog()` but are not
propagated into the live POS cache — they take effect on the next POS sync/reload.

---

## Process Flows

### Load

```mermaid
sequenceDiagram
    participant M as Manager
    participant S as LrCatalogScreen
    participant P as pos.config RPC
    participant DB as Models
    M->>S: open "carta" module
    S->>P: lr_catalog_data(config_id)
    P->>P: _lr_catalog_require_user()
    P->>P: _lr_catalog_config(config_id)
    P->>DB: search product.template (active_test=False, limit 500)
    P->>DB: search_read pos.category, account.tax
    P->>DB: read res.company sale tax + currency
    DB-->>P: records
    P-->>S: products, categories, taxes, default_tax_ids, currency, can_edit
    S->>S: selectProduct(first) or blankDraft()
```

### Save

```mermaid
sequenceDiagram
    participant M as Manager
    participant S as LrCatalogScreen
    participant P as pos.config
    participant PT as product.template
    M->>S: edit price, barcode, photo, categories
    S->>S: saveDraft() build vals
    S->>P: lr_catalog_save(config_id, product_id, vals)
    P->>P: manager check + company scope check
    P->>PT: validate barcode, image, categories, taxes
    PT-->>P: write() or create() under sudo()
    P-->>S: product id
    S->>P: lr_catalog_data(config_id)
    P-->>S: refreshed payload
    S->>S: _syncPosMemory(id, vals) + toast
```

### Archive / reactivate

```mermaid
sequenceDiagram
    participant M as Manager
    participant S as LrCatalogScreen
    participant CD as ConfirmationDialog
    participant P as pos.config
    participant POL as pos.order.line
    M->>S: click Archivar / Reactivar
    S->>CD: open confirmation
    M->>CD: confirm
    CD->>P: lr_catalog_archive(config_id, product_id, archive)
    P->>POL: search_count(draft lines for product)
    alt open draft lines
        P-->>CD: UserError "No puedes archivar un producto con una orden abierta."
    else none
        P->>P: sudo write active / available_in_pos / lr_pos_archived
        P-->>S: True
        S->>S: loadCatalog() + _syncPosMemory + toast
    end
```

---

## Interaction with Other Modules

| Module / page | Relationship |
| --- | --- |
| [pos_navigation_shell](la_recaida_branding_addon_pos_navigation_shell.md) | The sidebar module `carta` is the only entry point to the screen and owns `activeModule()` mapping |
| [readable_feedback](la_recaida_branding_addon_readable_feedback.md) | `errorMessage()` / `initial()` helpers consumed by the screen, plus the toast styling |
| [order_guards_and_bills](la_recaida_branding_addon_order_guards_and_bills.md) | Shares `res.users.lr_is_pos_manager()` as the authority check |
| [la_recaida_pos_admin_addon](../la_recaida_pos_admin_addon.md) | The admin console edits `product.template` from the backend side; the inventory screen (`LrInventoryScreen`) complements the catalog view |
| [la_recaida_inventory_addon](../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon.md) | Recipes reference the same `product.template` records; archiving is soft so recipes and consumption events stay intact |
| [la_recaida_audit_addon](../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon.md) | `auditlog` rules and price-change events observe the same writes |
| [la_recaida_pos_config_addon](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_config_addon.md) | Backup/restore of POS configuration includes the menu products |
| [repository_tooling](../../Engineering,_deployment,_recovery,_and_data_lifecycle/repository_tooling_and_config.md) | QA scripts in `qa/package.json` (e.g. `test:screens`) exercise the POS screens |

---

## Known Quirks and Caveats

1. **Duplicate barcode check ignores archived products** (default `active_test`), so a
   catalog-archived item does not block re-using its barcode on another product.
2. **Archived filter semantics.** `availFilter === "archived"` only matches products that
   are both `active === false` and `available_in_pos === false`. Because
   `lr_catalog_archive` always clears `available_in_pos`, this holds — but if a future
   change lets an archived product stay "available", the filter would hide it.
3. **`_syncPosMemory` is partial** — only `name`, `list_price`, `available_in_pos` are
   patched on the live POS model. Category/tax/image edits need a POS reload.
4. **Error copy.** `saveDraft()` and `archiveProduct()` use `"No se pudo cargar la carta."`
   as the fallback message even on write failures; the server message shows through when
   present, but the fallback is misleading.
5. **Cost visibility is payload-level.** Cashiers never receive `standard_price`; do not
   compute it in the browser from other fields.
6. **`sudo()` is intentional.** Both write RPCs elevate after validating role and company.
   Do not "fix" this by widening `product.template` ACLs instead.

---

## Extension Guide

### Add an editable field to the console

1. Add the field to the `fields` list in `lr_catalog_data` (and to the row mapping).
2. Validate and normalise it in `lr_catalog_save` (reject with `UserError` on bad input —
   never let raw `vals` reach `write()`).
3. Add it to `blankDraft()` / `selectProduct()` and to the payload built by `saveDraft()` in
   `catalog_screen.js`.
4. Render it in `static/src/xml/catalog_screen.xml`, remembering
   `t-att-disabled="!this.state.canEdit"`.
5. If the field must be visible immediately in the POS grid, extend `_syncPosMemory()`.

### Add a new RPC-backed filter (server side)

Prefer extending the client-side filter first (`getFilteredProducts()`); pushing a filter
to the server means adding a parameter to `lr_catalog_data`, updating the `orm.call` in
`loadCatalog()` and keeping the `limit=500` ceiling in mind.

### Change who may edit the menu

Change **only** `res.users.lr_is_pos_manager()`. Every `la_recaida_*` addon delegates to
it; duplicating the group check locally will make the permission matrix drift.

---

## Testing

* The RPCs are plain `@api.model` methods, so they can be exercised from an Odoo shell or a
  tour: create a user in `point_of_sale.group_pos_user` (not manager) and assert
  `lr_catalog_data` returns `can_edit: False` and hides `standard_price`, while
  `lr_catalog_save` raises `AccessError`.
* Archiving must be tested against an open draft order: the `UserError` path is the one
  that protects a bill in progress.
* `lr_day_bounds` is a pure function (`date` + tz name → UTC-naive pair) and can be unit
  tested without a database, including the DST edge in the user's timezone.
* End-to-end coverage of the POS screens is driven from `qa/package.json`
  (`npm run test:screens`, Playwright) — see
  [repository_tooling](../../Engineering,_deployment,_recovery,_and_data_lifecycle/repository_tooling_and_config.md).

---

## Related Pages

* [../la_recaida_branding_addon.md](../la_recaida_branding_addon.md) — addon overview, dependencies and asset bundles
* [la_recaida_branding_addon_pos_navigation_shell.md](la_recaida_branding_addon_pos_navigation_shell.md) — sidebar rail, module navigation, route registration
* [la_recaida_branding_addon_order_guards_and_bills.md](la_recaida_branding_addon_order_guards_and_bills.md) — `pos.order` payment roles, pre-bills and receipt printing
* [la_recaida_branding_addon_readable_feedback.md](la_recaida_branding_addon_readable_feedback.md) — error/toast helpers used by this screen
* [../../User_experience,_branding,_and_administrative_interfaces.md](../../User_experience,_branding,_and_administrative_interfaces.md) — parent section
