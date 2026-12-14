# Recipe Consumption & Stock Integration

Add-on: `extra-addons/la_recaida_inventory` — Odoo 20.0.1.6.0 (`La Recaída Inventario`)

> **Scope of this page.** The *engine room* of the inventory add-on: it declares **which ingredients
> leave the warehouse** for every unit sold (recipes) and records that departure as **native Odoo
> `stock.move` records** (consumption events), together with the read-only **cost/margin projection**
> that turns those recipes into a bar-costing report.
>
> Consumption mechanics are the only thing documented here. Everything that *triggers* consumption lives
> in [POS–inventory integration](pos_inventory_integration.md); waste, counts and the 86 cascade live in
> [inventory control and availability](inventory_control_and_availability.md); the audited models list
> lives in [inventory audit rule configuration](inventory_audit_rule_configuration.md). The enclosing
> add-on page is [la_recaida_inventory_addon.md](../la_recaida_inventory_addon.md).

---

## 1. Purpose

A bar/kitchen sells **prepared** products (cocktails, dishes) that are *not* stock-tracked, while their
**ingredients are**. Odoo's `pos_stock` only discounts products with `is_storable = True` at payment
time — it therefore discounts nothing for a cocktail, and it discounts a storable item *again* if a
recipe also existed for it (see the explicit guard in `LrRecipeVersion.action_publish`).

This module closes that gap with three coordinated responsibilities:

1. **Recipes as versioned, append-only data** — "for one unit sold of product X, which storable products
   leave the warehouse and in what quantity?" Published history is never edited, only superseded.
2. **Deterministic, idempotent consumption** — every consumption is an `lr.consume.event` row that
   freezes the ingredient list at sale time (JSON snapshot) and materialises it as one `stock.move` per
   ingredient, in a single transaction, exactly once.
3. **A costing projection** — the same data, read backwards and read-only, answers "what does this plate
   cost me and what do I earn on it?" without touching accounting.

The recurring design constraint across all of it: **inventory must never block the kitchen or the
till.** A recipe problem, a missing location or a stock inconsistency degrades to a retryable `error`
event, never to a failed payment or a stuck comanda.

---

## 2. Component inventory

Five files, seven classes. Nothing here is UI code and nothing here touches the POS front-end directly.

| File | Component | Role |
|---|---|---|
| `models/lr_recipe.py` | `LrRecipe` | Recipe header: one *active* recipe per (sold product, company). Published-version lookup API and the recipe-level cost/margin fields. |
| `models/lr_recipe.py` | `LrRecipeVersion` | `draft → published → archived` lifecycle, publish/archive actions, immutability guards, RPC state guard (`INV-5`). |
| `models/lr_recipe.py` | `LrRecipeLine` | Ingredient row: `qty`, recipe UoM, preparation waste %, modifier flag; validates storable/convertible and converts to stock quantity. |
| `models/uom_uom.py` | `UomUom` | `_lr_category_root` — Odoo 20 UoM convertibility check via `parent_path` root (the field `category_id` no longer exists). |
| `models/lr_consume_event.py` | `LrConsumeEvent` | The transactional ledger: idempotent registration, JSON snapshot, apply/reverse/waste dispatch, state machine, retries, archival. |
| `models/stock_move.py` | `StockMove` | One field: `lr_consume_event_id`, the navigable event ↔ move link. |
| `models/product_product.py` | `ProductProduct` | Read-only costing layer: `lr_cost_estimated`, `lr_cost_source`, `lr_price_net`, `lr_margin`, `lr_margin_pc`. |

Supporting artefacts that wire the module at install/runtime time:

| Artefact | What it provides |
|---|---|
| `__manifest__.py` | `depends`: `stock`, `la_recaida_kds`, `la_recaida_pos_ops`, `la_recaida_pos_admin`; `post_init_hook = post_init_hook`. |
| `hooks.py` / `migrations/20.0.1.1.0/post-global-sequences.py` | `_globalize_sequences` — clears `company_id` on the three pilot sequences so they exist in any database. |
| `data/ir_sequence_data.xml` | Global sequences `lr.consume.event` (`CONSUME/%(year)s/`), `lr.waste`, `lr.inventory.count`. |
| `data/stock_location_data.xml` | `stock_location_consumption` — shared virtual `usage="production"` sink, `company_id = False`. |
| `data/ir_cron_data.xml` | `cron_lr_consume_retry` (every 5 min) and `cron_lr_consume_archive` (monthly). |
| `security/la_recaida_inventory_security.xml` | `group_lr_recipe_manager` (implies `group_pos_manager`) and `ir.access` multi-company rules on `lr.recipe`, `lr.recipe.version`, `lr.recipe.line`, `lr.consume.event`. |
| `data/auditlog_rules.xml` | Calls `auditlog.rule.lr_ensure_inventory_audit_rules` (idempotent, one rule per model). |

