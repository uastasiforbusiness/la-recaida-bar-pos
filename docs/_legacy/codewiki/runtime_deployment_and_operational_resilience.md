# Runtime Deployment and Operational Resilience

This module owns the **deployment substrate and operational recovery layer** for the La Recaída Bar Odoo 20 + Point of Sale stack. It covers the Docker Compose runtime, TLS reverse proxy, Odoo runtime configuration and secret injection, bootstrap and backup jobs, printer emulation and host-side USB printer bridge, operational repair/bootstrap scripts, and the optional OCA auto-backup add-on.

Its purpose is to take the deployment from a clean checkout to a running, TLS-protected, backed-up and observable POS environment, while providing safe operational paths for repairing POS state, bootstrapping La Recaída data, configuring printers, and recovering from routine failures.

## Architecture

```mermaid
flowchart TD
    subgraph ORCH["Deployment and operations entry points"]
        SETUP["setup.sh"]
        COMPOSE["docker-compose.yml"]
        SCRIPTS["Operational Scripts"]
        BACKUP["scripts/backup_odoo.sh"]
        AUTO["auto_backup add-on"]
    end

    subgraph RUNTIME["Docker Compose runtime"]
        PROXY["proxy nginx :8443"]
        ODOO["odoo :8069"]
        DEV["odoo-dev :8070"]
        DB["db postgres:16"]
        VP["virtual-printers :9100-9103"]
    end

    BRIDGE["systemd lr-epos-bridge :9200"]
    PRINTER["USB POS80 printer /dev/lr-pos80"]

    SETUP -->|"generates .env, odoo.conf and TLS certs"| COMPOSE
    COMPOSE --> PROXY
    COMPOSE --> ODOO
    COMPOSE --> DEV
    COMPOSE --> DB
    COMPOSE --> VP
    PROXY -->|"TLS termination"| ODOO
    ODOO -->|"psycopg"| DB
    DEV -->|"psycopg"| DB
    SCRIPTS -->|"odoo shell or standalone"| ODOO
    SCRIPTS -->|"emulator service"| VP
    ODOO -->|"ESC/POS TCP and ePOS HTTP"| VP
    ODOO -->|"ePOS HTTP"| BRIDGE
    BRIDGE -->|"ESC/POS"| PRINTER
    BACKUP -->|"pg_dump and filestore archive"| DB
    BACKUP -->|"completion marker"| ODOO
    AUTO -.->|"optional, currently not installed"| ODOO
```

The deployment is split between declarative runtime configuration and procedural operational tooling. `setup.sh` generates secrets, Odoo configuration and self-signed TLS certificates; Docker Compose then runs PostgreSQL, Odoo, nginx, the optional development instance and the virtual-printer emulator service. The host-side USB bridge runs outside Docker through systemd so the physical printer remains isolated from container lifecycle events.

```mermaid
flowchart LR
    OP["Operator"] -->|"DRY_RUN audit or CONFIRM_DESTRUCTIVE=1 write"| SCRIPTS["Operational Scripts"]
    SCRIPTS -->|"repair, bootstrap, backfill"| ORM["Odoo 20 ORM"]
    ORM --> DB["PostgreSQL"]
    DB -->|"pg_dump"| BACKUP["backup_odoo.sh"]
    ODOO["Odoo container"] -->|"filestore tar"| BACKUP
    BACKUP -->|"archive and retention"| STORE["Backup directory"]
    BACKUP -->|"writes la_recaida.backup.last"| ORM
```

Operational scripts follow a safety protocol: `DRY_RUN=1` audits without writes, `CONFIRM_DESTRUCTIVE=1` enables mutating scripts, and additional guards protect open POS sessions and existing values. Backups combine a `pg_dump` custom-format database dump with the Odoo filestore and record the last successful run in `ir.config_parameter`.

## Core Components

- [Runtime Deployment Configuration](<runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md>) — Docker Compose topology, `setup.sh`, Odoo entrypoint and configuration, nginx TLS proxy, backup script, reference source mirror, systemd USB bridge unit, quality gates and operational runbook.
- [Operational Scripts](<runtime_deployment_and_operational_resilience/operational_scripts.md>) — ORM-based POS/session fixes, La Recaída bootstrap and backfill, virtual printer emulators, and the ePOS-to-ESC/POS USB bridge.
- [Auto Backup Add-On](<runtime_deployment_and_operational_resilience/auto_backup_addon.md>) — vendored OCA `auto_backup` module for optional in-app backups; currently not installed because its Python dependencies are absent from the stock `odoo:20.0` image, so `scripts/backup_odoo.sh` remains the production backup mechanism.