# POS Audit Integration — Operation Events

**Module:** `Audit_capture,_reporting,_and_compliance / la_recaida_audit_addon / pos_audit_integration / pos_audit_integration_operation_events`

**Add-on:** `extra-addons/la_recaida_audit` (Odoo 20, depends on `la_recaida_pos_ops`, `la_recaida_employees`, `pos_hr`, `point_of_sale`)

---

## 1. Purpose

This module is the **evidence-collection layer** of the audit add-on. It does not enforce
permissions, does not block payments, and does not re-implement any business rule. Its single
responsibility is to **translate events that already happened in the Point of Sale into immutable
`lr.audit.event` records**:

| Business fact | Trigger point | Resulting event kind |
|---|---|---|
| A supervisor-authorized POS operation (void, discount, split, transfer…) | `lr.pos.operation.log()` override | `void`, `void_after_payment`, `discount_override`, `check_split`, … |
| A cash drawer closed with a surplus/shortage | `lr.pos.cash.drawer.write()` override | `drawer_difference` |
| A POS session closed with a cash difference | `pos.session.close_session_from_ui()` override | `drawer_difference` (origin `session_close`) |
| A supervisor PIN that matches nobody with the required capability | `hr.employee._lr_approver_from_pin()` override | `pin_failed` |
| Session-level reconciliation (Σ payments vs Σ orders) | computed fields on `pos.session` | *(no event — live KPI fields)* |

Everything downstream — reports, dashboard, evidence packs, daily review — consumes the resulting
`lr.audit.event` rows; see [audit_catalog_and_events.md](../audit_catalog_and_events.md) and
[audit_review_reporting_and_dashboard.md](../audit_review_reporting_and_dashboard.md).

### Design contract

These five rules explain almost every line of code in this module and should be preserved by any change:

1. **Observe, never re-validate.** `lr.pos.operation.log()` already checked permissions, and
   `hr.employee._lr_approver_from_pin()` already performed the PIN comparison. This module only
   stores the evidence (reason, approver, amounts).
2. **Never block the flow.** Logging failures degrade to an empty recordset; `_lr_log()` returns
   `self.browse()` when the kind is missing from the catalog.
3. **Never persist credentials.** The PIN, its hash, or any derivative is never written anywhere.
4. **Escalate by context.** The same operation can produce different kinds depending on the state
   of the order (see `void` → `void_after_payment`).
5. **Idempotent where a retry is possible.** Session close and drawer difference are guarded so a
   network retry does not duplicate evidence.

---

## 2. Components

| File | Component | Role |
|---|---|---|
| `extra-addons/la_recaida_audit/models/lr_pos_operation.py` | `LrPosOperation` (+ `KIND_BY_OPERATION`, `PAID_STATES`) | Maps an audited POS operation into an audit event |
| `extra-addons/la_recaida_audit/models/lr_pos_cash_drawer.py` | `LrPosCashDrawer` | Emits `drawer_difference` when a drawer is closed with a non-zero difference |
| `extra-addons/la_recaida_audit/models/pos_session.py` | `PosSession` | Live reconciliation fields + `drawer_difference` on session close |
| `extra-addons/la_recaida_audit/models/hr_employee.py` | `HrEmployee` | Records failed authorisation PINs as `pin_failed` |

### 2.1 External components this module extends (owned elsewhere)

| Model | Owner page | What is inherited |
|---|---|---|
| `lr.pos.operation` | [la_recaida_pos_ops_addon.md](../../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon.md) | `log(operation_type, **vals)` |
| `lr.pos.cash.drawer` | [pos_employee_operations.md](../../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon/pos_employee_operations.md) | `write()` over already-closed drawers |
| `pos.session` | same | `close_session_from_ui(payment_method_closing)` |
| `hr.employee` | same | `_lr_approver_from_pin(pin, capability, config)` |
| `lr.audit.event` | [audit_catalog_and_events.md](../audit_catalog_and_events.md) | `_lr_log(kind_code, **vals)` |
| `lr.audit.kind` | same | Catalog of kinds, severity, `requires_reason`, `requires_approver` |

---

## 3. Architecture

