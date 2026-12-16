# KDS Line Lifecycle (`la_recaida_kds_addon_line_lifecycle`)

The **line lifecycle** module is the model layer of the `la_recaida_kds` add-on. It owns everything that
happens to a `pos.order.line` **from the moment the POS sends the order to a station until the station
delivers it**, plus the two adjacent lifecycles that feed it:

* how a line is **routed** to a station (`bar` / `kitchen`) from its product's POS categories,
* when a line is **"sent"** to the station (`kds_sent_at`) — on creation, on course firing, or on a
  quantity increase,
* the **preparation state machine** (`new → preparing → ready → done`) driven exclusively by the KDS,
* the **ticket variant** (`lr_kds_event`) that tells the station whether what it is looking at is a new
  ticket, an add-on, a partial cancellation or a cancelled ticket,
* the **server-side write guards** that stop a POS client from faking any of the above.

The HTTP board, the customer pickup screen, the ESC/POS printer queue and the add-on manifest live in
sibling pages — see [KDS board & HTTP controller](la_recaida_kds_addon_kds_board_http.md) and
[printer queue](la_recaida_kds_addon_printer_queue.md). Read this page together with the
[parent add-on overview](../la_recaida_kds_addon.md).

---

## 1. Component inventory

| File | Component | Role |
| --- | --- | --- |
| `extra-addons/la_recaida_kds/models/__init__.py` | module loader | Imports all six model modules; declares the loading order (lifecycle models before the printer queue). |
| `extra-addons/la_recaida_kds/models/pos_category.py` | `PosCategory` | Adds `kds_station` to `pos.category` — the routing source of truth (`bar` / `kitchen` / `none`). |
| `extra-addons/la_recaida_kds/models/pos_order_line.py` | `PosOrderLine` | The core of this module: KDS fields, station computation, visibility predicates, state transitions, ticket variants, print dispatch, and access guards. |
| `extra-addons/la_recaida_kds/models/pos_order.py` | `PosOrder` | Propagates an order cancellation into `lr_kds_event = "cancel"` for lines already sent and not yet delivered. |
| `extra-addons/la_recaida_kds/models/restaurant_order_course.py` | `RestaurantOrderCourse` | Fires a course with a row lock and sends (and prints) only the lines that had not been sent yet. |

Model files are registered from `models/__init__.py`:

```python
from . import pos_category
from . import pos_order
from . import pos_order_line
from . import restaurant_order_course
from . import kds_printer
from . import kds_print_job
```

The add-on manifest (`extra-addons/la_recaida_kds/__manifest__.py`, version `20.0.1.6.0`) depends on
`point_of_sale` and `pos_restaurant`, and is the file that injects `kds_station` into the
`pos.category` form and list views (`views/pos_category_views.xml`).

---

## 2. Architecture

```mermaid
flowchart TD
    CAT["pos.category.kds_station (PosCategory)"]
    PROD["product.product.pos_categ_ids"]
    LINE["pos.order.line (PosOrderLine)"]
    ORDER["pos.order (PosOrder)"]
    COURSE["restaurant.order.course (RestaurantOrderCourse)"]
    CTL["KdsController /kds/data, /kds/set"]
    PRN["kds.printer._queue_ticket"]
    INV["la_recaida_inventory: recipe consumption"]
    OPS["la_recaida_pos_ops: delete sent line"]
    POS["POS frontend (_load_pos_data_fields)"]

    CAT --> PROD
    PROD -->|"_compute_kds_station"| LINE
    LINE -->|"_kds_board_lines / _kds_visible"| CTL
    ORDER -->|"state = cancel -> lr_kds_event = cancel"| LINE
    COURSE -->|"write fired = True -> kds_sent_at"| LINE
    LINE -->|"_kds_print (grouped by order + station)"| PRN
    CTL -->|"kds_set_state"| LINE
    LINE -->|"kds_state transitions"| INV
    LINE -->|"kds_sent_at read"| OPS
    LINE -->|"kds_sent_at, kds_station"| POS
```

Key structural decisions:

