# Order Lifecycle — `la_recaida_pos_ops_order_lifecycle`

## Introduction

This slice of the [`la_recaida_pos_ops`](../la_recaida_pos_ops_addon.md) addon owns the **lifecycle of a POS order (a "cuenta")** from the moment it is opened until it leaves the draft state. It is composed of four code units:

| Component | Path | Role |
| --- | --- | --- |
| `PosOrder` | `extra-addons/la_recaida_pos_ops/models/pos_order.py` | Server-side lifecycle fields, opening/closing clock, split-check lineage, reservation seating |
| `migrate` | `extra-addons/la_recaida_pos_ops/migrations/20.0.1.5.0/backfill_opened_at.py` | One-shot backfill of the opening timestamp |
| `guest_count.js` | `extra-addons/la_recaida_pos_ops/static/src/js/guest_count.js` | Navigation rule for opening a table from the floor plan (stay in Salón) |
| `order_type.js` | `extra-addons/la_recaida_pos_ops/static/src/js/order_type.js` | Order type (`lr_order_type`) default + selector in the Salón cart |

Everything here is written as `_inherit = "pos.order"` extensions and `patch(...)` overlays: no new model is introduced. The emphasis is on **two invariants** that the rest of the POS depends on:

1. **The table clock is objective.** `lr_opened_at` is stamped when the order is born and `lr_closed_at` on the *first* exit from draft, so `lr_service_minutes` measures customer waiting time — not operator tapping time.
2. **The server is the source of truth for split checks (server-first).** Only `lr_split_apply` (see [`la_recaida_pos_ops_split_check`](la_recaida_pos_ops_split_check.md)) may create child checks; the client synchronisation path may *reconcile* lineage but never mint a second account on its own.

## Where this fits

The addon depends on `point_of_sale`, `pos_restaurant`, `la_recaida_branding`, `la_recaida_kds`, `la_recaida_pos_config` and `la_recaida_employees` (see `extra-addons/la_recaida_pos_ops/__manifest__.py`, version `20.0.2.0.2`).

```mermaid
flowchart TD
    subgraph OPS["la_recaida_pos_ops"]
        PO["models/pos_order.py<br/>PosOrder"]
        MIG["migrations/20.0.1.5.0<br/>backfill_opened_at"]
        GC["static/src/js/guest_count.js"]
        OT["static/src/js/order_type.js"]
        SPLIT["models/split_check.py<br/>lr_split_apply"]
        RSV["models/reservation.py<br/>lr.table.reservation"]
        TS["models/table_state.py<br/>lr_floor_state"]
        OPLOG["models/operation.py<br/>lr.pos.operation.log"]
    end

    BRAND["la_recaida_branding<br/>LrSalonCart / lrNotifyError"]
    KDS["la_recaida_kds<br/>kds_sent_at, lr_kds_internal"]
    EMP["la_recaida_employees<br/>capacidades y PIN"]
    CORE["point_of_sale + pos_restaurant<br/>pos.order, PosStore"]

    SPLIT --> PO
    RSV --> PO
    TS --> PO
    PO --> OPLOG
    PO --> RSV
    PO --> TS
    GC --> CORE
    OT --> BRAND
    OT --> CORE
    OT --> PO
    MIG --> PO
    PO --> KDS
    PO --> EMP
```

Related pages:

* Parent addon: [`la_recaida_pos_ops_addon`](../la_recaida_pos_ops_addon.md) · Module: [`pos_service_operations_and_workforce_controls`](../../pos_service_operations_and_workforce_controls.md)
* Split flow that produces the lineage consumed here: [`la_recaida_pos_ops_split_check`](la_recaida_pos_ops_split_check.md)
* Reservation/table state that this page drives: [`la_recaida_pos_ops_floor_reservations`](la_recaida_pos_ops_floor_reservations.md)
* Audit trail written from here: [`la_recaida_pos_ops_operation_audit`](la_recaida_pos_ops_operation_audit.md)
* POS salón shell that hosts the cart UI: [`la_recaida_branding_addon_pos_shell`](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_pos_shell.md)

## Model surface