---

## 3. Architecture

```mermaid
flowchart TD
    subgraph TRIG["Triggers - pos_inventory_integration"]
        KDS["pos.order.line.kds_set_state"]
        QTY["pos.order.line.write qty"]
        CANCEL["pos.order.write state=cancel"]
        SPLIT["pos.config.lr_split_apply"]
    end

    subgraph DEF["Recipe definition"]
        REC["LrRecipe lr.recipe"]
        VER["LrRecipeVersion lr.recipe.version"]
        LINE["LrRecipeLine lr.recipe.line"]
        UOM["UomUom _lr_category_root"]
    end

    subgraph CONS["Consumption engine"]
        EVT["LrConsumeEvent lr.consume.event"]
        SNAP["recipe_snapshot JSON"]
        STATE["state: pending / applied / error / reverted"]
    end

    subgraph OUT["Native Odoo and sibling models"]
        MOVE["stock.move + stock.move.line"]
        WASTE["lr.waste source=consume"]
        T86["pos.config._lr_recompute_86"]
        COUNTER["pos.order.line.lr_consumed_qty"]
    end

    subgraph COST["Costing projection"]
        PROD["ProductProduct lr_cost_estimated / lr_margin"]
    end

    LINE --> UOM
    REC --> VER
    VER --> LINE
    VER -->|"_lr_published_version_for"| EVT
    TRIG --> EVT
    EVT --> SNAP
    EVT --> STATE
    EVT --> MOVE
    EVT --> WASTE
    EVT --> COUNTER
    EVT --> T86
    MOVE -.->|"lr_consume_event_id"| EVT
    VER -->|"cost_estimated"| PROD
    LINE -->|"_lr_stock_qty x standard_price"| PROD
```

Reading the diagram: **recipes flow right into events, events flow down into native `stock.move`.** The
only backwards arrow is the costing projection, which reads recipes and never writes.

### Layering rules enforced in code

| Rule | Where it is enforced |
|---|---|
| Only the module may publish/archive a version | `_LR_RECIPE_TRANSITION` private sentinel identity check in `LrRecipeVersion.create` / `write` (`INV-5`) |
| Published recipes are immutable | `LrRecipeLine._lr_require_draft`, `LrRecipeVersion.write` / `unlink` |
| A recipe cannot exist for a stock-tracked product | `LrRecipeVersion.action_publish` raises when `product_id.is_storable` |
| Recipes read *only* the published version | `LrRecipe._lr_published_version`, `_lr_published_version_for` |
| Consumption is idempotent per (line, kind, seq) | `_lr_line_kind_seq_uniq` + pre-check in `_lr_register` + `savepoint` on `IntegrityError` |
| Consumption never blocks the KDS or payment | `try`/`except` in `_lr_apply` and in the `PosOrderLine` hooks |
| Nothing in the engine writes recipe data | `product_product.py` is pure compute |

---

## 4. Sub-modules

The module splits into three documented slices. Read them in this order — each one assumes the previous.

### 4.1 [Recipe definition — `lr.recipe`, `lr.recipe.version`, `lr.recipe.line`, `uom.uom`](recipe_consumption_and_stock_integration/recipe_consumption_and_stock_integration_recipe_definition.md)

The *authoring* side. Covers the three recipe models, the `draft → published → archived` lifecycle, why
publication is a one-way transition, the immutability guards that keep published history intact, the
`_LR_RECIPE_TRANSITION` sentinel, all validation constraints (single active recipe, single published
version, storable ingredient, convertible UoM, `0 ≤ waste_pc ≤ 100`), and `LrRecipeLine._lr_stock_qty`
— the single function that turns `qty × (1 + waste_pc/100)` into a stock-unit quantity with HALF-UP
rounding.

