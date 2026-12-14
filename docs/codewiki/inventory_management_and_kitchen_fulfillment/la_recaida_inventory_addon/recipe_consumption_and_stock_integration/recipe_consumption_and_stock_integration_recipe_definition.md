# Recipe Definition — `lr.recipe`, `lr.recipe.version`, `lr.recipe.line`, `uom.uom`

Module: `extra-addons/la_recaida_inventory` — Odoo 20.0.1.6.0 (`La Recaída Inventario`)

> **Scope of this page.** The *authoring* side of the inventory add-on: how a sold POS product gets a
> recipe, how recipe versions are frozen and published, how ingredient quantities are expressed in
> units of measure, and how the rest of the system reads the **published** version.
> Consumption mechanics (events, stock moves, waste) live in
> [consume events](recipe_consumption_and_stock_integration_consume_events.md);
> the cost/margin report fields on `product.product` live in
> [product costing](recipe_consumption_and_stock_integration_product_costing.md);
> the POS line triggers live in [POS–inventory integration](../pos_inventory_integration.md);
> the 86 cascade lives in [inventory control and availability](../inventory_control_and_availability.md).
> Parent page: [recipe_consumption_and_stock_integration.md](../recipe_consumption_and_stock_integration.md).

---

## 1. Purpose and responsibilities

A bar/kitchen sells *prepared* products (cocktails, dishes) that are not stock-tracked themselves, but
whose **ingredients are**. The recipe definition slice is the single source of truth that answers:
*"for one unit sold of product X, which storable products leave the warehouse, and in what quantity?"*

| Responsibility | Component |
|---|---|
| Declare that a sold product has a recipe | `LrRecipe` (`lr.recipe`) |
| Freeze an immutable, publishable snapshot of ingredients | `LrRecipeVersion` (`lr.recipe.version`) |
| Express ingredient quantity, waste and UoM | `LrRecipeLine` (`lr.recipe.line`) |
| Resolve "which version applies to this sale?" | `LrRecipe._lr_published_version_for` |
| Validate that recipe units are convertible to the ingredient unit | `UomUom._lr_category_root` |
| Block duplicate/ambiguous definitions | `_check_single_active_recipe`, `_check_single_published` |
| Block RPC-side state forgery | `_LR_RECIPE_TRANSITION` sentinel (`INV-5`) |
| Convert a line into a stock quantity | `LrRecipeLine._lr_stock_qty` |

Design intent, in one line: **the recipe is versioned and append-only; published history is never
edited, only superseded.** Everything downstream (`lr.consume.event`, 86 cascade, cost report) reads
*only* the published version, and the consume event additionally **freezes** a JSON copy so that a
later recipe change cannot rewrite past consumption.

---

## 2. Component inventory

| Component | File | Role |
|---|---|---|
| `LrRecipe` | `models/lr_recipe.py` | Header: one active recipe per (sold product, company). Exposes the published-version lookup API and the costing/margin read-only fields. |
| `LrRecipeVersion` | `models/lr_recipe.py` | `draft → published → archived` lifecycle, publish/archive actions, immutability guards, RPC transition guard. |
| `LrRecipeLine` | `models/lr_recipe.py` | Ingredient row: `qty`, recipe UoM, preparation waste %, modifier flag; validations and `_lr_stock_qty`. |
| `UomUom` | `models/uom_uom.py` | `_category_root` helper: Odoo 20 UoM convertibility via `parent_path` root. |
| Views | `views/lr_recipe_views.xml` | Recipe list/form, version form with *Publicar* / *Archivar* buttons, `Costeo de barra` list+pivot on `product.product`. |
| Menus | `views/menu.xml` | `Inventario La Recaída → Recetas` (`group_lr_recipe_manager`) and `→ Costeo de barra`. |
| ACL | `security/ir.access.csv` | `group_pos_user` = read, `group_lr_recipe_manager` = CRUD on all three models. |
| Record rules | `security/la_recaida_inventory_security.xml` | Multi-company (`ir.access`) rules on `lr.recipe`, `lr.recipe.version`, `lr.recipe.line`. |
| Audit | `models/auditlog_rule.py`, `data/auditlog_rules.xml` | Confirmed `auditlog.rule` on `lr.recipe` and `lr.recipe.version` (create/write/unlink). |
| Tests | `tests/test_recipe.py` | Immutability, single published version, storable-sale rejection, UoM conversion, waste (T14). |

