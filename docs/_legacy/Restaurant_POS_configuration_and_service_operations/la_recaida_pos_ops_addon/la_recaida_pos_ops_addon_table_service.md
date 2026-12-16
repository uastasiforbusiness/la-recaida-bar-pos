# Table Service (`la_recaida_pos_ops_addon_table_service`)

The **Table Service** slice of the `la_recaida_pos_ops` add-on owns everything that happens **on the
floor plan of the restaurant**: simple table reservations, the operational state of each table
(*cuenta pedida*, *por limpiar*, *bloqueada*, *se fue sin pagar*), the enriched table tile rendered by
the POS floor screen (elapsed time, delay semaphore, stacked checks, per-check totals) and the
"stay in Salón" behaviour of the salon cart.

It is the *salón-side* counterpart of the order-level work documented in
[Order Lifecycle](la_recaida_pos_ops_addon_order_lifecycle.md) and the per-table splitting documented in
[Split Check](la_recaida_pos_ops_addon_split_check.md). Everything it changes is audited through the
operation log described in
[Operation Audit and Notices](la_recaida_pos_ops_addon_operation_audit_and_notices.md).

| Concern | Backend component | Frontend component |
| --- | --- | --- |
| Reservations | `lr.table.reservation`, `pos.config.lr_reservation_*` (`models/reservation.py`) | `LrSalonAgenda` (in `la_recaida_branding`), tile labels |
| Table floor state | `restaurant.table.lr_floor_state` + `pos.config.lr_table_set_state` / `lr_table_mark_abandoned` (`models/table_state.py`) | `FloorPlan` patch (`floor_reservation.js`) |
| Tile rendering & timers | `_load_pos_data_fields()` extension on `restaurant.table` / `pos.config` | `lrTableStatus`, `lrTableDot`, `lrTableElapsedMin`, `lrClock` |
| Salon cart behaviour | — | `PosStore.setTableFromUi` patch (`guest_count.js`) |

---

## 1. Where the module sits in the system

```mermaid
flowchart LR
    subgraph Odoo["la_recaida_pos_ops add-on"]
        RES["reservation.py<br/>lr.table.reservation / restaurant.table / pos.config"]
        TST["table_state.py<br/>restaurant.table / pos.config"]
        ORD["pos_order.py<br/>PosOrder (order lifecycle)"]
        LOG["operation.py<br/>lr.pos.operation audit log"]
    end

    subgraph Core["Odoo core"]
        PNT["pos_restaurant<br/>restaurant.table / FloorPlan"]
        POS["point_of_sale<br/>pos.order / PosStore"]
    end

    subgraph Deps["Sibling add-ons"]
        BRD["la_recaida_branding<br/>lr_is_pos_manager / LrSalonAgenda / LrSalonCart"]
        EMP["la_recaida_employees<br/>capabilities, approvals"]
        CFG["la_recaida_pos_config"]
        KDS["la_recaida_kds"]
    end

    RES --> PNT
    TST --> PNT
    RES --> LOG
    TST --> LOG
    ORD --> RES
    ORD --> LOG
    RES --> BRD
    TST --> BRD
    RES --> CFG
    ORD --> KDS
    ORD --> EMP
```

* `pos_restaurant` supplies the `restaurant.table` / `pos.floor` models and the `FloorPlan` OWL component.
* `la_recaida_branding` is the single authority for *who is a manager* (`res.users.lr_is_pos_manager()`),
  and it renders the salon sidebar/agenda that consumes this module's RPC endpoints.
* `la_recaida_pos_ops` declares its dependencies in
  `extra-addons/la_recaida_pos_ops/__manifest__.py`: `point_of_sale`, `pos_restaurant`,
  `la_recaida_branding`, `la_recaida_kds`, `la_recaida_pos_config`, `la_recaida_employees`.
  The floor assets (`floor_reservation.js`, `guest_count.js`, `table_status.xml`, `table_status.css`)
  are bundled in the `point_of_sale._assets_pos` asset bundle.

---

## 2. Data model

