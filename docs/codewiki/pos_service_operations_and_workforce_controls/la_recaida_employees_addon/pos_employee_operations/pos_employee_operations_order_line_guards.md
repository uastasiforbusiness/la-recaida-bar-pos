# Order & Order-Line Guards

Server-side capability enforcement for `pos.order` and `pos.order.line` in the
`la_recaida_employees` add-on.

This page documents the two model extensions that decide **whether the acting
employee is allowed to touch an order or an order line**:

| File | Model | Role |
| --- | --- | --- |
| `extra-addons/la_recaida_employees/models/pos_order.py` | `pos.order` | Order creation, payment writes, cancellation, deletion, open-drawer-for-cash |
| `extra-addons/la_recaida_employees/models/pos_order_line.py` | `pos.order.line` | Refunds (negative qty), manual discounts, manual price overrides, line deletion |

Both files are pure *guard layers*: they never add fields, they only raise
`AccessError` or record an approval. The capability flags themselves live on
`hr.employee` and are documented in
[employee capabilities and identity](../employee_master_and_access/employee_master_and_access_capabilities_and_identity.md).

---

## 1. Position in the add-on

```mermaid
flowchart TB
    subgraph employees["la_recaida_employees"]
      HRE["hr.employee<br/>_lr_actor_employee / _lr_has_capability<br/>_lr_approver_from_context"]
      SEC["_security.py<br/>_LR_SKIP_CAPACITY sentinel"]
      ORD["pos_order.py: PosOrder<br/>order guards"]
      LINE["pos_order_line.py: PosOrderLine<br/>line guards"]
      DRAWER["cash_drawer.py: LrPosCashDrawer"]
      SESS["pos_session.py: PosSession"]
      CONF["pos_config.py: PosConfig"]
      JS["static/src/js/pos_approval.js<br/>lrAskApproval (reason + PIN)"]
    end

    subgraph other["neighbouring add-ons"]
      BRAND["la_recaida_branding<br/>_lr_check_pay_role (by role)"]
      OPS["la_recaida_pos_ops<br/>_lr_check_sent_line_delete (post-KDS)"]
      OP["lr.pos.operation<br/>audit trail"]
    end

    ORD -->|actor + capability| HRE
    LINE -->|actor + capability| HRE
    ORD -->|cash payment| DRAWER
    LINE -->|override log| HRE
    ORD --> SEC
    LINE --> SEC
    HRE -->|_lr_log_approval| OP
    CONF --> ORD
    CONF --> LINE
    JS -->|"context: lr_approver_pin / lr_approval_reason"| HRE
    SESS --> DRAWER
    BRAND -.->|"same write(), different guard"| ORD
    OPS -.->|"line unlink, post-KDS"| LINE
```

Key point: for a given `write()` on `pos.order`, **two independent guards
coexist** — the role-based one from `la_recaida_branding` and the
capability-based one described here. See §7.

---

## 2. The actor contract

Every guard starts by resolving *who* is acting:

```python
actor = self.env["hr.employee"]._lr_actor_employee(config)
```

Rules implemented in `HrEmployee._lr_actor_employee`:

* The authenticated user's own `res.users.employee_id` always wins.
* `current_cashier_id` in the RPC context is only a **hint** and only when the
  user has no linked employee; it is validated against `employee.user_id`,
  the POS-manager group, or an open `pos.session` where the employee is in
  `logged_employee_ids`.
* When `config` is given, an employee without a user must be logged into an
  open session **of that POS**.

Consequence for the guards: **an empty actor is not an error here.** Cron jobs,
server console calls, offline sync and internal splits run without an actor and
are allowed through. The fail-closed decision ("no actor ⇒ deny") is intentionally
left to `la_recaida_branding` for payments.

```mermaid
flowchart LR
    A["call guard"] --> B["_lr_actor_employee(config)"]
    B --> C{"actor found?"}
    C -->|"no"| D["return: not governed here"]
    C -->|"yes"| E{"capability?"}
    E -->|"yes"| F["allow"]
    E -->|"no"| G{"approver via PIN<br/>in context?"}
    G -->|"yes"| H["log approval<br/>lr.pos.operation"]
    G -->|"no"| I["raise AccessError"]
    H --> F
```

---

## 3. `pos.order` guards

