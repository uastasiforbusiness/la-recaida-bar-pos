# Capabilities and Identity (`employee_master_and_access_capabilities_and_identity`)

This sub-module is the **authorization core** of the `la_recaida_employees` add-on. It answers two
questions that every other POS guard depends on:

1. **Identity** — which `hr.employee` is acting on the current RPC (the *actor*), given that the
   Odoo user account in a bar POS is usually shared by several people.
2. **Capability** — what that actor is allowed to do right now, derived from the pair
   `(POS role, boolean capability flags)` and always re-validated on the server.

Everything else in the add-on (cash drawers, session closing, employee screen, attendance) *consumes*
this layer; it does not reimplement it.

```mermaid
flowchart LR
    subgraph capid["Capabilities and identity (this module)"]
        SEC["_security.py: _LR_SKIP_CAPACITY sentinel"]
        EMP["hr.employee: HrEmployee"]
        PUB["hr.employee.public: HrEmployeePublic"]
        USR["res.users: ResUsers"]
    end
    EMP -->|"actor + capability API"| OPS["pos.order / pos.order.line guards"]
    EMP -->|"actor + capability API"| SES["pos.session / cash drawer"]
    USR -->|"cash move permission"| SES
    PUB -->|"read mirror for POS asset load"| CLI["POS client (hr.employee data)"]
    EMP -->|"directory / save / archive RPC"| SCR["Employee screen"]
    SEC -->|"bypass token in context"| OPS
```

---

## 1. Component map

| File | Component | Responsibility |
|---|---|---|
| `models/_security.py` | `_LR_SKIP_CAPACITY` | Server-only sentinel object used to mark internal, already-authorized operations so guards skip re-checking. |
| `models/hr_employee.py` | `HrEmployee` | Actor resolution, capability matrix, role presets, POS employee CRUD RPCs, PIN approval + throttling, revocation on archive. |
| `models/hr_employee_public.py` | `HrEmployeePublic` | Mirrors the capability booleans onto the POS-facing `hr.employee.public` model so the POS asset load does not fail with `AccessError`. |
| `models/res_users.py` | `ResUsers` | Extends the native cash-move permission so a cashier with `lr_can_cash_in_out` (or a manager approving with PIN) can move cash. |

Module manifest: [`extra-addons/la_recaida_employees/__manifest__.py`](../../../../extra-addons/la_recaida_employees/__manifest__.py)
(version `20.0.3.11.0`, depends on `hr`, `hr_attendance`, `pos_hr`, `point_of_sale`,
`la_recaida_branding`; `post_init_hook` = `hooks.post_init_hook`).

Departments that live *outside* this page are documented separately:

* Weekly hours, overtime thresholds, shift assignment and company-level overtime settings →
  [employee_master_and_access_workforce_calendar.md](employee_master_and_access_workforce_calendar.md).
* Order/line guards, drawer enforcement, session-closing rules →
  [pos_employee_operations.md](../pos_employee_operations.md).
* PIN dialog (`lrAskApproval`), cashier-id patch and blind-close UI →
  [employee_pos_frontend.md](../employee_pos_frontend.md).

---

## 2. Security groups and the manager authority

The access gates in `HrEmployee` (`_lr_check_manager`, `_lr_check_viewer`) never test groups
directly; they delegate to the **single manager authority** defined in `la_recaida_branding`
(`res.users.lr_is_pos_manager`), which is true for `point_of_sale.group_pos_manager` **or**
`base.group_system` (break-glass). See
[la_recaida_branding_addon_catalog_backoffice.md](../../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_catalog_backoffice.md).

Group wiring (`extra-addons/la_recaida_employees/security/la_recaida_employees_security.xml`):

```mermaid
flowchart TB
    GPS["point_of_sale.group_pos_manager"] --> GEM["la_recaida_employees.group_employee_manager"]
    GEM --> GEV["la_recaida_employees.group_employee_viewer"]
    GPU["point_of_sale.group_pos_user"] --> GEV
    GEV -->|"implies"| POSU["point_of_sale.group_pos_user"]
```