```mermaid
erDiagram
    RESTAURANT_TABLE ||--o{ LR_TABLE_RESERVATION : "lr_reservation_ids"
    POS_ORDER ||--o| LR_TABLE_RESERVATION : "order_id (seated)"
    RESTAURANT_TABLE ||--o{ POS_ORDER : "open checks"
    LR_TABLE_RESERVATION ||--o{ LR_POS_OPERATION : "reservation_id"
    RESTAURANT_TABLE ||--o{ LR_POS_OPERATION : "table_id"

    LR_TABLE_RESERVATION {
        m2o table_id
        char partner_name
        int party_size
        datetime start_at
        datetime end_at
        char phone
        text note
        selection state "reserved|seated|cancelled|no_show"
        m2o order_id
        m2o created_by
        m2o company_id
    }

    RESTAURANT_TABLE {
        selection lr_floor_state "check_requested|cleaning|blocked|abandoned"
        datetime lr_floor_state_since
        m2o lr_floor_state_user_id
        char lr_floor_state_note
        int lr_attention_min "default 45"
        selection lr_reservation_state "computed"
        char lr_reservation_label "computed"
        int lr_reservation_party_size "computed"
    }
```

### 2.1 `lr.table.reservation`

A deliberately minimal reservation record (`models/reservation.py`): no CRM link, no calendar sync, no
waitlist — desk-level booking for a single table and time slot.

| Field | Notes |
| --- | --- |
| `table_id` | `restaurant.table`, required, `ondelete="cascade"`, indexed |
| `partner_name` | free-text guest name (required) |
| `party_size` | default 2; copied into `pos.order.customer_count` when the reservation is seated |
| `start_at` / `end_at` | UTC naive datetimes, both indexed |
| `phone`, `note` | only exposed to POS managers by `lr_reservations_data` |
| `state` | `reserved`, `seated`, `cancelled`, `no_show` |
| `order_id` | set when the reservation is seated onto an open check |
| `created_by`, `company_id` | current user/company, indexed for multi-company rules |

### 2.2 `restaurant.table` extensions

Two independent, additive field groups are merged onto the native table:

* **Operational state** (`table_state.py`): `lr_floor_state`, `lr_floor_state_since`,
  `lr_floor_state_user_id`, `lr_floor_state_note`, `lr_attention_min`.
* **Reservation projection** (`reservation.py`, all computed, non-stored):
  `lr_reservation_state`, `lr_reservation_label` (e.g. `19:30 · 4p · Pérez`),
  `lr_reservation_party_size`.

Both files extend `_load_pos_data_fields()` so the fields travel to the POS client when the session
loads. `table_state.py` additionally documents a critical constraint for `pos.config`: when
`_load_pos_data_fields()` returns an **empty** list the core interprets it as "all fields", so the
override only appends `lr_can_manage_tables` when the list is non-empty — otherwise the POS cannot
boot.

---

## 3. The reservation window

Reservations are not "always visible": a reservation only counts as *in progress* inside a short window.

```mermaid
flowchart LR
    A["start_at - 60 min<br/>LR_RESERVATION_WINDOW"] --> B["window opens:<br/>table paints as Reservada"]
    B --> C["start_at"]
    C --> D["end_at<br/>window closes"]
    D --> E["no longer visible /<br/>cannot be seated"]
```

`LR_RESERVATION_WINDOW = timedelta(hours=1)` and the helper `_lr_active_reservation()` implement the rule:

```python
item.state == "reserved" and item.start_at <= now + 1h and item.end_at >= now
```

The same window is reused by `PosOrder.create()` (`pos_order.py`) when it auto-seats the reservation of a
table whose first draft check appears — see
[Order Lifecycle](la_recaida_pos_ops_addon_order_lifecycle.md). Because the window is short, the salon
agenda in `la_recaida_branding` refreshes itself periodically instead of relying on the data loaded at
session start.

---

## 4. Reservation lifecycle

```mermaid
stateDiagram-v2
    [*] --> reserved: lr_reservation_create / ORM create
    reserved --> seated: first draft pos.order on that table<br/>(PosOrder.create)
    reserved --> cancelled: action_cancel / lr_reservation_cancel / order cancelled
    reserved --> no_show: action_no_show / lr_reservation_no_show
    seated --> cancelled: check cancelled or deleted
    cancelled --> [*]
    no_show --> [*]
```

