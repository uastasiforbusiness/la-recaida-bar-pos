# Workforce and Inventory Resource Controls

## Purpose

The `Workforce_and_inventory_resource_controls` module groups the La Recaída add-ons that govern two operational resource domains for the restaurant POS: **people** and **stock**.

- `la_recaida_employees` makes POS permissions attributable to an employee rather than only to a shared Odoo user. It provides employee roles and capability flags, manager-PIN approvals, server-side enforcement on orders, order lines, sessions and cash drawers, employee directory and scheduling tools, and OWL frontend components for actor attribution and supervised operations.
- `la_recaida_inventory` provides recipe-based inventory control. It defines recipes, versions and ingredient units; converts prepared POS lines and KDS events into an idempotent consumption ledger backed by native `stock.move` records; tracks 86 causes; records waste and physical counts; and exposes manager-gated POS inventory console operations.

The two add-ons operate around shared POS and KDS activity. Employee capabilities guard who may modify POS resources, while inventory consumption records what stock those operations consume. Inventory processing is intentionally non-blocking: failures are logged and left retryable rather than stopping a POS write, payment or KDS transition.

## Architecture

At the domain level, the add-ons integrate with Odoo HR, POS and stock services, and with neighbouring La Recaída add-ons for operations, administration, auditing, configuration and kitchen fulfilment.

```mermaid
flowchart TB
    subgraph DOMAIN["Workforce and inventory resource controls"]
        EMP["la_recaida_employees - employee capabilities and POS enforcement"]
        INV["la_recaida_inventory - recipes, consumption and stock control"]
    end

    subgraph DEPENDENCIES["Odoo and La Recaída dependencies"]
        HR["hr, hr_attendance and pos_hr"]
        POS["point_of_sale"]
        BRAND["la_recaida_branding"]
        STOCK["stock"]
        KDS["la_recaida_kds"]
    end

    subgraph NEIGHBORS["Neighbouring La Recaída add-ons"]
        OPS["la_recaida_pos_ops"]
        ADMIN["la_recaida_pos_admin"]
        AUDIT["la_recaida_audit and auditlog"]
        CFG["la_recaida_pos_config"]
    end

    HR --> EMP
    POS --> EMP
    BRAND --> EMP
    EMP -->|"approval trail"| OPS
    EMP -->|"drawer and audit events"| AUDIT
    ADMIN -->|"console and directory RPCs"| EMP
    CFG -->|"configuration serialization"| EMP

    STOCK --> INV
    KDS --> INV
    OPS --> INV
    ADMIN --> INV
    INV -->|"stock.move and stock.quant"| STOCK
```

At runtime, POS requests pass through employee capability guards before the operation is committed. Order, line and KDS events then feed the inventory consumption layer, which records stock movements idempotently.

```mermaid
sequenceDiagram
    participant UI as POS or KDS client
    participant MODEL as POS models
    participant GUARD as Employee capability guards
    participant INV as Inventory consumption layer
    participant STOCK as Native stock

    UI->>MODEL: create or modify order, line, session or cash drawer
    MODEL->>GUARD: resolve actor and check capability
    alt capability missing
        GUARD-->>MODEL: manager PIN approval or AccessError
    end
    MODEL-->>UI: guarded operation result
    UI->>INV: order, line or KDS transition event
    INV->>STOCK: idempotent stock.move consumption
    Note over INV,STOCK: Inventory failures are logged and retryable#59; POS and KDS transitions are not blocked.
```

## Core components documentation

| Core component | Documentation | Main responsibility |
|---|---|---|
| `la_recaida_employees` | [La Recaída Employees add-on overview](<Workforce_and_inventory_resource_controls/la_recaida_employees_addon.md>) | Employee capability model, manager-PIN approvals, POS guards, cash drawer and session controls, employee directory, attendance, overtime and shift scheduling, and POS frontend components. |
| `la_recaida_inventory` | [La Recaída Inventory add-on overview](<Workforce_and_inventory_resource_controls/la_recaida_inventory_addon.md>) | Recipes and units, consumption ledger, 86 tracking, counts, waste and stock adjustments, POS inventory integration, and bootstrap/security configuration. |