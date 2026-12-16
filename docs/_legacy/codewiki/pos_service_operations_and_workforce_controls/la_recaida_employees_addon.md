# La Recaída Employees Addon (`la_recaida_employees`)

`la_recaida_employees` is the workforce identity, POS permission, and runtime-enforcement addon for La Recaída. It owns the authoritative model of who an employee is, which POS role and capabilities they hold, and whether a POS action is allowed. It also provides the server-side guards and POS frontend needed to apply that model to orders, payments, discounts, refunds, cash drawers, session closing, and employee administration.

The addon lives under `extra-addons/la_recaida_employees` and depends on `hr`, `hr_attendance`, `pos_hr`, `point_of_sale`, and `la_recaida_branding`. Its security model is fail-closed: capabilities are evaluated on the server against an authenticated actor, and the POS client is never treated as a trust boundary.

## Purpose and scope

- **Employee master and access control** — POS roles per `pos.config`, a capability matrix, effective-capability evaluation, actor resolution, manager PIN approval with throttling, POS directory RPCs, overtime rules, and shift assignment.
- **POS operation enforcement** — server-side checks for order and order-line changes, payment, discounts, manual prices, refunds, cancellation, deletion, cash drawer lifecycle, cash in/out, blind cash close, and session closure.
- **POS employee experience** — the **Personal** screen for employee directory, attendance, roles, capabilities, and archive/reactivate actions, plus manager-PIN approval popups, cashier attribution patches, and blind-close UI behavior.
- **Integration boundary** — other La Recaída addons delegate permission checks to this module instead of reimplementing them; branding supplies manager authority and shared helpers, while POS operations and audit modules consume approval and operation logs.

## Architecture

```mermaid
flowchart TB
    subgraph FRONT["employee_pos_frontend"]
        UI["LrEmployeeScreen<br/>Personal screen"]
        APPROVAL["lrAskApproval<br/>manager PIN"]
        ACTOR["actor and cashier patches"]
        BLIND["blind close UI"]
    end

    subgraph MASTER["employee_master_and_access"]
        EMP["hr.employee<br/>roles, capabilities,<br/>actor resolution, RPCs"]
        PUB["hr.employee.public<br/>read mirrors"]
        CAL["overtime and shift calendar"]
        APPROVE["PIN approval and throttling"]
    end

    subgraph OPS["pos_employee_operations"]
        DRAWER["lr.pos.cash.drawer"]
        ORDER["pos.order and pos.order.line guards"]
        SESSION["pos.session controls"]
        CONFIG["pos.config switches"]
    end

    subgraph EXT["Other La Recaida addons"]
        BRAND["la_recaida_branding"]
        POSOPS["la_recaida_pos_ops"]
        POSCFG["la_recaida_pos_config"]
        AUDIT["la_recaida_audit"]
    end

    UI -->|"directory, save, attendance, archive RPCs"| EMP
    APPROVAL -->|"lr_approver_pin and reason"| APPROVE
    ACTOR -->|"current_cashier_id hint"| ORDER
    BLIND -->|"get_closing_control_data"| SESSION

    EMP --> PUB
    EMP --> CAL
    EMP --> APPROVE
    ORDER --> EMP
    DRAWER --> EMP
    SESSION --> EMP
    CONFIG --> POSCFG
    ORDER --> BRAND
    APPROVE -->|"override log"| POSOPS
    APPROVE --> AUDIT
```

```mermaid
flowchart LR
    REQ["POS request"] --> ACT["_lr_actor_employee()"]
    ACT --> CAP{"_lr_has_capability()"}
    CAP -->|"true"| ALLOW["allowed"]
    CAP -->|"false"| PIN{"manager PIN and reason?"}
    PIN -->|"valid"| LOG["log override and allow"]
    PIN -->|"invalid or absent"| DENY["AccessError (fail-closed)"]
```

## Core components

| Component | Responsibility | Documentation |
| --- | --- | --- |
| **Employee Master & Access** | Employee master data, POS roles, capability matrix, actor resolution, manager PIN approval, directory RPCs, overtime thresholds, and shift calendar. | [employee_master_and_access.md](la_recaida_employees_addon/employee_master_and_access.md) |
| **POS Employee Operations** | Cash drawer model and lifecycle, order/order-line guards, session controls, blind cash close, and `pos.config` switches. | [pos_employee_operations.md](la_recaida_employees_addon/pos_employee_operations.md) |
| **Employee POS Frontend** | `LrEmployeeScreen`, approval popup, cashier actor patches, and blind-close UI integration. | [employee_pos_frontend.md](la_recaida_employees_addon/employee_pos_frontend.md) |

More detailed component references:

- [Capabilities and identity](la_recaida_employees_addon/employee_master_and_access/employee_master_and_access_capabilities_and_identity.md)
- [Workforce calendar](la_recaida_employees_addon/employee_master_and_access/employee_master_and_access_workforce_calendar.md)
- [Cash drawer operations](la_recaida_employees_addon/pos_employee_operations/pos_employee_operations_cash_drawer.md)
- [Order and order-line guards](la_recaida_employees_addon/pos_employee_operations/pos_employee_operations_order_line_guards.md)
- [Session controls](la_recaida_employees_addon/pos_employee_operations/pos_employee_operations_session_controls.md)

## Operational note

Capability presets are applied by the install-time `post_init_hook`. Because Odoo does not rerun that hook on module upgrades, the appropriate backfill script must be run after upgrades to keep role presets aligned. Manager-PIN throttle state is stored in `ir.config_parameter`, not in schema columns, and operation overrides are recorded through the audit/operation-log integration when available.