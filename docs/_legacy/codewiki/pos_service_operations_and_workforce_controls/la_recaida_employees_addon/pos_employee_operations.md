# POS Employee Operations

Server-side enforcement layer of the **La Recaida Empleados** addon
(`extra-addons/la_recaida_employees`, manifest name *"La Recaida Empleados"*,
version `20.0.3.11.0`).

While the sibling page
[employee_master_and_access](employee_master_and_access.md) *defines* who an
employee is and which capabilities they own, this module *enforces* those
capabilities at runtime on the four places where money and orders actually
move in the bar:

1. **Order and order-line mutations** (`pos.order`, `pos.order.line`) —
   taking orders, paying, discounts, manual prices, refunds, cancellations and
   line deletions.
2. **The per-employee cash drawer** (`lr.pos.cash.drawer`) — opening, pausing,
   counting and closing a physical till, plus the expected-cash computation.
3. **POS session controls** (`pos.session`) — blind cash close, cash
   in/out moves and the "everyone clocked out" gate on session closing.
4. **POS configuration knobs** (`pos.config`) — the per-register switches that
   turn the drawer, blind-close and note-requirement rules on or off.

Everything is fail-closed: when no employee can be identified, the guard denies
instead of silently granting manager rights.

---

## Module manifest and wiring

| Aspect | Value |
| --- | --- |
| Addon path | `extra-addons/la_recaida_employees` |
| Depends | `hr`, `hr_attendance`, `pos_hr`, `point_of_sale`, `la_recaida_branding` |
| Python entry point | `extra-addons/la_recaida_employees/__init__.py` → `hooks`, `models`, `post_init_hook` |
| Post-install hook | `hooks.py::post_init_hook` |
| POS assets | `point_of_sale._assets_pos` (owned by [employee_pos_frontend](employee_pos_frontend.md)) |
| Licence | LGPL-3, installable |

### The install-time preset backfill

`hooks.py::post_init_hook(env)` applies the capability preset of the employee's
POS role to every employee that already sits in a role list
(`hr.employee._lr_backfill_role_presets(dry_run=False)`).

Two operational details matter:

- **Odoo only runs `post_init_hook` on install**, not on `-u` upgrades
  (`update_operation == 'install'` in `odoo/modules/loading.py`). After an
  upgrade the presets are *not* re-applied; run
  `scripts/backfill_employee_caps.py` instead — see
  [operational_scripts_recaida_bootstrap_and_backfill](../../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_recaida_bootstrap_and_backfill.md).
- The hook is **idempotent** (no writes when the preset already matches) and
  **never blocks an install**: any exception is logged with
  `_logger.exception` and swallowed, pointing the operator at the script.

---

## Architecture

```mermaid
flowchart TB
    subgraph frontend["POS Frontend - employee_pos_frontend"]
        BLIND["pos_blind_close.js"]
        APPROVAL["pos_approval.js lrAskApproval"]
        ACTORS["pos_actor_patches.js lrCashierId"]
    end

    subgraph module["pos_employee_operations - this module"]
        DRAWER["LrPosCashDrawer - lr.pos.cash.drawer"]
        ORDER["PosOrder guards"]
        LINE["PosOrderLine guards"]
        SESSION["PosSession controls"]
        CFG["PosConfig knobs"]
    end

    subgraph master["employee_master_and_access"]
        EMP["HrEmployee capabilities and actor resolution"]
        APPR["Approval engine - PIN + reason"]
        SEC["_security._LR_SKIP_CAPACITY"]
    end

    subgraph others["Other addons"]
        BRAND["la_recaida_branding - role pay guard"]
        OPS["la_recaida_pos_ops - lr.pos.operation"]
        REGCFG["la_recaida_pos_config - settings center"]
    end

    BLIND --> SESSION
    APPROVAL --> APPR
    ACTORS --> ORDER
    ORDER --> EMP
    LINE --> EMP
    SESSION --> EMP
    DRAWER --> EMP
    ORDER --> DRAWER
    SESSION --> DRAWER
    LINE --> APPR
    ORDER --> APPR
    DRAWER --> APPR
    SESSION --> APPR
    APPR --> OPS
    ORDER --> BRAND
    ORDER --> SEC
    LINE --> SEC
    CFG --> REGCFG
```

### Two shared primitives

