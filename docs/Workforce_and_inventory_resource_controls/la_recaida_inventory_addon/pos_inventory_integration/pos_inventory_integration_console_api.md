# POS Inventory Console API

The **POS Inventory Console API** is the RPC surface of
`la_recaida_inventory` on the `pos.config` model: the set of `@api.model`
methods that the POS *Inventario* screen (`LrInventoryScreen`) calls through
`this.orm.call("pos.config", ...)` to read stock, log waste, run physical
counts, cascade/release 86 marks, retry failed consumption events — and the
extension of `lr.pos.operation` that gives the inventory its own audited
operation types.

Everything in this page lives in a single file:
[`extra-addons/la_recaida_inventory/models/pos_config.py`](../../../../extra-addons/la_recaida_inventory/models/pos_config.py),
which contains two core components:

| Component | Model | Role |
|-----------|-------|------|
| `LrPosOperation` | `lr.pos.operation` (inherited) | Adds the `inventory_split_rebalance`, `inventory_reversal` and `inventory_count` audit operation types |
| `PosConfig` | `pos.config` (inherited) | Console RPC endpoints, permission/bounds guards, 86 cascade & release engine, split-check consumption rebalance |

The *write* logic that actually moves stock (recipe consumption, stock moves,
reversals) is **not** here — it is documented in
[POS Inventory Consumption Engine](pos_inventory_integration_consumption_engine.md).
This page covers only the console/administrative side and the seams where the
console touches that engine.

---

## 1. Position in the system

```mermaid
flowchart TD
    Screen["LrInventoryScreen (POS frontend, la_recaida_pos_admin)"]
    Base["pos_admin console API (base lr_inventory_data / lr_inventory_save / guards)"]
    Api["Inventory console API (this page)"]
    Engine["Consumption engine (pos_order / pos_order_line)"]
    Waste["lr.waste"]
    Count["lr.inventory.count"]
    Cause["lr.inventory.86"]
    Event["lr.consume.event"]
    Op["lr.pos.operation"]
    Split["Split check API (la_recaida_pos_ops)"]

    Screen -->|"orm.call pos.config"| Api
    Api -->|"super()"| Base
    Api --> Waste
    Api --> Count
    Api --> Cause
    Api --> Event
    Api --> Op
    Api -->|"lr_inventory_86_cascade writes available_in_pos"| Engine
    Split -->|"lr_split_apply -> super()"| Api
    Api -->|"rebalance lr_consumed_qty"| Engine
```

The module depends on `stock`, `la_recaida_kds`, `la_recaida_pos_ops` and
`la_recaida_pos_admin`
([`extra-addons/la_recaida_inventory/__manifest__.py`](../../../../extra-addons/la_recaida_inventory/__manifest__.py)),
which is exactly the layering visible in the diagram: the console API extends
the generic admin console implemented by `la_recaida_pos_admin` and the split
check endpoints implemented by `la_recaida_pos_ops`.

### Dependency map

```mermaid
flowchart LR
    subgraph Upstream
        Admin["la_recaida_pos_admin console API"]
        PosOps["la_recaida_pos_ops split check"]
        Kds["la_recaida_kds KDS states"]
    end
    subgraph This["la_recaida_inventory console API"]
        PosConfig["PosConfig"]
        PosOp["LrPosOperation"]
    end
    subgraph Downstream
        CountWaste["Counting, waste and stock adjustments"]
        Cons86["Consumption and 86 tracking"]
        Recipes["Recipes, catalog and units"]
    end

    Admin --> PosConfig
    PosOps --> PosConfig
    Kds --> PosConfig
    PosConfig --> CountWaste
    PosConfig --> Cons86
    PosConfig --> Recipes
    PosConfig --> PosOp
```

See:

* [POS admin backend models — console API](../../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_backend_models/pos_admin_backend_models_console_api.md) — the base `lr_inventory_data`, `lr_inventory_save`, `_lr_admin_config`, `_lr_admin_require_manager` and the `lr_auto_86` engine that this page extends.
* [POS admin frontend screens — inventory](../../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_frontend_screens/pos_admin_frontend_screens_inventory.md) — the client that consumes every endpoint documented here.
* [Split check](../../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_split_check.md) — the `lr_split_apply` endpoint overridden here.
* [Operation audit and notices](../../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_operation_audit_and_notices.md) — the `lr.pos.operation` log used by this module.