---

## 3. Architecture

### 3.1 Where the definitions sit in the add-on

```mermaid
flowchart TD
    subgraph DEF["Recipe definition (this page)"]
        REC["lr.recipe<br/>sold product + company"]
        VER["lr.recipe.version<br/>draft / published / archived"]
        LINE["lr.recipe.line<br/>ingredient, qty, uom, waste_pc"]
        UOM["uom.uom._lr_category_root()"]
        REC -->|"version_ids"| VER
        VER -->|"line_ids"| LINE
        LINE -.->|"uom category check"| UOM
    end

    subgraph READERS["Consumers of the published version"]
        POL["pos.order.line<br/>_lr_published_version()"]
        CE["lr.consume.event<br/>_lr_snapshot_from_version()"]
        PRICE["product.product<br/>lr_cost_estimated / lr_margin"]
        CFG["pos.config<br/>_lr_86_dependents, _lr_inventory_ingredients"]
        REP["Reports: Costeo de barra<br/>list + pivot views"]
    end

    subgraph EXTERNAL["External dependencies"]
        STOCK["stock<br/>product.product.is_storable, standard_price"]
        KDS["la_recaida_kds<br/>kds_station on the POS line"]
        OPS["la_recaida_pos_ops<br/>operation log, split"]
        ADMIN["la_recaida_pos_admin<br/>inventory console screen"]
        AUDIT["auditlog<br/>auditlog.rule"]
    end

    VER -->|"_lr_published_version_for()"| POL
    POL --> CE
    VER --> PRICE
    LINE --> CFG
    REC --> REP
    REC --> AUDIT
    VER --> AUDIT
    LINE -->|"ingredient_id domain is_storable"| STOCK
    LINE -->|"_lr_stock_qty -> standard_price"| PRICE
    POL --> KDS
    CFG --> ADMIN
    CE --> OPS
```

### 3.2 Entity relationship

```mermaid
erDiagram
    LR_RECIPE ||--o{ LR_RECIPE_VERSION : "version_ids"
    LR_RECIPE_VERSION ||--o{ LR_RECIPE_LINE : "line_ids"
    PRODUCT_PRODUCT ||--o{ LR_RECIPE : "product_id (sold, non-storable)"
    PRODUCT_PRODUCT ||--o{ LR_RECIPE_LINE : "ingredient_id (storable)"
    RES_COMPANY ||--o{ LR_RECIPE : "company_id"
    UOM_UOM ||--o{ LR_RECIPE_LINE : "uom_id (recipe unit)"
    LR_RECIPE_VERSION ||--o{ LR_CONSUME_EVENT : "recipe_version_id"

    LR_RECIPE {
        char name
        m2o product_id
        m2o company_id
        boolean active
        float cost_estimated_computed
    }
    LR_RECIPE_VERSION {
        char name
        selection state
        datetime published_at
        float cost_estimated_computed
    }
    LR_RECIPE_LINE {
        int sequence
        m2o ingredient_id
        float qty
        m2o uom_id
        float waste_pc
        boolean is_modifier
    }
```

### 3.3 Dependency flow at publish time

