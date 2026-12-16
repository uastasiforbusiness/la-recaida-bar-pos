# Employee Master & Access (`employee_master_and_access`)

The **employee master data and access-control layer** of the `la_recaida_employees` Odoo 20 addon.
It owns the *authoritative* model of "who works here, what they may do in the POS, and how their
working time is measured".

Everything the POS does on behalf of a person — taking orders, charging, discounting, refunding,
opening a cash drawer, closing a session, seeing the expected cash — is decided against the data and
guards implemented in this module. The module is therefore the **single source of truth for POS
permissions**, and every other La Recaída addon (`la_recaida_branding`, `la_recaida_pos_ops`,
`la_recaida_audit`, `la_recaida_inventory`) delegates its permission checks here instead of
re-implementing its own.

## Purpose and scope

| Concern | What this module provides |
| --- | --- |
| **Employee master record** | HR fields used by the POS (name, phone, email, job, department, photo, PIN, badge barcode, emergency contact) plus validation rules for each. |
| **POS role per point of sale** | Assignment of an employee to exactly one of `supervised` / `restrictive` / `cashier` / `manager` on a given `pos.config`, plus a `none` state. |
| **Capability matrix** | 12 boolean capabilities (+ one numeric discount ceiling) stored on `hr.employee`, seeded from a per-role preset and manually overridable by a manager. |
| **Effective-capability evaluation** | Fail-closed helper `_lr_has_capability()` that combines *active* + *role ≠ none* + *flag*, used by every guard in the suite. |
| **Actor resolution** | `_lr_actor_employee()` and `_lr_actor_open_session()`: derive "who is calling" from the authenticated user and the open session, never from untrusted client context. |
| **Manager approval by PIN** | `_lr_approver_from_pin()` / `_lr_approver_from_context()` with brute-force throttling, plus `_lr_log_approval()` for the audit trail. |
| **POS directory RPCs** | `lr_pos_employee_directory`, `lr_pos_employee_save`, `lr_pos_employee_attendance`, `lr_pos_employee_archive`, backing the POS "Personal" screen. |
| **Working-time model** | Weekly ordinary hours from a per-year legal-threshold table, and the double/triple overtime breakdown per week. |
| **Shift assignment (cuadrante)** | `lr.turno.asignado`: planned shifts, overlap validation, publication and employee confirmation. |

Out of scope (documented elsewhere): the POS screens themselves, the cash-drawer document workflow
and session/order guards belong to [pos_employee_operations](pos_employee_operations.md) and
[employee_pos_frontend](employee_pos_frontend.md); brand-level fail-closed role checks live in
[la_recaida_branding_addon](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md).

## Position in the addon

The addon manifest (`extra-addons/la_recaida_employees/__manifest__.py`) declares the dependencies
that shape this module: `hr`, `hr_attendance`, `pos_hr`, `point_of_sale` and `la_recaida_branding`.
`pos_hr` is what supplies the per-POS employee role lists (`supervised_employee_ids`,
`restrictive_employee_ids`, `cashier_employee_ids`, `manager_employee_ids`) that this module *writes*
exclusively through its own API, and `la_recaida_branding` supplies the two cross-module authorities:

* `res.users.lr_is_pos_manager()` — the single definition of "POS manager" used by every
  `_lr_check_manager()` call.
* `lr_day_bounds()` — locale-aware day boundaries used by the attendance/sales aggregates.

## Architecture overview

