# POS Administration and Configuration

`pos_administration_and_configuration` groups the La Recaída add-ons that centralize point-of-sale administration, configuration, and activation rules. The domain provides an in-POS manager console and inventory screen backed by a guarded RPC facade, a back-office configuration center with settings, menu scheduling, backup/restore, and write guards, and a shared `lr.pos.standard` record that propagates operation toggles into every assigned `pos.config`.

These add-ons are deliberately layered: browser screens send RPC intent, server-side code enforces permissions and company ownership, and shared POS services such as branding, operations, inventory, employees, KDS, and audit logging provide the underlying capabilities.

## Architecture

```mermaid
flowchart TB
    subgraph PAC["pos_administration_and_configuration"]
        Admin["la_recaida_pos_admin: in-POS console, RPC facade, customer display, audit rules"]
        Config["la_recaida_pos_config: settings center, menu scheduling, access guard, backup/restore"]
        Standard["la_recaida_pos_standard: lr.pos.standard activation toggles"]
    end

    subgraph Shared["Shared La Recaida POS services"]
        Branding["la_recaida_branding: POS manager authority and theme"]
        Ops["la_recaida_pos_ops: split checks and reservations"]
        Inventory["la_recaida_inventory: 86, waste, counts"]
        Employees["la_recaida_employees: drawers and roles"]
        KDS["la_recaida_kds: KDS printers and prep state"]
        Auditlog["auditlog: rule engine and logs"]
    end

    Core["Odoo POS models: pos.config, pos.session, pos.order, product.template"]

    Admin -->|"guarded RPC and model extensions"| Core
    Admin -->|"roles, inventory, operations, employees, KDS"| Branding
    Admin --> Inventory
    Admin --> Ops
    Admin --> Employees
    Admin --> KDS
    Admin -->|"audit rule reconciliation"| Auditlog
    Config -->|"settings, guards and menu data"| Core
    Config -->|"backup/restore API"| Admin
    Config --> Branding
    Config --> KDS
    Config --> Employees
    Standard -->|"writes mapped pos.config fields"| Core
    Standard -->|"live gates"| Ops
    Standard -->|"live gates"| KDS
    Standard --> Admin
```

```mermaid
flowchart LR
    Std["lr.pos.standard toggles"] --> Apply["PosConfig._lr_apply_standard"]
    Apply --> Mapped["Mapped pos.config fields: split checks, 86, theme, tips"]
    Apply --> Gate["_lr_standard_flag live gates"]
    Gate --> KDSGate["_kds_prep_ready"]
    Gate --> ResGate["lr_reservation_create"]
    UI["In-POS admin console"] --> RPC["Guarded pos.config RPC facade"]
    RPC --> Core["POS models and configuration"]
    RPC --> Backup["Configuration export/import"]
    Settings["Back-office settings center"] --> Backup
    Backup --> Core
    Mapped --> Core
    KDSGate --> KDS["la_recaida_kds"]
    ResGate --> Ops["la_recaida_pos_ops"]
```

## Core components and references

| Add-on | Responsibility | Documentation |
| --- | --- | --- |
| `la_recaida_pos_admin` | In-POS manager console and inventory screen backed by a guarded server-side RPC facade; public customer display controller; audit-rule reconciliation against `auditlog`. | [la_recaida_pos_admin_addon](<pos_administration_and_configuration/la_recaida_pos_admin_addon.md>) |
| `la_recaida_pos_config` | Back-office settings center, per-POS opening checklist, JSON configuration backup/restore, time-boxed POS menu scheduling, and access/write guards on POS configuration. | [la_recaida_pos_config_addon](<pos_administration_and_configuration/la_recaida_pos_config_addon.md>) |
| `la_recaida_pos_standard` | Activation core built on `lr.pos.standard`; propagates six operation toggles into assigned `pos.config` records and enforces live gates for KDS and reservations. | [la_recaida_pos_standard_addon](<pos_administration_and_configuration/la_recaida_pos_standard_addon.md>) |

The administration and configuration add-ons share configuration field lists, checklist parameter keys, and the JSON export/import workflow. `la_recaida_pos_standard` is loaded last in this group and uses the other add-ons as its activation target and dependency layer.