| Gate | Allows | Raised by |
|---|---|---|
| `_lr_check_manager()` | `lr_is_pos_manager()` only | `lr_pos_employee_save`, `lr_pos_employee_archive`, archived directory listing |
| `_lr_check_viewer()` | manager, `group_employee_viewer`, `base.group_system` | `lr_pos_employee_directory`, `lr_pos_employee_attendance` |

`_lr_pos_config(config_id)` validates the POS: it must exist, belong to a company the current user is
allowed to see (`config.company_id in env.companies`), otherwise `AccessError`.

---

## 3. The identity (actor) model

### 3.1 `_lr_actor_employee(config=None)`

Because the Odoo user is shared, `env.user.employee_id` is only a *first guess*. The resolution
order is deliberately fail-closed:

```mermaid
flowchart TD
    A["request arrives"] --> B{"env.user.employee_id set?"}
    B -->|"yes"| R1["return that employee"]
    B -->|"no"| C{"context has current_cashier_id?"}
    C -->|"no"| EMPTY["return empty recordset"]
    C -->|"yes"| D{"employee exists and user is lr_is_pos_manager?"}
    D -->|"yes"| R1
    D -->|"no"| E{"employee has its own user_id?"}
    E -->|"yes"| F{"user_id.id == env.uid?"}
    F -->|"yes"| R1
    F -->|"no"| EMPTY
    E -->|"no"| G{"employee logged in an OPEN pos.session (optionally of config)?"}
    G -->|"yes"| R1
    G -->|"no"| EMPTY
```

Key consequences:

* **`current_cashier_id` is a hint, never proof.** A client can forge it in the JSON-RPC context, so
  a non-manager can only impersonate an employee who is actually authenticated in an open session
  (`pos.session.logged_employee_ids`), and never another user's employee record.
* Managers may resolve *any* employee, which is what makes the "Manager console" operations
  (attendance on behalf of others, edits) work.
* `config` narrows the session lookup to that specific POS, which is how per-branch authority is
  enforced.

### 3.2 `_lr_actor_open_session(actor, config=None)`

Companion check used by authorization paths (e.g. `res.users._has_cash_move_permission`): returns
the open session in which the actor is logged in, searched with `sudo()` because it is an
*authority* check rather than a data read. Empty recordset means "not authenticated anywhere".

### 3.3 `_LR_SKIP_CAPACITY` — the server-only bypass token

`models/_security.py` holds a single module-level `object()`. Guards compare with `is`:

```python
if self.env.context.get("lr_skip_capacity_check") is _LR_SKIP_CAPACITY:
    return
```

The intent is explicit in the file docstring: **the client controls the RPC context, so a boolean
flag would not be a trust boundary**. A JSON payload can set `lr_skip_capacity_check = true`, but it
can never be identical to a Python object that only exists in the worker process. Internal,
already-authorized writes (for example a manager-driven operation in `la_recaida_pos_ops`) pass this
sentinel explicitly to avoid double authorization.

---

## 4. Capability model

### 4.1 Capability fields (`CAPABILITY_FIELDS`)

Declared on `hr.employee` with `groups="hr.group_hr_user,point_of_sale.group_pos_user"` so the POS
data load can read them without `AccessError`:

| Field | Meaning | Primary consumer |
|---|---|---|
| `lr_can_take_orders` | Create POS orders and edit their lines (B3) | `pos.order.create`, `pos.order.line` guards |
| `lr_can_pay` | Charge orders | `pos.order._lr_check_pay_capability`, branding payment guard |
| `lr_can_discount` + `lr_discount_limit_pct` | Manual discount and its cap (`0` = no cap) | `pos.order.line._lr_check_line_vals` (R11) |
| `lr_can_change_price` | Manual `price_unit` (`price_type == "manual"`) | line guard (B5) |
| `lr_can_refund` | Negative-quantity lines | line guard |
| `lr_can_cash_in_out` | Cash in/out and drawer operations | `pos.session.try_cash_in_out`, `res.users._has_cash_move_permission` |
| `lr_can_close_session` | Open/close **own** cash drawer | `lr.pos.cash.drawer` |
| `lr_blind_cash_close` | See the expected cash when closing (otherwise blind count) | `pos.session.get_closing_control_data` (R16) |
| `lr_can_delete_line` | **Deprecated since R12** (kept for data compatibility, hidden in views) | none |
| `lr_can_delete_unsent_line` | Delete a line before it was sent to station | `pos.order.line.unlink` |
| `lr_can_delete_sent_line` | Delete a line already sent to station (governed by `la_recaida_pos_ops`, which owns `kds_sent_at`) | [la_recaida_pos_ops_operation_audit.md](../../la_recaida_pos_ops_addon/la_recaida_pos_ops_operation_audit.md) |
| `lr_can_delete_order` | Cancel or delete an order | `pos.order._lr_check_cancel_actor`, `unlink` |

Extra non-boolean fields in the same family: `lr_discount_limit_pct` (Float) and the deprecated
`lr_can_delete_line`.

### 4.2 Role precedence (`_lr_role_for`)

An employee's *effective role* in a POS is derived, never stored:

```mermaid
flowchart LR
    A["employee in config"] --> B{"user has point_of_sale.group_pos_manager?"}
    B -->|"yes"| M1["manager (locked)"]
    B -->|"no"| C{"in supervised_employee_ids?"}
    C -->|"yes"| SUP["supervised"]
    C -->|"no"| D{"in cashier_employee_ids?"}
    D -->|"yes"| CAJ["cashier"]
    D -->|"no"| E{"in restrictive_employee_ids?"}
    E -->|"yes"| RES["restrictive"]
    E -->|"no"| F{"in manager_employee_ids?"}
    F -->|"yes"| M2["manager"]
    F -->|"no"| N["none"]
```

`ROLE_FIELDS` maps role keys to the `pos.config` many2many lists
(`supervised_employee_ids`, `restrictive_employee_ids`, `cashier_employee_ids`,
`manager_employee_ids`). The precedence mirrors core `pos_hr` so the two never disagree; the
disjoint constraint `PosConfig._lr_check_role_lists_disjoint` keeps well-formed data from relying on
the ordering.

`_lr_role_map(config, employees)` computes the map in bulk and returns
`{employee_id: role}` with names from `{"manager", "supervised", "cashier", "restrictive", "none"}`.

### 4.3 Role presets (`_lr_role_preset`, `_lr_apply_role_preset`)

`_lr_role_preset(role)` returns the capability defaults for a role (the "§3.1 matrix"):

| Capability | supervised | restrictive | cashier | manager | none |
|---|:--:|:--:|:--:|:--:|:--:|
| `lr_can_take_orders` | ✅ | ✅ | ✅ | ✅ | ❌ |
| `lr_can_pay` | ❌ | ✅ | ✅ | ✅ | ❌ |
| `lr_can_discount` | ❌ | ❌ | ✅ | ✅ | ❌ |
| `lr_discount_limit_pct` | 0 | 0 | **5.0** | 0 (no cap) | 0 |
| `lr_can_change_price` | ❌ | ❌ | ❌ | ✅ | ❌ |
| `lr_can_refund` | ❌ | ❌ | ❌ | ✅ | ❌ |
| `lr_can_cash_in_out` | ❌ | ❌ | ✅ | ✅ | ❌ |
| `lr_can_close_session` | ❌ | ❌ | ✅ | ✅ | ❌ |
| `lr_blind_cash_close` | ❌ | ❌ | ❌ | ✅ | ❌ |
| `lr_can_delete_line` (obsolete) | ❌ | ❌ | ❌ | ✅ | ❌ |
| `lr_can_delete_unsent_line` | ✅ | ✅ | ✅ | ✅ | ❌ |
| `lr_can_delete_sent_line` | ❌ | ❌ | ❌ | ✅ | ❌ |
| `lr_can_delete_order` | ❌ | ❌ | ❌ | ✅ | ❌ |

