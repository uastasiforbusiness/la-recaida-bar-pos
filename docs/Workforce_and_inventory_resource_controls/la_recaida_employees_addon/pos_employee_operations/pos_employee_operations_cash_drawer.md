# Cash Drawer Operations (`pos_employee_operations_cash_drawer`)

## Introduction

This page documents the **per-employee cash drawer** (`lr.pos.cash.drawer`) of the
`la_recaida_employees` add-on and the `pos.config` flags that steer it.

The model turns the classic Odoo "one cash register per session" into a
**shift ledger owned by a named employee**: who opened the drawer, with what
float, what the system expected at the moment of counting, what was physically
counted, and who signed the difference. It is the accountable counterpart of the
session-level cash controls documented in
[session controls](pos_employee_operations_session_controls.md) and of the
payment guards documented in
[order guards](pos_employee_operations_order_guards.md).

Scope of this page:

| Component | File | Role |
| --- | --- | --- |
| `lr.pos.cash.drawer` (`LrPosCashDrawer`) | `extra-addons/la_recaida_employees/models/cash_drawer.py` | Drawer entity, lifecycle (`open` → `paused` → `closed`), expected-cash computation, owner/manager authorization |
| `pos.config` (`PosConfig`) | `extra-addons/la_recaida_employees/models/pos_config.py` | Drawer policy flags (`lr_cash_float_amount`, `lr_drawer_require_note`, `lr_drawer_deposit_required`, `lr_drawer_block_clocked_in`, `lr_require_open_drawer`) |

Everything about employee capabilities (`lr_can_close_session`,
`lr_can_cash_in_out`, `lr_blind_cash_close`) and the PIN-approval mechanism is
owned by other modules; see
[employee master data and scheduling](../employee_master_data_and_scheduling.md)
and [add-on bootstrap and registration](../addon_bootstrap_and_registration.md).

---

## Architecture and component relationships

```mermaid
flowchart TB
    subgraph EmployeeAddon["la_recaida_employees"]
        Drawer["LrPosCashDrawer<br/>lr.pos.cash.drawer"]
        Cfg["PosConfig<br/>drawer policy flags"]
        Sess["PosSession<br/>try_cash_in_out<br/>close_session_from_ui"]
        Order["PosOrder<br/>cash payment guards"]
        Emp["HrEmployee<br/>_lr_has_capability<br/>_lr_actor_employee<br/>_lr_approver_from_context"]
    end

    subgraph Core["Odoo core"]
        PS["pos.session"]
        PO["pos.order"]
        PAY["pos.payment"]
        BSL["account.bank.statement.line"]
        HR["hr.employee"]
    end

    subgraph Others["Other La Recaida add-ons"]
        Audit["la_recaida_audit<br/>lr.pos.cash.drawer write hook<br/>lr.audit.event drawer_difference"]
        Admin["la_recaida_pos_admin<br/>admin console<br/>_lr_drawer_data<br/>lr_open_drawer_for_employee<br/>lr_close_drawer"]
        Blind["pos_blind_close.js<br/>blind count popup"]
        Op["la_recaida_pos_ops<br/>lr.pos.operation<br/>approval log"]
    end

    Drawer --> PS
    Drawer --> PAY
    Drawer --> BSL
    Drawer --> HR
    Drawer --> Cfg
    Drawer --> Emp
    Order --> Drawer
    Order --> Cfg
    Sess --> Drawer
    Sess --> Emp
    Admin --> Drawer
    Admin --> Cfg
    Audit --> Drawer
    Audit --> PS
    Blind --> Sess
    Emp --> Op
```

The drawer is deliberately **thin on policy and heavy on accounting**: all
capability checks delegate to `hr.employee`, all policy switches live on
`pos.config`, and all downstream consumers (orders, cash moves, admin console,
audit) read the drawer through `_lr_active_for_session()` rather than
duplicating the "is there an open drawer?" query.

---

## Data model

`lr.pos.cash.drawer` has `_order = "started_at desc, id desc"`, i.e. the most
recent drawer first.

