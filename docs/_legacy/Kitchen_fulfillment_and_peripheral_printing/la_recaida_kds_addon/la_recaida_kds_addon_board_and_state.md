# KDS Board and Comanda State (`la_recaida_kds` — board & state)

Backend half of the **La Recaída KDS** addon (`extra-addons/la_recaida_kds`, version `20.0.1.6.0`, depends on `point_of_sale` + `pos_restaurant`). This page documents the *comanda* (kitchen/bar ticket) lifecycle and the data that feeds the bar and kitchen boards: station routing, the send-to-station event, the `new → preparing → ready → done` state machine, cancellation and recall semantics, the server-only write guards, and the queries consumed by the screens and the pickup display.

Two sibling pages cover the other halves of the addon:

- Screens, HTML/JSON controllers, `/kds`, `/lr/pickup`, `/kds/cuenta` → [screens](la_recaida_kds_addon_screens.md)
- `kds.printer` / `kds.print.job`, ESC/POS payloads, retry cron → [printing](la_recaida_kds_addon_printing.md)

---

## 1. Purpose and design constraints

The addon answers one operational question: *what is still owed by the bar and the kitchen right now?* It does so with state stored **on `pos.order.line`** (not on a separate ticket model), which lets the board survive page reloads, POS syncs and split checks without a parallel data source.

Four rules shape every method in this module:

| Rule | Where it is enforced |
|---|---|
| **Payment and delivery are independent events.** Paying or closing an order never sends a comanda and never marks it delivered (invariant **I13**). | `_kds_visible()` ignores `order.state` except `cancel`; nothing in the module reacts to `state = paid` |
| **Sending to a station is idempotent.** Retries, double clicks or reconnects never duplicate a comanda (invariant **I14**). | `kds_sent_at` is the single source of truth; `create()` and `course.write()` only fill it when empty |
| **A dead printer never blocks the sale.** | `_kds_print()` swallows and logs any exception |
| **The KDS state is written by the server only.** A POS client cannot mark `done` over RPC to hide an unprepared item. | `_lr_check_kds_technical_write` / `_lr_check_kds_sent_write` |

These invariants are defined in `docs/pos-invariantes.md` (I13, I14, I15, I16).

---

## 2. Component map

```mermaid
flowchart TD
    subgraph addon["la_recaida_kds (backend)"]
        Cat["pos_category.py<br/>pos.category.kds_station"]
        Line["pos_order_line.py<br/>fields + guards + board queries"]
        Order["pos_order.py<br/>cancel -> lr_kds_event"]
        Course["restaurant_order_course.py<br/>course firing + row lock"]
        Printer["kds_printer.py<br/>_queue_ticket"]
        Job["kds_print_job.py<br/>persistent queue"]
    end

    subgraph consumers["Consumers"]
        Ctl["controllers/kds.py<br/>/kds/data, /lr/pickup/data"]
        FEPOS["POS frontend<br/>(pos_restaurant + la_recaida_branding)"]
        Ops["la_recaida_pos_ops<br/>split/combine checks"]
    end

    Cat --> Line
    Line --> Printer
    Course --> Line
    Order --> Line
    Printer --> Job
    Line --> Ctl
    Line --> FEPOS
    Ops --> Line
    Line -->|"_kds_print()"| Printer
```

| File | Responsibility in this page's scope |
|---|---|
| `models/pos_category.py` | Adds `kds_station` (`bar` / `kitchen` / `none`, default `bar`) to `pos.category` — the routing knob. |
| `models/pos_order_line.py` | All KDS fields, routing compute, visibility predicates, board query, state setter, write guards, difference printing. |
| `models/pos_order.py` | Turns order cancellation into a *cancel comanda* event instead of deleting board entries. |
| `models/restaurant_order_course.py` | Sends a course's lines only when the course is fired, serialised with a `FOR UPDATE` lock. |
| `__init__.py`, `models/__init__.py`, `__manifest__.py` | Registration and data files (`security/`, `views/`, `data/ir_cron_data.xml`). |

---

## 3. Data model

### 3.1 Routing: `pos.category.kds_station`

```python
kds_station = fields.Selection(
    [("bar", "Barra"), ("kitchen", "Cocina"), ("none", "Sin comanda")],
    default="bar",
)
```

