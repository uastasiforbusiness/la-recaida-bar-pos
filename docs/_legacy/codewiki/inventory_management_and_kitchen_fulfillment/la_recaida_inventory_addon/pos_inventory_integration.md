# POS↔Inventory Integration

**Module:** `inventory_management_and_kitchen_fulfillment` → [`la_recaida_inventory_addon`](../la_recaida_inventory_addon.md) → `pos_inventory_integration`

**Addon:** `extra-addons/la_recaida_inventory` (version `20.0.1.6.0`)
**Depends on:** `stock`, `la_recaida_kds`, `la_recaida_pos_ops`, `la_recaida_pos_admin`

---

## 1. Purpose

This module is the **runtime bridge between the Point of Sale order lifecycle and the stock ledger**. It answers one question for every POS order line: *"the kitchen/bar just started preparing these units — which ingredients must leave stock, from which location, and how do we keep the books honest when the quantity changes afterwards?"*

It is deliberately the *last* link of the inventory addon: recipes and stock mechanics live elsewhere, the POS console UI lives elsewhere, and the KDS state machine lives elsewhere. What lives **here** is the glue that turns POS events into `lr.consume.event` records, and turns inventory reality (86 flags, physical counts, wastes, failed consumption attempts) back into POS operations callable from the touch screen.

| Concern | Owner page |
|---|---|
| Recipe definition, versions, consume-event engine, stock moves | [`recipe_consumption_and_stock_integration`](recipe_consumption_and_stock_integration.md) |
| `lr.waste`, `lr.inventory.count`, `lr.inventory.86` models and availability rules | [`inventory_control_and_availability`](inventory_control_and_availability.md) |
| KDS state machine (`kds_state`, `kds_set_state`) | [`la_recaida_kds_addon`](../la_recaida_kds_addon.md) |
| `lr.pos.operation` audit ledger, split/combine check | [`la_recaida_pos_ops_addon`](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md), [`la_recaida_pos_ops_split_check.md`](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon/la_recaida_pos_ops_split_check.md) |
| `pos.config` admin console base API (`lr_inventory_data`, `lr_inventory_save`, `lr_auto_86`, `_lr_recompute_86`) | [`la_recaida_pos_admin_addon`](../../pos_administration_and_configuration/la_recaida_pos_admin_addon.md) |
| Inventory console screen (`LrInventoryScreen`) | [`pos_admin_frontend_screens_inventory.md`](../../pos_administration_and_configuration/la_recaida_pos_admin_addon/pos_admin_frontend_screens/pos_admin_frontend_screens_inventory.md) |
| Audit-log rules for the new models | [`inventory_audit_rule_configuration`](inventory_audit_rule_configuration.md) |

---

## 2. Code inventory

The module is small in surface area but dense in behaviour: **3 files, 4 classes**.

| File | Component | Role |
|---|---|---|
| `models/pos_order_line.py` | `PosOrderLine` | **Consumption engine.** Extends `pos.order.line` with `lr_consumed_qty`, hooks `kds_set_state` / `write` / `unlink` / `create`, and drives initial consumption, quantity deltas, recall reversal and cancellation waste. |
| `models/pos_order.py` | `PosOrder` | **Order-level trigger.** Turns an order `state → cancel` into per-line cancellation waste. |
| `models/pos_config.py` | `PosConfig` | **Console operations.** Extends the admin console RPC surface with ingredient rows, waste logging, physical counts, 86 cascade/release, event retry and split-check consumption rebalancing. |
| `models/pos_config.py` | `LrPosOperation` | **Audit vocabulary.** Adds three inventory operation types to `lr.pos.operation`. |

Detailed component-level documentation:

- [`pos_inventory_integration_consumption_engine.md`](pos_inventory_integration/pos_inventory_integration_consumption_engine.md) — `PosOrderLine` + `PosOrder`: the POS→stock transformation.
- [`pos_inventory_integration_console_operations.md`](pos_inventory_integration/pos_inventory_integration_console_operations.md) — `PosConfig` + `LrPosOperation`: the manager-facing RPC surface served to the POS inventory screen.

---

## 3. Architecture

### 3.1 Component map