Key API surface consumed elsewhere:

```python
LrRecipe._lr_published_version_for(product, company)  # -> lr.recipe.version (or empty)
LrRecipeLine._lr_stock_qty(sold_qty, apply_waste=True)  # -> quantity in ingredient UoM
UomUom._lr_category_root()  # -> root of parent_path, the Odoo 20 "category"
```

### 4.2 [Consume events — `lr.consume.event`, `stock.move`](recipe_consumption_and_stock_integration/recipe_consumption_and_stock_integration_consume_events.md)

The *transactional ledger*. Covers the `lr.consume.event` data model and its two DB constraints, the four
`kind` values and their diverging effects, the `pending → applied / error / reverted` state machine, the
idempotent registration sequence (pre-check plus `IntegrityError` recovery, `seq` counted over *archived*
rows so a recall can be re-prepared), the two flavours of `recipe_snapshot` (relative vs. `absolute:
true`), the three-layer concurrency and error protection in `_lr_apply`, and the retry/archival paths
(UI button, 5-minute cron, POS console, inventory screen).

The one behaviour worth remembering from this slice: **a negative delta and a cancellation do not return
stock.** They produce `lr.waste` rows with `source="consume"` (D6 — the ingredient was already consumed
or prepared, so the loss is documented, not reversed). Only `kind="reversal"` (a KDS recall back to
`new`) emits compensating moves from the consumption sink to the origin location.

### 4.3 [Product costing — `product.product`](recipe_consumption_and_stock_integration/recipe_consumption_and_stock_integration_product_costing.md)

The *read-only projection*. Covers the five computed fields on `product.product`, the cost resolution
order (`recipe` → `standard` → `none`), why `lr_cost_source` exists (to distinguish a real zero from
missing data), the VAT-stripping via `account.tax.compute_all` that produces `lr_price_net`, and the
deliberate refusal to compute a margin when `lr_cost_source == "none"`.

---

## 5. End-to-end flow

From a cook tapping *start* to a stock move, a waste row, a consumed counter and a possible 86:

```mermaid
sequenceDiagram
    participant COOK as KDS tablet
    participant POL as pos.order.line
    participant CE as lr.consume.event
    participant SM as stock.move
    participant W as lr.waste
    participant CFG as pos.config

    COOK->>POL: kds_set_state("preparing")
    POL->>POL: _lr_consume_current_qty()
    POL->>POL: delta = qty - lr_consumed_qty
    POL->>POL: _lr_published_version()
    POL->>POL: _lr_source_location(config) bar o kitchen
    POL->>CE: _lr_register(line, kind, delta, version, source, consumption)
    CE->>CE: _lr_snapshot_from_version(version)
    CE->>CE: _lr_next_seq(line_uuid, kind)
    CE-->>POL: evento (nuevo o recuperado)
    POL->>CE: _lr_apply()
    CE->>CE: try_lock_for_update() + savepoint
    alt kind initial o delta positivo
        CE->>SM: _lr_create_moves(...) + _action_done()
        CE->>POL: lr_consumed_qty += qty_signed
        CE->>CFG: _lr_refresh_86() si lr_auto_86
    else delta negativo
        CE->>W: _lr_create_wastes(reason="prep")
    else reversal
        CE->>SM: movimiento compensatorio consumo -> origen
        CE->>POL: lr_consumed_qty = 0 y eventos previos a reverted
    else cancel_waste
        CE->>W: _lr_create_wastes(reason="cancel_after_prep")
    end
    CE-->>POL: state = applied  (o error, reintentable)
    POL-->>COOK: la transicion del KDS continua siempre
```

### Data model relationships

```mermaid
flowchart LR
    R["lr.recipe<br/>product_id, company_id, active"]
    V["lr.recipe.version<br/>state, published_at, cost_estimated"]
    L["lr.recipe.line<br/>qty, uom_id, waste_pc, is_modifier"]
    E["lr.consume.event<br/>kind, seq, state, qty_signed, recipe_snapshot"]
    M["stock.move<br/>lr_consume_event_id"]
    W["lr.waste<br/>event_id, source=consume"]
    PO["pos.order.line<br/>lr_consumed_qty, lr_last_consume_event_id"]

    R -->|"version_ids"| V
    V -->|"line_ids"| L
    R -->|"recipe_id"| E
    V -->|"recipe_version_id"| E
    E -->|"move_ids"| M
    E -->|"waste_ids"| W
    E -->|"line_id"| PO
    PO -->|"lr_consume_event_ids"| E
```