```mermaid
classDiagram
    class PosOrder {
        +Selection lr_order_type
        +Datetime lr_opened_at
        +Boolean lr_abandoned
        +Char lr_abandon_reason
        +Datetime lr_closed_at
        +Float lr_service_minutes
        +Many2one lr_split_root_id
        +Many2one lr_split_parent_id
        +Char lr_check_label
        +Boolean lr_is_split_child
        +_compute_lr_service_minutes()
        +_get_open_order(order)
        +create(vals_list)
        +write(vals)
        +unlink()
    }
```

| Field | Type | Written by | Notes |
| --- | --- | --- | --- |
| `lr_order_type` | `Selection(dine_in, takeout, delivery)` | POS cart (`order_type.js`), server default | `required=True`, indexed, `copy=False`. Coerced to `dine_in` when the POS sends `false` |
| `lr_opened_at` | `Datetime` | `create()` | Table clock start. Backfilled by the migration for pre-existing drafts |
| `lr_closed_at` | `Datetime` | `write()` | Frozen on the **first** exit from `draft`, never reset afterwards |
| `lr_service_minutes` | `Float` (stored compute) | `_compute_lr_service_minutes` | `(lr_closed_at - lr_opened_at) / 60`, clamped at `0` |
| `lr_abandoned` / `lr_abandon_reason` | `Boolean` / `Char` | `pos.config.lr_table_mark_abandoned` in `table_state.py` | "Se fue sin pagar": the cancellation is recorded, nothing is deleted |
| `lr_is_split_child` | `Boolean` | `lr_split_apply` | Marks a child check of a split |
| `lr_split_root_id` | `Many2one(pos.order)` | `lr_split_apply`, `create()`, `write()` | The single root account of the table |
| `lr_split_parent_id` | `Many2one(pos.order)` | `lr_split_apply`, `create()`, `write()` | Origin account of the split |
| `lr_check_label` | `Char` | `lr_split_apply`, `create()`, `write()` | Human label shown on the floor plan tiles |

## The table clock

```mermaid
sequenceDiagram
    participant POS as POS client
    participant ORM as pos.order
    participant KDS as la_recaida_kds
    POS->>ORM: create(vals) with lr_order_type possibly false
    ORM->>ORM: coerce lr_order_type to dine_in
    ORM->>ORM: stamp lr_opened_at = now
    Note over ORM: lr_service_minutes = 0 (no lr_closed_at yet)
    POS->>ORM: write({state: 'paid'})
    ORM->>ORM: lr_closed_at = now (only if empty)
    ORM->>ORM: recompute lr_service_minutes
    POS->>ORM: write({state: 'cancel'}) later
    ORM--xORM: lr_closed_at stays frozen
    KDS-->>ORM: lr_kds_event='cancel' on sent lines (skip if lr_kds_internal)
```

Rules implemented in `pos_order.py`:

* `create()` stamps `lr_opened_at = fields.Datetime.now()` when the client does not provide one, so the timer starts with the account and **not** with the first payment or the first kitchen send.
* `write()` sets `lr_closed_at` only on records where it is still empty and the new state is `paid`, `done` or `cancel` — "the first exit from draft fixes the close". A later state change does not restart the clock.
* The closing write recurses into `order.write({"lr_closed_at": now})` on purpose: the nested call finds `lr_closed_at` already set and stops.
* The backfill migration `20.0.1.5.0/backfill_opened_at.py` replays the same idea for historical data: every `draft` order without `lr_opened_at` receives `date_order or create_date`. It is a no-op on fresh installs (`if not version: return`).
* `floor_reservation.js::lrTableOpenedAt` (in [`la_recaida_pos_ops_floor_reservations`](la_recaida_pos_ops_floor_reservations.md)) consumes `lr_opened_at || date_order` to paint the elapsed-minutes badge and the delayed-table semaphore, so the field must always be present on POS models.

## `create()` — order birth pipeline

