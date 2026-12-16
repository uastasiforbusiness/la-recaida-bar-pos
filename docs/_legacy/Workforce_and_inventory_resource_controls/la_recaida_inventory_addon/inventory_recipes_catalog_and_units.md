# Inventory Recipes, Catalog and Units

The **recipes, catalog and units** slice of `la_recaida_inventory` is the *definition layer* of
recipe-based inventory control. It owns the catalog of bill-of-materials for products sold in the
La Recaída POS (`lr.recipe` / `lr.recipe.version` / `lr.recipe.line`), the per-product costing and
margin fields derived from those recipes (`product.product`), and the unit-conversion helper used to
validate and price ingredients (`uom.uom`).

It answers *what* a sold item consumes and *at what cost*; it does **not** decide *when* ingredients
are deducted. The consumption mechanics (events, stock moves, 86 cascades, waste, counts) live in
[sibling page](inventory_consumption_and_86_tracking.md) and
[POS inventory integration](pos_inventory_integration.md); this page is referenced by both.

---

## 1. Purpose and scope

| Concern | Where it lives | Notes |
| --- | --- | --- |
| Recipe catalog (aggregate root) | `lr.recipe` | One active recipe per sold variant per company |
| Versioned, immutable formulation | `lr.recipe.version` | `draft → published → archived` |
| Ingredient lines + waste % | `lr.recipe.line` | Only editable while the version is `draft` |
| Recipe cost / margin at product level | `product.product` (`lr_cost_estimated`, `lr_margin*`) | Consumed by the costing report |
| Unit compatibility check | `uom.uom._lr_category_root()` | Odoo 20 `parent_path` root acts as the category |

Out of scope here: stock deductions, consumption events, waste records, physical counts, 86 flags,
and the POS console entry points. Those are documented in
[la_recaida_inventory_addon](../la_recaida_inventory_addon.md).

---

## 2. Component and dependency map

```mermaid
flowchart TB
    subgraph CORE["Recipes, catalog and units (this page)"]
        R["lr.recipe"]
        V["lr.recipe.version"]
        L["lr.recipe.line"]
        P["product.product (lr_cost_*, lr_margin*)"]
        U["uom.uom (_lr_category_root)"]
        R -->|"version_ids"| V
        V -->|"line_ids"| L
        L -->|"ingredient_id"| P
        L -->|"uom_id"| U
        R -->|"product_id"| P
    end

    subgraph CONSUME["Consumption layer (other page)"]
        EV["lr.consume.event"]
        OL["pos.order.line"]
        CFG["pos.config"]
        C86["lr.inventory.86"]
    end

    subgraph EXT["External addons"]
        KDS["la_recaida_kds<br/>kds_state / kds_station"]
        OPS["la_recaida_pos_ops"]
        ADMIN["la_recaida_pos_admin<br/>lr_min_stock / lr_86_manual"]
    end

    OL -->|"_lr_published_version_for"| R
    OL -->|"_lr_stock_qty(1.0)"| L
    EV -->|"recipe_snapshot"| V
    CFG -->|"published versions"| V
    C86 -->|"cascade by ingredients"| L
    OL --- KDS
    OL --- OPS
    C86 --- ADMIN

    classDef core fill:#e8f0fe,stroke:#4285f4
    class R,V,L,P,U core
```

The recipe catalog is a *passive* dependency for the consumption layer: `pos.order.line` resolves the
published version at the moment of preparation, freezes its ingredient list into a JSON snapshot, and
never re-reads the recipe afterwards. This guarantees that editing or republishing a recipe never
retroactively changes the stock impact of already-prepared lines.

---

## 3. Data model

