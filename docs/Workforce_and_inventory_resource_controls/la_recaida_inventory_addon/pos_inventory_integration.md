# POS Inventory Integration

The `pos_inventory_integration` module is the bridge between the Point of Sale and the recipe-based
inventory engine of the `la_recaida_inventory` addon. It answers one question for every line the
kitchen or the bar prepares: **which ingredients left the stock, and when did they leave?**

Scope of this page:

| File | Responsibility |
| --- | --- |
| `extra-addons/la_recaida_inventory/models/pos_order_line.py` | The consumption engine (`PosOrderLine`): idempotent consume / reverse / waste transitions driven by KDS state, `qty` edits and line deletion |
| `extra-addons/la_recaida_inventory/models/pos_order.py` | Order-level cancellation hook that converts already-consumed lines into documented waste |
| `extra-addons/la_recaida_inventory/models/pos_config.py` | The POS-side console API (`PosConfig`) plus the new operation types (`LrPosOperation`) |

Related pages:

- Parent addon: [la_recaida_inventory_addon](../la_recaida_inventory_addon.md)
- Recipes and units (source of the ingredient snapshot): [inventory_recipes_catalog_and_units.md](inventory_recipes_catalog_and_units.md)
- Event and 86 data models: [inventory_consumption_and_86_tracking.md](inventory_consumption_and_86_tracking.md)
- Counts, waste and stock adjustments: [inventory_counting_waste_and_stock_adjustments.md](inventory_counting_waste_and_stock_adjustments.md)
- Bootstrap, security and audit rules used by this module: [addon_bootstrap_and_audit_configuration.md](addon_bootstrap_and_audit_configuration.md)

## Sub-module documentation

| Sub-module page | Documented components | Read it for |
| --- | --- | --- |
| [pos_inventory_integration_consumption_engine](pos_inventory_integration/pos_inventory_integration_consumption_engine.md) | `pos_order_line.py::PosOrderLine`, `pos_order.py::PosOrder` | The per-line consumption state machine, its idempotency guarantees, the RPC-injection guards and the order cancellation path |
| [pos_inventory_integration_console_api](pos_inventory_integration/pos_inventory_integration_console_api.md) | `pos_config.py::PosConfig`, `pos_config.py::LrPosOperation` | The `pos.config` console endpoints that the POS inventory screen calls (inventory snapshot, waste log, cycle counts, 86 cascade/release, event retry) and the split-check consumption rebalance |

## Purpose and design principles

The integration is built on a small number of explicit invariants, referenced by tag in the source code:

| Tag | Invariant |
| --- | --- |
| **R2** | Consumption is born at preparation time. Editing the quantity of a line that has not been sent to a station consumes nothing; after that, it is a real delta. |
| **I3** | A refund line never consumes and never replenishes ingredients. |
| **I13** | An inventory failure never blocks a KDS transition, a write or a payment. Errors are logged and the event is left `pending`/`error` for retry. |
| **INV-1 / INV-2** | Technical consumption fields cannot be injected or skipped from JSON-RPC. Only a private server-side sentinel (`_LR_SKIP_CONSUME`) or `sudo` bypasses the engine. |
| **D3** | A recall (line back to `new`) reverses consumption with **compensating moves**, never by deleting history. |
| **D5** | Consumption source location is resolved per station (bar / kitchen), falling back to the POS picking type's source location. |
| **D6** | A quantity reduction or a cancellation after preparation does **not** return stock: it documents proportional waste. |
| **T10** | Splitting a check must rebalance `lr_consumed_qty` between the original line and its copy, otherwise the reduction would read as a fake waste. |

Everything the engine writes goes through the `lr.consume.event` model: an append-only event whose
ingredient quantities are **frozen** in a JSON `recipe_snapshot` at creation time. Publishing a new recipe
version therefore never rewrites the history of an already-prepared ticket.

## Architecture

```mermaid
flowchart TD
    KDS["KDS board (la_recaida_kds)"] -->|"kds_set_state(preparing / new)"| LINES["PosOrderLine consumption engine"]
    UI["POS UI: qty edits, deletes, splits"] --> LINES
    SPLIT["Split check (la_recaida_pos_ops)"] -->|"lr_split_apply"| CFG["PosConfig console API"]
    CFG -->|"_LR_SKIP_CONSUME context"| LINES
    CANCEL["PosOrder.write(state=cancel)"] -->|"_lr_waste_cancelled"| LINES

    LINES -->|"_lr_register"| EVT["lr.consume.event"]
    LINES -->|"_lr_published_version_for"| RECIPE["lr.recipe / lr.recipe.version"]
    LINES -->|"_lr_source_location"| CFGC["pos.config: lr_bar / lr_kitchen location"]

    EVT -->|"_lr_apply"| MOVE["stock.move (+ stock.move.line)"]
    EVT -->|"_lr_create_wastes"| WASTE["lr.waste"]

    CFG -->|"_lr_recompute_86"| TMPL["product.template: available_in_pos"]
    CFG -->|"_lr_mark"| C86["lr.inventory.86"]
    CFG -->|"counts / mermas / eventos"| DATA["lr.inventory.count, lr.waste, lr.consume.event"]
    CFG -->|"inventory_count / inventory_split_rebalance"| OPS["lr.pos.operation"]

    SCREEN["POS inventory screen (la_recaida_pos_admin)"] -->|"RPC"| CFG
```

