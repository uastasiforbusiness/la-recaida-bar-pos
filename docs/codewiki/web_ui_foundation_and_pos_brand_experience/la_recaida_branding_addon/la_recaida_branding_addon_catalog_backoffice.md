# Catalog Backoffice (`la_recaida_branding` — Carta y precios)

The **catalog backoffice** is the in-POS "Carta" screen: a full product catalog editor rendered
inside the Point of Sale shell (`LrCatalogScreen`) backed by a small, permission-gated RPC surface
declared on `pos.config` (`lr_catalog_data`, `lr_catalog_save`, `lr_catalog_archive`).

It lets a POS manager browse the whole sellable catalog (including archived and out-of-POS
products), edit names, sale prices, costs, barcodes, POS categories, taxes and product images, and
archive/reactivate products — all **without leaving the POS** and without granting blanket write
access to `product.template`.

This page documents only the *catalog backoffice* slice of the `la_recaida_branding` addon. For the
rest of the addon (receipts, pay-role guards, sidebar, shell) see
[la_recaida_branding_addon.md](../la_recaida_branding_addon.md).

---

## 1. Purpose and scope

| Aspect | Detail |
| --- | --- |
| Screen | `LrCatalogScreen` (OWL component, `pos_pages` route `/pos/ui/<config_id>/catalog`) |
| Server RPC owner | `pos.config` (model extension, `@api.model` methods) |
| Writes to | `product.template`, and reads `pos.category`, `account.tax`, `pos.order.line`, `pos.config.company_id` |
| New field | `product.template.lr_pos_archived` (marks "archived from the POS") |
| Permission authority | `res.users.lr_is_pos_manager()` — the single manager check for every `la_recaida_*` addon |
| Manifest | `la_recaida_branding` v20.0.2.23.0, depends on `point_of_sale`, `pos_restaurant`, `pos_hr`, `l10n_mx`, `stock`, `hr` |

Design goals visible in the code:

1. **No ACL widening.** POS managers only have read on products; the validated write is elevated with
   `.sudo()` *after* the manager check instead of granting `write` on `product.template`.
2. **Server-side authority.** Every guard (manager, POS user, company scope, validation) is enforced
   in Python; the browser only decides what to *show* (`can_edit`).
3. **Non-destructive removal.** "Archive" never deletes: it flips `active` / `available_in_pos` and
   sets `lr_pos_archived`, so history (orders, KDS, reports) stays intact and the product can be
   reactivated from the same screen.

---

## 2. Component map

```mermaid
flowchart TD
    subgraph Client["POS client (OWL, bundled in point_of_sale._assets_pos)"]
        Screen["LrCatalogScreen<br/>static/src/js/catalog_screen.js"]
        Template["catalog_screen.xml<br/>la_recaida_branding.LrCatalogScreen"]
        Utils["utils.js<br/>errorMessage, initial"]
        Sidebar["pos_sidebar.js<br/>module rail -> carta"]
    end

    subgraph Server["Odoo 20 backend"]
        PosConfig["pos.config<br/>models/pos_config.py"]
        Users["res.users<br/>lr_is_pos_manager"]
        ProdT["product.template<br/>lr_pos_archived"]
        Categ["pos.category"]
        Tax["account.tax"]
        OrderLine["pos.order.line"]
        Company["res.company<br/>account_sale_tax_id"]
    end

    Template --> Screen
    Sidebar -->|"navigate('LrCatalogScreen')"| Screen
    Screen --> Utils
    Screen -->|"orm.call lr_catalog_data"| PosConfig
    Screen -->|"orm.call lr_catalog_save"| PosConfig
    Screen -->|"orm.call lr_catalog_archive"| PosConfig
    PosConfig --> Users
    PosConfig --> ProdT
    PosConfig --> Categ
    PosConfig --> Tax
    PosConfig --> OrderLine
    PosConfig --> Company
```

### Core components in this module

