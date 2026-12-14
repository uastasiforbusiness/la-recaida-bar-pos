# Employee Master Data and Scheduling

> Add-on: `la_recaida_employees` · module: `employee_master_data_and_scheduling`
> Core components: `models/hr_employee.py::HrEmployee`, `models/hr_employee_public.py::HrEmployeePublic`,
> `models/lr_overtime.py::LrOvertimeThreshold`, `models/lr_turno_asignado.py::LrTurnoAsignado`
> Parent page: [la_recaida_employees add-on](../la_recaida_employees_addon.md)

This module is the **people layer** of the La Recaida POS. It answers two questions that every
other add-on asks at runtime:

1. **Who is this operator and what is he allowed to do?** — the per-employee *capability flags*,
   the *role → preset* matrix, the fail-closed *effective capability* evaluation, the request
   *actor* resolution, the manager *PIN approval* primitive, and the POS **Personal** directory
   RPCs that a manager uses to create, edit, clock in and archive employees.
2. **How many hours may he work, and when is he scheduled?** — the statutory *weekly ordinary
   hours* table (Mexican LFT reform, one row per year), the weekly overtime breakdown into double
   / triple / excess bands, and the shift roster (*cuadrante*) that employees confirm from the POS.

Everything else about the add-on — cash-drawer custody, order and line guards, blind close,
the OWL front end, security groups and asset registration — lives on sibling pages linked below.
This page is the index that ties them together.

---

## 1. Why the module exists

The bar runs the POS with **shared tills and shift rotation**: several employees log into the same
`pos.session`, and one of them may carry a manager PIN. Odoo's stock `pos_hr` only distinguishes
cashiers and managers through group membership, which is too coarse for the business:

| Business rule | How this module encodes it |
| --- | --- |
| Waiters take orders but cannot charge | `lr_can_take_orders` / `lr_can_pay` flags + role presets |
| Only shifts with a manager may discount, and never more than 5 % for a cashier | `lr_can_discount`, `lr_discount_limit_pct` |
| Deleting a line already sent to the kitchen is a manager decision | `lr_can_delete_unsent_line` vs `lr_can_delete_sent_line` |
| A dismissal revokes POS access **immediately**, wherever it is done | `hr.employee.write({"active": False})` hook → `_lr_revoke_pos_access` |
| An override without a manager session needs an auditable justification | `_lr_approver_from_pin` + `_lr_log_approval` |
| Overtime limits change by law, not by release | `lr.overtime.threshold` table + `res.company` caps |
| The employee must see and accept his roster | `lr.turno.asignado` + `lr_pos_turno_confirm` |

The design constraints that shaped the code (single actor, single role helper, effective
capability, auditable approval, explicit cash) are written down in
[blueprint-empleados-capacidades.md](../../blueprint-empleados-capacidades.md) and in
[historico/plan-personal-pos.md](../../historico/plan-personal-pos.md); the code markers
`L1`, `L3`, `B2`, `B4`, `B6`, `R13`–`R15` referenced in the source comments point back to them.

---

## 2. Architecture overview

### 2.1 Position inside the add-on and the wider system

```mermaid
flowchart TB
    subgraph core["Odoo core / dependencies"]
        HR["hr + hr_attendance<br/>hr.employee, hr.attendance"]
        POSHR["pos_hr + point_of_sale<br/>pos.config role lists, pos.session"]
        BRAND["la_recaida_branding<br/>lr_is_pos_manager, lr_day_bounds"]
    end

    subgraph mod["employee_master_data_and_scheduling"]
        EMP["hr.employee<br/>capabilities, roles, actor, approval,<br/>directory RPC, overtime helpers"]
        PUB["hr.employee.public<br/>POS read mirror of the flags"]
        OVT["lr.overtime.threshold<br/>weekly ordinary hours per year"]
        TUR["lr.turno.asignado<br/>shift roster"]
        COMP["res.company<br/>double/triple/tolerance caps"]
    end

    subgraph consumers["Consumers inside the add-on"]
        GUARDS["pos.order / pos.order.line / pos.session /<br/>lr.pos.cash.drawer guards"]
        UI["POS Personal screen<br/>employee_screen.js"]
    end

    subgraph others["Other add-ons"]
        ADM["la_recaida_pos_admin<br/>manager console"]
        OPS["la_recaida_pos_ops<br/>lr.pos.operation trail"]
        CFGX["la_recaida_pos_config<br/>config export/import"]
        AUDE["la_recaida_audit<br/>lr.audit.event"]
    end

    HR --> EMP
    POSHR --> EMP
    BRAND --> EMP
    EMP --> PUB
    EMP --> GUARDS
    EMP --> UI
    OVT --> EMP
    COMP --> OVT
    EMP --> TUR
    GUARDS --> OPS
    GUARDS --> AUDE
    ADM --> EMP
    CFGX --> EMP
```

