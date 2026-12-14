# Cash Drawer per Employee (`lr.pos.cash.drawer`)

## Introduction

The `pos_employee_operations_cash_drawer` module implements the **per-employee cash drawer** of
La Recaída Bar. In a bar where several employees share one physical POS and one Odoo user, the
standard POS session-level cash count is not enough: the system must know **who** had the cash,
**how much** was in the drawer when it was opened, **how much** should be there now, and **how
much** was physically counted when it was closed.

The whole feature lives in a single Python model — `lr.pos.cash.drawer` implemented in
`extra-addons/la_recaida_employees/models/cash_drawer.py` — plus the `pos.config` switches that
turn parts of it on/off, the `pos.order` / `pos.session` guards that consume it, the back-office
list/form views, and the ACLs declared in `security/ir.access.csv`.

This page documents the drawer model itself: its fields, its state machine, the expected-cash
formula, and its authorization rules. For the surrounding controls see:

- [Session controls](pos_employee_operations_session_controls.md) — `lr_can_close_session`,
  blind closing, cash in/out, `close_session_from_ui` guards.
- [Order & line guards](pos_employee_operations_order_line_guards.md) — where
  `lr_require_open_drawer` is enforced while paying/creating orders.
- [Employee master & access](../employee_master_and_access.md) — capabilities
  (`lr_can_close_session`, `lr_can_cash_in_out`, `lr_blind_cash_close`), role presets and the
  approver-by-PIN mechanism used here.

---

## Position in the addon

```mermaid
flowchart TD
    CFG["pos.config<br/>lr_cash_float_amount<br/>lr_drawer_require_note<br/>lr_require_open_drawer"]
    SES["pos.session<br/>logged_employee_ids<br/>bank_statement_line_ids"]
    EMP["hr.employee<br/>capabilities + role + PIN"]
    DRAWER["lr.pos.cash.drawer<br/>(this module)"]
    ORD["pos.order<br/>cash payments"]
    PAY["pos.payment<br/>type = cash"]
    AUDIT["la_recaida_audit<br/>drawer_difference event"]
    UI["Back-office views<br/>Gavetas menu"]

    CFG --> DRAWER
    SES --> DRAWER
    EMP --> DRAWER
    PAY --> DRAWER
    SES --> PAY
    ORD --> PAY
    DRAWER --> AUDIT
    DRAWER --> UI
    DRAWER -. "lr_require_open_drawer guard" .-> ORD
```

The model is registered through `extra-addons/la_recaida_employees/models/__init__.py`
(`from . import cash_drawer`) and exposed to the back office by
`extra-addons/la_recaida_employees/views/cash_drawer_views.xml`
(list + form + action `action_lr_pos_cash_drawer`, menu *Gavetas*).

---

## Data model

`LrPosCashDrawer` (`_name = "lr.pos.cash.drawer"`, `_order = "started_at desc, id desc"`).

| Field | Type | Notes |
| --- | --- | --- |
| `session_id` | Many2one `pos.session` | Required, `ondelete="cascade"`, indexed. Anchors the drawer to one POS session. |
| `config_id` | Many2one `pos.config` | Related stored from `session_id.config_id`. |
| `company_id` | Many2one `res.company` | Related stored (used by the multi-company record rule). |
| `currency_id` | Many2one `res.currency` | Related stored; every monetary field is expressed in it. |
| `employee_id` | Many2one `hr.employee` | Required, `ondelete="restrict"`, indexed — the drawer **owner**. |
| `state` | Selection | `open` *(Abierta)*, `paused` *(Por contar)*, `closed` *(Cerrada)*. Default `open`. |
| `opening_amount` | Monetary | Cash float at opening (Fondo inicial). |
| `expected_amount` | Monetary, readonly | Frozen when pausing; recomputed at close time. |
| `counted_amount` | Monetary | Physical count typed by the operator. |
| `difference_amount` | Monetary, readonly | `counted − expected` (surplus/deficit). |
| `started_at` | Datetime | Opening timestamp; default now; the lower bound of the cash window. |
| `paused_at` | Datetime, readonly | Moment the drawer was sent to count. |
| `closed_at` | Datetime, readonly | Closing timestamp. |
| `counted_by_id` | Many2one `hr.employee` | Who actually performed the count (may be a manager) — feeds the audit trail. |
| `note` | Text | Reason for the difference. |

### State machine

```mermaid
stateDiagram-v2
    [*] --> open: "lr_open_drawer(session, employee, opening_amount)"
    open --> paused: "lr_pause() — freezes expected_amount at now()"
    paused --> paused: "lr_close() with counted == expected"
    open --> closed: "lr_close(counted) — expected recomputed at now()"
    paused --> closed: "lr_close(counted) — expected = frozen value"
    closed --> [*]: "immutable: write() / unlink() blocked"
```