Every guard in this module is written in terms of two pieces owned by the
sibling module
[employee_master_and_access](employee_master_and_access/employee_master_and_access_capabilities_and_identity.md):

| Primitive | Meaning |
| --- | --- |
| `hr.employee._lr_actor_employee(config)` | Resolves *who* is acting. The authenticated user's `employee_id` wins; `current_cashier_id` from the RPC context is only a *hint* and is accepted solely when the user is a POS manager, the employee owns the same user, or the employee is logged into an open session of that config. Returns an empty recordset when identity cannot be proven. |
| `hr.employee._lr_has_capability(capability, config)` | Effective capability = `active` **and** a role other than `"none"` in that config **and** the boolean flag. Archiving an employee or removing the role therefore revokes every capability server-side even if a flag is still `True`. |

When the actor lacks a capability, the guards fall back to the **approval
engine**: `hr.employee._lr_approver_from_context(capability, config)` reads
`lr_approver_pin` + `lr_approval_reason` from the context, verifies the PIN
(constant-time compare, throttled) against an active manager that holds the
capability, and returns `(approver, reason)`. `_lr_log_approval(...)` then
records the override in `lr.pos.operation` (see
[la_recaida_pos_ops_operation_audit](../la_recaida_pos_ops_addon/la_recaida_pos_ops_operation_audit.md));
the PIN itself is never logged. The frontend half of this exchange is
`lrAskApproval` in [employee_pos_frontend](employee_pos_frontend.md).

### The `_LR_SKIP_CAPACITY` sentinel

`models/_security.py` exposes a single Python object:

```python
_LR_SKIP_CAPACITY = object()
```

Guards bail out when
`self.env.context.get("lr_skip_capacity_check") is _LR_SKIP_CAPACITY`. Because
the RPC context arrives as JSON, a client can send `true` but can never send
that identity, so internal flows (`lr_delete_sent_line` in
`la_recaida_pos_ops`, test fixtures, migrations) can bypass the guards while
JSON-RPC callers cannot. This is the module's only trust boundary and it is
deliberately one-directional.

---

## High-level functionality per area

### 1. Cash drawer — `LrPosCashDrawer`

Documented in
[pos_employee_operations_cash_drawer](pos_employee_operations/pos_employee_operations_cash_drawer.md).

A new model `lr.pos.cash.drawer` representing **one physical till operated by
one employee inside one POS session**. Key behaviours:

- Only **one active drawer (`open` or `paused`) per session** — enforced both
  by an `@api.constrains` and by `lr_open_drawer`.
- `state` lifecycle `open → paused → closed`; a `closed` drawer is immutable
  (both `write` and `unlink` raise `UserError`).
- Opening requires the session to be `opened`, the employee to be in
  `logged_employee_ids`, and the capability `lr_can_close_session`. The default
  `opening_amount` is the previous closed drawer's counted amount, else
  `pos.config.lr_cash_float_amount`.
- Pausing freezes `expected_amount` at that instant; closing recomputes it if
  the drawer was never paused.
- `_lr_expected_at(end_at)` mirrors the core cash-close definition: opening
  float + cash payments of **non-invoiced** orders inside the window +
  `bank_statement_line_ids` created inside the window, rounded to the session
  currency.
- `_lr_check_owner_or_manager(capability)` admits the drawer owner, an
  authenticated manager with the capability, a POS-manager console call, or a
  manager approving with a PIN (logged as `cash_override`).
- Closing with a non-zero difference requires a note of at least 3 characters
  when `pos.config.lr_drawer_require_note` is set.

### 2. Order guards — `PosOrder`

Documented in
[pos_employee_operations_order_line_guards](pos_employee_operations/pos_employee_operations_order_line_guards.md).

| Hook | Rule |
| --- | --- |
| `create` | Actor needs `lr_can_take_orders` (config taken from the payload, not the first config in the DB). If `lr_require_open_drawer` is on and the payload contains a cash payment, an open drawer is required. |
| `write` → `_lr_check_order_actor` | Changing `lines` requires `lr_can_take_orders`. When the order belongs to another employee (late sync / offline), the **author** of the order is checked, not the syncing user. |
| `write` → `_lr_check_pay_capability` | Payment commands (`0`, `1`, `4`) require the effective `lr_can_pay` capability; a cash method additionally requires an open drawer when configured and drawer ownership when other employees own it. |
| `write` / `cancel_order_from_pos` | `state = 'cancel'` requires `lr_can_delete_order` or a manager PIN approved override (`cancel_override`). `cancel_order_from_pos` recovers the actor from the single logged employee when the core view sends no cashier. |
| `unlink` | Requires `lr_can_delete_order`. |