---

## 2. Configuration surface

`PosConfig` adds three configuration concerns to every POS, editable from the
**Inventario** page of the POS configuration form
([`views/pos_config_views.xml`](../../../../extra-addons/la_recaida_inventory/views/pos_config_views.xml)):

| Field | Type | Purpose |
|-------|------|---------|
| `lr_inventory_enabled` | Boolean | Master switch: deduct recipe ingredients when a line moves to *preparing* |
| `lr_bar_location_id` | `stock.location` (internal only) | Stock source for `kds_station == "bar"` lines |
| `lr_kitchen_location_id` | `stock.location` (internal only) | Stock source for `kds_station == "kitchen"` lines |
| `lr_shortage_policy` | Selection: `allow_warn` (default) / `block_prep` | How a shortage is handled |

When no station location is mapped, the consumption engine falls back to
`config.picking_type_id.default_location_src_id` (see the
[consumption engine](pos_inventory_integration_consumption_engine.md)).

`LrPosOperation` only widens the selection of the shared audit model, so the
console actions appear in the `lr.pos.operation` history alongside split,
void and discount operations:

```text
operation_type (selection_add)
├── inventory_split_rebalance  "Rebalanceo de consumo por split"
├── inventory_reversal         "Reversión de consumo"
└── inventory_count            "Conteo de inventario"
```

All three use `ondelete="cascade"` so removing the type also cleans the
selection mapping.

---

## 3. Permission model

Every endpoint is a public `@api.model` method reachable over RPC, so each one
re-validates permissions **and** the record ownership on the server. The POS
client is never trusted.

```mermaid
flowchart TD
    Call["RPC call pos.config.lr_*"] --> Guard{"Requires manager?"}
    Guard -->|"yes"| Mgr["_lr_admin_require_manager() -> env.user.lr_is_pos_manager()"]
    Guard -->|"no (read)"| User["_lr_inventory_require_user() -> point_of_sale.group_pos_user"]
    Mgr --> Conf["_lr_admin_config(config_id)"]
    User --> Conf
    Conf --> C1{"config exists?"}
    C1 -->|"no"| Err1["UserError: El punto de venta no existe"]
    C1 -->|"yes"| C2{"company_id in env.companies?"}
    C2 -->|"no"| Err2["AccessError: sin acceso a la compañía"]
    C2 -->|"yes"| Body["Endpoint logic"]
```

Guards used in this file:

| Guard / helper | Defined in | Behaviour |
|----------------|------------|-----------|
| `_lr_admin_require_manager()` | `la_recaida_pos_admin` | Raises `AccessError` unless `env.user.lr_is_pos_manager()` |
| `_lr_admin_config(config_id)` | `la_recaida_pos_admin` | Coerces the id to `int`, checks existence and that the company is in `env.companies` |
| `_lr_inventory_require_recipe_manager()` | **this file** | Stricter guard: `la_recaida_inventory.group_lr_recipe_manager` **or** `base.group_system`. Available for recipe-level actions; the endpoints in this file use the manager guard instead |
| `_lr_inventory_location(config, location_id)` | **this file** | `int` coercion, must exist, must have `usage == "internal"`, must belong to the POS company |
| `_lr_inventory_template(config, template_id)` | **this file** | `int` coercion, existence, company match (raises `AccessError` on cross-company) |
| `_lr_inventory_count(config, count_id)` | **this file** | `int` coercion, existence, company match |

The `group_lr_recipe_manager` group is declared in
[`security/la_recaida_inventory_security.xml`](../../../../extra-addons/la_recaida_inventory/security/la_recaida_inventory_security.xml)
and implies `point_of_sale.group_pos_manager`. That same file installs the
multi-company `ir.access` rules for `lr.recipe`, `lr.consume.event`,
`lr.waste`, `lr.inventory.count`, `lr.inventory.count.line` and
`lr.inventory.86`, so even a successful `sudo()` browse is filtered per company
for ordinary users.

