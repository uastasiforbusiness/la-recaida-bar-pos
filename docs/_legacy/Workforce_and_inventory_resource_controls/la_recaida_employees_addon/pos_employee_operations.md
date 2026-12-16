# POS Employee Operations

Server-side enforcement of **what an employee is allowed to do while operating the Point of Sale**, and custody of the **cash drawer** that employee handles inside a `pos.session`.

This page documents the `pos_employee_operations` slice of the `la_recaida_employees` add-on. It covers the five models that extend the POS core models (`pos.config`, `pos.order`, `pos.order.line`, `pos.session`) plus the `lr.pos.cash.drawer` model they share.

---

## 1. Purpose and scope

`la_recaida_employees` gives every POS operator an identity with a **role** and a set of **capability flags** (see [employee_master_data_and_scheduling.md](employee_master_data_and_scheduling.md) for the master data and the role presets). This module turns those flags into actual enforcement, and adds the physical-money side of the shift.

| Concern | Enforced where |
|---|---|
| Who takes an order / cancels / deletes an order | `pos.order` |
| Discounts, manual price changes and refunds on a line | `pos.order.line` |
| Who receives cash, and with which open drawer | `pos.order` + `lr.pos.cash.drawer` |
| Opening, pausing and counting the drawer of a shift | `lr.pos.cash.drawer` |
| Who may see the expected cash before counting (blind close) | `pos.session` |
| Cash in / cash out of the register | `pos.session` (with `res.users._has_cash_move_permission`) |
| Whether the POS requires an open drawer to take cash | `pos.config` |

**Explicit non-goals** — handled by sibling and neighbour modules, not here:

* Employee CRUD, PIN validation, attendance and the "Personal" screen → [employee_master_data_and_scheduling.md](employee_master_data_and_scheduling.md) and [employee_pos_frontend.md](employee_pos_frontend.md).
* Role presets / capability backfill / security groups → [addon_bootstrap_and_registration.md](addon_bootstrap_and_registration.md).
* Pay-role gating (`LR_PAY_ROLES`) and receipt printing → [la_recaida_branding_addon.md](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md).
* Persistence of `lr.pos.operation` audit rows → [la_recaida_pos_ops_addon.md](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon.md).
* Bank-deposit bookkeeping and the manager console checklist → [la_recaida_pos_admin_addon.md](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon.md).
* Drawer-difference audit events (`drawer_difference`) and the immutable hash chain → [la_recaida_audit_addon.md](../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon.md).

---

## 2. Architecture overview

```mermaid
flowchart TD
    subgraph FE["POS frontend (OWL)"]
        A1["pos_approval.js - reason + manager PIN"]
        A2["pos_actor_patches.js - loggedCashier id"]
        A3["pos_blind_close.js - closing popup"]
    end

    subgraph CORE["Odoo POS models (this module)"]
        OC["pos.order<br/>actor + capability guards"]
        OLC["pos.order.line<br/>discount / price / refund guards"]
        OSC["pos.session<br/>blind close + cash moves"]
        PC["pos.config<br/>drawer settings"]
        DR["lr.pos.cash.drawer<br/>custody of the till"]
    end

    subgraph DEP["Dependencies"]
        HE["hr.employee<br/>_lr_has_capability / _lr_actor_employee /<br/>_lr_approver_from_context"]
        SEC["_security._LR_SKIP_CAPACITY<br/>trusted server-side sentinel"]
        OP["lr.pos.operation<br/>approval trail"]
        AUD["lr.audit.event<br/>drawer_difference"]
    end

    A1 -->|"context: lr_approver_pin + lr_approval_reason"| OC
    A2 -->|"context: current_cashier_id"| OSC
    A3 -->|"get_closing_control_data"| OSC

    OC --> HE
    OC --> DR
    OLC --> HE
    OLC --> SEC
    OSC --> HE
    OSC --> DR
    DR --> HE

    HE --> OP
    DR -.->|"write hook in la_recaida_audit"| AUD
```

### Layering of a single guarded write

Every guarded operation follows the same three-step pipeline:

```mermaid
sequenceDiagram
    participant POS as POS client
    participant M as pos.order / pos.order.line
    participant E as hr.employee
    participant D as lr.pos.cash.drawer
    participant O as lr.pos.operation

    POS->>M: write(vals) with context actor
    M->>M: skip sentinel? (lr_skip_capacity_check)
    M->>E: _lr_actor_employee(config)
    alt actor lacks capability
        M->>E: _lr_approver_from_context(cap, config)
        E-->>M: approver + reason (PIN ok) or empty
        alt approver found
            M->>O: _lr_log_approval(type, requester, approver, reason)
        else no approver
            M-->>POS: AccessError
        end
    end
    opt cash payment
        M->>D: _lr_active_for_session(session)
        D-->>M: drawer open? owner is actor?
    end
    M-->>POS: super().write(vals)
```

### Cross-cutting primitives

Three primitives, all defined outside this module, are used everywhere here. Understanding them is a prerequisite for reading any guard in this page.

