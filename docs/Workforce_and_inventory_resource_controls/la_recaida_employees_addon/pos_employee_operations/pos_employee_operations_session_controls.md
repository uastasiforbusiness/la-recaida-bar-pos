# POS Session Controls (`pos_session.py`)

**Source:** `extra-addons/la_recaida_employees/models/pos_session.py` → `PosSession`
**Add-on:** `la_recaida_employees` v20.0.3.11.0 (depends on `hr`, `hr_attendance`, `pos_hr`, `point_of_sale`, `la_recaida_branding`)

## 1. Purpose

This sub-module is the **cash-session authority layer** of the employee resource-control
stack. It extends Odoo's `pos.session` model with three server-side policies that decide
*who* may perform a cash-session action and *what information* they may see while doing it:

| Policy | Odoo hook | Business rule |
|---|---|---|
| **Clocked-in employee block** | `close_session_from_ui` | A POS whose config flag `lr_drawer_block_clocked_in` is on may not close a session while any employee logged into that session still has an open `hr.attendance`. |
| **Blind cash close (R16)** | `get_closing_control_data` | The expected cash / opening balance / payment totals are **removed on the server** for anyone who does not hold the `lr_blind_cash_close` capability, so the cashier must blind-count. |
| **PIN-authenticated cash movements** | `try_cash_in_out` | Cash in/out requires an actor logged into *this* session that either holds `lr_can_cash_in_out` or is approved by a manager PIN; drawer ownership is then checked. |

Identity resolution for all three lives in the private helper `_lr_closing_actor()`, which
deliberately refuses to trust the JSON-RPC `current_cashier_id` context key on its own.

> **Scope boundary.** This page documents session-level (closing / cash-movement) controls.
> Drawer *lifecycle* (open / pause / count / close of `lr.pos.cash.drawer`) is documented in
> [cash drawer controls](pos_employee_operations_cash_drawer.md); order and line guards are in
> [order guards](pos_employee_operations_order_guards.md); the capability model itself is in
> [employee master data and scheduling](../employee_master_data_and_scheduling.md); the
> blind-close client patch is in [employee POS frontend](../employee_pos_frontend.md).

---

## 2. Architecture and position in the system

```mermaid
flowchart TD
    subgraph addon["la_recaida_employees"]
        PS["PosSession<br/>pos_session.py"]
        PC["PosConfig<br/>lr_drawer_block_clocked_in"]
        HE["HrEmployee<br/>_lr_has_capability<br/>_lr_actor_employee<br/>_lr_approver_from_context"]
        CD["LrPosCashDrawer<br/>_lr_active_for_session<br/>_lr_check_owner_or_manager"]
        RU["ResUsers<br/>_has_cash_move_permission"]
    end

    subgraph other["Other La Recaida add-ons"]
        AUD["la_recaida_audit<br/>PosSession.close_session_from_ui"]
        ADM["la_recaida_pos_admin<br/>PosSession.lr_register_deposit"]
        BRD["la_recaida_branding<br/>lr_is_pos_manager"]
    end

    CORE["Odoo core<br/>pos.session / point_of_sale"]

    PS -->|"reads flag"| PC
    PS -->|"capability + actor"| HE
    PS -->|"drawer ownership"| CD
    PS -->|"super()"| AUD
    AUD -->|"super()"| CORE
    RU -->|"_lr_actor_open_session"| HE
    ADM -->|"wraps session close fields"| CORE
    HE -->|"manager check"| BRD
    HE -->|"_lr_log_approval"| AUD
```

### 2.1 Inheritance chain on `pos.session`

Multiple add-ons override the same two session methods. Odoo composes them so that the
**last-loaded module wraps the earlier ones** (`super()` walks back toward core). Because
`la_recaida_audit` and `la_recaida_pos_admin` both declare `la_recaida_employees` in their
`depends`, the effective call order is:

```mermaid
flowchart LR
    A["la_recaida_audit<br/>close_session_from_ui<br/>logs drawer_difference event"] --> B["la_recaida_employees<br/>close_session_from_ui<br/>clocked-in block (this module)"]
    B --> C["Odoo core<br/>close_session_from_ui"]
    D["la_recaida_audit<br/>get_closing_control_data<br/>untouched"] --> E["la_recaida_employees<br/>get_closing_control_data<br/>blind close stripping"]
    E --> F["Odoo core<br/>get_closing_control_data"]
```