```mermaid
sequenceDiagram
    participant MGR as Recipe manager (UI)
    participant VER as lr.recipe.version
    participant REC as lr.recipe
    participant PRD as product.product
    participant LINE as lr.recipe.line
    participant CE as lr.consume.event

    MGR->>VER: action_publish()
    VER->>LINE: check line_ids not empty
    VER->>PRD: check not is_storable
    VER->>VER: archive the previously published version (sentinel context)
    VER->>VER: write state=published, published_at=now (sentinel context)
    REC->>REC: _compute_current_version_id recomputes
    VER-->>MGR: True
    Note over REC,CE: Next sale reads the new published version.
    CE->>VER: line_ids frozen into recipe_snapshot (T5)
```

---

## 4. Data model

### 4.1 `lr.recipe` — the recipe header

`_order = "name, id"`. Represents *"product X sold in the POS has a recipe"*.

| Field | Type | Notes |
|---|---|---|
| `name` | Char, required | Human label; no uniqueness constraint. |
| `product_id` | Many2one `product.product` (**sold variant**), required, `ondelete="restrict"`, indexed | The variant sold in the POS. Recipes are attached to the **variant**, not the template, so a recipe belongs to a specific POS product. |
| `active` | Boolean | Archiving a recipe removes it from every lookup; the records stay for history. |
| `company_id` | Many2one `res.company`, required, default `env.company`, indexed | Multi-company key: the pair `(product_id, company_id)` is what makes a recipe unique. |
| `version_ids` | One2many `lr.recipe.version` | Full history, newest last (`lr.recipe.version._order = "recipe_id, id desc"`). |
| `current_version_id` | Many2one, **computed** (`_compute_current_version_id`) | The single version in `published` state, if any. Not stored, so it always reflects the latest commit. |
| `cost_estimated` | Float, computed, `digits="Product Price"`, `group_pos_manager` | Cost of the published version. Explicitly **does not** touch the menu price. |
| `sale_price` | Float, related `product_id.lst_price` | Menu price (VAT included). |
| `margin` / `margin_pc` | Float, computed | `lr_price_net - cost_estimated` and the percentage over `lr_price_net`. `lr_price_net` comes from [product costing](recipe_consumption_and_stock_integration_product_costing.md) (VAT-excluded base). |
| `note` | Text | Free notes. |

**Constraint `_check_single_active_recipe`** — on `(product_id, company_id, active)`: for each active
recipe, `search_count` of other active recipes for the same product+company must be zero. This makes
the lookup in `_lr_published_version_for` (which uses `limit=1`) **deterministic**.

### 4.2 `lr.recipe.version` — the freezable version

`_order = "recipe_id, id desc"`.

| Field | Type | Notes |
|---|---|---|
| `recipe_id` | Many2one `lr.recipe`, required, `ondelete="cascade"`, indexed | |
| `name` | Char, required, `copy=False` | Auto-filled on create as `v<N>` where `N = len(recipe.version_ids) + 1` when not supplied. |
| `state` | Selection `draft` / `published` / `archived`, default `draft`, indexed, `copy=False` | The lifecycle axis. |
| `published_at` | Datetime, readonly, `copy=False` | Stamped only by `action_publish`. |
| `line_ids` | One2many `lr.recipe.line` | Ingredients. |
| `company_id`, `product_id` | Many2one, **related & stored** from `recipe_id` | Denormalised on purpose: lets the version be queried and record-ruled without a join, and lets `product.product._compute_lr_cost` filter published versions by company/product directly. |
| `cost_estimated` | Float, computed, `group_pos_manager` | `sum(line_ids.mapped("cost_estimated"))`. Documented as an **estimate, not accounting**. |
| `note` | Text | |

**Constraint `_check_single_published`** — on `(recipe_id, state)`: at most one `published` version per
recipe. Together with `action_publish` archiving the previous one, the invariant holds from both sides.

### 4.3 `lr.recipe.line` — the ingredient

`_order = "version_id, sequence, id"`.