| Component | File | Role |
| --- | --- | --- |
| `__file__` (manifest) | `extra-addons/la_recaida_branding/__manifest__.py` | Wires `catalog_screen.js` + `catalog_screen.xml` into the POS asset bundle |
| `PosConfig` | `extra-addons/la_recaida_branding/models/pos_config.py` | All catalog RPC methods, permission gates and validation |
| `ProductTemplate` | `extra-addons/la_recaida_branding/models/product_template.py` | `lr_pos_archived` boolean flag |
| `ResUsers` | `extra-addons/la_recaida_branding/models/res_users.py` | `lr_is_pos_manager()` manager authority |
| `LrCatalogScreen` | `extra-addons/la_recaida_branding/static/src/js/catalog_screen.js` | The screen: loading, filtering, draft editing, saving, archiving |
| Template | `extra-addons/la_recaida_branding/static/src/xml/catalog_screen.xml` | Two-pane layout: product grid + editor aside |

---

## 3. Public RPC contract

All three entry points live on `pos.config` and are called from the browser through the POS data
service (`this.pos.data.orm.call("pos.config", "<method>", [...])`).

| Method | Signature | Guard | Returns |
| --- | --- | --- | --- |
| `lr_catalog_data` | `(config_id)` | `_lr_catalog_require_user()` — `point_of_sale.group_pos_user` | `{products, categories, taxes, default_tax_ids, currency, can_edit}` |
| `lr_catalog_save` | `(config_id, product_id, vals)` | `_lr_catalog_require_manager()` | `product_id` (int) |
| `lr_catalog_archive` | `(config_id, product_id, archive=True)` | `_lr_catalog_require_manager()` | `True` |

### Internal helpers

| Helper | Purpose |
| --- | --- |
| `_lr_catalog_is_manager()` | Delegates to `self.env.user.lr_is_pos_manager()` |
| `_lr_catalog_require_manager()` | Raises `AccessError` ("Solo un encargado puede modificar la carta.") |
| `_lr_catalog_require_user()` | Raises `AccessError` if the user lacks `point_of_sale.group_pos_user` |
| `_lr_catalog_config(config_id)` | Coerces the id, checks existence and that `config.company_id in env.companies` |
| `_lr_catalog_image(image)` | Sniffs the magic bytes of the base64 payload and builds a `data:<mime>;base64,...` URL (PNG / JPEG / WebP / SVG) |
| `_lr_catalog_int_ids(value)` | Coerces a list of ids, raising `UserError` on garbage; returns a de-duplicated sorted list |

> Note: the *read* path requires only the POS user group, so a cashier can **view** the carta; the
> `can_edit` flag returned by `lr_catalog_data` is `False` for them and the template renders the
> editor as read-only ("Solo lectura").

---

## 4. Read flow — `lr_catalog_data`

```mermaid
sequenceDiagram
    participant U as Operator (POS)
    participant S as LrCatalogScreen
    participant C as pos.config
    participant P as product.template

    U->>S: open "Carta" module
    S->>C: lr_catalog_data(config_id)
    C->>C: _lr_catalog_require_user()
    C->>C: _lr_catalog_config(config_id)
    C->>P: search(active_test=False, limit=500)
    P-->>C: sale_ok, non-service rows
    C->>C: read(fields) + image -> data URL
    C-->>S: products, categories, taxes, default_tax_ids, currency, can_edit
    S->>S: state.products / selectProduct(...)
```

**Product domain.** `sale_ok = True`, `type != service`, and the product must be either
`active = True` **and** listed in the POS in some way (`available_in_pos = True` **or** it has POS
categories), **or** it carries `lr_pos_archived = True` (so POS-archived products remain visible and
reactivatable). Sorted by `name, id`, hard-limited to 500 rows.

**Fields.** `name`, `list_price`, `barcode`, `available_in_pos`, `active`, `lr_pos_archived`,
`pos_categ_ids`, `taxes_id`, `image_128` — plus `standard_price` **only** when `can_edit` is true, so
cost data never reaches a non-manager client.

**Supporting data.** All `pos.category` records (`name`, `sequence`), the active sale taxes of the
POS company (`account.tax` filtered by `type_tax_use = sale`, `company_id`, `active`), the company
default sale tax (`account_sale_tax_id`) used to pre-fill new products, and the currency symbol.

---