### 4.1 Create validation

Reservations are validated both at the ORM level and at the RPC boundary:

| Layer | Rule |
| --- | --- |
| `LrTableReservation.create()` | table must exist; `lr_floor_state != "blocked"`; **no draft `pos.order` on the table**; slot must be free |
| `_check_overlap()` constraint | only `reserved` / `seated` reservations block a slot; `end_at > start_at` enforced; overlapping window on the same table rejected |
| `_lr_assert_slot_free()` | domain `state in (reserved, seated) AND start_at < end_at AND end_at > start_at` |
| `pos.config.lr_reservation_create()` | manager only; table must belong to one of the config's floors and be active; duration 15–720 min (default 90); `party_size >= 1` (default 2) |

### 4.2 Manager-gated transitions

`action_cancel()` and `action_no_show()` call `_lr_require_manager()`, which delegates to
`res.users.lr_is_pos_manager()` from `la_recaida_branding` (`point_of_sale.group_pos_manager` or
`base.group_system`). Each transition writes an `lr.pos.operation` row (`reservation_cancel`,
`reservation_no_show`).

### 4.3 Cross-module seating

The transition *reserved → seated* is **not** performed here: it belongs to the order lifecycle. When a
draft order is created on a table with a reservation inside the window, `PosOrder.create()` fills
`customer_count` from `party_size`, writes `state = "seated"` / `order_id` on the reservation with
`sudo()` (the cashier syncing the order has read-only access to reservations) and logs
`reservation_seat`. Cancelling or unlinking that order releases the reservation back to `cancelled`.

---

## 5. Table floor state machine

`LR_TABLE_STATES` gives the floor plan a small, explicit vocabulary beyond "free/occupied":

| State | Label | Meaning | Operation logged |
| --- | --- | --- | --- |
| `check_requested` | Cuenta pedida | guest asked for the bill; the table can still hold open checks | `table_check_requested` |
| `cleaning` | Por limpiar | checks are closed, table needs bussing | `table_cleaning` |
| `blocked` | Bloqueada | table unusable: cannot be opened, cannot be reserved | `table_blocked` |
| `abandoned` | Se fue sin pagar | walk-out; reached only through `lr_table_mark_abandoned` | `table_abandoned` |
| *(empty)* | — | cleared | `table_state_clear` |

```mermaid
stateDiagram-v2
    [*] --> free
    free --> check_requested: lr_table_set_state (needs open check)
    free --> cleaning: lr_table_set_state (needs no open check)
    free --> blocked: lr_table_set_state (manager)
    check_requested --> cleaning: lr_table_set_state (after check closed)
    check_requested --> free: automatic when no draft check remains
    cleaning --> free: lr_table_set_state(False) / clear
    blocked --> free: lr_table_set_state(False) (manager)
    free --> abandoned: lr_table_mark_abandoned (manager, with open check)
    abandoned --> free: lr_table_set_state(False)
```

### 5.1 Guards in `pos.config.lr_table_set_state()`

1. Config and table are validated through the shared `_lr_reservation_config()` /
   `_lr_reservation_id()` helpers (config must exist and belong to `env.companies`; the table must be
   active, on an active floor that belongs to the config).
2. `blocked` **in or out** requires a manager.
3. `cleaning` / `blocked` are rejected while the table still has a `draft` order.
4. `check_requested` is rejected when there is no open check.
5. `abandoned` cannot be set through this path — the state is a side effect of cancelling checks, not a
   colour change.
6. Re-setting the current state is a no-op; an empty state delegates to `_lr_clear_floor_state()`.

Every non-empty state stamps `lr_floor_state_since`, `lr_floor_state_user_id` and the optional
`lr_floor_state_note`, all written with `sudo()` because POS users only have read access on
`restaurant.table` in this flow.

### 5.2 Automatic release of `check_requested`

`RestaurantTable._lr_clear_check_requested()` is called from `PosOrder.write()`/`unlink()` (in
`pos_order.py`) once the last draft check of a table disappears: the flag is cleared and the operation
log records `table_state_clear` with the suffix `· cobrada`. This keeps the *cuenta pedida* badge from
outliving the check that motivated it.