> **Why the heavy use of `sudo()`:** `point_of_sale.group_pos_manager` has
> read-only access on `product.template` and no access on `stock.*`,
> `lr.*` and `hr.employee`. The endpoints therefore perform the permission
> check first, then elevate with `sudo()` for the write. Comments in the code
> mark this explicitly at every `sudo()` that writes `available_in_pos`.

See [employee operations](../../la_recaida_employees_addon/pos_employee_operations.md)
for the employee-side counterpart of this permission model.

---

## 4. Endpoint catalogue

All methods are `@api.model` on `pos.config` and take `config_id` as their
first argument.

### 4.1 Reading the inventory screen — `lr_inventory_data`

`lr_inventory_data(config_id)` is **overridden**, not replaced:

```mermaid
sequenceDiagram
    participant S as LrInventoryScreen
    participant P as pos.config (inventory override)
    participant B as pos.config (pos_admin base)
    S->>P: orm.call lr_inventory_data(config_id)
    P->>B: super().lr_inventory_data(config_id)
    B-->>P: products, quants, locations, auto_86, can_edit, counts
    P->>P: _lr_pending_events_data(config)
    P->>P: waste_reasons from lr.waste.reason selection
    P->>P: _lr_inventory_ingredients(config) -> published recipe ingredients
    P->>P: _lr_quantities_by_product(ids)
    P->>P: append ingredient rows (is_ingredient = True)
    P->>P: add extra quants for ingredient products
    P-->>S: merged payload with counts.ingredients and counts.events
```

It augments the base payload with:

* **`events`** — up to 50 `lr.consume.event` records in `pending`/`error`
  state for the POS company, ordered by `id asc`, each flattened to
  `{id, name, kind, kind_label, state, station, attempts, last_error (300
  chars), order}`.
* **`waste_reasons`** — the `[value, label]` pairs of `lr.waste.reason`, so
  the client does not hard-code them.
* **Ingredient rows** — every `product.template` used by a *published*
  `lr.recipe.version` of the POS company is added to `products` with
  `is_ingredient: True` (or flagged on the existing row). Ingredient
  quantities are the sum of the quantities of all its variants.
* **Extra `quants`** — internal-location quants for ingredient products that
  the base payload did not include (`limit=2000`). The code distinguishes
  products sold in the POS from ingredients because ingredients normally have
  `available_in_pos = False` from creation.
* **`counts`** — extended with `products`, `low_stock`, `ingredients` and
  `events` (the base payload is shallow-copied and preserved).

`_lr_inventory_ingredients(config)` is the shared definition of "ingredients of
this POS": `lr.recipe.version` in state `published` for the config's company,
exploded through `line_ids.ingredient_id`.

### 4.2 Waste (`lr_waste_log`)

| Aspect | Detail |
|--------|--------|
| Guard | `_lr_admin_require_manager()` |
| Input | `config_id`, `vals = {product_id, location_id, qty, reason, reason_text?, note?, employee_id?}` |
| Validation | `vals` is a dict; ids/quantities coerced to `int`/`float`; `qty > 0`; product exists and is `is_storable`; product company matches the POS; location validated by `_lr_inventory_location`; `reason` must be in the `lr.waste.reason` selection; `reason == "other"` requires a non-empty `reason_text` |
| Result | `{"id": waste.id, "name": waste.name}` |

The waste row is created with `source="manual"`, `user_id = env.user`,
`company_id = config.company_id`. Because the source is `manual`,
`lr.waste.create()` generates the outgoing `stock.move` to the inventory loss
location — see
[counting, waste and stock adjustments](../inventory_counting_waste_and_stock_adjustments.md).

### 4.3 Physical counts

Three endpoints implement the count lifecycle
(`draft` → `applied`):

```mermaid
stateDiagram-v2
    [*] --> draft: lr_count_open creates lr.inventory.count
    draft --> draft: lr_count_save writes counted_qty and reason
    draft --> applied: lr_count_apply -> count.action_apply()
    applied --> [*]
```

