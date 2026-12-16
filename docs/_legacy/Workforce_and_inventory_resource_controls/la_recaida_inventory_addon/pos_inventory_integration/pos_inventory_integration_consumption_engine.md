# POS Inventory Consumption Engine

The **consumption engine** is the part of the `la_recaida_inventory` addon that turns
*what the restaurant actually cooks and serves* into *stock movements*. It listens to the
lifecycle of a `pos.order.line` (sent to the KDS, moved to `preparing`, edited in
quantity, recalled, cancelled, split), asks the published recipe for the ingredient
breakdown, and emits an idempotent `lr.consume.event` that the event layer applies as
native `stock.move` records or as `lr.waste` documentation rows.

Two files hold the entire engine:

| File | Component | Responsibility |
| --- | --- | --- |
| `extra-addons/la_recaida_inventory/models/pos_order_line.py` | `PosOrderLine` | Consumption, reversal and cancellation-waste logic, KDS/POS hooks, write-path guard |
| `extra-addons/la_recaida_inventory/models/pos_order.py` | `PosOrder` | Order-level cancellation hook (`state == "cancel"`) |

It sits inside [POS inventory integration](../pos_inventory_integration.md), which also owns
the [console API](pos_inventory_integration_console_api.md) (`pos.config` RPC surface for
the inventory screen, 86 cascade and event retry).

---

## 1. Purpose and core rules

The engine implements a small, explicit set of business rules (the invariant codes used
throughout the code base are kept here as they appear in comments):

| Code | Rule |
| --- | --- |
| **R2** | Consumption is born at preparation, not at the sale: a line only discounts ingredients when it reaches the KDS. |
| **D3** | A *recall* (line back to `new`) returns ingredients through compensating moves, never by deleting history. |
| **D5** | The source location is resolved per station (bar / kitchen) and falls back to the POS picking type origin. |
| **D6** | A negative delta (quantity reduced after cooking) does **not** return stock: it records proportionate waste. |
| **D6** | A cancelled ticket likewise does not restock: the already-prepared food becomes documented waste. |
| **I3** | Refund lines never consume and never restock. |
| **I13** | Inventory failures must never block the KDS transition or the charge. |
| **INV-1** | Technical consumption fields cannot be injected from RPC. |
| **INV-2** | Only the server can bypass consumption, via a private sentinel object. |
| **INV-6** | Retrying events requires write access. |
| **T10** | A partial split must rebalance the consumed quantity so no phantom waste appears. |

Design consequences that follow from these rules:

* **Idempotence** — every state transition maps to an `(line_uuid, kind, seq)` event; a
  repeated or concurrent transition reuses the existing event instead of double-counting.
* **Never raise** — every hook wraps per-line work in `try/except` and logs through
  `_logger.exception`; the KDS, POS sync and unlink paths keep working with an `error`
  event waiting to be retried.
* **Snapshot, not live recipe** — ingredients are frozen in `recipe_snapshot` when the
  event is created, so editing a recipe never rewrites history.

---

## 2. Architecture

```mermaid
flowchart TD
    subgraph POS["POS / KDS triggers"]
        W["PosOrderLine.write<br/>qty or lr_kds_event"]
        C["PosOrderLine.create<br/>company_id fix"]
        KS["PosOrderLine.kds_set_state<br/>preparing / new"]
        U["PosOrderLine.unlink"]
        OW["PosOrder.write<br/>state == cancel"]
    end

    subgraph ENGINE["Consumption engine"]
        CUR["_lr_consume_current_qty_one"]
        REV["_lr_reverse_consumption_one"]
        WASTE["_lr_waste_cancelled_one"]
        LOC["_lr_source_location<br/>_lr_consumption_location"]
        VER["_lr_published_version"]
    end

    subgraph DATA["Inventory addon models"]
        EV["lr.consume.event<br/>_lr_register / _lr_apply"]
        RC["lr.recipe / lr.recipe.version"]
        SM["stock.move"]
        WS["lr.waste"]
        E86["lr.inventory.86<br/>cascade 86"]
    end

    CFG["pos.config<br/>lr_inventory_enabled, locations"]

    W --> CUR
    W --> WASTE
    KS --> CUR
    KS --> REV
    U --> WASTE
    OW --> WASTE

    CUR --> LOC
    CUR --> VER
    REV --> LOC
    WASTE --> EV

    CUR --> EV
    REV --> EV
    EV --> SM
    EV --> WS
    EV --> E86
    VER --> RC
    LOC --> CFG
```

