# `la_recaida_employees` Add-on Overview

> Module: `la_recaida_employees` · Version `20.0.3.11.0` · Category: Point of Sale · License: LGPL-3  
> Path: `extra-addons/la_recaida_employees`

`la_recaida_employees` is the people and capability layer of the La Recaida POS. It defines employee roles, capability flags and role presets, resolves the acting employee from the authenticated user, supports manager-PIN approvals, and enforces those capabilities on POS orders, order lines, sessions and cash drawers. It also provides the POS employee directory, attendance and roster tooling, together with the OWL frontend components for the Personal screen, actor attribution, approval dialogs and blind cash close.

## Purpose

The add-on exists to make POS permissions attributable to an employee, not just to a shared Odoo user. Its main responsibilities are:

- **Employee capability model** — role lists, role-to-capability presets, per-employee capability flags, actor resolution and effective capability checks.
- **Supervised operations** — manager-PIN approval for discounts, price changes, refunds, cancellations and cash movements, with audit logging.
- **POS enforcement** — server-side guards on `pos.order`, `pos.order.line`, `pos.session` and `lr.pos.cash.drawer`, including blind cash close and cash in/out controls.
- **Employee master data and scheduling** — POS employee directory RPCs, attendance actions, overtime thresholds, weekly overtime breakdown and shift roster confirmation.
- **Bootstrap and registration** — security groups/ACLs, asset bundles, install-time capability backfill, company overtime defaults and trusted server-side guards.

The module depends on `hr`, `hr_attendance`, `pos_hr`, `point_of_sale` and `la_recaida_branding`. Neighbour add-ons integrate through clear boundaries: `la_recaida_pos_ops` receives approval-trail rows, `la_recaida_audit` consumes audit/drawer events, `la_recaida_pos_admin` calls the manager console and directory RPCs, and `la_recaida_pos_config` serialises relevant POS configuration.

## Architecture

```mermaid
flowchart TB
    subgraph DEPS
        HR["hr / hr_attendance"]
        POSHR["pos_hr / point_of_sale"]
        BRAND["la_recaida_branding"]
    end

    subgraph MOD
        BOOT["Bootstrap and registration"]
        MASTER["Employee master data and scheduling"]
        OPS["POS employee operations"]
        FRONT["Employee POS frontend"]
    end

    subgraph EXT
        POPS["la_recaida_pos_ops"]
        AUD["la_recaida_audit"]
        ADMIN["la_recaida_pos_admin"]
        CFG["la_recaida_pos_config"]
    end

    HR --> BOOT
    POSHR --> BOOT
    BRAND --> BOOT
    HR --> MASTER
    POSHR --> MASTER
    BRAND --> MASTER

    BOOT -.->|"groups, assets, init backfill"| MASTER
    BOOT -.->|"security and registry"| OPS

    MASTER --> OPS
    MASTER --> FRONT
    FRONT -->|"RPC calls"| MASTER
    FRONT -->|"guarded RPCs"| OPS

    OPS -->|"approval trail"| POPS
    OPS -->|"drawer/audit events"| AUD
    ADMIN -->|"console calls"| OPS
    ADMIN -->|"directory RPCs"| MASTER
    CFG -->|"config export/import"| OPS
    CFG -->|"role lists"| MASTER
```

### Capability enforcement flow

The client only shapes the request; authorisation is resolved server-side. `_lr_actor_employee` identifies the acting employee, `_lr_has_capability` evaluates whether the role and flag allow the action, and `_lr_approver_from_context` handles manager-PIN approval when the capability is missing.

```mermaid
sequenceDiagram
    participant POS as POS client
    participant G as Guarded POS model
    participant E as hr.employee
    participant OP as lr.pos.operation

    POS->>G: create/write with actor context
    G->>E: _lr_actor_employee(config)
    G->>E: _lr_has_capability(cap, config)
    alt capability missing
        G->>E: _lr_approver_from_context(cap, config)
        alt manager PIN accepted
            G->>OP: _lr_log_approval(...)
        else approval rejected
            G-->>POS: AccessError
        end
    end
    G-->>POS: super().write(vals)
```

The module treats the JSON-RPC context as untrusted: `current_cashier_id` is only a hint, and internal bypasses use the Python-only `_LR_SKIP_CAPACITY` sentinel rather than a forgeable boolean.

## Core components documentation

| Component | Documentation | Responsibility |
|---|---|---|
| Bootstrap and registration | [addon_bootstrap_and_registration.md](<la_recaida_employees_addon/addon_bootstrap_and_registration.md>) | Manifest dependencies, security groups and ACLs, `post_init_hook`, upgrade backfill, company overtime defaults, trusted sentinel and cash-move permission bridge. |
| Employee master data and scheduling | [employee_master_data_and_scheduling.md](<la_recaida_employees_addon/employee_master_data_and_scheduling.md>) | `hr.employee` capability model, role presets, actor/PIN approval primitives, directory RPCs, attendance, overtime thresholds and shift roster. |
| POS employee operations | [pos_employee_operations.md](<la_recaida_employees_addon/pos_employee_operations.md>) | Cash drawer custody, order and line capability guards, session blind close and cash in/out controls. |
| Employee POS frontend | [employee_pos_frontend.md](<la_recaida_employees_addon/employee_pos_frontend.md>) | OWL Personal screen, actor-context patches, manager-PIN approval dialog and blind-close UI. |