| Primitive | Defined in | Contract |
|---|---|---|
| `hr.employee._lr_actor_employee(config)` | `la_recaida_employees/models/hr_employee.py` | Resolves the *acting employee* from the authenticated user. `current_cashier_id` from the RPC context is only a hint: it is accepted for a POS manager, or for an employee with no Odoo user that is logged into an open session of *that* config. Returns an empty recordset when in doubt, and every guard in this module treats "no actor" as "do not apply client-side liability" (see the note below). |
| `hr.employee._lr_has_capability(cap, config)` | same file | Effective capability = employee is active **and** has an effective role != `none` in `config` **and** the boolean flag is set. Revoking the role therefore revokes everything, even if the flag stays `True`. |
| `hr.employee._lr_approver_from_context(cap, config)` | same file | Reads `lr_approver_pin` + `lr_approval_reason` from the context, throttles failed attempts, matches the PIN with `consteq` against active managers that hold `cap`, and requires a reason of ≥ 3 characters. Returns `(approver, reason)` or an empty approver. |

> **Fail-closed vs. fail-open by design.** When no actor can be resolved (cron, data migration, offline sync that lands later), the capability guards *here* let the write through, because payment authorization is decided fail-closed in [la_recaida_branding_addon.md](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md) (`_lr_check_pay_role` denies on empty actor). The only place in this module that is fail-closed on its own is `cancel_order_from_pos`, where a POS-originated call (`device_identifier` present) with no actor raises.

> **The skip sentinel.** `models/_security.py` exports `_LR_SKIP_CAPACITY = object()` — a unique Python object, *not* a boolean. Guards check `self.env.context.get("lr_skip_capacity_check") is _LR_SKIP_CAPACITY`, so a JSON-RPC client can never forge it: the value has to be the in-process object. It is used by internal flows (migrations, the employee archive path, tests) to bypass capacity checks without opening a hole in the RPC surface.

### Approval trail

Every override accepted through a manager PIN is written with `hr.employee._lr_log_approval(...)`, which creates an `lr.pos.operation` row of type `discount_override`, `price_override`, `refund_override`, `cancel_override` or `cash_override` carrying `requester_id`, `approver_id`, `reason` and a free-form `payload`. The PIN itself is never persisted. See [pos_audit_integration_operation_events.md](../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon/pos_audit_integration/pos_audit_integration_operation_events.md) for the audit-side consumer of those rows.

---

## 3. Sub-modules

### 3.1 Cash drawer custody
[Cash drawer and POS configuration →](pos_employee_operations/pos_employee_operations_cash_drawer.md)