### 5.3 Walk-out handling: `lr_table_mark_abandoned()`

```mermaid
sequenceDiagram
    participant U as Cashier (UI)
    participant FP as FloorPlan patch
    participant PC as pos.config
    participant PO as pos.order
    participant T as restaurant.table
    participant LOG as lr.pos.operation

    U->>FP: click "Se fue" on the tile
    FP->>FP: ConfirmationDialog (backdrop: true, cancel: noop)
    FP->>PC: lr_table_mark_abandoned(config_id, table_id, reason)
    PC->>PC: validate config / table ownership
    PC->>PC: require manager (AccessError otherwise)
    PC->>PO: search draft orders on the table
    PC->>PO: write lr_abandoned=True, lr_abandon_reason, state=cancel
    PO->>LOG: log table_abandoned (source_order_id, reason)
    PC->>T: sudo write lr_floor_state=abandoned + since/user/note
    FP->>FP: pos.data.resetIndexedDB() then window.location.reload()
```

The design is *non-destructive*: nothing is deleted, each open check is flagged `lr_abandoned` with its
reason and cancelled (which also notifies the kitchen through the KDS integration), and the table stays
marked in blue until a manager releases it. The client then resets IndexedDB and reloads so the locally
cached (now cancelled) checks cannot be resurrected by a later sync.

---

## 6. POS-facing RPC surface

All entry points live on `pos.config` and are decorated `@api.model`, so they are callable with
`this.pos.data.orm.call("pos.config", "<method>", [...])`.

| Method | Access | Purpose |
| --- | --- | --- |
| `lr_reservations_data(config_id)` | any POS user (phone/note only for managers) | tables of the config's floors + reservations in `reserved`/`seated` |
| `lr_reservation_create(config_id, table_id, vals)` | manager | validated creation, logs `reservation_create` |
| `lr_reservation_cancel(config_id, reservation_id)` | manager | `action_cancel()` |
| `lr_reservation_no_show(config_id, reservation_id)` | manager | `action_no_show()` |
| `lr_table_set_state(config_id, table_id, state, reason=False)` | POS user; `blocked` needs manager | floor state transitions |
| `lr_table_mark_abandoned(config_id, table_id, reason=False)` | manager | cancel open checks + mark table `abandoned` |

### 6.1 Input hardening

The reservation helpers deliberately refuse to trust the client payload:

* `_lr_reservation_int()` rejects booleans, `None`, non-finite floats and any non-integral number
  (`_lr_reservation_id()` additionally requires `> 0`).
* `_lr_reservation_parse_start()` accepts ISO strings, treats a trailing `Z` as UTC (not as the user's
  timezone), interprets naive datetimes in `env.user.tz` (falling back to UTC) and stores UTC-naive
  values. An empty value means "now, rounded down to the minute".
* `_lr_reservation_config()` re-checks that the config belongs to `env.companies`, so a crafted RPC
  cannot reach another company's floor.

### 6.2 Payload shapes

```text
lr_reservations_data -> {
  tables:        [{ id, number, seats, floor, state, label, party_size,
                    floor_state, floor_state_note, reservation_id }],
  reservations:  [{ id, table_id, table_number, name, party_size, state,
                    start ("YYYY-MM-DD HH:MM" local), phone, note }],
  can_manage:    bool
}
```

`tables[].reservation_id` is derived from `_lr_active_reservation()`, so the same 60-minute rule governs
both the backend projection and the RPC payload.

---

## 7. Frontend: the enriched table tile

`static/src/js/floor_reservation.js` patches the native `FloorPlan` component rather than replacing it —
the floor screen, drag & drop and the check list stay native, only the *information* shown on the tile
changes.

```mermaid
flowchart TD
    FP["FloorPlan (patched)"]
    CLK["lrClock (proxy, 30 s interval)"]
    ST["lrTableStatus(table)"]
    DOT["lrTableDot(table)"]
    ELA["lrTableElapsedMin(table)"]
    DLY["lrTableDelayed(table)"]
    CHK["lrTableChecks(table)"]
    TOT["lrTableTotal(table)"]
    META["lrTableMeta(table)"]
    ORD["table.getOrders()"]

    CLK --> ELA
    ORD --> ST
    ORD --> CHK
    ORD --> TOT
    ORD --> META
    ORD --> ELA
    ELA --> DLY
    DLY --> DOT
    ST --> DOT
    CHK --> TOT
    CHK --> META
```