* **The line is the aggregate root of the kitchen flow.** Courses and orders only *trigger* transitions;
  every piece of state (`kds_state`, `kds_sent_at`, `lr_kds_event`, the four timestamps) lives on
  `pos.order.line`, indexed for querying.
* **Station resolution is a stored compute** on the line, derived from
  `product_id.pos_categ_ids.kds_station`, with `kitchen` winning over `bar` when a product belongs to
  categories of both stations, and `False` when no category is routed.
* **The sentinel `_LR_KDS_INTERNAL`** (`object()` module constant, compared by identity in
  `env.context`) is the single privilege channel used by every internal write. Because a POS client can
  only send JSON-serialisable values, identity comparison against a module-level object cannot be forged
  over RPC.

---

## 3. Data model

Fields contributed to `pos.order.line`:

| Field | Type | Notes |
| --- | --- | --- |
| `kds_station` | Selection `bar`/`kitchen` | Computed, stored, indexed from `product_id.pos_categ_ids.kds_station`. |
| `kds_state` | Selection `new`/`preparing`/`ready`/`done` | Default `new`, indexed, `copy=False`. Drives board columns. |
| `kds_sent_at` | Datetime | Set when the line is first sent to the station. `copy=False`. Guarded against client writes. |
| `lr_kds_event` | Selection `new`/`modified`/`partial_cancel`/`cancel` | Ticket variant, default `new`, indexed, `copy=False`. |
| `lr_kds_confirmed_at` | Datetime | Set when the station confirms a `partial_cancel`/`cancel` ticket by marking it `done`. |
| `kds_started_at` / `kds_ready_at` / `kds_done_at` | Datetime | Timestamp per state, written by `kds_set_state`. |

Fields contributed to `pos.category`:

| Field | Type | Notes |
| --- | --- | --- |
| `kds_station` | Selection `bar`/`kitchen`/`none` | Default `bar`. `none` means "no comanda" (not routed to any station). |

### Fields exposed to the POS frontend

`_load_pos_data_fields` appends `kds_sent_at` and `kds_station` to the standard line payload. The POS UI
needs them for two decisions: blocking a change of order type once the check has already been sent to a
station, and telling whether anything is still pending to be sent. The technical KDS fields
(`kds_state`, the timestamps, `lr_kds_event`) are deliberately **not** added — the board reads them through
the `/kds/data` controller instead.

---

## 4. Station routing

```mermaid
flowchart TD
    A["line.product_id.pos_categ_ids"] --> B["mapped('kds_station')"]
    B --> C{"'kitchen' in stations?"}
    C -->|yes| D["kds_station = kitchen"]
    C -->|no| E{"'bar' in stations?"}
    E -->|yes| F["kds_station = bar"]
    E -->|no| G["kds_station = False (no comanda)"]
```

`_compute_kds_station` depends on `product_id.pos_categ_ids.kds_station`, so re-tagging a category in the
backoffice re-routes future tickets. A category set to `none` contributes no station; a product with no
routed category yields `kds_station = False` and is never printed nor shown on a board.

`kds_station` is also consumed **outside** the add-on by the inventory module to pick the source stock
location (`bar` → bar location, `kitchen` → kitchen location) — see
[recipe consumption and stock integration](../la_recaida_inventory_addon/recipe_consumption_and_stock_integration.md).

---

## 5. Lifecycle: preparation state machine

```mermaid
stateDiagram-v2
    [*] --> new: create marks kds_sent_at
    new --> preparing: kds_set_state preparing
    preparing --> ready: kds_set_state ready
    ready --> done: kds_set_state done
    new --> new: recall resets kds_sent_at and timestamps
    preparing --> new: recall
    ready --> new: recall
    done --> [*]
```

`kds_set_state(state)` is `@api.private`: it is the **only** sanctioned writer of `kds_state`, and it is
called from the HTTP endpoint `/kds/set` (see [KDS board & HTTP controller](la_recaida_kds_addon_kds_board_http.md)).
Per state it writes:

| Target state | Fields written |
| --- | --- |
| `preparing` | `kds_state`, `kds_started_at` (first time only — `line.kds_started_at or now`) |
| `ready` | `kds_state`, `kds_ready_at = now` |
| `done` | `kds_state`, `kds_done_at = now`, and `lr_kds_confirmed_at = now` **only** when the ticket variant was `partial_cancel` or `cancel` (the station acknowledging a red ticket) |
| `new` | `kds_state`, plus a full reset: `kds_sent_at = now`, `kds_started_at = kds_ready_at = kds_done_at = False`, `lr_kds_event = "new"`, `lr_kds_confirmed_at = False`. This is the "recall" path that puts the ticket back on the board. |

Every write inside `kds_set_state` carries the `lr_kds_internal=_LR_KDS_INTERNAL` context so the write
guards described in §9 allow it.

> Downstream hooks: `la_recaida_inventory` overrides `kds_set_state` to consume ingredients on the
> `preparing` transition and to reverse consumption when a line is recalled from `preparing`/`ready` to
> `new`; failures there are logged and never block the KDS transition.

---

## 6. What gets sent, and when

### 6.1 Visibility predicates

| Method | Meaning |
| --- | --- |
| `_kds_prep_ready()` | The line is *ticket material*: it has an order, a station, `qty > 0`, the order is not a refund, and its course (if any) is already `fired`. |
| `_kds_visible()` | The line *lives on the board*: `_kds_prep_ready()`, order not cancelled, `kds_state != done`, and `kds_sent_at` set. |
| `_kds_visible_lines()` | `self.filtered(...)` over `_kds_visible()`; used as the chokepoint before printing and before state syncs. |
| `_kds_board_lines(station)` | Search for the current board: `kds_station = station`, `kds_state in (new, preparing, ready)`, `order_id.session_id.state = opened`, ordered by `id`, limited to 300, then filtered by `_kds_visible()`. |

Payment is explicitly **not** part of visibility: paying a check neither sends the ticket nor marks it
delivered.

### 6.2 Creation — automatic send

```mermaid
sequenceDiagram
    participant POS as POS frontend
    participant LINE as pos.order.line
    participant ORD as pos.order
    participant PRN as kds.printer

    POS->>LINE: create(vals_list) on send or pay
    LINE->>LINE: default name from product.display_name
    LINE->>LINE: super().create
    LINE->>LINE: pending = lines with no kds_sent_at and _kds_prep_ready()
    LINE->>ORD: group pending by order
    LINE->>LINE: already_sent = other lines of the order with kds_sent_at
    LINE->>LINE: write kds_sent_at = now, lr_kds_event = modified if already_sent else new
    LINE->>PRN: _kds_visible_lines()._kds_print()
```

Notes:

* A line with `kds_station = False`, `qty <= 0`, a refund order or a **not yet fired course** is *not*
  marked sent at creation — it waits for the course to fire (§6.3).
* A line added to a check that already had a sent ticket is flagged `modified` instead of `new`, so the
  station knows it is an add-on to what it is already preparing.
* `qty_by_line` is never used here, so the full remaining quantity is printed.
* `lr_skip_kds_print` in the context suppresses the print dispatch (used by internal flows that will
  print explicitly later).

### 6.3 Course firing

`RestaurantOrderCourse.write` intercepts `fired=True`:

```mermaid
sequenceDiagram
    participant WAITER as POS / waiter
    participant CRS as restaurant.order.course
    participant DB as PostgreSQL
    participant LINE as pos.order.line
    participant PRN as kds.printer

    WAITER->>CRS: write({fired: True})
    CRS->>DB: flush fired, SELECT ... FOR UPDATE on the course ids
    CRS->>CRS: invalidate fired and recompute to_fire = courses with fired False
    CRS->>CRS: super().write(vals)
    CRS->>LINE: pending = line_ids not done and not kds_sent_at
    CRS->>LINE: write kds_sent_at = now (internal context)
    CRS->>PRN: pending._kds_visible_lines()._kds_print()
```

`_lr_lock_courses()` exists to close a concurrency window: without the `SELECT ... FOR UPDATE`, two
concurrent requests would both read `fired = False` (the filter is evaluated before the `UPDATE`) and
print the ticket twice. Re-writing `fired = True` on an already-fired course is a no-op for ticket
purposes — `to_fire` is empty, so nothing is re-sent or re-printed.