### Layering

```mermaid
flowchart LR
    subgraph FE["Frontend (la_recaida_pos_admin)"]
        INV["LrInventoryScreen"]
    end
    subgraph MOD["pos_inventory_integration"]
        API["PosConfig console API\n(inventory / waste / count / 86 / retry / split)"]
        ENG["PosOrderLine consumption engine"]
        ORD["PosOrder cancel hook"]
    end
    subgraph BASE["Foundation addons"]
        KDS["la_recaida_kds\n(kds_state, kds_station)"]
        OPS["la_recaida_pos_ops\n(lr.pos.operation, split)"]
        ADM["la_recaida_pos_admin\n(lr_admin_config, lr_min_stock, lr_86_manual)"]
    end

    INV --> API
    API --> ENG
    ORD --> ENG
    ENG --> KDS
    API --> OPS
    API --> ADM
```

The addon declares its hard dependencies in `extra-addons/la_recaida_inventory/__manifest__.py`
(`stock`, `la_recaida_kds`, `la_recaida_pos_ops`, `la_recaida_pos_admin`) and loads the security
declarations, the `lr.consume.event` sequence, the `la_recaida_inventory.stock_location_consumption`
virtual location, auditlog rules and the retry/archive crons from its `data/` folder.

## High-level functionality

### 1. Consumption engine — `PosOrderLine`

See [pos_inventory_integration_consumption_engine.md](pos_inventory_integration/pos_inventory_integration_consumption_engine.md)
for the full state machine.

- Adds the persisted counters `lr_consumed_qty`, `lr_last_consume_event_id` and the `lr_consume_event_ids` relation.
- `_lr_consume_current_qty` computes `delta = qty - lr_consumed_qty` and registers an `initial` or `delta` event;
  a negative delta becomes a documented waste (D6).
- `_lr_reverse_consumption` emits a `reversal` event built from an **absolute** snapshot of what was
  actually consumed (D3).
- `_lr_waste_cancelled` emits a single idempotent `cancel_waste` event when a prepared line is cancelled
  or deleted.
- `kds_set_state`, `write` and `unlink` are the three triggers; all of them wrap the inventory work in a
  `try/except` so failures never block the POS (I13).

### 2. Order cancellation — `PosOrder`

`PosOrder.write` detects the transition to `state = "cancel"` and calls `_lr_waste_cancelled()` on all its
lines. Cancelling a comanda never replenishes ingredients: what was already prepared is documented as
waste, and the operation is idempotent (the `cancel_waste` event is unique per line uuid).

### 3. Console API — `PosConfig` and `LrPosOperation`

See [pos_inventory_integration_console_api.md](pos_inventory_integration/pos_inventory_integration_console_api.md).

`pos.config` gains the configuration fields `lr_inventory_enabled`, `lr_bar_location_id`,
`lr_kitchen_location_id` and `lr_shortage_policy`, and extends the `la_recaida_pos_admin` console with
inventory-specific endpoints:

| Endpoint | Purpose |
| --- | --- |
| `lr_inventory_data` (override) | Adds recipe ingredients, pending consumption events, waste reasons and ingredient quants to the console snapshot |
| `lr_waste_log` | Records a manual waste from the POS screen |
| `lr_count_open` / `lr_count_save` / `lr_count_apply` | Guided cycle count for an internal location, applied to stock and optionally feeding the auto-86 cascade |
| `lr_inventory_86_impact` / `lr_inventory_86_cascade` | Preview and mark dishes that depend on an exhausted ingredient |
| `lr_inventory_86_release_impact` / `lr_inventory_86_release` | Preview and reactivate dishes whose only open 86 cause is this ingredient |
| `lr_inventory_save` (override) | Records the provenance (manual cause) of a manual 86 and closes open causes when it is cleared |
| `lr_event_retry` | Re-applies a `pending`/`error` consumption event |
| `lr_split_apply` (override) | Rebalances consumption after a split check |

`LrPosOperation` extends the operation-type selection with `inventory_split_rebalance`,
`inventory_reversal` and `inventory_count`, so every inventory action taken from the POS ends up in the
same audit trail used by the rest of the restaurant addons
([la_recaida_pos_ops_addon](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon.md)).

## Process flow: from order line to stock movement

