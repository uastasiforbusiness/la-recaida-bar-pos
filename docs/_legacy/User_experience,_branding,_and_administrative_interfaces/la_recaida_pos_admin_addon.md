# La Recaída POS Admin (`la_recaida_pos_admin`)

## Purpose

`la_recaida_pos_admin` is the POS administration addon for La Recaída Bar (version `20.0.1.7.0`). It provides the manager-facing administration console and inventory screen inside the Point of Sale, while also serving a tokenized public customer display.

The addon extends existing POS records instead of creating a separate management application: it adds deposit controls to `pos.session`, automatic 86/minimum-stock behavior to `product.template` and `pos.order`, and a server-side RPC surface on `pos.config`. The browser never writes business state directly; all frontend operations call guarded RPC methods that validate permissions and ownership before reading or writing data.

## Architecture

```mermaid
flowchart TD
    subgraph Client["POS OWL client"]
        Admin["LrAdminScreen manager console"]
        Inv["LrInventoryScreen inventory"]
    end

    subgraph Addon["la_recaida_pos_admin"]
        API["pos.config console RPC surface"]
        Domain["Domain extensions: session deposits, 86 thresholds, paid-order hook, audit bootstrap"]
        Display["LrCustomerDisplay public controller"]
    end

    subgraph Dependencies["Dependent addons and core models"]
        Deps["branding, pos_config, employees, KDS, ops, audit, auditlog"]
        Stock["stock.quant and inventory operations"]
        PosCore["pos.config, pos.session, pos.order"]
    end

    Admin -->|"RPC calls"| API
    Inv -->|"RPC calls"| API
    API --> Domain
    API --> Deps
    API --> Stock
    Domain --> Deps
    Display -->|"reads access token and draft orders"| PosCore
```

The two OWL screens are injected into the POS single-page application and use `pos.config` RPC methods for their data and writes. The backend also registers scheduled automatic-86 recomputation and install/upgrade hooks for audit-rule bootstrapping.

### Request and permission flow

```mermaid
sequenceDiagram
    participant User as Operator
    participant Screen as POS OWL screen
    participant API as pos.config RPC
    participant Model as Models and dependent addons

    User->>Screen: Open console or inventory
    Screen->>API: lr_admin_access(config_id)
    API-->>Screen: can_access, can_view, can_manage
    alt can_view is false
        Screen->>Screen: stop rendering
    else access allowed
        Screen->>API: load snapshot or tab data
        API->>Model: validate tier and read or write
        Model-->>API: data or error
        API-->>Screen: JSON payload
        Screen->>Screen: refresh state and show toast
    end
```

Permissions are enforced server-side through manager, viewer, POS-user, and auditor tiers. Company ownership and payload shape are revalidated on write operations, while the client uses the permission flags only to show or hide controls.

## Runtime responsibilities

- **Manager console and inventory screens:** expose POS administration, reports and Z cut, terminal settings, system telemetry, cash-drawer controls, stock visibility, 86 toggles, waste logging, and physical counts.
- **Session deposit controls:** store deposit bookkeeping on closed sessions and enforce closure immutability through the sanctioned deposit path.
- **Automatic 86 loop:** recomputes product availability from minimum-stock thresholds on a five-minute cron, paid/done orders, and relevant inventory writes, without reverting manual 86 overrides.
- **Audit bootstrap:** idempotently creates or links POS audit rules during installation and upgrade.
- **Customer display:** exposes read-only public endpoints for the current draft ticket, authenticated by `pos.config.access_token`; the page polls every five seconds and renders values safely with server-side escaping and client-side `textContent` writes.

## Core component documentation

| Component | Documentation | Responsibility |
| --- | --- | --- |
| Backend models | [POS admin backend models](la_recaida_pos_admin_addon/pos_admin_backend_models.md) | `pos.config` RPC surface, session deposits, 86 thresholds and recomputation, audit-rule bootstrap, and server-side security. |
| Frontend screens | [POS admin frontend screens](la_recaida_pos_admin_addon/pos_admin_frontend_screens.md) | `LrAdminScreen` and `LrInventoryScreen` OWL components, tab loading, RPC orchestration, dialogs, exports, and printing. |
| Customer display | [Customer display controller](la_recaida_pos_admin_addon/customer_display_controller.md) | Public read-only HTML and JSON endpoints for the current draft ticket, token validation, payload contract, and XSS/CSRF controls. |

The addon depends on La Recaída branding, POS configuration, employees, KDS, POS operations, audit, and `auditlog`, plus Odoo `stock` and `point_of_sale`. Its frontend screens consume the backend RPC surface, and the customer display reads the POS configuration and draft-order data exposed by the same domain model.