### 7.1 Status precedence

`lrTableStatus()` resolves a single label, with **operational state outranking occupancy and
reservations**:

1. `blocked` → *Bloqueada*
2. `cleaning` → *Por limpiar*
3. `check_requested` → *Cuenta pedida*
4. `abandoned` → *Se fue sin pagar*
5. open checks present → *Ocupada*
6. `lr_reservation_state == "reserved"` → *Reservada*
7. otherwise → *Disponible*

`lrTableDot()` maps that label to the CSS semaphore classes (`lr-dot-free`, `lr-dot-reserved`,
`lr-dot-check`, `lr-dot-cleaning`, `lr-dot-blocked`, `lr-dot-abandoned`, `lr-dot-busy`), with the
overriding rule that **delayed wins over everything** (`lr-dot-delayed`).

### 7.2 Elapsed time and the delay semaphore

`lrTableOpenedAt()` takes the **oldest** open check on the table (`lr_opened_at`, falling back to
`date_order` for legacy orders) and, when there are no checks, the floor-state timestamp
(`lr_floor_state_since`) — so a *por limpiar* table also runs a clock. A shared `lrClock` proxy ticks
every 30 seconds so the label updates even when no new order arrives, and it is cleared via
`onWillDestroy`. `lrTableDelayed()` compares `lr_attention_min` (default 45) against the elapsed minutes
and also *returns false* when the table has no open checks.

### 7.3 Multiple checks on one table

`lrTableChecks()` sorts the table's orders by `uuid`/`id` and builds `{key, label, total, state}` rows,
preferring `lr_check_label` → `floating_order_name` → `name` → `Cuenta N`, then re-sorts by label with
Spanish numeric collation. `lrOpenCheck()` sets the order and, when the current screen *is* `FloorScreen`,
does **not** navigate away — the check opens in the salon side cart. `lrTableTotal()` shows the single
total, `Total · <sum>` when several checks exist, `—` when the table is only reserved or flagged, and
`Libre` when truly empty. `lrTableMeta()` composes `N cuentas · Np · <duration>`, falling back to the
floor-state note or the reservation label (`19:30 · 4p · Pérez`) and finally the seat capacity.

### 7.4 Re-positioning a table

`mergeOrder()` keeps the native merge when dropping onto another table, but a drop on empty space now
persists the position (`lrSaveTablePosition()` parses the CSS `translate(x, y)` transform, calls
`floorPlanStore.updateElement()` + `save()` and reports a danger notification on failure). This gives
every station a minimal floor *layout* edit without granting the full floor editor.

### 7.5 Blocked tables and the salon cart

```mermaid
sequenceDiagram
    participant U as User
    participant FP as FloorPlan
    participant PS as PosStore (patched)
    participant R as Router

    U->>FP: tap a table tile
    FP->>PS: setTableFromUi(table)
    alt table.lr_floor_state === "blocked"
        PS-->>U: warning "La mesa está bloqueada..."
    else usable table
        PS->>PS: super.setTableFromUi (native)
        PS->>R: navigate("FloorScreen") if origin was Salón
    end
```

Two patches touch `PosStore.setTableFromUi` and they are applied in asset order
(`floor_reservation.js` before `guest_count.js` in the manifest), so the blocked-table guard runs first
and the *stay-in-Salón* behaviour wraps it:

* `floor_reservation.js` refuses to open a `blocked` table entirely.
* `guest_count.js` preserves the salon flow: if the table was opened **from the floor plan**, the flow
  returns to `FloorScreen` (the salon cart, `LrSalonCart` in `la_recaida_branding`, shows the order) so
  the waiter takes the comanda without touching money; opening a table from the ticket screen still
  navigates to `ProductScreen` as the core does.

### 7.6 Server-date format constraint

`lrRawNow()` (in `floor_reservation.js`) produces `YYYY-MM-DD HH:MM:SS` in UTC. POS Datetime fields do
not accept ISO strings with `T`/`Z`; the local record must be updated with the raw server format for
Odoo's reactivity to hold after `lr_table_set_state`.