| Endpoint | Behaviour |
|----------|-----------|
| `lr_count_open(config_id, location_id)` | Validates the location, snapshots every storable product present in the location **plus** all published-recipe ingredients, sums the quants per product, rounds with the product UoM, creates the `lr.inventory.count` with one line per product sorted by `display_name`, returns `_lr_count_data(count)` |
| `lr_count_save(config_id, count_id, lines)` | Writes `counted_qty` and `reason` per touched line; rejects lines not belonging to the count, non-numeric/negative quantities and non-list payloads; returns the refreshed `_lr_count_data` |
| `lr_count_apply(config_id, count_id)` | Idempotent: returns `True` immediately if `state == "applied"`. Otherwise calls `count.action_apply()`, then, if `config.lr_auto_86`, recomputes 86 for every counted product, and finally logs an `inventory_count` operation with `reason = count.name` |

`_lr_count_data(count)` is the wire format used by all three:
`{id, name, location_id, state, lines[]}`, where each line carries
`{id, product_id, name, uom, expected_qty, counted_qty, difference, reason,
is_counted}`.

The stale-count protection lives in `lr.inventory.count` (see
[counting, waste and stock adjustments](../inventory_counting_waste_and_stock_adjustments.md));
the console only surfaces those `UserError`s to the operator.

### 4.4 86 cascade (ingredient out of stock → dependent dishes)

The console exposes a *propose then confirm* flow; **nothing cascades
automatically**. The client asks for the impact first, shows a
`ConfirmationDialog`, and only then calls the mutating endpoint.

```mermaid
sequenceDiagram
    participant U as Manager (POS)
    participant S as LrInventoryScreen
    participant P as pos.config
    participant R as lr.recipe / lr.recipe.line
    participant M as product.template
    participant C as lr.inventory.86

    U->>S: mark ingredient as 86 (lr_inventory_save is_86=true)
    S->>P: lr_inventory_86_impact(config_id, template_id)
    P->>R: search published versions of the company
    P->>R: lines where ingredient_id in variants
    R-->>P: active recipes, other company/archived excluded
    P-->>S: {products, count, pending}
    S->>U: ConfirmationDialog "mark these dishes too?"
    U->>S: confirm
    S->>P: lr_inventory_86_cascade(config_id, template_id, reason?)
    P->>M: sudo write available_in_pos=False, lr_86_manual=True, lr_86_reason=note
    P->>C: _lr_mark(dependent, "cascade", source=template, reason=note)
    P-->>S: {updated, names}
```

| Endpoint | Mutating | Behaviour |
|----------|----------|-----------|
| `lr_inventory_86_impact(config_id, template_id)` | No | Lists the dishes whose published recipe uses the product as ingredient; returns `{products: [{id, name, available_in_pos}], count, pending}` where `pending` counts those still on the menu |
| `lr_inventory_86_cascade(config_id, template_id, reason=None)` | Yes | Writes the *same field pair* as the manual 86 (`available_in_pos=False`, `lr_86_manual=True`, `lr_86_reason=note`) and opens one `lr.inventory.86` cause per dish with `kind="cascade"`. Idempotent: already-86 dishes are filtered out before writing. Returns `{updated, names}` |
| `lr_inventory_86_release_impact(config_id, template_id)` | No | Lists the dishes this ingredient could put back on the menu, with the remaining causes (`sources`) and whether a manual cause is present (`manual`) |
| `lr_inventory_86_release(config_id, template_id)` | Yes | Closes the closable causes of each releasable dish, then re-enables only the dishes that have **no** open cause left. Returns `{updated, names}` |

Supporting helpers:

* `_lr_86_dependents(template, config)` — dishes reachable from the template
  through published recipe versions of the POS company; excludes archived
  products, other companies and the template itself.
* `_lr_86_ingredients_of(product, config)` — the inverse direction: ingredients
  of the published recipes that produce `product`.
* `_lr_86_is_blocked(template)` — an ingredient is "out of service" when
  `lr_86_manual` is set, **or** when it has `lr_min_stock > 0` and is not
  `available_in_pos`. This deliberately ignores the plain
  `available_in_pos = False` of ingredients that are never sold in the POS.
* `_lr_86_releasable(config, template)` — decides per candidate dish: first the
  ingredient sweep (any *other* blocked ingredient keeps it off the menu), then
  the open `lr.inventory.86` causes. A dish is releasable when it has no cause,
  or when the only remaining causes are either caused by this template or are
  cascades from an ingredient that is no longer blocked. Manual causes
  (`source_tmpl_id` empty) always keep the dish down.