```mermaid
graph TB
    subgraph POS["POS front end (touch screen)"]
        INV["LrInventoryScreen<br/>(la_recaida_pos_admin)"]
        FLOOR["Order / KDS actions"]
    end

    subgraph BRIDGE["pos_inventory_integration"]
        CFG["pos.config<br/>PosConfig"]
        OPLOG["lr.pos.operation<br/>LrPosOperation"]
        LINE["pos.order.line<br/>PosOrderLine"]
        ORD["pos.order<br/>PosOrder"]
    end

    subgraph SUPPORT["Supporting addons"]
        KDS["kds_set_state<br/>(la_recaida_kds)"]
        ADMIN["pos.config console base<br/>(la_recaida_pos_admin)"]
        SPLIT["lr_split_apply<br/>(la_recaida_pos_ops)"]
    end

    subgraph INVENTORY["Inventory models (la_recaida_inventory)"]
        EVT["lr.consume.event"]
        REC["lr.recipe / lr.recipe.version"]
        WASTE["lr.waste"]
        CNT["lr.inventory.count"]
        C86["lr.inventory.86"]
    end

    subgraph STOCK["stock"]
        MOVE["stock.move"]
        QUANT["stock.quant"]
    end

    INV -->|"ORM call"| CFG
    FLOOR -->|"kds_set_state"| KDS
    KDS -->|"hook override"| LINE
    ORD -->|"write state=cancel"| LINE
    SPLIT -->|"rebalance hook"| CFG
    CFG -->|"super call"| ADMIN
    CFG --> OPLOG

    LINE -->|"_lr_register + _lr_apply"| EVT
    LINE -->|"_lr_published_version_for"| REC
    LINE -->|"cancellation waste"| EVT
    EVT --> MOVE
    EVT --> WASTE

    CFG -->|"lr_waste_log"| WASTE
    CFG -->|"lr_count_open/save/apply"| CNT
    CFG -->|"86 cascade / release"| C86
    CFG -->|"offer release 86"| QUANT
    CFG -->|"lr_event_retry"| EVT
    CFG --> REC
    CNT --> QUANT
    WASTE --> MOVE
    C86 --> QUANT
```

### 3.2 Product configuration surface

`PosConfig` adds four fields on `pos.config` that gate every behaviour in this module:

| Field | Type | Purpose |
|---|---|---|
| `lr_inventory_enabled` | Boolean, default `False` | Master switch. When off, `_lr_consume_config()` returns an empty recordset and *no* consumption happens anywhere. |
| `lr_bar_location_id` | `stock.location` (internal only) | Source location for lines whose `kds_station == "bar"`. |
| `lr_kitchen_location_id` | `stock.location` (internal only) | Source location for lines whose `kds_station == "kitchen"`. |
| `lr_shortage_policy` | Selection (`allow_warn` / `block_prep`) | Declares whether preparation may proceed on negative stock (warning) or must be blocked. |

**Location resolution (decision D5).** `_lr_source_location()` maps station → configured location, falling back to `config.picking_type_id.default_location_src_id`. The consumption sink is always the virtual production location `la_recaida_inventory.stock_location_consumption` resolved by `_lr_consumption_location()`.

```mermaid
flowchart LR
    ST["line.kds_station"] --> Q{"station?"}
    Q -->|bar| B["config.lr_bar_location_id"]
    Q -->|kitchen| K["config.lr_kitchen_location_id"]
    Q -->|"unset"| P["picking_type.default_location_src_id"]
    B --> R{"location found?"}
    K --> R
    P --> R
    R -->|yes| SRC["source location"]
    R -->|no| P
```

### 3.3 The consumption state machine

The unit of work is `PosOrderLine.lr_consumed_qty` — *how many units of this line have already had their recipe ingredients deducted*. Every POS event is reduced to a **delta** against that counter, and every delta becomes exactly one idempotent `lr.consume.event`.

```mermaid
stateDiagram-v2
    [*] --> Fresh: line created (new)
    Fresh --> Consuming: kds_state to preparing
    Consuming --> Consuming: qty increased (delta positive)
    Consuming --> Consuming: qty decreased (delta negative, waste documented)
    Consuming --> Reversed: kds_state back to new (recall)
    Reversed --> Consuming: kds_state to preparing again (new seq)
    Consuming --> Cancelled: order state to cancel / lr_kds_event = cancel
    Consuming --> Deleted: line unlinked (waste documented first)
    Fresh --> Cancelled: cancel without prior prep (no-op)
    Cancelled --> [*]
    Reversed --> Consuming: re-prep
    Deleted --> [*]
```

The mapping from POS event to `lr.consume.event.kind`:

| POS event | `kind` | `qty_signed` | Stock effect |
|---|---|---|---|
| First prep of a line | `initial` | `+qty` | `stock.move` source → consumption virtual location |
| Qty increased after prep | `delta` | `+delta` | same as above |
| Qty decreased after prep | `delta` | `−delta` | **no move back to stock**; a `lr.waste` row is documented (decision **D6**) |
| Recall (`kds_state → new` from `preparing`/`ready`) | `reversal` | `−consumed` | compensating `stock.move` back to the source location (decision **D3**) |
| Order cancelled / `lr_kds_event == "cancel"` | `cancel_waste` | `−consumed` | no move (stock already left); waste documented with real quantities |
| Line unlinked with `lr_consumed_qty > 0` | `cancel_waste` | `−consumed` | same as above |

Constants that shape this machine:

- **R2** — consumption *only* starts when the line is prepared. A quantity edit before `preparing` deducts nothing.
- **I3** — refund lines (`order_id.is_refund`) never consume and never reverse.
- **I13** — the KDS transition never fails because of inventory: every hook is wrapped and logged.
- **D6** — a cancelled or reduced order never puts ingredients back; the loss is recorded as waste.

---

## 4. High-level functionality

### 4.1 Consumption engine — [`consumption_engine`](pos_inventory_integration/pos_inventory_integration_consumption_engine.md)

`PosOrderLine` overrides the three gateways through which a POS line changes:

- **`kds_set_state(state)`** — `→ preparing` triggers `_lr_consume_current_qty()`; `→ new` from a prepared state triggers `_lr_reverse_consumption()`.
- **`write(vals)`** — a `qty` change reconciles the delta; `lr_kds_event == "cancel"` records cancellation waste.
- **`unlink()`** — documents waste for every line that had already consumed, before deleting.
- **`create(vals_list)`** — stamps `company_id` from the parent order (without it, the multi-company record rule hides the line from later inventory retries).

`PosOrder.write()` closes the loop at order level: `state → cancel` calls `_lr_waste_cancelled()` on every line.

### 4.2 Console operations — [`console_operations`](pos_inventory_integration/pos_inventory_integration_console_operations.md)

`PosConfig` extends the admin console RPC surface (base API is documented in [`la_recaida_pos_admin_addon`](../../pos_administration_and_configuration/la_recaida_pos_admin_addon.md)) with:

| RPC method | Purpose |
|---|---|
| `lr_inventory_data` (extended) | Adds ingredient rows, low-stock recount, pending/error consume events, and the waste-reason vocabulary to the console snapshot. |
| `lr_waste_log` | Manual waste capture from the POS screen, bypassing the back-office. |
| `lr_count_open` / `lr_count_save` / `lr_count_apply` | Guided physical count against a location, then apply through native `stock.quant` adjustment. |
| `lr_inventory_86_impact` / `lr_inventory_86_cascade` | *What breaks if this ingredient runs out?* — and mark those dishes unavailable. |
| `lr_inventory_86_release_impact` / `lr_inventory_86_release` | *Which dishes can I put back on the menu?* — only those with no remaining open cause. |
| `lr_event_retry` | Re-apply a `pending` / `error` consume event from the screen. |
| `lr_inventory_save` (extended) | Records 86 *provenance* in `lr.inventory.86` while delegating the actual write to the admin base. |
| `lr_split_apply` (extended) | Rebalances `lr_consumed_qty` between an original line and its split copy. |

### 4.3 86 with provenance (cascade and release)

The most subtle part of the module. A dish can be off the menu for **several simultaneous reasons**; `lr.inventory.86` stores one row per open cause, and the `available_in_pos` flag is recomputed from the causes rather than from a single boolean.

```mermaid
flowchart TD
    M["Manager marks ingredient 86<br/>(lr_inventory_save)"] --> C1["lr.inventory.86 row<br/>kind=manual"]
    M --> IMP["lr_inventory_86_impact<br/>(read only)"]
    IMP --> D{"dependents pending?"}
    D -->|no| END1["done"]
    D -->|yes| ASK["Confirmation dialog<br/>in the POS screen"]
    ASK -->|confirm| CAS["lr_inventory_86_cascade"]
    CAS --> C2["lr.inventory.86 row<br/>kind=cascade, source=ingredient"]
    C2 --> W1["dependent.available_in_pos = False<br/>lr_86_manual = True"]

    R["Manager reactivates ingredient"] --> RIMP["lr_inventory_86_release_impact"]
    RIMP --> REL["_lr_86_releasable"]
    REL --> CHK{"any other ingredient<br/>blocked?"}
    CHK -->|yes| SKIP["stay 86"]
    CHK -->|no| CAUSES{"other open causes<br/>with a live source?"}
    CAUSES -->|yes| SKIP
    CAUSES -->|no| BACK["lr_inventory_86_release<br/>close causes, available_in_pos = True"]
```

