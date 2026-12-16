# POS Inventory Console Operations

Server-side **operator console** for the POS inventory screen of `la_recaida_inventory`. This page documents the RPC methods, guards, validation rules and data shapes implemented in `extra-addons/la_recaida_inventory/models/pos_config.py`: the surface a POS manager uses from the terminal to log waste, run physical counts, cascade / release *86* (out-of-stock) marks through published recipes, retry failed consumption events, and keep recipe consumption consistent across check splits.

The automatic consumption engine that runs when a line is sent to preparation lives in the sibling page [consumption engine](pos_inventory_integration_consumption_engine.md); this page only covers the *human-triggered* operations layered on top of it.

---

## 1. Purpose and scope

| Concern | Owner |
|---|---|
| RPC surface exposed to `pos.config` (`lr_*` methods) | **this module** (`pos_config.py`) |
| Consumption of ingredients when a line enters `preparing` | [consumption engine](pos_inventory_integration_consumption_engine.md) |
| Recipe / version modeling, UoM and costing | [recipe definition](../recipe_consumption_and_stock_integration/recipe_consumption_and_stock_integration_recipe_definition.md), [product costing](../recipe_consumption_and_stock_integration/recipe_consumption_and_stock_integration_product_costing.md) |
| `lr.waste`, `lr.inventory.count`, `lr.inventory.86` models | [inventory control and availability](../inventory_control_and_availability.md) |
| `lr.consume.event` persistence and `_lr_apply()` | [consume events](../recipe_consumption_and_stock_integration/recipe_consumption_and_stock_integration_consume_events.md) |
| Access groups, sequences, cron and audit rules | [audit rule configuration](../inventory_audit_rule_configuration.md) |
| The screen that calls these methods | [pos admin inventory screen](../../../pos_administration_and_configuration/la_recaida_pos_admin_addon/pos_admin_frontend_screens/pos_admin_frontend_screens_inventory.md) |

The module declares three new audited operation types on the shared `lr.pos.operation` model (owned by `la_recaida_pos_ops`) and extends `pos.config` with the inventory configuration fields plus the console helpers.

---

## 2. Component inventory

| Component | File | Role |
|---|---|---|
| `LrPosOperation` | `models/pos_config.py` | Adds `inventory_split_rebalance`, `inventory_reversal` and `inventory_count` to `operation_type` (with `ondelete="cascade"`). |
| `PosConfig` | `models/pos_config.py` | Inventory settings (`lr_inventory_enabled`, `lr_bar_location_id`, `lr_kitchen_location_id`, `lr_shortage_policy`), the console guards, the RPC methods and their internal helpers. |

The module depends on `stock`, `la_recaida_kds`, `la_recaida_pos_ops` and `la_recaida_pos_admin` (see `extra-addons/la_recaida_inventory/__manifest__.py`).

```mermaid
flowchart TB
    UI["LrInventoryScreen (POS frontend)"]
    PC["pos.config (this module)"]
    SUPER["pos.config base from la_recaida_pos_admin"]
    OPS["pos.config from la_recaida_pos_ops (lr_split_apply)"]
    WASTE["lr.waste"]
    COUNT["lr.inventory.count"]
    C86["lr.inventory.86"]
    EVENT["lr.consume.event"]
    OP["lr.pos.operation"]
    PT["product.template"]
    QUANT["stock.quant"]

    UI -->|"orm.call"| PC
    PC -->|"super() on lr_inventory_data and lr_inventory_save"| SUPER
    PC -->|"super() on lr_split_apply"| OPS
    PC --> WASTE
    PC --> COUNT
    PC --> C86
    PC --> EVENT
    PC --> OP
    PC --> PT
    PC --> QUANT
    SUPER --> QUANT
    SUPER --> PT
```

---

## 3. Configuration fields added to `pos.config`