* `_lr_inventory_86_release` explicitly **never** runs automatically: the
  screen offers it and the manager confirms.

**`lr_inventory_save` override.** `lr_inventory_save` lives in
`la_recaida_pos_admin` (minimum stock, quant adjustment, manual 86). This module
extends it *after* delegating with `super()` to record provenance in
`lr.inventory.86`:

* `vals["is_86"] == True` → opens a `manual` cause (`"Marcado en el POS"`).
* `vals["is_86"] == False` → closes **all** open causes: clearing the 86 by hand
  is the manager's explicit decision.
* Any other payload is passed through unchanged, so the base behaviour (minimum
  stock, quant writes, `lr_auto_86` recomputation) is preserved.

### 4.5 Failed consumption events (`lr_event_retry`)

```mermaid
sequenceDiagram
    participant S as LrInventoryScreen
    participant P as pos.config
    participant E as lr.consume.event
    S->>P: lr_event_retry(config_id, event_id)
    P->>P: _lr_admin_require_manager + _lr_admin_config
    P->>E: browse + exists
    P->>P: company check, state in (pending, error)
    P->>E: event._lr_apply()
    E-->>P: applied | error
    P-->>S: event.state
```

The endpoint is the manual counterpart of the scheduled retry
(`lr.consume.event._lr_cron_retry(limit=50)`, every 5 minutes in
[`data/ir_cron_data.xml`](../../../../extra-addons/la_recaida_inventory/data/ir_cron_data.xml)).
It refuses events in `applied` or `reverted` state and rejects events from
another company. The screen lists the candidates it received in
`lr_inventory_data.events`; the engine that applies them is documented in
[POS Inventory Consumption Engine](pos_inventory_integration_consumption_engine.md).

### 4.6 Split check rebalance (`lr_split_apply` override)

The POS split reduces `qty` on the source line and copies the line into a
child order with a **new UUID**. Because the consumption engine derives delta
consumption from `qty - lr_consumed_qty`, an unrebalanced split would read the
reduction as a negative delta and register a **false waste** (defect T10 in the
code comments).

```mermaid
sequenceDiagram
    participant S as Split screen
    participant P as pos.config (inventory override)
    participant B as pos.config (split check base)
    participant L as pos.order.line

    S->>P: lr_split_apply(config_id, source_order_id, label, items, operation_uuid)
    P->>P: snapshot {line_id: (qty, lr_consumed_qty)} of the source order
    P->>B: super() with context lr_skip_inventory_consume = sentinel
    B-->>P: {child_id, child_uuid, ...} or {replayed: true}
    P->>L: distribute lr_consumed_qty between source line and child copy
    P->>P: lr.pos.operation.log("inventory_split_rebalance")
    P-->>S: the base result unchanged
```

Key properties:

* The base `lr_split_apply` runs under `lr_skip_inventory_consume=_LR_SKIP_CONSUME`,
  the private sentinel that makes `pos.order.line.write` skip consumption
  (a client cannot forge it — see the consumption engine page).
* A replayed operation (`result["replayed"]`) is returned untouched: the
  rebalance does not run twice.
* `_lr_split_rebalance_consumption(before, items, child)` skips lines that were
  moved whole into the child (their consumption travels with them) and pairs
  each partially-split source line with the child copy matching
  `product_id`, `lr_consumed_qty == 0` and `qty == moved_qty` (within `1e-6`).
  It then moves `min(moved_qty, consumed_before)` of the consumed units to the
  child and decrements the source, both writes under the skip sentinel.
* If no copy is found, a warning is logged (`"no se encontró la copia del
  split"`) and the line is left untouched, rather than guessing.
* Every successful rebalance writes an `inventory_split_rebalance` operation
  with `source_order_id`, `target_order_id` and `qty`.

---

## 5. Response payloads at a glance

`lr_inventory_data` (merged, the only read endpoint of the screen):