```mermaid
sequenceDiagram
    participant Cas as Cashier / KDS
    participant Line as PosOrderLine
    participant Ev as lr.consume.event
    participant Stock as stock.move
    participant Waste as lr.waste

    Cas->>Line: kds_set_state("preparing")
    Line->>Line: delta = qty - lr_consumed_qty
    Line->>Ev: _lr_register(kind="initial" or "delta")
    Ev->>Ev: freeze recipe_snapshot
    Ev->>Stock: _lr_create_moves(origin -> consumption location)
    Ev->>Line: sudo.write(lr_consumed_qty, last event)
    Ev->>Ev: _lr_refresh_86 (if lr_auto_86)

    Cas->>Line: qty reduced after preparation
    Line->>Ev: _lr_register(kind="delta", qty_signed < 0)
    Ev->>Waste: _lr_create_wastes(reason="prep") -- no stock return (D6)

    Cas->>Line: kds_set_state("new") -- recall
    Line->>Ev: _lr_register(kind="reversal", absolute snapshot)
    Ev->>Stock: compensating moves (consumption -> station)
    Ev->>Line: lr_consumed_qty = 0, previous events -> reverted

    Cas->>Line: order cancelled / line deleted after prep
    Line->>Ev: _lr_register(kind="cancel_waste")
    Ev->>Waste: _lr_create_wastes(reason="cancel_after_prep")
```

Key properties of that flow:

- **Idempotency.** `_lr_register` derives `seq` from the count of historical events for
  `(line_uuid, kind)` and protects creation with a savepoint; a concurrent duplicate collides on the
  `UNIQUE (line_uuid, kind, seq)` constraint and the existing event is reused instead of double-consuming.
- **Concurrency.** `_lr_apply` locks the event row (`try_lock_for_update`) and skips events already
  `applied`/`reverted`, so two tablets preparing the same line cannot create two sets of moves.
- **Survivability of the identity.** Events key on the POS line **uuid**, which survives split checks, so
  history can always be traced back even when the line id changes.
- **Location routing.** `_lr_source_location` picks the bar or kitchen location from the KDS station and
  falls back to `picking_type_id.default_location_src_id`; the destination is the virtual
  `la_recaida_inventory.stock_location_consumption`.

## Security model

| Surface | Guard |
| --- | --- |
| `lr_consumed_qty`, `lr_last_consume_event_id` | `AccessError` on RPC `create`/`write` unless `env.su` or the identity-checked sentinel `_LR_SKIP_CONSUME` is in the context |
| `lr_skip_inventory_consume` in RPC payload | Ignored: the comparison is by object identity, and JSON only transports primitives (INV-2) |
| Console endpoints | `_lr_admin_require_manager` (from `la_recaida_pos_admin`) or, for read-only impact previews, the same manager check; `lr_inventory_data` keeps the base `point_of_sale.group_pos_user` requirement |
| Cross-company records | Every endpoint validates the config, the product, the location, the count and the event against `config.company_id` and raises `AccessError` on mismatch |
| Elevated writes | `sudo()` is used deliberately where `point_of_sale.group_pos_manager` only has read access on products (86 flags, event application, stock moves) |

## Configuration

Set per point of sale (`pos.config`):

| Field | Effect |
| --- | --- |
| `lr_inventory_enabled` | Master switch. When off, `_lr_consume_config()` returns an empty recordset and no line consumes anything. |
| `lr_bar_location_id` / `lr_kitchen_location_id` | Per-station source location for ingredients (D5). Must be internal locations of the config's company. |
| `lr_shortage_policy` | `allow_warn` (allow negative stock with a warning) or `block_prep` (block preparation without stock). |
| `lr_auto_86` (from `la_recaida_pos_admin`) | Enables the automatic 86 recomputation triggered after each applied consumption event and after a count is applied. |

## Integration points

| Where | How it interacts |
| --- | --- |
| [la_recaida_kds_addon](../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md) | `kds_set_state`, `kds_state`, `kds_station` and `lr_kds_event` drive the consume/reverse/waste transitions |
| [pos_ops split check](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_split_check.md) | `lr_split_apply` is wrapped to move `lr_consumed_qty` onto the new child line and to log `inventory_split_rebalance` |
| [pos_admin console API](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_backend_models/pos_admin_backend_models_console_api.md) | Provides `_lr_admin_config`, `_lr_admin_require_manager`, `_lr_quantities_by_product`, `_lr_recompute_86` and the base `lr_inventory_data` / `lr_inventory_save` |
| [pos_admin inventory screen](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_frontend_screens/pos_admin_frontend_screens_inventory.md) | `LrInventoryScreen` calls the endpoints documented here (86 cascade/release offers, waste modal, count workflow, event retry) |
| [auditlog_addon](../../Audit_capture,_reporting,_and_compliance/auditlog_addon.md) | `auditlog.rule` records declared in `data/auditlog_rules.xml` cover consumption events and inventory console actions |

## Operational notes

- Failed events stay in `lr.consume.event` with `state = "error"`, `attempts` incremented and
  `last_error` truncated to 2000 chars. They are surfaced in the console (`_lr_pending_events_data`) and
  retried either manually via `lr_event_retry` / `action_retry` or by the cron `_lr_cron_retry`.
- `_lr_cron_archive` archives (never deletes) applied/reverted events older than 180 days; the associated
  `stock.move` records are preserved.
- Because the engine wraps every transition in `try/except` and the event application uses a savepoint,
  a broken recipe or a missing location degrades into a logged warning and a retryable event instead of a
  blocked service (I13).