**"Sin rol" also applies a preset** (all `False`, limit `0`): invariant **B4** — removing the role
must not leave residual capabilities armed on the server.

`_lr_apply_pos_role(config, employee, role)`:

1. Rejects archived employees (`UserError`).
2. Rejects a non-`manager` role for an employee whose user holds `group_pos_manager` (locked role).
3. Rewrites all four `pos.config` role lists in `sudo()` so the employee appears in exactly one.
4. Applies the preset with `_lr_apply_role_preset`.

Overrides go through `_lr_apply_capability_overrides(employee, caps)`, which whitelists the
capability keys, coerces booleans, and clamps a negative `lr_discount_limit_pct` to `0`. Only a
manager (already validated by `lr_pos_employee_save`) reaches this method.

### 4.4 Effective capability — `_lr_has_capability(capability, config=None)`

```mermaid
flowchart TD
    A["_lr_has_capability on employee"] --> B{"employee active?"}
    B -->|"no"| F["False"]
    B -->|"yes"| C{"config given?"}
    C -->|"yes"| D
    C -->|"no"| E["find first module_pos_hr config listing this employee, else first module_pos_hr config"]
    E --> D{"effective role in config != none?"}
    D -->|"no"| F
    D -->|"yes"| G{"flag value"}
    G --> H["True / False"]
```

The three conjuncts are the contract: **active employee ∩ non-`none` role in that POS ∩ boolean
flag**. Archiving an employee or dropping their role revokes *everything* on the server, even if a
stale boolean stayed `True` in the database.

When `config` is omitted the lookup intentionally starts from the role lists rather than from an
arbitrary config — the first `pos.config` in the database may belong to another branch and would
wrongly yield `none`.

### 4.5 Revocation on archive (B4)

`HrEmployee.write` intercepts `active=False` and calls `_lr_revoke_pos_access()`:

* removes the employees from all four role lists of every `module_pos_hr` config where they appear;
* writes the all-`False` preset (plus `lr_discount_limit_pct = 0.0`).

Because the hook lives in `write`, **any** archiving path is covered: the POS RPC
`lr_pos_employee_archive`, the HR back-office, an import, or the console.

`lr_pos_employee_archive` adds pre-conditions before archiving: the employee must have no open
attendance (`check_out = False`) and no open POS session in which they are logged in.

### 4.6 Backfill of presets

`_lr_backfill_role_presets(dry_run=False)` walks every `pos.config` with `module_pos_hr`, recomputes
the role map, and writes the preset only for employees whose effective role is not `none`. It returns
a per-employee detail list (`config_id`, `employee_id`, `role`, sorted changed fields) which makes
dry-runs and audits possible. It is idempotent.

Called from `hooks.post_init_hook` at **install** time only (an Odoo `-u` upgrade does not run
`post_init_hook`); after an upgrade the equivalent
[`scripts/backfill_employee_caps.py`](../../../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_recaida_bootstrap_and_backfill.md)
must be executed. The hook never breaks the install: failures are logged and skipped.

---

## 5. Master-data administration from the POS

The employee screen talks to four `@api.model` RPCs on `hr.employee`.

### 5.1 `lr_pos_employee_directory(config_id, archived=False)`

* Gate: `_lr_check_viewer()`; archived listing additionally requires manager rights.
* Loads up to 300 employees of the config's company (`company_id in (config.company_id, False)`),
  then enriches each row with: role, role preset, capabilities, attendance state (today's hours +
  check-in), today's sales and tips for that POS, weekly hours summary, and image.
* Helpers used: `_lr_attendance_data` (today's `hr.attendance` segments clipped to the local day
  bounds from `lr_day_bounds`), `_lr_sales_data` (`pos.order._read_group` over `paid`/`done` for
  `amount_total` and `tip_amount`), `_lr_image_payload` (sniffs PNG/JPEG/WEBP/SVG magic bytes and
  returns a `data:` URI, capped by `MAX_IMAGE_BYTES = 2 MB` on write).