`hr.employee` is the hub: every other model in the add-on calls into it
(`_lr_actor_employee`, `_lr_has_capability`, `_lr_approver_from_context`,
`_lr_log_approval`), which is why those three primitives are documented here once and merely
*used* by [POS employee operations](pos_employee_operations.md).

### 2.2 Files and models

| File | Model / class | Responsibility | Details |
| --- | --- | --- | --- |
| `models/hr_employee.py` | `hr.employee` (`HrEmployee`) | Capability flags, role map and presets, effective capability, actor resolution, PIN approver + throttle, approval trail, Personal directory RPCs, attendance & archive, overtime helpers, weekly summary | [capabilities_and_directory](employee_master_data_and_scheduling/employee_master_data_and_scheduling_capabilities_and_directory.md), [overtime_and_shifts](employee_master_data_and_scheduling/employee_master_data_and_scheduling_overtime_and_shifts.md) |
| `models/hr_employee_public.py` | `hr.employee.public` (`HrEmployeePublic`) | `related` mirror (with `compute_sudo=True`) of the 13 capability fields so the POS boots for a user without HR rights | [capabilities_and_directory](employee_master_data_and_scheduling/employee_master_data_and_scheduling_capabilities_and_directory.md) |
| `models/lr_overtime.py` | `lr.overtime.threshold` (`LrOvertimeThreshold`) | One row per year (optionally per company) with the weekly ordinary hours | [overtime_and_shifts](employee_master_data_and_scheduling/employee_master_data_and_scheduling_overtime_and_shifts.md) |
| `models/lr_turno_asignado.py` | `lr.turno.asignado` (`LrTurnoAsignado`) | Planned shift per employee/POS: publish, employee confirmation, overlap and company constraints | [overtime_and_shifts](employee_master_data_and_scheduling/employee_master_data_and_scheduling_overtime_and_shifts.md) |
| `models/res_company.py` | `res.company` | `lr_overtime_double_limit` (12 h), `lr_overtime_triple_limit` (4 h), `lr_overtime_tolerance_hours` | [overtime_and_shifts](employee_master_data_and_scheduling/employee_master_data_and_scheduling_overtime_and_shifts.md) |
| `hooks.py` | `post_init_hook` | Applies role presets to employees already assigned to a role at install time | [addon_bootstrap_and_registration](addon_bootstrap_and_registration.md) |
| `models/_security.py` | `_LR_SKIP_CAPACITY` | Server-only sentinel used to bypass capability guards from trusted Python code | [pos_employee_operations](pos_employee_operations.md) |

Manifest `depends`: `hr`, `hr_attendance`, `pos_hr`, `point_of_sale`, `la_recaida_branding`
(`extra-addons/la_recaida_employees/__manifest__.py`, version `20.0.3.11.0`). The add-on ships
`security/la_recaida_employees_security.xml`, which defines `group_employee_viewer` and
`group_employee_manager` and makes them implied by `point_of_sale.group_pos_user` /
`group_pos_manager` — that is why every POS user can read the Personal directory while only a POS
manager (`res.users.lr_is_pos_manager()`, defined in `la_recaida_branding`) may edit it.

### 2.3 The three cross-cutting primitives

Everything else in the add-on is built on these three methods of `hr.employee`:

| Primitive | Contract | Why it matters |
| --- | --- | --- |
| `_lr_actor_employee(config=None)` | Resolves the acting employee from the **authenticated user**. `current_cashier_id` in the RPC context is only a hint: accepted for a POS manager, or for an employee **without** an Odoo user who is logged into an **open session of that config**. Returns an empty recordset when in doubt. | A JSON-RPC client cannot impersonate another employee. |
| `_lr_has_capability(capability, config=None)` | Effective capability = employee is `active` **and** his effective role in `config` is not `none` **and** the boolean flag is `True`. | Removing the role (or archiving the employee) revokes *all* capabilities server-side even if a flag stays `True` (**B4**). |
| `_lr_approver_from_context(capability, config=None)` | Reads `lr_approver_pin` + `lr_approval_reason` from the context; requires a ≥ 3-character reason, throttles failures (5 tries → 5-minute lock, 10-minute window) and compares the PIN with `consteq` against **active managers of that config** holding the capability. | Every override without a manager session is attributable (**R15**). |

The PIN itself is never stored in the audit trail; the throttle counter lives in
`ir.config_parameter` (`la_recaida_employees.approval_failures.<config>.<scope>`), so no schema
change was needed.

### 2.4 From role to enforcement

```mermaid
sequenceDiagram
    participant UI as POS Personal screen
    participant EMP as hr.employee
    participant CFG as pos.config
    participant G as pos.order / pos.order.line
    participant OP as lr.pos.operation

    UI->>EMP: lr_pos_employee_directory(config_id)
    EMP-->>UI: employees, roles, capabilities, week summary
    UI->>EMP: lr_pos_employee_save(config_id, employee_id, vals)
    EMP->>EMP: _lr_check_manager()
    EMP->>EMP: _lr_clean_employee_vals (name, PIN, barcode, image)
    EMP->>CFG: _lr_apply_pos_role -> write role lists
    EMP->>EMP: _lr_apply_role_preset -> write capability flags
    EMP-->>UI: refreshed directory payload

    UI->>G: create/write with context current_cashier_id
    G->>EMP: _lr_actor_employee(config)
    alt capability missing
        G->>EMP: _lr_approver_from_context(cap, config)
        EMP-->>G: approver + reason, or empty
        G->>OP: _lr_log_approval(type, requester, approver, reason)
    end
    G-->>UI: super().write(vals)
```

Role precedence is the same one `pos_hr` uses and is centralised in `_lr_role_for`:
Odoo POS-manager group → `supervised_employee_ids` → `cashier_employee_ids` →
`restrictive_employee_ids` → `manager_employee_ids` → `none`. `pos.config` rejects an employee
appearing in two role lists at once, so the ordering is only a safety net.

### 2.5 Install / upgrade lifecycle

```mermaid
flowchart LR
    INSTALL["odoo -i la_recaida_employees"] --> HOOK["post_init_hook<br/>_lr_backfill_role_presets(dry_run=False)"]
    HOOK --> PRESET["capability flags aligned<br/>with each employee's role"]
    UPGRADE["odoo -u la_recaida_employees"] --> NOHOOK["post_init_hook is NOT called<br/>on upgrade in Odoo 20"]
    NOHOOK --> SCRIPT["scripts/backfill_employee_caps.py<br/>DRY_RUN=1 then CONFIRM_DESTRUCTIVE=1"]
    SCRIPT --> PRESET
```

Odoo 20 only calls `post_init_hook` on install, so after an upgrade the backfill must be run
explicitly — it refuses to touch the database without `DRY_RUN=1` or `CONFIRM_DESTRUCTIVE=1`, and
aborts when a POS session is still open (`scripts/backfill_employee_caps.py`, covered in
[odoo_operations_and_data_scripts_pos_session_recovery](../../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_pos_session_recovery.md)).

---

## 3. Sub-modules

### 3.1 Capabilities and POS employee directory
[Employee capabilities and POS directory →](employee_master_data_and_scheduling/employee_master_data_and_scheduling_capabilities_and_directory.md)

The `hr.employee` and `hr.employee.public` extensions: the 13 capability flags (`lr_can_pay`,
`lr_can_discount`, `lr_discount_limit_pct`, `lr_can_change_price`, `lr_can_refund`,
`lr_can_cash_in_out`, `lr_can_delete_line` *(obsolete, kept for data)*,
`lr_can_delete_unsent_line`, `lr_can_delete_sent_line`, `lr_can_delete_order`,
`lr_blind_cash_close`, `lr_can_close_session`, `lr_can_take_orders`), the emergency-contact master
data, the `compute_sudo` mirror that lets the POS boot, the role → preset matrix, the actor and
PIN-approval primitives, and the five RPCs the Personal screen calls:

| RPC | Guard | Purpose |
| --- | --- | --- |
| `lr_pos_employee_directory(config_id, archived)` | viewer (manager for `archived=True`) | Full list with role, capabilities, attendance state, today's sales/tips and week summary |
| `lr_pos_employee_save(config_id, employee_id, vals, archived)` | manager | Create/update, validate PIN (`4–6` digits, unique per company) and barcode, ≤ 2 MB image, apply role + capability overrides, return the refreshed directory |
| `lr_pos_employee_attendance(config_id, employee_id, action, archived)` | viewer (non-manager: only his own open session) | `check_in` / `check_out` on `hr.attendance` |
| `lr_pos_employee_archive(config_id, employee_id, archive, archived)` | manager | Refuses while clocked in or with an open session; archiving revokes POS roles and flags everywhere |
| `_lr_apply_pos_role` / `_lr_backfill_role_presets` | manager / hook | Role → preset application, idempotent backfill |

Field-level data protection is part of the contract: phone, e-mail, barcode (a login credential)
and emergency contact are only returned to a manager or to the employee himself (**L3**);
everybody else receives the role preset instead of the stored flags.

### 3.2 Overtime thresholds and shift roster
[Overtime thresholds and shift roster →](employee_master_data_and_scheduling/employee_master_data_and_scheduling_overtime_and_shifts.md)

The compliance half: `lr.overtime.threshold` stores the weekly ordinary hours **per year**
(optionally per company, with a global fallback) so the LFT reform never becomes a code constant;
`hr.employee._lr_weekly_threshold` resolves the applicable row for a date, `lr_overtime_breakdown`
splits worked hours into ordinary / double / triple / excess using the `res.company` caps and
tolerance, and `lr_week_summary` feeds the Personal screen. `lr.turno.asignado` is the roster:
planned check-in/out per employee and POS, validated for ordering, company consistency and
overlaps, published by a manager and confirmed by the employee through
`lr_pos_turno_confirm` — which only accepts the shift of the actor's own POS.

---

## 4. Boundaries with neighbour modules

```mermaid
flowchart LR
    MOD["employee_master_data_and_scheduling"]
    BRD["la_recaida_branding<br/>lr_is_pos_manager, lr_day_bounds, pay role, receipts"]
    GUARD["pos_employee_operations<br/>order guards, drawer, blind close"]
    FRONT["employee_pos_frontend<br/>employee_screen.js, approval popup"]
    BOOT["addon_bootstrap_and_registration<br/>groups, assets, post_init_hook"]
    ADM["la_recaida_pos_admin<br/>manager console, lr_config_save"]
    OPS["la_recaida_pos_ops<br/>lr.pos.operation audit trail"]
    CFGX["la_recaida_pos_config<br/>exports role lists and flags"]
    AUD["la_recaida_audit<br/>PIN failure and drawer events"]
    INV["la_recaida_inventory<br/>stock effects of POS operations"]

    MOD -->|"depends on"| BRD
    MOD --> GUARD
    MOD --> FRONT
    MOD --> ADM
    MOD --> CFGX
    FRONT -->|"orm.call hr.employee"| MOD
    ADM -->|"directory and save RPCs"| MOD
    GUARD -->|"writes approval rows"| OPS
    CFGX -->|"role lists in export payload"| MOD
    AUD -->|"pos_pin_failure events"| FRONT
    OPS --> INV
```