Two links are deliberately loose: `event.order_id`, `event.line_id`, `event.recipe_id` and
`stock.move.lr_consume_event_id` all use `ondelete="set null"`, so deleting an order, a recipe or a move
never destroys the consumption ledger. `lr.consume.event` also carries `line_uuid` — the POS line UUID —
as its durable identity, which is what lets consumption survive a bill split (handled outside this
module, see below).

---

## 6. Integration points outside this module

| Direction | Counterpart | Contract used | Documented in |
|---|---|---|---|
| **Inbound** | `pos.order.line` | `kds_set_state` (`preparing` → consume, `new` ← `preparing|ready` → reverse), `write(qty=…)` for deltas, `write(lr_kds_event="cancel")`, `unlink`, `_lr_consume_current_qty`, `_lr_reverse_consumption`, `_lr_waste_cancelled` | [pos_inventory_integration.md](pos_inventory_integration.md) |
| **Inbound** | `pos.order` | `write(state="cancel")` → `lines._lr_waste_cancelled()` | [pos_inventory_integration.md](pos_inventory_integration.md) |
| **Inbound** | `pos.config` | `lr_inventory_enabled`, `lr_bar_location_id` / `lr_kitchen_location_id`, `lr_shortage_policy`, `lr_auto_86`, `lr_event_retry`, `_lr_pending_events_data`, `lr_split_apply` | [pos_inventory_integration.md](pos_inventory_integration.md) |
| **Inbound** | `la_recaida_kds` | `kds_state`, `kds_station` (`bar` / `kitchen`) — the consumption trigger and the origin-location selector | [la_recaida_kds_addon.md](../la_recaida_kds_addon.md) |
| **Outbound** | `stock` core | `stock.move` / `stock.move.line` creation with `_action_done()`, `stock.quant`, `uom.uom._compute_quantity` | — (Odoo core) |
| **Outbound** | `lr.waste` | Writes `source="consume"` rows; manual wastes are the other module's business | [inventory_control_and_availability.md](inventory_control_and_availability.md) |
| **Outbound** | `pos.config._lr_recompute_86` | Passes the snapshot's ingredient templates so an exhausted ingredient cascades the dish off the menu | [inventory_control_and_availability.md](inventory_control_and_availability.md) |
| **Outbound** | `auditlog.rule` | `lr.recipe`, `lr.recipe.version` and `lr.waste` are audited; **`lr.consume.event` is not** — its own row *is* the audit trail | [inventory_audit_rule_configuration.md](inventory_audit_rule_configuration.md) |
| **Outbound** | `lr.pos.operation` | The split rebalance logs `inventory_split_rebalance` | [la_recaida_pos_ops_addon.md](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md) |

### The bill-split interaction

`lr.consume.event` is keyed by `line_uuid`, not by `line_id`, precisely because
`pos.config.lr_split_apply` reduces the original line's `qty` and copies it with a **new** UUID. Without
intervention that reduction would read as a negative delta and fabricate waste (T10). The countermeasure
lives in `pos_inventory_integration` but depends on this module's field semantics:
`_lr_split_rebalance_consumption` redistributes `lr_consumed_qty` between the original and the child copy
using the private sentinel context `lr_skip_inventory_consume = _LR_SKIP_CONSUME`, which is the only way
to write `lr_consumed_qty` without firing a consumption event. The sentinel is an `object()` identity so
no JSON-RPC payload can ever reproduce it (`INV-2`).

---

## 7. Runtime and operations

```mermaid
flowchart LR
    PENDING["evento pending / error"] -->|"5 min"| CRON["cron_lr_consume_retry<br/>_lr_cron_retry(limit=50)"]
    PENDING -->|"boton Reintentar"| ACT["action_retry()<br/>check_access write"]
    PENDING -->|"consola POS"| CONSOLE["pos.config.lr_event_retry"]
    CRON --> APPLY["_lr_apply()"]
    ACT --> APPLY
    CONSOLE --> APPLY
    APPLY -->|"ok"| DONE["state = applied"]
    APPLY -->|"falla"| ERR["state = error<br/>attempts += 1<br/>last_error"]
    ERR --> PENDING
    DONE -->|"mensual, 180 dias"| ARCH["cron_lr_consume_archive<br/>active = False"]
```

