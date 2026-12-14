# Order Lifecycle (`la_recaida_pos_ops` — order lifecycle)

This page documents the **order ("cuenta") lifecycle** slice of the `la_recaida_pos_ops` addon: the
`pos.order` and `pos.order.line` extensions plus the POS front-end patch that lets the waiter pick the
order type. It covers how an order is created, labelled, timed, linked to reservations and split-check
lineage, protected from accidental cancellation, and how already-sent KDS lines may be deleted under
manager supervision.

> Sibling pages of the same addon:
> [Operation audit and notices](la_recaida_pos_ops_addon_operation_audit_and_notices.md) ·
> [Table service](la_recaida_pos_ops_addon_table_service.md) ·
> [Split check](la_recaida_pos_ops_addon_split_check.md) ·
> addon overview: [la_recaida_pos_ops_addon](../la_recaida_pos_ops_addon.md)

---

## 1. Purpose and scope

| Concern | Where it lives | Summary |
| --- | --- | --- |
| Order type (`Mesa` / `Para llevar` / `Domicilio`) | `models/pos_order.py`, `static/src/js/order_type.js` | Mandatory, indexed, non-copied field with a defensive default; edited from the Salon cart. |
| Table timing | `models/pos_order.py` | `lr_opened_at` set on create, `lr_closed_at` on the *first* exit from `draft`, stored `lr_service_minutes`. |
| Walkouts | `models/pos_order.py` | `lr_abandoned` / `lr_abandon_reason` (written by the table-service flows, audited as `table_abandoned`). |
| Split-check lineage | `models/pos_order.py` | `lr_split_root_id` / `lr_split_parent_id` / `lr_check_label` / `lr_is_split_child`, resolved **server-first**. |
| Reservation seating | `models/pos_order.py` | A new draft on a table automatically seats the reservation currently inside the arrival window. |
| Floor state release | `models/pos_order.py` → `restaurant.table` | Closing/cancelling the last draft clears `check_requested`; cancelling or deleting an order cancels its `seated` reservation. |
| Line-level deletion governance | `models/pos_order_line.py` | Post-KDS deletes require manager capability or manager PIN, a mandatory reason, and are logged in `lr.pos.operation`. |
| Price bookkeeping | `models/pos_order.py`, `models/pos_order_line.py` | Every line mutation recomputes the order prices while bypassing the order write hooks. |

Everything else in the addon (notices, operations model schema, table states, split RPCs) is documented
on the sibling pages linked above and is only referenced here.

---

## 2. Architecture and component relationships

```mermaid
flowchart TD
    subgraph FE["POS front-end (asset bundle point_of_sale._assets_pos)"]
        OT["order_type.js :: LrSalonCart patch"]
        DSL["delete_sent_line.js :: lrSentLines"]
        SL["split_lineage.js :: server-first split guard"]
    end

    subgraph ADDON["la_recaida_pos_ops models"]
        PO["PosOrder (pos_order.py)"]
        POL["PosOrderLine (pos_order_line.py)"]
        OP["LrPosOperation (operation.py)"]
        RS["LrTableReservation (reservation.py)"]
        RT["RestaurantTable floor state (table_state.py)"]
        SC["PosConfig split RPCs (split_check.py)"]
    end

    subgraph DEPS["Upstream addons"]
        EMP["la_recaida_employees :: capability + PIN"]
        KDS["la_recaida_kds :: kds_sent_at / kds_state"]
        BRD["la_recaida_branding :: notify + Salon cart"]
        AUD["la_recaida_audit :: pos.order audit hooks"]
    end

    OT -->|"lr_order_type + syncAllOrders"| PO
    DSL -->|"detects kds_sent_at"| POL
    SL -->|"lr_split_enabled"| SC

    PO -->|"log(reservation_seat / reservation_cancel / split_check)"| OP
    PO -->|"searches + seats"| RS
    PO -->|"clears check_requested"| RT
    POL -->|"log(delete_sent_line)"| OP
    SC -->|"creates child orders"| PO

    PO -->|"_lr_actor_employee / _lr_has_capability"| EMP
    POL -->|"_lr_approver_from_pin"| EMP
    POL -->|"reads kds_sent_at / kds_state"| KDS
    OT -->|"lrNotifyError"| BRD
    PO -.->|"audited writes"| AUD
```