```mermaid
flowchart TB
    subgraph pos["POS frontend (assets_pos)"]
        SCREEN["LrEmployeeScreen<br/>Personal screen"]
        APPROVAL["lrAskApproval<br/>reason + manager PIN"]
    end

    subgraph master["employee_master_and_access"]
        HR["HrEmployee<br/>master data, roles,<br/>capabilities, RPCs"]
        HRP["HrEmployeePublic<br/>read mirrors for pos_user"]
        RU["ResUsers<br/>cash-move permission"]
        SEC["_security.py<br/>server-only sentinel"]
        OT["LrOvertimeThreshold<br/>weekly ordinary hours / year"]
        TA["LrTurnoAsignado<br/>shift board"]
        RC["ResCompany<br/>overtime limits"]
    end

    subgraph siblings["Other La Recaida addons"]
        BR["la_recaida_branding<br/>lr_is_pos_manager, lr_day_bounds"]
        OPS["pos_employee_operations<br/>cash drawer, orders, sessions"]
        AUD["la_recaida_ops / audit<br/>lr.pos.operation logging"]
    end

    SCREEN -->|"ORM call lr_pos_employee_directory"| HR
    SCREEN -->|"save / attendance / archive"| HR
    APPROVAL -->|"context lr_approver_pin + lr_approval_reason"| HR
    HR --> HRP
    HR -->|"_lr_has_capability"| OPS
    RU -->|"_lr_actor_employee"| HR
    OPS -->|"_lr_approver_from_context"| HR
    OPS -->|"_lr_log_approval"| AUD
    HR --> OT
    HR --> RC
    HR --> BR
    TA -->|"_lr_actor_employee"| HR
    SEC -.->|"context sentinel for internal writes"| OPS
```

### Component inventory

| File | Component | Responsibility |
| --- | --- | --- |
| `models/hr_employee.py` | `HrEmployee` | Capability fields, role presets, effective-capability evaluation, actor resolution, PIN approval + throttling, POS directory/save/attendance/archive RPCs, weekly overtime breakdown. |
| `models/hr_employee_public.py` | `HrEmployeePublic` | `related` read mirrors of the capability fields so `pos_user` can load them in Odoo 20 without HR access. |
| `models/res_users.py` | `ResUsers` | Extends the core `_has_cash_move_permission()` so a logged-in cashier (or a manager PIN) may move cash. |
| `models/_security.py` | module sentinel | `_LR_SKIP_CAPACITY` object used as an unforgeable "internal write" marker in context. |
| `models/lr_overtime.py` | `LrOvertimeThreshold` | Per-year, per-company weekly ordinary hours table (LFT). |
| `models/lr_turno_asignado.py` | `LrTurnoAsignado` | Planned shifts with overlap/company validation, publication and POS confirmation. |
| `models/res_company.py` | `ResCompany` | Weekly overtime ceilings (`double` 12 h, `triple` 4 h) and tolerance. |

## Sub-module documentation

The module splits into two cohesive sub-modules; read them for the detailed behaviour of each file.

### 1. [Capabilities and identity](employee_master_and_access/employee_master_and_access_capabilities_and_identity.md)

`HrEmployee`, `HrEmployeePublic`, `ResUsers` and the `_security.py` sentinel. This is the security
core: master-data field groups, the role/capability matrix, the fail-closed evaluator, actor
resolution, manager-PIN approval and throttling, the POS directory RPC surface with its PII exposure
rules, and the `hr.employee.public` mirror strategy required by Odoo 20.

### 2. [Workforce calendar](employee_master_and_access/employee_master_and_access_workforce_calendar.md)

`LrOvertimeThreshold`, `LrTurnoAsignado` and `ResCompany`. This is the working-time core: the
per-year ordinary-hours table (never hard-coded constants), the double/triple split of weekly
overtime, and the shift board with its validations and employee-facing confirmation endpoint.

## Role → capability matrix

Presets are applied on role assignment (`_lr_apply_pos_role` → `_lr_apply_role_preset`) and, for
already-assigned employees, by the idempotent backfill `_lr_backfill_role_presets`. A manager may
then override individual flags through `_lr_apply_capability_overrides`; the overrides are stored on
the employee, not on the role.