| Concern | Documented in |
| --- | --- |
| What a capability *does* at action time (charge, discount, refund, delete, cash in/out, blind close) | [pos_employee_operations](pos_employee_operations.md) and its children: [cash drawer](pos_employee_operations/pos_employee_operations_cash_drawer.md), [order guards](pos_employee_operations/pos_employee_operations_order_guards.md), [session controls](pos_employee_operations/pos_employee_operations_session_controls.md) |
| The OWL screens that consume the directory RPCs and send the PIN in the context | [employee_pos_frontend](employee_pos_frontend.md) |
| Security groups, asset bundle entries and the install-time backfill hook | [addon_bootstrap_and_registration](addon_bootstrap_and_registration.md) |
| Manager console that reads and edits the same employees and role lists | [la_recaida_pos_admin_addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon.md) |
| Persistence and UI of `lr.pos.operation` (the approval trail written by `_lr_log_approval`) | [la_recaida_pos_ops_addon](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon.md) |
| Serialisation of `pos.config` role lists and drawer policy in backups | [la_recaida_pos_config_addon](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_config_addon.md) |
| PIN-failure and drawer-difference audit events | [la_recaida_audit_addon](../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon.md) |
| The role helper `res.users.lr_is_pos_manager()` and `lr_day_bounds()` used for "today" bounds | [la_recaida_branding_addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md) |
| Backfill script and other operational scripts | [odoo_operations_and_data_scripts](../../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts.md) |

---

## 5. Configuration reference

| Setting | Where | Default | Effect |
| --- | --- | --- | --- |
| Weekly ordinary hours | `lr.overtime.threshold` (per year, optional per company) | seeded by `data/lr_overtime_thresholds.xml` | Legal threshold; the employee's calendar hours are capped by it |
| `lr_overtime_double_limit` | `res.company` | `12.0` h | Weekly overtime paid at double rate |
| `lr_overtime_triple_limit` | `res.company` | `4.0` h | Weekly overtime paid at triple rate |
| `lr_overtime_tolerance_hours` | `res.company` | `0.0` h | Discounted from worked hours before computing overtime |
| Role lists | `pos.config.supervised_ / cashier_ / restrictive_ / manager_employee_ids` | empty | Effective role; mutually exclusive per employee |
| Capability flags | `hr.employee.lr_can_*` / `lr_discount_limit_pct` | role preset | Per-employee override, editable only by a manager |

---

## 6. Testing

* `qa/package.json` → `npm run test:personal` runs `specs/personal.spec.mjs`, the Playwright tour
  of the Personal screen (directory, roles, capabilities, attendance).
* `npm run test:writes` (`QA_ALLOW_WRITES=1`) exercises the guarded flows that depend on the
  capabilities defined here: charging, split check and refunds.
* The add-on ships its own tours under `static/tests/tours/*`, loaded into `web.assets_tests`
  according to the manifest.
* Server-side helpers are additionally pinned by the role precedence and effective-capability
  contracts described in the sub-module pages.

---

## 7. Reading guide by task

| I need to… | Go to |
| --- | --- |
| Understand why the POS will not boot without the `hr.employee.public` mirror | [capabilities_and_directory](employee_master_data_and_scheduling/employee_master_data_and_scheduling_capabilities_and_directory.md) |
| Add or rename a capability flag | [capabilities_and_directory](employee_master_data_and_scheduling/employee_master_data_and_scheduling_capabilities_and_directory.md) |
| Change what a role grants by default | [capabilities_and_directory](employee_master_data_and_scheduling/employee_master_data_and_scheduling_capabilities_and_directory.md) |
| Add a field or RPC to the Personal screen | [capabilities_and_directory](employee_master_data_and_scheduling/employee_master_data_and_scheduling_capabilities_and_directory.md) and [employee_pos_frontend](employee_pos_frontend.md) |
| Know why a manager PIN is rejected or throttled | [capabilities_and_directory](employee_master_data_and_scheduling/employee_master_data_and_scheduling_capabilities_and_directory.md) |
| Update the weekly ordinary hours for a new year | [overtime_and_shifts](employee_master_data_and_scheduling/employee_master_data_and_scheduling_overtime_and_shifts.md) |
| Change how overtime is split into double/triple/excess | [overtime_and_shifts](employee_master_data_and_scheduling/employee_master_data_and_scheduling_overtime_and_shifts.md) |
| Plan or publish a shift roster | [overtime_and_shifts](employee_master_data_and_scheduling/employee_master_data_and_scheduling_overtime_and_shifts.md) |
| Run the capability backfill after an upgrade | [odoo_operations_and_data_scripts](../../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts.md) |
| Understand how a capability is enforced on an order | [pos_employee_operations](pos_employee_operations.md) |
