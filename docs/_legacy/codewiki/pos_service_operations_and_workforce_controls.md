# POS Service Operations and Workforce Controls

This module groups the Odoo 20 add-ons that control day-to-day POS service execution and the workforce rules behind it. `la_recaida_pos_ops` owns table reservations, floor state, order lifecycle and service timing, server-first split checks, governed deletion of sent lines, POS notice logging, and the audited operation log. `la_recaida_employees` owns employee identity, POS roles and capabilities, manager PIN approval, cash drawers, session controls, and server-side guards for orders, payments, discounts, refunds, and deletion. Together they provide an operational layer whose permissions are enforced server-side and whose sensitive changes are traceable.

## Architecture

```mermaid
flowchart TB
    subgraph SERVICE["Service operations"]
        OPS_UI["POS frontend<br/>floor plan, reservations, split check, notices"]
        OPS["la_recaida_pos_ops<br/>orders, floor state, split checks, notices, operation audit"]
    end

    subgraph WORKFORCE["Workforce controls"]
        EMP_UI["Employee POS frontend<br/>Personal screen, approval and cash drawer UI"]
        EMP["la_recaida_employees<br/>roles, capabilities, PIN approval, POS guards"]
    end

    subgraph CORE["Odoo core"]
        CORE_POS["point_of_sale and pos_restaurant<br/>pos.order, pos.session, restaurant.table"]
        CORE_HR["hr, hr_attendance and pos_hr"]
    end

    subgraph RELATED["Related La Recaida add-ons"]
        BRAND["la_recaida_branding<br/>manager authority and shared UI"]
        KDS["la_recaida_kds<br/>KDS line metadata"]
        CFG["la_recaida_pos_config<br/>configuration and access guard"]
        CONSUMERS["la_recaida_audit and la_recaida_inventory<br/>operation-log consumers"]
    end

    OPS_UI --> OPS
    EMP_UI --> EMP
    OPS -->|"delegates capability and PIN approval checks"| EMP
    OPS --> BRAND
    OPS --> KDS
    OPS --> CFG
    EMP --> BRAND
    EMP --> CFG
    OPS --> CORE_POS
    EMP --> CORE_POS
    EMP --> CORE_HR
    OPS -->|"audit trail"| CONSUMERS
    EMP -->|"override and audit records when available"| CONSUMERS
```

Service operations consumes employee capabilities, actor resolution, and manager PIN approvals rather than reimplementing authorization. `la_recaida_branding` remains the authority for manager identity and shared POS UI behavior, while `la_recaida_kds` supplies the line metadata needed to preserve kitchen-ticket state during split and copy operations. `lr.pos.operation` is the shared audit spine consumed by audit and inventory add-ons.

```mermaid
flowchart LR
    ACTION["POS action<br/>order, payment, discount, refund, cash, session close"]
    ACTOR["Resolve authenticated employee<br/>_lr_actor_employee"]
    CAP{"Capability granted on server?<br/>_lr_has_capability"}
    PIN{"Valid manager PIN and reason?"}
    LOG["Record operation or override"]
    ALLOW["Allow action"]
    DENY["Raise AccessError<br/>fail-closed"]

    ACTION --> ACTOR
    ACTOR --> CAP
    CAP -->|"yes"| ALLOW
    CAP -->|"no"| PIN
    PIN -->|"yes"| LOG
    LOG --> ALLOW
    PIN -->|"no"| DENY
```

## Core components and references

- [La Recaída POS Ops Addon](<pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md>) — service operations implementation: reservations and floor state, order lifecycle and service clock, split-check RPCs, sent-line deletion, notice logging, and the operation audit model.
- [La Recaída Employees Addon](<pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md>) — workforce identity and enforcement: employee master data, POS roles and capability matrix, manager PIN approval with throttling, order/session/cash-drawer guards, and employee POS frontend.

Each add-on document links to its detailed component references for individual submodules and operational flows.