```mermaid
flowchart LR
    ProductVariant["product.product<br/>(sold variant)"]
    Ingredient["product.product<br/>(storable ingredient)"]
    Unit["uom.uom"]

    ProductVariant -->|"product_id (restrict)"| Recipe["lr.recipe<br/>name, active, company_id"]
    Recipe -->|"1..n version_ids (cascade)"| Version["lr.recipe.version<br/>name, state, published_at"]
    Version -->|"1..n line_ids (cascade)"| Line["lr.recipe.line<br/>sequence, qty, waste_pc, is_modifier"]
    Line -->|"ingredient_id (restrict, is_storable)"| Ingredient
    Line -->|"uom_id (restrict)"| Unit
    Ingredient -->|"uom_id"| Unit
    Recipe -.->|"current_version_id (compute)"| Version
```

### 3.1 `lr.recipe` — recipe root

| Field | Type | Purpose |
| --- | --- | --- |
| `name` | Char, required | Human label shown in the recipe list |
| `product_id` | Many2one `product.product`, required, `ondelete="restrict"`, indexed | The **sold** variant whose consumption the recipe defines |
| `active` | Boolean | Archive flag; only active recipes are matched at consumption time |
| `company_id` | Many2one `res.company`, required, default current company | Multi-company isolation |
| `current_version_id` | Computed Many2one | The single `published` version, if any |
| `version_ids` | One2many `lr.recipe.version` | Full formulation history |
| `cost_estimated`, `sale_price`, `margin`, `margin_pc` | Computed Floats, `group_pos_manager` only | Costing summary (see §5) |
| `note` | Text | Free-form |

**Key helpers**

- `_lr_published_version()` — returns `current_version_id` when it is `published`, otherwise an empty
  recordset. Used by the POS line before creating a consumption event, so "no published recipe" is a
  safe, silent no-op.
- `_lr_published_version_for(product, company)` — model-level lookup by `(product_id, company_id,
  active=True)` with `limit=1`; returns the published `lr.recipe.version` or an empty recordset. This
  is the public entry point for the consumption layer and for the 86 dependency calculations.

**Uniqueness invariant** — `_check_single_active_recipe` (`@api.constrains("product_id",
"company_id", "active")`): at most one *active* recipe per `(product, company)`. Archived recipes do
not count, so a product can accumulate inactive history.

### 3.2 `lr.recipe.version` — frozen formulation

| Field | Notes |
| --- | --- |
| `recipe_id` | Many2one, required, `cascade`, indexed |
| `name` | Char, `copy=False`; auto-filled as `v{n}` when the caller omits it |
| `state` | Selection `draft / published / archived`, default `draft`, `copy=False`, indexed |
| `published_at` | Datetime, `readonly`, `copy=False`; written only by `action_publish` |
| `line_ids` | One2many `lr.recipe.line` |
| `company_id`, `product_id` | Related from the recipe, **stored** and indexed (needed by the multi-company `ir.access` rules and by snapshot lookups) |
| `cost_estimated` | Sum of `line_ids.cost_estimated` |
| `note` | Text |

### 3.3 `lr.recipe.line` — ingredient

| Field | Notes |
| --- | --- |
| `version_id` | Many2one, `cascade`, indexed |
| `sequence` | Integer, default 10 (drag handle in the list view) |
| `ingredient_id` | Many2one `product.product`, `restrict`, domain `is_storable = True` |
| `qty` | Float, "Cantidad por unidad vendida", digits `Product Unit` |
| `uom_id` | Many2one `uom.uom`, `restrict` — the recipe's own unit |
| `waste_pc` | Float percentage, 0–100, added on top of the theoretical quantity |
| `is_modifier` | Boolean — modifier-dependent ingredient (excluded from automatic consumption snapshots) |
| `cost_estimated` | Computed: `_lr_stock_qty(1.0) × ingredient.standard_price` |

---

## 4. Version lifecycle and immutability

```mermaid
stateDiagram-v2
    [*] --> draft: create version
    draft --> published: action_publish
    published --> archived: action_publish (newer version) or action_archive
    archived --> [*]: never deleted through the UI
    draft --> [*]: unlink allowed
```

### 4.1 Transition rules

`action_publish` refuses to publish when:

1. the version is already `published` (no-op instead of error);
2. `line_ids` is empty — *"Una receta sin ingredientes no se puede publicar."*;
3. the sold product is **storable** — `pos_stock` already deducts storable products at payment, so
   publishing a recipe on them would double-deduct. Message: *"%(product)s tiene seguimiento de
   inventario. La receta es para productos preparados no almacenables."*

When it succeeds, the previously published version of the same recipe is archived first, then the
target version is written with `state="published"` and `published_at=now()`. `_check_single_published`
guarantees at most one published version per recipe at the database level as well.

`action_archive` moves a published version to `archived` and leaves the recipe with no published
version, which silently disables recipe consumption for that product.

### 4.2 The private transition sentinel (INV-5)

`state` and `published_at` are writable **only** from inside the module. Both `create` and `write` on
`lr.recipe.version` intersect the incoming `vals` with `_LR_RECIPE_STATE_FIELDS` and raise
`AccessError` unless one of these holds:

- `self.env.su` is true (real superuser mode), **or**
- the context carries `lr_recipe_transition` **identical by object identity** to the module-private
  sentinel `_LR_RECIPE_TRANSITION = object()`.

The sentinel is a Python `object()` instance, which cannot be produced by JSON-RPC clients (a client
value is always a primitive/collection, never the same object). Identity comparison, not equality, is
used — so passing `lr_recipe_transition: true` from the POS or from an RPC call is rejected. The
internal actions attach it via `with_context(lr_recipe_transition=_LR_RECIPE_TRANSITION)`.

### 4.3 Other write guards

| Operation | Guard |
| --- | --- |
| `write` on a non-draft version without the sentinel | `UserError`: *"Una versión publicada o archivada ya no se edita. Crea una versión nueva para cambiar la receta."* |
| `unlink` on a non-draft version | `UserError`: *"Solo se pueden borrar versiones en borrador."* |
| `lr.recipe.line` create/write/unlink | `_lr_require_draft()` → `UserError`: *"Los ingredientes de una versión publicada no se editan. Crea una versión nueva."* |

The practical workflow is therefore **copy-forward**: duplicate the published ingredients into a new
draft version, edit, then publish; the previous version stays as audit history.

```mermaid
sequenceDiagram
    participant M as POS manager
    participant V as lr.recipe.version
    participant R as lr.recipe
    participant P as product.product

    M->>V: create (draft) with v(n+1) name
    M->>V: write ingredient lines (draft only)
    M->>V: action_publish()
    V->>P: check is_storable
    alt product is storable
        V-->>M: UserError (recipe is for prepared, non-storable items)
    else not storable
        V->>R: archive previous published version (sentinel)
        V->>V: write state=published, published_at=now (sentinel)
        V-->>M: True
    end
```

---

## 5. Costing and margin pipeline

Cost flows **upwards** from the ingredient to the recipe, and then **outwards** to the product
catalog. It is an *estimate*: it never touches `lst_price` and is explicitly documented as
non-accounting.

```mermaid
flowchart LR
    A["line.qty<br/>× (1 + line.waste_pc/100)"] --> B["_lr_stock_qty(1.0)<br/>convert to ingredient UoM, HALF-UP"]
    B --> C["line.cost_estimated<br/>= stock_qty × ingredient.standard_price"]
    C --> D["version.cost_estimated<br/>= sum(line_ids.cost_estimated)"]
    D --> E["recipe.cost_estimated<br/>= current_version_id.cost_estimated"]
    D --> F["product.lr_cost_estimated<br/>(published version, best match)"]
    G["product.standard_price"] --> F
    H["product.lst_price"] --> I["lr_price_net<br/>(taxes removed)"]
    F --> J["lr_margin = lr_price_net − lr_cost_estimated"]
    I --> J
    J --> K["lr_margin_pc = margin / lr_price_net × 100"]
```

### 5.1 Cost source precedence (`product.product._compute_lr_cost`)