### 3.1 `create` — taking an order (B3)

`PosOrder.create()` iterates the `vals_list` and, per payload:

1. Resolves `config` from `vals["config_id"]` — **not** from "the first POS in
   the database", because a multi-branch payload could be evaluated against the
   wrong POS.
2. If a POS is found with `module_pos_hr` enabled and an actor exists, requires
   `lr_can_take_orders` on that actor.
3. If `config.lr_require_open_drawer` is on, calls `_lr_check_open_drawer()`
   with the session/payment data of the payload.

The order-of-creation check is what stops a *comandero* (`supervised` role, which
has `lr_can_take_orders=True`) from being abused as a payment terminal through a
direct RPC.

### 3.2 `write` — three sequential guards

```python
def write(self, vals):
    self._lr_check_order_actor(vals)      # lines changed -> lr_can_take_orders
    self._lr_check_pay_capability(vals)   # payment_ids -> lr_can_pay (+ drawer)
    if vals.get("state") == "cancel":
        self._lr_check_cancel_actor()     # lr_can_delete_order or PIN
    return super().write(vals)
```

| Guard | Trigger in `vals` | Capability | Notes |
| --- | --- | --- | --- |
| `_lr_check_order_actor` | `"lines" in vals` | `lr_can_take_orders` | Only when `config.module_pos_hr`. If the order belongs to *another* employee, the **author** (`order.employee_id`) is checked instead of the syncing actor — late/offline sync must not be punished or privileged. |
| `_lr_check_pay_capability` | `payment_ids` containing commands `(0, …)`, `(1, …)` or `(4, …)` | `lr_can_pay` | B4: blocks a manual `lr_can_pay=False` override even when the role is in the branding pay-role list. Also enforces the cash-drawer rules (§3.3). |
| `_lr_check_cancel_actor` | `state == "cancel"` | `lr_can_delete_order` | Falls back to `_lr_approver_from_context("lr_can_delete_order")`; if no approver, raises *"Solo un encargado puede cancelar la orden."* Otherwise logs `cancel_override`. |

Payments made with `(5, …)` / `(6, …)` style *clear* commands, or writes without
`payment_ids`, deliberately do not pass through `_lr_check_pay_capability`.

### 3.3 Cash drawer requirements on payment

`_lr_check_pay_capability` inspects the payment methods referenced by the
commands. If **any** of them has `type == "cash"`:

* When `config.lr_require_open_drawer` is on (off by default — an operational
  decision of the bar), the session must have an active (`open`) drawer,
  otherwise *"Abre la gaveta antes de cobrar en efectivo."*
* When an open drawer exists **and** its `employee_id` differs from the actor,
  `drawer._lr_check_owner_or_manager("lr_can_pay")` is invoked, which accepts
  the drawer owner, a manager employee, the manager console, or an approver PIN.

`_lr_check_open_drawer()` is the same rule factored out for the `create()` path,
where no record exists yet.

Drawer model internals are documented in
[cash drawer](pos_employee_operations_cash_drawer.md).

### 3.4 `cancel_order_from_pos` — restoring the actor (B6)

The core order list view does not send `current_cashier_id`, so the actor can be
lost between the click and the internal `state='cancel'` write. This override:

1. Returns immediately when `module_pos_hr` is off on the config.
2. Resolves the actor from the context; if none, accepts
   `session.logged_employee_ids` **only when exactly one** employee is logged in.
3. If still no actor and the call comes from a device
   (`device_identifier` in context), raises
   *"Sin empleado valido en la sesion. Inicia sesion con tu PIN."*
4. Re-injects the actor as `current_cashier_id` so the inner `write()` reaches
   `_lr_check_cancel_actor` with the correct identity.

### 3.5 `unlink`

Deleting an order requires `lr_can_delete_order`, else *"Solo un encargado puede
borrar la orden."* No PIN fallback exists here — deletion is manager-only.

---

## 4. `pos.order.line` guards

### 4.1 `_lr_check_line_vals(vals, lines=None)`

A single validator shared by `create` and `write`:

* `lines` populated → `write` path; targets are `(line, line.order_id)`.
* `lines` empty → `create` path; the order is taken from `vals["order_id"]`.

`create` **must** be guarded separately because the POS sync creates lines with
`(0, 0, vals)` x2many commands, bypassing `write` entirely — and because the
guard has to reject the line *before* it exists so that KDS never prints a line
that will not be accepted (B1).