* Returns `{employees, options (jobs + departments of the company), can_edit, tips_today_total,
  currency, company, archived}`.

**PII rules (L3)** — the payload is filtered per requester:

| Field | Manager | Own employee | Other employees |
|---|:--:|:--:|:--:|
| `phone`, `email` | full | full | empty |
| `barcode` (a POS login credential) | full | empty | empty |
| `capabilities` | stored values | stored values | role preset only |
| `emergency_contact_name` / `_phone` | full | empty | empty |

### 5.2 `lr_pos_employee_save(config_id, employee_id, vals, archived=False)`

```mermaid
sequenceDiagram
    participant UI as Employee screen
    participant E as hr.employee (HrEmployee)
    participant C as pos.config
    participant A as hr.attendance / pos.session
    UI->>E: lr_pos_employee_save(config_id, employee_id, vals)
    E->>E: _lr_check_manager()
    E->>C: _lr_pos_config(config_id) company check
    E->>E: validate role in (none, supervised, restrictive, cashier, manager)
    E->>E: _lr_clean_employee_vals(vals, employee)
    E->>E: write or create employee (sudo)
    E->>C: _lr_apply_pos_role -> role lists + preset
    E->>E: _lr_apply_capability_overrides(vals.capabilities)
    E-->>UI: lr_pos_employee_directory(...)
```

Validation performed by `_lr_clean_employee_vals`:

| Rule | Failure |
|---|---|
| `name` required (trimmed) | `ValidationError` |
| `job_id` / `department_id` must exist and belong to the config's company (or be unset) | `ValidationError` |
| `pin` matches `\d{4,6}` and is unique among **active** employees of the company | `ValidationError` |
| `barcode` unique across employees when non-empty | `ValidationError` |
| `image_1920` must be valid base64 and ≤ 2 MB | `ValidationError` |
| free-text fields (`work_phone`, `work_email`, emergency contacts) are stripped | — |

When `employee_id` is given, the record must exist and belong to the config's company (`UserError`
otherwise). When it is absent, a new employee is created in the config's company.

### 5.3 `lr_pos_employee_archive(config_id, employee_id, archive=True, archived=False)`

Manager-only. Refuses to archive while an attendance is open or the employee is logged in on an open
session. Archiving removes the roles in this config and then writes `active=False`, which triggers
the global revocation described in §4.5. Unarchiving simply writes `active=True` (capabilities are
**not** restored automatically — the role must be reassigned).

### 5.4 `lr_pos_employee_attendance(config_id, employee_id, action, archived=False)`

Viewer gate plus a stricter rule: a non-manager may only clock in/out an employee who is logged in on
the open session of that POS. `check_in` creates an attendance if none is open, `check_out` closes
the newest open one.

---

## 6. PIN-based approval (R15)

Sensitive operations can be authorized by a manager typing their PIN **on the cashier's screen**,
without opening a manager session. The client collects `{reason, pin}` (`lrAskApproval`,
see [employee_pos_frontend.md](../employee_pos_frontend.md)) and sends them in the RPC context keys
`lr_approval_reason` and `lr_approver_pin`.

```mermaid
sequenceDiagram
    participant UI as POS client
    participant E as hr.employee
    participant P as ir.config_parameter
    participant L as lr.pos.operation
    UI->>E: RPC with lr_approver_pin + lr_approval_reason
    E->>E: _lr_approver_from_context(capability, config)
    E->>E: reason length >= 3?
    E->>P: _lr_pin_throttle(config) - raise if locked
    E->>E: for each active manager_employee_ids with the capability
    E->>E: consteq(pin, stored pin)
    E->>P: reset on success, failed=True on miss
    E-->>UI: approver or empty
    E->>L: _lr_log_approval(...) without the PIN
```

Details:

* **`_lr_approver_from_pin(pin, capability, config)`**: iterates `config.manager_employee_ids`
  filtered to active, keeps only managers that hold the requested capability effectively in that
  config, and compares with `odoo.tools.consteq`. Comparing plaintext with `consteq` is mandatory
  (a SHA-1 digest of the PIN is explicitly *not* a valid credential).
* **Throttling** (`_lr_pin_throttle`) needs no schema change: state is a JSON blob in
  `ir.config_parameter` under
  `la_recaida_employees.approval_failures.{config_id}.{e<employee_id>|u<user_id>}`. Five failures
  inside a 10-minute window lock the key for 5 minutes, during which every attempt raises
  `AccessError`. A successful approval resets the counter.
* **Reason** is mandatory and trimmed to at least 3 characters; the caller decides what to do when no
  approver is returned (each guard raises its own `AccessError`).
* **Audit trail** (`_lr_log_approval`) is a no-op when the requester is the approver or when either
  is missing. It writes an `lr.pos.operation` record when the model is installed (the normal POS
  case) and otherwise falls back to the chatter of the order/session. **The PIN is never logged.**
  See
  [la_recaida_pos_ops_operation_audit.md](../../la_recaida_pos_ops_addon/la_recaida_pos_ops_operation_audit.md)
  and
  [pos_audit_operational_capture_operation_bridge.md](../../../audit_compliance_and_quality_assurance/la_recaida_audit_addon/pos_audit_operational_capture/pos_audit_operational_capture_operation_bridge.md).

`_lr_sensitive_check(capability, employee=None)` is the generic fail-closed helper: no valid actor → `AccessError`
("log in with your PIN"), no capability → `AccessError` ("ask a manager").

---

## 7. `res.users` cash-move permission (B2)

`ResUsers._has_cash_move_permission()` first honours core rules (POS manager or invoicing groups).
If core denies, the override:

1. resolves the actor via `_lr_actor_employee()`;
2. requires an open session where the actor is logged in (`_lr_actor_open_session`);
3. accepts if the actor still holds `lr_can_cash_in_out` **in that session's config**;
4. otherwise accepts if `_lr_approver_from_context("lr_can_cash_in_out", session.config_id)`
   returns a manager, i.e. a PIN approval collected from the cashier's screen.

Step 4 is what lets a manager authorize a cash movement without opening their own session. The
combined rule is re-checked in `pos.session.try_cash_in_out`
(see [pos_employee_operations.md](../pos_employee_operations.md)), which also enforces that the actor
belongs to `logged_employee_ids`.

---

## 8. `hr.employee.public` mirroring (L1)

In Odoo 20 a POS user without HR rights reads employees through `hr.employee.public`. Without
mirrors, the POS asset load raises `AccessError` on the whole model and **the POS does not open**.

`HrEmployeePublic` therefore redeclares every capability as
`fields.Boolean/Float(related="employee_id.lr_...", compute_sudo=True)`:

* `compute_sudo=True` is required because `pos_user` has no access to `hr.employee`; the exposed
  fields are capability booleans only (no financial PII, no secrets), so the elevation leaks nothing
  sensitive.
* Writes stay restricted by the source model's
  `groups="hr.group_hr_user,point_of_sale.group_pos_user"`.

The HR-only fields on `hr.employee` (`lr_emergency_contact_name/_phone`, `lr_weekly_ordinary_hours`,
`lr_overtime_double_limit`, `lr_overtime_triple_limit`) deliberately carry `hr.group_hr_user` and are
**not** mirrored, so the public fallback never tries to prefetch them.

---

## 9. Loading capabilities to the POS client

`HrEmployee._load_pos_data_fields(config)` extends the core field list with the twelve non-obsolete
capability fields (`lr_can_pay`, `lr_can_discount`, `lr_discount_limit_pct`, `lr_can_change_price`,
`lr_can_refund`, `lr_can_cash_in_out`, `lr_can_close_session`, `lr_blind_cash_close`,
`lr_can_delete_unsent_line`, `lr_can_delete_sent_line`, `lr_can_delete_order`,
`lr_can_take_orders`). `PosConfig._load_pos_data_fields` is left untouched: the flags travel on
`hr.employee`, not on the config.