Key dependency notes:

* **`la_recaida_employees`** owns the capability system (`_lr_has_capability`, `_lr_approver_from_pin`,
  `_lr_actor_employee`) and the `_LR_SKIP_CAPACITY` sentinel object defined in
  `extra-addons/la_recaida_employees/models/_security.py`. See
  [pos_employee_operations](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon/pos_employee_operations.md).
* **`la_recaida_kds`** owns `kds_sent_at`, `kds_state`, `lr_kds_event` and the server-only write guards on
  those fields; the lifecycle code only *reads* them and copies them (`lr_kds_internal` context) when a
  split copies an already-sent line. See
  [la_recaida_kds_addon](../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md).
* **`la_recaida_branding`** provides `LrSalonCart` and `lrNotifyError`, both patched/consumed by
  `order_type.js`. See
  [la_recaida_branding_addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md).
* The manifest (`extra-addons/la_recaida_pos_ops/__manifest__.py`) ships `order_type.js` and
  `delete_sent_line.js` inside `point_of_sale._assets_pos`, so both patches load with the POS bundle; the
  module version is `20.0.2.0.2`.

---

## 3. Data model added to `pos.order`

| Field | Type | Notes |
| --- | --- | --- |
| `lr_order_type` | `Selection(dine_in, takeout, delivery)` | `required=True`, `default="dine_in"`, `index=True`, `copy=False`. The POS serializer sends `false` for unset values, so both Python and JS coerce falsy values back to `dine_in`. |
| `lr_opened_at` | `Datetime` | Set on `create` (server clock). Backfilled by the `20.0.1.5.0` migration. |
| `lr_closed_at` | `Datetime`, indexed | Set the **first** time the order leaves `draft` (`paid`, `done` or `cancel`). |
| `lr_service_minutes` | `Float`, stored compute | `(lr_closed_at - lr_opened_at) / 60`, clamped at 0; 0 while either timestamp is missing. |
| `lr_abandoned` / `lr_abandon_reason` | `Boolean` / `Char` | Walkout flags for the table-service flows (audit type `table_abandoned`). |
| `lr_split_root_id` | `Many2one(pos.order)`, indexed | Root check of a split family. |
| `lr_split_parent_id` | `Many2one(pos.order)`, indexed | Immediate parent a split was taken from. |
| `lr_check_label` | `Char` | Human label for the check (`Mesa 4B`, `3-17`, …). |
| `lr_is_split_child` | `Boolean` | True only for orders born from `lr.split.apply` (raw RPC: `lr_split_apply`). |

Line-level fields consumed here (owned by other addons) are `kds_sent_at`, `kds_state`, `kds_started_at`,
`kds_ready_at`, `kds_done_at`, `lr_kds_event`.

### Lifecycle state machine

```mermaid
stateDiagram-v2
    [*] --> Draft: create() sets lr_opened_at
    Draft --> Draft: write() recomputes prices / lineage
    Draft --> Paid: payment (first exit sets lr_closed_at)
    Draft --> Done: closed by session
    Draft --> Cancel: cancel allowed unless open split children
    Draft --> Cancel: cancel cancels seated reservation
    Paid --> Paid: later writes do not reset lr_closed_at
    Cancel --> Cancel: lr_closed_at preserved
    Paid --> [*]
    Done --> [*]
    Cancel --> [*]
```

---

## 4. Back-end behaviour

### 4.1 `create()` — order birth

```mermaid
flowchart TD
    A["create(vals_list)"] --> B{"lr_order_type missing or falsy?"}
    B -->|"yes"| C["force 'dine_in'"]
    B -->|"no"| D["keep value"]
    C --> E["stamp lr_opened_at = now"]
    D --> E
    E --> F["super().create(vals_list)"]
    F --> G{"table_id set and state draft?"}
    G -->|"no"| H["done for this order"]
    G -->|"yes"| I["search reservation: reserved, no order_id,<br/>start_at within LR_RESERVATION_WINDOW, end_at >= now"]
    I --> J{"found?"}
    J -->|"no"| H
    J -->|"yes"| K["copy party_size if customer_count empty"]
    K --> L{"same company?"}
    L -->|"no"| H
    L -->|"yes"| M["sudo().write state=seated, order_id"]
    M --> N["log reservation_seat"]
    N --> O["split lineage reconciliation"]
```

