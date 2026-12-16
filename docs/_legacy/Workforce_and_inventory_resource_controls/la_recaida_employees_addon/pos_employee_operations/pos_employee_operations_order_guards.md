# POS Order Guards (`pos_employee_operations_order_guards`)

Server-side authorization guards that govern **order and order-line mutations** in the
Point of Sale for the `la_recaida_employees` addon. Every guard answers a single
operational question: *"is the employee behind this request allowed to do this to this
order?"* — and, when the answer is no, either denies the write or accepts a
**manager PIN override** that is logged for audit.

The module scope is narrow and deliberately defensive:

| Model | File | Responsibility |
| --- | --- | --- |
| `pos.order` | `extra-addons/la_recaida_employees/models/pos_order.py` | Order creation, line edits, payment capability, cancellation, deletion |
| `pos.order.line` | `extra-addons/la_recaida_employees/models/pos_order_line.py` | Refunds (negative qty), manual discounts, manual price overrides, line deletions |

These guards are **one layer** of a multi-layer control system. Role-based payment
gating lives in the branding addon, post-KDS line deletion lives in `pos_ops`, cash
drawer ownership lives in `lr.pos.cash.drawer`, and session-level controls (blind close,
cash in/out) live in `pos_session.py`. See
[Related modules and boundaries](#related-modules-and-boundaries) for the pointers.

---

## 1. Where the guards sit in the request path

```mermaid
flowchart TD
    subgraph FE["POS frontend (browser)"]
        UI["Odoo POS screens"]
        APPROVAL["pos_approval.js::lrAskApproval<br/>asks reason + manager PIN"]
        ACTORS["pos_actor_patches.js::lrCashierId<br/>resolves current cashier"]
    end

    subgraph CTX["JSON-RPC context (client controlled)"]
        K1["current_cashier_id"]
        K2["lr_approver_pin"]
        K3["lr_approval_reason"]
        K4["device_identifier"]
    end

    subgraph GUARDS["la_recaida_employees order guards"]
        ORDER["pos.order<br/>create / write / unlink<br/>cancel_order_from_pos"]
        LINE["pos.order.line<br/>create / write / unlink"]
    end

    subgraph SUPPORT["Supporting services (server side)"]
        ACTOR["hr.employee::_lr_actor_employee"]
        CAP["hr.employee::_lr_has_capability"]
        APPR["hr.employee::_lr_approver_from_context<br/>+ _lr_approver_from_pin (throttled)"]
        LOG["hr.employee::_lr_log_approval"]
        DRT["lr.pos.cash.drawer<br/>_lr_active_for_session"]
        SENT["_security::_LR_SKIP_CAPACITY"]
    end

    subgraph OTHER["Other layers"]
        BRAND["la_recaida_branding<br/>role-based pay guard"]
        OPS["la_recaida_pos_ops<br/>kds_sent_at line deletion"]
        SESS["pos_session.py<br/>blind close / cash moves"]
    end

    UI --> APPROVAL
    UI --> ACTORS
    APPROVAL --> K2
    APPROVAL --> K3
    ACTORS --> K1
    UI --> K4
    K1 --> ORDER
    K2 --> APPR
    K3 --> APPR
    K4 --> ORDER
    ORDER --> ACTOR
    ORDER --> CAP
    ORDER --> APPR
    ORDER --> DRT
    ORDER --> LOG
    LINE --> ACTOR
    LINE --> CAP
    LINE --> APPR
    LINE --> LOG
    SENT --> ORDER
    SENT --> LINE
    BRAND --> ORDER
    OPS --> LINE
    SESS --> ORDER
```

### 1.1 Actor resolution is the trust boundary

Both models never trust the client to name the operator. Identity comes from
`hr.employee::_lr_actor_employee(config)`:

1. `res.users.employee_id` (the authenticated Odoo user) — always preferred.
2. Otherwise `current_cashier_id` from the context, accepted **only** when:
   - the authenticated user is a POS manager, **or**
   - the employee's linked user is the authenticated user, **or**
   - the employee is in `logged_employee_ids` of an `opened` session (of `config`, when given).

If none of these hold, the guard sees an **empty recordset** and most guards become
no-ops (fail-open), leaving the decision to the fail-closed layers (branding's role
guard) — except where the guard itself is fail-closed (cancellation, see §2.4).

### 1.2 The server-only bypass sentinel

```python
# extra-addons/la_recaida_employees/models/_security.py
_LR_SKIP_CAPACITY = object()
```

Every guard short-circuits when
`self.env.context.get("lr_skip_capacity_check") is _LR_SKIP_CAPACITY`. Because the
comparison is **identity against a unique in-process object**, a JSON-RPC client can
never forge the value: setting `lr_skip_capacity_check: true` in the context has no
effect. The flag exists purely for server-side internal writes (migrations, backfills,
audited paths in sibling addons that perform their own checks before writing).

---

## 2. `pos.order` guards

### 2.1 Creation — `create()` (rule B3)

`create()` validates each payload **before** delegating to `super()`, because the POS
syncs orders from the client and a rejected order must never be half-created:

```mermaid
flowchart TD
    A["pos.order.create(vals_list)"] --> B{"lr_skip_capacity_check is sentinel?"}
    B -- "yes" --> Z["super().create"]
    B -- "no" --> C["for each vals: resolve config_id from payload"]
    C --> D["actor = _lr_actor_employee(config)"]
    D --> E{"actor found?"}
    E -- "no" --> H
    E -- "yes" --> F{"config.module_pos_hr and not lr_can_take_orders?"}
    F -- "yes" --> ERR1["AccessError: empleado no puede tomar ordenes en este POS"]
    F -- "no" --> H{"config.lr_require_open_drawer?"}
    H -- "yes" --> I["_lr_check_open_drawer(config, session, payment_ids)"]
    H -- "no" --> J
    I --> J["continue next vals"]
    J --> Z
```

Notes:

- The POS is taken from the **payload** (`vals["config_id"]`), not from "the first
  config in the database" — this is what makes the capability check branch-aware.
- The guard is skipped for configs where `module_pos_hr` is off (no per-employee
  POS identity to reason about).
- Payment-time rules are **not** enforced here apart from the cash-drawer rule: paying is
  governed by `lr_can_pay` (see §2.3) and by the branding addon's role guard.

### 2.2 Line edits on an existing order — `_lr_check_order_actor()`

`write()` calls `_lr_check_order_actor(vals)` which fires only when `"lines"` is present
in `vals`. It splits into two cases:

| Case | Enforced capability | Subject |
| --- | --- | --- |
| `order.employee_id` set and different from the acting employee | `lr_can_take_orders` | the **author** of the order |
| otherwise (own order, or order has no employee) | `lr_can_take_orders` | the **acting** employee |

The first case exists because of late/offline sync: a cashier may push an update to an
order authored by someone else, and the authority for "can this order take lines" is
the author, not the synchronizer. Both cases raise
`AccessError("El autor de esta orden no puede tomar ordenes.")` /
`AccessError("Este empleado no puede tomar ordenes en este POS.")`.

### 2.3 Payment capability — `_lr_check_pay_capability(vals)` (rule B4)

This guard complements (does not replace) the branding addon's **role-based** pay guard
`_lr_check_pay_role(payments)`. Branding decides by *role* and is fail-closed without an
actor; this one decides by the **effective capability**, so a manager who manually
flipped `lr_can_pay=False` on an employee cannot keep charging because their role is on
the pay list. Both guards run on every `write` — they intentionally use different names
(the branding code comments that reusing `_lr_check_pay_capability` would shadow the MRO
contract and break writes without `payment_ids`).

```mermaid
sequenceDiagram
    participant POS as POS client
    participant ORD as pos.order.write(vals)
    participant EMP as hr.employee
    participant DRT as lr.pos.cash.drawer

    POS->>ORD: write with payment_ids commands
    ORD->>ORD: _lr_check_pay_capability(vals)
    alt no payment commands of type 0/1/4
        ORD-->>POS: return (nothing to check)
    else payment commands present
        ORD->>EMP: _lr_actor_employee(config)
        alt no actor
            ORD-->>POS: return (branding fail-closed applies)
        else actor present and module_pos_hr and not lr_can_pay
            ORD-->>POS: AccessError "El cobro se hace en Punto de venta con un cajero."
        else capability OK
            ORD->>DRT: _lr_active_for_session(session)
            alt cash method and lr_require_open_drawer and no open drawer
                ORD-->>POS: AccessError "Abre la gaveta antes de cobrar en efectivo."
            else drawer open and owned by another employee
                ORD->>DRT: _lr_check_owner_or_manager("lr_can_pay")
                DRT-->>ORD: owner / manager / PIN approver, else AccessError
            end
        end
    end
```

Commands considered: `(0, ...)`, `(1, ...)` (create/update) and `(4, ...)` (link). Cash
detection reads `payment_method_id` from create/update payloads and filters
`pos.payment.method.type == "cash"`.

### 2.4 Cancellation

Two cooperating guards:

```mermaid
sequenceDiagram
    participant POS as POS orders view
    participant O as pos.order
    participant E as hr.employee
    participant SESSION as pos.session (logged_employee_ids)

    POS->>O: cancel_order_from_pos()
    O->>O: config = mapped config_id, super() if module_pos_hr is off
    O->>E: _lr_actor_employee()
    alt no actor
        O->>SESSION: logged employee count
        alt exactly one logged employee
            O->>O: actor = that employee
        else none and device_identifier in context
            O-->>POS: AccessError "Sin empleado valido en la sesion..."
        else none and no device_identifier
            O-->>POS: super() (server-side/console path)
        end
    end
    O->>O: super().cancel_order_from_pos() with current_cashier_id=actor.id
    O->>O: write(state="cancel") : _lr_check_cancel_actor()
    O->>E: _lr_has_capability("lr_can_delete_order", config)
    alt capability present
        O->>O: allow
    else
        O->>E: _lr_approver_from_context("lr_can_delete_order", config)
        alt approver with valid PIN and reason >= 3 chars
            O->>E: _lr_log_approval("cancel_override", actor, approver, reason, order)
            O->>O: allow
        else
            O-->>POS: AccessError "Solo un encargado puede cancelar la orden."
        end
    end
```

`cancel_order_from_pos()` exists because the **core** POS orders view does not send
`current_cashier_id`. The override resolves the actor (context, then the single logged
employee of the session) and **re-injects** `current_cashier_id=actor.id` into the
context so that the inner `write(state='cancel')` sees the very same actor. When the
call clearly originates from a POS device (`device_identifier` in context) and no
employee can be resolved, the call is denied — a fail-closed behaviour not present in the
plain `write()` path.

### 2.5 Deletion — `unlink()`

Order deletion requires `lr_can_delete_order` for the resolved actor; otherwise
`AccessError("Solo un encargado puede borrar la orden.")`. Note this is a **hard**
capability check with no PIN override path, unlike cancellation.

### 2.6 Cash drawer requirement helper — `_lr_check_open_drawer()`

A reusable helper (also used by `create()`): when `config.lr_require_open_drawer` is on
and the payload contains a **cash** payment method, an `open` drawer must exist for the
session. It is **off by default** (`PosConfig.lr_require_open_drawer`) so enabling it is
an explicit operational decision by the bar.

---

## 3. `pos.order.line` guards

### 3.1 The shared validator — `_lr_check_line_vals(vals, lines=None)`

Every `create()` and `write()` on lines funnels into one method. `lines` is the
recordset being written; for `create()` it is empty and the order is taken from
`vals["order_id"]`. If no actor can be resolved (cron, console, internal sync), the
method returns and lets the fail-closed pay guard do its job.

```mermaid
flowchart TD
    START["_lr_check_line_vals(vals, lines)"] --> SKIP{"skip sentinel in context?"}
    SKIP -- "yes" --> OUT["return"]
    SKIP -- "no" --> TGT["targets = (line, order) pairs<br/>create: order from vals.order_id"]
    TGT --> LOOP["for each target"]
    LOOP --> CFG{"config.module_pos_hr is False?"}
    CFG -- "yes" --> NEXT["next target"]
    CFG -- "no" --> ACT{"actor resolved?"}
    ACT -- "no" --> NEXT
    ACT -- "yes" --> QTY{"qty < 0?"}
    QTY -- "yes" --> REF{"lr_can_refund?"}
    REF -- "yes" --> DISC
    REF -- "no" --> REFP{"approver from PIN + reason?"}
    REFP -- "yes: log refund_override" --> DISC
    REFP -- "no" --> ERR1["AccessError: solo un encargado puede registrar reembolsos"]
    QTY -- "no" --> DISC{"discount > 0?"}
    DISC -- "no" --> PRICE
    DISC -- "yes" --> DL{"self: lr_can_discount and within lr_discount_limit_pct?"}
    DL -- "yes" --> PRICE
    DL -- "no" --> DP{"approver from PIN + reason?"}
    DP -- "yes" --> DLIM{"approver limit exceeded?"}
    DLIM -- "yes" --> ERR2["AccessError: descuento supera tope del encargado"]
    DLIM -- "no" --> LOGD["log discount_override if approver != actor"] --> PRICE
    DP -- "no" --> ERR3["AccessError con o sin tope:<br/>supera tu tope / solo un encargado"]
    PRICE{"price_unit in vals or line.price_type is manual?"} -- "no" --> AUTHOR
    PRICE -- "yes" --> PT{"price_type is manual AND value changed?"}
    PT -- "no" --> AUTHOR
    PT -- "yes" --> PC{"lr_can_change_price?"}
    PC -- "yes" --> AUTHOR
    PC -- "no" --> PP{"approver from PIN?"}
    PP -- "no" --> ERR4["AccessError: solo un encargado puede cambiar el precio"]
    PP -- "yes" --> LOGP["log price_override"] --> AUTHOR
    AUTHOR{"order.employee_id lacks lr_can_take_orders?"}
    AUTHOR -- "yes" --> ERR5["AccessError: este empleado no puede tomar ordenes en este POS"]
    AUTHOR -- "no" --> NEXT
    NEXT --> OUT2["return"]
```

#### Refund (negative quantity)

A negative `qty` requires `lr_can_refund`, or a manager PIN + reason (`refund_override`
logged with `payload="qty=..."`).

#### Discount (rule R11)

- Only an **applied** discount (`discount > 0`) counts as a manual action; **removing** a
  discount is not guarded.
- Self-approval: actor needs `lr_can_discount` **and** either no limit (`0`) or
  `discount <= lr_discount_limit_pct`.
- Otherwise a PIN approver is required. The approver's **own** limit is then enforced
  too, so a manager with a 10 % cap cannot wave through a 20 % discount.
- Error messages are differentiated: an authorized employee who exceeds their own limit
  is told the percentage (`"El descuento supera tu tope del %(pct)s%%"`); an employee
  without the capability gets `"Solo un encargado puede aplicar descuento."`
- Cross-approval (`approver != actor`) writes a `discount_override` audit record with the
  line id and the discount value.

#### Price override (rule B5)

Odoo 20 distinguishes `price_type`. Only `manual` is a price override — `automatic`
(pricelist/promotion) is never blocked. The `changed` test uses `PRICE_EPSILON = 1e-6`
so a write that re-sends the same `price_unit` (a common POS sync artefact) does not
trigger the guard. Requires `lr_can_change_price` or a PIN approver
(`price_override` logged with the new price).

#### Order author capability

Regardless of the operation, the **author** of the order must still be able to take
orders in that POS — this closes the window where an employee's role is revoked while
their draft is still editable in the client.

### 3.2 Line deletion — `unlink()` (rule R12)

`unlink()` requires `lr_can_delete_unsent_line` for the resolved actor; otherwise
`AccessError("Este empleado no puede borrar lineas.")`. This guard **only** covers
unsent lines: the post-KDS case (`kds_sent_at` set, `lr_can_delete_sent_line`) and the
audited `delete_sent_line` operation are owned by `la_recaida_pos_ops`, which knows the
send timestamp. The legacy boolean `lr_can_delete_line` remains in the schema (hidden in
the view) to avoid a data break.

---

## 4. Guard matrix

| Trigger | Capability | Override | Audit record | Denial |
| --- | --- | --- | --- | --- |
| `pos.order.create` (module_pos_hr on) | `lr_can_take_orders` | none | — | `AccessError` |
| `pos.order.create` / `write` cash payment | `lr_require_open_drawer` (config) | none | — | `AccessError` |
| `pos.order.write` with `lines` | `lr_can_take_orders` (author, else actor) | none | — | `AccessError` |
| `pos.order.write` with `payment_ids` | `lr_can_pay` + drawer ownership | none (see branding role guard) | `cash_override` from the drawer | `AccessError` |
| `pos.order.write(state='cancel')` | `lr_can_delete_order` | manager PIN + reason | `cancel_override` | `AccessError` |
| `pos.order.cancel_order_from_pos` | actor resolution | — | — | `AccessError` if POS device and no actor |
| `pos.order.unlink` | `lr_can_delete_order` | none | — | `AccessError` |
| `pos.order.line.*` qty < 0 | `lr_can_refund` | manager PIN + reason | `refund_override` | `AccessError` |
| `pos.order.line.*` discount > 0 | `lr_can_discount` + `lr_discount_limit_pct` | manager PIN + reason | `discount_override` | `AccessError` |
| `pos.order.line.*` `price_type=manual` | `lr_can_change_price` | manager PIN + reason | `price_override` | `AccessError` |
| `pos.order.line.*` author of order | `lr_can_take_orders` | none | — | `AccessError` |
| `pos.order.line.unlink` | `lr_can_delete_unsent_line` | none | — | `AccessError` |

### 4.1 How an approval becomes valid

An override is only accepted when **both** are present in the request context:

- `lr_approval_reason` — at least 3 characters (`_lr_approver_from_context` rejects shorter).
- `lr_approver_pin` — matched with `consteq` against `hr.employee.pin` of an **active**
  employee in `config.manager_employee_ids` that also holds the effective capability.

PIN attempts are throttled through `ir.config_parameter`
(`la_recaida_employees.approval_failures.<config>.<scope>`): 5 failures inside 10
minutes lock the scope for 5 minutes, which raises
`AccessError("Demasiados intentos de PIN...")`. A successful match resets the counter.
The frontend obtains both values via `pos_approval.js::lrAskApproval` (reason popup +
masked PIN popup), and the audit trail is written by `_lr_log_approval` — to
`lr.pos.operation` when `pos_ops` is installed, otherwise to the document chatter. **The
PIN is never persisted.**

---

## 5. Sequence: a discounted line with a manager override

```mermaid
sequenceDiagram
    participant C as Cashier screen
    participant JS as pos_approval.js
    participant RPC as JSON-RPC write
    participant L as pos.order.line
    participant E as hr.employee
    participant OP as lr.pos.operation

    C->>RPC: write discount=25 on a line
    RPC->>L: write(vals)
    L->>E: _lr_actor_employee(config) -> cashier
    L->>E: _lr_has_capability("lr_can_discount") -> True, limit 5
    Note over L: 25 > 5, self-approval rejected
    L->>E: _lr_approver_from_context("lr_can_discount", config)
    E-->>L: empty (no PIN in context) -> AccessError
    RPC-->>C: "El descuento supera tu tope del 5%. Pide apoyo a un encargado."
    C->>JS: lrAskApproval(pos, dialog)
    JS-->>C: { reason: "cliente frecuente", pin: "1234" }
    C->>RPC: retry write with lr_approver_pin + lr_approval_reason
    RPC->>L: write(vals)
    L->>E: _lr_approver_from_pin(pin, capability, config)
    E->>E: throttle check, consteq against active managers
    E-->>L: approver (manager, limit 0)
    L->>OP: log("discount_override", requester, approver, reason, payload)
    L->>L: super().write(vals)
```

The same shape applies to refunds, manual prices and order cancellations, differing only
in the capability and the `operation_type` written to the audit log.

---

## 6. Design invariants worth preserving

1. **No capability is derived from the client.** `current_cashier_id` is a *hint*, never
   proof of identity; acceptance requires the user↔employee link or a session where the
   employee actually logged in.
2. **The bypass sentinel is unforgeable.** `_LR_SKIP_CAPACITY` is an in-process object
   compared with `is`; a JSON-RPC context can never satisfy it.
3. **Fail-closed only where the module owns the decision.** Order guards mostly *skip*
   when no actor exists so that a cron/migration/sync is not broken; the payment path is
   fail-closed in the branding addon, and POS-device cancellation is fail-closed here.
4. **Effective capability, not the raw flag.** `_lr_has_capability` returns `False` for
   archived employees and for employees whose effective role in that POS is `none`,
   even if the boolean is still `True` (rule B4).
5. **Validation precedes creation.** `pos.order.create` and `pos.order.line.create`
   validate before `super()`, so a rejected line never reaches the KDS printer or the
   audit trail.
6. **Role presets, not hand-tuned flags.** Defaults come from
   `_lr_role_preset` (`supervised` / `restrictive` / `cashier` / `manager`); manual
   overrides are manager-only and auditable. See
   [Employee master data and scheduling](../employee_master_data_and_scheduling.md).
7. **Overrides leave a trace.** Every cross-approval produces an `lr.pos.operation`
   record with requester, approver, reason and payload; the PIN itself is never stored.

---

## 7. Related modules and boundaries

| Concern | Owner | Page |
| --- | --- | --- |
| Employee capability fields, role presets, actor resolution, PIN approval + throttle | `la_recaida_employees` master data | [Employee master data and scheduling](../employee_master_data_and_scheduling.md) |
| Cash drawer ownership, open/pause/close, expected cash | `lr.pos.cash.drawer` | [Cash drawer](pos_employee_operations_cash_drawer.md) |
| Session close, blind cash close, cash in/out | `pos_session.py` | [Session controls](pos_employee_operations_session_controls.md) |
| Role-based pay guard, order receipts/pre-bills | `la_recaida_branding` | [Order guards and bills](../../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon/la_recaida_branding_addon_order_guards_and_bills.md) |
| Post-KDS line deletion, audited `lr.pos.operation` log | `la_recaida_pos_ops` | [Operation audit and notices](../../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_operation_audit_and_notices.md) |
| Split checks, order type, table lifecycle (guards run before/after these writes) | `la_recaida_pos_ops` | [Order lifecycle](../../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_order_lifecycle.md) |
| Recipe consumption triggered by valid line writes | `la_recaida_inventory` | [POS inventory integration](../../la_recaida_inventory_addon/pos_inventory_integration.md) |
| Frontend approval/actor helpers | `la_recaida_employees` JS | [Employee POS frontend](../employee_pos_frontend.md) |
| Addon load order, security groups, `pos.config` flags | `la_recaida_employees` bootstrap | [Addon bootstrap and registration](../addon_bootstrap_and_registration.md) |
| Parent overview of this module group | — | [POS employee operations](../pos_employee_operations.md) |

### 7.1 Layering with the branding pay guard

```mermaid
flowchart LR
    W["pos.order.write(vals)"] --> A["_lr_check_order_actor<br/>(la_recaida_employees)"]
    A --> B["_lr_check_pay_capability<br/>(la_recaida_employees)"]
    B --> C["_lr_check_pay_role<br/>(la_recaida_branding)"]
    C --> D["super().write()"]
    B -.->|"effective capability lr_can_pay"| N1["blocked if capability off"]
    C -.->|"role in cashier/manager/restrictive"| N2["blocked if role not payable, fail-closed without actor"]
```

Both guards are additive and independent: the brand layer answers *"does this role
handle money?"*, the employee layer answers *"does this employee, today, in this branch,
hold the capability?"*. Removing either one opens a hole — the code comments in both
addons say so explicitly.

---

## 8. Practical checks

- **A cashier cannot pay.** Expect two distinct messages: the employee guard's
  `"El cobro se hace en Punto de venta con un cajero."` (capability) and the branding
  role guard's equivalent (role).
- **`lr_can_take_orders` revoked mid-shift.** New orders are rejected on `create`, line
  edits on existing drafts are rejected by both `_lr_check_order_actor` (own order) and
  the author check inside `_lr_check_line_vals` (someone else's order).
- **A discount that "silently passes".** Check whether the write carried
  `price_type='automatic'`: only `manual` price changes are guarded, and discounts are
  only guarded when `> 0` (R11 — removing a discount is free).
- **Cancellation from the orders view fails with "Sin empleado valido en la sesion".**
  The caller came from a POS device (`device_identifier` present) but no employee could
  be resolved from the context or from a single logged employee; the expected fix is to
  log in with a PIN.
- **An internal migration is blocked.** Server-side writers should pass
  `with_context(lr_skip_capacity_check=_LR_SKIP_CAPACITY)` from
  `la_recaida_employees.models._security`. Nothing else works — the value is not a
  boolean.