For each target order, the guard evaluates four rules in order:

| # | Condition | Capability | Fallback |
| --- | --- | --- | --- |
| 1 | `qty < 0` (refund line) | `lr_can_refund` | approver PIN → `refund_override` |
| 2 | `discount > 0` | `lr_can_discount` **and** `discount ≤ actor.lr_discount_limit_pct` (0 = no limit) | approver PIN → `discount_override` |
| 3 | `price_unit` present or `line.price_type == "manual"` | `lr_can_change_price` | approver PIN → `price_override` |
| 4 | always, when `module_pos_hr` and order exists | author (`order.employee_id`) needs `lr_can_take_orders` | none — hard deny |

Details worth knowing:

* **Refund / discount / price overrides** call
  `_lr_approver_from_context(capability, config)`, which needs **both** an
  approver PIN (`lr_approver_pin`) and a reason of at least 3 characters
  (`lr_approval_reason`). On success the action is logged (`*_override`
  operation types) and the write proceeds; otherwise `AccessError`.
* **Discount (R11):** only an *applied* discount (`value > 0`) counts as manual.
  Removing a discount (`0.0` or below) never triggers the guard. The approver is
  also checked against **their own** limit, so a manager without a limit (`0`)
  can authorize anything, but a manager with a configured limit cannot exceed it.
  The two error messages differ deliberately: a role that *has* the capability
  but exceeds its own limit gets *"El descuento supera tu tope del N%. Pide apoyo
  a un encargado."*, while a role without the capability gets *"Solo un encargado
  puede aplicar descuento."*
* **Price (B5):** Odoo 20 introduced `price_type`. Only `"manual"` is a price
  override; `"automatic"` (pricelists, promotions) is never blocked. When editing
  an existing line the value is compared against the stored `price_unit` with
  `PRICE_EPSILON = 1e-6`, so writing back an unchanged price is not an override.
* **Rule 4** closes the loop on `_lr_check_order_actor`: a line can never be
  attached to an order whose author lost the right to take orders in that POS
  (e.g. the employee was archived or their role revoked mid-session).

### 4.2 Line `unlink` (R12)

`PosOrderLine.unlink()` here only enforces the **unsent** line permission:

```python
if not actor._lr_has_capability("lr_can_delete_unsent_line", config=config):
    raise AccessError("Este empleado no puede borrar lineas.")
```

The post-KDS case (lines with `kds_sent_at` set) is governed by
`la_recaida_pos_ops`, which owns `kds_sent_at` and the `lr_delete_sent_line`
flow — see [operation audit](../../la_recaida_pos_ops_addon/la_recaida_pos_ops_operation_audit.md).
The order matters: `la_recaida_pos_ops` calls `_lr_check_sent_line_delete()`
first and then unlinks with `lr_skip_capacity_check=_LR_SKIP_CAPACITY`, so the
two guards do not stack into a double denial.

```mermaid
sequenceDiagram
    participant POS as POS client
    participant OPS as PosOrderLine (pos_ops)
    participant EMP as PosOrderLine (employees)
    participant LOG as lr.pos.operation
    POS->>OPS: lr_delete_sent_line(line_ids, reason, approver_pin)
    OPS->>OPS: require reason + draft order in opened session
    OPS->>OPS: resolve actor, check capability
    alt line has kds_sent_at and actor lacks lr_can_delete_sent_line
        OPS->>OPS: _lr_approver_from_pin(pin, "lr_can_delete_sent_line")
        OPS->>LOG: log delete_sent_line (requester, approver, reason)
    end
    OPS->>EMP: unlink() with lr_skip_capacity_check
    EMP-->>OPS: deleted
```

---

## 5. Escape hatch: `_LR_SKIP_CAPACITY`

`extra-addons/la_recaida_employees/models/_security.py` defines a single
server-only sentinel:

```python
_LR_SKIP_CAPACITY = object()
```

Every guard in this module starts with:

```python
if self.env.context.get("lr_skip_capacity_check") is _LR_SKIP_CAPACITY:
    return
```