```mermaid
flowchart TD
    subgraph posfront["POS frontend assets"]
        UI["pos_audit_panel.js / pos_pin_failure.js"]
    end

    subgraph ops["la_recaida_pos_ops"]
        OPLOG["lr.pos.operation.log()"]
        OPREC["lr.pos.operation record"]
    end

    subgraph emp["la_recaida_employees"]
        PINFN["hr.employee._lr_approver_from_pin()"]
        DRAWER["lr.pos.cash.drawer (lr_close / write)"]
        SESS["pos.session.close_session_from_ui()"]
    end

    subgraph audit["la_recaida_audit (this module)"]
        OPH["LrPosOperation._lr_audit_from_operation()"]
        DRH["LrPosCashDrawer.write()"]
        SCH["PosSession.close_session_from_ui()"]
        PINH["HrEmployee._lr_approver_from_pin()"]
        RECON["PosSession._compute_lr_audit_reconciliation()"]
    end

    subgraph core["Audit core (other pages)"]
        EVENT["lr.audit.event._lr_log()"]
        KIND["lr.audit.kind catalog"]
        SEAL["hash chain sealing (res.company head)"]
    end

    OPLOG --> OPREC
    OPLOG --> OPH
    DRAWER --> DRH
    SESS --> SCH
    PINFN --> PINH

    OPH --> EVENT
    DRH --> EVENT
    SCH --> EVENT
    PINH --> EVENT

    UI -.->|"lr_audit_report_pin_failure (pos.config)"| EVENT
    EVENT --> KIND
    EVENT --> SEAL

    RECON -.->|"reads orders, payments, tip lines"| EVENT
```

**Reading the diagram:** solid arrows are the write path (evidence creation). The dashed arrows are
peripheral: the frontend reports a locally-detected PIN failure directly through
`pos.config.lr_audit_report_pin_failure()` — documented in
[pos_audit_integration_console_and_exports.md](pos_audit_integration_console_and_exports.md) — and
the reconciliation compute reads the same orders/payments the events describe.

---

## 4. `LrPosOperation` — operation to audit event

`extra-addons/la_recaida_audit/models/lr_pos_operation.py` is the widest surface of the module: it
converts **every** audited POS operation into an event.

### 4.1 Interception point

```python
@api.private
@api.model
def log(self, operation_type, **vals):
    operation = super().log(operation_type, **vals)
    self._lr_audit_from_operation(operation)
    return operation
```

The override wraps the parent and **always returns the original record**; the audit conversion is a
side effect. `@api.private` keeps `log()` out of the public RPC surface.

### 4.2 Kind mapping (`KIND_BY_OPERATION`)

| `lr.pos.operation.operation_type` | Audit kind code | Severity in catalog (`data/lr_audit_kind_data.xml`) |
|---|---|---|
| `void` | `void`, escalated to `void_after_payment` if the order is already paid | info / **critical** |
| `delete_sent_line` | `line_deleted_sent` | critical |
| `discount_override` | `discount_override` | warn |
| `price_override` | `price_override` | warn |
| `refund_override` | `refund_override` | critical |
| `cancel_override` | `cancel_order` | critical |
| `cash_override` | `cash_out` | warn |
| `preset_override` | `preset_override` | warn |
| `table_abandoned` | `abandoned_order` | warn |
| `split_check` | `check_split` | info (no reason required) |
| `combine_check` | `check_merge` | info (no reason required) |
| `undo_split` | `undo_split` | info (no reason required) |
| `move_item` | `move_item` | info (no reason required) |
| `split_item` | `split_item` | info (no reason required) |
| `transfer_server` | `transfer_server` | info (no reason required) |
| `table_transfer` | `table_transfer` | info (no reason required) |

Operation types **deliberately not converted** (operational noise, no evidentiary value):
`reservation_create`, `reservation_cancel`, `reservation_no_show`, `reservation_seat`,
`fire_course`, `table_check_requested`, `table_cleaning`, `table_blocked`, `table_state_clear`.

> ⚠️ **Known gap:** `lr.pos.operation` defines the selection value `transfer_table`, but
> `KIND_BY_OPERATION` is keyed on `table_transfer`. Because `_lr_audit_from_operation()` uses
> `KIND_BY_OPERATION.get(...)` and silently returns when the key is absent, table transfers emitted
> as `transfer_table` produce **no audit event**. Fixing it requires adding
> `"transfer_table": "table_transfer"` to the dict (the `lr.audit.kind` record already exists).

### 4.3 Escalation rule