## 5. Write flow — `lr_catalog_save`

```mermaid
flowchart TD
    A["saveDraft() in LrCatalogScreen"] --> B{"canEdit?"}
    B -- no --> B1["toast: Solo un encargado puede modificar la carta"]
    B -- yes --> C["orm.call lr_catalog_save(config_id, product_id, vals)"]
    C --> D["_lr_catalog_require_manager()"]
    D --> E["_lr_catalog_config(config_id)"]
    E --> F{"vals is dict?"}
    F -- no --> F1["UserError: datos no válidos"]
    F -- yes --> G{"existing product?"}
    G -- yes --> H["company_id must be set and equal to config company"]
    G -- no --> I["create path"]
    H --> J["validate name, prices, barcode, image, categories, taxes"]
    I --> J
    J --> K{"all valid?"}
    K -- no --> K1["UserError -> toast"]
    K -- yes --> L["product.write(clean)  (sudo)"]
    L --> M["return product.id"]
    I --> N["defaults: type consu, is_storable, sale_ok,<br/>available_in_pos True, company_id, default tax"]
    N --> L
```

### Validation rules (server side)

* **Name** — required, trimmed, non-empty.
* **`list_price` / `standard_price`** — coerced to float, must be `>= 0`.
* **`barcode`** — trimmed; uniqueness checked against other `product.template` records; empty
  becomes `False`.
* **`available_in_pos`** — coerced to bool.
* **`image_1920`** — accepts a `data:` URL or raw base64, validates strict base64, rejects payloads
  over **2 MB** (`MAX_IMAGE_BYTES`), passes `False` to clear an existing image.
* **`pos_categ_ids` / `taxes_id`** — every id must exist; taxes must be `type_tax_use = sale` and
  belong to the POS company. Applied with `Command.set([...])`.
* **Company scoping** — editing an existing product requires `product.company_id` to be set (global
  products are refused: *"No se puede editar un producto global desde el consola de un POS."*) and to
  match the `pos.config` company.
* **Creation defaults** — new products are created as `type = consu`, `is_storable = True`,
  `sale_ok = True`, `available_in_pos = True` (unless supplied), scoped to the POS company, and get
  the company default sale tax when no `taxes_id` is provided.

> All writes go through a **sudo** browse of `product.template` *after* the manager gate, which is
> why POS managers never need product write ACLs.

---

## 6. Archive / reactivate flow

```mermaid
flowchart LR
    A["archiveProduct() + ConfirmationDialog"] --> B["lr_catalog_archive(config_id, product_id, archive)"]
    B --> C["manager + config + company checks"]
    C --> D{"archive = true?"}
    D -- yes --> E{"open draft pos.order.line<br/>using the product?"}
    E -- yes --> F["UserError: no puedes archivar<br/>un producto con una orden abierta"]
    E -- no --> G["active=False, available_in_pos=False,<br/>lr_pos_archived=True"]
    D -- no --> H["active=True, available_in_pos=True,<br/>lr_pos_archived=False"]
```

* **Guard against orphaning live tickets** — the archiving path counts draft `pos.order.line`
  records referencing the template and refuses when any exist.
* **Reversible** — reactivating restores `active` and `available_in_pos` and clears
  `lr_pos_archived`, which makes the product immediately orderable again.
* Note the flag semantics differ from the POS **86** ("agotado") flow implemented in
  [la_recaida_pos_admin_addon.md](../../pos_administration_and_configuration/la_recaida_pos_admin_addon.md):
  the catalog only toggles `available_in_pos` via a save/archive, whereas 86 additionally manages
  `lr_min_stock`, `lr_86_manual` and `lr_86_reason` and the recipe cascade. Use the catalog for
  *curation* (price, name, availability) and the inventory screen for *stock availability*.

---

## 7. Frontend: `LrCatalogScreen`

### Registration

```js
registry.category("pos_pages").add("LrCatalogScreen", {
    name: "LrCatalogScreen",
    component: LrCatalogScreen,
    route: `/pos/ui/${odoo.pos_config_id}/catalog`,
    params: {},
});
```