Details worth knowing:

1. **Order type resilience.** Because the POS front-end serializes missing fields as `false`, a payload
   containing `lr_order_type: False` would hit the `NOT NULL` column. Both `create` and `write` restore
   `dine_in` before reaching the ORM.
2. **The table clock starts with the order.** `lr_opened_at` is stamped before the create, measuring the
   real waiting time of the seated customer, independent of the first payment or first KDS send.
3. **Reservation auto-seating.** The candidate search mirrors `_compute_lr_reservation` in
   `reservation.py`: only the *current* reservation (from one hour before start, `LR_RESERVATION_WINDOW`,
   until its `end_at`) is bound. `customer_count` is filled from `party_size` only when empty, the
   company must match, and the write is elevated with `sudo()` because the cashier only has read access
   on reservations. The seating is audited with `lr.pos.operation.log("reservation_seat", …)`.
4. **Server-first split lineage.** An order flagged `lr_is_split_child` that arrives without a root (its
   root synced late) is reconciled against the lowest-id open root of the same config+table, labelled
   `lr_check_label or "<table>-<id>"`, with `customer_count` zeroed, and audited as `split_check`. A
   *plain* draft is never retro-fitted as a child.

### 4.2 `_get_open_order()` — UUID is authoritative

Native `pos_restaurant` merges orders per table. This override resolves the `uuid` first so that syncing
the root check cannot be swallowed by the newest split child (`id desc` would otherwise win):

```mermaid
flowchart TD
    A["_get_open_order(order)"] --> B{"uuid found on server?"}
    B -->|"yes"| C["return existing record"]
    B -->|"no"| D{"payload has lr_is_split_child or lr_split_parent_id?"}
    D -->|"yes"| E["return empty recordset<br/>(children are created only by lr_split_apply)"]
    D -->|"no"| F{"table_id set, state draft,<br/>and a draft split child exists on the table?"}
    F -->|"yes"| G["return empty recordset<br/>(avoid merging into a child)"]
    F -->|"no"| H["super()._get_open_order(order)"]
```

### 4.3 `write()` — guards, timestamps, cascade side-effects

The write hook is ordered as follows:

| Step | Behaviour |
| --- | --- |
| 1 | Coerce falsy `lr_order_type` to `dine_in`. |
| 2 | **Cancel protection:** if `state == "cancel"`, orders that are *not* split children, have lines, and still have `draft` children keep the cancel from being applied (`state` is dropped from `vals`). |
| 3 | If the context carries `lr_skip_pos_write`, call `super()` and stop — this is the recursion escape hatch used by `_compute_prices()` and lineage reconciliation. |
| 4 | After `super().write`, any order entering `paid`/`done`/`cancel` without `lr_closed_at` gets `lr_closed_at = now` (first exit wins). |
| 5 | Any transition out of `draft` calls `table_id._lr_clear_check_requested()` — the "cuenta pedida" badge disappears once the table has no open checks. |
| 6 | On `state == "cancel"`, every `seated` reservation linked to those orders is cancelled (`sudo()`), audited as `reservation_cancel`. |
| 7 | For each still-draft order with a table: non-child orders just recompute prices (`lr_skip_pos_write`); child orders are re-pointed at the current root through `super(PosOrder, order).write(...)` (bypassing this hook) and get a default label, then recompute prices. |

### 4.4 `unlink()`

Cancels `seated` reservations tied to the deleted orders, calls `super().unlink()`, then asks the tables
to clear a pending `check_requested` badge (`tables._lr_clear_check_requested()`).

### 4.5 Order lines — price recomputation

`PosOrderLine.create`, `.write` and `.unlink` all call
`order.with_context(lr_skip_pos_write=True)._compute_prices()` for the affected orders (unlink only for
orders that still exist). This keeps totals valid without re-entering the `PosOrder.write` governance
path. The unlink additionally runs the sent-line guard described in §5, and the deletion flow itself is
triggered from the POS through the private endpoint `pos.order.line.lr_delete_sent_line`.

---

## 5. Deleting a line that was already sent to a station (R12 v2 + R15)