### Key fields on `pos.order.line`

| Field | Meaning |
| --- | --- |
| `lr_consumed_qty` | Units of this line whose ingredients are already discounted. The single source of truth for "how much is cooked". |
| `lr_consume_event_ids` | All `lr.consume.event` rows linked to the line. |
| `lr_last_consume_event_id` | Last applied event, used as template (version, snapshot, locations) for negative deltas. |

Both `lr_consumed_qty` and `lr_last_consume_event_id` are declared in
`_LR_TECHNICAL_FIELDS` and are writable only by `sudo()` or by an internal call carrying
the private sentinel (see §6).

### Configuration dependency

The engine is inert unless `pos.config.lr_inventory_enabled` is `True`
(`_lr_consume_config()` returns an empty recordset otherwise). Location resolution
(`_lr_source_location`) reads, in order:

1. `config.lr_bar_location_id` when `line.kds_station == "bar"`,
2. `config.lr_kitchen_location_id` when `line.kds_station == "kitchen"`,
3. `config.picking_type_id.default_location_src_id` as fallback.

The consumption sink is the virtual location
`la_recaida_inventory.stock_location_consumption`.

---

## 3. Data flow: one line from order to stock

```mermaid
sequenceDiagram
    participant POS as POS / KDS
    participant LINE as pos.order.line
    participant ENG as Consumption engine
    participant RCP as lr.recipe.version
    participant EVT as lr.consume.event
    participant INV as stock.move / lr.waste

    POS->>LINE: kds_set_state("preparing")
    LINE->>ENG: _lr_consume_current_qty()
    ENG->>RCP: _lr_published_version_for(product, company)
    RCP-->>ENG: published version (or empty)
    ENG->>EVT: _lr_register(kind=initial, qty_signed=+qty)
    EVT->>INV: _lr_apply() -> moves source -> consumption
    EVT-->>LINE: lr_consumed_qty += qty

    POS->>LINE: write(qty: 3 -> 2)
    LINE->>ENG: _lr_consume_current_qty()
    ENG->>EVT: _lr_register(kind=delta, qty_signed=-1)
    EVT->>INV: waste row (reason prep), no move

    POS->>LINE: kds_set_state("new") (recall)
    LINE->>ENG: _lr_reverse_consumption()
    ENG->>EVT: _lr_register(kind=reversal, absolute snapshot)
    EVT->>INV: compensating moves consumption -> origin
    EVT-->>LINE: lr_consumed_qty = 0, prior events -> reverted
```

---

## 4. Component reference

### 4.1 `PosOrderLine`

#### Guards and creation

* `create` — rejects RPC attempts to set `lr_consumed_qty` /
  `lr_last_consume_event_id` (INV-1). Because defaults from `default_<field>`, `ir.default`
  and `default_get` are already resolved into `vals` at this point, checking the present
  keys is sufficient. It then back-fills `company_id` from the parent order: the related
  stored field is not always written when a line is created nested inside the order, and
  without it the multi-company record rule hides the line from a later inventory retry.
* `write` — computes `previous_qty`, applies the guard, calls `super()`, then re-evaluates
  consumption when `qty` changed and registers a cancellation waste when
  `lr_kds_event == "cancel"`.
* `unlink` — before deleting, lines that already consumed register their cancellation waste
  so stock history stays consistent; the `_LR_SKIP_CONSUME` sentinel short-circuits this.

#### Private helpers