**Consequence to keep in mind:** if this module raises `UserError` for clocked-in employees,
the audit-side `drawer_difference` event is never written (nothing was closed). Conversely,
when the session *does* close, `la_recaida_audit` calls `self._lr_closing_actor()` — the
helper defined **here** — to attribute the cash difference event to the correct employee.
See [POS audit operation events](../../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon/pos_audit_integration/pos_audit_integration_operation_events.md).

---

## 3. `close_session_from_ui` — clocked-in employee block

```python
def close_session_from_ui(self, payment_method_closing=None):
    if payment_method_closing is None:
        payment_method_closing = {}
    if self.config_id and self.config_id.lr_drawer_block_clocked_in:
        logged_ids = self.sudo().logged_employee_ids.ids
        attendances = self.env["hr.attendance"].sudo().search(
            [("employee_id", "in", logged_ids), ("check_out", "=", False)]
        )
        if attendances:
            names = ", ".join(attendances.employee_id.mapped("name")[:5])
            raise UserError(...)
    return super().close_session_from_ui(payment_method_closing)
```

**Behaviour**

1. `payment_method_closing` is normalised to `{}` so the guard runs before the core
   implementation ever sees a `None`.
2. The check is **opt-in per point of sale**: `pos.config.lr_drawer_block_clocked_in`
   defaults to `False`, so a stock installation keeps the standard "close with a warning"
   behaviour.
3. The candidate set is `session.logged_employee_ids` — the `pos_hr` employees that actually
   authenticated into *this* session, not every employee on shift in the company.
4. The attendance lookup is `sudo()` (it is an authority check, not a data read for the user),
   and it is unconditional on `check_out = False`: an employee who clocked in but never
   clocked out blocks the close.
5. The error message lists up to 5 employee names and points the operator to the two ways
   out: register the check-out, or turn the flag off in configuration.

**Related guard, elsewhere:** archiving an employee that has an open attendance or an open
session is *always* blocked (`lr_pos_employee_archive` in `hr_employee.py`). This session
guard is the symmetric runtime check at closing time.

```mermaid
sequenceDiagram
    participant C as POS client (ClosePosPopup)
    participant S as pos.session (this module)
    participant HR as hr.attendance
    participant UP as super chain (audit -> core)

    C->>S: close_session_from_ui(payment_method_closing)
    alt lr_drawer_block_clocked_in is False
        S->>UP: close_session_from_ui(...)
    else flag enabled
        S->>S: logged_employee_ids (sudo)
        S->>HR: search(employee in logged, check_out = False)
        alt any open attendance
            HR-->>S: attendances
            S-->>C: UserError "Hay empleados sin registrar salida ..."
        else none
            S->>UP: close_session_from_ui(...)
            UP-->>C: closing result
        end
    end
```

---

## 4. `get_closing_control_data` — blind cash close (R16)

```python
def get_closing_control_data(self):
    data = super().get_closing_control_data()
    actor = self._lr_closing_actor()
    if not actor:
        return data
    if actor._lr_has_capability("lr_blind_cash_close", config=self.config_id):
        return data
    cash = data.get("default_cash_details")
    if cash:
        cash.pop("amount", None)
        cash.pop("opening", None)
        cash.pop("payment_amount", None)
        cash["blind"] = True
    return data
```

**Why the stripping happens server-side.** The comment in the source is explicit: the expected
cash is omitted *on the server, not only in the UI* (`El dato se omite en servidor`). A cashier
without `lr_blind_cash_close` therefore never receives `amount`, `opening` or `payment_amount`
over RPC, so no client-side tampering can reveal them, and the popup cannot pre-fill the count.

The `blind: True` marker is the contract with the frontend: `ClosePosPopup` hides the
difference row until the cashier has typed a count (see
[employee POS frontend](../employee_pos_frontend.md), `pos_blind_close.js`).

### 4.1 `_lr_closing_actor()` — who is closing?

```mermaid
flowchart TD
    A["_lr_closing_actor()"] --> B{"context has current_cashier_id?"}
    B -- "no / not an int" --> E
    B -- "yes" --> C["hr.employee.browse(id).exists()"]
    C --> D{"employee in session.logged_employee_ids?"}
    D -- "yes" --> F["return that employee"]
    D -- "no" --> E["fallback: hr.employee._lr_actor_employee(config_id)"]
    E --> G["return resolved employee (may be empty)"]
```

Rationale from the source: the Odoo *user* is usually shared (several staff share a POS user,
and `res.users.employee_id` points to a manager), so the user is not proof of who closed the
drawer. The context key is only accepted when the employee **already authenticated into this
session**, which is exactly the anti-impersonation rule enforced by `_lr_actor_employee()` in
`hr_employee.py`.

