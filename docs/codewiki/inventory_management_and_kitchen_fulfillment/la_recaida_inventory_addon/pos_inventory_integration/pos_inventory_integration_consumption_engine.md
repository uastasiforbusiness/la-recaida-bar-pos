# POS Inventory Consumption Engine

## Purpose

The **consumption engine** is the runtime heart of the `la_recaida_inventory` addon: it translates
Point of Sale order lines into actual ingredient stock consumption, and back again when a ticket is
reversed or cancelled.

It lives in two model extensions:

| File | Model | Role |
|------|-------|------|
| `extra-addons/la_recaida_inventory/models/pos_order_line.py` | `pos.order.line` | Consumes, reverses, and documents waste for one sold unit line |
| `extra-addons/la_recaida_inventory/models/pos_order.py` | `pos.order` | Triggers cancellation waste when the ticket moves to `cancel` |

Two design principles drive every method in this module:

1. **Never block the floor.** Every public entry point catches and logs exceptions
   (`_logger.exception`) instead of propagating them. A stock problem must not stop the KDS
   transition, the ticket write, or the payment.
2. **Idempotency by event identity.** Consumption is expressed as `lr.consume.event` rows keyed by
   `(line_uuid, kind, seq)`. Replaying the same transition reuses the existing event instead of
   double-counting (see [recipe consumption and stock integration](../recipe_consumption_and_stock_integration.md)).

---

## Architectural Context

```mermaid
flowchart TB
    subgraph POS["Point of Sale runtime"]
        LINE["pos.order.line<br/>(this module)"]
        ORDER["pos.order<br/>(this module)"]
    end

    subgraph KDS["la_recaida_kds"]
        KDSLINE["pos.order.line.kds_set_state<br/>kds_state / kds_station"]
        KDSCTRL["KdsController<br/>station UI"]
    end

    subgraph INV["la_recaida_inventory (siblings)"]
        CFG["pos.config<br/>lr_inventory_enabled<br/>lr_bar_location_id / lr_kitchen_location_id"]
        EVT["lr.consume.event<br/>_lr_register / _lr_apply"]
        RECIPE["lr.recipe.version<br/>published recipe"]
        WASTE["lr.waste"]
        MOVE["stock.move<br/>lr_consume_event_id"]
        CAUSE86["lr.inventory.86<br/>cascade 86"]
    end

    subgraph OPS["la_recaida_pos_ops / pos_admin"]
        SPLIT["pos.config.lr_split_apply"]
        CONSOLE["POS inventory console<br/>lr_event_retry"]
    end

    KDSCTRL --> KDSLINE
    KDSLINE --> LINE
    ORDER --> LINE
    SPLIT --> CFG
    CFG --> LINE
    CONSOLE --> EVT
    LINE --> RECIPE
    LINE --> EVT
    EVT --> MOVE
    EVT --> WASTE
    EVT --> CAUSE86
```

Related pages:

- Parent module: [POS inventory integration](../pos_inventory_integration.md)
- Console/backoffice side: [console operations](pos_inventory_integration_console_operations.md)
- Event, recipe, and stock model internals: [recipe consumption and stock integration](../recipe_consumption_and_stock_integration.md)
- Waste, counts, and 86 causes: [inventory control and availability](../inventory_control_and_availability.md)
- KDS state machine that drives the hooks: [la_recaida_kds addon](../../la_recaida_kds_addon.md)

---

## Consumption Data Model

```mermaid
erDiagram
    POS_ORDER ||--o{ POS_ORDER_LINE : "lines"
    POS_ORDER_LINE ||--o{ LR_CONSUME_EVENT : "lr_consume_event_ids"
    POS_ORDER_LINE }o--|| LR_CONSUME_EVENT : "lr_last_consume_event_id"
    LR_CONSUME_EVENT ||--o{ STOCK_MOVE : "move_ids"
    LR_CONSUME_EVENT ||--o{ LR_WASTE : "waste_ids"
    LR_RECIPE ||--o{ LR_RECIPE_VERSION : "version_ids"
    LR_RECIPE_VERSION ||--o{ LR_RECIPE_LINE : "line_ids"
    LR_RECIPE_VERSION ||--o{ LR_CONSUME_EVENT : "recipe_version_id"
```

Fields added to `pos.order.line` by this module:

| Field | Type | Meaning |
|-------|------|---------|
| `lr_consumed_qty` | `Float` (`Product Unit`, `copy=False`) | Units of this line whose ingredients have already been deducted |
| `lr_consume_event_ids` | `One2many` → `lr.consume.event` | Full audit trail of consumption events |
| `lr_last_consume_event_id` | `Many2one` → `lr.consume.event` | Last applied event; the reference recipe snapshot for negative deltas |

The **delta invariant** is the core of the engine:

```
delta = line.qty - line.lr_consumed_qty
```

`delta > 0` → deduct ingredients. `delta < 0` → document proportional waste (never restock).
`delta == 0` → no-op. Comparisons go through `uom.is_zero(...)`, so float noise cannot trigger
spurious events.

---

## Where Consumption Is Triggered

```mermaid
flowchart LR
    A["kds_set_state('preparing')"] --> C["_lr_consume_current_qty()"]
    B["write(qty=...)"] --> C
    D["kds_set_state('new') from preparing/ready"] --> E["_lr_reverse_consumption()"]
    F["write(lr_kds_event='cancel')"] --> G["_lr_waste_cancelled()"]
    H["pos.order.write(state='cancel')"] --> G
    I["unlink()"] --> G
```

| Trigger | Entry point | Result |
|---------|-------------|--------|
| Kitchen/bar marks the line `preparing` | `PosOrderLine.kds_set_state` | Pre-deduct ingredients (`_lr_consume_current_qty`) |
| A quantity edit (`qty`) after consumption started | `PosOrderLine.write` | Recompute delta: extra deduction or waste |
| Recall: `preparing`/`ready` → `new` | `PosOrderLine.kds_set_state` | Compensating moves (`_lr_reverse_consumption`) |
| Comanda cancelled from the KDS | `PosOrderLine.write` with `lr_kds_event='cancel'` | Waste document (`_lr_waste_cancelled`) |
| Whole ticket cancelled | `PosOrder.write(state='cancel')` | Waste document for every consumed line |
| Line deleted while consumed | `PosOrderLine.unlink` | Waste document before the record disappears |

### Guard conditions

`_lr_consume_current_qty_one` refuses to act unless *all* of these hold:

1. The POS is configured with `lr_inventory_enabled` (`_lr_consume_config`).
2. The line has a `kds_station` (bar or kitchen) — lines that never go to a station are not
   material commands and are not consumed.
3. It is not a refund (`order_id.is_refund`) and `qty > 0`. Refund lines never restock
   ingredients.
4. Either `kds_state` is one of `preparing` / `ready` / `done`, **or** the line already has
   `lr_consumed_qty > 0`. A quantity edit *before* preparation deducts nothing; after preparation the
   same edit is a real delta.

---

## Consumption Flow (`delta > 0`)

```mermaid
sequenceDiagram
    participant KDS as KDS station
    participant L as pos.order.line
    participant R as lr.recipe.version
    participant C as pos.config
    participant E as lr.consume.event
    participant S as stock.move

    KDS->>L: kds_set_state('preparing')
    L->>L: _lr_consume_current_qty_one('prep')
    L->>C: _lr_consume_config()
    L->>L: _lr_source_location(config)
    L->>R: _lr_published_version()
    R-->>L: published version (or empty)
    L->>E: _lr_register(line, kind, delta, version, source, dest)
    E-->>L: event (new or reused by line_uuid/kind/seq)
    L->>E: event._lr_apply()
    E->>S: _lr_build_stock_moves() -> create + _action_done()
    E->>L: sudo write lr_consumed_qty, lr_last_consume_event_id
    E->>E: _lr_refresh_86()
    L-->>KDS: True (errors only logged)
```

**Source/destination resolution** (`_lr_source_location`):

```mermaid
flowchart TD
    S["_lr_source_location(config)"] --> Q{"kds_station?"}
    Q -->|bar| BAR["config.lr_bar_location_id"]
    Q -->|kitchen| KIT["config.lr_kitchen_location_id"]
    Q -->|none| EMPTY["empty location"]
    BAR --> FALLBACK["fallback: picking_type_id.default_location_src_id"]
    KIT --> FALLBACK
    EMPTY --> FALLBACK
    FALLBACK --> DEST["destination: ref la_recaida_inventory.stock_location_consumption"]
```

If either location is missing, the line logs a warning and consumption is silently abandoned for
that line — the POS keeps working.

**Event `kind`** is `initial` when `lr_consumed_qty` is still zero and `delta` otherwise.

---

## Negative Delta: Waste Instead of Restock (decision D6)

When `line.qty` shrinks after preparation, the engine must not "give ingredients back" — they were
physically used or plated. Instead it registers a `delta` event with a **negative** `qty_signed`
using the **last applied event's frozen recipe snapshot**, and `LrConsumeEvent` converts it into
`lr.waste` rows with reason `prep`:

```mermaid
flowchart LR
    N["delta < 0"] --> LAST["lr_last_consume_event_id"]
    LAST --> MISS{"exists and applied?"}
    MISS -->|no| SEARCH["latest applied initial/delta event"]
    MISS -->|yes| REG
    SEARCH --> REG["events._lr_register(kind='delta', version=last.recipe_version_id, snapshot=last.recipe_snapshot, locations=last...)"]
    REG --> APPLY["event._lr_apply()"]
    APPLY --> WASTE["lr.waste reason='prep', source='consume'<br/>no stock.move (stock already left)"]
```

