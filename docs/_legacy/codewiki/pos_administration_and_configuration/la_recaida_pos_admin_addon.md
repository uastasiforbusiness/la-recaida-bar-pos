# la_recaida_pos_admin_addon

`la_recaida_pos_admin` is the POS administration add-on for La Recaída. It exposes an in-POS manager console and inventory screen, backed by a guarded server-side RPC facade over POS models, and also provides the public customer display controller plus audit-rule reconciliation against the `auditlog` addon.

The module is intentionally layered: browser components only send RPC intent, while permissions, company ownership, validation and writes are resolved server-side. It integrates with branding, POS configuration, inventory, employees, KDS, POS operations and audit logging add-ons.

## Architecture

```mermaid
flowchart TB
    subgraph Browser["POS Client - OWL"]
        Admin["LrAdminScreen manager console"]
        Inventory["LrInventoryScreen inventory screen"]
        CustomerPage["Customer display browser page"]
    end

    subgraph AdminAddon["Odoo server - la_recaida_pos_admin"]
        Controller["LrCustomerDisplay HTTP and JSON-RPC controller"]
        Frontend["OWL templates and CSS assets"]
        RPC["pos.config RPC facade and guards"]
        Models["Inherited models: pos.config, pos.session, pos.order, product.template"]
        AuditRules["auditlog.rule reconciliation"]
    end

    subgraph Integrations["Related add-ons and services"]
        Branding["la_recaida_branding roles and errors"]
        PosConfig["la_recaida_pos_config config export and CHECK_PARAMS"]
        PosOps["la_recaida_pos_ops reservations and split checks"]
        PosInventory["la_recaida_inventory 86 cascade, waste, counts"]
        Employees["la_recaida_employees drawers and roles"]
        KDS["la_recaida_kds printers"]
        Auditlog["auditlog rule engine and logs"]
    end

    Admin -->|"orm.call"| RPC
    Inventory -->|"orm.call"| RPC
    Frontend --> Admin
    Frontend --> Inventory
    CustomerPage -->|"GET page and polling"| Controller
    Controller -->|"token-checked draft order reads"| Models
    RPC --> Models
    RPC --> Branding
    RPC --> PosConfig
    RPC --> PosOps
    RPC --> PosInventory
    RPC --> Employees
    RPC --> KDS
    AuditRules --> Auditlog
    AuditRules --> Models
```

```mermaid
sequenceDiagram
    participant UI as LrAdminScreen / LrInventoryScreen
    participant RPC as pos.config RPC facade
    participant Guard as Permission and company guards
    participant ORM as POS models and related add-ons

    UI->>RPC: orm.call(lr_admin_access, config_id)
    RPC->>Guard: resolve viewer, manager and company
    Guard-->>RPC: allowed or AccessError
    RPC-->>UI: can_access, can_view, can_manage

    UI->>RPC: orm.call(lr_admin_snapshot, config_id)
    RPC->>Guard: enforce viewer permission
    Guard-->>RPC: allowed
    RPC->>ORM: read snapshot and operational data
    ORM-->>RPC: JSON-ready data
    RPC-->>UI: response payload
```

The customer display is also public by design: its route validates the per-POS `access_token` before using `sudo()` reads, and its page polls for the current draft order without exposing write operations.

## Core components

- [pos_admin_core_models.md](la_recaida_pos_admin_addon/pos_admin_core_models.md) — server-side model extensions and `pos.config` RPC methods for permissions, snapshots, reports, configuration, inventory/86 control, deposits and draw operations.
- [pos_admin_frontend_screens.md](la_recaida_pos_admin_addon/pos_admin_frontend_screens.md) — the `LrAdminScreen` and `LrInventoryScreen` OWL components, their tab structure, RPC contract and in-POS workflows.
- [audit_rule_configuration.md](la_recaida_pos_admin_addon/audit_rule_configuration.md) — declarative `auditlog.rule` catalogue and idempotent reconciliation for upgrades and restored databases.
- [customer_display_controller.md](la_recaida_pos_admin_addon/customer_display_controller.md) — public HTML/JSON-RPC customer display controller, token security model and draft-order payload.