`pos.order.line.kds_station` is a **stored compute** over the product's categories:

```python
@api.depends("product_id.pos_categ_ids.kds_station")
def _compute_kds_station(self):
    stations = line.product_id.pos_categ_ids.mapped("kds_station")
    if "kitchen" in stations:  line.kds_station = "kitchen"
    elif "bar" in stations:    line.kds_station = "bar"
    else:                      line.kds_station = False
```

Precedence rule: **kitchen wins over bar**, and a product whose categories are all `none` (or that has no POS category) gets `False` and therefore never reaches a board or a printer.

### 3.2 Fields on `pos.order.line`

| Field | Type | Notes |
|---|---|---|
| `kds_station` | Selection `bar`/`kitchen`, stored, indexed | Computed; not client-writable in practice (recomputed when categories change). |
| `kds_state` | Selection `new`/`preparing`/`ready`/`done`, default `new`, indexed, `copy=False` | The board column the line lives in. |
| `kds_sent_at` | Datetime, `copy=False` | Set once by the server when the line is sent to its station. This is the *only* send marker. |
| `lr_kds_event` | Selection `new`/`modified`/`partial_cancel`/`cancel`, default `new`, indexed | Ticket variant shown on the board and printed. |
| `lr_kds_confirmed_at` | Datetime | When the station acknowledged a `partial_cancel` / `cancel` event. |
| `kds_started_at` | Datetime | First time the line entered `preparing`. |
| `kds_ready_at` | Datetime | Time it became `ready`. |
| `kds_done_at` | Datetime | Time it was delivered — **never** the payment time. |

All six technical fields (`kds_state`, `kds_started_at`, `kds_ready_at`, `kds_done_at`, `lr_kds_event`, `lr_kds_confirmed_at`) are listed in `_LR_KDS_TECHNICAL` and are write-protected (see §6).

### 3.3 POS frontend contract

```python
def _load_pos_data_fields(self, config):
    return super()._load_pos_data_fields(config) + ["kds_sent_at", "kds_station"]
```

The POS data load ships `kds_sent_at` and `kds_station` to the browser so the frontend can (a) block changing the order type once something has been sent, and (b) decide whether anything is still pending to send. The branding shell consumes this (`static/src/js/comanda.js::changedSinceSend`, "Comanda enviada" disabled state) and `la_recaida_pos_ops` uses it to refuse deleting a sent line (`static/src/js/delete_sent_line.js::lrSentLines`).

---

## 4. Lifecycle: from order to board

### 4.1 Sequence — sending a comanda

```mermaid
sequenceDiagram
    autonumber
    participant POS as POS / backend
    participant Line as pos.order.line.create
    participant Guard as _kds_prep_ready / _kds_visible
    participant Print as _kds_print
    participant Q as kds.printer._queue_ticket
    participant Job as kds.print.job

    POS->>Line: create(vals_list)
    Line->>Line: fill name from product.display_name if missing
    Line->>Guard: pending = lines not sent and prep ready
    loop per order in pending
        Line->>Line: already_sent = other lines of the order with kds_sent_at
        Line->>Line: write kds_sent_at=now, lr_kds_event = modified if already_sent else new
    end
    Line->>Guard: lines._kds_visible_lines()
    Guard-->>Line: visible lines
    Line->>Print: _kds_print() unless context lr_skip_kds_print
    Print->>Q: group by (order, station) then _queue_ticket
    Q->>Job: create pending jobs + cr.postcommit dispatch
```

Key behaviours of `create()`:

- **No table required.** A counter/bar sale is prepared too (`test_bar_order_is_sent_without_table`). The comment in the code calls this out explicitly: the comanda does not depend on payment nor on the order having a table.
- **Modified vs new.** Lines added to a check that *already* had sent lines are flagged `lr_kds_event = "modified"`, so the station knows it is an addition, not a fresh order.
- **`name` fallback.** Odoo 20 POS payloads can arrive without `name`; the module fills it with the product `display_name` (or the translated `"Linea"`), which keeps printed tickets and the board readable.
- **Unfired courses are skipped.** A line whose `course_id` is not yet `fired` fails `_kds_prep_ready()`, so it is not marked sent on create — it will be sent when the course fires.

### 4.2 Sequence — firing a course