This guard **coexists** with `la_recaida_branding`'s role-based
`_lr_check_pay_role`: branding decides by role name (fail-closed), this module
decides by effective capability. Both must pass. The distinct method names
(`_lr_check_pay_role` vs `_lr_check_pay_capability`) are intentional — see
[la_recaida_branding_addon_order_pay_role_and_receipts](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_order_pay_role_and_receipts.md).

### 3. Order-line guards — `PosOrderLine`

`_lr_check_line_vals(vals, lines)` is invoked from both `create` (because the
POS sync creates lines with x2many commands, so a `write`-only guard would be
bypassed and KDS would print a rejected line) and `write`. It covers:

- **Refund** — `qty < 0` needs `lr_can_refund`, else a manager PIN
  (`refund_override`).
- **Discount** — a discount *above zero* is a manual entry; it is compared to
  `lr_discount_limit_pct` of both the actor and the approving manager
  (`discount_override`). Removing a discount is not gated.
- **Manual price** — only `price_type == 'manual'` counts as an override; list
  prices and promotions (`automatic`) are never blocked (`price_override`).
- **Order author** — the author of the order must still hold
  `lr_can_take_orders`.
- **Deletion** — `unlink` requires `lr_can_delete_unsent_line`; the
  post-KDS case is owned by `la_recaida_pos_ops`
  ([la_recaida_pos_ops_operation_audit](../la_recaida_pos_ops_addon/la_recaida_pos_ops_operation_audit.md)),
  which knows `kds_sent_at` and logs the audited operation.

### 4. Session controls — `PosSession`

Documented in
[pos_employee_operations_session_controls](pos_employee_operations/pos_employee_operations_session_controls.md).

- `close_session_from_ui` — when `lr_drawer_block_clocked_in` is set, refuses
  to close while any employee logged in the session still has an open
  `hr.attendance`.
- `get_closing_control_data` — **blind cash close, enforced server-side**: for
  an actor without `lr_blind_cash_close`, `amount`, `opening` and
  `payment_amount` are stripped from `default_cash_details` and `blind: True`
  is returned. `_lr_closing_actor()` accepts `current_cashier_id` only if that
  employee is in `logged_employee_ids` (a context value alone cannot
  impersonate).
- `try_cash_in_out` — the actor must be logged in *this* session and hold
  `lr_can_cash_in_out` (or a manager PIN, logged as `cash_override`), and the
  active drawer's ownership rules apply when a drawer is open.

The client half that consumes the `blind` flag lives in
`pos_blind_close.js` ([employee_pos_frontend](employee_pos_frontend.md)).

### 5. Configuration — `PosConfig`

Five switches on `pos.config`, all defaulting to the conservative behaviour:

| Field | Default | Effect |
| --- | --- | --- |
| `lr_cash_float_amount` | `0.0` | Suggested opening float for a new drawer. |
| `lr_drawer_require_note` | `True` | A non-zero count difference requires a written reason. |
| `lr_drawer_deposit_required` | `True` | Marks the bank deposit as pending in the day-close checklist. |
| `lr_drawer_block_clocked_in` | `False` | Block session close while employees are still clocked in. |
| `lr_require_open_drawer` | `False` | Require an open drawer to take cash. Off by default so cash collection is never blocked. |

A constraint, `_lr_check_role_lists_disjoint`, rejects any employee appearing
in two of the four POS role lists at once; the module only detects overlaps
(single writer is `hr.employee._lr_apply_pos_role`) rather than silently
accepting them. `_load_pos_data_fields` is deliberately left untouched —
capabilities travel on `hr.employee`, not on `pos.config`.

---

## Data flow: paying cash with an active drawer