```mermaid
flowchart LR
    A["operation_type = void"] --> B{"source_order_id.state in PAID_STATES?"}
    B -->|"paid / done / invoiced"| C["kind_code = void_after_payment (critical, requires approver)"]
    B -->|"draft or no order"| D["kind_code = void (info)"]
    C --> E["_lr_log(kind_code, ...)"]
    D --> E
```

`PAID_STATES = ("paid", "done", "invoiced")` is defined locally in this file. It is intentionally
**broader** than `pos_session.PAID_STATES` (see §6.1), because an invoiced order is also a
post-payment void.

### 4.4 Field mapping

| `lr.audit.event` field | Source |
|---|---|
| `kind_id` | resolved from `kind_code` via `_lr_log()` → `lr.audit.kind` |
| `occurred_at` | `operation.create_date` (the fact time, not the insert time) |
| `user_id` | `operation.user_id` (the Odoo user; forced to `env.user` by the parent `log()`) |
| `employee_id` | `operation.requester_id` — who asked for the exception |
| `approver_id` | `operation.approver_id` — who authorised it |
| `session_id`, `config_id`, `order_id` | taken from `operation.source_order_id` (blank if the operation has no source order) |
| `line_id` | `operation.line_ids[:1]` |
| `table_id` | `operation.table_id` |
| `amount` | Σ `price_subtotal_incl` of `operation.line_ids`; `0.0` when the operation touches no line |
| `currency_id` | `operation.company_id.currency_id` |
| `reason_note` | `operation.reason` (free text captured by the POS) |
| `new_value` | `operation.payload` (evidence string set by the caller, e.g. `drawer=… employee=…`) |
| `company_id` | `operation.company_id` |

Note that the free-text reason goes into `reason_note`, not `reason_id`: the POS does not pick a
typed reason, so `is_compliant` is satisfied by the note (see §7.2).

---

## 5. `LrPosCashDrawer` — drawer difference on close

`extra-addons/la_recaida_audit/models/lr_pos_cash_drawer.py` wraps `write()` and captures the
transition that matters: **an open/paused drawer becoming `closed` with a non-zero difference**.

```mermaid
sequenceDiagram
    autonumber
    participant E as hr.employee cashier
    participant D as lr.pos.cash.drawer
    participant H as LrPosCashDrawer audit hook
    participant Ev as lr.audit.event

    E->>D: lr_close(counted_amount, note)
    D->>D: compute expected, difference, counted_by_id
    D->>H: write({state: closed, difference_amount: X, ...})
    H->>H: snapshot (state, bool(difference_amount)) per drawer
    H->>D: super().write(vals)
    H->>H: for each drawer: was_open != closed and now closed and difference_amount
    alt difference is non-zero
        H->>Ev: _lr_log("drawer_difference", employee_id, approver_id=counted_by_id, amount, ...)
    end
    H-->>D: result
```

Details worth knowing:

* The snapshot uses `bool(drawer.difference_amount)` before and after, so **re-writes on an already
  closed drawer never re-emit** the event (a closed drawer is immutable anyway —
  `lr.pos.cash.drawer.write()` raises `UserError` when any drawer in the recordset is closed).
* `employee_id` is the drawer owner (`drawer.employee_id`); `approver_id` is `drawer.counted_by_id`,
  i.e. the person who physically counted — which is the supervisor when a manager counted someone
  else's drawer.
* `new_value` is the human-readable pair `esperado=<expected> contado=<counted>`.
* `reason_note` carries `drawer.note`. When `lr_drawer_require_note` is set on the POS config, the
  employees add-on already forces a note of ≥ 3 characters before allowing the close, so the event
  is normally compliant.
* The kind `drawer_difference` requires an approver in the catalog; the event therefore lands in the
  reports as `missing_approver` whenever `counted_by_id` ends up equal to the drawer owner.

---

## 6. `PosSession` — reconciliation KPIs and session-close evidence

`extra-addons/la_recaida_audit/models/pos_session.py` has two distinct responsibilities.

### 6.1 Live reconciliation fields (no event, no stored columns)

Seven non-stored computed fields expose the classic "I2" invariant **Σ payments = Σ orders** per
session:

| Field | Meaning |
|---|---|
| `lr_audit_order_total` | Σ `pos.order.amount_total` (tax and tips included) for orders in `paid` / `done` |
| `lr_audit_payment_total` | Σ `pos.payment.amount` (change appears as a negative payment) |
| `lr_audit_change_total` | Σ of the negative payments, sign-flipped |
| `lr_audit_tax_total` | Σ `pos.order.amount_tax` |
| `lr_audit_tip_total` | Σ `pos.order.line.price_subtotal_incl` where `lr_is_tip = True` and `lr_session_id = session` |
| `lr_audit_difference` | `payment_total − order_total`; must be zero |
| `lr_audit_balanced` | `currency.is_zero(difference)` |

```mermaid
flowchart LR
    S["pos.session (recordset)"] --> O["pos.order read_group<br/>state in (paid, done)"]
    S --> P["pos.payment read_group<br/>all payments"]
    S --> C["pos.payment read_group<br/>amount < 0 (change)"]
    S --> T["pos.order.line read_group<br/>lr_session_id + lr_is_tip"]
    O --> F["_compute_lr_audit_reconciliation()"]
    P --> F
    C --> F
    T --> F
    F --> K["lr_audit_difference / lr_audit_balanced"]
```

Implementation notes:

* **Nothing is stored.** The docstring is explicit: a stale audit report is worse than a slow one.
  Cost is four `_read_group` calls per *batch* of sessions, not per record.
* `pos.order` is read with `with_context(active_test=False)` so archived orders still count.
* `_search_lr_audit_difference(operator, value)` exists because the difference is not an SQL column:
  it materialises `self.search([])` and filters in Python, returning `[("id", "in", matching)]`. It
  honours record rules (it uses `self.search([])`, not `sudo()`), but is **O(sessions)** — use it
  for list filters, not in hot loops.

### 6.2 `close_session_from_ui()` — `drawer_difference` with origin `session_close`

The core seats the closing difference in the bank statement, but until this override it left no
trace in `lr.audit.event`. The override watches the UI-driven close and, when a difference exists,
records it **without touching the accounting moves**.

```mermaid
sequenceDiagram
    autonumber
    participant POS as POS closing dialog
    participant S as pos.session
    participant Cfg as pos.config
    participant Ev as lr.audit.event

    POS->>S: close_session_from_ui(payment_method_closing)
    S->>Cfg: _get_cash_payment_method()
    S->>S: expected = bank_statement.balance_end or _get_opening_balance()
    S->>S: was_closed = state == closed
    S->>S: super().close_session_from_ui(...)
    S->>S: guard: cash_pm and not was_closed and result.status and state == closed
    S->>S: counted = payment_method_closing[cash_pm.id], float()
    S->>S: difference = round(counted - expected)
    alt difference is zero
        S-->>POS: result (no event)
    else difference non-zero
        S->>Ev: search_count(session_id, kind=drawer_difference, origin=session_close)
        alt already logged (network retry)
            S-->>POS: result (no duplicate)
        else first time
            S->>Ev: _lr_log("drawer_difference", origin="session_close", ...)
            S-->>POS: result
        end
    end
```

Key properties:

* **Failure tolerant.** Every early return exists so that a missing payment method, a bad float, a
  rejected close (`result.get("status")` falsy), or a session that never reached `closed` simply
  skips logging — the POS flow is never disturbed.
* **Non-duplicating.** The `search_count` on `(session_id, kind_id.code = drawer_difference,
  origin = session_close)` is the idempotency key. The comment is explicit: the session is closed
  once, but the POS may retry after a network cut.
* **Actor resolution.** Uses `self._lr_closing_actor()` if available (it is — defined in
  `la_recaida_employees/models/pos_session.py`, which prefers `current_cashier_id` **only** when
  that employee authenticated in this session), otherwise falls back to
  `hr.employee._lr_actor_employee()`.
* **Human-readable evidence.** `reason_note` distinguishes `sobrante` / `faltante` and states the
  always-true fact at this point in the flow: *"Sin una segunda persona que autorice el cierre."*
  `new_value` records `esperado=<expected> contado=<counted>`; `amount` is the signed difference.
* The event is created through `sudo()` (the closing cashier may not hold `lr.audit.event` write
  rights) but is still attributed to the actor employee and the config/session.

---

## 7. `HrEmployee` — PIN failure evidence

`extra-addons/la_recaida_audit/models/hr_employee.py` extends the supervisor-PIN resolver so that a
failed authorisation attempt leaves a trace. The real validation stays in `la_recaida_employees`;
this override only decorates it.

