# Operation Audit (`la_recaida_pos_ops_operation_audit`)

The **operation audit** sub-module of `la_recaida_pos_ops` is the accounting spine of every
"consequential" action a POS user performs: splitting a check, cancelling a reservation, blocking a
table, abandoning an unpaid table, deleting a line that was already fired to the kitchen/bar, or
re-labelling a sent order. It owns three things:

| Concern | Code |
|---|---|
| The audit journal itself (`lr.pos.operation`) | `extra-addons/la_recaida_pos_ops/models/operation.py` |
| The "R12 v2 / R15" delete-sent-line control (server guards + reason + PIN approval + logging) | `extra-addons/la_recaida_pos_ops/models/pos_order_line.py` |
| The client-side flow that collects reason + approver PIN before the RPC | `extra-addons/la_recaida_pos_ops/static/src/js/delete_sent_line.js` |
| Historic data backfill of requester/approver columns | `extra-addons/la_recaida_pos_ops/migrations/20.0.2.0.2/backfill_approvers.py` |

It does **not** decide *who is allowed to do what* — that authority lives in
[la_recaida_employees](../la_recaida_employees_addon/employee_master_and_access.md) — and it does **not** build compliance reports; the immutable event
stream is produced by the `log()` override in
[la_recaida_audit](../../audit_compliance_and_quality_assurance/la_recaida_audit_addon/pos_audit_operational_capture/pos_audit_operational_capture_operation_bridge.md).

---

## 1. Purpose and design principles

Three rules drive the whole design:

1. **Server-first, server-trusted.** The POS client is untrusted. The author (`user_id`) and company
   (`company_id`) of an operation are always taken from `self.env`, never from the RPC payload, and the
   record is created with `sudo()` so that a cashier without create rights still produces evidence.
2. **Fail-closed guards, fail-open journal.** Guard methods raise `AccessError` / `ValidationError`
   and block the action. The journal write itself is a plain `create`; if a capability check fails, the
   action never happens and nothing is logged.
3. **Evidence must survive the action.** A sent line is logged **before** it is unlinked
   (`_lr_log_sent_line_delete` then `unlink()`), and the operation payload embeds ids, names, quantities
   and KDS state so the record stays readable after the line is gone.

```mermaid
flowchart LR
    subgraph UI["POS frontend"]
        DSL["delete_sent_line.js<br/>patched OrderSummary._setValue"]
        SPL["split_screen.js / split_lineage.js"]
        TBL["floor_reservation.js / table status"]
    end

    subgraph SVC["la_recaida_pos_ops server"]
        LINE["pos.order.line<br/>lr_delete_sent_line"]
        GUARD["_lr_check_sent_line_delete<br/>unlink guard"]
        OP["lr.pos.operation<br/>log()"]
        CFG["pos.config<br/>split_check / table_state / reservation"]
    end

    subgraph DEP["Dependency addons"]
        EMP["la_recaida_employees<br/>actor, capabilities, PIN approver"]
        KDS["la_recaida_kds<br/>kds_sent_at / kds_state"]
        AUD["la_recaida_audit<br/>lr.audit.event"]
    end

    DSL -->|"RPC lr_delete_sent_line"| LINE
    SPL --> CFG
    TBL --> CFG
    LINE --> EMP
    LINE --> GUARD
    LINE --> OP
    GUARD --> EMP
    GUARD --> OP
    CFG --> OP
    KDS -.->|"kds_sent_at marks a line as sent"| LINE
    OP --> AUD
```

---

## 2. The audit journal: `lr.pos.operation`

`LrPosOperation` (`extra-addons/la_recaida_pos_ops/models/operation.py`) is a flat, append-only log.
Default ordering is `create_date desc, id desc`, so the newest operation is always first — the same
order the approver reports and the POS console read.

### 2.1 Fields