The screen is reached from the module rail (`pos_sidebar.js` → module `carta` →
`this.pos.navigate("LrCatalogScreen")`) and from the manager console (`LrAdminScreen.openCarta()`).
The rail also highlights `carta` whenever the current router screen is `LrCatalogScreen`.

### State machine (reactive `proxy`)

| State | Meaning |
| --- | --- |
| `products`, `categories`, `taxes`, `defaultTaxIds`, `currency`, `canEdit` | Mirror of the `lr_catalog_data` payload |
| `selectedId`, `isNew` | Which product is loaded in the editor; `isNew` marks the "new product" draft |
| `activeCategoryId`, `availFilter`, `query` | Client-side filters (category tab, availability chip, free text) |
| `draft` | Working copy of the edited product (name, prices, barcode, category/tax ids, image) |
| `saving`, `loading`, `toast` | UI feedback flags |

### Behaviour highlights

* **`loadCatalog()`** — calls the ORM, then re-selects the previously selected product, the first
  product, or resets to a blank draft. Keeps `isNew` drafts untouched so a refresh never destroys
  unsaved creation input.
* **`getFilteredProducts()`** — applies category membership, the `availFilter` chip
  (`all` / `active` / `out` / `archived`) and a free-text match over name, rounded price and barcode.
  Archived rows appear only under the *Archivados* chip.
* **`saveDraft()`** — validates locally (name required, non-negative values), then maps the draft to
  the RPC payload (`name`, `list_price`, `barcode`, `available_in_pos`, `pos_categ_ids`, `taxes_id`,
  `standard_price` only if `canEdit`, `image_1920` only if a new image was picked). On success it
  reloads the catalog, calls `_syncPosMemory()` and toasts *"Producto creado."* / *"Cambios
  guardados."*.
* **`_syncPosMemory(productId, vals)`** — patches the in-memory `pos.models["product.template"]`
  record (name, price, availability) so the rest of the POS reflects the change without a full
  reload.
* **`archiveProduct()`** — wraps `lr_catalog_archive` in a `ConfirmationDialog`; the same button
  archives or reactivates depending on `draft.active`.
* **Image uploads** — `onImage()` rejects files over 2 MB client-side and reads the file as a data
  URL via `FileReader`.
* **Errors** — every failure is surfaced through `errorMessage(error, fallback)` from `utils.js`
  (part of the [readable errors](la_recaida_branding_addon_readable_errors.md) module).

### Layout

`catalog_screen.xml` renders a two-pane layout: `section.lr-catalog-main` (toolbar with search +
availability chips, category tabs, product card grid) and `aside.lr-catalog-editor` (photo picker,
name, price stepper ±5, cost, barcode, category and tax checklists, availability toggle and the
`Nuevo Producto` / `Archivar` / `Guardar` action bar). All editable inputs are disabled when
`canEdit` is false.

---

## 8. Permission model

```mermaid
flowchart TD
    A["res.users.lr_is_pos_manager()"] --> B["has_group point_of_sale.group_pos_manager"]
    A --> C["has_group base.group_system (break-glass)"]
    B --> D["Catalog write / archive allowed"]
    C --> D
    A -.-> E["Also used by pos_admin, pos_config, employees"]
```

`lr_is_pos_manager()` in `models/res_users.py` is the **single authority** for "POS manager": no
other `la_recaida_*` addon redefines it, they all delegate. Because `pos_hr` forces its users to the
manager role in core Odoo 20, `base.group_system` is kept as the break-glass path.

Additional layers implemented in `pos_config.py`:

* `point_of_sale.group_pos_user` is required even for reading the catalog.
* `config.company_id` must be inside `self.env.companies` (multi-company isolation).
* Global (`company_id = False`) products cannot be edited or archived from a POS console.
* The RPC methods accept **no trust from the client** about identity — the manager check is always
  evaluated on `self.env.user` server-side.

---

## 9. Data model additions

| Model | Field | Type | Notes |
| --- | --- | --- | --- |
| `product.template` | `lr_pos_archived` | `Boolean`, default `False` | "Archivado desde el POS": makes archived products listable and reactivatable from the carta, and lets the read domain include rows that `active = False` |

