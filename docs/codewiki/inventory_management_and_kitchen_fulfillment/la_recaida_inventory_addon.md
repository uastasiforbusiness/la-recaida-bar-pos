# La Recaída Inventory Add-on Overview

`la_recaida_inventory` is the inventory-management add-on for La Recaída. It connects POS and kitchen operations with Odoo's native stock ledger by adding recipe-based consumption, waste tracking, physical stock counts, and 86 availability controls. Its design keeps inventory work observable and recoverable while preventing stock failures from blocking preparation or checkout.

The add-on is versioned `20.0.1.6.0` and depends on `stock`, `la_recaida_kds`, `la_recaida_pos_ops`, and `la_recaida_pos_admin`. It integrates with `auditlog` transitively through the POS administration stack.

## Purpose

The module provides four coordinated capabilities:

- **Recipe-based consumption** — versioned recipes define ingredient quantities per sold product; consumption events freeze the recipe snapshot and create native `stock.move` records.
- **Inventory control and availability** — tracks waste, physical counts, and individual 86 causes so products are reactivated only when no blocking cause remains.
- **POS integration** — translates KDS state changes, quantity edits, cancellations, recalls, splits, and console actions into inventory operations without blocking the POS.
- **Auditable configuration** — provisions idempotent `auditlog.rule` records for key inventory models and normalizes shared sequences across companies.

## Architecture

```mermaid
flowchart TD
    subgraph TRIGGERS["POS, KDS, and console triggers"]
        KDS["la_recaida_kds: kds_set_state"]
        ORDER["pos.order / pos.order.line lifecycle"]
        CONSOLE["pos.config inventory console RPCs"]
    end

    subgraph INVENTORY["la_recaida_inventory"]
        POSINT["pos_inventory_integration<br/>POS hooks and console operations"]
        RECIPE["recipe_consumption_and_stock_integration<br/>recipes, versions, consume events"]
        CONTROL["inventory_control_and_availability<br/>waste, counts, 86 causes"]
        AUDITCFG["inventory_audit_rule_configuration<br/>auditlog rule provisioning"]
    end

    subgraph SUPPORT["Supporting and native layers"]
        STOCK["stock.move / stock.quant / stock.location"]
        AUDIT["auditlog.rule / auditlog.log"]
        POSADMIN["la_recaida_pos_admin / la_recaida_pos_ops"]
    end

    KDS --> POSINT
    ORDER --> POSINT
    CONSOLE --> POSINT
    POSINT --> RECIPE
    POSINT --> CONTROL
    POSINT --> POSADMIN
    RECIPE --> STOCK
    CONTROL --> STOCK
    RECIPE --> AUDIT
    CONTROL --> AUDIT
    AUDITCFG --> AUDIT
```

### Consumption and Inventory Data Flow

```mermaid
flowchart LR
    RECIPE["lr.recipe / lr.recipe.version / lr.recipe.line"] --> EVENT["lr.consume.event"]
    POSLINE["pos.order.line / pos.order"] --> EVENT
    EVENT --> MOVES["stock.move"]
    EVENT --> WASTE["lr.waste (source=consume)"]
    EVENT --> COUNTER["pos.order.line.lr_consumed_qty"]
    POSLINE --> RPC["pos.config console RPCs"]
    RPC --> COUNT["lr.inventory.count / lr.inventory.count.line"]
    RPC --> WASTE
    RPC --> CAUSE["lr.inventory.86"]
    COUNT --> QUANT["stock.quant"]
    WASTE --> MOVES
    CAUSE --> AVAIL["product.template.available_in_pos"]
```

The POS integration layer receives operational events and delegates stock mechanics to the consumption engine. Recipes are versioned and frozen into consumption-event snapshots, while `lr.consume.event` materializes ingredient deductions as native stock moves. Waste, physical counts, and 86 causes remain independently auditable and are exposed through the POS inventory console. Audit rules are provisioned through an idempotent method invoked from XML data during install and upgrade.

## Core Components

| Component | Documentation |
|---|---|
| Recipe definitions, version lifecycle, consumption engine, stock integration, and product costing | [Recipe Consumption and Stock Integration](la_recaida_inventory_addon/recipe_consumption_and_stock_integration.md) |
| Waste, physical inventory counts, stock adjustments, and 86 cause handling | [Inventory Control and Availability](la_recaida_inventory_addon/inventory_control_and_availability.md) |
| POS order hooks, KDS consumption triggers, console RPCs, 86 cascade/release, and split rebalancing | [POS Inventory Integration](la_recaida_inventory_addon/pos_inventory_integration.md) |
| Manifest data pipeline, audit-rule provisioning, sequence globalization, and migration behavior | [Inventory Audit Rule Configuration](la_recaida_inventory_addon/inventory_audit_rule_configuration.md) |