Crucially, the waste is computed from the **snapshot taken at consumption time**, not from the
current recipe. Editing a recipe afterwards never retroactively changes the waste of an already
prepared line.

---

## Reversal / Recall (decision D3)

`_lr_reverse_consumption` runs when a line returns to `kds_state = 'new'` from `preparing` or
`ready`.

```mermaid
flowchart TD
    A["_lr_reverse_consumption_one()"] --> B["_lr_applied_events()<br/>state='applied' and kind in initial/delta<br/>and qty_signed > 0"]
    B --> C{"accumulate snapshot rows<br/>key = (ingredient, uom, location)"}
    C --> D{"pairs empty?"}
    D -->|yes| Z["sudo write lr_consumed_qty = 0.0"]
    D -->|no| E["_lr_snapshot_absolute(pairs)"]
    E --> F["_lr_register(kind='reversal', qty_signed=-consumed,<br/>source=consumption location, dest_by_pair=True)"]
    F --> G["event._lr_apply()"]
    G --> H["stock.move: dest per original location<br/>line.lr_consumed_qty = 0"]
    H --> I["_lr_mark_reverted()<br/>previous initial/delta events -> state='reverted'"]
```

Key details:

- Ingredient quantities are **summed per `(ingredient, uom, location)`** across every applied event,
  so a line that was consumed in several deltas reverses in one compensating batch.
- Absolute snapshots (`{"absolute": True, ...}`) are skipped when summing because they represent
  quantities already expressed as totals.
- Reversal creates a `reversal` event whose destinations are resolved **per pair**, restoring each
  ingredient to the location it originally left.
- The originating `initial`/`delta` events move to `state = 'reverted'`, so `_lr_applied_events()`
  stops counting them. This is why `seq` is computed over *all* historical events (archived
  included) — re-preparing the line produces a new sequence number that does not collide with the
  `UNIQUE (line_uuid, kind, seq)` constraint.

---

## Cancellation Waste (`cancel_waste`)

A cancelled comanda does **not** restock ingredients (decision **D6**): whatever was prepared is a
loss.

```mermaid
flowchart TD
    A["_lr_waste_cancelled_one()"] --> B{"lr_consumed_qty <= 0?"}
    B -->|yes| STOP["return"]
    B -->|no| C{"cancel_waste event already exists<br/>for this line_uuid?"}
    C -->|yes| STOP
    C -->|no| D["sum snapshot rows from applied events"]
    D --> E{"pairs empty?"}
    E -->|yes| STOP
    E -->|no| F["_lr_register(kind='cancel_waste', qty_signed=-lr_consumed_qty,<br/>snapshot=_lr_snapshot_absolute(pairs),<br/>locations copied from the first applied event)"]
    F --> G["event._lr_apply()<br/>-> lr.waste reason='cancel_after_prep'"]
```

Idempotency is enforced by searching `lr.consume.event` for `(line_uuid, kind='cancel_waste')`
before creating a new event, which matters because three separate paths can fire for the same
cancellation (line write, order write, line unlink).

After a `cancel_waste`, `lr_consumed_qty` is intentionally **left as is** — the stock really left the
building and the waste row documents it. The line can no longer be consumed again.

---

## Ticket-Level Cancellation Hook

`pos.order.write` is intentionally tiny and delegates everything to the lines:

```python
def write(self, vals):
    result = super().write(vals)
    if vals.get("state") == "cancel":
        self.lines._lr_waste_cancelled()
    return result
```

Because `_lr_waste_cancelled` is idempotent, repeated state writes or repeated line triggers are
harmless.

---

## Security Hardening (INV-1)

The consumption counters are **server-only** fields. A cashier must not be able to set
`lr_consumed_qty = qty` to skip the ingredient deduction, nor rewrite the audit pointer.

```mermaid
flowchart TD
    A["create(vals_list)"] --> B{"any key in _LR_TECHNICAL_FIELDS?"}
    B -->|no| OK["super().create()"]
    B -->|yes| C{"env.su?"}
    C -->|yes| OK
    C -->|no| ERR["AccessError"]

    D["write(vals)"] --> E{"any key in _LR_TECHNICAL_FIELDS?"}
    E -->|no| W2["continue"]
    E -->|yes| F{"env.su or<br/>context lr_skip_inventory_consume is _LR_SKIP_CONSUME?"}
    F -->|yes| W2
    F -->|no| ERR
```

Technical fields (`_LR_TECHNICAL_FIELDS`): `lr_consumed_qty`, `lr_last_consume_event_id`.