Related fields consumed by this module (defined elsewhere):

* `pos.config.lr_theme`, `pos.config.lr_floor_view`, `pos.config.lr_menu_filter` —
  [la_recaida_pos_config_addon.md](../../pos_administration_and_configuration/la_recaida_pos_config_addon.md).
  `lr_menu_filter` narrows which categories the POS menu shows; the catalog itself always lists all
  `pos.category` records.
* `product.template.lr_min_stock`, `lr_86_manual`, `lr_86_reason` —
  [la_recaida_pos_admin_addon.md](../../pos_administration_and_configuration/la_recaida_pos_admin_addon.md).

---

## 10. Manifest, assets and packaging

From `extra-addons/la_recaida_branding/__manifest__.py` (version `20.0.2.23.0`):

* `point_of_sale._assets_pos` includes `catalog_screen.js` and `catalog_screen.xml` (alongside
  `tools_screen`, `pos_sidebar`, `pos_shell`, `notify`, `payment_feedback`, `comanda`, `login_pin`
  and the CSS token/component/branding/shell stylesheets).
* `point_of_sale.customer_display_assets` reuses `tokens.css`, `components.css` and `branding.css`
  so the catalog styling tokens stay consistent with the customer display.
* `data` loads `views/lr_actions.xml` (backend shortcuts `lr-inventario`, `lr-personal`),
  `views/pos_title_views.xml` and `views/pos_receipt_views.xml`.
* Assets are rebuilt/re-bundled on container start; see
  [runtime_deployment_configuration.md](../../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md)
  for the compose stack and entrypoint that regenerate the POS asset bundles.

---

## 11. Interaction with other modules

| Module | Interaction |
| --- | --- |
| [la_recaida_pos_admin_addon.md](../../pos_administration_and_configuration/la_recaida_pos_admin_addon.md) | `LrAdminScreen.openCarta()` navigates to `LrCatalogScreen`; `LrInventoryScreen` toggles `available_in_pos` (86) on the same products, so both screens must agree on company scoping |
| `la_recaida_branding` (shell) | The sidebar module `carta` routes to this screen; the shell decides theme/floor view, the catalog only inherits the CSS tokens |
| `la_recaida_pos_config` | Adds `lr_menu_filter`/`lr_pos_menu` (menu vigency). Catalog lists every `pos.category`; the POS menu filter happens on the product screen |
| `la_recaida_pos_ops` / `la_recaida_kds` | Consume `pos.category` (KDS station per category) and product availability; the catalog is the editor that keeps `available_in_pos` truthful |
| `auditlog` | `pos.config` RPC writes are audited by the audit rules maintained in `la_recaida_pos_admin`/`la_recaida_inventory`; see [auditlog_addon_rule_engine.md](../../audit_compliance_and_quality_assurance/auditlog_addon/auditlog_addon_rule_engine.md) |
| `la_recaida_branding` (order/pay role) | `PosOrder._lr_check_pay_role` uses the same manager authority; see [la_recaida_branding_addon_order_pay_role_and_receipts.md](la_recaida_branding_addon_order_pay_role_and_receipts.md) |
| QA | `qa/package.json` exposes Playwright suites (`test:screens` covers POS screens incl. the carta); see [qa_and_audit.md](../../audit_compliance_and_quality_assurance/qa_and_audit.md) |

---

## 12. Known limits and operational notes

* The catalog read is capped at **500 product templates** and returns only products that are
  `sale_ok`, non-service and either POS-available or POS-archived — a product that was archived from
  the Odoo backend (without `lr_pos_archived`) is intentionally **not** reachable from the POS.
* Images are limited to **2 MB** on both sides; larger uploads are rejected with a toast before any
  RPC.
* Barcodes are globally unique across `product.template`; the error surface is a `UserError` toast.
* Archiving is refused while the product is on an open (draft) order; the operator must close the
  ticket first.
* The screen holds no order state (`static storeOnOrder = false`), so navigating to the carta never
  alters the current ticket.
* Response payloads never include `standard_price` for non-managers — do not use this RPC as a cost
  reporting channel.