Because the comparison is **identity against a module-level `object()`**, a
client cannot forge it through JSON-RPC context (a value arriving over RPC is
always a string/JSON value, never that object). Only Python code inside the
server can pass it — e.g. the audited post-KDS deletion path, or the internal
`write()` reachable from `cancel_order_from_pos()` after the actor has already
been validated.

> **Rule of thumb:** never add a boolean flag to the context as a bypass; use the
> sentinel, and only *after* the higher-level flow has validated authority and
> logged the operation.

---

## 6. Approval flow (R15)

All four overridable actions (`refund`, `discount`, `price`, `cancel`) share one
mechanism, implemented in `HrEmployee` and consumed here:

```mermaid
sequenceDiagram
    participant JS as lrAskApproval (pos_approval.js)
    participant RPC as pos.order.line write / pos.order write
    participant EMP as hr.employee
    participant OP as lr.pos.operation
    JS->>JS: TextInputPopup "Motivo" (>= 3 chars)
    JS->>JS: NumberPopup "PIN del encargado" (masked)
    JS->>RPC: call with context lr_approval_reason + lr_approver_pin
    RPC->>EMP: _lr_approver_from_context(capability, config)
    EMP->>EMP: _lr_pin_throttle (max 5 fails / 10 min -> 5 min lockout)
    EMP->>EMP: consteq(pin, employee.pin) over active managers with capability
    EMP-->>RPC: (approver, reason) or empty recordset
    RPC->>OP: _lr_log_approval("discount_override", actor, approver, reason)
    RPC-->>JS: write accepted
```

Guarantees:

* The PIN is compared server-side with `consteq`; a client-computed hash is never
  accepted as a credential.
* The approver must be an **active manager of that POS** *and* hold the effective
  capability being delegated — a manager cannot authorize something they could
  not do themselves.
* Repeated failures are throttled via `ir.config_parameter` (no new columns), with
  a 5-minute lockout after 5 failures in a 10-minute window.
* `_lr_log_approval()` is a no-op when requester == approver, and **never**
  records the PIN. It writes `lr.pos.operation` when
  [la_recaida_pos_ops](../../la_recaida_pos_ops_addon/la_recaida_pos_ops_operation_audit.md)
  is installed and falls back to `message_post` on the order/session otherwise.
* `lr.pos.operation.is_approval` is computed as `approver_id != requester_id`,
  which is what reports and reviews count.

---

## 7. Interaction with neighbouring guards

A single `pos.order.write()` may traverse several modules. Their contracts are
deliberately different and must not be merged:

| Guard | Module | Decides on | Input |
| --- | --- | --- | --- |
| `_lr_check_pay_role` | `la_recaida_branding` | **Role** (`cashier` / `manager` / `restrictive`, fail-closed with no actor) | list of payment commands |
| `_lr_check_pay_capability` | `la_recaida_employees` (this page) | **Effective capability** `lr_can_pay` + cash-drawer rules | full `vals` dict |
| `_lr_check_sent_line_delete` | `la_recaida_pos_ops` | `kds_sent_at` + mandatory reason | lines filtered by `kds_sent_at` |

`_lr_check_pay_role` carries a docstring warning precisely about this: reusing
the name `_lr_check_pay_capability` would shadow it in the MRO and change the
argument contract (command list vs `vals` dict), breaking every write without
`payment_ids`. When adding a guard here, pick a distinct name and document the
expected argument shape.

Related pages:

* [branding order / pay role / receipts](../../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_order_pay_role_and_receipts.md) — role semantics and the fail-closed payment guard.
* [pos operations order lifecycle](../../la_recaida_pos_ops_addon/la_recaida_pos_ops_order_lifecycle.md) — order fields the guards rely on (`employee_id`, `state`, `session_id`).
* [la_recaida_audit operational capture](../../../audit_compliance_and_quality_assurance/la_recaida_audit_addon/pos_audit_operational_capture/pos_audit_operational_capture_operation_bridge.md) — where approval overrides surface in the audit views.
* [session controls](pos_employee_operations_session_controls.md) — `logged_employee_ids`, blind closing and cash in/out that share the same actor resolution.

---

## 8. Capability / behaviour matrix