| Helper | Uses |
| --- | --- |
| `_lr_consume_config()` | `lr_inventory_enabled` gate |
| `_lr_source_location(config)` | D5 station → location mapping with picking-type fallback |
| `_lr_consumption_location()` | Virtual consumption location by xmlid |
| `_lr_published_version()` | Published `lr.recipe.version` for the line product and company |
| `_lr_applied_events()` | Applied `initial`/`delta` events with positive `qty_signed` — the reference set for reversals and wastes |
| `_lr_consume_current_qty()`, `_lr_reverse_consumption()`, `_lr_waste_cancelled()` | Public batch entry points, one `try/except` per line |

#### `_lr_consume_current_qty_one(reason)` — the delta algorithm

```mermaid
flowchart TD
    A["line._lr_consume_current_qty_one"] --> B{"config enabled<br/>and kds_station?"}
    B -- no --> Z["return"]
    B -- yes --> C{"is_refund or qty <= 0?"}
    C -- yes --> Z
    C -- no --> D{"kds_state in preparing/ready/done<br/>or lr_consumed_qty > 0?"}
    D -- no --> Z
    D -- yes --> E["delta = qty - lr_consumed_qty"]
    E --> F{"uom.is_zero(delta)?"}
    F -- yes --> Z
    F -- no --> G{"delta > 0?"}
    G -- yes --> H["published recipe version,<br/>source and dest locations"]
    H --> I{"version and locations present?"}
    I -- no --> Z
    I -- yes --> J["kind = initial if nothing consumed else delta<br/>_lr_register then _lr_apply"]
    G -- no --> K["reuse last applied event's version,<br/>snapshot and locations"]
    K --> L["_lr_register(kind=delta, qty_signed<0)<br/>then _lr_apply -> waste row"]
```

Note the last branch: the negative delta carries the **same snapshot** as the last applied
event, so the waste equals what was truly consumed, not what today's recipe says.

#### `_lr_reverse_consumption_one()` — recall (D3)

1. Aggregates the ingredient quantities actually applied, reading each applied event's
   `recipe_snapshot` and multiplying by its `qty_signed`, keyed by
   `(ingredient, stock uom, source location)`. Entries flagged `absolute` are skipped here
   because they express quantities directly, not per-sold-unit coefficients.
2. Builds an **absolute** snapshot with `lr.consume.event._lr_snapshot_absolute(pairs)`.
3. Registers a `reversal` event with `qty_signed = -consumed`, source = consumption
   location, destination = the line's origin (per pair).
4. If there is nothing to compensate, it only resets the counter with `sudo().write`.

Applying the reversal sets `lr_consumed_qty` back to `0.0` and flips the prior
`initial`/`delta` events to `reverted`, freeing the `(line_uuid, kind, seq)` key for a
later re-preparation.

#### `_lr_waste_cancelled_one()` — cancellation after preparation

1. No-op when `lr_consumed_qty <= 0`.
2. Idempotence guard: skips if a `cancel_waste` event already exists for the `line_uuid`.
3. Rebuilds the real quantities from the applied events (same aggregation as the reversal).
4. Registers a `cancel_waste` event whose snapshot is absolute and whose locations are
   inherited from the first applied event.

Applying it produces **waste rows only** (`reason = cancel_after_prep`, `source = consume`)
and deliberately keeps `lr_consumed_qty` untouched: the stock already left, the waste
merely documents it, and the line can no longer be consumed again.

#### Lifecycle hooks

```mermaid
flowchart LR
    subgraph KDS["kds_set_state(state)"]
        P["state == preparing<br/>previous != preparing"] --> CP["_lr_consume_current_qty()"]
        N["state == new<br/>previous in preparing/ready"] --> RC["_lr_reverse_consumption()"]
    end
    subgraph WR["PosOrderLine.write(vals)"]
        Q["qty changed"] --> CP
        K2["lr_kds_event == cancel"] --> WC["_lr_waste_cancelled()"]
    end
    subgraph DEL["unlink()"]
        D1["line.lr_consumed_qty > 0"] --> WC
    end
    subgraph ORD["pos.order.write(state=cancel)"]
        S["self.lines"] --> WC
    end
```