Two invariants are enforced structurally rather than by convention:

1. **One active drawer per session.** `_lr_check_single_active_drawer` (`@api.constrains`) and
   the explicit lookup in `lr_open_drawer` both refuse a second `open`/`paused` drawer in the
   same `pos.session`, reporting the name of the employee who holds the active one.
2. **Closed drawers are immutable.** `write()` raises `UserError` (*"Una gaveta cerrada no se
   modifica."*) and `unlink()` raises *"Una gaveta cerrada no se borra."* A closed drawer is
   evidence: `counted_amount`, `difference_amount` and `note` cannot be retro-edited — the same
   "never balance the books afterwards" rule that governs the POS closing flow (see
   [operational scripts](../../../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_pos_data_and_session_fixes.md),
   `scripts/close_pos_session.py`).

---

## Lifecycle

### 1. Opening — `lr_open_drawer(session_id, employee_id, opening_amount=None)`

Validation ladder, in order:

```mermaid
flowchart TD
    A["lr_open_drawer(session_id, employee_id)"] --> B{"session and employee exist?"}
    B -- "no" --> E1["UserError: sesion o empleado invalidos"]
    B -- "yes" --> C{"session.state == 'opened'?"}
    C -- "no" --> E2["UserError: la sesion POS no esta abierta"]
    C -- "yes" --> D{"employee in session.logged_employee_ids?"}
    D -- "no" --> E3["AccessError: empleado no logueado en la sesion"]
    D -- "yes" --> F{"employee._lr_has_capability('lr_can_close_session')?"}
    F -- "no" --> E4["AccessError: no puede cerrar gaveta en este POS"]
    F -- "yes" --> G{"_lr_active_for_session(session) empty?"}
    G -- "no" --> E5["UserError: ya hay una gaveta activa"]
    G -- "yes" --> H["create(opening_amount = carried-over or float)"]
```

The opening balance is **not** reset every time: if a previous drawer in the *same session* was
already closed, its `counted_amount` becomes the new opening amount (the physical cash carries
over between shifts). Otherwise the POS-level default `pos.config.lr_cash_float_amount`
(*Fondo fijo de gaveta*) is used. Only if neither exists does the drawer start at `0.0`.

The capability gate is `lr_can_close_session`, whose role preset enables it for **cashier** and
**manager** only — a `supervised` waiter cannot open a drawer (asserted by
`test_supervised_cannot_open` in `tests/test_cash_drawer.py`).

### 2. Pausing — `lr_pause()`

Moves `open → paused` and **freezes** `expected_amount = _lr_expected_at(now())`. This is the
"handing the drawer over to be counted" step: between the pause and the physical count the
cashier may still be attending tables, so the freeze keeps the count anchored to a moment. Only
a drawer in `open` state can be paused, and the caller must pass `_lr_check_owner_or_manager`.

### 3. Closing — `lr_close(counted_amount, note=False)`

```mermaid
sequenceDiagram
    participant U as "Operator (cashier or manager)"
    participant D as "lr.pos.cash.drawer"
    participant E as "hr.employee (auth helpers)"
    participant P as "pos.payment / pos.session"

    U->>D: lr_close(counted_amount, note)
    D->>D: reject if state == closed, or count < 0
    D->>E: _lr_check_owner_or_manager("lr_can_close_session")
    E-->>D: actor (owner / manager / PIN approver)
    alt state == paused
        D->>D: expected = expected_amount (frozen)
    else state == open
        D->>P: _lr_expected_at(now())
        P-->>D: expected
    end
    D->>D: difference = round(counted - expected)
    alt config.lr_drawer_require_note and difference != 0 and note < 3 chars
        D-->>U: UserError "escribe el motivo del conteo"
    else
        D->>D: write state=closed, counted, expected, difference, note, counted_by_id
        D-->>U: closed drawer (immutable)
    end
```

`counted_by_id` records the **actor** resolved by the authorization check — which may be the
manager who approved with a PIN, not the drawer owner. That distinction is what the audit layer
consumes (see below).

### 4. Closing the whole session

A drawer does not have to be closed to close the session, but `pos.session.try_cash_in_out`
requires that a cash move performed while another employee's drawer is open be authorized by
that owner or by a manager (`_lr_check_owner_or_manager("lr_can_cash_in_out")`). See
[session controls](pos_employee_operations_session_controls.md). The complementary
`pos.config.lr_drawer_block_clocked_in` switch (documented there) blocks session closing while
employees are still clocked in — the safety net for "nobody left a drawer open overnight".

---

## Expected cash: `_lr_expected_at(end_at)`

The formula mirrors Odoo's own session-closing definition, restricted to the drawer's own time
window `[started_at, end_at]`:

```
expected = opening_amount
         + Σ cash pos.payment.amount  (same session, payment method type = cash,
                                        payment_date within window,
                                        order neither singly nor globally invoiced)
         + Σ session.bank_statement_line_ids.amount (create_date within window)
```

The result is rounded with `currency_id.round()`.

```mermaid
flowchart LR
    S["started_at"] --> W{"window<br/>started_at <= t <= end_at"}
    E["end_at (now, or paused_at)"] --> W
    W --> PAYS["pos.payment<br/>payment_method.type = cash<br/>not invoiced"]
    W --> MOV["session.bank_statement_line_ids<br/>(cash in / cash out)"]
    OPEN["opening_amount"] --> SUM["expected_amount"]
    PAYS --> SUM
    MOV --> SUM
    SUM --> RND["currency_id.round()"]
```

Notes:

- The window's lower bound is the drawer's own opening, so cash taken by a **previous** drawer of
  the same session is never counted twice — it is already folded into `opening_amount` through
  the carry-over rule.
- Invoiced orders are excluded on purpose: their cash was reconciled elsewhere, matching the
  core session behaviour.
- Cash in/out movements (`pos.session.try_cash_in_out`) appear as bank statement lines on the
  session, which is why they are read from `bank_statement_line_ids` rather than from a custom
  table.

Because the value is derived and never stored until the drawer leaves `open`, a drawer left
paused keeps a stable figure and a drawer closed from `open` keeps an up-to-the-second figure.

---

## Authorization: `_lr_check_owner_or_manager(capability)`

Every state transition and every cross-employee cash operation funnels through this method. It
implements a **fail-closed** ladder:

```mermaid
flowchart TD
    A["_lr_check_owner_or_manager(capability)"] --> B["actor = hr.employee._lr_actor_employee(config)"]
    B --> C{"actor == drawer.employee_id?"}
    C -- "yes" --> OK1["Allow: owner"]
    C -- "no" --> D{"actor role == 'manager'<br/>and actor has capability?"}
    D -- "yes" --> OK2["Allow: logged-in manager"]
    D -- "no" --> E{"context lr_pos_manager_console<br/>and user.lr_is_pos_manager()?"}
    E -- "yes" --> OK3["Allow: back-office console"]
    E -- "no" --> F{"_lr_approver_from_context(capability, config)<br/>manager PIN + reason >= 3 chars?"}
    F -- "yes" --> LOG["_lr_log_approval('cash_override', ...)"] --> OK4["Allow: PIN approver"]
    F -- "no" --> DENY["AccessError: solo el dueno o un encargado"]
```

Key properties:

- **Identity comes from the authenticated user or from `logged_employee_ids`**, never from a bare
  context value: `hr.employee._lr_actor_employee()` only honours `current_cashier_id` when the
  authenticated user has no employee of their own *and* the employee is logged into an open
  session of that POS (or the user is a POS manager). See
  [employee master & access](../employee_master_and_access.md).
- **Overrides are traced.** When a manager authorizes another employee's drawer, a
  `cash_override` operation is written through `hr.employee._lr_log_approval`, which lands in
  `lr.pos.operation` and, via the audit bridge, becomes an immutable audit event
  ([operation bridge](../../../audit_compliance_and_quality_assurance/la_recaida_audit_addon/pos_audit_operational_capture/pos_audit_operational_capture_operation_bridge.md)).
  The PIN itself is never stored.
- **Capability, not just role.** The evaluated flag is the effective capability
  (`_lr_has_capability`), so removing an employee's role or archiving them revokes drawer
  privileges even if the raw boolean is still `true`.

---

## Consumers of the drawer

```mermaid
flowchart TD
    D["lr.pos.cash.drawer"]
    D -->|"_lr_active_for_session(session)"| S1["pos.session.try_cash_in_out<br/>cross-employee cash move guard"]
    D --> S2["pos.order._lr_check_pay_capability<br/>cash payment owner check +<br/>lr_require_open_drawer"]
    D --> S3["pos.order.create<br/>_lr_check_open_drawer"]
    D --> S4["la_recaida_audit lr.pos.cash.drawer<br/>drawer_difference event on close"]
```

| Consumer | What it does | Where |
| --- | --- | --- |
| `pos.session.try_cash_in_out` | If an `open` drawer exists and the actor is not its owner, calls `_lr_check_owner_or_manager("lr_can_cash_in_out")`. | [session controls](pos_employee_operations_session_controls.md) |
| `pos.order._lr_check_pay_capability` | When the payload contains a cash payment and `pos.config.lr_require_open_drawer` is on, requires an `open` drawer; if an `open` drawer belongs to someone else, requires that owner or a manager. | [order & line guards](pos_employee_operations_order_line_guards.md) |
| `pos.order.create` | Same check at order-creation time (`_lr_check_open_drawer`). | [order & line guards](pos_employee_operations_order_line_guards.md) |
| `la_recaida_audit` | Extends `lr.pos.cash.drawer.write`: when a drawer transitions to `closed` **with a non-zero difference**, emits an immutable `drawer_difference` audit event carrying expected/counted amounts, employee, approver, session and note. | [audit taxonomy & events](../../../audit_compliance_and_quality_assurance/la_recaida_audit_addon/audit_taxonomy_and_events.md) |
| Back-office views | `views/cash_drawer_views.xml`: list/form with statusbar, and the *Gavetas* menu entry under Point of Sale (restricted to `hr.group_hr_user`). | this addon |

> The `lr.pos.cash.drawer` model is **not** shipped to the POS frontend: the drawer is opened and
> closed server-side (from the POS closing dialogs / RPC), so no POS asset declares it. The
> blind-close UI patch (`pos_blind_close.js`) belongs to session closing, documented in
> [session controls](pos_employee_operations_session_controls.md) and
> [employee POS frontend](../employee_pos_frontend.md).

---

## Configuration surface (`pos.config`)

Defined in `extra-addons/la_recaida_employees/models/pos_config.py`:

| Switch | Default | Effect on the drawer |
| --- | --- | --- |
| `lr_cash_float_amount` | `0.0` | Suggested opening amount when no previous closed drawer exists in the session. |
| `lr_drawer_require_note` | `True` | A non-zero `difference_amount` cannot be closed without a note of ≥ 3 characters. |
| `lr_require_open_drawer` | `False` | Cash payments require an `open` drawer in the session (enforced in `pos.order`). Off by default so a payment is never blocked by bookkeeping. |
| `lr_drawer_block_clocked_in` | `False` | Consumed by `pos.session.close_session_from_ui`, not by the drawer itself. |
| `lr_drawer_deposit_required` | `True` | Checklist flag feeding the deposit workflow in [pos admin session deposit](../../../pos_administration_and_configuration/la_recaida_pos_admin_addon/pos_admin_core_models/pos_admin_core_models_session_deposit.md). |

---

## Access rights & multi-company

From `extra-addons/la_recaida_employees/security/ir.access.csv`:

| Group | Rights on `lr.pos.cash.drawer` |
| --- | --- |
| `point_of_sale.group_pos_user` | `read`, `create`, `write` (no unlink) |
| `point_of_sale.group_pos_manager` | full `crud` |
| `hr.group_hr_manager` | full `crud` |
| Global record rules (no group) | `company_id in company_ids` for read and for `create`/`write`/`unlink` |

Record-level restrictions (owner/manager) are **not** expressed as ir.rule records: they are
enforced in Python by `_lr_check_owner_or_manager`, so that a legitimate manager can act on any
drawer of their POS while the ORM still permits the read/list/menu access a `group_pos_user`
needs for the UI.

---

## Operational notes

- **Backfill after upgrade.** `post_init_hook` (`hooks.py`) applies capability presets so the
  `lr_can_close_session` flag actually exists on employees who already hold a POS role. Odoo 20
  only runs it on *install*, so after an upgrade run
  `scripts/backfill_employee_caps.py` — otherwise no employee can open a drawer because their
  flags are still at the model default (`False`). See
  [operational scripts](../../../runtime_deployment_and_operational_resilience/operational_scripts.md).
- **Session close from the shell.** `scripts/close_pos_session.py` closes a session with the
  counted cash supplied explicitly; it does **not** touch `lr.pos.cash.drawer` records, so an
  abandoned drawer stays visible in the *Gavetas* list and must be closed through the normal
  flow. Differences are recorded as found, never "balanced".
- **Tests.** `tests/test_cash_drawer.py` pins the whole contract: float fallback and carry-over,
  single-active-drawer enforcement, role gating of opening, the expected-cash window
  (`test_expected_includes_cash_payment_and_move`), immutability of closed drawers, the note
  requirement on differences, cross-employee cash moves with and without a manager PIN, and the
  `lr_require_open_drawer` guards on `pos.order.create` and payment.

---

## Summary

`lr.pos.cash.drawer` gives La Recaída Bar a **per-shift, per-employee cash accountability
record** layered on top of Odoo's session closing:

- one active drawer per session, opened by a cashier or manager logged into that session;
- an expected amount computed with the core closing formula inside the drawer's own time window;
- an immutable closed record holding expected, counted, difference, approver and note;
- fail-closed authorization with a traced PIN-override path into the audit trail;
- optional hard guards (`lr_require_open_drawer`) and a mandatory reason whenever the count does
  not match.

Related pages: [POS employee operations](../pos_employee_operations.md) ·
[la_recaida_employees addon](../../la_recaida_employees_addon.md) ·
[POS service operations & workforce controls](../../../pos_service_operations_and_workforce_controls.md).