| Key | Added by | Notes |
|-----|----------|-------|
| `products[]` | base + **override** | `{id, product_id, name, quantity, min_stock, available_in_pos, manual_86, reason, uom, tracking, is_ingredient}` |
| `quants[]` | base + **override** | `stock.quant.search_read` rows, extended with ingredient quants |
| `locations[]` | base | Internal locations of the company (or global) |
| `auto_86` / `can_edit` | base | `lr_auto_86` flag and manager flag |
| `events[]` | **override** | Pending/error consumption events for the company |
| `waste_reasons[]` | **override** | `lr.waste.reason` selection |
| `counts` | base + **override** | `products`, `low_stock`, `out_of_stock`, `locations`, plus `ingredients` and `events` |

The client uses `is_ingredient` to split the list into *Ingredientes* and
*Productos* filters, and `quants` + `locations` to compute the per-location
quantity shown in the edit modal.

---

## 6. Transaction, idempotency and error contract

| Concern | Implementation |
|---------|----------------|
| Input coercion | Every id/quantity is wrapped in `try/except (TypeError, ValueError)` and re-raised as a translated `UserError`; `bool` values are rejected where they would silently become 1/0 |
| Company scoping | `_lr_admin_config` for the POS, `_lr_inventory_template` / `_lr_inventory_count` / explicit `company_id` checks for the referenced records |
| Idempotency | `lr_count_apply` returns early on an applied count; `lr_inventory_86_cascade` filters already-86 dishes; `lr_inventory_86_release` finds nothing on a second run; `_lr_mark` is idempotent by `(product_tmpl_id, kind, source_tmpl_id, company_id)` |
| Replay safety | `lr_split_apply` early-returns `{replayed: true}` from the base layer before the rebalance runs |
| Error surfaces | `AccessError` for permission/company violations, `UserError` for validation, so the client's `errorMessage()` shows them verbatim as toasts |
| Never blocks the POS | The console never propagates consumption errors — endpoints return state, and the retry loop (`lr_event_retry`, cron) is the recovery path |

---

## 7. Extending the console

To add a new inventory console endpoint:

1. Add the `@api.model` method to `pos.config` in
   `la_recaida_inventory/models/pos_config.py`.
2. Start with `self._lr_admin_require_manager()` (writes) or rely on the
   `point_of_sale.group_pos_user` check (reads) and `self._lr_admin_config(config_id)`.
3. Validate every referenced record with `_lr_inventory_location`,
   `_lr_inventory_template` or `_lr_inventory_count` instead of ad-hoc checks.
4. If the action must be auditable, log it with
   `self.env["lr.pos.operation"].log(<operation_type>, ...)` and add the type
   to the `operation_type` selection (either in `la_recaida_pos_ops`
   or via `selection_add` as `LrPosOperation` does here).
5. If the action changes `available_in_pos`, keep the `available_in_pos` /
   `lr_86_manual` / `lr_86_reason` trio in sync and open an `lr.inventory.86`
   cause so the release logic stays correct.
6. Call it from `LrInventoryScreen` via `this.orm.call("pos.config", ...)` and
   refresh with `await this.load()`.

---

## 8. Related pages

| Topic | Page |
|-------|------|
| Parent module | [POS inventory integration](../pos_inventory_integration.md) |
| Stock-move side of the same module | [POS inventory consumption engine](pos_inventory_integration_consumption_engine.md) |
| Add-on bootstrap, sequences and audit rules | [Add-on bootstrap and audit configuration](../addon_bootstrap_and_audit_configuration.md) |
| Counts, waste and stock adjustments | [Inventory counting, waste and stock adjustments](../inventory_counting_waste_and_stock_adjustments.md) |
| Consumption events and 86 causes | [Inventory consumption and 86 tracking](../inventory_consumption_and_86_tracking.md) |
| Recipes, ingredients and units | [Inventory recipes, catalog and units](../inventory_recipes_catalog_and_units.md) |
| Base admin console it extends | [POS admin backend models — console API](../../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_backend_models/pos_admin_backend_models_console_api.md) |
| Client screen | [POS admin frontend screens — inventory](../../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_frontend_screens/pos_admin_frontend_screens_inventory.md) |
| Split check it hooks into | [Split check](../../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_split_check.md) |
| Consumers of the 86 flags | [Kitchen fulfillment — KDS board and state](../../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon/la_recaida_kds_addon_board_and_state.md) |