```python
@api.model
def _lr_approver_from_pin(self, pin, capability, config=None):
    approver = super()._lr_approver_from_pin(pin, capability, config)
    pin = str(pin or "")
    if not approver and pin and len(pin) <= 20 and config:
        actor = self._lr_actor_employee()
        self.env["lr.audit.event"]._lr_log(
            "pin_failed",
            employee_id=actor.id if actor else False,
            config_id=config.id,
            reason_note="PIN de autorización incorrecto",
            origin="pos",
            company_id=config.company_id.id,
        )
    return approver
```

The guard conditions are the interesting part:

| Condition | Why |
|---|---|
| `not approver` | Only failures are recorded; successes are already evidenced through the operation they authorised |
| `pin` | An empty PIN means the UI did not offer one (no approval attempted), not a wrong guess |
| `len(pin) <= 20` | Defensive bound so a malformed payload cannot inflate the audit table with garbage |
| `config` | Without a POS there is no scope to attribute the event to |

`origin="pos"` marks the source. The **PIN value is never stored** — only the fact and the actor.

Two producers write `pin_failed`:

```mermaid
flowchart LR
    A["Supervisor PIN typed on the server path<br/>(approval of a sensitive action)"] --> B["HrEmployee._lr_approver_from_pin()"]
    B --> E["lr.audit.event kind=pin_failed<br/>origin=pos, reason_note='PIN de autorización incorrecto'"]

    C["PIN typed in the POS login / local gate"] --> D["pos.config.lr_audit_report_pin_failure()<br/>(frontend: pos_pin_failure.js)"]
    D --> E
```

Because the client compares the login PIN locally, the server would otherwise never see the attempt;
the frontend fire-and-forget RPC fills that blind spot. It lives in
[pos_audit_integration_console_and_exports.md](pos_audit_integration_console_and_exports.md) and
[audit_frontend_assets.md](../audit_frontend_assets.md).

The employees add-on also throttles PIN attempts (`_lr_pin_throttle`, 5 failures in 10 minutes →
5-minute lock, stored in `ir.config_parameter`). That is a *control*; this module's `pin_failed`
event is the *evidence* — the two are complementary and neither replaces the other.

---

## 8. Event field matrix (all producers)

| Producer | kind | `employee_id` | `approver_id` | money | `origin` | idempotency key |
|---|---|---|---|---|---|---|
| `_lr_audit_from_operation` | mapped code | `requester_id` | `approver_id` | Σ line totals | *unset* | none (each operation is unique) |
| `LrPosCashDrawer.write` | `drawer_difference` | drawer owner | `counted_by_id` | `difference_amount` | *unset* | state transition open→closed |
| `PosSession.close_session_from_ui` | `drawer_difference` | closing actor | *unset* | counted − expected | `session_close` | `search_count` on (session, kind, origin) |
| `HrEmployee._lr_approver_from_pin` | `pin_failed` | current actor | *unset* | none | `pos` | none (each attempt is evidence) |
| `pos.config.lr_audit_report_pin_failure` | `pin_failed` | *unset* | *unset* | none | `pos` | none |

All rows land in `lr.audit.event`, where `create()` seals a SHA-256 hash chain per company and
`write()` / `unlink()` raise `AccessError`. Inmuntability, retention
(`MIN_RETENTION_YEARS`, `retention_until`) and the compliance computation are documented in
[audit_catalog_and_events.md](../audit_catalog_and_events.md).

### 8.1 How `is_compliant` reacts to these events

`is_compliant` is computed on the event from the *kind* and the *reason* catalog:

* a kind with `requires_reason = True` (default) needs `reason_id` **or** a non-blank `reason_note` —
  every producer here supplies `reason_note`, so reason compliance holds by construction;
* a kind with `requires_approver = True` (or a reason that requires it) needs an `approver_id`
  **different from** `employee_id`. This is why `void_after_payment`, `line_deleted_sent`,
  `discount_override`, `price_override`, `refund_override`, `cancel_order`, `cash_out`,
  `preset_override`, `drawer_difference` surface as `missing_approver` when the supervisor PIN was
  not actually captured.

---

## 9. Where the events are consumed

```mermaid
flowchart TD
    EV["lr.audit.event<br/>(written by this module)"]
    EV --> RP["lr.audit.report<br/>exception rate per employee"]
    EV --> DB["lr.audit.dashboard<br/>owner KPI view"]
    EV --> PN["pos.config.lr_audit_panel()<br/>manager console in the POS"]
    EV --> PK["lr.audit.pack<br/>ZIP + manifest + hash chain"]
    EV --> RV["lr.audit.review<br/>daily exception checklist"]
    EV --> RC["pos.session reconciliation<br/>lr_audit_difference"]

    RC --> PN
```