| Capability | supervised | restrictive | cashier | manager | none |
| --- | :-: | :-: | :-: | :-: | :-: |
| `lr_can_take_orders` | ✅ | ✅ | ✅ | ✅ | ❌ |
| `lr_can_pay` | ❌ | ✅ | ✅ | ✅ | ❌ |
| `lr_can_discount` | ❌ | ❌ | ✅ | ✅ | ❌ |
| `lr_discount_limit_pct` | 0 | 0 | **5.0** | 0 (no cap) | 0 |
| `lr_can_change_price` | ❌ | ❌ | ❌ | ✅ | ❌ |
| `lr_can_refund` | ❌ | ❌ | ❌ | ✅ | ❌ |
| `lr_can_cash_in_out` | ❌ | ❌ | ✅ | ✅ | ❌ |
| `lr_can_close_session` | ❌ | ❌ | ✅ | ✅ | ❌ |
| `lr_blind_cash_close` | ❌ | ❌ | ❌ | ✅ | ❌ |
| `lr_can_delete_line` *(obsolete, kept for data)* | ❌ | ❌ | ❌ | ✅ | ❌ |
| `lr_can_delete_unsent_line` | ✅ | ✅ | ✅ | ✅ | ❌ |
| `lr_can_delete_sent_line` | ❌ | ❌ | ❌ | ✅ | ❌ |
| `lr_can_delete_order` | ❌ | ❌ | ❌ | ✅ | ❌ |

Role precedence when a config lists an employee inconsistently (same order as `pos_hr`):
`point_of_sale.group_pos_manager` on the linked user → `supervised` → `cashier` → `restrictive` →
`manager` (by list) → `none`. The `pos.config` constraint `_lr_check_role_lists_disjoint` (see
[la_recaida_employees_addon](../la_recaida_employees_addon.md)) rejects overlapping lists anyway, so
precedence only matters for legacy data.

## Security and trust model

The design is defensive: **the client is never a trust boundary**.

```mermaid
flowchart TD
    A["Request from POS"] --> B{"_lr_actor_employee()"}
    B -->|"res.users.employee_id set"| C["authenticated employee"]
    B -->|"no employee, current_cashier_id hint"| D{"manager?"}
    D -->|yes| C
    D -->|"no, hint has a user_id"| E["reject unless it is self"]
    D -->|no| F{"employee logged in an<br/>opened pos.session?"}
    F -->|yes| C
    F -->|no| G["empty recordset"]
    C --> H{"_lr_has_capability(cap, config)"}
    G --> H
    H -->|"active AND role != none AND flag"| I["allowed"]
    H -->|no| J{"_lr_approver_from_context()"}
    J -->|"manager PIN + reason >= 3 chars"| K["allowed + _lr_log_approval()"]
    J -->|no| L["AccessError (fail-closed)"]
```

Key properties, each enforced in code:

1. **`current_cashier_id` is a hint, not an identity.** `_lr_actor_employee()` only honours it when
   the authenticated user has no employee of its own, and then only if the hinted employee is a
   manager, is the authenticated user, or is logged into an opened session of that POS.
   `PosSession._lr_closing_actor()` additionally requires membership in `logged_employee_ids`.
2. **Effective capability, not the raw flag.** `_lr_has_capability()` returns `False` when the
   employee is archived or when the effective role on the given config is `none`, even if the boolean
   is `True`. This makes "remove the role" and "archive the employee" genuine revocations.
3. **Revocation by archiving is total.** `HrEmployee.write()` intercepts `active=False` and calls
   `_lr_revoke_pos_access()`, which strips the employee from every role list of every
   `module_pos_hr` config and clears all capability flags — whatever route the archive came from.
4. **Server-only sentinel for internal writes.** `_LR_SKIP_CAPACITY = object()` in `_security.py` is
   compared with `is` against `context["lr_skip_capacity_check"]`. A JSON-RPC context carries plain
   booleans/strings, so a client can never produce the identical object; only Python code can.
5. **PIN approval with throttling.** PINs travel over TLS and are compared server-side with
   `consteq`; SHA-1 PIN digests are no longer accepted as credentials. Failures are counted per
   `(config, actor-or-user)` in `ir.config_parameter` under
   `la_recaida_employees.approval_failures.<config>.<scope>`: five failures inside 10 minutes lock
   the scope for 5 minutes. Nothing is added to the schema, and the PIN itself is never logged.
6. **PII and credential minimisation in the directory.** `work_phone`, `work_email` and the
   emergency contact are returned only to managers or to the employee itself; `barcode` (which logs a
   session in) is returned only to managers; capability values of *other* employees are replaced by
   the role preset. Phone/email/barcode/emergency fields stay empty rather than being filtered client
   side.