### The private sentinel

```python
_LR_SKIP_CONSUME = object()
```

`lr_skip_inventory_consume` in the context bypasses re-entrant consumption (used by the split
rebalance). The check is **identity based** (`is _LR_SKIP_CONSUME`), not truthiness based:

- Server-side callers pass the object itself.
- JSON-RPC only transports JSON primitives, so a client sending
  `lr_skip_inventory_consume: true` yields a `bool`, which is never identical to the sentinel.
- `env.su` is accepted as a second, equivalent proof of server origin.

This is the same pattern used by `la_recaida_kds` for its internal KDS context keys, and by
recipe version publishing for its transition token — see
[la_recaida_kds addon](../../la_recaida_kds_addon.md) and
[recipe consumption and stock integration](../recipe_consumption_and_stock_integration.md).

### `company_id` back-fill

`create` explicitly copies `company_id` from the parent order when the line is created nested inside
`pos.order.create`. `company_id` is a stored related field that is not always populated at that
moment; without it the multi-company record rule hides the line and a later inventory retry cannot
re-read it.

---

## Interaction with Split Check (T10)

Splitting a ticket shrinks the original line's `qty` and creates a copy with a new `uuid`. Naively
this looks like a negative delta and would produce a **false waste**. The engine therefore bypasses
consumption during the split and rebalances afterwards, in
[console operations](pos_inventory_integration_console_operations.md)
(`pos.config.lr_split_apply` / `_lr_split_rebalance_consumption`):

```mermaid
sequenceDiagram
    participant C as pos.config
    participant S as split service (la_recaida_pos_ops)
    participant L as pos.order.line

    C->>C: snapshot {line_id: (qty, lr_consumed_qty)}
    C->>S: super().lr_split_apply(...) with lr_skip_inventory_consume=sentinel
    S-->>C: child order
    C->>L: write lr_consumed_qty on the child copy (sentinel context)
    C->>L: write remaining lr_consumed_qty on the source line (sentinel context)
    C->>C: log lr.pos.operation 'inventory_split_rebalance'
```

Because `lr_consume_event_id` and the events themselves carry `line_uuid`, the audit trail survives
account splitting even though record ids change.

---

## Failure Handling and Recovery

The engine is **fail-soft by construction**:

| Layer | Behaviour on error |
|-------|--------------------|
| `_lr_consume_current_qty` / `_lr_reverse_consumption` / `_lr_waste_cancelled` | Loop per line, `try/except` + `_logger.exception`, return `True` |
| `kds_set_state` | Transition always returns the super result; errors are logged (rule I13) |
| `write` / `unlink` | Same per-line guard; `super()` result always returned |
| `LrConsumeEvent._lr_apply` | Locks the row with `try_lock_for_update`; a failing event flips to `state='error'` with `attempts` and a truncated `last_error` |

Recovery happens outside the POS request cycle:

- `lr.consume.event.action_retry` (user action, checks `write` access — rule INV-6).
- `lr.consume.event._lr_cron_retry` (cron, retries `pending`/`error` events in batches of 50).
- `pos.config.lr_event_retry` from the POS inventory console.

`_lr_cron_archive` archives applied/reverted events older than 180 days (`active = False`) but
never deletes stock moves.

---

## Side Effects After a Successful Application

`LrConsumeEvent._lr_apply_side_effects` mutates the line and then cascades the 86 (out-of-stock)
state:

```mermaid
flowchart LR
    A["event applied"] --> B["new_consumed = max(lr_consumed_qty + qty_signed, 0)"]
    B --> C["sudo write lr_consumed_qty, lr_last_consume_event_id"]
    C --> D["consumed_after = new_consumed"]
    D --> E{"config.lr_auto_86?"}
    E -->|yes| F["config._lr_recompute_86(ingredient templates)"]
    E -->|no| G["done"]
```

Automatic 86 cascades are tracked as `lr.inventory.86` causes, so reactivation stays a deliberate
manager decision — see [inventory control and availability](../inventory_control_and_availability.md).

---

## Summary of Documented Rules

| Code | Rule implemented in this module |
|------|---------------------------------|
| INV-1 | Technical consumption fields are server-only; private sentinel for internal skips |
| INV-2 | Only the identity-compared sentinel can bypass consumption on `write` |
| INV-6 | Event retry verifies write access before re-applying |
| R2 | Consumption starts at preparation (`kds_state = preparing`) |
| I3 | Refund lines never restore ingredients |
| I13 | Inventory failures never block the KDS transition |
| D3 | Recall reverses with compensating stock moves |
| D5 | Source location may be mapped per station (bar / kitchen) |
| D6 | Quantity reductions after preparation and cancellations document waste, never restock |
| T10 | Split check rebalances consumed quantities to avoid false waste |