Two entry points enforce the same policy, depending on the call path:

| Path | Guard | Notes |
| --- | --- | --- |
| Direct ORM `unlink()` (sync, console, internal) | `_lr_check_sent_line_delete()` | Skipped when the context holds the server-only `_LR_SKIP_CAPACITY` sentinel; returns early for non-sent lines and for calls without an actor. Requires the `lr_can_delete_sent_line` capability plus a non-empty `lr_delete_reason`. |
| POS RPC `lr_delete_sent_line(line_ids, reason, approver_pin)` | Server-side method | Single-order, draft, open-session validation; capability or manager PIN fallback; mandatory reason; audit **before** unlink; unlink executed with `lr_skip_capacity_check=_LR_SKIP_CAPACITY`. |

```mermaid
sequenceDiagram
    autonumber
    participant C as POS (cliente)
    participant L as pos.order.line
    participant E as hr.employee
    participant O as lr.pos.operation
    C->>L: lr_delete_sent_line(line_ids, reason, approver_pin)
    L->>L: validate lines exist, reason, single draft order in opened session
    L->>E: _lr_actor_employee()
    E-->>L: actor (AccessError if none)
    L->>E: _lr_has_capability('lr_can_delete_sent_line') and 'lr_can_delete_unsent_line'
    alt lines already sent and actor lacks lr_can_delete_sent_line
        L->>E: _lr_approver_from_pin(approver_pin, 'lr_can_delete_sent_line', config)
        E-->>L: approver or empty (AccessError)
    end
    L->>O: log('delete_sent_line', requester, approver, reason, qty, payload)
    L->>L: unlink() with lr_skip_capacity_check = _LR_SKIP_CAPACITY
    L-->>C: True
```

Logged payload format (also produced by the ORM-path `_lr_log_sent_line_delete`):

```
line=<id> product=<display_name> qty=<qty> kds=<kds_state or 'new'>; solicitante=<id>:<name>; aprobador=<id>:<name>
```

The operation record carries `requester_id`, `approver_id`, `reason` (truncated to 255) and
`source_order_id`, so the approval report can flag operations where requester ≠ approver
(`is_approval`, see
[operation audit and notices](la_recaida_pos_ops_addon_operation_audit_and_notices.md)).

Design notes:

* The PIN flow does **not** switch the logged cashier: the requester stays the actor, the manager is
  recorded as approver.
* `lr_sent_lines()` in `static/src/js/delete_sent_line.js` expands combo lines
  (`getAllLinesInCombo()`) and filters those with `kds_sent_at`, which is how the POS decides whether to
  open the reason/PIN dialog at all.
* The KDS addon rejects direct client writes to `kds_sent_at` and the KDS technical fields; the lifecycle
  code therefore never writes them except when copying an already-sent line during a split.

---

## 6. Front-end: order type and cart behaviour

`static/src/js/order_type.js` (bundled in `point_of_sale._assets_pos`):

1. Patches `PosOrder.prototype.setup` so a newly created order always carries an explicit `lr_order_type`
   (default `dine_in`), matching the back-end guard against `false` values.
2. Patches `LrSalonCart` from `la_recaida_branding/js/pos_sidebar` with:
   * `lrOrderTypes()` → the three static options (`Mesa`, `Para llevar`, `Domicilio`);
   * `orderType()` → current value with a `dine_in` fallback;
   * `setOrderType(type)` → ignores finalized orders and no-ops, otherwise assigns the field and forces
     `pos.syncAllOrders({ orders: [order], force: true })` when the order already has a server id (or
     `updateLastChange()` when it does not). Failures surface through
     `lrNotifyError(..., { title: "No se pudo guardar el tipo de pedido" })`, which also feeds the
     `lr.pos.notice` pipeline.

Why the Salon cart and not the table: the order type is a property of the *check*, not of the table — a
table can legitimately hold a take-away check.

Related front-end guards that depend on this module's data (documented elsewhere): `split_lineage.js`
blocks the native `SplitBillScreen` creation paths and only opens `LrSplitScreen` when
`pos.config.lr_split_enabled` is set, first forcing `syncAllOrders` so the check exists on the server.

---

## 7. Cross-module contracts and context keys