```mermaid
sequenceDiagram
    autonumber
    participant U as POS (fire course)
    participant C as restaurant.order.course.write
    participant DB as PostgreSQL
    participant L as pos.order.line

    U->>C: write({fired: True})
    C->>C: _lr_lock_courses()
    C->>DB: flush fired, SELECT id FOR UPDATE, invalidate
    C->>C: to_fire = courses with fired == False
    C->>C: super().write(vals) (fired + fired_date)
    C->>L: pending = to_fire.line_ids not done and not sent
    C->>L: write kds_sent_at = now (lr_kds_internal context)
    C->>L: pending._kds_visible_lines()._kds_print()
```

`_lr_lock_courses()` runs a `SELECT ... FOR UPDATE` on the course rows before reading `fired`. Without it, two concurrent requests both see `fired = False` and both print the comanda. Because `to_fire` is computed *after* the lock and *before* the write, repeating `fired = True` (or syncing unrelated course fields such as `index`) is a no-op: no resend, no reprint (`test_repeated_fire_does_not_resend_or_reprint`).

### 4.3 Quantity changes, deletions and cancellation

| Trigger | Code path | Effect |
|---|---|---|
| `qty` increased on a sent, not-done line | `write()` | `lr_kds_event = "modified"`, reprint **delta only** via `_kds_print(qty_by_line={line.id: new - old})` |
| `qty` decreased on a sent, not-done line | `write()` | all live lines of that order+station flagged `partial_cancel` |
| Line unlinked | `unlink()` | tickets collected *before* `super().unlink()`, then `_lr_flag_partial_cancel(order_id, station)` |
| Order set to `cancel` | `pos.order.write()` | sent and not-done lines get `lr_kds_event = "cancel"` |
| Station marks it `done` | `kds_set_state("done")` | `lr_kds_confirmed_at = now` if the event was a cancellation |

Emitted once per transaction: the partial-cancel flag applies to the *remaining* lines, because the deleted line no longer exists — the station sees the surviving ticket in red until it confirms. The delta reprint exists because printing `line.qty` again would duplicate everything already sent (`test_qty_increase_on_sent_line_prints_only_delta` asserts `1x`, never `3x`).

`pos.order.write()` guards itself with the internal context so the cascade does not trip the client-side write guards, and it deliberately leaves `lr_kds_event` untouched when the line is already `done` (`test_cancel_does_not_mark_delivered_line`).

---

## 5. State machine

```mermaid
stateDiagram-v2
    [*] --> new: line created and prep ready
    new --> preparing: station starts (kds_started_at)
    preparing --> ready: station marks ready (kds_ready_at)
    ready --> done: station confirms delivery (kds_done_at)
    new --> done: delivered without passing through prepare
    preparing --> done: delivered directly
    ready --> new: recall (kds_sent_at refreshed, timestamps cleared)
    done --> new: recall
    new --> [*]: order cancelled (lr_kds_event cancel, stays on board)
    preparing --> [*]: cancel or partial_cancel event
    ready --> [*]: cancel or partial_cancel event
    done --> [*]: disappears from the board
```

`kds_set_state(state)` is the only writer of the state machine:

- **Forward transitions** stamp their timestamp, keeping the first `kds_started_at` (`line.kds_started_at or now`) so re-entering `preparing` does not reset the elapsed-time clock.
- **`state = "new"` is the recall / retry path.** It rewrites `kds_sent_at = now`, clears `kds_started_at`, `kds_ready_at`, `kds_done_at`, `lr_kds_confirmed_at`, and resets `lr_kds_event` to `new`. This is why a recalled item does not look "already delivered" to the station.
- **`state = "done"` closes cancellation events** by stamping `lr_kds_confirmed_at`.
- The board columns are exactly `new`, `preparing`, `ready`; `done` is terminal and invisible.

Visibility predicates (`models/pos_order_line.py`):

```python
def _kds_prep_ready(self):     # is this line comanda material at all?
    return bool(order and self.kds_station and self.qty > 0
                and not order.is_refund
                and (not self.course_id or self.course_id.fired))

def _kds_visible(self):        # does it live on the board right now?
    return bool(self._kds_prep_ready() and order.state != "cancel"
                and self.kds_state != "done" and self.kds_sent_at)
```