| Field | Type | Default | Meaning |
|---|---|---|---|
| `lr_inventory_enabled` | Boolean | `False` | Master switch: deduct recipe ingredients when a line moves to preparation. Read by the consumption engine. |
| `lr_bar_location_id` | Many2one `stock.location` | — | Source location for `bar` station lines (`ondelete="restrict"`, domain `usage = internal`). |
| `lr_kitchen_location_id` | Many2one `stock.location` | — | Source location for `kitchen` station lines. |
| `lr_shortage_policy` | Selection | `allow_warn` | `allow_warn` (negative stock allowed with a warning) or `block_prep` (block preparation without stock). |

`lr_auto_86` (the automatic 86 switch) and `_lr_recompute_86` belong to [la_recaida_pos_admin](../../../pos_administration_and_configuration/la_recaida_pos_admin_addon/pos_admin_core_models/pos_admin_core_models_session_deposit.md); this module only *consumes* them after a count is applied.

---

## 4. Access control

Every console entry point resolves the POS from `config_id` and then applies a permission gate. The gates come from two different authorities:

```mermaid
flowchart LR
    CALL["RPC call from POS"] --> CFG["_lr_admin_config(config_id)"]
    CFG --> G1{"_lr_admin_require_manager()"}
    G1 -->|"fails"| E1["AccessError"]
    G1 -->|"passes"| LOC["_lr_inventory_location(config, location_id)"]
    LOC --> V1{"internal usage?"}
    V1 -->|"no"| E2["UserError"]
    V1 -->|"yes"| V2{"same company?"}
    V2 -->|"no"| E3["AccessError"]
    V2 -->|"yes"| WORK["perform the operation"]
```

| Guard | Source | Effect |
|---|---|---|
| `_lr_admin_config` | la_recaida_pos_admin | Validates that `config_id` is an integer, exists and belongs to `env.companies`. |
| `_lr_admin_require_manager` | la_recaida_pos_admin | Uses `env.user.lr_is_pos_manager()` (single authority defined in branding). Required by waste, counts, 86 cascade/release and event retry. |
| `_lr_inventory_require_recipe_manager` | **this module** | Raises `AccessError` unless the user is in `la_recaida_inventory.group_lr_recipe_manager` or `base.group_system`. Exposed as a reusable helper for recipe-management entry points. |
| `_lr_inventory_location` | **this module** | Coerces the id, requires an existing `internal` location and blocks locations of another company. |

Because `point_of_sale.group_pos_manager` has **read-only** access to products, all writes to `product.template` from this module are performed through `.sudo()` *after* the guard has already passed. The code comments this explicitly in `lr_inventory_86_cascade`, `lr_inventory_86_release` and `lr_inventory_save`.

---

## 5. Read snapshot: `lr_inventory_data`

`lr_inventory_data(config_id)` is an **override** of the base implementation in la_recaida_pos_admin. The base returns `products`, `quants`, `locations`, `auto_86`, `can_edit` and `counts`. This module merges four additional payloads on top:

```mermaid
flowchart TB
    REQ["lr_inventory_data(config_id)"] --> BASE["super(): products, quants, locations, counts"]
    BASE --> EV["events = _lr_pending_events_data(config)"]
    BASE --> WR["waste_reasons = lr.waste.reason selection"]
    BASE --> ING["_lr_inventory_ingredients(config)"]
    ING --> TMPL["templates from published recipe versions of the company"]
    TMPL --> ROWS["append missing templates with is_ingredient = true"]
    TMPL --> EXQ["append extra quants for ingredient variants"]
    ROWS --> CNT["recompute counts.products / low_stock / ingredients / events"]
    EXQ --> CNT
    CNT --> OUT["single dict returned to the screen"]
```