| Field | Type | Notes |
| --- | --- | --- |
| `session_id` | Many2one `pos.session`, required, `ondelete="cascade"`, indexed | Owner of the drawer; a drawer cannot outlive its session |
| `config_id` | Many2one `pos.config`, related + stored + readonly | Derived from the session |
| `company_id` | Many2one `res.company`, related + stored + readonly | Derived from the session |
| `currency_id` | Many2one `res.currency`, related + stored + readonly | All monetary fields use it as `currency_field` |
| `employee_id` | Many2one `hr.employee`, required, `ondelete="restrict"`, indexed | The drawer **owner**; `restrict` keeps the audit trail intact |
| `state` | Selection `open` / `paused` / `closed` | See the state machine below |
| `opening_amount` | Monetary, required, default `0.0` | Float handed to the employee |
| `expected_amount` | Monetary, readonly, `copy=False` | Snapshot of the expectation |
| `counted_amount` | Monetary, `copy=False` | Physical count typed by the employee |
| `difference_amount` | Monetary, readonly, `copy=False` | `counted_amount - expected_amount` |
| `started_at` | Datetime, required, default now | Lower bound of the cash window |
| `paused_at` | Datetime, readonly, `copy=False` | When the drawer was sent to counting |
| `closed_at` | Datetime, readonly, `copy=False` | Closing timestamp |
| `counted_by_id` | Many2one `hr.employee`, `ondelete="set null"` | Who counted; differs from the owner when a manager or PIN approver closed it |
| `note` | Text | Reason for the count; mandatory when there is a difference and `lr_drawer_require_note` is on |

### Invariants enforced by the model

| Invariant | Mechanism | Message |
| --- | --- | --- |
| **One active drawer per session** | `@api.constrains("session_id", "state")` `_lr_check_single_active_drawer` | `Ya hay una gaveta activa en esta sesion (%s). Cierrala antes de abrir otra.` |
| **Closed drawers are immutable** | `write()` raises when any record in `self` is `closed` | `Una gaveta cerrada no se modifica.` |
| **Closed drawers are permanent** | `unlink()` raises for `closed` records | `Una gaveta cerrada no se borra.` |
| **Non-negative count** | `lr_close()` validates the argument | `El conteo no puede ser negativo.` |
| **Difference requires a reason** | `lr_close()` when `lr_drawer_require_note` and `difference != 0` | `Hay diferencia de efectivo: escribe el motivo del conteo.` |