### 7.7 Templates and styles

* `static/src/xml/table_status.xml` extends `pos_restaurant.floor_screen_element` to add the
  `Demorada` badge and the `Se fue` action button (only when the table has checks and is not already
  `abandoned`), and extends `la_recaida_branding.LrSalonCart` with the order-type switcher (the
  *Mesa / Para llevar / Domicilio* buttons, whose backend lives in
  [Order Lifecycle](la_recaida_pos_ops_addon_order_lifecycle.md)).
* `static/src/css/table_status.css` defines the delay badge, the per-state dot colours (walk-out is
  `--lr-info`, deliberately different from the blocking red) and the order-type pills.

---

## 8. Security and multi-company behaviour

`security/ir.access.csv` grants `point_of_sale.group_pos_user` **read-only** access to
`lr.table.reservation` and grants `group_pos_manager` CRUD; `lr.pos.operation` and `lr.pos.notice` are
manager-scoped. `security/la_recaida_pos_ops_security.xml` adds multi-company record rules for
`lr.table.reservation`, `lr.pos.operation` and `lr.pos.notice`
(`[('company_id', 'in', company_ids + [False])]`).

Consequences for this slice:

| Situation | Why it works |
| --- | --- |
| Cashier syncs a check on a reserved table | `PosOrder.create()` writes the reservation with `sudo()`, after validating table and company |
| Cashier changes a table state | `pos.config` writes `restaurant.table` with `sudo()`, behind explicit guards |
| Manager cancels a walk-out | `lr_table_mark_abandoned` requires `lr_is_pos_manager()` **and** an open check |
| Manager-only fields (`phone`, `note`) | blanked out in `lr_reservations_data()` when `can_manage` is false |
| Audit trail | every transition goes through `lr.pos.operation.log()`, which forces `user_id` / `company_id` from the environment so an RPC cannot attribute an operation to someone else |

---

## 9. Quick reference

* **Reservations**: 4 strategies, 60-minute visibility window (`LR_RESERVATION_WINDOW`), overlap
  constraint on `reserved`/`seated`, manager-gated cancel and no-show, auto-seated by
  `PosOrder.create()`.
* **Floor state**: `check_requested`, `cleaning`, `blocked`, `abandoned` (+ clear); each maps to one
  `lr.pos.operation` type through `LR_TABLE_STATE_OPERATIONS`.
* **Tile rendering**: `lrTableStatus` → `lrTableDot` with *delayed* as the top-priority visual, a 30 s
  shared clock, oldest-check elapsed time, stacked-check totals.
* **RPC**: 6 `pos.config` methods, all input-hardened and company-scoped.
* **Frontend patches**: `FloorPlan`, `PosStore.setTableFromUi` (two cooperating patches).

---

## 10. Related documentation

* [la_recaida_pos_ops add-on overview](../la_recaida_pos_ops_addon.md)
* [Operation Audit and Notices](la_recaida_pos_ops_addon_operation_audit_and_notices.md) — `lr.pos.operation` model, notice log, migrations
* [Order Lifecycle](la_recaida_pos_ops_addon_order_lifecycle.md) — `lr_opened_at`, `lr_closed_at`, order type, reservation seating
* [Split Check](la_recaida_pos_ops_addon_split_check.md) — per-table checks that `lrTableChecks()` renders
* [La Recaída branding add-on](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md) — `lr_is_pos_manager()`, `LrSalonAgenda`, `LrSalonCart`
* [La Recaída employees add-on](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon.md) — capabilities and PIN approvals behind the gating above
* [La Recaída POS configuration add-on](../la_recaida_pos_config_addon.md) — floors, menus and POS configuration
* [Kitchen fulfillment and peripheral printing](../../Kitchen_fulfillment_and_peripheral_printing.md) — KDS effects of cancelling a check
* [Audit capture, reporting, and compliance](../../Audit_capture,_reporting,_and_compliance.md) — operational log consumption
* [Odoo operations and data scripts](../../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_la_recaida_bootstrap.md) — `scripts/la_recaida_setup_floors.py`, which bootstraps the floors and tables this module decorates