1. A **published, active recipe of the current company** for that variant → `lr_cost_source =
   "recipe"`, value = that version's `cost_estimated`.
2. Otherwise `standard_price` if non-zero → `"standard"`.
3. Otherwise `0.0` and `"none"`.

Only one version cost per product is kept (`setdefault` on the lookup dictionary); the
single-published-version invariant makes this deterministic.

### 5.2 Net price and margin

`lr_price_net` calls `account.tax.compute_all` on `lst_price` and takes `total_excluded` — the
margin base is the price **without** the included VAT, matching how the bar prices its menu.

When `lr_cost_source == "none"` the margin fields are set to `False` instead of `100 %`. This is a
deliberate design decision: an uncosted product must not be displayed as infinitely profitable. The
costing list view reflects this with `decoration-warning="lr_cost_source == 'none'"` and
`decoration-danger="lr_margin &lt; 0"`.

### 5.3 Recipe-level margin

`lr.recipe.margin` uses `product_id.lr_price_net` (the variant's net price) minus
`cost_estimated`, and `margin_pc` divides by that net price, defaulting to `0.0` when the net price is
zero.

---

## 6. Unit conversion and the category root

Odoo 20 removed `uom.category`'s `category_id` field in favour of a hierarchy. Compatibility between
two units is therefore decided by the **root of the unit tree**:

```python
def _lr_category_root(self):
    self.ensure_one()
    return self.parent_path.split("/")[0] if self.parent_path else str(self.id)
```

- Two units are convertible only if they share the same root id (the first segment of `parent_path`).
- If a unit has no `parent_path` (unlikely, but possible on freshly created records), its own id is
  used, so it is compared as a root of itself.
- This helper is the reason the module does not depend on `category_id`, which keeps the addon
  installable on Odoo 20+.

`_check_uom_category` on `lr.recipe.line` compares `line.uom_id._lr_category_root()` with
`line.ingredient_id.uom_id._lr_category_root()` and raises *"La unidad %(uom)s no es convertible a la
unidad del ingrediente %(product)s."* when they differ.

### 6.1 `_lr_stock_qty(sold_qty, apply_waste=True)`

The single conversion primitive used by costing, snapshotting and reverse/waste calculations:

1. `qty = self.qty * sold_qty`
2. if `apply_waste`: `qty *= 1 + self.waste_pc / 100.0`
3. if `uom_id != ingredient_id.uom_id`: `uom_id._compute_quantity(qty, ingredient.uom_id,
   rounding_method="HALF-UP")`; otherwise round with `ingredient.uom_id.round(qty)`

Rounding is always done with the *ingredient* unit's precision, so the number stored on stock moves
matches the product's configured rounding. Callers in the consumption layer pass the absolute event
quantity (`_lr_snapshot_pairs` multiplies the frozen `stock_qty` back by `abs(qty_signed)`), which is
why the frozen snapshot keeps both the recipe unit and the derived stock unit.

---

## 7. Line validations

| Constraint | Rule | Error |
| --- | --- | --- |
| `_check_qty` | `qty > 0` | "La cantidad del ingrediente debe ser mayor que cero." |
| `_check_waste` | `0 ≤ waste_pc ≤ 100` | "La merma de preparación debe estar entre 0 y 100%." |
| `_check_ingredient_storable` | `ingredient_id.is_storable` | "%(product)s no tiene seguimiento de inventario; no puede ser ingrediente de una receta." |
| `_check_uom_category` | same UoM root as the ingredient | "La unidad %(uom)s no es convertible a la unidad del ingrediente %(product)s." |

The storable check exists because consumption is expressed as `stock.move` records on the ingredient:
a non-tracked product (a service, or a consumable without `is_storable`) cannot carry stock moves.

---

## 8. How other modules read this catalog

| Consumer | What it reads | Where documented |
| --- | --- | --- |
| `pos.order.line` consumption | `lr.recipe._lr_published_version_for()`, `lr.recipe.line._lr_stock_qty(1.0)`, `is_modifier` | [POS inventory integration](pos_inventory_integration.md) |
| `lr.consume.event` snapshots | `version.line_ids` frozen to JSON (`_lr_snapshot_from_version`) | [Consumption and 86 tracking](inventory_consumption_and_86_tracking.md) |
| 86 cascade / release | `lr.recipe.line` filtered by `version_id.state = published`, to find the dishes that depend on an ingredient | [Consumption and 86 tracking](inventory_consumption_and_86_tracking.md) |
| Inventory console (POS) | Published-version ingredients added to the ingredient rows of the console payload | [POS admin inventory screen](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_frontend_screens/pos_admin_frontend_screens_inventory.md) |
| KDS state transitions | Trigger consumption when a line enters `preparing` | [KDS board and state](../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon/la_recaida_kds_addon_board_and_state.md) |
| Costing report | `product.product.lr_cost_*`, `lr_price_net`, `lr_margin*` | this page (§5) |

Archived recipes and other companies' recipes are deliberately invisible to all of the above: every
lookup filters on `active = True`, `state = "published"` and the POS `company_id`.

---

## 9. Security, multi-company and auditability

```mermaid
flowchart TB
    G1["group_lr_recipe_manager<br/>(implies point_of_sale.group_pos_manager)"] --> GRP["La Recaida / Recetas de inventario"]
    GRP --> ACL["security/ir.access.csv"]
    SUP["base.group_system"] -->|"console recipe actions"| CFG["pos.config._lr_inventory_require_recipe_manager"]
    POSM["point_of_sale.group_pos_manager"] -->|"read-only cost fields"| COST["lr_cost_*/lr_margin*/<br/>lr_recipe.cost_estimated"]
    RULE["ir.access multi-company rules"] --> MODELS["lr.recipe / lr.recipe.version /<br/>lr.recipe.line (+ consumption models)"]
    AUD["auditlog.rule (lr.ensure_inventory_audit_rules)"] --> AUDM["lr.recipe, lr.recipe.version,<br/>lr.waste, lr.inventory.count"]
```

- **Groups.** `group_lr_recipe_manager` (declared in
  `extra-addons/la_recaida_inventory/security/la_recaida_inventory_security.xml`) is attached to the
  `point_of_sale.res_groups_privilege_point_of_sale` privilege and implies
  `point_of_sale.group_pos_manager`. All monetary recipes fields are restricted with
  `groups="point_of_sale.group_pos_manager"` so floor staff never see costs or margins.
- **Multi-company.** Because `company_id` is required on `lr.recipe` and *stored related* on versions
  (and reachable through `version_id.company_id` on lines), the `ir.access` rules in the security XML
  can restrict all three models to `company_ids`. This is the reason the related fields are `store=True`.
- **Audit.** `models/auditlog_rule.py::AuditlogRule.lr_ensure_inventory_audit_rules()` creates or
  re-links `auditlog.rule` records for `lr.recipe` and `lr.recipe.version` (plus `lr.waste` and
  `lr.inventory.count`) with `log_create/log_write/log_unlink`, idempotently and without duplicating
  xmlids on restored databases. See
  [auditlog rule engine](../../Audit_capture,_reporting,_and_compliance/auditlog_addon/auditlog_addon_rule_engine.md)
  for how the resulting log entries are produced.

---

## 10. User interface surfaces

Defined in `extra-addons/la_recaida_inventory/views/lr_recipe_views.xml`:

| Surface | Model | Highlights |
| --- | --- | --- |
| Recipe list | `lr.recipe` | `name`, `product_id`, `current_version_id`, `active` toggle, `company_id` (multi-company group) |
| Recipe form | `lr.recipe` | Ribbon "Archivada" when inactive; embedded version list (editable bottom) with an inline note that only one version may be published and published versions are immutable |
| Version form | `lr.recipe.version` | Statusbar `draft → published`; **Publicar** button visible only in draft, **Archivar** only when published; ingredient list with `sequence` handle, `uom_id` gated by `uom.group_uom`, read-only `cost_estimated` |
| Costing report ("Costeo de barra") | `product.product` | List + pivot over `available_in_pos` non-service products; lead color coding for negative margin and missing cost; `create=0 edit=0` (read-only report) |

---

## 11. Invariants and design decisions

| ID | Invariant | Implementation |
| --- | --- | --- |
| — | At most one **published** version per recipe | `_check_single_published` constraint + archive-then-publish sequence |
| — | At most one **active** recipe per sold variant per company | `_check_single_active_recipe` constraint |
| INV-5 | `state` / `published_at` are unreachable from RPC | Private `object()` sentinel compared by identity, checked in both `create` and `write` |
| — | Published formulations are history, not state | `write`/`unlink` guards on versions and lines; copy-forward workflow |
| — | No double deduction of storable products | `action_publish` blocks recipes whose `product_id.is_storable` |
| — | Cost is an estimate, never a price change | Cost fields are computed-only; `lst_price` is never written |
| — | Uncached products must not look profitable | `lr_margin*` set to `False` when `lr_cost_source == "none"` |
| — | Unit conversion must not rely on removed fields | `uom.uom._lr_category_root()` from `parent_path` |
| — | Republishing must not alter past consumption | Consumption freezes a JSON snapshot of the version's lines at event creation |

---

## 12. Maintenance notes

- **Restoring a database.** The audit rules are re-linked, not re-created (`models/auditlog_rule.py`),
  and the module's post-init hook globalizes the three `ir.sequence` codes
  (`lr.consume.event`, `lr.waste`, `lr.inventory.count`) — see
  [addon bootstrap and audit configuration](addon_bootstrap_and_audit_configuration.md).
- **Changing a recipe for a product already sold.** Never edit a published version; create a new
  version and publish it. Lines already prepared keep their frozen snapshot; lines prepared
  afterwards use the new formulation.
- **Adding an ingredient field that must affect consumption.** The snapshot builder
  `lr.consume.event._lr_snapshot_from_version` serialises a fixed set of keys
  (`ingredient_id`, `qty`, `uom_id`, `waste_pc`, `stock_uom_id`, `stock_qty`). Changing the semantics
  of `qty`, `waste_pc` or `uom_id` therefore requires revisiting both the snapshot builder and
  `_lr_stock_qty`.
- **`is_modifier` lines.** They are excluded from the automatic consumption snapshot to avoid
  deducting ingredients the guest never ordered; they still appear in the recipe editor and in the
  cost estimate.
- **End-to-end tests.** The inventory POS flows are exercised by the Playwright suite:
  `npm run test:inventario` in `qa/package.json` (see
  [repository tooling and config](../../Engineering,_deployment,_recovery,_and_data_lifecycle/repository_tooling_and_config.md)).

---

## 13. Related pages

- [la_recaida_inventory_addon](../la_recaida_inventory_addon.md) — module overview and manifest
  (`depends`: `stock`, `la_recaida_kds`, `la_recaida_pos_ops`, `la_recaida_pos_admin`).
- [Consumption and 86 tracking](inventory_consumption_and_86_tracking.md) — `lr.consume.event` and
  `lr.inventory.86`.
- [POS inventory integration](pos_inventory_integration.md) — `pos.config`, `pos.order`,
  `pos.order.line` hooks.
- [Counting, waste and stock adjustments](inventory_counting_waste_and_stock_adjustments.md) —
  `lr.inventory.count`, `lr.waste`, `stock.move`.
- [Addon bootstrap and audit configuration](addon_bootstrap_and_audit_configuration.md) — hooks,
  migrations, sequences, audit rules.
- [la_recaida_pos_admin_addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon.md) —
  `product.template.lr_min_stock`, `lr_86_manual`, `lr_86_reason`, and the console inventory screen.
