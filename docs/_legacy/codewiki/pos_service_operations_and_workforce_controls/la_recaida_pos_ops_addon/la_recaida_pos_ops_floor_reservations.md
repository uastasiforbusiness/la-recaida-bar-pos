# Floor Reservations & Table State (`la_recaida_pos_ops_floor_reservations`)

The **floor reservations and table state** sub-module of `la_recaida_pos_ops` owns everything the
waitstaff sees *on the floor plan* before an order is rung in: a simple table reservation model with
a 1-hour visibility window, an operational table state machine (`Cuenta pedida`, `Por limpiar`,
`Bloqueada`, `Se fue sin pagar`), the "delayed table" traffic light, and the drag-to-reposition
editing of the floor plan.

It is the server-authoritative half of the "salón" (dining room) experience: the agenda card, the
tile badge and the elapsed-time clock are all rendered from data this module computes, and every
write goes through `pos.config` RPCs that enforce manager-only operations and log to
`lr.pos.operation`.

## Component map

| File | Components | Responsibility |
| --- | --- | --- |
| `extra-addons/la_recaida_pos_ops/models/reservation.py` | `LrTableReservation`, `RestaurantTable`, `PosConfig`, `_lr_active_reservation`, `LR_RESERVATION_WINDOW` | Reservation model, overlap rules, the 1-hour "in force" window, computed tile fields, and the `pos.config` reservation RPC surface. |
| `extra-addons/la_recaida_pos_ops/models/table_state.py` | `RestaurantTable`, `PosConfig` | Operational floor state (`lr_floor_state*`), `lr_attention_min` delay threshold, the state RPCs, and the abandonment flow. |
| `extra-addons/la_recaida_pos_ops/static/src/js/floor_reservation.js` | `lrRawNow`, `FloorPlan` patch, `PosStore` patch | Extends the native `pos_restaurant` floor plan: tile status/label/total, checks list, delayed badge, state buttons, drag-to-move persistence, and the "blocked table cannot be opened" guard. |

Supporting assets declared in `extra-addons/la_recaida_pos_ops/__manifest__.py`:
`static/src/xml/table_status.xml` (template extension of `pos_restaurant.floor_screen_element`,
adding the **Demorada** badge and the **Se fue** button) and `static/src/css/table_status.css`
(traffic-light colours; `Se fue sin pagar` is blue `--lr-info`, distinct from the red `--lr-danger`
of a delayed table and from the blocked red).

## Architecture

```mermaid
flowchart TB
    subgraph client["POS client (OWL, point_of_sale._assets_pos)"]
        FP["floor_reservation.js — FloorPlan patch"]
        XML["table_status.xml (badge + Se fue button)"]
        AG["LrSalonAgenda — la_recaida_branding"]
    end

    subgraph server["Odoo server — la_recaida_pos_ops"]
        PC["pos.config RPC surface<br/>lr_reservations_data / lr_reservation_create<br/>lr_reservation_cancel / lr_reservation_no_show<br/>lr_table_set_state / lr_table_mark_abandoned"]
        RES["lr.table.reservation"]
        TAB["restaurant.table<br/>lr_reservation_* + lr_floor_state*"]
        ORD["pos.order hooks<br/>create / write / unlink"]
        OPS["lr.pos.operation (audit log)"]
    end

    FP -->|"orm.call"| PC
    AG -->|"lr_reservations_data"| PC
    XML --> FP
    PC --> RES
    PC --> TAB
    RES --> TAB
    ORD -->|"seat / cancel reservation"| RES
    ORD -->|"clear check_requested"| TAB
    RES --> OPS
    TAB --> OPS
    ORD --> OPS
```

## Data model

### `lr.table.reservation`

A deliberately small, non-recurring booking attached to one physical table.

| Field | Type | Notes |
| --- | --- | --- |
| `table_id` | M2o `restaurant.table` | Required, `ondelete="cascade"`, indexed. |
| `partner_name` | Char | Required; defaults to `"Reserva"` from the RPC when blank. |
| `party_size` | Integer | Default 2, must be ≥ 1 through the RPC. |
| `start_at` / `end_at` | Datetime (naive UTC) | Both indexed; `end_at > start_at` enforced by constraint. |
| `phone`, `note` | Char / Text | *Manager-only* on the wire: blanked for non-managers in `lr_reservations_data`. |
| `state` | Selection | `reserved` → `seated` / `cancelled` / `no_show`. |
| `order_id` | M2o `pos.order` | Set when the reservation is seated; `ondelete="set null"`. |
| `created_by` | M2o `res.users` | Current user by default. |
| `company_id` | M2o `res.company` | Required, indexed; drives the multi-company `ir.rule`. |