`kds_set_state` captures the previous states in a dict **before** delegating to
`super().kds_set_state`, so the engine reacts to real transitions only, and wraps each
line in `try/except` (I13) so an inventory problem never blocks the KDS.

### 4.2 `PosOrder`

`PosOrder.write` is a three-line hook: when `vals["state"] == "cancel"`, it calls
`self.lines._lr_waste_cancelled()`. The cancellation waste is idempotent, so cancelling the
same order twice (or cancelling after the line-level `lr_kds_event == "cancel"` already
fired) does not duplicate rows.

---

## 5. Event kinds, states and their stock effect

The engine only creates events; `lr.consume.event` interprets them. The mapping is worth
keeping in mind when debugging, because the *kind* fully determines the accounting:

| Event `kind` | `qty_signed` | Snapshot | Stock effect | Line effect |
| --- | --- | --- | --- | --- |
| `initial` | `> 0` | relative (recipe version) | `stock.move` origin → consumption | `lr_consumed_qty += qty` |
| `delta` (positive) | `> 0` | relative | `stock.move` origin → consumption | `lr_consumed_qty += qty` |
| `delta` (negative) | `< 0` | relative, reused from last applied | `lr.waste` (`reason=prep`), **no move** (D6) | `lr_consumed_qty` decreases |
| `reversal` | `-consumed` | absolute | compensating `stock.move` consumption → per-pair origin | `lr_consumed_qty = 0`, prior events `reverted` |
| `cancel_waste` | `-consumed` | absolute | `lr.waste` (`reason=cancel_after_prep`), no move | unchanged |

States flow `pending → applied`, with `error` when the apply step raises and `reverted`
after a reversal. See [inventory consumption and 86 tracking](../inventory_consumption_and_86_tracking.md)
for the full state machine, the uniqueness constraint on `(line_uuid, kind, seq)`, the
`_lr_apply()` locking, and the cron retries (`_lr_cron_retry`, `_lr_cron_archive`).

After a positive consumption the event also refreshes automatic 86 through
`_lr_refresh_86()` → `pos.config._lr_recompute_86`, which is why an ingredient falling
below its minimum can knock dependent dishes out of the menu. The cascade and release logic
lives in [POS inventory integration console API](pos_inventory_integration_console_api.md)
and [inventory consumption and 86 tracking](../inventory_consumption_and_86_tracking.md).

---

## 6. Write-path security

The engine runs inside `pos.order.line`, a model the POS client can write. Three
mechanisms keep recipe consumption out of reach of a cashier or a crafted RPC:

```mermaid
flowchart TD
    IN["RPC write/create of a pos.order.line"] --> T{"technical field in vals?"}
    T -- no --> OK["normal flow"]
    T -- yes --> S{"env.su or sentinel is _LR_SKIP_CONSUME?"}
    S -- yes --> OK
    S -- no --> ERR["AccessError"]
    IN2["context lr_skip_inventory_consume"] --> ID{"identity check<br/>is _LR_SKIP_CONSUME"}
    ID -- false, bool from JSON --> RUN["hooks still run"]
    ID -- true, internal call --> SKIP["hooks skipped"]
```

* **`_LR_SKIP_CONSUME = object()`** — a module-private sentinel. Only basic JSON types
  travel over JSON-RPC, so a client sending `lr_skip_inventory_consume: true` passes a
  `bool`, never the sentinel; the identity test makes the bypass unreachable from outside
  the server. Internal callers (notably `pos.config.lr_split_apply`) use it to move
  quantities without triggering consumption.
* **`_LR_TECHNICAL_FIELDS`** — `lr_consumed_qty` and `lr_last_consume_event_id` are
  rejected in both `create` and `write` unless `env.su` or the sentinel is present,
  preventing a client from setting `lr_consumed_qty = qty` to cancel the discount (INV-1).
* **Never-block guarantee** — every hook body is wrapped in `try/except` with
  `_logger.exception`, so the POS, KDS and unlink paths cannot fail because of inventory
  (I13).

---

## 7. Failure handling and recovery