| Field | Type | Notes |
|---|---|---|
| `operation_type` | `Selection`, required, **indexed** | 26 values; the taxonomy of audited facts (see below) |
| `source_order_id` | `pos.order` | Originating check (`ondelete="set null"`) |
| `target_order_id` | `pos.order` | Destination check for split / combine |
| `line_ids` | `pos.order.line` **Many2many** | Lines affected (split item, delete) |
| `qty` | `Float` | Quantity moved / deleted; also reused as "moved count" for `undo_split` |
| `reservation_id` | `lr.table.reservation` | Reservation lifecycle operations |
| `table_id` | `restaurant.table` | Table-state operations |
| `user_id` | `res.users`, required | Odoo user that executed the action; forced by `log()` |
| `requester_id` | `hr.employee`, indexed | Employee who asked; may differ from the approver |
| `approver_id` | `hr.employee`, indexed | Manager who authorised ("Encargado que autoriza") |
| `is_approval` | computed, **stored + indexed** | `True` iff `approver_id` set **and** `requester_id != approver_id` |
| `reason` | `Char` | Free-text justification, truncated to 255 chars by callers |
| `payload` | `Text` | Human readable detail — **and, for split operations, an idempotency key** |
| `company_id` | `res.company`, required | Forced from `self.env.company` |

`is_approval` is stored and indexed because "how many authorised operations happened today, per
employee" is the primary managerial question; the compute is
`bool(approver_id and requester_id != approver_id)`, i.e. an operation where the manager authorises
**their own** action is *not* an approval (separation of duties).

### 2.2 Operation taxonomy

The `operation_type` selection is the shared vocabulary between this addon, the reporting layer and the
frontend:

- **Reservations**: `reservation_create`, `reservation_cancel`, `reservation_no_show`, `reservation_seat`
- **Check structure**: `split_check`, `combine_check`, `undo_split`, `move_item`, `split_item`, `fire_course`
- **Floor**: `transfer_table`, `transfer_server`, `table_check_requested`, `table_cleaning`,
  `table_blocked`, `table_state_clear`, `table_abandoned`
- **Authorised overrides** (always written through the approval helpers, see §5):
  `void`, `discount_override`, `refund_override`, `price_override`, `cancel_override`, `cash_override`,
  `preset_override`
- **Line deletion**: `delete_sent_line`

### 2.3 The `log()` contract

```mermaid
flowchart TD
    A["caller: any model in the stack"] --> B["lr.pos.operation.log(operation_type, **vals)"]
    B --> C["vals['operation_type'] = operation_type"]
    C --> D["vals['user_id'] = env.user.id<br/>vals['company_id'] = env.company.id"]
    D --> E["sudo().create(vals)"]
    E --> F["la_recaida_audit override<br/>_lr_audit_from_operation(operation)"]
    F --> G{"operation_type in<br/>KIND_BY_OPERATION ?"}
    G -- "yes" --> H["lr.audit.event._lr_log(kind_code, ...)<br/>hash-chained, immutable"]
    G -- "no" --> I["operation stays as<br/>the only evidence"]
```

Key properties:

- `log()` is decorated `@api.private` + `@api.model`: it is **not reachable over RPC**, only from
  server code. There is no public endpoint that lets a client fabricate journal entries.
- `user_id` and `company_id` are overwritten unconditionally, so even a buggy RPC caller cannot
  attribute an operation to another user or another company.
- Because `la_recaida_audit` inherits the same model and wraps `log()`, *every* operation logged here
  is automatically offered to the compliance event stream without any change at the call site.

### 2.4 The one public RPC entry point

`lr_log_preset_override(order_id, reason)` is the only `lr.pos.operation` method intended to be called
from the POS. It backs the "change order type after the comanda was fired" rule:

1. `self.env.user.has_group("point_of_sale.group_pos_manager")` → else `AccessError`. The group is
   re-checked server-side because *the UI is not a security boundary*.
2. `reason` is mandatory (`ValidationError` when blank).
3. The order must still exist and be in `draft` (a paid/closed check cannot be re-labelled).
4. Logs `preset_override` with `payload = "preset anterior: <preset name or '-'>"` and returns the new
   operation id.

---

## 3. Deleting a line that was already sent to a station