### Fields contributed to `restaurant.table`

Reservations:

* `lr_reservation_ids` — the table's reservations (One2many).
* `lr_reservation_state`, `lr_reservation_label` (`"HH:MM · Np · Nombre"` in the *user's* timezone),
  `lr_reservation_party_size` — computed by `_compute_lr_reservation` from `_lr_active_reservation`.
* The three computed fields are appended to `_load_pos_data_fields`, so the POS tile receives them on
  session load.

Operational floor state (`table_state.py`):

* `lr_floor_state` — `check_requested` (Cuenta pedida), `cleaning` (Por limpiar), `blocked`
  (Bloqueada), `abandoned` (Se fue sin pagar). Indexed, `copy=False`.
* `lr_floor_state_since`, `lr_floor_state_user_id`, `lr_floor_state_note` — when/who/why.
* `lr_attention_min` — default **45**; minutes since the oldest open check after which the table is
  painted as *Demorada*.

### Fields contributed to `pos.config`

`lr_can_manage_tables` — computed mirror of `self.env.user.lr_is_pos_manager()`, appended to
`_load_pos_data_fields` only when the core list is non-empty. **Gotcha:** `pos.config` does not
declare a field list, and an empty list means "all fields" to `pos.load.mixin`; injecting a single
field into an empty list would strip `use_pricelist` and friends and break the POS boot. The code
returns the empty list unchanged.

## The 1-hour visibility window

`LR_RESERVATION_WINDOW = timedelta(hours=1)` is the single source of truth for "this reservation is
in force right now", shared with the order lifecycle:

```python
state == "reserved" and start_at <= now + 1h and end_at >= now
```

Consequences:

* A reservation for later today does **not** paint the tile as *Reservada*, and does **not** get
  seated when a check is opened on that table hours early.
* The same window is reused by `pos.order.create` (imported from
  `la_recaida_pos_ops.models.reservation`), so the tile and the seating behaviour can never
  disagree.
* Because the window is short, the data loaded at session start ages quickly — the agenda card in
  `la_recaida_branding` re-fetches `lr_reservations_data` every 120 s and patches the
  `restaurant.table` records in the local registry.

## Reservation lifecycle

```mermaid
stateDiagram-v2
    [*] --> reserved: lr_reservation_create
    reserved --> seated: pos.order.create matches the window
    reserved --> cancelled: action_cancel (manager)
    reserved --> no_show: action_no_show (manager)
    seated --> cancelled: order cancelled or unlinked
    cancelled --> [*]
    no_show --> [*]
```

Rules enforced on the way in:

* **Overlap** — `_lr_assert_slot_free` rejects a new slot when another `reserved`/`seated`
  reservation of the same table intersects it (`start_at < other.end_at AND end_at > other.start_at`).
  Invoked by the `create()` override *and* re-checked by the `@api.constrains` `_check_overlap`.
* **Table preconditions** (in `create()`): the table must exist, must **not** be
  `lr_floor_state == "blocked"`, and must have **no open draft `pos.order`**.
* **Manager-only transitions** — cancelling and marking a no-show call `_lr_require_manager()`.
* Every transition logs to `lr.pos.operation`: `reservation_create`, `reservation_seat`,
  `reservation_cancel`, `reservation_no_show` (see
  [la_recaida_pos_ops_operation_audit](la_recaida_pos_ops_operation_audit.md)).

### RPC surface on `pos.config`

| Method | Authority | Behaviour |
| --- | --- | --- |
| `lr_reservations_data(config_id)` | POS user | Returns `{tables, reservations, can_manage}` for the config's floors and company. `phone`/`note` are blanked unless the caller is a manager. `reservations` only lists `reserved`/`seated`. |
| `lr_reservation_create(config_id, table_id, vals)` | **Manager** | Validates the table belongs to the config's floors and is active, applies defaults (`duration` 90 min, `party_size` 2), enforces `15 <= duration <= 720` minutes and `party_size >= 1`, checks the slot, creates and logs. Returns the new id. |
| `lr_reservation_cancel(config_id, reservation_id)` | **Manager** | Company-scoped lookup then `action_cancel()`. |
| `lr_reservation_no_show(config_id, reservation_id)` | **Manager** | Company-scoped lookup then `action_no_show()`. |

Argument hardening is centralised in the private helpers reused by `table_state.py`:
`_lr_reservation_config` (int coercion, `exists()`, company in `self.env.companies`),
`_lr_reservation_int` (rejects `bool`, `None`, non-finite and non-integral floats),
`_lr_reservation_id` (also requires `> 0`) and `_lr_reservation_parse_start`.

**Datetime contract** — `_lr_reservation_parse_start` accepts ISO-8601, treats a bare `Z` as UTC
(never as the user's timezone), interprets a naive string in `self.env.user.tz`, and always returns
**naive UTC** for the `Datetime` column. An empty value means "truncate local now to the minute".

## Floor state machine

```mermaid
stateDiagram-v2
    [*] --> free
    free --> cleaning: lr_table_set_state (no open checks)
    free --> blocked: lr_table_set_state (manager only)
    free --> check_requested: lr_table_set_state (requires open check)
    check_requested --> free: order paid/cancelled/unlinked with no drafts left
    cleaning --> free: lr_table_set_state(state=false)
    blocked --> free: lr_table_set_state(state=false) (manager only)
    check_requested --> abandoned: lr_table_mark_abandoned (manager, cancels checks)
    free --> abandoned: lr_table_mark_abandoned (manager, cancels checks)
    abandoned --> free: lr_table_set_state(state=false)
```

Validation performed by `pos.config.lr_table_set_state`:

1. Table must exist, be active, have an active floor and belong to the config's `floor_ids`.
2. An unknown state string is a `UserError`.
3. `blocked` — both *setting* and *clearing* it — requires manager rights (`AccessError`).
4. `cleaning` and `blocked` require the table to have **no** open draft check.
5. `check_requested` requires an open draft check.
6. `abandoned` is refused here on purpose: abandonment cancels orders and must go through the
   dedicated RPC.
7. Setting the state it already has is a no-op that returns `True` **without** logging; clearing it
   calls `_lr_clear_floor_state`, which logs `table_state_clear` per table.
8. A successful set writes `lr_floor_state_since` (now) and `lr_floor_state_user_id`, then logs
   `table_check_requested`, `table_cleaning`, `table_blocked` via `LR_TABLE_STATE_OPERATIONS`.

`check_requested` **auto-expires**: `pos.order.write`/`unlink` call
`table_id._lr_clear_check_requested()`, which clears the state (logging `table_state_clear · cobrada`)
once the table has no remaining draft check. This is how the tile returns to *Disponible* after
payment without staff intervention.

### "Se fue sin pagar" (walkout)

`pos.config.lr_table_mark_abandoned(config_id, table_id, reason=False)` is manager-only and needs at
least one open draft check. It never deletes: each draft order is written with
`lr_abandoned=True`, `lr_abandon_reason` and `state="cancel"`, one `table_abandoned` operation is
logged per order (with `source_order_id`, `reason` and a `"Mesa N · motivo"` payload), and the table
is left in `lr_floor_state="abandoned"` until someone releases it. The state is written with
`sudo()` and therefore bypasses the `lr_table_set_state` guards — intentional, since the cancellation
of the checks is the actual gate.

Because the server cancels orders that the browser still holds as drafts, the client
(`lrMarkAbandoned`) calls `pos.data.resetIndexedDB()` and reloads the window so the cancelled checks
are not resurrected on the next sync.

## Client-side floor plan (OWL patch)

`floor_reservation.js` patches `FloorPlan` from `@pos_restaurant` rather than forking it; the tile
template calls into these new methods, and only the tile *information* changes.

```mermaid
flowchart TB
    T["floor_screen_element tile"] --> S["lrTableStatus(table)"]
    T --> D["lrTableDot(table)"]
    T --> L["lrTableMeta(table)"]
    T --> V["lrTableTotal(table)"]
    T --> C["lrTableChecks(table)"]
    D --> DL{"lrTableDelayed?"}
    DL -->|"yes"| RD["lr-dot-delayed"]
    DL -->|"no"| MAP["state → lr-dot-check / cleaning /<br/>blocked / abandoned / reserved / free / busy"]
    S -->|"priority"| PRIO["lr_floor_state &gt; open checks &gt; reservada &gt; Disponible"]
```

* **`lrTableStatus`** resolves the label with a strict precedence: `blocked` → `cleaning` →
  `check_requested` → `abandoned` → has open checks → `Ocupada` → `reserved` → `Disponible`.
  The operational state deliberately wins over occupancy, so an occupied table can still show
  *Cuenta pedida* and a blocked table is never "occupied".
* **`lrTableChecks`** builds the sorted list of open checks (label, total, state), giving the
  multi-check tables introduced by
  [la_recaida_pos_ops_split_check](la_recaida_pos_ops_split_check.md) their per-check rows.
* **`lrTableOpenedAt` / `lrTableElapsedMin`** pick the *oldest* signal: the earliest
  `lr_opened_at` (falling back to `date_order` for orders created before
  `migrations/20.0.1.5.0/backfill_opened_at.py` ran) among the open checks, or `lr_floor_state_since`
  when there are none — so *Por limpiar* runs its own clock.
* **`lrTableDelayed`** compares elapsed minutes against `lr_attention_min` (default 45) and only
  applies when the table actually has open checks.
* **`lrTableDot`** is the traffic light: delayed beats every other colour; otherwise the status maps
  to a `lr-dot-*` class styled in `table_status.css`.
* **Shared clock** — `setup()` starts a `proxy({now: Date.now()})` refreshed every 30 s and clears
  the interval in `onWillDestroy`, so the elapsed label re-renders without waiting for an order
  update.
* **`lrSaveTablePosition` / `mergeOrder` override** — dragging a table to empty space now saves the
  position through `floorPlanStore.updateElement` + `save()`, while dropping it onto another table
  still falls through to `super.mergeOrder` (native table merge). This is the only floor *editing*
  open to every station, without the full floor editor.
* **`lrSetTableState`** calls `pos.config.lr_table_set_state` and mutates the local
  `restaurant.table` record, writing `lr_floor_state_since` through **`lrRawNow()`** — a
  `"YYYY-MM-DD HH:MM:SS"` UTC string. POS `Datetime` fields reject ISO strings with `T`/`Z`, which
  would break reactivity. A `lrStateBusy` flag prevents concurrent state calls.
* **`PosStore.setTableFromUi`** is patched to refuse opening a table whose `lr_floor_state` is
  `blocked`, showing a warning instead; a manager must release it first.

## Key flows

### Creating a reservation from the agenda

```mermaid
sequenceDiagram
    participant U as Mesero / encargado
    participant AG as LrSalonAgenda
    participant FP as FloorPlan patch
    participant PC as pos.config
    participant R as lr.table.reservation
    participant OP as lr.pos.operation

    U->>AG: nueva reserva (mesa, hora, comensales)
    AG->>PC: orm.call lr_reservation_create(config_id, table_id, vals)
    PC->>PC: _lr_reservation_config, manager check, id/int coercion
    PC->>PC: _lr_reservation_parse_start → naive UTC
    PC->>R: _lr_assert_slot_free(table, start, end)
    R-->>PC: ValidationError si se solapa
    PC->>R: create
    R->>OP: log reservation_create
    PC-->>AG: reservation_id
    AG->>PC: lr_reservations_data (refresco 120 s)
    PC-->>AG: tables + reservations
    AG->>FP: aplica lr_reservation_state / label / party_size
```

### Seating a reservation when the check is opened

```mermaid
sequenceDiagram
    participant W as Mesero
    participant POS as POS client
    participant O as pos.order
    participant R as lr.table.reservation
    participant OP as lr.pos.operation

    W->>POS: abre mesa
    POS->>O: create (state=draft, table_id, company)
    O->>R: search state=reserved, order_id=false, start_at within window, end_at not past
    alt reserva en curso
        O->>O: customer_count = party_size (si venía vacío)
        O->>R: sudo().write state=seated, order_id
        O->>OP: log reservation_seat
    else sin reserva
        O->>O: la cuenta queda como walk-in
    end
    Note over O,R: Si la orden se cancela o se borra, la reserva sentada pasa a cancelled
```

The `sudo()` writes are mandatory: the cashier syncing the order has only *read* on
`lr.table.reservation` (see `security/ir.access.csv`), and the seating was already validated against
the table and company of the order.

## Security and permissions

* `security/ir.access.csv`: `lr.table.reservation` is **read-only** for `point_of_sale.group_pos_user`
  and full CRUD for `point_of_sale.group_pos_manager`; `lr.pos.operation` is manager CRUD.
* `security/la_recaida_pos_ops_security.xml`: multi-company record rules on the reservation,
  operation and notice models (`company_id in company_ids + [False]`).
* Manager authority is **never redefined here**: every check delegates to
  `res.users.lr_is_pos_manager()`, the single source of truth defined in `la_recaida_branding`
  (`point_of_sale.group_pos_manager` or `base.group_system`). See
  [la_recaida_branding_addon_catalog_backoffice](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_catalog_backoffice.md).
* The UI is not a barrier: every RPC re-validates the manager group, the config's company, the
  table's floor membership and every numeric/id argument server-side.
* `pos.config._lr_reservation_config` rejects ids outside `self.env.companies`, which prevents
  cross-company probing through the POS RPC.

## Cross-module integration

| Module | Interaction |
| --- | --- |
| [la_recaida_pos_ops_order_lifecycle](la_recaida_pos_ops_order_lifecycle.md) | `pos.order.create`/`write`/`unlink` seat and cancel reservations, and call `_lr_clear_check_requested()`. `lr_opened_at`/`lr_closed_at`/`lr_abandoned` live there; the tile clock here depends on them. `LR_RESERVATION_WINDOW` is imported from `reservation.py`. |
| [la_recaida_pos_ops_operation_audit](la_recaida_pos_ops_operation_audit.md) | Every reservation and table-state transition logs to `lr.pos.operation`, including the `reservation_*` and `table_*` operation types. |
| [la_recaida_pos_ops_split_check](la_recaida_pos_ops_split_check.md) | A table can carry several open checks; `lrTableChecks` and `lrTableTotal` render them, and `lr_attention_min` timing uses the oldest of them. |
| [la_recaida_branding_addon_pos_shell](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_pos_shell.md) | The salon agenda (`LrSalonAgenda`) and the tile template (`lr-table-statusline`, `lr-table-actions`) live in `la_recaida_branding`; this module feeds them through `lr_reservations_data` and the `FloorPlan` patch. `lrNotifyError` is imported from `@la_recaida_branding/js/notify`. |
| [pos_administration_and_configuration](../../pos_administration_and_configuration.md) | `restaurant.table` and `pos.config` are owned by `pos_restaurant`; `la_recaida_pos_config` governs per-config toggles and menu scheduling. |
| [inventory_management_and_kitchen_fulfillment](../../inventory_management_and_kitchen_fulfillment.md) | Cancelling the checks of an abandoned table propagates a `lr_kds_event = cancel` to the kitchen board (`la_recaida_kds`). |

## Operational notes and gotchas

* **`create()` and the POS payload.** The POS serialises *missing* values as `false`, not as absent.
  The same trap that affects `lr_order_type` applies to reservation dates: the RPC path always goes
  through `lr_reservation_create`, which parses and defaults the datetimes, so a raw ORM `create()`
  from the client is never accepted.
* **Datetime format in the browser.** POS `Datetime` fields must be written as
  `"YYYY-MM-DD HH:MM:SS"` UTC; use `lrRawNow()` for any client-side timestamp write.
* **Overlap ignores history.** Only `reserved` and `seated` block a slot; `cancelled` and `no_show`
  free it immediately, so a table can be re-booked for the same hour.
* **A blocked table is a hard stop**: it refuses new reservations (`create()` and
  `lr_reservation_create`), and `PosStore.setTableFromUi` refuses to open a check on it.
* **`lr_attention_min` counts only tables with open checks**; `cleaning` and other states without
  checks never turn red, they only keep their own clock.
* **`_load_pos_data_fields` on `pos.config`** must keep returning the empty list untouched (see the
  `lr_can_manage_tables` note above).