`_kds_prep_ready` excludes refunds, zero/negative quantities and unfired courses; `_kds_visible` adds the three board conditions. Note that `order.state` is only checked for `cancel` — a **paid order keeps its live comanda** (invariant I13, `test_payment_does_not_mark_served`, `test_payment_does_not_send_unsent_line`).

---

## 6. Access control and server-only writes

```mermaid
flowchart TD
    Start["write(vals) on pos.order.line"] --> Sent{"kds_sent_at in vals?"}
    Sent -->|yes| SentAllow{"env.su or uid == 1<br/>or context lr_kds_internal is _LR_KDS_INTERNAL?"}
    SentAllow -->|no| Raise1["AccessError"]
    SentAllow -->|yes| Tech
    Sent -->|no| Tech{"any of _LR_KDS_TECHNICAL in vals?"}
    Tech -->|no| Proceed["super().write(vals)"]
    Tech -->|yes| TechAllow{"env.su or uid == 1<br/>or context lr_kds_internal is _LR_KDS_INTERNAL?"}
    TechAllow -->|no| Raise2["AccessError: only the station can change it"]
    TechAllow -->|yes| Proceed
```

`_LR_KDS_INTERNAL = object()` is a module-level sentinel compared with `is`, used as the value of the `lr_kds_internal` context key. Because it is an object identity, a client cannot forge it through an RPC context (which only carries JSON). The three legitimation paths are `sudo`, the `base.user_root` (`uid == 1`, i.e. cron), and the internal context. The pattern is reused across addons:

- `la_recaida_kds` itself (course firing, delta writes, cascade from `pos.order.write`).
- `la_recaida_pos_ops` imports it directly: `from odoo.addons.la_recaida_kds.models.pos_order_line import _LR_KDS_INTERNAL` and uses it when cancelling the source check of a combine/undo operation, so a split does not create a `cancel` comanda event. Split lines inherit the KDS fields deliberately: a copy of an already-sent line is stored as `kds_state = "done"` and created with `lr_skip_kds_print` so the split does not manufacture a second kitchen task (see [split check](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_split_check.md)).

`lr_skip_kds_print` is the second internal context key: it suppresses the print call while keeping the state writes (used by split copies).

Security layers outside this file: `security/ir.access.csv` grants `kds.printer` read to `group_pos_user` and CRUD to `group_pos_manager`, and only **read** on `kds.print.job` to managers — jobs are written by the module (`sudo`) and by the retry cron, never by the UI. Board endpoints additionally require `point_of_sale.group_pos_user` (see [screens](la_recaida_kds_addon_screens.md)).

---

## 7. Board queries

```mermaid
flowchart LR
    Ctl["/kds/data (station)"] --> Board["_kds_board_lines(station)"]
    Pick["/lr/pickup/data"] --> Pickup["_kds_pickup_data(config)"]
    Ticket["/kds/ticket reprint"] --> Visible["_kds_visible()"]
    Board --> Search["search: station, state in new/preparing/ready,<br/>session state = opened, order id asc, limit 300"]
    Search --> Visible
    Pickup --> Board
    Visible --> Pred["_kds_visible -> _kds_prep_ready + not cancel + not done + sent"]
```

- **`_kds_board_lines(station)`** is the canonical board feed. It narrows at SQL level (station, non-terminal state, **session still open**) and then filters through `_kds_visible_lines()`. The 300-row cap protects the polling endpoint; the session filter is what removes yesterday's leftovers from the screen at session close.
- **`_kds_pickup_data(company=None, config=None)`** builds the customer-facing pickup display: only two buckets (`preparing`, `ready`), grouped by table (or by order when there is no table), each holding **product name and quantity only** — no prices, no internal notes. Labels fall back through `Mesa <number>` → `floating_order_name` → `order.name` → `Mostrador`. The controller calls it with `sudo()` after validating the config token (see [screens](la_recaida_kds_addon_screens.md)).
- Ticket grouping by *table + course* (one kitchen ticket regardless of how many checks the table has) is implemented in the controller, not here, but it consumes these same predicates.

---

## 8. Printing hook (hand-off to the printing page)

`_kds_print(qty_by_line=None)` groups the lines by `(order, station)` and calls `kds.printer._queue_ticket(order, station, group, qty_by_line=…)` once per pair, wrapped in a blanket `try/except` that only logs:

```python
except Exception:  # nunca romper la creación o el envío de la orden
    _logger.exception("KDS: fallo al imprimir comanda")
```

That is the technical side of invariant **I15**: a comanda is state first, print second. Payload construction (ESC/POS, PC437, 48/24 columns), printer scoping by floor/table, the persistent `kds.print.job` queue, `cr.postcommit` dispatch and the 1-minute retry cron configured in `data/ir_cron_data.xml` are documented in [printing](la_recaida_kds_addon_printing.md); the host-side bridges (virtual ESC/POS printers, ePOS USB bridge, systemd unit) live in [pos hardware printing bridge](../pos_hardware_printing_bridge.md).

---

## 9. Verification

Automated coverage lives in `extra-addons/la_recaida_kds/tests/test_kds.py` (`TestKdsComandas`, `@tagged("post_install", "-at_install")`). The cases that pin this page's behaviour:

| Test | Guarantees |
|---|---|
| `test_kds_sent_at_loaded_to_pos` | `kds_sent_at` is part of `_load_pos_data_fields` |
| `test_bar_order_is_sent_without_table` | counter sales are sent |
| `test_course_is_sent_only_when_fired` | unfired course lines stay off the board until `fired` |
| `test_repeated_fire_does_not_resend_or_reprint` | idempotent firing |
| `test_unsent_course_line_split_fires_with_the_course` | all pending course lines go out together |
| `test_client_cannot_clear_kds_sent_at` | `AccessError` on `kds_sent_at` / `kds_state` writes from a client; internal context works |
| `test_payment_does_not_mark_served`, `test_payment_does_not_send_unsent_line` | invariants I13 |
| `test_qty_increase_on_sent_line_prints_only_delta`, `test_qty_increase_on_unsent_line_does_not_print` | delta printing only on sent lines |
| `test_state_timestamps_and_recall` | timestamp stamping and the recall reset |
| `test_cancel_does_not_mark_delivered_line` | cancellation never rewrites a delivered line |
| `test_thermal_delta_prints_only_added_line`, `test_line_without_name_gets_product_name` | payload `name` fallback and delta label |

UI smoke coverage is `npm run test:kds` in `qa/package.json`, which runs `qa/specs/kds.spec.mjs`: it opens `/kds?station=bar` and `/kds?station=kitchen`, asserts the three column counters (`#col-new`, `#col-preparing`, `#col-ready`) and the empty-or-card state, read-only (no state writes).

---

## 10. Known limits and extension notes

- **`kds_station` is recomputed, not frozen.** Renaming or re-categorising a product after a comanda was sent re-routes stored lines, because the compute is `store=True` over `product_id.pos_categ_ids.kds_station`. Routing is a catalogue concern; changing a category mid-service moves undelivered lines between boards.
- **`_LR_KDS_INTERNAL` identity does not cross processes.** Any code that needs to write KDS technical fields must run in the same Python process (an addon, a server action, a cron, or a shell). External SQL writes bypass the guards entirely — which is one more reason for invariant **I20** (writes only through the ORM).
- **Board cap of 300 lines.** A station with more than 300 live lines in one session will silently lose the oldest; the cap is a safety valve for the 5-second polling loop, not a business limit.
- **The pickup display groups by table, not by check.** Two checks on the same table merge into one card there, which is intentional for the customer view but differs from `/kds/data` (grouped by table **+ course**).

---

## Related documentation

- Parent addon overview: [la_recaida_kds_addon](../la_recaida_kds_addon.md)
- Module overview: [Kitchen fulfillment and peripheral printing](../../Kitchen_fulfillment_and_peripheral_printing.md)
- Sibling pages: [screens and controllers](la_recaida_kds_addon_screens.md), [printing](la_recaida_kds_addon_printing.md)
- Order lifecycle that feeds the comanda: [pos order lifecycle](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_order_lifecycle.md)
- Checks that move lines between orders: [split check](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_split_check.md)
- Ticket typography and printing standards: [La Recaída POS Standard](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_standard_addon.md)
- POS shell that disables "reenviar comanda": [branding](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md)
- Addon-level invariants I13–I16: `docs/pos-invariantes.md`