Rules encoded in `_lr_86_is_blocked()` and `_lr_86_releasable()`:

- A dish is "blocked" by an ingredient when `lr_86_manual` is set, or when `lr_min_stock > 0 and not available_in_pos`. Plain `available_in_pos == False` is **not** considered an 86 — ingredients that are never sold in the POS have it false from creation.
- Release is **never automatic**: the screen offers it, the manager confirms.
- Removing the 86 by hand closes *all* open causes for that product — an explicit manager decision.

### 4.4 Physical counts

`lr_count_open` snapshots the location's `stock.quant` quantities into a `lr.inventory.count` sheet (plus every ingredient with a published recipe, so slow movers are never invisible). `lr_count_save` stores counted quantities and reasons. `lr_count_apply` calls `count.action_apply()`, which refuses to write when the underlying quants changed since the sheet was opened (the native `stock.inventory.conflict` wizard is surfaced as a `UserError`), and then:

1. refreshes automatic 86 when `lr_auto_86` is on, and
2. logs an `inventory_count` row in `lr.pos.operation`.

### 4.5 Event retry

Consumption never blocks the POS, so failures accumulate in `lr.consume.event` with `state in ('pending', 'error')`. `lr_inventory_data` surfaces up to 50 of them per company and `lr_event_retry` re-applies a single one, returning the resulting state. The automated counterpart is the `_cron_cron` path in `LrConsumeEvent` (`_lr_cron_retry`), documented in [`recipe_consumption_and_stock_integration`](recipe_consumption_and_stock_integration.md).

### 4.6 Split-check consumption rebalancing

`lr_split_apply` is the POS split-check RPC from [`la_recaida_pos_ops_addon`](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md). A partial split reduces `qty` on the original line and copies the line into a child order with a new `uuid`. Read naively by the consumption engine, that reduction would look like a negative delta and generate a **false waste** (defect **T10**).

The override therefore:

```mermaid
sequenceDiagram
    participant UI as POS split screen
    participant CFG as pos.config.lr_split_apply
    participant OPS as base lr_split_apply
    participant LINE as pos.order.line

    UI->>CFG: lr_split_apply(config_id, source_order_id, label, items, op_uuid)
    CFG->>LINE: before = {line_id: (qty, lr_consumed_qty)}
    CFG->>OPS: super call with lr_skip_inventory_consume = sentinel
    OPS->>LINE: move / copy lines, qty reduced, no consume hooks fire
    OPS-->>CFG: {child_id, child_uuid}
    CFG->>CFG: _lr_split_rebalance_consumption(before, items, child)
    CFG->>LINE: copy lr_consumed_qty proportionally onto the child row
    CFG->>LINE: reduce lr_consumed_qty on the source row
    CFG->>CFG: lr.pos.operation.log("inventory_split_rebalance")
    CFG-->>UI: child_id, child_uuid
```

A **total split** needs no rebalance: the line moves with its `lr_consumed_qty` intact, and the code detects it via `source_line.order_id == child`.

### 4.7 Inventory operation vocabulary

`LrPosOperation` adds three entries to `lr.pos.operation.operation_type`, each with `ondelete="cascade"` so the selection stays installable/uninstallable:

- `inventory_split_rebalance` — consumption was redistributed by a split.
- `inventory_reversal` — consumption was reversed.
- `inventory_count` — a physical count was applied.

---

## 5. Security and tamper resistance

The POS client is untrusted. This module implements three defensive patterns:

### 5.1 The private sentinel

`_LR_SKIP_CONSUME = object()` (module-level in `pos_order_line.py`) is a Python object that **cannot survive JSON-RPC serialisation**, because only basic JSON types travel in the context. A client sending `lr_skip_inventory_consume: true` gets a `bool`, so the identity check `skip is _LR_SKIP_CONSUME` is false and the hooks run normally. Only in-server calls — the split override — can skip consumption.

```mermaid
flowchart LR
    RPC["Client RPC<br/>ctx: lr_skip_inventory_consume = true"] --> CMP{"skip is _LR_SKIP_CONSUME ?"}
    SRV["Server call<br/>ctx: lr_skip_inventory_consume = object()"] --> CMP
    CMP -->|false| HOOK["consume hooks run"]
    CMP -->|true| SKIP["consumption skipped"]
```

### 5.2 Technical-field guards (INV-1)

`lr_consumed_qty` and `lr_last_consume_event_id` are listed in `_LR_TECHNICAL_FIELDS`. `create()` and `write()` raise `AccessError` when a client tries to set them, unless the recordset runs with `sudo` or with the private sentinel. Motive: a cashier must not be able to set `lr_consumed_qty = qty` to dodge the ingredient deduction, nor forge `lr_last_consume_event_id`.