---

## 7. Ticket variants (`lr_kds_event`)

| Variant | Set by | Meaning for the station |
| --- | --- | --- |
| `new` | `create` (no prior sent line in the order), `kds_set_state("new")` | First ticket for these products. |
| `modified` | `create` (order already had a sent line), `write` when `qty` **increases** on a visible line | Add-on to a ticket already in preparation; a delta ticket is printed. |
| `partial_cancel` | `_lr_flag_partial_cancel`, triggered by `unlink` of a sent line or by `qty` **decreasing** | The item was removed or reduced — the station must confirm by marking the ticket `done`. |
| `cancel` | `PosOrder.write` when `state = cancel` | The whole check was cancelled; the ticket stays visible so the station confirms it is not preparing it, and for reporting. |

The board aggregates the variant per ticket using `EVENT_RANK` and shows the strongest one (see
[KDS board & HTTP controller](la_recaida_kds_addon_kds_board_http.md)).

### 7.1 Partial cancellation on quantity decrease or line deletion

```mermaid
flowchart TD
    A["write with qty"] --> B["previous_qty captured before super()"]
    B --> C["super().write(vals)"]
    C --> D{"line sent and kds_state != done?"}
    D -->|no| Z["end"]
    D -->|yes| E{"line.qty < previous_qty?"}
    E -->|yes| F["_lr_flag_partial_cancel(order_id, station)"]
    E -->|no| G{"line visible and qty increased?"}
    G -->|yes| H["lr_kds_event = modified + delta print"]
    G -->|no| Z
    F --> Z
    H --> Z
```

* `_lr_flag_partial_cancel(order_id, station)` searches **all live lines** of that order and station
  (`kds_sent_at` set, `kds_state != done`) and marks them `partial_cancel`. The deleted line no longer
  exists — what the kitchen sees is the *remaining* ticket, in red, until confirmed.
* `unlink` collects the `(order_id, station)` pairs of the removed sent lines **before** deleting them,
  then flags each pair afterwards.
* A quantity increase prints a **delta ticket only**: `_kds_print(qty_by_line={line.id: delta})`. The
  printer layer renders it with an `AGREGADO` suffix and wraps quantities using the delta rather than the
  full line quantity ([printer queue](la_recaida_kds_addon_printer_queue.md)).

### 7.2 Order cancellation

`PosOrder.write` reacts to `state = cancel`: lines with `kds_sent_at` set and `kds_state != done` are
written with `lr_kds_event = "cancel"` under the internal context. The guard
`env.context.get("lr_kds_internal") is not _LR_KDS_INTERNAL` prevents infinite recursion when the nested
line write goes back through the order. The inventory module listens to this exact write to register
cancellation waste for already-consumed ingredients.

---

## 8. Printing dispatch

`_kds_print(qty_by_line=None)` groups the given lines by `(order, station)` and calls
`env["kds.printer"]._queue_ticket(...)` once per group. The whole body is wrapped in a bare
`try/except` that only logs: **a printer problem can never break ticket creation or course firing.**
Printer selection (station, active, auto-print, company, floor/table scope), payload rendering and the
post-commit dispatch belong to [printer queue](la_recaida_kds_addon_printer_queue.md).

---

## 9. Write guards

Two guards run at the top of `PosOrderLine.write`:

| Guard | Fields | Rejected when |
| --- | --- | --- |
| `_lr_check_kds_sent_write` | `kds_sent_at` | The incoming value differs from the stored one and the caller is neither `sudo()`, `uid == 1`, nor using the internal sentinel. Raises `AccessError`: *"El envio a estacion solo puede cambiarlo el servidor."* |
| `_lr_check_kds_technical_write` | `_LR_KDS_TECHNICAL` = `kds_state`, `kds_started_at`, `kds_ready_at`, `kds_done_at`, `lr_kds_event`, `lr_kds_confirmed_at` | Any client write. The board changes state only through `kds_set_state`, never through a direct `write`. Raises `AccessError`: *"El estado de la comanda solo puede cambiarlo la estacion."* |