7. **Capability fields are group-gated twice.** On `hr.employee` they carry
   `groups="hr.group_hr_user,point_of_sale.group_pos_user"`, and on `hr.employee.public` they are
   mirrored as `related(..., compute_sudo=True)` so POS users can read them despite having no HR
   access — the elevated compute only exposes booleans and a discount percentage.

## Data model

```mermaid
erDiagram
    HR_EMPLOYEE {
        char name
        char pin "4-6 digits, unique per active/company"
        char barcode "badge credential"
        binary image_1920 "max 2 MB"
        boolean lr_can_pay
        float lr_discount_limit_pct
        boolean lr_can_delete_unsent_line
        boolean lr_can_delete_sent_line
        boolean lr_can_take_orders
        char lr_emergency_contact_name "hr.group_hr_user"
        char lr_emergency_contact_phone "hr.group_hr_user"
    }
    HR_EMPLOYEE_PUBLIC {
        boolean lr_can_pay "related compute_sudo"
        float lr_discount_limit_pct "related compute_sudo"
    }
    RES_COMPANY {
        float lr_overtime_double_limit "default 12"
        float lr_overtime_triple_limit "default 4"
        float lr_overtime_tolerance_hours "default 0"
    }
    LR_OVERTIME_THRESHOLD {
        int year "unique per company"
        float weekly_hours
        boolean active
        char name "compute, stored"
    }
    LR_TURNO_ASIGNADO {
        date date "compute from check_in_planned"
        datetime check_in_planned
        datetime check_out_planned
        float planned_hours "compute, stored"
        enum state "draft | published"
        boolean employee_confirmed
        datetime confirmed_at
    }
    POS_CONFIG {
        many2many cashier_employee_ids
        many2many supervised_employee_ids
        many2many restrictive_employee_ids
        many2many manager_employee_ids
    }
    HR_EMPLOYEE ||--|| HR_EMPLOYEE_PUBLIC : "employee_id"
    HR_EMPLOYEE ||--o{ LR_TURNO_ASIGNADO : "employee_id"
    HR_EMPLOYEE }o--o{ POS_CONFIG : "role lists"
    POS_CONFIG ||--o{ LR_TURNO_ASIGNADO : "config_id"
    RES_COMPANY ||--o{ LR_OVERTIME_THRESHOLD : "company_id (empty = global)"
    HR_EMPLOYEE }o--|| RES_COMPANY : "company_id"
```

## Key flows

### Loading the POS directory

```mermaid
sequenceDiagram
    participant UI as LrEmployeeScreen
    participant HR as hr.employee (RPC)
    participant S as sudo readers
    participant ATT as hr.attendance
    participant ORD as pos.order

    UI->>HR: lr_pos_employee_directory(config_id, archived)
    HR->>HR: _lr_check_viewer()
    HR->>HR: _lr_pos_config(config_id) -- checks company access
    HR->>S: read image_128 and capability columns
    HR->>HR: _lr_role_map(config, employees)
    HR->>ATT: _lr_attendance_data(employees) over local-day window
    HR->>ORD: _lr_sales_data(config, employees) -- paid/done today
    HR->>HR: lr_week_summary() per employee (overtime breakdown)
    HR-->>UI: rows + options + can_edit + tips total + currency
```

The response is rebuilt *on the server* for every mutation (`save`, `attendance`, `archive` all return
a fresh directory), so the screen never has to trust stale client state.

### Manager approval for a sensitive action

```mermaid
sequenceDiagram
    participant Cashier as POS (cashier)
    participant Approver as Manager
    participant HR as HrEmployee
    participant P as ir.config_parameter
    participant LOG as lr.pos.operation

    Cashier->>Approver: lrAskApproval() -- reason (>=3 chars) + PIN
    Cashier->>HR: RPC with context lr_approval_reason + lr_approver_pin
    HR->>P: _lr_pin_throttle(config) -- check lock
    HR->>HR: scan config.manager_employee_ids with the capability
    HR->>HR: consteq(pin, employee.pin)
    alt match
        HR->>P: reset failure counter
        HR->>LOG: log(operation_type, requester, approver, reason)
        HR-->>Cashier: action allowed
    else no match
        HR->>P: increment counter (lock 5 min after 5 failures in 10 min)
        HR-->>Cashier: AccessError
    end
```