* [audit_review_reporting_and_dashboard.md](../audit_review_reporting_and_dashboard.md) — employee
  exception reports, void-rate thresholds (`lr_audit_void_max_pct`, `lr_audit_comp_max_pct`), daily
  review.
* [pos_audit_integration_console_and_exports.md](pos_audit_integration_console_and_exports.md) — the
  manager console panel, CSV/PDF exports, and the client-side PIN-failure reporter.
* [pos_audit_integration_order_and_tip_forensics.md](pos_audit_integration_order_and_tip_forensics.md)
  — tip edits/removals and offline/clock-skew events that follow the same `_lr_log()` contract.
* [audit_company_configuration.md](../audit_company_configuration.md) — retention years, delivery
  e-mails and the company hash head (`res.company.lr_audit_head_hash`, `lr_audit_seq`).

---

## 10. Cross-add-on dependency map

```mermaid
flowchart LR
    OPS["la_recaida_pos_ops<br/>lr.pos.operation"] --> AUD["la_recaida_audit<br/>(this module)"]
    EMP["la_recaida_employees<br/>lr.pos.cash.drawer, hr.employee, pos.session"] --> AUD
    INV["la_recaida_inventory<br/>LrPosOperation extension"] --> AUD
    AUD --> LOG["auditlog<br/>generic field-change trail"]

    AUD --> BRD["la_recaida_branding<br/>lr_is_pos_manager authority"]
    AUD --> ADM["la_recaida_pos_admin<br/>auditlog rules"]
```

`extra-addons/la_recaida_audit/__manifest__.py` declares the dependency list and the data files that
seed the catalog (`data/lr_audit_kind_data.xml`, `data/lr_audit_reason_data.xml`,
`data/ir_sequence_data.xml`, `data/ir_cron_data.xml`). The generic `auditlog` trail
([auditlog_addon.md](../../auditlog_addon.md)) is a separate, complementary mechanism: it records
field-level model changes, while this module records **business exceptions** with approval,
amount and reason.

---

## 11. Extending the module

### Adding a new audited operation type

1. Add the selection value to `lr.pos.operation.operation_type` in `la_recaida_pos_ops`.
2. Add the kind record to `extra-addons/la_recaida_audit/data/lr_audit_kind_data.xml`
   (note the block is `noupdate="1"` — on an existing database the new record requires an
   `ir.model.data` entry that does not already exist, or a manual upgrade path).
3. Add the code ↔ code pair to `KIND_BY_OPERATION` in
   `extra-addons/la_recaida_audit/models/lr_pos_operation.py`.

**Order matters for step 2 vs 3**: if the kind is missing, `_lr_log()` returns an empty recordset and
the event is silently dropped (by design — a partial catalog must never break a sale).

### Adding a new evidence source

Follow the existing pattern: wrap the method that already performs the validation, `super()` first,
then emit through `self.env["lr.audit.event"]._lr_log(kind_code, ...)` using `sudo()` only when the
caller cannot legitimately write events. Never raise from the wrapper and never copy credentials
into the event.

### Checklist before merging a change here

- [ ] Does the new code avoid raising from the audit path?
- [ ] Does it avoid storing the PIN, its hash or any derivative?
- [ ] Is `occurred_at` the time of the fact rather than `now()` when the fact is historical?
- [ ] Is there an idempotency guard if the caller can be retried?
- [ ] Does the emitted kind exist in `data/lr_audit_kind_data.xml` with the intended
      `requires_approver` / `requires_reason` / `severity`?
- [ ] Does the frozen computed field list on `pos.session` still match the `@api.depends` list?

---

## 12. Related pages

* Parent: [pos_audit_integration.md](../pos_audit_integration.md)
* Siblings: [pos_audit_integration_console_and_exports.md](pos_audit_integration_console_and_exports.md),
  [pos_audit_integration_order_and_tip_forensics.md](pos_audit_integration_order_and_tip_forensics.md)
* Add-on overview: [la_recaida_audit_addon.md](../../la_recaida_audit_addon.md)
* Section overview: [Audit_capture,_reporting,_and_compliance.md](../../../Audit_capture,_reporting,_and_compliance.md)