This is the most heavily governed flow in the sub-module (referred to in-code as **R12 v2** for the
mandatory reason and **R15** for the PIN-on-the-same-screen approval).

### 3.1 What makes a line "sent"

A `pos.order.line` is considered sent when `kds_sent_at` is set — a field owned by
[la_recaida_kds](../../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md)
(`extra-addons/la_recaida_kds/models/pos_order_line.py`), which stamps it on create and refuses any
client-side write to it. That is why the sent-line guard lives here: only this addon knows both the
KDS flag and the capability model.

### 3.2 End-to-end flow

```mermaid
sequenceDiagram
    participant C as POS client OrderSummary
    participant L as pos.order.line
    participant E as hr.employee employees addon
    participant O as lr.pos.operation
    participant A as lr.audit.event

    C->>C: numpad "remove" on a line with kds_sent_at
    C->>C: TextInputPopup "Motivo del borrado"
    alt cashier lacks lr_can_delete_sent_line
        C->>C: NumberPopup "PIN del encargado"
    end
    C->>L: RPC lr_delete_sent_line(ids, reason, pin)
    L->>L: validate ids, reason, single order, draft + opened session
    L->>E: _lr_actor_employee()
    E-->>L: actor employee (or empty -> AccessError)
    L->>E: _lr_has_capability(can_delete_sent / can_delete_unsent)
    alt sent line and actor cannot delete sent
        L->>E: _lr_approver_from_pin(pin, lr_can_delete_sent_line, config)
        E-->>L: approver or empty -> AccessError
    end
    L->>O: log(delete_sent_line, order, qty, requester, approver, reason, payload)
    O->>A: _lr_audit_from_operation -> kind line_deleted_sent
    L->>L: unlink() with lr_skip_capacity_check sentinel
    L-->>C: True  (client then removes the line locally)
```

### 3.3 The RPC: `PosOrderLine.lr_delete_sent_line`

`extra-addons/la_recaida_pos_ops/models/pos_order_line.py` validates, in this order:

| Step | Check | Failure |
|---|---|---|
| 1 | Lines still exist | `ValidationError("La linea ya no existe.")` |
| 2 | `reason` non-empty after strip | `ValidationError` |
| 3 | All lines belong to exactly one order | `ValidationError` |
| 4 | `order.state == "draft"` and `order.session_id.state == "opened"` | `ValidationError("La cuenta ya no se puede modificar.")` |
| 5 | A valid actor employee exists (`_lr_actor_employee`) | `AccessError` — "Inicia sesion con tu PIN." |
| 6 | Actor has `lr_can_delete_sent_line` **or** `lr_can_delete_unsent_line` on the order's config | `AccessError` |
| 7 | If any line is sent and actor lacks `lr_can_delete_sent_line` → resolve an approver from the PIN | `AccessError("PIN de encargado incorrecto o sin permiso...")` |

Step 7 delegates to `hr.employee._lr_approver_from_pin(pin, "lr_can_delete_sent_line", config)` in
`la_recaida_employees`, which compares the PIN with `consteq` against active managers that hold the
capability on that config and applies a throttle stored in `ir.config_parameter`
(see [employee master and access](../la_recaida_employees_addon/employee_master_and_access.md)).
The approver is resolved **without switching the logged cashier** (R15), which is why both
`requester_id` and `approver_id` must be recorded.

The method then writes the journal entry through `_lr_log_sent_line_delete` and unlinks the lines with
the internal sentinel in context.

### 3.4 The `unlink()` guard

`unlink()` on any `pos.order.line` first calls `_lr_check_sent_line_delete()`, which re-implements the
same policy for *every* deletion path (form view, server action, other addons):