If no actor can be resolved, `get_closing_control_data` returns the core payload unchanged
(permissive default for console / cron / non-`pos_hr` contexts), whereas the cash-movement
path below is fail-closed.

---

## 5. `try_cash_in_out` — PIN-authenticated cash movements

Decision §4.2.1 (option B): *the cashier moves cash with their PIN*. The core already validates
`res.users._has_cash_move_permission()` (extended in `res_users.py`); this override adds
employee-level authorisation **before** delegating to core.

```mermaid
flowchart TD
    A["try_cash_in_out(_type, amount, reason, partner_id)"] --> B["actor = hr.employee._lr_actor_employee(config_id)"]
    B --> C{"actor found?"}
    C -- no --> Z["super().try_cash_in_out(...)<br/>core groups rule applies"]
    C -- yes --> D{"actor in session.logged_employee_ids?"}
    D -- no --> E["AccessError<br/>'El empleado no esta logueado en esta sesion de caja.'"]
    D -- yes --> F{"actor._lr_has_capability('lr_can_cash_in_out')?"}
    F -- yes --> H
    F -- no --> G{"approver from PIN context<br/>_lr_approver_from_context"}
    G -- none --> G1["AccessError<br/>'Solo cajero o encargado puede mover efectivo.'"]
    G -- approver --> G2["_lr_log_approval('cash_override', ...)"]
    G2 --> H["drawer = lr.pos.cash.drawer._lr_active_for_session(session)"]
    H --> I{"drawer open AND actor != drawer.employee_id?"}
    I -- yes --> J["drawer._lr_check_owner_or_manager('lr_can_cash_in_out')"]
    I -- no --> K
    J --> K["super().try_cash_in_out(...)"]
```

**Layers of the decision**

| Layer | Check | Failure mode |
|---|---|---|
| Identity | actor resolved from the authenticated user (context only as a hint) | `AccessError` (fail-closed) |
| Session | actor must be in `session.logged_employee_ids` | `AccessError` |
| Capability | `lr_can_cash_in_out` effective (active + role ≠ `none` + flag) | `AccessError` |
| Approval | manager PIN + ≥3-char reason, logged as `cash_override` | `AccessError` |
| Ownership | if a drawer is open for *another* employee, that drawer's owner/manager rule applies | `AccessError` |
| Core | `_has_cash_move_permission()` (POS manager / invoicing groups) | core error |

Note the ordering subtlety: the capability branch **does not** short-circuit the drawer
ownership check. A cashier holding `lr_can_cash_in_out` still cannot move cash out of a
colleague's open drawer without owner/manager authority — see
[cash drawer controls](pos_employee_operations_cash_drawer.md) for
`_lr_check_owner_or_manager`, which itself accepts the drawer owner, a logged-in manager, the
manager console context, or a manager PIN.

### 5.1 Companion override in `res_users.py`

`ResUsers._has_cash_move_permission()` (in the same add-on) extends the core group check so a
cashier passes whenever they are logged into an open session of that config and either hold
`lr_can_cash_in_out` **or** a manager approved with a PIN in the same request context. Without
this companion, `try_cash_in_out` would still be rejected by core for non-manager users. See
[addon bootstrap and registration](../addon_bootstrap_and_registration.md) for that file's
scope.

---

## 6. Configuration reference

### 6.1 `pos.config` fields consumed here

| Field | Type | Default | Effect on this module |
|---|---|---|---|
| `lr_drawer_block_clocked_in` | Boolean | `False` | Enables the `close_session_from_ui` block for employees with open `hr.attendance`. Off = the checklist only warns. |

Related `pos.config` fields owned by the same add-on but used elsewhere:
`lr_cash_float_amount`, `lr_drawer_require_note`, `lr_drawer_deposit_required`,
`lr_require_open_drawer` (see [cash drawer controls](pos_employee_operations_cash_drawer.md) and
[order guards](pos_employee_operations_order_guards.md)).

### 6.2 `hr.employee` capabilities consumed here

| Capability | Role preset granting it | Effect |
|---|---|---|
| `lr_blind_cash_close` | `manager` only | Grants visibility of expected cash at close; **absence = blind close**. |
| `lr_can_cash_in_out` | `cashier`, `manager` | Authorises `try_cash_in_out`. |

Both capabilities are evaluated through `_lr_has_capability(capability, config=...)`, which
returns `False` when the employee is archived, has no effective role in that POS, or has the
boolean off — i.e. **removing the role or archiving the employee revokes the capability on the
server** even if the flag stays `True`. Presets are applied at install time by
`post_init_hook` and, after `-u`, by `scripts/backfill_employee_caps.py`.

### 6.3 Error messages (operator-facing)

