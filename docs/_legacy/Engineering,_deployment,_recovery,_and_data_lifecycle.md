# Engineering, Deployment, Recovery, and Data Lifecycle

This module is the engineering and operational layer for the UASTASI / La Recaída Bar Odoo 20 POS repository. It covers the host-side deployment stack, developer tooling, database and filestore backups, recovery procedures, and the idempotent Odoo shell scripts used to seed, repair, and maintain data. It does not own the restaurant POS business logic; instead, it provides the lifecycle around the addons that implement it.

## Purpose

The module exists to make the POS environment reproducible, inspectable, recoverable, and maintainable:

- **Reproducible deployment** through `setup.sh`, `docker-compose.yml`, the custom Odoo entrypoint, and the nginx TLS proxy.
- **Safe inspection and quality checks** through `ruff`, `ty`, an allowlisted MCP/agent configuration, read-only database access, and a machine-readable audit backlog.
- **Backup and recovery** through two complementary paths: the in-app `auto_backup` addon and the host-level `scripts/backup_odoo.sh`.
- **Data lifecycle operations** through guarded, idempotent Odoo shell scripts for POS session recovery, configuration bootstrap, catalog maintenance, backfills, and host diagnostics.

## Architecture

```mermaid
flowchart TB
    subgraph HOST["Host and developer environment"]
        TOOL["Repository tooling and config<br/>ruff, ty, MCP allowlist, audit backlog"]
        BOOT["setup.sh<br/>generate .env, odoo.conf, TLS certs"]
        HOSTBK["scripts/backup_odoo.sh<br/>pg_dump and filestore archive"]
    end

    subgraph OPSLAYER["Operational layer"]
        OPS["Odoo operations and data scripts<br/>bootstrap, recovery, backfills, diagnostics"]
        AUTO["auto_backup addon<br/>scheduled in-app backup and retention"]
    end

    subgraph STACK["Docker Compose stack"]
        PROXY["proxy<br/>nginx TLS on 8443"]
        ODOO["odoo<br/>production database odoo_pos"]
        ODOODEV["odoo-dev<br/>staging database odoo_pos_staging"]
        DB["db<br/>PostgreSQL 16"]
        VP["virtual-printers<br/>ticket emulators"]
    end

    DEST[("Backup destination<br/>Odoo volume or remote SFTP")]
    HOSTDEST[("Host BACKUP_DIR<br/>dump and filestore pair")]

    TOOL -->|"read-only SQL via DBHub"| DB
    BOOT -->|"writes secrets and runtime config"| ODOO
    BOOT -->|"writes secrets and runtime config"| ODOODEV
    BOOT -->|"TLS certs"| PROXY
    PROXY -->|"HTTPS and WebSocket"| ODOO
    ODOO --> DB
    ODOODEV --> DB
    OPS -->|"odoo shell and docker exec"| ODOO
    OPS -->|"host diagnostics"| VP
    AUTO -->|"Odoo database dump API"| DB
    AUTO -->|"local folder or SFTP"| DEST
    HOSTBK -->|"pg_dump and filestore tar"| DB
    HOSTBK -->|"filestore archive"| ODOO
    HOSTBK --> HOSTDEST
    VP -->|"printing endpoints"| ODOO
```

The stack separates production (`odoo_pos`) from staging (`odoo_pos_staging`) while sharing the PostgreSQL service. Only the nginx proxy is exposed on the LAN HTTPS port; Odoo and the staging instance remain loopback-bound for local diagnosis. The backup design is intentionally dual-path: `auto_backup` provides in-app scheduling and optional SFTP shipping, while `backup_odoo.sh` produces a host-level dump and matching filestore archive.

```mermaid
flowchart LR
    A["Repository checkout"] --> B["setup.sh<br/>secrets, odoo.conf, TLS"]
    B --> C["docker compose up -d<br/>db, odoo, proxy, virtual-printers"]
    C --> D["Operational scripts<br/>bootstrap, backfills, repairs"]
    C --> E["auto_backup cron<br/>in-app backup"]
    C --> F["backup_odoo.sh<br/>host backup"]
    E --> G["Local volume or SFTP backup"]
    F --> H["Host BACKUP_DIR dump and filestore"]
    D --> C
    G --> I["Recovery: pg_restore and filestore restore"]
    H --> I
    I --> C
```

## Core Component Documentation

| Component | Documentation | Responsibility |
| --- | --- | --- |
| Repository tooling and config | [repository_tooling_and_config.md](Engineering,_deployment,_recovery,_and_data_lifecycle/repository_tooling_and_config.md) | Lint and type-check configuration, MCP/agent allowlist, read-only DB inspection, and the audit findings backlog. |
| Container deployment and bootstrap | [container_deployment_and_bootstrap.md](Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md) | Docker Compose topology, secret generation, Odoo configuration, entrypoint password injection, TLS proxy, host backup script, and upstream Odoo reference fetch. |
| Auto backup addon | [auto_backup_addon.md](Engineering,_deployment,_recovery,_and_data_lifecycle/auto_backup_addon.md) | In-app `db.backup` model, scheduled backup cron, local/SFTP destinations, retention cleanup, and chatter notifications. |
| Odoo operations and data scripts | [odoo_operations_and_data_scripts.md](Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts.md) | Guarded Odoo shell scripts for POS session recovery, bootstrap, data backfills, catalog maintenance, and host diagnostics. |

The operational scripts are further divided into:

- [POS session recovery and backfills](Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_pos_session_recovery.md)
- [La Recaída bootstrap](Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_la_recaida_bootstrap.md)
- [Catalog data maintenance](Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_catalog_data_maintenance.md)
- [Host diagnostics](Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_host_diagnostics.md)