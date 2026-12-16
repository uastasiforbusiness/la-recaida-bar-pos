# La Recaída Inventory Add-on (`la_recaida_inventory`)

> Module: `la_recaida_inventory` · Path: `extra-addons/la_recaida_inventory/` · Version `20.0.1.6.0` · Category *Point of Sale* · License LGPL-3

The `la_recaida_inventory` add-on provides recipe-based inventory control for the La Recaída restaurant POS. It defines recipes, versions and ingredient units; converts prepared POS lines into an idempotent consumption ledger backed by native `stock.move` records; tracks 86 causes and cascade/release behavior; records manual waste and physical counts; and exposes manager-gated POS console endpoints for inventory operations. It also bootstraps shared sequences, the virtual consumption location, security groups, scheduled jobs and audit rules.

A central design constraint is that inventory work is non-blocking: failures are logged and left retryable rather than stopping a KDS transition, POS write or payment.

## Architecture

```mermaid
flowchart TD
    STOCK["stock"]
    KDS["la_recaida_kds"]
    OPS["la_recaida_pos_ops"]
    ADMIN["la_recaida_pos_admin"]
    AUDIT["auditlog"]

    INV["la_recaida_inventory"]

    STOCK --> INV
    KDS --> INV
    OPS --> INV
    ADMIN --> INV
    AUDIT --> ADMIN

    INV --> REC["Recipes, versions and units"]
    INV --> CONS["Consumption ledger and 86 tracking"]
    INV --> COUNT["Counts, waste and stock adjustments"]
    INV --> POSINT["POS inventory integration"]
    INV --> BOOT["Bootstrap, security and audit rules"]
```

The main operational flow connects POS/KDS events to the consumption ledger and native stock machinery, while the console drives counts, waste and 86 actions:

```mermaid
flowchart LR
    KDS["KDS transition or line change"] --> LINE["pos.order.line"]
    LINE --> EVENT["lr.consume.event"]
    EVENT --> MOVE["stock.move"]
    EVENT --> WASTE["lr.waste"]
    EVENT --> R86["lr.inventory.86 and available_in_pos"]

    CONSOLE["POS inventory console"] --> CFG["pos.config RPC"]
    CFG --> COUNT["lr.inventory.count"]
    CFG --> WASTE
    CFG --> R86
    COUNT --> QUANT["stock.quant adjustment"]
```

## Core component documentation

- [Addon bootstrap and audit configuration](la_recaida_inventory_addon/addon_bootstrap_and_audit_configuration.md) — module registration, dependency order, sequences, shared consumption location, security, crons and idempotent audit-rule setup.
- [Inventory consumption and 86 tracking](la_recaida_inventory_addon/inventory_consumption_and_86_tracking.md) — `lr.consume.event`, recipe snapshots, consumption idempotency, reversal/waste flows and `lr.inventory.86` cascade/release logic.
- [Inventory counting, waste and stock adjustments](la_recaida_inventory_addon/inventory_counting_waste_and_stock_adjustments.md) — physical count sheets, manual and derived waste, stock adjustments and count-apply guards.
- [Inventory recipes, catalog and units](la_recaida_inventory_addon/inventory_recipes_catalog_and_units.md) — recipe and version lifecycle, ingredient lines, costing/margin fields and UoM compatibility helpers.
- [POS inventory integration](la_recaida_inventory_addon/pos_inventory_integration.md) — POS line hooks, order cancellation handling, `pos.config` console API and split-check consumption rebalancing.