# UASTASI Repository Overview

## Purpose

**UASTASI** documents the La Recaída Bar Odoo 20 POS repository: a restaurant point-of-sale platform built from Odoo addons, host-side deployment tooling, peripheral printing bridges, and operational scripts. The repository covers POS configuration and service operations, kitchen fulfillment and printing, branding and administrative interfaces, employee and inventory controls, audit capture and reporting, and the engineering lifecycle required to deploy, back up, recover, and maintain the system.

## End-to-End Architecture

```mermaid
flowchart TB
    subgraph SURFACES["Operator and customer surfaces"]
        POSUI["POS terminals"]
        KDSVIEW["KDS tablets and pickup TV"]
        BACKEND["Odoo backend and manager console"]
        CUST["Customer display"]
    end

    subgraph PLATFORM["UASTASI platform modules in Odoo 20"]
        CORE["Core Odoo POS, stock and HR"]
        UX["UX, branding and administrative interfaces"]
        POSOPS["Restaurant POS configuration and service operations"]
        KDS["Kitchen fulfillment and peripheral printing addon"]
        RES["Workforce and inventory resource controls"]
        AUD["Audit capture, reporting and compliance"]
    end

    subgraph OPS["Engineering, deployment and recovery"]
        DEP["Docker Compose stack, nginx proxy and setup.sh"]
        SCR["Odoo operations and data scripts"]
        BK["auto_backup and host backup script"]
    end

    subgraph PHYS["Printing and peripheral layer"]
        PRN["Bar and kitchen Ethernet ESC/POS printers"]
        USB["ePOS-to-USB bridge and POS80 printer"]
        VIRT["Virtual printers for QA"]
    end

    DB[("PostgreSQL and Odoo filestore")]

    POSUI -->|"orders, payments and cash operations"| UX
    BACKEND -->|"backend and manager workflows"| UX
    CUST -->|"tokenized display requests"| UX
    KDSVIEW -->|"board and pickup screens"| KDS

    UX -->|"POS shell, guarded RPC and admin hooks"| POSOPS
    POSOPS -->|"service events and operations"| AUD
    POSOPS -->|"configuration and service facts"| RES
    POSOPS --> CORE
    RES -->|"employee guards and stock movements"| CORE
    KDS -->|"order lines, courses and fulfillment state"| CORE
    KDS -->|"comanda print jobs"| PRN
    KDS -.->|"QA emulation"| VIRT
    POSUI -->|"receipt ePOS requests"| USB
    USB -.->|"QA emulation"| VIRT
    RES --> AUD
    UX --> AUD
    AUD -->|"read-only reports and dashboards"| CORE
    CORE --> DB
    DEP -->|"runs and proxies"| CORE
    DEP -->|"database service"| DB
    SCR -->|"bootstrap, repair and inspect"| CORE
    BK -->|"database dump and filestore archive"| DB
```

The architecture separates client surfaces, Odoo business addons, the engineering/deployment layer, and peripheral printing. The audit layer observes POS, workforce, inventory, and administrative activity, while printing is split between the KDS comanda path and the ePOS-to-USB receipt path.

## Core Module Documentation

| Module | Documentation | Responsibility |
| --- | --- | --- |
| Engineering, Deployment, Recovery, and Data Lifecycle | [Engineering, Deployment, Recovery, and Data Lifecycle](<Engineering,_deployment,_recovery,_and_data_lifecycle.md>) | Deployment stack, tooling, backups, recovery, and Odoo shell data-maintenance scripts. |
| Audit Capture, Reporting, and Compliance | [Audit Capture, Reporting, and Compliance](<Audit_capture,_reporting,_and_compliance.md>) | Generic ORM audit engine and restaurant-specific immutable audit events, reporting, dashboards, and exports. |
| Restaurant POS Configuration and Service Operations | [Restaurant POS Configuration and Service Operations](<Restaurant_POS_configuration_and_service_operations.md>) | Terminal configuration, venue standard propagation, reservations, tables, split checks, notices, and audited service operations. |
| Kitchen Fulfillment and Peripheral Printing | [Kitchen Fulfillment and Peripheral Printing](<Kitchen_fulfillment_and_peripheral_printing.md>) | KDS boards, comanda state and printing queues, ePOS-to-USB bridge, and virtual printers. |
| User Experience, Branding, and Administrative Interfaces | [User Experience, Branding, and Administrative Interfaces](<User_experience,_branding,_and_administrative_interfaces.md>) | Dark mode, responsive backend, La Recaída POS branding, manager console, inventory screen, and customer display. |
| Workforce and Inventory Resource Controls | [Workforce and Inventory Resource Controls](<Workforce_and_inventory_resource_controls.md>) | Employee capabilities, PIN approvals, POS guards, recipes, consumption tracking, 86 handling, waste, and counts. |

## How It Is Built and Run

The repository is deployed as a Docker Compose stack containing PostgreSQL, production and staging Odoo instances, an nginx TLS proxy, and virtual printer services. `setup.sh` generates secrets, Odoo configuration, and TLS certificates; custom addons are loaded from `extra-addons/`; and operational scripts handle bootstrap, repair, data maintenance, backups, and diagnostics. QA/browser scripts and lint/type-check tooling are kept alongside the repository, while the ePOS bridge is packaged as a systemd service. Backup and recovery use two complementary paths: the in-app `auto_backup` addon and the host-level `scripts/backup_odoo.sh` dump plus filestore archive.

```mermaid
flowchart LR
    SRC["Repository checkout"] --> BOOT["setup.sh: secrets, odoo.conf and TLS certs"]
    BOOT --> STACK["docker compose up -d: db, odoo, odoo-dev, proxy, virtual-printers"]
    STACK --> ADDONS["Custom addons under extra-addons and operational scripts"]
    STACK --> QA["QA scripts and lint/type-check tooling"]
    STACK --> INAPP["auto_backup scheduled in-app backup"]
    STACK --> HOST["scripts/backup_odoo.sh host backup"]
    INAPP --> B1["Local volume or SFTP destination"]
    HOST --> B2["Host BACKUP_DIR with pg_dump and filestore archive"]
    B1 --> REC["Recovery: restore database and filestore"]
    B2 --> REC
    REC --> STACK
```

Detailed deployment, tooling, backup, and recovery procedures are covered in [Container Deployment and Bootstrap](<Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md>), [Repository Tooling and Configuration](<Engineering,_deployment,_recovery,_and_data_lifecycle/repository_tooling_and_config.md>), and [Auto Backup Addon](<Engineering,_deployment,_recovery,_and_data_lifecycle/auto_backup_addon.md>).