* **`events`** — up to 50 `lr.consume.event` rows in `pending` or `error` state for the config's company, ordered `id asc`, each with `kind_label`, `station`, `attempts`, `last_error` (truncated to 300 chars) and `order` name. These are the events the console offers to retry.
* **`waste_reasons`** — the `lr.waste.reason` selection as `{value, label}` pairs, so the waste dialog never hard-codes the taxonomy.
* **Ingredient rows** — `_lr_inventory_ingredients(config)` collects `ingredient_id` from every `lr.recipe.version` in state `published` for the company. Templates not already present in the product list are appended with `is_ingredient: True`; existing rows are flagged in place. This is what lets the console show an ingredient that is never sold in the POS.
* **Extra quants** — a second `stock.quant` read for the ingredient variants (internal locations of the config's company, limit 2000) merged into the base list, de-duplicated by `(product_id, location_id)`.
* **Counters** — `counts.products`, `counts.low_stock`, `counts.ingredients` and `counts.events` are recomputed after the merge; the base `counts.out_of_stock` and `counts.locations` are preserved.

> If the config has no published recipe ingredients the method returns the base payload untouched — no extra query cost for installs that do not use recipes.

---

## 6. Waste logging: `lr_waste_log`

```mermaid
sequenceDiagram
    participant U as POS screen
    participant C as pos.config
    participant W as lr.waste
    participant S as stock.move
    U->>C: lr_waste_log(config_id, vals)
    C->>C: _lr_admin_require_manager() + _lr_admin_config()
    C->>C: validate product, qty, location, reason
    C->>W: sudo().create(source=manual, user_id, company_id)
    W->>S: create + _action_done to the inventory loss location
    W-->>C: waste record
    C-->>U: {id, name}
```

Validation performed **before** the record is created:

1. `vals` must be a dict; `product_id`, `location_id` and `qty` must be numeric.
2. `qty > 0`.
3. The product must exist, be `is_storable`, and belong to the config's company (otherwise `AccessError`).
4. The location passes `_lr_inventory_location` (internal, same company).
5. `reason` must be one of the `lr.waste.reason` selection values.
6. `reason == "other"` requires a non-empty `reason_text`.

The record is created with `source="manual"`, `user_id = env.user` and `employee_id` when the screen passes the logged cashier. Because `lr.waste.create` generates the stock move for `manual` sources, the console entry takes stock out of the internal location immediately, using the product's inventory-loss location (see [inventory control and availability](../inventory_control_and_availability.md)).

---

## 7. Physical counts

The count console drives the `lr.inventory.count` document through three RPC calls. All three require a manager.

```mermaid
stateDiagram-v2
    [*] --> draft: lr_count_open(config_id, location_id)
    draft --> draft: lr_count_save(config_id, count_id, lines)
    draft --> applied: lr_count_apply(config_id, count_id)
    applied --> applied: lr_count_apply (no-op, returns True)
    applied --> [*]
```

### 7.1 `lr_count_open`

1. Guard + config resolution, then `_lr_inventory_location` on `location_id`.
2. Reads every `stock.quant` in that location for storable products, **plus** all ingredients of the company's published recipes (`_lr_inventory_ingredients`), filtered to `is_storable`.
3. Aggregates quantity per product and rounds with the product's UoM.
4. Creates an `lr.inventory.count` for the config's company with one `lr.inventory.count.line` per product, `expected_qty` frozen at that moment.
5. Returns `_lr_count_data(count)`: `id`, `name`, `location_id`, `state` and each line's `product_id`, `name`, `uom`, `expected_qty`, `counted_qty`, `difference`, `reason`, `is_counted`.

### 7.2 `lr_count_save`

Only the lines sent are touched. Each entry must reference a `line_id` that belongs to the count, with a non-negative `counted_qty`. `reason` is stored trimmed or `False`. Writing `counted_qty` automatically sets `is_counted = True` in the `lr.inventory.count.line` model, which is what later makes the line eligible to be applied.

### 7.3 `lr_count_apply`

```mermaid
sequenceDiagram
    participant U as POS screen
    participant C as pos.config
    participant K as lr.inventory.count
    participant Q as stock.quant
    participant P as product.template
    participant O as lr.pos.operation
    U->>C: lr_count_apply(config_id, count_id)
    C->>C: _lr_admin_require_manager()
    C->>K: _lr_inventory_count(config, count_id) company check
    alt state already applied
        C-->>U: True (idempotent)
    else draft
        C->>K: action_apply()
        K->>Q: inventory_mode write + action_apply_inventory()
        Q-->>K: updated quants or stock.inventory.conflict
        opt config.lr_auto_86
            C->>P: _lr_recompute_86(count products)
        end
        C->>O: log("inventory_count", reason=count.name)
        C-->>U: True
    end
```

Two guards are worth noting:

* **Idempotency** — an already `applied` count returns `True` without touching stock.
* **Staleness** — `_lr_apply_lines()` in `lr.inventory.count` rejects the apply with a `UserError` when the stock moved since `expected_qty` was frozen, when a quant is `is_outdated`, or when the product has several quants (lot / package / owner) in the location that cannot be split from a single total.

---

## 8. 86 cascade through published recipes

Marking an ingredient as out of stock (86) can take down the dishes that use it. The console never does this automatically: the server exposes an **impact preview** and an explicit **cascade action**, and the screen wraps them in a confirmation dialog.

```mermaid
flowchart TB
    A["Manager marks an ingredient 86 in the console"] --> B["lr_inventory_86_impact(config_id, template_id)"]
    B --> C["_lr_86_dependents(template, config)"]
    C --> D["lr.recipe.line where version.state = published, version company = POS company, ingredient in template variants"]
    D --> E["filter recipe.active, product active, product company matches, product != template"]
    E --> F{"impact.pending > 0?"}
    F -->|"no"| Z["nothing else to ask"]
    F -->|"yes"| G["Screen asks: mark these dishes too?"]
    G -->|"cancel"| Z
    G -->|"confirm"| H["lr_inventory_86_cascade(config_id, template_id, reason)"]
    H --> I["sudo write available_in_pos = False, lr_86_manual = True, lr_86_reason = note"]
    I --> J["lr.inventory.86._lr_mark(kind=cascade, source=template)"]
    J --> K["returns updated count and names"]
```

* `lr_inventory_86_impact` is **read-only** and returns `{products, count, pending}` where `pending` counts the dependents still available in the POS.
* `lr_inventory_86_cascade` is **idempotent**: it re-filters on `available_in_pos` before writing, so a second call returns `{updated: 0, names: []}`.
* The note defaults to `"86 por ingrediente: <nombre>"` when no explicit reason is given.
* The cascade writes the *same field pair* as a manual 86 — `available_in_pos` (what the POS filters on) and `lr_86_manual` (which prevents the automatic stock-based 86 recompute from undoing the mark) — and additionally opens a causal row in `lr.inventory.86`.

### 8.1 Releasing: the reverse turn

When an ingredient comes back, the console offers to reactivate the dishes whose **only** open cause was that ingredient.

```mermaid
flowchart TB
    A["lr_inventory_86_release_impact(config_id, template_id)"] --> B["_lr_86_releasable(config, template)"]
    B --> C["candidates = dependents currently not available_in_pos"]
    C --> D{"another ingredient of that dish is blocked?"}
    D -->|"yes"| X["skip dish"]
    D -->|"no"| E["open causes = lr.inventory.86._lr_open_for(dish)"]
    E --> F{"no open causes?"}
    F -->|"yes (legacy mark without provenance)"| OK["releasable"]
    F -->|"no"| G{"a cause sourced from this template?"}
    G -->|"no"| X
    G -->|"yes"| H{"any other open cause blocking? (manual, or source still blocked)"}
    H -->|"yes"| X
    H -->|"no"| OK
    OK --> R["lr_inventory_86_release(config_id, template_id)"]
    R --> S["close causes: released_at = now"]
    S --> T{"no open causes left?"}
    T -->|"yes"| U["sudo write available_in_pos = True, lr_86_manual = False, lr_86_reason = False"]
    T -->|"no"| X
```

Helper semantics:

| Helper | Meaning |
|---|---|
| `_lr_86_ingredients_of(product, config)` | Ingredient templates of the published, active recipes that **produce** `product`. |
| `_lr_86_is_blocked(template)` | `lr_86_manual` is true, **or** `lr_min_stock > 0` and the product is not available in the POS. A non-sellable ingredient with `available_in_pos = False` from creation is *not* considered a block unless it has a minimum stock. |
| `_lr_86_releasable(config, template)` | Dishes that this ingredient can return to the menu, applying the two paths above (legacy marks by elimination, provenance-aware marks by open causes). |
| `_lr_inventory_template(config, template_id)` | Coerces the id, requires existence, blocks templates of another company. |

`lr_inventory_86_release_impact` returns `{products: [{id, name, sources, manual}], count}`, which the dialog renders as the confirmation list. The release itself is **never automatic** and is idempotent, because the second run finds no dishes left in 86.

---

## 9. Manual 86 provenance: `lr_inventory_save` override

The base `lr_inventory_save` lives in la_recaida_pos_admin (it writes `lr_min_stock`, applies stock adjustments through `stock.quant` and writes the manual 86 fields). This module extends it without changing the original flow:

```mermaid
sequenceDiagram
    participant U as POS screen
    participant C as pos.config
    participant P as product.template
    participant I as lr.inventory.86
    U->>C: lr_inventory_save(config_id, template_id, vals)
    C->>C: super(): validate + write min_stock / quant / is_86
    C->>P: lr_inventory_template(config, template_id)
    alt vals.is_86 is truthy
        C->>I: _lr_mark(template, "manual", reason="Marcado en el POS")
    else vals.is_86 is falsy
        C->>I: _lr_open_for(template) -> write released_at = now
    end
    C-->>U: base result
```

* Removing the 86 **by hand closes every open cause**: that is the manager's explicit decision.
* Calls that do not carry `is_86` return the base result unchanged.

---

## 10. Retrying failed consumption events: `lr_event_retry`

Consumption failures never block the kitchen or the checkout; they land as `lr.consume.event` rows in `pending` or `error`. The console surfaces them (section 5) and can re-drive them individually:

1. Manager guard + config resolution.
2. The event must exist and belong to the config's company (`AccessError` otherwise).
3. Only `pending` or `error` events can be retried; anything else raises `UserError`.
4. `event._lr_apply()` is called and the resulting **state string** is returned, which the screen turns into a toast (`applied` vs. still in error).

`_lr_apply()` takes a row lock, applies inside a savepoint and records `attempts` / `last_error`; see [consume events](../recipe_consumption_and_stock_integration/recipe_consumption_and_stock_integration_consume_events.md) for the full retry mechanics and the `_lr_cron_retry` cron.

---

## 11. Split check consumption rebalance: `lr_split_apply` override

A partial split reduces `qty` on the original line and copies it with a new uuid. Without an adjustment, the quantity reduction would be read by the consumption engine as a *negative delta* and would generate a fake waste (defect reference **T10** in the code comment). This override fixes that.

```mermaid
sequenceDiagram
    participant U as Split screen
    participant C as pos.config
    participant O as pos.order / pos.order.line
    participant L as lr.pos.operation
    U->>C: lr_split_apply(config_id, source_order_id, label, items, operation_uuid)
    C->>O: snapshot before = {line: (qty, lr_consumed_qty)}
    C->>C: super() with context lr_skip_inventory_consume = _LR_SKIP_CONSUME
    Note over C,O: the qty reduction is applied without triggering consumption or waste
    alt result is a replay or has no child
        C-->>U: result unchanged
    else new child created
        C->>C: _lr_split_rebalance_consumption(before, items, child)
        C->>O: child copy line lr_consumed_qty = moved_consumed
        C->>O: source line lr_consumed_qty = consumed_before - moved_consumed
        C->>L: log("inventory_split_rebalance", source/target order, qty)
        C-->>U: result
    end
```

`_lr_split_rebalance_consumption` details:

* A **full split** (the line itself moved to the child) is skipped: the line kept its consumption intact.
* `moved_qty` is clamped to the pre-split quantity; lines with no prior consumption are skipped.
* The child copy is located by matching `product_id`, `lr_consumed_qty == 0` and `|qty − moved_qty| < 1e-6`, among lines not yet used.
* Both writes use the `lr_skip_inventory_consume` sentinel context so the engine does not react to the change.
* If the copy is not found, a warning is logged (`"Inventario: no se encontró la copia del split para la línea %s"`) and the split result is still returned — the rebalance never breaks the split.

The sentinel is the module-private `_LR_SKIP_CONSUME` object imported from `models/pos_order_line.py`. Because it is compared by identity, an RPC caller sending `lr_skip_inventory_consume: true` cannot impersonate it (the value arrives as a bool). See the [consumption engine](pos_inventory_integration_consumption_engine.md) for the full sentinel contract.

---

## 12. RPC surface summary

| Method | Guard | Side effects | Returns |
|---|---|---|---|
| `lr_inventory_data(config_id)` | base user check (`group_pos_user`) | none (read) | merged snapshot (section 5) |
| `lr_waste_log(config_id, vals)` | manager | creates `lr.waste` (manual) + stock move to loss | `{id, name}` |
| `lr_count_open(config_id, location_id)` | manager | creates `lr.inventory.count` + lines | count data |
| `lr_count_save(config_id, count_id, lines)` | manager | writes `counted_qty` / `reason` | count data |
| `lr_count_apply(config_id, count_id)` | manager | applies quants, optional auto-86, logs operation | `True` |
| `lr_inventory_86_impact(config_id, template_id)` | manager | none (read) | `{products, count, pending}` |
| `lr_inventory_86_cascade(config_id, template_id, reason=None)` | manager | marks dependents 86 + opens causes | `{updated, names}` |
| `lr_inventory_86_release_impact(config_id, template_id)` | manager | none (read) | `{products, count}` |
| `lr_inventory_86_release(config_id, template_id)` | manager | closes causes + reactivates dishes | `{updated, names}` |
| `lr_inventory_save(config_id, template_id, vals)` | manager (base) | base write + 86 cause bookkeeping | base result |
| `lr_event_retry(config_id, event_id)` | manager | `_lr_apply()` on the event | resulting state |
| `lr_split_apply(...)` | base split guards | base split + consumption rebalance + operation log | base result |

---

## 13. Error handling conventions

| Condition | Exception | Typical message |
|---|---|---|
| Not a manager / no company access | `AccessError` | `"Necesitas permisos de encargado para esta acción."` |
| Missing recipe-manager group | `AccessError` | `"Necesitas permisos de recetas para esta acción."` |
| Record or config of another company | `AccessError` | `"El producto no pertenece a esta compañía."` |
| Non-numeric id / quantity | `UserError` | `"El producto, la ubicación o la cantidad no son válidos."` |
| Location not internal | `UserError` | `"La ubicación debe ser interna."` |
| `qty <= 0` on a waste | `UserError` | `"La cantidad de la merma debe ser mayor que cero."` |
| Waste reason `other` without text | `UserError` | `"Describe el motivo de la merma."` |
| Count line not of this count | `UserError` | `"La línea no pertenece a este conteo."` |
| Event outside `pending`/`error` | `UserError` | `"Solo se reintentan eventos pendientes o en error."` |
| Stale count / stale quant on apply | `UserError` (from `lr.inventory.count`) | `"El recuento está desactualizado…"` |

All messages go through `self.env._(...)` so they are translatable.

---

## 14. Related pages

* Parent: [POS inventory integration](../pos_inventory_integration.md)
* Sibling: [consumption engine](pos_inventory_integration_consumption_engine.md) — `pos.order` / `pos.order.line` hooks, sentinels, event creation.
* Addon overview: [la_recaida_inventory addon](../../la_recaida_inventory_addon.md)
* Data models: [inventory control and availability](../inventory_control_and_availability.md), [consume events](../recipe_consumption_and_stock_integration/recipe_consumption_and_stock_integration_consume_events.md)
* Access groups and crons: [audit rule configuration](../inventory_audit_rule_configuration.md)
* Screen implementation: [pos admin inventory screen](../../../pos_administration_and_configuration/la_recaida_pos_admin_addon/pos_admin_frontend_screens/pos_admin_frontend_screens_inventory.md)
* Split base implementation: [split check](../../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon/la_recaida_pos_ops_split_check.md)
* Operation audit trail: [operation bridge](../../../audit_compliance_and_quality_assurance/la_recaida_audit_addon/pos_audit_operational_capture/pos_audit_operational_capture_operation_bridge.md)
