# Inventory Management and Kitchen Fulfillment Overview

The `inventory_management_and_kitchen_fulfillment` area groups the two Odoo add-ons that connect POS and kitchen execution with stock consumption and order fulfillment: **`la_recaida_inventory`** and **`la_recaida_kds`**.

`la_recaida_inventory` integrates POS and kitchen activity with Odoo’s native stock ledger. It provides versioned recipe-based consumption, consumption events materialized as `stock.move` records, waste tracking, physical inventory counts, 86 availability controls, POS inventory console operations, and idempotent audit-rule provisioning. Inventory failures are handled so they do not block preparation or checkout.

`la_recaida_kds` provides the Kitchen Display System for the **Barra** and **Cocina** stations. It routes POS order lines to stations, manages the line lifecycle from *por preparar* to *entregado*, exposes live station and customer pickup screens, and prints ESC/POS comandas through a persistent printer queue that tolerates printer outages without blocking the POS.

Together, the two add-ons cover the operational path from a POS order line to kitchen fulfillment and inventory consumption, while keeping KDS state, stock movements, waste, counts, and availability independently auditable and recoverable.

## Architecture

```mermaid
flowchart LR
    subgraph SERVICE["POS and service operations"]
        ORDER["pos.order / pos.order.line"]
        OPS["la_recaida_pos_ops"]
    end

    subgraph KDS["la_recaida_kds"]
        BOARD["KDS station board and pickup screens"]
        LIFECYCLE["Line lifecycle and station routing"]
        PRINT["Printer queue and ESC/POS output"]
    end

    subgraph INV["la_recaida_inventory"]
        POSINT["POS inventory integration"]
        RECIPE["Recipe consumption and stock integration"]
        CONTROL["Inventory control and availability"]
        AUDITCFG["Inventory audit rule configuration"]
    end

    subgraph CORE["Native and shared layers"]
        STOCK["stock.move / stock.quant / stock.location"]
        AUDITLOG["auditlog.rule / auditlog.log"]
        PRINTER["TCP printers on port 9100"]
    end

    ORDER --> OPS
    ORDER --> LIFECYCLE
    LIFECYCLE --> BOARD
    LIFECYCLE --> PRINT
    PRINT --> PRINTER
    ORDER --> POSINT
    LIFECYCLE --> POSINT
    POSINT --> RECIPE
    POSINT --> CONTROL
    RECIPE --> STOCK
    CONTROL --> STOCK
    RECIPE --> AUDITLOG
    CONTROL --> AUDITLOG
    AUDITCFG --> AUDITLOG
```

### Fulfillment and Consumption Flow

```mermaid
flowchart LR
    POSLINE["POS order line lifecycle"] --> KDSLIFE["KDS station routing and state"]
    KDSLIFE --> TICKET["KDS board and ESC/POS printer queue"]
    POSLINE --> INVINT["POS inventory integration"]
    INVINT --> RECIPE["Recipe snapshot and lr.consume.event"]
    RECIPE --> MOVE["stock.move / lr.waste"]
    INVINT --> CONSOLE["POS inventory console RPCs"]
    CONSOLE --> COUNT["Physical counts and stock.quant"]
    CONSOLE --> CAUSE["86 causes and availability"]
```

The KDS and inventory layers observe the same `pos.order.line` lifecycle but serve different responsibilities. KDS owns station routing, preparation state, boards, pickup displays, and printed comandas. Inventory translates order, KDS, and console events into recipe consumption, stock movements, waste records, counts, and availability changes. KDS printing is post-commit and failure-tolerant; inventory operations are designed to remain observable and non-blocking for the POS.

## Core Components

| Component | Documentation | Scope |
|---|---|---|
| **La Recaída Inventory Add-on** | [La Recaída Inventory Add-on](<inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon.md>) | Recipe definitions and versioning, consumption events, stock integration, product costing, waste, physical counts, 86 causes, POS inventory integration, and audit-rule configuration. |
| **La Recaída KDS Add-on** | [La Recaída KDS Add-on](<inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md>) | KDS board and HTTP surface, station routing and line lifecycle, pickup screen, ESC/POS ticket rendering, persistent printer queue, retry/backoff, and security controls. |