| Capability | `supervised` | `restrictive` | `cashier` | `manager` | Guarded action |
| --- | --- | --- | --- | --- | --- |
| `lr_can_take_orders` | ✅ | ✅ | ✅ | ✅ | `pos.order.create`, `write(lines=…)`, any line attached to the order |
| `lr_can_pay` | ❌ | ✅ | ✅ | ✅ | `write(payment_ids=…)` incl. drawer-owner check |
| `lr_can_discount` | ❌ | ❌ | ✅ (≤ 5 %) | ✅ (no limit) | `pos.order.line` with `discount > 0` |
| `lr_can_change_price` | ❌ | ❌ | ❌ | ✅ | `pos.order.line` with manual `price_unit` |
| `lr_can_refund` | ❌ | ❌ | ❌ | ✅ | `pos.order.line` with `qty < 0` |
| `lr_can_delete_unsent_line` | ✅ | ✅ | ✅ | ✅ | `pos.order.line.unlink` |
| `lr_can_delete_sent_line` | ❌ | ❌ | ❌ | ✅ | `unlink` of a line with `kds_sent_at` (governed in pos_ops) |
| `lr_can_delete_order` | ❌ | ❌ | ❌ | ✅ | `pos.order.unlink`, `state='cancel'` |

Presets come from `HrEmployee._lr_role_preset()` and are applied whenever a role
is assigned; a manual employee-level override (manager-only, via
`lr_pos_employee_save` → `_lr_capability_overrides`) can turn any boolean on or
off, and the guards read the **effective** value. An employee with no role, or an
archived employee, has **no** capability regardless of the stored flags
(`_lr_has_capability` checks `active` and `_lr_effective_role(...) != "none"`).

---

## 9. Error surface

All failures raise `odoo.exceptions.AccessError` (never `UserError`), so the POS
shows them as permission errors and they are distinguishable in logs:

| Message (Spanish, as shipped) | Raised by |
| --- | --- |
| `Este empleado no puede tomar ordenes en este POS.` | `create`, `_lr_check_order_actor`, `_lr_check_line_vals` (author check) |
| `El autor de esta orden no puede tomar ordenes.` | `_lr_check_order_actor` (foreign author) |
| `El cobro se hace en Punto de venta con un cajero.` | `_lr_check_pay_capability` (RPC path) / `_lr_check_pay_role` (branding) |
| `Abre la gaveta antes de cobrar en efectivo.` | `_lr_check_pay_capability`, `_lr_check_open_drawer` |
| `Solo un encargado puede cancelar la orden.` | `_lr_check_cancel_actor` |
| `Solo un encargado puede borrar la orden.` | `pos.order.unlink` |
| `Este empleado no puede borrar lineas.` | `pos.order.line.unlink` |
| `Solo un encargado puede registrar reembolsos.` | `_lr_check_line_vals` (refund) |
| `Solo un encargado puede aplicar descuento.` / `El descuento supera tu tope del N%. Pide apoyo a un encargado.` / `El descuento supera el tope del encargado (N%).` | `_lr_check_line_vals` (discount) |
| `Solo un encargado puede cambiar el precio.` | `_lr_check_line_vals` (price) |
| `Sin empleado valido en la sesion. Inicia sesion con tu PIN.` | `cancel_order_from_pos` (device call without actor) |

Messages use `self.env._(...)` with `%(pct)s` named placeholders, so they are
translatable.

---

## 10. Adding a new guarded action

1. Pick a capability name on `hr.employee`, add it to `CAPABILITY_FIELDS`, to the
   role presets (with `False` for lower roles), and to the POS-loaded field list
   — see [capabilities and identity](../employee_master_and_access/employee_master_and_access_capabilities_and_identity.md).
2. Add the check in the narrowest possible hook: prefer `create`/`write` of the
   model that actually holds the data, and guard both `create` **and** `write`
   when the POS can reach the same change through x2many commands.
3. Follow the pattern: resolve `config` from the payload/record → resolve actor →
   if no actor, return → check `_lr_has_capability(cap, config=config)` → if it
   fails, try `_lr_approver_from_context(...)` → log with `_lr_log_approval(...)`
   → otherwise `raise AccessError`.
4. Start the method with the `_LR_SKIP_CAPACITY` identity check so audited
   internal flows can bypass it explicitly.
5. Use a **unique method name** to avoid MRO shadowing across add-ons (§7).
6. Add the operation type to `lr.pos.operation.operation_type` if the action can
   be authorized by an approver, otherwise the audit trail will not classify it.