## Integration points

| Consumer | What it uses | Where to read more |
| --- | --- | --- |
| Cash drawer, order/session guards | `_lr_has_capability`, `_lr_actor_employee`, `_lr_approver_from_context`, `_lr_log_approval` | [pos_employee_operations](pos_employee_operations.md) |
| POS screens (`LrEmployeeScreen`, approval popups, blind-close patch) | the directory/save/attendance/archive RPC contract | [employee_pos_frontend](employee_pos_frontend.md) |
| Brand-level fail-closed role checks, `lr_is_pos_manager`, `lr_day_bounds` | manager authority and day boundaries | [la_recaida_branding_addon](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md) |
| Cash-move permission in `res.users` | `ResUsers._has_cash_move_permission` extension | [pos_employee_operations](pos_employee_operations.md) |
| Audit trail of overrides | `lr.pos.operation.log(...)` when installed, chatter otherwise | [pos_audit_operational_capture](../../audit_compliance_and_quality_assurance/la_recaida_audit_addon/pos_audit_operational_capture.md) |
| Audit rules created on install | `security/` data and `auditlog.rule` configuration | [la_recaida_audit_addon](../../audit_compliance_and_quality_assurance/la_recaida_audit_addon.md) |
| Sent-line deletion (post-KDS) | `lr_can_delete_unsent_line` here, `kds_sent_at` logic there | [la_recaida_pos_ops_addon](../la_recaida_pos_ops_addon.md) |
| POS configuration (`module_pos_hr`, drawer flags) | role lists and operational switches | [la_recaida_pos_config_addon](../../pos_administration_and_configuration/la_recaida_pos_config_addon.md) |
| Installation / upgrade tooling | `post_init_hook` and the capabilities backfill script | [operational_scripts_recaida_bootstrap_and_backfill](../../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_recaida_bootstrap_and_backfill.md) |

## Operational notes

* **Presets are applied at install, not at upgrade.** Odoo 20 calls `post_init_hook` only when the
  module is *installed*. After any `-u`, run
  `scripts/backfill_employee_caps.py` inside `odoo shell`; it wraps the same idempotent
  `_lr_backfill_role_presets()` and refuses to mutate anything without `DRY_RUN=1` or
  `CONFIRM_DESTRUCTIVE=1`, and aborts when a POS session is open unless `ALLOW_OPEN_SESSION=1`.
* **PIN throttle state lives in `ir.config_parameter`.** There are no columns to migrate, but keys of
  the form `la_recaida_employees.approval_failures.<config_id>.e<employee_id>` (or `u<user_id>`)
  accumulate and can be cleared safely.
* **Legal thresholds are data, not code.** `data/lr_overtime_thresholds.xml` seeds the per-year rows;
  `lr_weekly_threshold()` resolves company rule → global rule, taking the newest year ≤ the target
  year and falling back to the oldest configured row, so an unconfigured future year keeps the
  previous legal week instead of raising.
* **`hr.employee` loads for POS users.** `_load_pos_data_fields()` explicitly adds the capability
  fields; because Odoo 20 reads `hr.employee` through `hr.employee.public` for non-HR users, the
  mirrors in `hr_employee_public.py` are required for the POS to open at all.

## Summary

`employee_master_and_access` is the permission substrate of La Recaída's POS. It keeps the employee
master record, derives a per-POS role and capability set from it, evaluates those capabilities
fail-closed on the server against an authenticated actor, and lets a manager override a denial with a
throttled PIN plus a recorded reason. Around that core it provides the POS Personal directory RPCs,
the LFT-based working-time model and the shift board. Detailed behaviour lives in the two sub-module
pages: [capabilities and identity](employee_master_and_access/employee_master_and_access_capabilities_and_identity.md)
and [workforce calendar](employee_master_and_access/employee_master_and_access_workforce_calendar.md).