```mermaid
flowchart TD
    A["PosOrder.create(vals_list)"] --> B["normalize vals:<br/>lr_order_type false -> dine_in<br/>lr_opened_at missing -> now"]
    B --> C["super().create(vals_list)"]
    C --> D{"table_id set and state == draft?"}
    D -->|no| Z["return orders"]
    D -->|yes| E["search lr.table.reservation:<br/>table, state=reserved, order_id empty,<br/>start_at <= now + 1h, end_at >= now"]
    E --> F{"reservation found?"}
    F -->|no| H
    F -->|yes| G["customer_count = party_size<br/>(if empty)"]
    G --> G2{"company matches order?"}
    G2 -->|no| H
    G2 -->|yes| I["reservation.sudo().write: state seated, order_id"]
    I --> J["log 'reservation_seat'"]
    J --> H
    H["reconcile lineage for children without root"] --> K{"child draft with table<br/>and lr_split_root_id empty?"}
    K -->|no| Z
    K -->|yes| L["find root: same config+table, draft, not child, id asc"]
    L --> M{"root found?"}
    M -->|no| Z
    M -->|yes| N["write lineage fields + customer_count = 0"]
    N --> O["log 'split_check'"]
    O --> Z
```

Notes and caveats:

* The reservation window is `LR_RESERVATION_WINDOW = timedelta(hours=1)` imported from `reservation.py`. It mirrors the window used by the `_compute_lr_reservation` compute that paints a table as "Reservada", so the floor plan and the seating logic never disagree.
* `reservation.sudo()` is deliberate: the cashier that synchronises the order has only read access to reservations. The seating is still validated against the order's table and company before the elevated write.
* A subtle ordering detail in the current code: `customer_count` is copied from `party_size` *before* the company mismatch check, so a cross-company reservation can still donate its party size. The wrap-up relies on table+company validation upstream.
* A child check that arrives before its root is re-parented and logged, **but** a plain new draft (`lr_is_split_child` falsy) is never converted into a child by id ordering.

## `write()` — synchronisation, protection and lineage

```mermaid
flowchart TD
    A["PosOrder.write(vals)"] --> B{"lr_order_type present and falsy?"}
    B -->|yes| B1["vals[lr_order_type] = dine_in"]
    B -->|no| C
    B1 --> C{"vals.state == cancel?"}
    C -->|yes| D["drop 'state' when the record<br/>is a root with lines and<br/>draft children, or is itself a child"]
    C -->|no| E
    D --> E{"context lr_skip_pos_write?"}
    E -->|yes| E1["return super().write(vals)<br/>(recompute-only path)"]
    E -->|no| F["res = super().write(vals)"]
    F --> G{"any record now paid / done / cancel?"}
    G -->|yes| G1["stamp lr_closed_at on those still empty"]
    G -->|no| H
    G1 --> H{"state written and != draft?"}
    H -->|yes| H1["table_id._lr_clear_check_requested()"]
    H -->|no| I
    H1 --> I{"state == cancel?"}
    I -->|yes| I1["seated reservations -> cancelled<br/>log 'reservation_cancel'"]
    I -->|no| J
    I1 --> J["per record: recompute prices and fix lineage"]
```

Three guards make this write path safe:

1. **`false` vs. absent.** The POS serializer emits `false` for every empty field (`undefined -> false`), and the ORM default does not apply when the key is present. Without the coercion, a `required=True` column would receive `NULL`. Both `create()` and `write()` restore `dine_in`.
2. **Cancel protection.** A root account that still owns draft child checks (`lr_split_root_id = root.id`, `state = draft`) cannot be cancelled from a sync request with its lines intact: the `state` key is silently removed from `vals`, the rest of the payload is applied. This keeps a split table from being closed by a stale tablet.
3. **`lr_skip_pos_write`.** Used by `pos_order_line.py` (`create`, `write`, `unlink` all call `order.with_context(lr_skip_pos_write=True)._compute_prices()`) and by the class itself: the flag short-circuits everything after `super().write()` so a price recomputation never re-enters the clock/lineage logic.

Lineage normalisation at the end of `write()`:

```mermaid
flowchart LR
    A["order in draft with table"] --> B{"lr_is_split_child?"}
    B -->|no| C["_compute_prices with lr_skip_pos_write<br/>(never becomes a child)"]
    B -->|yes| D["find root: same config+table,<br/>draft, not child, id asc"]
    D --> E{"root exists and differs<br/>from stored root/parent?"}
    E -->|yes| F["super(PosOrder, order).write:<br/>root, parent, check label"]
    E -->|no| G["_compute_prices with lr_skip_pos_write"]
    F --> G
```