Failed events are visible and recoverable from three places: the event form itself, the POS admin console
(`pos.config.lr_event_retry`, manager-only, validates company and state), and the POS inventory screen
(`_lr_pending_events_data`, up to 50 rows with `attempts` and a truncated `last_error`).

Operational notes:

- **Sequences are global.** `hooks.py::_globalize_sequences` and the `20.0.1.1.0` post-migration clear
  `company_id` on `lr.consume.event`, `lr.waste` and `lr.inventory.count` so the prefixes
  `CONSUME/%(year)s/` and `MERMA/%(year)s/` resolve in every database.
- **The consumption sink is shared.** `stock_location_consumption` has `usage="production"` and
  `company_id = False`, so it works for every company and never appears as a valuation entry for a sale.
- **Archival never deletes.** `_lr_cron_archive(days=180)` only flips `active`, and `_lr_next_seq` reads
  with `active_test=False`, so an archived sequence number is never reused.
- **Access** is gated by `group_lr_recipe_manager` (implies `point_of_sale.group_pos_manager`) for recipe
  authoring and for the console actions; `ir.access` rules keep `lr.recipe`, `lr.recipe.version`,
  `lr.recipe.line` and `lr.consume.event` inside the user's companies.

---

## 8. Design guarantees at a glance

| Guarantee | Mechanism | Failure mode if absent |
|---|---|---|
| **Idempotency** | `UNIQUE (line_uuid, kind, seq)`; `_lr_register` returns the existing event; `_lr_apply` skips terminal states | Double discount from two tablets or a retried request |
| **Failure isolation** | `savepoint` + broad `except` in `_lr_apply`; the KDS hook catches everything (`I13`) | A stock error would block preparation or payment |
| **Immutability of history** | Draft-only edits; published versions archived, never rewritten; JSON snapshot frozen per event | A recipe edit would silently rewrite past consumption |
| **Auditability** | The event row carries user, employee, session, company, snapshot, `attempts`, `last_error`; moves link back via `lr_consume_event_id` | Consumption unexplainable after the fact |
| **No double discount with `pos_stock`** | `action_publish` rejects recipes for `is_storable` products | Odoo and the recipe would each discount the same item |
| **Honest reporting** | `lr_cost_source` distinguishes `recipe` / `standard` / `none`; margin is left blank when there is no cost | An uncosted plate would read as 100 % margin |
| **Multi-company safety** | `company_id` taken from the POS config; `ir.access` rules on all four models | Cross-company stock leakage |

---

## 9. Related documentation

- [la_recaida_inventory_addon.md](../la_recaida_inventory_addon.md) — the enclosing add-on
- [pos_inventory_integration.md](pos_inventory_integration.md) — what triggers consumption and the split rebalance
- [inventory_control_and_availability.md](inventory_control_and_availability.md) — waste, counts and the 86 cascade fed by `_lr_refresh_86`
- [inventory_audit_rule_configuration.md](inventory_audit_rule_configuration.md) — which inventory models are audited and why
- [inventory_management_and_kitchen_fulfillment.md](../../inventory_management_and_kitchen_fulfillment.md) — the domain overview
- [la_recaida_kds_addon.md](../la_recaida_kds_addon.md) — `kds_state` / `kds_station`, the trigger source
- [operational_scripts_recaida_bootstrap_and_backfill.md](../../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_recaida_bootstrap_and_backfill.md) — `scripts/la_recaida_inventory_pilot.py` bootstraps pilot ingredients and recipes

Sub-module pages:

1. [Recipe definition](recipe_consumption_and_stock_integration/recipe_consumption_and_stock_integration_recipe_definition.md)
2. [Consume events](recipe_consumption_and_stock_integration/recipe_consumption_and_stock_integration_consume_events.md)
3. [Product costing](recipe_consumption_and_stock_integration/recipe_consumption_and_stock_integration_product_costing.md)