Because `default_<field>` context keys, `ir.default` and `default_get` are already resolved into `vals` by the time `create()` runs, inspecting the keys of `vals` is sufficient.

### 5.3 Group and company checks

| Guard | Implemented in |
|---|---|
| `la_recaida_inventory.group_lr_recipe_manager` or `base.group_system` | `_lr_inventory_require_recipe_manager()` (recipe-manager gate for this addon's own actions) |
| Manager authority is centralised in `res.users.lr_is_pos_manager()` | inherited `_lr_admin_require_manager()` from [`la_recaida_pos_admin_addon`](../../pos_administration_and_configuration/la_recaida_pos_admin_addon.md) |
| `stock.location` must be internal and belong to the POS company | `_lr_inventory_location()`, `_lr_inventory_template()`, `_lr_inventory_count()` |
| Every record must belong to `config.company_id` | all `lr_*` console methods |
| `lr.inventory.count` `state` / `applied_at` / `applied_by_id` are reserved to `action_apply()` | `LrInventoryCount.write()` (see [`inventory_control_and_availability`](inventory_control_and_availability.md)) |

Writes to `product.template` use `sudo()` **after** the group check, because `point_of_sale.group_pos_manager` only has read access on products — the same pattern as the admin base module.

---

## 6. Data flow, end to end

```mermaid
flowchart TD
    A["Cashier fires a comanda"] --> B["la_recaida_kds<br/>kds_set_state -> preparing"]
    B --> C["PosOrderLine._lr_consume_current_qty"]
    C --> D{"config.lr_inventory_enabled ?"}
    D -->|no| Z["no-op"]
    D -->|yes| E{"line is refund,<br/>qty <= 0 or station unset ?"}
    E -->|yes| Z
    E -->|no| F["delta = qty - lr_consumed_qty"]
    F --> G{"delta sign"}
    G -->|"delta > 0"| H["_lr_published_version_for(product, company)"]
    H --> I["lr.consume.event._lr_register<br/>kind = initial or delta"]
    I --> J["event._lr_apply()"]
    J --> K["stock.move source -> consumption location"]
    K --> L["line.lr_consumed_qty += delta<br/>lr_last_consume_event_id = event"]
    L --> M["_lr_refresh_86 -> config._lr_recompute_86"]
    G -->|"delta < 0"| N["reuse last snapshot"]
    N --> O["event._lr_register delta negative"]
    O --> P["lr.waste reason=prep<br/>no stock move back"]
    J --> Q{"error?"}
    Q -->|yes| R["event.state = error, attempts + 1<br/>visible in console, lr_event_retry"]
    Q -->|no| M
```

---

## 7. Failure model

| Failure | Handling |
|---|---|
| Consumption raises while the KDS transitions | Caught and logged in `kds_set_state`; the KDS transition still succeeds (**I13**). |
| `stock.move` creation fails | The event is saved with `state = "error"`, `attempts + 1`, `last_error` truncated to 2000 chars; retried by cron or the console. |
| Concurrent tablets register the same event | Unique constraint `(line_uuid, kind, seq)` plus a `savepoint` — the existing event is reused instead of double-consuming. |
| Two requests apply the same event | `try_lock_for_update()` serialises them; the loser sees `applied` and skips. |
| No published recipe for the product | No event is created; nothing is deducted. |
| Missing source or consumption location | Logged warning, nothing deducted, no exception. |
| Stale physical count | `action_apply()` raises `UserError` before writing; the manager must recount. |
| Split produces no moved lines | The child order is unlinked and a `UserError` is raised. |

---

## 8. Operational notes

- The addon registers `data/ir_cron_data.xml`, which drives the automated retry of pending consume events and the `lr_auto_86` recomputation; the deployment of these cron workers is described in [`runtime_deployment_configuration`](../../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md).
- `lr.pos.operation` rows written by this module feed the audit panels documented in [`pos_audit_operational_capture`](../../audit_compliance_and_quality_assurance/la_recaida_audit_addon/pos_audit_operational_capture.md); the audit-log rules that cover `lr.consume.event`, `lr.waste` and `lr.inventory.count` are documented in [`inventory_audit_rule_configuration`](inventory_audit_rule_configuration.md).
- Pilot/bootstrap scripts that seed recipes, ingredients and stock for this module live in [`operational_scripts_recaida_bootstrap_and_backfill`](../../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_recaida_bootstrap_and_backfill.md).