The explicit `super(PosOrder, order).write(...)` call on the child is what avoids infinite recursion: it bypasses the patched `write` while still persisting the lineage.

## Server-first lineage resolution: `_get_open_order`

Native `pos.order._get_open_order` merges a synced order into an existing same-table draft. That behaviour is unsafe once splits exist, so the override resolves in this order:

```mermaid
flowchart TD
    A["_get_open_order(order payload)"] --> B["search by uuid (order id desc)"]
    B --> C{"found?"}
    C -->|yes| R1["return the uuid match"]
    C -->|no| D{"payload has lr_is_split_child<br/>or lr_split_parent_id?"}
    D -->|yes| R2["return empty recordset<br/>(children only come from lr_split_apply)"]
    D -->|no| E{"table_id set, state draft,<br/>and table already has a draft child?"}
    E -->|yes| R3["return empty recordset<br/>(never merge a new account into a child)"]
    E -->|no| R4["super()._get_open_order(order)"]
```

The uuid lookup runs **before** the native same-table merge so that syncing the root never lands on the newest split child (the native search orders by `id desc`) and overwrite it with the root's payload.

## `unlink()` and reservation bookkeeping

`unlink()` closes the loop on reservations: every reservation still `seated` on the deleted orders is set to `cancelled` (with `sudo`, no operation log here) and the affected tables run `_lr_clear_check_requested()`. Note that `write(state='cancel')` *does* log `reservation_cancel` through `lr.pos.operation`, while `unlink()` does not — the cancel path is the audited one ([`la_recaida_pos_ops_operation_audit`](la_recaida_pos_ops_operation_audit.md)).

`_lr_clear_check_requested()` lives in `table_state.py`: when a table sits in the `check_requested` floor state and has no remaining `draft` order, the state is cleared and a `table_state_clear` operation is logged. This is the link between order lifecycle and the floor plan ([`la_recaida_pos_ops_floor_reservations`](la_recaida_pos_ops_floor_reservations.md)).

```mermaid
flowchart LR
    A["order leaves draft<br/>(paid / done / cancel)"] --> B["table_id._lr_clear_check_requested()"]
    B --> C{"table.lr_floor_state == check_requested<br/>and no draft orders left?"}
    C -->|yes| D["_lr_clear_floor_state(' · cobrada')"]
    D --> E["log 'table_state_clear'"]
    C -->|no| F["keep state"]
```

## POS frontend

### `guest_count.js` — the Salón cart never jumps to the cashier

The file patches `PosStore.setTableFromUi`. Native behaviour navigates to `ProductScreen` after `setTable`; when the user opened the table **from the floor plan** (`router.currentScreen() === "FloorScreen"`), the patch navigates back to `FloorScreen` so the command is taken in the Salón cart (`LrSalonCart`, from [`la_recaida_branding_addon_pos_shell`](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_pos_shell.md)) regardless of the operator's role. Opening a table from `TicketScreen` keeps the native destination (Punto de venta).

```mermaid
sequenceDiagram
    participant U as User (mesero/cajero)
    participant FP as FloorPlan (Salón)
    participant ST as PosStore.setTableFromUi
    U->>FP: tap table tile
    FP->>ST: setTableFromUi(table, orderUuid)
    ST->>ST: super.setTableFromUi (native navigate to ProductScreen)
    alt origin screen was FloorScreen
        ST-->>FP: navigate('FloorScreen', {})
        Note over FP: cart of the table visible in Salón
    else origin was TicketScreen
        ST-->>ST: keep native ProductScreen
    end
```

There is also a file comment about guest count: the table opens **without** the covers keypad; the count is adjusted afterwards through the `4p` pill in the cart header (implemented in the branding addon). When a reservation is seated, `create()` pre-fills `customer_count` from `party_size` (see the pipeline above).

Note: `floor_reservation.js` patches the same method to block tables in `lr_floor_state === "blocked"`. Both patches coexist; the blocked check short-circuits before `super.setTableFromUi`, so the navigation patch is not reached for blocked tables.