| Field | Type | Notes |
|---|---|---|
| `version_id` | Many2one `lr.recipe.version`, required, `ondelete="cascade"`, indexed | |
| `sequence` | Integer, default 10 | UI handle ordering. |
| `ingredient_id` | Many2one `product.product`, required, `ondelete="restrict"`, indexed, **domain `is_storable = True`** | The storable product consumed. |
| `qty` | Float, required, `digits="Product Unit"`, default 1.0 | Quantity **per sold unit**, expressed in `uom_id`. |
| `uom_id` | Many2one `uom.uom`, required, `ondelete="restrict"` | The *recipe* unit (may differ from the ingredient's stock unit: ml vs L, g vs kg). |
| `waste_pc` | Float, `digits=(12, 2)` | Preparation waste percentage added on top of the theoretical quantity. |
| `is_modifier` | Boolean | Marks the ingredient as driven by a POS modifier/attribute. **Excluded from the automatic consumption snapshot** — it only applies when the line carries the modifier. |
| `note` | Char | |
| `cost_estimated` | Float, computed, `group_pos_manager` | `_lr_stock_qty(1.0) * ingredient_id.standard_price`, i.e. already converted and waste-adjusted. |

Validations (all raise `ValidationError`, translated through `self.env._`):

| Method | Trigger | Rule |
|---|---|---|
| `_check_qty` | `qty` | `qty > 0` |
| `_check_waste` | `waste_pc` | `0 <= waste_pc <= 100` |
| `_check_ingredient_storable` | `ingredient_id` | The ingredient **must** have stock tracking |
| `_check_uom_category` | `uom_id`, `ingredient_id` | Recipe unit and ingredient stock unit must share the UoM category root |

---

## 5. Unit of measure convertibility — `UomUom._lr_category_root`

Odoo 20 removed `uom.category` in favour of a parent/child tree whose hierarchy is materialised in
`parent_path`. `uom_uom.py` therefore defines the category-equivalent as the **root of that path**:

```python
def _lr_category_root(self):
    self.ensure_one()
    return self.parent_path.split("/")[0] if self.parent_path else str(self.id)
```

Two units are convertible when both resolve to the same root string; a unit that is itself a root
(no `parent_path`) falls back to its own id, so it is only convertible to itself.

```mermaid
flowchart TD
    A["lr.recipe.line constraint<br/>(uom_id, ingredient_id)"] --> B["uom_id._lr_category_root()"]
    A --> C["ingredient_id.uom_id._lr_category_root()"]
    B --> D{"same root?"}
    C --> D
    D -->|"yes"| OK["convertible - line saved"]
    D -->|"no"| ERR["ValidationError:<br/>unit not convertible to the ingredient unit"]
```

This is the only place in the add-on that encodes the Odoo 20 UoM model, which is why the conversion
performed later by `_lr_stock_qty` can assume `_compute_quantity` will succeed.

---

## 6. Quantity resolution: `_lr_stock_qty`

The single conversion point used by the whole add-on — costing, the consume-event snapshot and the 86
cascade all agree on the number because they all call this method.

```mermaid
flowchart TD
    A["_lr_stock_qty(sold_qty, apply_waste=True)"] --> B["qty = self.qty * sold_qty"]
    B --> C{"apply_waste?"}
    C -->|"true"| D["qty = qty * (1 + waste_pc / 100)"]
    C -->|"false"| E["skip waste"]
    D --> F{"uom_id != ingredient_id.uom_id?"}
    E --> F
    F -->|"different"| G["uom_id._compute_quantity(qty, ingredient_id.uom_id, rounding_method='HALF-UP')"]
    F -->|"same"| H["ingredient_id.uom_id.round(qty)"]
    G --> I["float - quantity in the stock UoM"]
    H --> I
```

Semantics worth remembering:

- Multiplication order is **deterministic**: waste is applied in the recipe unit, then converted, so the
  waste percentage is unaffected by unit scale.
- Rounding is delegated to the **ingredient's stock unit**, so the resulting quantity is always a legal
  `stock.move` quantity.
- `apply_waste=False` exists so the costing report can show the theoretical quantity without the waste
  uplift where needed.
- `ensure_one()` — the method is deliberately per-line, never batched.

Reference expectations from `tests/test_recipe.py` (T14): `0.5 L → 500.0`, `0.2 kg → 200.0`,
`100 g` with `waste_pc = 10 → 110.0` (and `220.0` for two sold units).

---

## 7. Version lifecycle

### 7.1 State machine

```mermaid
stateDiagram-v2
    [*] --> draft: create (default state)
    draft --> draft: edit name / lines / note
    draft --> published: action_publish (>=1 line, sale product not storable)
    published --> archived: action_publish on a newer version
    published --> archived: action_archive
    archived --> archived: no transitions, immutable
    draft --> [*]: unlink allowed
    published --> published: edits rejected (UserError)
    archived --> archived: edits rejected, unlink rejected
```

### 7.2 Guards per state

| Operation | `draft` | `published` | `archived` |
|---|---|---|---|
| `write()` on version | allowed | `UserError` (unless module transition context) | `UserError` |
| `write()` on lines | allowed | `UserError` | `UserError` |
| `unlink()` version | allowed | `UserError` | `UserError` |
| `unlink()` line | allowed | `UserError` | `UserError` |
| `action_publish()` | transitions | idempotent no-op (`continue`) | archives others, then publishes |

Line-level immutability is enforced by `LrRecipeLine._lr_require_draft()`, called from the line's
`create` **after** creation, and from `write`/`unlink` **before** the operation. The post-create check
matters: a line inserted directly into a published version (e.g. through a nested `line_ids` command)
raises and the surrounding transaction is rolled back.

### 7.3 `action_publish` checks

```mermaid
flowchart TD
    A["action_publish() per version"] --> B{"state already published?"}
    B -->|"yes"| SKIP["continue - idempotent"]
    B -->|"no"| C{"line_ids empty?"}
    C -->|"yes"| E1["UserError: recipe without ingredients cannot be published"]
    C -->|"no"| D{"recipe.product_id.is_storable?"}
    D -->|"yes"| E2["UserError: product is inventory-tracked, recipe is for non-storable prepared products"]
    D -->|"no"| F["archive other published versions of the same recipe"]
    F --> G["write state=published, published_at=now"]
    G --> H["return True"]
```

The `is_storable` rejection is a deliberate **double-deduction guard**: `pos_stock` already decrements
storable products at payment time, so publishing a recipe for a storable sold product would remove the
ingredients twice. See the coexistence test in
`extra-addons/la_recaida_inventory/tests/test_pos_stock_coexistence.py`.

---

## 8. RPC hardening: the `_LR_RECIPE_TRANSITION` sentinel

`state` and `published_at` are listed in `_LR_RECIPE_STATE_FIELDS` and may **only** be written by the
module itself. This closes the obvious hole where a POS client writes
`{"state": "published"}` over JSON-RPC and bypasses `action_publish` (which is where the
"at least one ingredient", "not storable" and "archive the previous version" rules live).

The mechanism is **object identity**, not a boolean context key:

```python
_LR_RECIPE_TRANSITION = object()          # private sentinel, impossible to forge via JSON-RPC
...
with_context(lr_recipe_transition=_LR_RECIPE_TRANSITION).write({"state": "published", ...})
```

```mermaid
flowchart TD
    A["create() / write() on lr.recipe.version"] --> B{"vals touch state or published_at?"}
    B -->|"no"| I["written normally"]
    B -->|"yes"| C{"env.su is True?"}
    C -->|"yes"| I
    C -->|"no"| D{"context lr_recipe_transition IS _LR_RECIPE_TRANSITION?"}
    D -->|"yes"| I
    D -->|"no"| E["AccessError: only the module may publish or archive a recipe version"]
```

Why identity: an RPC caller can only transport JSON scalars, so `env.context["lr_recipe_transition"]`
arriving from a client is a `bool`/`str` and the identity comparison fails. Only in-process code that
imports the sentinel object can pass the check. `sudo()` (`env.su`) is accepted as well, because
superuser code is already trusted.

The same pattern (with a different sentinel) protects the POS-line consumption fields; see
[POS–inventory integration](../pos_inventory_integration.md) for `INV-1` / `INV-2`.

---

## 9. Lookup API for consumers

Two read helpers are the *only* supported entry points for the rest of the code base:

| Method | Signature | Behaviour |
|---|---|---|
| `LrRecipe._lr_published_version()` | instance, `ensure_one()` | Returns `current_version_id` if its state is `published`, else an **empty** `lr.recipe.version` recordset. The extra state check makes the contract obvious at call sites even though the compute already filters to published. |
| `LrRecipe._lr_published_version_for(product, company)` | `@api.model` | Searches the single active recipe for `(product, company)` with `limit=1` and delegates to `_lr_published_version()`. Returns an empty recordset when there is no product, no recipe, or no published version. |

Call sites:

- `pos.order.line._lr_published_version()` → `_lr_published_version_for(self.product_id, order.company_id or env.company)`.
  Used by `_lr_consume_current_qty_one` to obtain the version whose ingredients get frozen.
- `lr.consume.event._lr_snapshot_from_version(version)` → iterates `version.line_ids` and freezes
  `ingredient_id`, `qty`, `uom_id`, `waste_pc`, `stock_uom_id`, `stock_qty` (from `_lr_stock_qty(1.0)`),
  **skipping `is_modifier` lines** and lines whose quantity rounds to zero.

Because the snapshot is stored as JSON on the event, **editing or republishing the recipe never changes
what was already consumed** (test T5: publishing a second version archives the first and leaves the
existing event untouched).

Other read paths that traverse the definition:

| Consumer | How it uses the definition |
|---|---|
| `product.product._compute_lr_cost` | Searches `lr.recipe.version` with `state=published`, `recipe_id.active=True`, `company_id=env.company`, `product_id in self.ids`; falls back to `standard_price`, then to `"none"`. |
| `pos.config._lr_inventory_ingredients` | `lr.recipe.version` published in the POS company → `line_ids.ingredient_id`, to include recipe ingredients in the console inventory screen and in new counts. |
| `pos.config._lr_86_dependents` / `_lr_86_ingredients_of` | Traverse `lr.recipe.line` in the **reverse** direction: from an ingredient template to the sold products whose published recipe uses it (86 cascade), and back (release). |
| `Costeo de barra` views (`view_lr_recipe_cost_list`, `view_lr_recipe_cost_pivot`) | Report on `product.product` using the costing fields; read-only (`create="0" edit="0"`), decorated `danger` when margin < 0 and `warning` when `lr_cost_source == 'none'`. |

---

## 10. Costing and margin fields on the recipe

The recipe exposes a manager-only margin read-out without touching the menu price:

- `cost_estimated` = cost of the **published** version (`current_version_id.cost_estimated`).
- `sale_price` = related `product_id.lst_price` (VAT included).
- `margin` / `margin_pc` are computed against **`product_id.lr_price_net`** (VAT excluded), defined in
  [product costing](recipe_consumption_and_stock_integration_product_costing.md). If `lr_price_net` is
  zero, `margin_pc` is `0.0` rather than an error.

Note the asymmetry, documented in the code comments: on `lr.recipe` a missing cost yields `0.0`, while
on `product.product` (`lr_margin`) a product with `lr_cost_source == "none"` yields `False` — so the
report never presents an un-costed product as 100 % profitable.

All these fields carry `groups="point_of_sale.group_pos_manager"`.

---

## 11. Security, multi-company and audit

**Groups** (`security/la_recaida_inventory_security.xml`): `group_lr_recipe_manager` is a privilege
under `point_of_sale.res_groups_privilege_point_of_sale` implying `point_of_sale.group_pos_manager`.

**ACL** (`security/ir.access.csv`):

| Model | `point_of_sale.group_pos_user` | `group_lr_recipe_manager` |
|---|---|---|
| `lr.recipe` | `r` | `crud` |
| `lr.recipe.version` | `r` | `crud` |
| `lr.recipe.line` | `r` | `crud` |

**Record rules** — Odoo 20 unified record rules into `ir.access` (a rule without a group is a global
restriction). The add-on declares `crud` global rules:

| Model | Domain |
|---|---|
| `lr.recipe` | `[('company_id', 'in', company_ids)]` |
| `lr.recipe.version` | `[('recipe_id.company_id', 'in', company_ids)]` |
| `lr.recipe.line` | `[('version_id.company_id', 'in', company_ids)]` |

**Audit** — `AuditlogRule.lr_ensure_inventory_audit_rules()` (invoked from
`data/auditlog_rules.xml`) provisions a confirmed `auditlog.rule` with `log_create`/`log_write`/
`log_unlink` for `lr.recipe` and `lr.recipe.version`, adopting an existing rule if the model already
has one instead of violating `auditlog_rule_model_uniq`. Details in
[inventory audit rule configuration](../inventory_audit_rule_configuration.md) and
[auditlog rule engine](../../../audit_compliance_and_quality_assurance/auditlog_addon/auditlog_addon_rule_engine.md).

**UI surface** (`views/lr_recipe_views.xml`, `views/menu.xml`):

- `Inventario La Recaída → Recetas` (recipe manager only): list + form, embedded editable list of
  versions, and an inline warning that only one version may be published and published versions are
  immutable.
- Version form: `action_publish` button visible only when `state != 'draft'` is false; `action_archive`
  only when `state == 'published'`; statusbar `draft,published`.
- `Inventario La Recaída → Costeo de barra` (manager): the cross-product margin report described above.

---

## 12. Operational notes and gotchas

| Topic | Behaviour and rationale |
|---|---|
| **One active recipe per product+company** | `_check_single_active_recipe` raises `ValidationError` on the second active recipe. Archive the old one before creating a new one. |
| **Recipes are for non-storable sold products** | `action_publish` raises if `product_id.is_storable`; `pos_stock` already deducts those at payment. |
| **Ingredients must be storable** | Enforced twice: domain on `ingredient_id` and the `_check_ingredient_storable` constraint (defense against RPC bypass). |
| **Never edit a published version** | The only supported change path is "create a new version, add lines, publish". `unlink` is `ondelete="cascade"` from reader to version, but `unlink` of a non-draft version is blocked in Python. |
| **`is_modifier` lines are inert downstream** | They are stored and costed but excluded from the consumption snapshot until modifiers are modelled, to avoid deducting ingredients the customer never ordered. |
| **`published_at` is server-stamped** | Never accepted from the client (sentinel guard) and `copy=False`, so duplicating a recipe does not carry a publish timestamp. |
| **`copy=False` on `state` and `name`** | Prevents a duplicated version from inheriting `published` and breaking the single-published constraint. |
| **Multi-company lookups** | `_lr_published_version_for` requires an explicit `company`; `product.product._compute_lr_cost` uses `self.env.company`. Passing the POS order company (as the POS line does) is what makes a shared-database setup behave correctly. |
| **Sequences** | The recipe models use no `ir.sequence`. The globalised sequences (`post_init_hook`) belong to consume events, waste and counts — see [inventory audit rule configuration](../inventory_audit_rule_configuration.md). |

---

## 13. Tests

| Test | File | What it pins |
|---|---|---|
| `test_t05_snapshot_is_frozen` | `tests/test_recipe.py` | Publishing a new version archives the previous one and does **not** alter an existing `lr.consume.event.recipe_snapshot`. |
| `test_t14_volume_conversion_ml_to_litre` | `tests/test_recipe.py` | `0.5 L → 500 ml`. |
| `test_t14_weight_conversion_kg_to_gram` | `tests/test_recipe.py` | `0.2 kg → 200 g`. |
| `test_t14_waste_percentage_applies_to_quantity` | `tests/test_recipe.py` | `waste_pc = 10` scales with `sold_qty`. |
| `test_published_version_is_immutable` | `tests/test_recipe.py` | `UserError` on `version.write`, on `state` back to draft, on `line.write`, on `line.unlink`. |
| `test_only_one_published_version` | `tests/test_recipe.py` | Publishing a second version archives the first; `current_version_id` follows. |
| `test_publish_rejects_storable_sale_product` | `tests/test_recipe.py` | The `pos_stock` double-deduction guard. |
| `test_recipe_requires_storable_ingredient` | `tests/test_recipe.py` | `ValidationError` for a non-storable ingredient. |

Broader suites that exercise the definition indirectly: `tests/test_consume_event.py`,
`tests/test_kds_integration.py`, `tests/test_split_integration.py`, `tests/test_86_cascade.py`,
`tests/test_86_provenance.py`, `tests/test_86_release.py`, `tests/test_cost_report.py`,
`tests/test_pos_stock_coexistence.py`, `tests/test_security.py`, `tests/test_count.py`.

Browser-level QA spec: `qa/package.json` exposes `test:inventario`
(`playwright test specs/inventario.spec.mjs`) — see
[QA and audit](../../../audit_compliance_and_quality_assurance/qa_and_audit.md).

---

## 14. Extension points

- **Modifiers-aware consumption**: `lr.recipe.line.is_modifier` already marks the rows; the snapshot
  builder in [consume events](recipe_consumption_and_stock_integration_consume_events.md)
  (`_lr_snapshot_from_version`) is the single place to start applying them once POS modifier
  attributes are resolved per line.
- **Sub-recipes / preparations**: `ingredient_id` is any storable `product.product`, so a
  semi-finished preparation is representable as a storable product with its own recipe; the lookup API
  is deliberately non-recursive today.
- **Alternative costing**: `cost_estimated` reads `ingredient_id.standard_price`; the compute lives in
  `LrRecipeLine._compute_cost_estimated` and `LrRecipeVersion._compute_cost_estimated`.
- **New report dimensions**: `Costeo de barra` is a plain `product.product` list/pivot fed by the
  `lr_*` costing fields documented in
  [product costing](recipe_consumption_and_stock_integration_product_costing.md).

---

## 15. Related pages

- [recipe_consumption_and_stock_integration.md](../recipe_consumption_and_stock_integration.md) — parent
  of this section.
- [consume events](recipe_consumption_and_stock_integration_consume_events.md) — `lr.consume.event` and
  the frozen `recipe_snapshot`.
- [product costing](recipe_consumption_and_stock_integration_product_costing.md) — `lr_price_net`,
  `lr_cost_estimated`, `lr_margin` on `product.product`.
- [POS–inventory integration](../pos_inventory_integration.md) — the POS-line triggers and rules that
  consume a published version.
- [inventory control and availability](../inventory_control_and_availability.md) — waste, counts and
  the 86 cascade that walks `lr.recipe.line`.
- [inventory audit rule configuration](../inventory_audit_rule_configuration.md) — manifest, hooks and
  audit-rule provisioning for the add-on.
- [la_recaida_inventory_addon.md](../../la_recaida_inventory_addon.md) — the add-on overview.
- [inventory_management_and_kitchen_fulfillment.md](../../../inventory_management_and_kitchen_fulfillment.md)
  — the module that owns both inventory and KDS.
- [la_recaida_kds_addon.md](../../la_recaida_kds_addon.md) — the `kds_station` that decides where
  consumption originates.
