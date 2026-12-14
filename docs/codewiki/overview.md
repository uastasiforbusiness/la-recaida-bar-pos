# UASTASI Repository Overview

UASTASI is the **La Recaída Bar Odoo 20 Point of Sale platform**. It combines a custom Odoo add-on suite with a containerized runtime, operational recovery scripts, audit and QA tooling, and a branded POS experience. The repository's purpose is to take the platform from deployment and configuration through daily restaurant service: administering POS terminals, enforcing workforce and service controls, coordinating kitchen fulfillment, tracking inventory consumption, and producing verifiable audit evidence. Audit and QA layers observe and verify business activity rather than owning or blocking sales logic.

## End-to-End Architecture

The platform is organized into a runtime/deployment substrate, a layered Odoo add-on platform, and an external verification layer. Odoo remains the application core and PostgreSQL the persistence layer; nginx provides TLS termination, virtual printers and a host-side USB bridge handle receipt and kitchen printing, and operational scripts repair or bootstrap POS state and backups.

```mermaid
flowchart TB
    subgraph CLIENTS["Clients"]
        BROWSER["Back-office and POS browser"]
        KDSSCREEN["KDS and pickup screens"]
        CUSTOMER["Customer display"]
    end

    subgraph RUNTIME["Runtime and deployment substrate"]
        PROXY["nginx TLS proxy"]
        ODOO["Odoo 20 runtime"]
        DB["PostgreSQL 16"]
        VP["Virtual ESC/POS printers"]
        BRIDGE["systemd ePOS USB bridge"]
        PHYS["USB POS80 printer"]
        BACKUP["Backup job"]
    end

    subgraph ADDONS["La Recaida add-on platform"]
        UIF["Web UI foundation and branding"]
        ADMIN["Administration and configuration"]
        SERVICE["Service operations and workforce"]
        FULFILL["Inventory and KDS fulfillment"]
        AUDIT["Audit and compliance"]
    end

    subgraph VERIFY["Verification"]
        QA["Playwright QA harness"]
        FINDINGS["audit_findings.json register"]
    end

    BROWSER --> PROXY
    KDSSCREEN --> PROXY
    CUSTOMER --> PROXY
    PROXY --> ODOO
    ODOO --> DB
    ODOO --> VP
    ODOO --> BRIDGE
    BRIDGE --> PHYS
    BACKUP --> DB
    BACKUP --> ODOO

    UIF --> ODOO
    ADMIN --> ODOO
    SERVICE --> ODOO
    FULFILL --> ODOO
    AUDIT --> ODOO

    ADMIN --> SERVICE
    ADMIN --> FULFILL
    ADMIN --> AUDIT
    SERVICE --> AUDIT
    FULFILL --> AUDIT

    QA --> ODOO
    FINDINGS -.-> AUDIT
```

During service, POS actions pass through workforce capability and manager-PIN checks, then drive order lifecycle, kitchen routing, inventory consumption, and audit recording. Administration and configuration supply activation gates, while inventory and KDS observe the same order-line lifecycle for different responsibilities: stock accuracy and kitchen fulfillment.

```mermaid
flowchart LR
    POSACTION["POS action or order line"] --> GUARD["Workforce capability and manager PIN guard"]
    GUARD -->|"allowed"| OPS["Service operations and order lifecycle"]
    ADMIN["Administration, configuration, and standard gates"] --> OPS
    ADMIN --> KDS
    OPS --> KDS["KDS routing and printer queue"]
    KDS --> PRINTER["ESC/POS printers"]
    OPS --> INV["Inventory consumption, waste, counts, and 86 availability"]
    KDS -->|"prep and consumption events"| INV
    INV --> STOCK["stock.move and stock.quant"]
    OPS --> AUDIT["Auditlog technical logs and hash-chained domain events"]
    INV --> AUDIT
    ADMIN --> AUDIT
```

## Core Module Documentation

| Module | Responsibility | Documentation |
| --- | --- | --- |
| Runtime Deployment and Operational Resilience | Docker Compose runtime, TLS proxy, secret/configuration bootstrap, backups, operational scripts, virtual printers, and USB printer bridge. | [Runtime Deployment and Operational Resilience](<runtime_deployment_and_operational_resilience.md>) |
| Audit, Compliance and Quality Assurance | Generic `auditlog` engine, La Recaída hash-chained audit events, reports and evidence packs, Playwright QA, and findings register. | [Audit, Compliance and Quality Assurance](<audit_compliance_and_quality_assurance.md>) |
| Web UI Foundation and POS Brand Experience | Backend dark mode, responsive web client, POS branding, shell, catalog, receipts, readable errors, and shared manager authority. | [Web UI Foundation and POS Brand Experience](<web_ui_foundation_and_pos_brand_experience.md>) |
| POS Administration and Configuration | In-POS manager console, configuration center, per-POS settings, backup/restore, menu scheduling, and `lr.pos.standard` activation gates. | [POS Administration and Configuration](<pos_administration_and_configuration.md>) |
| POS Service Operations and Workforce Controls | Reservations, floor state, split checks, notices, operation audit, employee roles, capabilities, PIN approvals, cash drawers, and session controls. | [POS Service Operations and Workforce Controls](<pos_service_operations_and_workforce_controls.md>) |
| Inventory Management and Kitchen Fulfillment | Recipe-based consumption, stock moves, waste, physical counts, 86 availability, KDS stations, line lifecycle, and persistent printer queues. | [Inventory Management and Kitchen Fulfillment](<inventory_management_and_kitchen_fulfillment.md>) |

## Build, Deployment and Test Summary

The project is deployed as an Odoo add-on set mounted into a containerized runtime. `setup.sh` provisions the environment, Odoo configuration, and TLS material; `docker-compose.yml` starts PostgreSQL, Odoo, the nginx proxy, virtual printers, and an optional development instance. The host-side USB printer bridge is packaged as a systemd service, while backups combine the PostgreSQL dump and Odoo filestore through operational scripts. Add-ons under `extra-addons` are loaded by Odoo, and the external Playwright suite in `qa/` verifies POS, KDS, inventory, employee, and money flows with guarded write behavior.

Deployment, recovery, printer, and backup procedures are documented in [Runtime Deployment and Operational Resilience](<runtime_deployment_and_operational_resilience.md>). Test execution and the findings register are covered in [Audit, Compliance and Quality Assurance](<audit_compliance_and_quality_assurance.md>).