```mermaid
flowchart TD
    U["pos.order.line.unlink()"] --> S{"context lr_skip_capacity_check<br/>is the _LR_SKIP_CAPACITY sentinel ?"}
    S -- "yes" --> SKIP["return: internal, already authorised"]
    S -- "no" --> SENT{"any line with kds_sent_at ?"}
    SENT -- "no" --> OK["return: governed by employees guard"]
    SENT -- "yes" --> ACT{"_lr_actor_employee() found ?"}
    ACT -- "no" --> SKIP2["return: console / cron / internal split"]
    ACT -- "yes" --> CAP{"has lr_can_delete_sent_line<br/>on order config ?"}
    CAP -- "no" --> ERR["AccessError"]
    CAP -- "yes" --> RSN{"lr_delete_reason in context ?"}
    RSN -- "no" --> ERR2["AccessError: escribe el motivo"]
    RSN -- "yes" --> LOG["_lr_log_sent_line_delete() then unlink"]
```

The `_LR_SKIP_CAPACITY` sentinel (`la_recaida_employees/models/_security.py`) is a plain Python
`object()`. The JSON-RPC context is fully client-controlled, so a boolean flag would not be a trust
boundary; an identity comparison against a Python-only object cannot be forged from the wire. This is
the mechanism that lets *already authorised structural operations* — split, combine, undo-split — move
lines between checks without tripping the delete guard (see
[split check](la_recaida_pos_ops_split_check.md)).

### 3.5 What is recorded

`_lr_log_sent_line_delete(lines)` builds:

```
line=<id> product=<display_name> qty=<qty> kds=<kds_state or 'new']; ...
; solicitante=<id>:<name>; aprobador=<id>:<name>
```

and writes `delete_sent_line` with `source_order_id`, `qty = sum(lines.qty)`,
`requester_id`, `approver_id`, `reason[:255]` and that payload. Requester and approver come from the
context keys `lr_requester_employee_id` / `lr_approver_employee_id` (falling back to the actor), and
**never** from an arbitrary payload field.

### 3.6 Client-side patch

`static/src/js/delete_sent_line.js` patches `OrderSummary.prototype._setValue`. When the user presses
`remove` in quantity mode, and `lrSentLines(line)` (a helper that expands combos via
`getAllLinesInCombo()`) finds at least one line with `kds_sent_at`:

1. Ask the reason with `TextInputPopup`; an empty/whitespace answer aborts with a warning.
2. If `pos.accessRight.loggedCashier` lacks `lr_can_delete_sent_line`, ask the manager PIN with
   `NumberPopup` (masked display). Cancelling aborts.
3. Call `pos.order.line.lr_delete_sent_line([ids], reason, pin)` with
   `context: {current_cashier_id}`.
4. **Only after a successful RPC** remove the line from the local order. On any server error the line
   stays: no optimistic deletion.

The `current_cashier_id` context key is only a *hint* consumed by `_lr_actor_employee()` when the
authenticated user has no linked employee; it can never be used to impersonate another employee
unless the caller is already a POS manager.

---

## 4. Migration `20.0.2.0.2` — backfilling requester / approver

Before the `requester_id` / `approver_id` columns existed, the only trace of who authorised an
operation was the free text inside `payload`:

```
solicitante=<id>:<name>; aprobador=<id>:<name>
```

`migrations/20.0.2.0.2/backfill_approvers.py` reparses those payloads so the approval report is not
empty after an upgrade:

```mermaid
flowchart LR
    A["migrate(cr, version)"] --> B{"version given ?"}
    B -- "no" --> Z["return (fresh install)"]
    B -- "yes" --> C["search lr.pos.operation<br/>payload ilike 'aprobador='"]
    C --> D["regex REQUESTER_RE / APPROVER_RE"]
    D --> E["hr.employee.browse(id).exists()"]
    E --> F["write requester_id / approver_id"]
```

Notes:

- Only patterns actually found are written (`if vals:`), so a payload with an approver but no readable
  requester does not clobber anything.
- Employee ids are validated with `.exists()`; dangling ids are skipped instead of raising, which keeps
  the upgrade safe on databases where HR records were purged.
- The migration is idempotent by construction: it only fills columns that are empty in practice and
  re-running it produces the same values.

---

## 5. How approvals reach the journal

This sub-module owns the *storage*; the *authorisation* helpers live in `la_recaida_employees`
(`hr.employee._lr_approver_from_context`, `_lr_log_approval`). The contract between them is the
`lr.pos.operation.log()` signature:

```python
self.env["lr.pos.operation"].log(
    operation_type,
    source_order_id=order.id or False,
    requester_id=requester.id,
    approver_id=approver.id,
    reason=(reason or "")[:255],
    payload=detail,
)
```

`_lr_log_approval` returns early when `requester == approver`, which is exactly the condition that
`is_approval` would evaluate to `False` — the two invariants are aligned. The PIN itself is never
written to the journal or to the chatter fallback.

The POS-side gate that produces reason + PIN for overrides is
`lrAskApproval(pos, dialog)` in `extra-addons/la_recaida_employees/static/src/js/pos_approval.js`
(reason ≥ 3 chars, then masked PIN); see
[employee POS frontend](../la_recaida_employees_addon/employee_pos_frontend.md).

---

## 6. Other writers of the journal

The journal is intentionally model-agnostic; several sibling modules write into it:

| Writer | Operation types | Detail |
|---|---|---|
| `pos.config` split methods (`models/split_check.py`) | `split_check`, `combine_check`, `undo_split` | `payload` carries the **client `operation_uuid`** |
| `pos.config` table methods (`models/table_state.py`) | `table_blocked`, `table_state_clear`, `table_cleaning`, `table_check_requested`, `table_abandoned` | `payload = "Mesa <n>[ · <note>]"` |
| `pos.order` (`models/pos_order.py`) | `reservation_seat`, `reservation_cancel`, `split_check` (lineage reconciliation) | Also keeps the service-time clock that reports read |
| `lr.table.reservation` (`models/reservation.py`) | `reservation_cancel`, `reservation_no_show` | Manager-only actions |
| `la_recaida_employees` (`hr.employee._lr_log_approval`) | `void`, `discount_override`, `price_override`, `refund_override`, `cancel_override`, `cash_override` | Authorised by PIN |
| `pos.order.line` (this module) | `delete_sent_line` | Reason + optional PIN approver |
| `LrPosOperation.lr_log_preset_override` (this module) | `preset_override` | Manager group, mandatory reason |

### 6.1 `payload` doubles as an idempotency key

`pos.config._lr_split_replay(operation_uuid)` searches

```python
[("operation_type", "=", "split_check"), ("payload", "=", operation_uuid)]
```

and, if the referenced child order still exists and is flagged as a split child, returns
`{"child_id": ..., "replayed": True}` instead of splitting again. This makes the journal the source of
truth for split retries after a network failure. **Consequence for maintainers:** never reformat the
`payload` of a `split_check` operation, and never log a `split_check` with a human-readable label
where an `operation_uuid` was supplied — a replayed RPC would create a duplicate check. See
[split check](la_recaida_pos_ops_split_check.md) for the full server-first split protocol.

---

## 7. Downstream: from operations to immutable compliance events

`la_recaida_audit` inherits `lr.pos.operation` and overrides `log()`:

```mermaid
flowchart TD
    A["lr.pos.operation.log()"] --> B["_lr_audit_from_operation(operation)"]
    B --> C{"operation_type in<br/>KIND_BY_OPERATION ?"}
    C -- "no" --> D["stop: operation is the only evidence"]
    C -- "yes" --> E["map kind: void after payment<br/>-> void_after_payment"]
    E --> F["lr.audit.event._lr_log(kind_code, ...)<br/>occurred_at = create_date, amount from line_ids"]
    F --> G["_lr_seal(): hash chain per company"]
```

Mapped operations include `delete_sent_line → line_deleted_sent`, `split_check → check_split`,
`combine_check → check_merge`, `undo_split → undo_split`, `table_abandoned → abandoned_order`,
`preset_override → preset_override`, and the override family. The audit event takes
`employee_id = requester_id`, `approver_id = approver_id`, `reason_note = reason` and
`new_value = payload`, so `is_compliant` (reason present + approver different from employee) is
computed by the reporting layer, not here. Details in
[audit reporting, dashboard and evidence pack](../../audit_compliance_and_quality_assurance/la_recaida_audit_addon/audit_reporting_and_review.md)
and the
[operation bridge](../../audit_compliance_and_quality_assurance/la_recaida_audit_addon/pos_audit_operational_capture/pos_audit_operational_capture_operation_bridge.md).