| Situation | Behaviour | Recovery |
| --- | --- | --- |
| Missing published recipe, or missing source/destination location | Logged and skipped; line simply does not consume | Publish the recipe, fix the locations |
| Exception while registering or applying | Per-line `try/except`, traceback logged | Event stays `pending`/`error` |
| Exception inside `_lr_apply()` | Event marked `error` with `attempts` and `last_error` | `lr.consume.event.action_retry`, `_lr_cron_retry`, or the inventory console button `pos.config.lr_event_retry` |
| Concurrent transitions (two tablets) | Unique constraint on `(line_uuid, kind, seq)`; the loser re-reads the existing event | Automatic |
| Split of the check | `pos.config._lr_split_rebalance_consumption` redistributes `lr_consumed_qty` between original and child line under the skip sentinel (T10) | Automatic, logged as `inventory_split_rebalance` |
| Order/line cancelled | `cancel_waste` row, idempotent per `line_uuid` | Re-run is safe |

Retry and archival mechanics belong to `lr.consume.event`; the console entry point is
documented in [POS inventory integration console API](pos_inventory_integration_console_api.md).

---

## 8. Interactions with the rest of the system

| Component | Relationship |
| --- | --- |
| `lr.recipe` / `lr.recipe.version` / `lr.recipe.line` | Source of the ingredient breakdown; only **published** versions consume. `_lr_stock_qty()` pre-applies the recipe unit conversion and the preparation waste percentage. See [inventory recipes, catalog and units](../inventory_recipes_catalog_and_units.md). |
| `lr.consume.event` | Persists and applies each transition; owns snapshots, idempotence, locking, stock moves and waste rows. See [inventory consumption and 86 tracking](../inventory_consumption_and_86_tracking.md). |
| `lr.waste` | Stores documentation waste for negative deltas and cancellations (`source = consume`). Manual waste uses a different path. See [inventory counting, waste and stock adjustments](../inventory_counting_waste_and_stock_adjustments.md). |
| `stock.move` | One native move per ingredient and event, tagged with `lr_consume_event_id`. |
| `pos.config` | Feature flag, per-station locations, 86 cascade trigger. See [POS inventory integration console API](pos_inventory_integration_console_api.md). |
| `lr.pos.operation` | Audit trail for split rebalancing (`inventory_split_rebalance`) and other inventory operations. |
| `la_recaida_kds` | Provides `kds_state`, `kds_station` and `kds_set_state`, the trigger for consumption and reversal. See [KDS addon board and state](../../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon/la_recaida_kds_addon_board_and_state.md). |
| `la_recaida_pos_ops` | Provides the split flow that the engine must rebalance, and the refund flag (`is_refund`) it ignores. See [split check](../../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_split_check.md). |
| `la_recaida_pos_admin` | Renders the inventory screen that lists pending events and ingredients. See [POS admin frontend screens](../../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_frontend_screens/pos_admin_frontend_screens_inventory.md). |

QA for this flow is driven by the Playwright suite in `qa/package.json`
(`npm run test:inventario` → `specs/inventario.spec.mjs`), which also covers the
write-guard expectations and the refund/no-restock rule.

---

## 9. Extending the engine

When adding a new trigger, follow the existing shape:

1. Decide whether it produces a **quantity delta** (use `_lr_consume_current_qty`), an
   **absolute compensation** (build pairs and call `_lr_register(kind="reversal")`) or
   **documentation only** (`_lr_register(kind="cancel_waste")`).
2. Never write `lr_consumed_qty` directly from a client-reachable path; if an internal
   rebalance is needed, pass `lr_skip_inventory_consume=_LR_SKIP_CONSUME` in the context
   and write through `sudo()`.
3. Wrap the per-line loop in `try/except` + `_logger.exception` so the surrounding
   business flow is never blocked.
4. Rely on the `(line_uuid, kind, seq)` uniqueness for idempotence instead of adding ad-hoc
   existence checks, and use `line_uuid` (not `line_id`) as the identity so the record
   survives check splitting.
5. Keep the recipe breakdown in the event's snapshot; never re-read the live recipe when
   computing a reversal or a waste.