The `lr.pos.cash.drawer` model and the `pos.config` settings that govern it. One drawer per shift: `open` → `paused` (counting) → `closed`, with an `expected_amount` computed from the same definition the POS core uses for closing (`cash` payments of non-invoiced orders plus `bank_statement_line_ids` movements, over the drawer's opening float). Closed drawers are write- and unlink-immutable. Only the drawer owner, a logged-in manager, or a manager PIN can operate it.

### 3.2 Order and line guards
[Order and order-line guards →](pos_employee_operations/pos_employee_operations_order_guards.md)

The capability gates on `pos.order` (`lr_can_take_orders`, `lr_can_delete_order`, `lr_can_pay`) and on `pos.order.line` (`lr_can_refund`, `lr_can_discount` + `lr_discount_limit_pct`, `lr_can_change_price`, `lr_can_delete_unsent_line`). Two ideas drive the design: the guard runs on **`create` as well as `write`** (the POS sync inserts lines with x2many commands, so a write-only guard is not enough and would let the KDS print a rejected line), and **price overrides are only `price_type == 'manual'`** — pricelists and promotions (`automatic`) are never treated as a manual override.

### 3.3 Session and cash controls
[Session closing, blind count and cash movements →](pos_employee_operations/pos_employee_operations_session_controls.md)

`pos.session` overrides: the blind cash close (`get_closing_control_data` strips `amount`, `opening` and `payment_amount` server-side when the closing actor lacks `lr_blind_cash_close`, and flags `blind: true` for the UI), the optional block on closing while employees are still clocked in (`lr_drawer_block_clocked_in`), and `try_cash_in_out`, which requires the actor to be logged into *this* session and to hold `lr_can_cash_in_out` (or a manager PIN), plus drawer ownership when a drawer is open.

---

## 4. Module relationships

```mermaid
flowchart LR
    EMP["la_recaida_employees<br/>(this addon)"]
    BRD["la_recaida_branding<br/>lr_is_pos_manager, pay role, receipts"]
    OPS["la_recaida_pos_ops<br/>lr.pos.operation"]
    ADM["la_recaida_pos_admin<br/>drawer console, deposit, checklist"]
    AUD["la_recaida_audit<br/>lr.audit.event, drawer_difference"]
    INV["la_recaida_inventory<br/>consumption on payment"]
    CFG["la_recaida_pos_config<br/>POS config backup/import"]

    EMP -->|"depends on"| BRD
    EMP -->|"_lr_log_approval writes"| OPS
    ADM -->|"lr_open_drawer / lr_close / _lr_expected_at"| EMP
    ADM -->|"lr_cash_float_amount, lr_require_open_drawer"| EMP
    AUD -->|"extends lr.pos.cash.drawer.write"| EMP
    CFG -->|"exports lr_drawer_* config fields"| EMP
    OPS -->|"order lines, payments"| INV
```

Notes on the arrows that point *into* this module:

* **`la_recaida_pos_admin`** is the manager-facing console. `PosConfig.lr_admin_snapshot`, `lr_open_drawer_for_employee` and `lr_close_drawer` call `lr.pos.cash.drawer.lr_open_drawer` / `lr_close` and read `_lr_expected_at`. The close path passes `lr_pos_manager_console=True` in the context, which `_lr_check_owner_or_manager` recognises as a valid authority. `lr_register_deposit` on `pos.session` is a separate deposit bookkeeping concern (`lr_deposit_amount`, `lr_day_complete`), paired with the `lr_drawer_deposit_required` flag exposed here and surfaced as a checklist item.
* **`la_recaida_audit`** extends `lr.pos.cash.drawer.write` to emit an `lr.audit.event` of type `drawer_difference` whenever a drawer transitions to `closed` with a non-zero `difference_amount`. That is why `lr_close` writes `state`, `difference_amount` and the rest in a single `write()` call.
* **`la_recaida_pos_config`** serialises `lr_cash_float_amount`, `lr_drawer_require_note`, `lr_drawer_deposit_required`, `lr_drawer_block_clocked_in` and `lr_require_open_drawer` in its export/import payload (`lr.config.export` / `lr.config.import`), so the drawer policy travels with the POS configuration.

---

## 5. Configuration reference

All knobs live on `pos.config` and are also editable from the manager console (`lr_config_data` / `lr_config_save` in `la_recaida_pos_admin`).

| Field | Default | Effect |
|---|---|---|
| `lr_cash_float_amount` | `0.0` | Suggested opening float for a drawer when there is no previous counted amount in the session. |
| `lr_drawer_require_note` | `True` | A difference (surplus or shortage) forces a counting note of ≥ 3 characters. |
| `lr_drawer_deposit_required` | `True` | The console checklist keeps the bank deposit as pending until it is registered. |
| `lr_drawer_block_clocked_in` | `False` | When off, the close checklist only warns about employees without check-out. When on, `close_session_from_ui` raises and refuses the close. |
| `lr_require_open_drawer` | `False` | When on, any cash payment requires an `open` drawer in the session. Kept off so the bar is not blocked from charging. |

A `@api.constrains` on the four role lists (`supervised_`, `restrictive_`, `cashier_`, `manager_employee_ids`) rejects any employee appearing in two of them at once, as a safety net for writes that bypass the "Personal" screen (the console, the settings form). The single legitimate writer of those lists is `hr.employee.lr_pos_employee_save`, documented in [employee_master_data_and_scheduling.md](employee_master_data_and_scheduling.md).

---

## 6. Testing

The employee/POS-operator behaviour is covered by the Playwright end-to-end suite in `qa/`:

* `qa/package.json` → `npm run test:personal` runs `specs/personal.spec.mjs`, the "Personal" screen tour (roles, capabilities, attendance).
* `npm run test:writes` (`QA_ALLOW_WRITES=1 playwright test specs/cobro.spec.mjs specs/dividir.spec.mjs specs/reembolso.spec.mjs`) exercises the guarded flows end to end: charging (pay capability + drawer), split check, and refunds.

Server-side guards are additionally exercised by the module's own `static/tests/tours/*`, loaded into `web.assets_tests` per the manifest.

---

## 7. Reading guide by task

| I need to… | Go to |
|---|---|
| Understand why a cashier cannot charge or a waiter cannot open a drawer | [pos_employee_operations/pos_employee_operations_cash_drawer.md](pos_employee_operations/pos_employee_operations_cash_drawer.md) |
| Add a new guarded action on orders or lines | [pos_employee_operations/pos_employee_operations_order_guards.md](pos_employee_operations/pos_employee_operations_order_guards.md) |
| Change what the closing popup shows, or the cash in/out rules | [pos_employee_operations/pos_employee_operations_session_controls.md](pos_employee_operations/pos_employee_operations_session_controls.md) |
| Change role presets or add a capability flag | [employee_master_data_and_scheduling.md](employee_master_data_and_scheduling.md) |
| Wire a new capability into the POS frontend | [employee_pos_frontend.md](employee_pos_frontend.md) |
| Know when a capability backfill is needed after an upgrade | [addon_bootstrap_and_registration.md](addon_bootstrap_and_registration.md) |
| Understand the audit trail of an approved override | [pos_audit_integration_operation_events.md](../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon/pos_audit_integration/pos_audit_integration_operation_events.md) |