| Context key | Direction | Meaning |
| --- | --- | --- |
| `lr_skip_pos_write` | internal (this addon) | Bypass `PosOrder.write` governance while recomputing prices or fixing lineage. |
| `lr_delete_reason`, `lr_requester_employee_id`, `lr_approver_employee_id` | this addon → operation log | Carried into `_lr_log_sent_line_delete` / `_lr_check_sent_line_delete`. |
| `lr_skip_capacity_check` | internal, must be the `_LR_SKIP_CAPACITY` **object** | Escape hatch for the `la_recaida_employees` guards on lines/orders. A boolean from the JSON-RPC context can never match the sentinel (`extra-addons/la_recaida_employees/models/_security.py`). |
| `lr_kds_internal` | KDS sentinel (used by split copy) | Allows copying KDS fields on a split line without tripping the KDS write guards. |
| `current_cashier_id` | employees/branding | Only used as a hint by `_lr_actor_employee`; the authenticated user's employee is authoritative. |

Server-side security posture:

* Logging goes through `LrPosOperation.log()`, which is `@api.private`, forces `user_id` and `company_id`
  from the environment, and creates with `sudo()` — an RPC caller cannot attribute an operation to someone
  else.
* Reservation and lineage fix-ups performed while the cashier is the requesting user are elevated with
  `sudo()`/`super(Model, record).write(...)` **only** for the fields being reconciled, after validating
  company/table.

---

## 8. Migrations and data backfill

| Script | Effect |
| --- | --- |
| `migrations/20.0.1.5.0/backfill_opened_at.py` (`migrate`) | Fills `lr_opened_at` on draft orders from `date_order` (fallback `create_date`), so `lr_service_minutes` has a baseline after the upgrade. |
| `migrations/20.0.2.0.2/backfill_approvers.py` (`migrate`) | Parses `solicitante=` / `aprobador=` out of legacy `lr.pos.operation.payload` strings into `requester_id` / `approver_id`; see [operation audit and notices](la_recaida_pos_ops_addon_operation_audit_and_notices.md). |

Both are no-ops when the module is installed fresh (`version` empty).

---

## 9. Extension points and pitfalls

* **Never write `pos.order.state = "cancel"` from a client to dodge split protection** — the guard drops
  the value silently; the correct flow is [split check](la_recaida_pos_ops_addon_split_check.md)'s
  `combine` / `undo`.
* **`lr_skip_capacity_check` must be the Python sentinel**, not `True`; passing a truthy boolean from a
  browser context does not disable the employee guards.
* **Split children can only be born server-side** (`PosConfig.lr_split_apply`). Any code creating a
  `lr_is_split_child=True` order client-side will be dropped by `_get_open_order` (empty recordset) or
  reconciled to the current root on create.
* **`lr_closed_at` is write-once**: if a downstream module needs the "reopened" duration, it must not
  clear the field; a later `paid`/`cancel` will not reset it.
* **Price recomputation loops**: when touching an order from a line hook, always pass
  `lr_skip_pos_write=True` to `_compute_prices()`.
* **KDS interplay**: after a station send, deletion goes through `lr_delete_sent_line` (reason + manager
  PIN); plain `unlink` from the POS without the context will raise `AccessError` once an actor exists.

---

## 10. Related documentation

* Addon overview: [la_recaida_pos_ops_addon](../la_recaida_pos_ops_addon.md)
* [Operation audit and notices](la_recaida_pos_ops_addon_operation_audit_and_notices.md) — `lr.pos.operation` schema, `log()` contracts, notices pipeline.
* [Table service](la_recaida_pos_ops_addon_table_service.md) — floor states, reservations, guest count, `check_requested` badge.
* [Split check](la_recaida_pos_ops_addon_split_check.md) — the RPCs that create the children referenced by the lineage fields.
* [la_recaida_employees_addon (POS employee operations)](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon/pos_employee_operations.md) — capabilities, PIN approval, `_LR_SKIP_CAPACITY`.
* [la_recaida_kds_addon](../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md) — `kds_sent_at`, KDS state machine, print guards.
* [la_recaida_branding_addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md) — Salon cart, notifications, pay-role guards.
* [Order and tip forensics](../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon/pos_audit_integration/pos_audit_integration_order_and_tip_forensics.md) — downstream audit view of these fields.