```mermaid
sequenceDiagram
    participant POS as POS client
    participant PO as pos.order
    participant EMP as hr.employee
    participant DW as lr.pos.cash.drawer
    participant OP as lr.pos.operation
    POS->>PO: write payment_ids commands
    PO->>EMP: _lr_actor_employee(config)
    EMP-->>PO: actor or empty
    PO->>EMP: _lr_has_capability(lr_can_pay, config)
    alt actor lacks lr_can_pay
        EMP-->>PO: False
        PO-->>POS: AccessError - cobro con cajero
    else capability present
        PO->>DW: _lr_active_for_session(session)
        alt no open drawer and lr_require_open_drawer
            PO-->>POS: AccessError - abre la gaveta
        else drawer open and owned by someone else
            PO->>DW: _lr_check_owner_or_manager(lr_can_pay)
            DW-->>PO: owner, manager or PIN approver
            PO->>OP: log cash_override when PIN approved
            PO-->>POS: accepted
        else drawer open and owned by actor
            PO-->>POS: accepted
        end
    end
```

## Data flow: closing the till (blind close)

```mermaid
sequenceDiagram
    participant POS as pos_blind_close.js
    participant SS as pos.session
    participant EMP as hr.employee
    POS->>SS: get_closing_control_data(context current_cashier_id)
    SS->>SS: _lr_closing_actor()
    alt cashier not in logged_employee_ids
        SS-->>POS: super() data, actor unknown
    else actor resolved
        SS->>EMP: _lr_has_capability(lr_blind_cash_close, config)
        alt manager capability
            SS-->>POS: full cash details
        else no capability
            SS-->>POS: details without amount, opening, payment_amount, blind True
        end
    end
    POS->>POS: hide difference rows until a count is typed
```

## Drawer lifecycle

```mermaid
stateDiagram-v2
    [*] --> open: lr_open_drawer
    open --> paused: lr_pause - fixes expected_amount
    open --> closed: lr_close - recomputes expected
    paused --> closed: lr_close - uses frozen expected
    closed --> [*]: immutable - write and unlink blocked
```

---

## Related pages

| Topic | Page |
| --- | --- |
| Capability matrix, actor resolution, approval engine, role lists | [employee_master_and_access](employee_master_and_access.md) |
| POS screens, approval popup, blind-close UI patches | [employee_pos_frontend](employee_pos_frontend.md) |
| Audit of approved overrides (`lr.pos.operation`) | [la_recaida_pos_ops_operation_audit](../la_recaida_pos_ops_addon/la_recaida_pos_ops_operation_audit.md) |
| Post-KDS line deletion with mandatory reason | [la_recaida_pos_ops_operation_audit](../la_recaida_pos_ops_addon/la_recaida_pos_ops_operation_audit.md) |
| Role-based pay guard and receipts (branding) | [la_recaida_branding_addon_order_pay_role_and_receipts](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_order_pay_role_and_receipts.md) |
| Where the `pos.config` switches are edited | [la_recaida_pos_config_settings_center](../../pos_administration_and_configuration/la_recaida_pos_config_addon/la_recaida_pos_config_settings_center.md) |
| Preset backfill script after `-u` | [operational_scripts_recaida_bootstrap_and_backfill](../../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_recaida_bootstrap_and_backfill.md) |

## Sub-module documentation

| Sub-module | Scope | Core components |
| --- | --- | --- |
| [pos_employee_operations_cash_drawer](pos_employee_operations/pos_employee_operations_cash_drawer.md) | `lr.pos.cash.drawer` model: state machine, expected-cash computation, ownership and approval checks. | `models/cash_drawer.py::LrPosCashDrawer` |
| [pos_employee_operations_order_line_guards](pos_employee_operations/pos_employee_operations_order_line_guards.md) | `pos.order` and `pos.order.line` capability guards for take-orders, pay, discount, price, refund, cancel and delete. | `models/pos_order.py::PosOrder`, `models/pos_order_line.py::PosOrderLine` |
| [pos_employee_operations_session_controls](pos_employee_operations/pos_employee_operations_session_controls.md) | `pos.session` closing rules, blind cash close, cash in/out, the `pos.config` switches and the install hook. | `models/pos_session.py::PosSession`, `models/pos_config.py::PosConfig`, `hooks.py::post_init_hook`, `__manifest__.py`, `__init__.py`, `models/__init__.py` |

> All paths above are relative to `extra-addons/la_recaida_employees/`. The
> remaining files of the addon (`hr_employee.py`, `_security.py`,
> `res_users.py`, `lr_overtime.py`, `lr_turno_asignado.py`, `res_company.py`,
> `hr_employee_public.py`) belong to
> [employee_master_and_access](employee_master_and_access.md); the
> `static/src/js/*` assets belong to
> [employee_pos_frontend](employee_pos_frontend.md).