| Trigger | Exception | Message (es-MX) |
|---|---|---|
| Closing with open attendance | `UserError` | `Hay empleados sin registrar salida: <nombres>. Registra su salida o apaga el bloqueo en configuracion.` |
| Cash movement by non-logged employee | `AccessError` | `El empleado no esta logueado en esta sesion de caja.` |
| Cash movement without capability/approval | `AccessError` | `Solo cajero o encargado puede mover efectivo.` |

---

## 7. Trust model

```mermaid
flowchart TD
    subgraph untrusted["Client-controlled (untrusted)"]
        CTX["JSON-RPC context:<br/>current_cashier_id<br/>lr_approver_pin<br/>lr_approval_reason"]
    end

    subgraph trusted["Server-only (trusted)"]
        SENT["_LR_SKIP_CAPACITY sentinel<br/>models/_security.py"]
        AUTH["env.user.employee_id"]
        LOGGED["session.logged_employee_ids"]
    end

    CTX --> V1["Only accepted if the employee<br/>is in logged_employee_ids"]
    V1 --> RES["Resolved actor"]
    AUTH --> RES
    LOGGED --> V1
    RES --> CAP["_lr_has_capability"]
    CAP --> DEC["allow / deny"]
    SENT --> SKIP["guard bypass, Python-only"]
```

* **`current_cashier_id`** is treated as a *hint*, never as proof of identity
  (`_lr_closing_actor`, `_lr_actor_employee`).
* **`lr_approver_pin` / `lr_approval_reason`** are validated server-side with a constant-time
  comparison against the manager's stored PIN, throttled after repeated failures, and the PIN is
  never written to the audit trail.
* **`lr_skip_capacity_check`** is *not* a trust boundary: the capacity guards for orders and
  lines compare against the server-only `_LR_SKIP_CAPACITY` object from
  `models/_security.py`, so a boolean sent from the client does not bypass them. Note that
  neither `close_session_from_ui` nor `try_cash_in_out` honours a skip flag at all — the
  operational recovery script `scripts/close_pos_session.py` therefore still runs through the
  clocked-in block (see
  [POS session recovery scripts](../../../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_pos_session_recovery.md)).

### 7.1 Downstream effects of a session close

Once this module lets a close through, other add-ons act on the outcome:

* **`la_recaida_audit`** — its `close_session_from_ui` wrapper computes
  `contado − esperado` and writes an immutable `lr.audit.event` of kind `drawer_difference`
  (origin `session_close`), attributed to the actor returned by `_lr_closing_actor()`. It is
  idempotent against POS retries. Blind closing without a second authoriser is precisely why
  this event exists.
* **`la_recaida_pos_admin`** — bank-deposit fields (`lr_deposit_amount`,
  `lr_deposit_registered`, `lr_day_complete`) become writable on the now-closed session; see
  [session deposit controls](../../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_backend_models/pos_admin_backend_models_session_deposit_controls.md).
* **`auditlog`** — rule-based field logging on `pos.session` is handled by the audit add-on
  ([auditlog add-on](../../../Audit_capture,_reporting,_and_compliance/auditlog_addon.md)).

---

## 8. Quick reference

| Symbol | Kind | Responsibility |
|---|---|---|
| `PosSession.close_session_from_ui` | override | Blocks close when logged-in employees still have open attendance (per-config opt-in). |
| `PosSession.get_closing_control_data` | override | Strips expected cash from the RPC payload unless the actor holds `lr_blind_cash_close`; sets `blind: True`. |
| `PosSession._lr_closing_actor` | helper (model) | Resolves the closing employee: PIN-authenticated cashier in *this* session, else `_lr_actor_employee`. Also reused by `la_recaida_audit`. |
| `PosSession.try_cash_in_out` | override | Enforces session login + `lr_can_cash_in_out` (or manager PIN override, audited) + drawer ownership before the core cash move. |

### Related pages

* Parent: [POS employee operations](../pos_employee_operations.md)
* Siblings: [cash drawer controls](pos_employee_operations_cash_drawer.md) ·
  [order and line guards](pos_employee_operations_order_guards.md)
* Add-on overview: [la_recaida_employees](../../la_recaida_employees_addon.md) ·
  capabilities & presets: [employee master data and scheduling](../employee_master_data_and_scheduling.md) ·
  blind-close UI: [employee POS frontend](../employee_pos_frontend.md) ·
  install hook & security: [addon bootstrap and registration](../addon_bootstrap_and_registration.md)
* Module root: [Workforce and inventory resource controls](../../../Workforce_and_inventory_resource_controls.md)
