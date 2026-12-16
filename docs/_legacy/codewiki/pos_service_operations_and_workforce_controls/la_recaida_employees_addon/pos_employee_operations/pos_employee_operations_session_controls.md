# POS Session Controls (`pos_employee_operations_session_controls`)

Server-side controls that govern the **cash session of the Point of Sale** in the
`la_recaida_employees` addon: the drawer/cash policy flags declared on `pos.config`,
the role-list integrity constraint, and the `pos.session` overrides that gate session
closing, blind cash counting (arqueo ciego) and manual cash movements.

Everything in this module is *authority logic executed on the server*. It never trusts
values the POS client puts in the JSON-RPC context unless the same employee is
verifiably logged into an open session (see [Trust boundary](#trust-boundary)).

---

## 1. Scope and components

| File | Model / symbol | Responsibility |
| --- | --- | --- |
| `extra-addons/la_recaida_employees/models/pos_config.py` | `PosConfig` | Declares the five drawer/cash policy flags and enforces that a single employee never appears in two POS role lists. |
| `extra-addons/la_recaida_employees/models/pos_session.py` | `PosSession` | Overrides `close_session_from_ui`, `get_closing_control_data` and `try_cash_in_out`; adds the helpers `_lr_closing_actor`. |
| `extra-addons/la_recaida_employees/hooks.py` | `post_init_hook` | Applies the role capability presets to already-assigned employees at install time (see [§6](#6-installation-and-upgrade-behaviour)). |
| `extra-addons/la_recaida_employees/__manifest__.py` | manifest | Declares the `depends` (`hr`, `hr_attendance`, `pos_hr`, `point_of_sale`, `la_recaida_branding`), the `post_init_hook` and the POS asset bundle (`pos_blind_close.js`, `pos_approval.js`, `pos_actor_patches.js`, `employee_screen.js`). |
| `extra-addons/la_recaida_employees/__init__.py`, `models/__init__.py` | package wiring | Import order: `models/__init__.py` loads `pos_config` and `pos_session` before `cash_drawer` and `res_users`, which is the order the runtime dependency chain expects. |

The capability *fields and guards* live elsewhere in the addon and are referenced,
not duplicated, here:

* capability definitions, effective-capability evaluation (`_lr_has_capability`),
  actor resolution (`_lr_actor_employee`), PIN approvals and approval logging →
  [employee capabilities and identity](../employee_master_and_access/employee_master_and_access_capabilities_and_identity.md)
* the per-employee cash drawer record → [cash drawer](pos_employee_operations_cash_drawer.md)
* order / order-line guards that consume the same flags →
  [order line guards](pos_employee_operations_order_line_guards.md)
* client-side pieces (PIN prompt, blind-close popup patch) →
  [employee POS frontend](../employee_pos_frontend.md)

---

## 2. Architecture

```mermaid
flowchart TB
    subgraph CFG["pos.config — session policy flags"]
        CFG_F["lr_cash_float_amount<br/>lr_drawer_require_note<br/>lr_drawer_deposit_required<br/>lr_drawer_block_clocked_in<br/>lr_require_open_drawer"]
        CFG_C["_lr_check_role_lists_disjoint<br/>(ROLE_FIELDS constraint)"]
    end

    subgraph SES["pos.session — server authority"]
        S1["close_session_from_ui"]
        S2["get_closing_control_data"]
        S3["_lr_closing_actor"]
        S4["try_cash_in_out"]
    end

    subgraph EMP["hr.employee (shared helpers)"]
        E1["_lr_has_capability"]
        E2["_lr_actor_employee"]
        E3["_lr_approver_from_context / _lr_approver_from_pin"]
        E4["_lr_log_approval"]
    end

    subgraph DRAWER["lr.pos.cash.drawer"]
        D1["_lr_active_for_session"]
        D2["_lr_check_owner_or_manager"]
    end

    subgraph USERS["res.users"]
        U1["_has_cash_move_permission"]
    end

    AT["hr.attendance<br/>(check_out = False)"]
    OP["lr.pos.operation<br/>(audit trail)"]
    JS["pos_blind_close.js<br/>ClosePosPopup / PosStore"]

    CFG_F --> S1
    CFG_F --> S2
    CFG_F --> D1
    S1 --> AT
    S2 --> S3
    S3 --> E1
    S3 --> E2
    S4 --> E2
    S4 --> E1
    S4 --> E3
    S4 --> E4
    S4 --> D1
    S4 --> D2
    E3 --> OP
    E4 --> OP
    U1 --> E2
    U1 --> E1
    JS --> S2
    S2 --> JS
```

---

## 3. Configuration surface (`pos.config`)

These flags live on `pos.config` and are read by the session, drawer and order guards.
Defaults are deliberately **permissive** so that installing the addon does not block
selling.

| Field | Type | Default | Effect |
| --- | --- | --- | --- |
| `lr_cash_float_amount` | Monetary | `0.0` | Suggested opening float when a drawer is opened without a previous counted amount (`LrPosCashDrawer.lr_open_drawer`). |
| `lr_drawer_require_note` | Boolean | `True` | A counted difference (over/short) forces a note of at least 3 characters on drawer close. |
| `lr_drawer_deposit_required` | Boolean | `True` | Marks the bank deposit as pending in the day checklist until it is registered (consumed by the admin addon, see [session deposit](../../../pos_administration_and_configuration/la_recaida_pos_admin_addon/pos_admin_core_models/pos_admin_core_models_session_deposit.md)). |
| `lr_drawer_block_clocked_in` | Boolean | `False` | When on, `close_session_from_ui` refuses to close while a logged employee still has an open attendance. When off, the checklist only warns. |
| `lr_require_open_drawer` | Boolean | `False` | When on, any cash payment requires an `open` drawer in the session (`PosOrder` guards). Off by default so cash collection is never blocked by mistake. |

### Role-list disjointness constraint

`ROLE_FIELDS` enumerates the four role lists inherited from `pos_hr`
(`supervised_employee_ids`, `restrictive_employee_ids`, `cashier_employee_ids`,
`manager_employee_ids`). `_lr_check_role_lists_disjoint` is a `@api.constrains` over
all four: an employee appearing in more than one list raises `ValidationError`
("Un empleado no puede estar en dos listas de rol del POS a la vez").

The single legitimate writer is the employee screen in this same addon
(`HrEmployee._lr_apply_pos_role`), which writes all four lists in one `write()` using
`Command.set` so the exclusivity is preserved by construction. The constraint is a
net for any *other* write path (console, settings, imports) — it turns a silent
role overlap into a hard error instead of letting precedence rules decide.

`_load_pos_data_fields` is overridden only to delegate to `super()`: `pos.config`
has no extra fields to ship to the POS; capabilities travel on `hr.employee`
(mirrored on `hr.employee.public` for POS users without HR access).

---

## 4. Session closing controls (`pos.session`)

### 4.1 Blocking on employees still clocked in

`close_session_from_ui` checks `config_id.lr_drawer_block_clocked_in`. If enabled it
takes `sudo().logged_employee_ids` of the session (identified explicitly through
`sudo()`, so the check works for POS cashiers without HR rights) and searches for any
`hr.attendance` with `check_out = False`. If found, a `UserError` lists up to five
employee names and points at the configuration flag. Otherwise the call falls through
to the core implementation.

```mermaid
flowchart TD
    A["close_session_from_ui(payment_method_closing)"] --> B{"config.lr_drawer_block_clocked_in ?"}
    B -- no --> Z["super().close_session_from_ui(...)"]
    B -- yes --> C["logged_employee_ids (sudo)"]
    C --> D["hr.attendance where employee in logged<br/>and check_out = False"]
    D --> E{"any attendance ?"}
    E -- yes --> F["UserError: empleados sin registrar salida"]
    E -- no --> Z
    F --> X["session stays open"]
```

### 4.2 Blind cash close (R16)

`get_closing_control_data()` is the RPC the POS calls to build the closing popup. The
override decides **on the server** whether the expected cash is revealed:

1. `_lr_closing_actor()` resolves the employee who is closing.
2. If that employee holds `lr_blind_cash_close` (effective capability, evaluated
   against `self.config_id`), the payload is returned untouched.
3. Otherwise the keys `amount`, `opening` and `payment_amount` are **removed** from
   `default_cash_details` and `blind = True` is injected.

Removing the keys server-side (rather than hiding them in the UI) is the security
property: with no expected figure in the payload, an RPC client cannot display it
either, and the popup cannot pre-fill the count. The `blind` marker tells the
frontend to keep the difference rows hidden until the cashier types a count — see
`pos_blind_close.js`, which patches `PosStore.getClosePosInfo` to send
`current_cashier_id` and patches `ClosePosPopup` (`isBlindCashClose`,
`cashCountEntered`, `showDifference`, `getInitialState`).

```mermaid
sequenceDiagram
    participant UI as PosStore / ClosePosPopup
    participant S as pos.session
    participant E as hr.employee

    UI->>S: get_closing_control_data() [context current_cashier_id]
    S->>S: _lr_closing_actor()
    Note over S: accept current_cashier_id only if that<br/>employee is in logged_employee_ids
    S->>E: _lr_has_capability("lr_blind_cash_close", config)
    E-->>S: True or False
    alt capability granted
        S-->>UI: default_cash_details unchanged
    else blind or no actor
        S-->>UI: default_cash_details without amount/opening/payment_amount, blind=True
        UI->>UI: count starts empty, difference hidden until typed
    end
```

### 4.3 Choosing the closing actor

`_lr_closing_actor()` prefers the **cashier who authenticated with a PIN in this
session**, not the Odoo user: the Odoo login is commonly shared (and
`res.users.employee_id` points to a supervisor), so the user-linked employee proves
nothing about who closed the drawer.

* `current_cashier_id` is read from the context and coerced with `int()` inside a
  `try/except (TypeError, ValueError)`.
* It is accepted **only** if the employee exists *and* is a member of
  `self.logged_employee_ids` of this session.
* Otherwise it falls back to `hr.employee._lr_actor_employee(self.config_id)`.

This is the same anti-spoofing rule used by `_lr_actor_employee`: the context is a
hint, never proof of identity.

### 4.4 Manual cash movements (`try_cash_in_out`)

Decision §4.2.1 option B: a cashier moves cash with their own PIN, an approver can
authorise it remotely. The core already validates
`res.users._has_cash_move_permission()`, which this addon extends to any employee who
is logged in an open session **and** keeps the `lr_can_cash_in_out` capability.

The session override adds a second layer:

```mermaid
flowchart TD
    A["try_cash_in_out(_type, amount, reason, partner_id)"] --> B["actor = _lr_actor_employee(config)"]
    B --> C{"actor found ?"}
    C -- no --> Z["super().try_cash_in_out(...)"]
    C -- yes --> D{"actor in logged_employee_ids<br/>of this session ?"}
    D -- no --> E["AccessError: empleado no logueado en esta sesion"]
    D -- yes --> F{"actor has lr_can_cash_in_out ?"}
    F -- yes --> H
    F -- no --> G["_lr_approver_from_context('lr_can_cash_in_out', config)"]
    G --> G1{"approver ?"}
    G1 -- no --> G2["AccessError: solo cajero o encargado<br/>puede mover efectivo"]
    G1 -- yes --> G3["_lr_log_approval('cash_override', ...)<br/>payload: _type + amount"]
    G3 --> H
    H["drawer = _lr_active_for_session(self)"]
    H --> I{"drawer open and actor != drawer.employee_id ?"}
    I -- yes --> J["drawer._lr_check_owner_or_manager<br/>('lr_can_cash_in_out')"]
    I -- no --> Z
    J --> Z
```

Points worth noting when maintaining this code:

* The capability check uses the **effective** capability, i.e. employee active *and*
  a role other than `none` in that POS; removing the role revokes the ability even
  if the boolean stays `True`.
* `_lr_approver_from_context` returns an approver only with a manager PIN **and** a
  reason of at least 3 characters; the PIN is throttled in
  `ir.config_parameter` (`_lr_pin_throttle`) and compared with `consteq`.
* The drawer-ownership check is skipped when there is no active drawer or the drawer
  is not `open` (for example `paused`, awaiting a count).
* The override always ends in `super().try_cash_in_out(...)`, so core balance logic
  and the statement lines are unaffected.

---

## 5. Trust boundary

| Input | Trusted? | Why |
| --- | --- | --- |
| `context["current_cashier_id"]` | **No** — hint only | Accepted only for an employee already in `session.logged_employee_ids` (session actor) or, in `_lr_actor_employee`, when the authenticated user is a POS manager or the employee's own `user_id`. |
| `context["lr_approval_reason"]` / `["lr_approver_pin"]` | **No** — verified | The PIN is matched server-side against active `manager_employee_ids` with the capability; brute force throttled. |
| `context["lr_skip_capacity_check"]` | **No** | The sentinel is a Python object (`models/_security.py::_LR_SKIP_CAPACITY`), not a boolean; a JSON-RPC payload cannot forge identity comparison. |
| `config.lr_*` flags | **Yes** | Read from the database record, written only by managers. |
| `logged_employee_ids` | **Yes** | Maintained by `pos_hr` when an employee authenticates with a PIN in that session. |

Session-closing rules therefore cannot be bypassed from the client; the worst case is
a denied RPC.

---

## 6. Installation and upgrade behaviour

`post_init_hook(env)` calls `hr.employee._lr_backfill_role_presets(dry_run=False)`,
which walks every `pos.config` with `module_pos_hr = True` and writes the role preset
to each employee that has an effective role. It is idempotent (only differing keys are
written), returns a per-employee detail list, and never aborts installation: any
exception is logged with `_logger.exception` and a pointer to the script.

**Important for upgrades:** Odoo 20 only invokes `post_init_hook` when
`update_operation == 'install'` (`odoo/modules/loading.py`). A plain `-u` does *not*
run it, so after an upgrade the presets must be backfilled with
`scripts/backfill_employee_caps.py` — otherwise employees keep the boolean defaults.
See [operational scripts: Recaida bootstrap and backfill](../../../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_recaida_bootstrap_and_backfill.md).

```mermaid
flowchart LR
    I["module install"] --> H["post_init_hook(env)"]
    H --> B["HrEmployee._lr_backfill_role_presets(dry_run=False)"]
    B --> C["pos.config where module_pos_hr = True"]
    C --> R["_lr_role_map → _lr_role_preset"]
    R --> W{"preset differs ?"}
    W -- yes --> WR["employee.sudo().write(changed)"]
    W -- no --> SKIP["no write (idempotent)"]
    H -.->|exception| LOG["_logger.exception + run backfill script"]
    U["module upgrade (-u)"] -.->|hook not called| S["scripts/backfill_employee_caps.py"]
```

---

## 7. Error reference

| Situation | Exception | Message (Spanish, user facing) |
| --- | --- | --- |
| Employee in two POS role lists | `ValidationError` | "Un empleado no puede estar en dos listas de rol del POS a la vez…" |
| Closing with clocked-in employees, flag on | `UserError` | "Hay empleados sin registrar salida: …" |
| Cash movement by an employee not logged in this session | `AccessError` | "El empleado no esta logueado en esta sesion de caja." |
| Cash movement without capability and without approver | `AccessError` | "Solo cajero o encargado puede mover efectivo." |
| Drawer operated by someone who is neither owner nor manager | `AccessError` | "Solo el dueno de la gaveta o un encargado puede operar esta gaveta." |
| Too many failed approval PINs | `AccessError` | "Demasiados intentos de PIN. Espera unos minutos antes de reintentar." |

---

## 8. Related modules

* Parent module: [POS employee operations](../pos_employee_operations.md) ·
  addon page: [la_recaida_employees](../../la_recaida_employees_addon.md) ·
  domain page: [pos service operations and workforce controls](../../../pos_service_operations_and_workforce_controls.md)
* Cash drawer lifecycle that consumes these flags →
  [cash drawer](pos_employee_operations_cash_drawer.md)
* `lr_require_open_drawer` enforcement on orders →
  [order line guards](pos_employee_operations_order_line_guards.md)
* Shared capability helpers, PIN approvals, audit trail →
  [employee capabilities and identity](../employee_master_and_access/employee_master_and_access_capabilities_and_identity.md)
* Frontend patches for the blind close popup and PIN prompt →
  [employee POS frontend](../employee_pos_frontend.md)
* Bank-deposit closure checklist (`lr_drawer_deposit_required`) →
  [session deposit](../../../pos_administration_and_configuration/la_recaida_pos_admin_addon/pos_admin_core_models/pos_admin_core_models_session_deposit.md)
* Split-check / table operations that run inside the same session →
  [split check](../../la_recaida_pos_ops_addon/la_recaida_pos_ops_split_check.md)
* QA scenarios for "personal" and "writes" →
  [qa and audit](../../../audit_compliance_and_quality_assurance/qa_and_audit.md)