> The immutability is intentional: a closed drawer is accounting evidence. The
> audit add-on additionally subscribes to the transition into `closed` (see
> [Audit integration](#audit-integration)).

---

## Drawer lifecycle

```mermaid
stateDiagram-v2
    [*] --> open : lr_open_drawer(session_id, employee_id, opening_amount)
    open --> paused : lr_pause() freezes expected_amount
    open --> closed : lr_close(counted_amount, note)
    paused --> closed : lr_close(counted_amount, note) uses frozen expected
    closed --> [*] : immutable, never written or unlinked
    paused --> paused : constraint blocks a second active drawer in the session
```

* **`open`** — the drawer is live. `expected_amount` is **not** stored: it is
  recomputed on demand by `_lr_expected_at()`.
* **`paused`** ("por contar") — the drawer has been sent to counting. The
  expectation is frozen at `paused_at` into `expected_amount` so the employee
  cannot game the count by letting sales accumulate.
* **`closed`** — terminal. `expected_amount`, `counted_amount`,
  `difference_amount`, `counted_by_id`, `closed_at` and `note` are all written
  in a single `write()` call.

### Opening a drawer

`lr_open_drawer(session_id, employee_id, opening_amount=None)` (model-level,
`@api.model`) validates, in order:

1. The session and employee exist — `La sesion o el empleado no son validos.`
2. `session.state == "opened"` — `La sesion POS no esta abierta.`
3. The employee is in `session.sudo().logged_employee_ids` —
   `El empleado no esta logueado en esta sesion de caja.`
4. The employee holds `lr_can_close_session` for `session.config_id` —
   `Este empleado no puede cerrar gaveta en este POS.`
5. No active drawer exists in the session (defensive duplicate of the
   constraint).

**Float resolution** when `opening_amount` is `None`:

```mermaid
flowchart LR
    A["opening_amount is None"] --> B{"Previous closed drawer in this session with a counted_amount?"}
    B -->|"yes"| C["opening_amount = previous.counted_amount"]
    B -->|"no"| D["opening_amount = config.lr_cash_float_amount or 0.0"]
    C --> E["create drawer, state = open"]
    D --> E
```

Carrying the last physical count forward is what makes consecutive drawers in
one long session reconcile: yesterday's leftover becomes today's float without
someone retyping it.

### Closing a drawer

`lr_close(counted_amount, note=False)`:

1. Rejects an already-closed drawer.
2. Rejects `counted_amount` that is `None` or negative.
3. Resolves the acting employee with `_lr_check_owner_or_manager(...)`.
4. Rounds the count with `currency_id.round()`.
5. Chooses the expectation:
   * `paused` → the **frozen** `expected_amount` (and keeps `paused_at`);
   * `open` → `_lr_expected_at(now)`, computed at closing time.
6. `difference = round(counted - expected)`.
7. Enforces the mandatory note when `config.lr_drawer_require_note` and the
   difference is non-zero (note must be at least 3 characters after `strip()`).
8. Writes `closed` state plus all derived fields, with `counted_by_id` set to the
   resolved actor (falling back to the owner).

```mermaid
sequenceDiagram
    participant UI as POS / admin console
    participant Drawer as lr.pos.cash.drawer
    participant Emp as hr.employee
    participant Core as pos.payment + bank statement lines
    participant Audit as la_recaida_audit

    UI->>Drawer: lr_close(counted_amount, note)
    Drawer->>Drawer: validate state != closed and counted >= 0
    Drawer->>Emp: _lr_actor_employee(config_id)
    Drawer->>Emp: _lr_check_owner_or_manager("lr_can_close_session")
    alt drawer was open
        Drawer->>Core: _lr_expected_at(now)
        Core-->>Drawer: cash payments + cash moves in window
    else drawer was paused
        Drawer->>Drawer: reuse frozen expected_amount and paused_at
    end
    Drawer->>Drawer: difference = round(counted - expected)
    Drawer->>Drawer: require note if difference != 0 and lr_drawer_require_note
    Drawer->>Drawer: write(state=closed, counted/expected/difference, counted_by_id)
    Drawer-->>Audit: write() hook detects closing with a difference
    Audit->>Audit: lr.audit.event _lr_log("drawer_difference", ...)
    Drawer-->>UI: closed drawer record
```

---

## Expected cash computation

`_lr_expected_at(end_at)` deliberately reproduces the definition used by the
core session closing, so the drawer figure and the session figure never
disagree for the same window:

```
expected = opening_amount
         + SUM(cash pos.payment within [started_at, end_at], not invoiced)
         + SUM(account.bank.statement.line created within [started_at, end_at])
```

```mermaid
flowchart TB
    A["started_at (drawer opening)"] --> W["window [started_at, end_at]"]
    B["end_at (now, or paused_at)"] --> W
    W --> P["pos.payment filtered by session_id<br/>payment_method_id.type == cash<br/>payment_date inside window"]
    P --> P2["discard payments whose order is<br/>is_singly_invoiced or is_globally_invoiced"]
    W --> M["session.bank_statement_line_ids<br/>create_date inside window<br/>cash in / cash out"]
    P2 --> T["total = opening_amount + sum(payments) + sum(moves)"]
    M --> T
    T --> R["currency_id.round(total)"]
```

Implementation notes worth remembering while maintaining this code:

* The payment domain is filtered **in Python** after the search (`filtered(...)`) —
  `is_singly_invoiced` / `is_globally_invoiced` are computed on the order.
* Cash in/out moves are matched on `create_date` of the bank statement line, not
  on a business date field.
* `end_at` defaults to `fields.Datetime.now()` when falsy.
* Only payments belonging to the **drawer's session** count; a drawer never
  spans sessions.

---

## Authorization model

Every mutating operation on the drawer goes through `_lr_check_owner_or_manager(capability)`,
which returns the **employee credited as the actor** (used for `counted_by_id`
and for approval logging). `_lr_actor()` resolves the acting employee with
`hr.employee._lr_actor_employee(self.config_id)` — an RPC cannot impersonate
another employee through the context unless it is a POS manager or the employee
is logged into an open session.

```mermaid
flowchart TB
    S["_lr_check_owner_or_manager(capability)"] --> A["actor = _lr_actor()"]
    A --> D{"actor == drawer.employee_id?"}
    D -->|"yes"| OK["return actor"]
    D -->|"no"| E{"actor is POS manager<br/>AND _lr_has_capability(capability, config)?"}
    E -->|"yes"| OK
    E -->|"no"| C{"context lr_pos_manager_console<br/>AND user.lr_is_pos_manager()?"}
    C -->|"yes"| OK
    C -->|"no"| F["hr.employee._lr_approver_from_context(capability, config)"]
    F --> G{"Approver resolved from<br/>manager PIN + reason >= 3 chars?"}
    G -->|"yes"| L["_lr_log_approval('cash_override', actor, approver, reason,<br/>session, payload='drawer=ID employee=ID')"]
    L --> OK
    G -->|"no"| X["raise AccessError<br/>Solo el dueno de la gaveta o un encargado puede operar esta gaveta."]
```

Key points:

* The **owner** always passes — the drawer is their shift ledger.
* A **manager** passes twice: through the capability system, and through the
  `lr_pos_manager_console` context flag used by the admin console
  (`la_recaida_pos_admin`), which is a server-set context key.
* A **PIN approval** (a manager typing their PIN on the cashier's screen, reason
  ≥ 3 characters) is accepted and audited via `_lr_log_approval`, which writes an
  `lr.pos.operation` record with `approver_id` and `reason`. The PIN itself is
  never logged.
* Without any of those, the call fails closed with `AccessError`.

The PIN throttle, manager lookup and approval logging live in
`hr.employee._lr_approver_from_pin` / `_lr_approver_from_context` /
`_lr_log_approval`; see
[employee master data and scheduling](../employee_master_data_and_scheduling.md).

---

## Configuration (`pos.config`) flags

All drawer policy is per point of sale, defined in
`extra-addons/la_recaida_employees/models/pos_config.py`.

| Field | Type | Default | Meaning | Consumed by |
| --- | --- | --- | --- | --- |
| `lr_cash_float_amount` | Monetary | `0.0` | Suggested float when opening a drawer and no previous count exists | `lr.pos.cash.drawer.lr_open_drawer`; editable in the admin console config screen (`lr_config_data` / `lr_config_save`) |
| `lr_drawer_require_note` | Boolean | `True` | A non-zero difference forces a note (≥ 3 chars) on close | `lr.pos.cash.drawer.lr_close` |
| `lr_drawer_deposit_required` | Boolean | `True` | Marks the bank deposit as a pending checklist item until registered | `PosConfig._lr_close_checklist` in `la_recaida_pos_admin` |
| `lr_drawer_block_clocked_in` | Boolean | `False` | Blocks session closing when a logged employee has no check-out | `PosSession.close_session_from_ui` in this add-on |
| `lr_require_open_drawer` | Boolean | `False` | A cash payment requires an `open` drawer in the session | `PosOrder.create` / `write` → `_lr_check_open_drawer`, `_lr_check_pay_capability` |

Deliberate defaults: the two blocking flags (`lr_drawer_block_clocked_in`,
`lr_require_open_drawer`) ship **off** so the bar is never unable to take money
because a drawer was not opened; the two evidence flags
(`lr_drawer_require_note`, `lr_drawer_deposit_required`) ship **on**.

### Other behaviour in the same `pos_config.py`

* `_lr_check_role_lists_disjoint` — a `@api.constrains` over `ROLE_FIELDS`
  (`supervised_employee_ids`, `restrictive_employee_ids`, `cashier_employee_ids`,
  `manager_employee_ids`) that raises `ValidationError`
  (`Un empleado no puede estar en dos listas de rol del POS a la vez...`) if an
  employee appears in two role lists. The role lists are written **only** through
  the employee screen flow; this constraint catches writes coming from the
  console, settings or SQL-adjacent paths instead of silently accepting an
  ambiguous role. Role precedence itself lives in `hr.employee._lr_role_for`.
* `_load_pos_data_fields` — pass-through override noting that capacities travel
  on `hr.employee`, not on `pos.config`. There is nothing drawer-related to add
  to the POS data payload from this model.

---

## Integration points

### Order guards (cash payments)

`la_recaida_employees/models/pos_order.py` consults the drawer in two places,
both governed by `lr_require_open_drawer`:

* `_lr_check_open_drawer(config, session, payments)` — called from `create()`.
  If any incoming payment method has `type == "cash"` and there is no `open`
  drawer in the session, it raises `AccessError`
  (`Abre la gaveta antes de cobrar en efectivo.`).
* `_lr_check_pay_capability(vals)` — called from `write()`. Same requirement for
  cash payments, plus: **if a drawer is open and the paying actor is not its
  owner**, `_lr_check_owner_or_manager("lr_can_pay")` runs, so a colleague cannot
  pay into someone else's drawer without permission or a PIN approval.

Full details of the payment/line/cancel guards are in
[order guards](pos_employee_operations_order_guards.md).

### Session controls (cash in/out, closing)

`la_recaida_employees/models/pos_session.py`:

* `try_cash_in_out(...)` — after the capability check on `lr_can_cash_in_out`,
  it fetches `_lr_active_for_session(self)` and, if the drawer is `open` and the
  actor is not the owner, calls `drawer._lr_check_owner_or_manager("lr_can_cash_in_out")`.
  Cash in/out of a session therefore stays attributable to the drawer owner.
* `close_session_from_ui(...)` — enforces `lr_drawer_block_clocked_in`, raising
  `Hay empleados sin registrar salida: ...` when a logged employee still has an
  open `hr.attendance`.
* `get_closing_control_data()` — implements the blind count (R16): the server
  strips `amount`, `opening` and `payment_amount` from `default_cash_details`
  and sets `blind = True` when the closing actor lacks `lr_blind_cash_close`. The
  drawer figure is never used to pre-fill the count.

See [session controls](pos_employee_operations_session_controls.md) and
[employee POS frontend](../employee_pos_frontend.md) (the
`static/src/js/pos_blind_close.js` patch that reads `blind` and hides the
difference until a count is typed).

### Admin console (`la_recaida_pos_admin`)

The manager console reuses the drawer rather than reimplementing it:

| Console entry point | Delegates to |
| --- | --- |
| `PosConfig._lr_drawer_data(session)` | `_lr_active_for_session(session)`; returns `id`, `employee_id`, `employee_name`, `state`, `opening_amount`, `expected_amount` (recomputed when `open`, frozen when `paused`), or `False` when there is no active drawer |
| `PosConfig.lr_open_drawer_for_employee(config_id, employee_id)` | Requires a POS manager, finds the open session of the POS, calls `lr.pos.cash.drawer.lr_open_drawer(session.id, employee_id)` |
| `PosConfig.lr_close_drawer(config_id, drawer_id, counted_amount)` | Validates that the drawer belongs to the config, then calls `drawer.with_context(lr_pos_manager_console=True).lr_close(counted_amount)` |
| `PosConfig._lr_close_checklist(config, session)` | Adds the `drawer` item ("Gaveta por contar", warning severity) and the `deposit` item driven by `lr_drawer_deposit_required` |

The `lr_pos_manager_console` context flag is what lets the console close a drawer
owned by somebody else without a PIN. See
[POS admin backend models](../../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_backend_models/pos_admin_backend_models_session_deposit_controls.md)
for the deposit side of the same closing flow.

### Audit integration

`la_recaida_audit/models/lr_pos_cash_drawer.py` extends the drawer with a `write()`
hook: whenever a drawer moves **from a non-closed state to `closed`** and
`difference_amount` is non-zero, it emits an `lr.audit.event` of kind
`drawer_difference` carrying `employee_id`, `approver_id` (the `counted_by_id`),
`session_id`, `config_id`, `amount = difference_amount`, `currency_id`,
`reason_note = note` and a `new_value` snapshot of
`esperado=... contado=...`.

Because `lr.audit.event` is hash-chained and immutable (`write()` and `unlink()`
always raise `AccessError`), the difference becomes tamper-evident evidence.
Details in
[POS audit integration](../../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon/pos_audit_integration.md).

---

## Error catalogue

| Exception | Message | Trigger |
| --- | --- | --- |
| `UserError` | `La sesion o el empleado no son validos.` | `lr_open_drawer` with unknown session/employee |
| `UserError` | `La sesion POS no esta abierta.` | `lr_open_drawer` on a non-`opened` session |
| `AccessError` | `El empleado no esta logueado en esta sesion de caja.` | Employee not in `logged_employee_ids` |
| `AccessError` | `Este empleado no puede cerrar gaveta en este POS.` | Missing `lr_can_close_session` |
| `UserError` | `Ya hay una gaveta activa en esta sesion (...). Cierrala antes de abrir otra.` | Second active drawer (constraint or open check) |
| `UserError` | `Solo una gaveta abierta puede pausarse.` | `lr_pause` on a non-`open` drawer |
| `UserError` | `Esta gaveta ya esta cerrada.` | `lr_close` twice |
| `UserError` | `El conteo no puede ser negativo.` | Negative or missing count |
| `UserError` | `Hay diferencia de efectivo: escribe el motivo del conteo.` | Difference without a ≥ 3-char note when `lr_drawer_require_note` |
| `UserError` | `Una gaveta cerrada no se modifica.` / `... no se borra.` | Write or unlink on a closed drawer |
| `AccessError` | `Solo el dueno de la gaveta o un encargado puede operar esta gaveta.` | `_lr_check_owner_or_manager` fails closed |
| `AccessError` | `Abre la gaveta antes de cobrar en efectivo.` | `lr_require_open_drawer` on with no open drawer (from `pos_order`) |

---

## Operational checklist

1. Set `lr_cash_float_amount` per POS so the first drawer of the day does not open
   at zero.
2. Decide whether `lr_require_open_drawer` should be enabled (blocking) or left
   off (advisory) — the admin close checklist already warns about an active
   drawer either way.
3. Keep `lr_drawer_require_note` on: it is what turns a difference into a
   documented, auditable event rather than an unexplained number.
4. Grant `lr_can_close_session` only to roles that should own a drawer (by preset,
   `cashier` and `manager` have it; `supervised` and `restrictive` do not).
5. Leave `lr_blind_cash_close` off for cashiers so closing is a blind count and on
   for managers so they can reconcile.

---

## Related documentation

* [Employee POS operations](../pos_employee_operations.md) — parent module
* [Order guards](pos_employee_operations_order_guards.md) — cash payment and line/edit guards that read the drawer
* [Session controls](pos_employee_operations_session_controls.md) — cash in/out, blind close and session closing
* [Employee POS frontend](../employee_pos_frontend.md) — `pos_blind_close.js`, `pos_approval.js`, `pos_actor_patches.js`
* [Employee master data and scheduling](../employee_master_data_and_scheduling.md) — capabilities, roles, PIN approval, attendance
* [Add-on bootstrap and registration](../addon_bootstrap_and_registration.md) — manifest, `cash_drawer_views.xml`, security
* [POS audit integration](../../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon/pos_audit_integration.md) — `drawer_difference` events
* [POS admin backend models](../../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_backend_models/pos_admin_backend_models_session_deposit_controls.md) — deposit registration and close checklist
* [POS admin frontend screens](../../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_frontend_screens.md) — console UI that opens and closes drawers