If the catalog has no kind for an operation, `_lr_log` returns an empty recordset: **a missing audit
kind can never break a payment or a cash close.**

---

## 8. Security model

| Actor | Rights on `lr.pos.operation` |
|---|---|
| `point_of_sale.group_pos_manager` | `crud` (`security/ir.access.csv`, row `access_lr_pos_operation_manager`) |
| `point_of_sale.group_pos_user` (cashier) | none — the model is invisible to the POS frontend |
| Server code (any addon) | writes through `log()`, which uses `sudo()` and forces author/company |

Additional guards:

- `log()` is `@api.private`, so no RPC surface exists to forge entries.
- `lr_log_preset_override` re-verifies `group_pos_manager` server-side.
- Deletion of sent lines requires an *effective* capability
  (`_lr_has_capability` = employee active **and** role ≠ `none` **and** flag `True`), so archiving an
  employee or removing their POS role revokes the permission in the same breath.
- SQL-level writes to `pos_order` are performed with `FOR UPDATE` in the split module
  (`_lr_lock_order`) before journaling, so the logged `qty` matches what actually moved.

---

## 9. Extension guide

To audit a new POS action:

1. Add a value to `operation_type` in `LrPosOperation` (`models/operation.py`) with a human label.
2. At the point where the action is already validated, call
   `self.env["lr.pos.operation"].log("<your_type>", source_order_id=..., requester_id=..., approver_id=..., reason=..., payload=...)`.
   Never take `user_id` / `company_id` from the request.
3. If a reason is mandated by policy, raise `AccessError` *before* calling `log()` — the journal is not
   a validator.
4. If the action must be idempotent per client attempt, store the client `operation_uuid` in `payload`
   (as the split flow does) and check for replay before mutating anything.
5. If compliance reporting must see it, add the mapping to `KIND_BY_OPERATION` in
   `la_recaida_audit/models/lr_pos_operation.py` and provide an `lr.audit.kind` with the corresponding
   `code`; see [audit taxonomy and events](../../audit_compliance_and_quality_assurance/la_recaida_audit_addon/audit_taxonomy_and_events.md).
6. If a new *structural* server operation must move or delete already-sent lines, pass
   `lr_skip_capacity_check=_LR_SKIP_CAPACITY` (imported from
   `la_recaida_employees.models._security`) **only after** validating the originating request's
   authority — never from a request context.

---

## 10. Related documentation

- Parent: [La Recaída POS Ops addon](../la_recaida_pos_ops_addon.md) · Module:
  [POS service operations and workforce controls](../../pos_service_operations_and_workforce_controls.md)
- Siblings: [order lifecycle](la_recaida_pos_ops_order_lifecycle.md) ·
  [split check](la_recaida_pos_ops_split_check.md) ·
  [floor reservations](la_recaida_pos_ops_floor_reservations.md) ·
  [notice logging](la_recaida_pos_ops_notice_logging.md)
- Authority model: [employee master and access](../la_recaida_employees_addon/employee_master_and_access.md) ·
  [POS employee operations](../la_recaida_employees_addon/pos_employee_operations.md) ·
  [employee POS frontend](../la_recaida_employees_addon/employee_pos_frontend.md)
- Compliance layer: [operation bridge](../../audit_compliance_and_quality_assurance/la_recaida_audit_addon/pos_audit_operational_capture/pos_audit_operational_capture_operation_bridge.md) ·
  [order / session signals](../../audit_compliance_and_quality_assurance/la_recaida_audit_addon/pos_audit_operational_capture/pos_audit_operational_capture_order_session_signals.md) ·
  [audit reporting and review](../../audit_compliance_and_quality_assurance/la_recaida_audit_addon/audit_reporting_and_review.md)
- KDS (source of `kds_sent_at`): [La Recaída KDS addon](../../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md)