```mermaid
flowchart LR
    CFG["pos.config (module_pos_hr, role lists)"] --> MAP["_lr_role_map"]
    EMP["hr.employee (capability flags)"] --> MAP
    MAP --> EFF["effective role per employee"]
    EFF --> POSD["_load_pos_data_fields -> POS assets"]
    PUB["hr.employee.public mirrors (compute_sudo)"] --> POSD
    POSD --> UI["POS UI badges and dialogs"]
    GRD["server guards (_lr_has_capability)"] -->|"re-validated on every write"| SERVER["pos.order / line / session / drawer"]
```

Client-side flags are a **convenience** for the UI. Every mutation is re-checked on the server, so a
tampered client cannot gain a capability.

---

## 10. Fail-closed behaviour summary

| Situation | Result |
|---|---|
| No resolvable actor | Guards that govern payments/discounts treat the employee as role `none`; `_lr_sensitive_check` raises `AccessError` |
| Employee archived | `_lr_has_capability` returns `False` everywhere, regardless of stored flags |
| Employee removed from a POS role list | effective role `none` → all capabilities denied |
| Client forges `current_cashier_id` | rejected unless the employee is logged in on an open session (or the caller is a POS manager) |
| Client sends `lr_skip_capacity_check: true` | ignored — identity comparison against `_LR_SKIP_CAPACITY` fails |
| More than 5 wrong PINs in 10 minutes | `AccessError` for 5 minutes on that config+actor scope |
| PIN without a reason of ≥ 3 characters | `_lr_approver_from_context` returns empty → guard denies |
| POS user without HR rights | `hr.employee.public` mirrors avoid the `AccessError`, POS still opens |

---

## 11. Operational notes

* **Backfill after upgrade**: run
  [`scripts/backfill_employee_caps.py`](../../../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_recaida_bootstrap_and_backfill.md);
  `post_init_hook` only fires on install.
* **`lr_can_delete_line`** remains in the schema for data compatibility but is hidden in the views
  and is not part of `CAPABILITY_FIELDS`; use `lr_can_delete_unsent_line` /
  `lr_can_delete_sent_line`.
* **Role locking**: an employee whose Odoo user holds `point_of_sale.group_pos_manager` is always
  `manager` in every POS (`role_locked: true` in the directory payload) and cannot be given another
  role.
* **PIN scope**: PIN uniqueness is enforced per company among *active* employees, so reusing a
  former employee's PIN requires archiving them first.
* **QA coverage**: the employee screen scenarios are exercised by
  `npm run test:personal` (`qa/package.json`, `specs/personal.spec.mjs`) — see
  [qa_and_audit.md](../../../audit_compliance_and_quality_assurance/qa_and_audit.md).
* **Audit logging of changes** to `hr.employee` capability fields is provided by the `auditlog`
  rules owned by the audit add-ons —
  see [auditlog_addon_rule_engine.md](../../../audit_compliance_and_quality_assurance/auditlog_addon/auditlog_addon_rule_engine.md).

---

## 12. Related pages

* [employee_master_and_access.md](../employee_master_and_access.md) — parent module page
* [employee_master_and_access_workforce_calendar.md](employee_master_and_access_workforce_calendar.md) — `lr.overtime.threshold`, `lr.turno.asignado`, `res.company`
* [pos_employee_operations.md](../pos_employee_operations.md) — order/line/session/drawer guards consuming these capabilities
* [employee_pos_frontend.md](../employee_pos_frontend.md) — `lrAskApproval`, cashier-id patch, blind close
* [la_recaida_employees_addon.md](../../la_recaida_employees_addon.md) — add-on overview and manifest
* [pos_service_operations_and_workforce_controls.md](../../../pos_service_operations_and_workforce_controls.md) — domain overview