### `order_type.js` — `lr_order_type` in the Salón cart

Two patches:

* `PosOrder.prototype.setup` — when the client-side order has no `lr_order_type`, it is initialised to `dine_in`. This is the mirror image of the server-side `false -> dine_in` coercion: the serializer would otherwise send `false` for the `required=True` field.
* `LrSalonCart.prototype` — adds `lrOrderTypes()`, `orderType()` and `setOrderType(type)`. The type lives on the **order**, not on the table (a table may hold a takeaway account). If the order already has a server id, the change is pushed immediately with `pos.syncAllOrders({orders, force: true})`; if it is still local, `order.updateLastChange()` schedules it with the next sync. Errors surface through `lrNotifyError` with a Spanish title and a recovery hint.

Post-send retyping of a fired account is a manager-only override logged as `preset_override` by `lr.pos.operation.lr_log_preset_override` — see [`la_recaida_pos_ops_operation_audit`](la_recaida_pos_ops_operation_audit.md).

```mermaid
sequenceDiagram
    participant C as LrSalonCart
    participant O as PosOrder (client)
    participant S as Sync (pos.syncAllOrders)
    participant R as pos.order (server)
    C->>C: setOrderType('takeout')
    C->>O: lr_order_type = 'takeout'
    alt order has an id already
        C->>S: syncAllOrders({orders, force: true})
        S->>R: write({lr_order_type: 'takeout'})
        R-->>R: coerce if falsy, restamp lineage, keep clock
    else order is local only
        C->>O: updateLastChange()
        Note over O: type travels with the next sync
    end
    R-->>C: on failure lrNotifyError with retry hint
```

## Design invariants and pitfalls

| Invariant | Enforced in | Why it matters |
| --- | --- | --- |
| The server never receives `NULL` in `lr_order_type` | `create()`, `write()`, `order_type.js` | `required=True` + POS `false` serialization would raise a NOT NULL violation mid-sync |
| The clock is set once at birth and frozen once at close | `create()`, `write()`, migration | `lr_service_minutes` and the delayed-table badge must be stable across payments, cancellations and retries |
| Only `lr_split_apply` creates child checks | `_get_open_order`, `write()`, (see `split_lineage.js` in [`la_recaida_pos_ops_split_check`](la_recaida_pos_ops_split_check.md)) | Native same-table merge and client-side splits would duplicate or clobber accounts |
| A split root with open children cannot be cancelled | `write()` state guard | Prevents a stale tablet sync from collapsing a live split |
| The uuid is authoritative during sync | `_get_open_order` | The native search (`id desc`) would otherwise resolve the root to the newest child |
| Price recomputation never re-enters lifecycle logic | `lr_skip_pos_write` context | `pos_order_line` create/write/unlink recompute prices on every change |
| Reservation writes from the cashier are elevated only here | `reservation.sudo()` in `create()`, `write()`, `unlink()` | The cashier has read-only access to `lr.table.reservation` |
| Every structural change is auditable | `lr.pos.operation.log` calls | `split_check`, `reservation_seat`, `reservation_cancel`, `table_state_clear`, `table_abandoned` |

Ownership boundaries to keep in mind when changing code here:

* `pos_order_line.py` (in [`la_recaida_pos_ops_operation_audit`](la_recaida_pos_ops_operation_audit.md)) owns the sent-line deletion guard and forces the `_compute_prices()` calls that depend on `lr_skip_pos_write`.
* `la_recaida_kds` reacts to `state = 'cancel'` by flagging sent lines with `lr_kds_event = 'cancel'`, unless the context carries `lr_kds_internal` — which is why `split_check.py` cancels emptied accounts with that context.
* `la_recaida_employees` (see [`pos_employee_operations`](../la_recaida_employees_addon/pos_employee_operations.md)) validates write capabilities on the same `pos.order` model; the `lr_skip_capacity_check` context used by `split_check.py` is a structural-operation bypass, not something to reuse in normal writes.
* Runtime, deployment and asset bundling of these JS files is described in [`runtime_deployment_configuration`](../../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md); the asset order is declared in the addon manifest (`point_of_sale._assets_pos`).