Rationale: the POS frontend legitimately *reads* `kds_sent_at`, and the board *reads* the whole state,
but a crafted RPC must not be able to mark a line `done` (removing it from the board without preparing
it) or clear `kds_sent_at` (masking the fact that a ticket was already printed). Writing the same value
already stored is allowed, which keeps idempotent syncs working.

> The same identity-sentinel pattern is used by `la_recaida_inventory` for its technical consumption
> fields, so both guards behave consistently.

---

## 10. Cross-module touch points

| Consumer | Interaction | Where documented |
| --- | --- | --- |
| `la_recaida_kds` HTTP board | `_kds_board_lines`, `_kds_visible`, `kds_set_state`, `lr_kds_event` | [KDS board & HTTP controller](la_recaida_kds_addon_kds_board_http.md) |
| `la_recaida_kds` printer queue | `_kds_print` → `kds.printer._queue_ticket` | [printer queue](la_recaida_kds_addon_printer_queue.md) |
| `la_recaida_inventory` | Reads `kds_station` for the source location; hooks `kds_set_state` to consume on `preparing` and reverse on recall; reacts to `lr_kds_event = cancel` and to `qty` changes | [recipe consumption and stock integration](../la_recaida_inventory_addon/recipe_consumption_and_stock_integration.md) |
| `la_recaida_pos_ops` | Requires a manager capability, a reason and PIN approval to unlink a line with `kds_sent_at`; logs `delete_sent_line` in `lr.pos.operation` | [order lifecycle](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon/la_recaida_pos_ops_order_lifecycle.md) |
| `la_recaida_employees` | Actor/approver identity and capabilities used by the deletion guard above | [employee add-on overview](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md) |
| POS frontend | Consumes `kds_sent_at` / `kds_station` from `_load_pos_data_fields` | [branding add-on pos shell](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_pos_shell.md) |

```mermaid
flowchart LR
    subgraph KDS["la_recaida_kds line lifecycle"]
        L["pos.order.line"]
        O["pos.order"]
        C["restaurant.order.course"]
    end
    INV["la_recaida_inventory"] -->|"override kds_set_state"| L
    OPS["la_recaida_pos_ops"] -->|"unlink guard on kds_sent_at"| L
    EMP["la_recaida_employees"] -->|"capability and PIN approval"| OPS
    L -->|"kds_station, qty"| INV
    L -->|"lr_kds_event = cancel"| INV
```

---

## 11. Testing and operations

* QA E2E for the board lives in the Playwright suite: `npm run test:kds` in `qa/package.json`
  (`playwright test specs/kds.spec.mjs`). The suite is read-oriented by default; write scenarios live
  behind `QA_ALLOW_WRITES=1`.
* Everything in this module is server-side model code loaded at add-on install/upgrade; there are no
  migrations in `la_recaida_kds`'s manifest data list, so a schema change to the KDS fields requires a
  module upgrade that will recompute the stored `kds_station` column.
* The order of files in `models/__init__.py` matters for import hygiene only: `pos_order.py` and
  `restaurant_order_course.py` both import the `_LR_KDS_INTERNAL` sentinel from `pos_order_line.py`.

---

## 12. Design notes and known boundaries

* **Payment independence** — a ticket is produced by *sending* the order, not by paying it. Counter sales
  without a table are prepared too; `_kds_pickup_data` labels untabled orders with
  `floating_order_name`, then the order name, then `Mostrador`.
* **Grouping is per table + course** for the board (see the controller page) but per `(order, station)`
  for printing; the two views intentionally differ so a table with several checks still produces one
  kitchen ticket but one print job per check.
* **`_kds_board_lines` caps at 300 rows** ordered by `id`; a station with a backlog larger than that sees
  only the oldest rows.
* **Recalls reset event state**: `kds_set_state("new")` clears the preparation timestamps and any
  `partial_cancel`/`cancel` variant, re-printing is *not* triggered by the recall itself (no
  `_kds_print` call in `kds_set_state`).
* **No stock or audit side effects here** — this module only stores state and timestamps; consumption,
  waste and operational logging are the responsibility of the inventory and operations add-ons.
