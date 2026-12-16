# Inventory Control and Availability

This page documents the **physical inventory control** and **availability (86)** models of the `la_recaida_inventory` addon: `lr.inventory.count`, `lr.inventory.count.line`, `lr.waste` and `lr.inventory.86`.

These models are the *bookkeeping* side of the inventory addon. Automatic recipe consumption (`lr.consume.event`), recipe definitions and product costing are covered in [Recipe Consumption and Stock Integration](recipe_consumption_and_stock_integration.md); the POS console RPC entry points that drive the models documented here are covered in [POS Inventory Integration](pos_inventory_integration.md).

---

## 1. Purpose and scope

| Business need | Model | Responsibility |
|---|---|---|
| "Is this dish sellable right now, and why not?" | `lr.inventory.86` | One row per open **cause** of 86 for a `product.template`. A dish is back on the menu only when *no* open cause remains. |
| Periodic physical stocktake | `lr.inventory.count` + `lr.inventory.count.line` | Snapshot of expected stock, capture of counted quantities, and application of differences through Odoo's native `stock.quant` inventory adjustment. |
| Loss / shrinkage tracking | `lr.waste` | Documents waste with a reason taxonomy. **Manual** wastes create and validate a `stock.move` to the inventory-loss location; **consumption-derived** wastes only document stock that already left. |

Design invariants shared by all three models:

* **Multi-company is mandatory.** Every record carries a `company_id`; lookups filter by the company of the record/POS configuration, and cross-company references raise `AccessError`.
* **Sudo is used deliberately** for writes that a POS manager may trigger but may not be allowed to write directly (`product.template`, `stock.quant`, `stock.move`, `stock.location`).
* **Applied artifacts are immutable.** An applied count only accepts `note` changes; a waste that already moved stock cannot change `qty` nor be deleted.

---

## 2. Component architecture

```mermaid
flowchart TB
    subgraph Console["POS console (OWL)"]
        InvScreen["LrInventoryScreen<br/>inventory_screen.js"]
    end

    subgraph PosConfig["pos.config (pos_inventory_integration)"]
        RpcWaste["lr_waste_log"]
        RpcCount["lr_count_open / lr_count_save / lr_count_apply"]
        Rpc86["lr_inventory_86_impact / _cascade / _release"]
        RpcSave["lr_inventory_save (extended)"]
    end

    subgraph Control["inventory_control_and_availability"]
        Count["lr.inventory.count"]
        CountLine["lr.inventory.count.line"]
        Waste["lr.waste"]
        Cause["lr.inventory.86"]
    end

    subgraph Recipes["recipe_consumption_and_stock_integration"]
        Event["lr.consume.event"]
        RecipeVer["lr.recipe.version / line"]
    end

    subgraph Native["Odoo native stock"]
        Quant["stock.quant<br/>inventory_mode"]
        Move["stock.move"]
        LossLoc["stock.location<br/>property_stock_inventory"]
    end

    InvScreen -->|"orm.call"| RpcWaste
    InvScreen -->|"orm.call"| RpcCount
    InvScreen -->|"orm.call"| Rpc86
    InvScreen -->|"orm.call"| RpcSave

    RpcWaste --> Waste
    RpcCount --> Count
    Rpc86 --> Cause
    Rpc86 --> RecipeVer
    RpcSave --> Cause

    Count --> CountLine
    Count -->|"_lr_apply_lines"| Quant
    Waste -->|"manual source"| Move
    Waste --> LossLoc
    Event -->|"_lr_create_wastes"| Waste

    Rpc86 -->|"_lr_recompute_86"| Quant
    Cause -->|"gates available_in_pos"| ProductT["product.template"]
```

### Model inventory

| Model | File | Key fields | Key methods |
|---|---|---|---|
| `lr.inventory.86` | `extra-addons/la_recaida_inventory/models/lr_inventory_86.py` | `product_tmpl_id`, `source_tmpl_id`, `kind`, `reason`, `marked_at`, `released_at`, `company_id` | `_lr_open_for`, `_lr_mark` |
| `lr.inventory.count` | `extra-addons/la_recaida_inventory/models/lr_inventory_count.py` | `name`, `date`, `location_id`, `employee_id`, `state`, `applied_at`, `applied_by_id`, `line_ids` | `create`, `write`, `action_apply`, `_lr_apply_lines` |
| `lr.inventory.count.line` | same file | `expected_qty`, `counted_qty`, `is_counted`, `applied_qty`, `difference`, `reason` | `_compute_difference`, `_check_counted` |
| `lr.waste` | `extra-addons/la_recaida_inventory/models/lr_waste.py` | `qty`, `uom_id`, `location_id`, `reason`, `reason_text`, `source`, `move_id`, `event_id`, `order_id`, `line_uuid` | `_lr_create_stock_move`, `_lr_loss_location` |

---

## 3. Availability: the 86 cause ledger (`lr.inventory.86`)

### 3.1 Why a ledger instead of a boolean

`product.template.available_in_pos` is a single boolean, but a dish can be unavailable for **several independent reasons at once** (two exhausted ingredients plus a manual mark). Reactivating one ingredient must not put the dish back on sale.

`lr.inventory.86` stores **one row per cause**; an *open* cause is a row with `released_at` empty.

```mermaid
erDiagram
    PRODUCT_TEMPLATE ||--o{ LR_INVENTORY_86 : "product_tmpl_id (causes)"
    PRODUCT_TEMPLATE ||--o{ LR_INVENTORY_86 : "source_tmpl_id (ingredient)"
    LR_INVENTORY_86 {
        selection kind "manual | cascade | stock"
        datetime marked_at
        datetime released_at "empty = open"
        char reason
        m2o company_id
    }
```

| `kind` | Meaning | `source_tmpl_id` |
|---|---|---|
| `manual` | Marked by a manager in the POS console (`lr_inventory_save` with `is_86=true`) | empty |
| `cascade` | Dish taken offline because one of its published-recipe ingredients was marked 86 (`lr_inventory_86_cascade`) | the exhausted ingredient |
| `stock` | Reserved for the automatic minimum-stock path (`_lr_recompute_86`) | empty or ingredient |

### 3.2 API contract

* `_lr_open_for(template)` → open causes of a dish in the dish's company (`sudo()` search). Returns an empty recordset when `template` is falsy.
* `_lr_mark(template, kind, source=None, reason=None)` → **idempotent** create: the domain `(product_tmpl_id, kind, source_tmpl_id, released_at = False, company_id)` guarantees a retry reuses the existing open cause instead of duplicating it. If a new `reason` is supplied, the existing row's reason is refreshed. `company_id` falls back to the template's company, then to `env.company`.

The class deliberately performs **no** product write. Closing a cause is not enough to put a dish back on sale: that decision belongs to `pos.config.lr_inventory_86_release`, which flips `available_in_pos`, `lr_86_manual` and `lr_86_reason` only when `_lr_open_for(product)` is empty.

### 3.3 Cause lifecycle

```mermaid
stateDiagram-v2
    [*] --> Abierta: _lr_mark (manual / cascade / stock)
    Abierta --> Abierta: _lr_mark retry (idempotente, refresca reason)
    Abierta --> Cerrada: write released_at en lr_inventory_86_release
    Abierta --> Cerrada: write released_at en lr_inventory_save con is_86=false
    Cerrada --> [*]
```

* **Manual release is total.** Clearing the 86 flag by hand (`lr_inventory_save` with `is_86=false`) closes *all* open causes of the dish — an explicit manager decision.
* **Ingredient release is selective.** `lr_inventory_86_release` closes only causes sourced from the given ingredient (plus `cascade` causes whose source is no longer blocked), then re-enables the dish only if nothing remains open.

### 3.4 Process flow with the POS console

```mermaid
sequenceDiagram
    participant M as Manager (LrInventoryScreen)
    participant C as pos.config
    participant K as lr.inventory.86
    participant R as lr.recipe.line/version

    M->>C: lr_inventory_save(config, template, {is_86: true})
    C->>K: _lr_mark(template, "manual")
    M->>C: lr_inventory_86_impact(config, template)
    C->>R: published versions of the company using template
    C-->>M: {products, count, pending}
    M->>C: lr_inventory_86_cascade(config, template)
    C->>K: _lr_mark(dependent, "cascade", source=template)
    Note over C: available_in_pos=false, lr_86_manual=true (sudo)
    M->>C: lr_inventory_86_release_impact(config, template)
    C->>K: _lr_open_for(product) per dependent
    C-->>M: releasable dishes + remaining sources
    M->>C: lr_inventory_86_release(config, template)
    C->>K: write released_at on closable causes
    C->>C: available_in_pos=true only if no open cause left
```

Both cascade and release are **opt-in from the UI**: the backend only lists impact, the console shows a `ConfirmationDialog` (`offerCascade86` / `offerRelease86` in `inventory_screen.js`) and the manager confirms. Neither flow is triggered automatically by stock movements.

> The console component itself is documented in [POS Admin Frontend Screens — Inventory](../../pos_administration_and_configuration/la_recaida_pos_admin_addon/pos_admin_frontend_screens/pos_admin_frontend_screens_inventory.md).

---

## 4. Physical counts (`lr.inventory.count` / `lr.inventory.count.line`)

### 4.1 Document structure

```mermaid
flowchart LR
    Count["lr.inventory.count<br/>state: draft | applied"]
    Line["lr.inventory.count.line<br/>expected_qty / counted_qty / difference"]
    Quant["stock.quant (inventory_mode)"]
    Move["stock.move (native adjustment)"]

    Count -->|"One2many line_ids"| Line
    Count -->|"_lr_apply_lines"| Quant
    Quant -->|"action_apply_inventory()"| Move
```

Line semantics:

| Field | Meaning |
|---|---|
| `expected_qty` | Snapshot of the system stock **when the sheet was opened** (readonly, written by `lr_count_open`). |
| `counted_qty` | What the employee counted. Writing it automatically sets `is_counted = True` (in `create` and `write`). |
| `is_counted` | Gate for application: lines without a real count are skipped. |
| `difference` | Computed `counted_qty - expected_qty`. |
| `applied_qty` | Filled by `_lr_apply_lines` after a successful adjustment. |
| `reason` | Free-text reason for the difference. |
| `uom_id`, `company_id` | Stored related fields from the product and the count. |

`counted_qty` must be `>= 0` (`_check_counted`). The count's `location_id` must be `usage = "internal"` and belong to the count's company (`_lr_check_location`).

### 4.2 Applying a count

```mermaid
sequenceDiagram
    participant UI as LrInventoryScreen
    participant C as pos.config
    participant CT as lr.inventory.count
    participant Q as stock.quant
    participant OP as lr.pos.operation

    UI->>C: lr_count_open(config, location_id)
    C->>CT: create(count with expected_qty snapshot)
    UI->>C: lr_count_save(config, count_id, lines)
    C->>CT: line.write(counted_qty, reason)
    UI->>C: lr_count_apply(config, count_id)
    C->>CT: action_apply()
    CT->>Q: write inventory_quantity / create quant
    Q-->>CT: action_apply_inventory()
    CT->>CT: state=applied, applied_at, applied_by_id (sentinel context)
    C->>OP: log("inventory_count", reason=count.name)
    C->>C: _lr_recompute_86 (when lr_auto_86)
```

`action_apply()` iterates the recordset, skipping already-applied sheets, and returns `True`. Each sheet then:

1. Re-reads the current `stock.quant` for `(product, location)` and compares it with the stored `expected_qty` using the product's UoM comparison. A mismatch raises `UserError` (*"el recuento está desactualizado"*).
2. Rejects lines whose product has **more than one quant** in the location (lot / package / owner split). A sheet stores a single total per product, so applying it would silently invent a lot; the message points the user to *Inventario > Ajustes de inventario*.
3. Rejects `outdated` quants.
4. Writes `inventory_quantity = counted_qty` on the existing quant (or creates one in `inventory_mode`) and calls `action_apply_inventory()`.
5. If Odoo returns the `stock.inventory_conflict` wizard (count went stale mid-apply), raises `UserError` instead of pretending success.
6. Stores `applied_qty = counted_qty`.

### 4.3 Server-side guard rails (INV-6)

The `state`, `applied_at` and `applied_by_id` fields are **reserved for `action_apply`**. Only the private sentinel object `_LR_COUNT_APPLY` — passed via context key `lr_count_apply` and compared by **identity** — unlocks them.

| Attack / misuse | Defence |
|---|---|
| `create({"state": "applied"})` over RPC | `AccessError` in `create` unless `context["lr_count_apply"] is _LR_COUNT_APPLY` |
| `write({"state": "applied"})`, `applied_at`, `applied_by_id` over RPC | `AccessError` in `write` (superuser bypass allowed via `env.su`) |
| Editing an applied sheet | `UserError`; only `note` may change |
| Client sending `lr_count_apply: true` | A JSON boolean is never the sentinel object, so the identity check fails |
| Applying with stale stock | `expected_qty` re-validation + `stock.inventory_conflict` detection |

---

## 5. Waste (`lr.waste`)

### 5.1 Two sources, two behaviours

```mermaid
flowchart TD
    Start["lr.waste created"] --> Src{"source"}
    Src -->|manual| Move["_lr_create_stock_move()"]
    Src -->|consume| Doc["documentation only<br/>stock already left via lr.consume.event"]
    Move --> Check1{"location usage = internal?"}
    Check1 -->|no| Err1["UserError"]
    Check1 -->|yes| Check2{"product.is_storable?"}
    Check2 -->|no| Err2["UserError"]
    Check2 -->|yes| Conv["qty -> product UoM (HALF-UP)"]
    Conv --> Done["stock.move internal -> property_stock_inventory, _action_done()"]
    Done --> Link["waste.move_id = move"]
```

| Source | Created by | Stock effect |
|---|---|---|
| `manual` | Manager in the POS console (`pos.config.lr_waste_log`) or backend | Validated `stock.move` from the internal location to the company's inventory-loss location (`product.property_stock_inventory`, resolved with `with_company`) |
| `consume` | `lr.consume.event._lr_create_wastes` for negative deltas (`reason="prep"`) and post-preparation cancellations (`reason="cancel_after_prep"`) | **None** — the stock was already deducted by the consume event; the row documents it (`order_id`, `line_uuid`, `event_id`) |

### 5.2 Reason taxonomy

`expired` (Caducidad), `prep` (Preparación), `spill` (Derrame), `damage` (Daño), `overproduction` (Sobreproducción), `cancel_after_prep` (Cancelación después de preparar), `other` (Otro).

`reason = "other"` requires a non-empty `reason_text` (`_check_reason_text`).

### 5.3 Validation rules

| Rule | Enforcement |
|---|---|
| `qty > 0` | `_check_qty` → `ValidationError` |
| `"other"` needs `reason_text` | `_check_reason_text` → `ValidationError` |
| Waste UoM convertible with the product UoM | `_check_uom_category` compares `_lr_category_root()` (`parent_path` root, see [UoM hierarchy](recipe_consumption_and_stock_integration/recipe_consumption_and_stock_integration_recipe_definition.md)) |
| Manual waste from an internal location | `UserError` in `_lr_create_stock_move` |
| Company has an inventory-loss location | `UserError` in `_lr_loss_location` |
| Converted quantity not rounded to zero | `UserError` |
| `qty` frozen once `move_id` exists | `UserError` in `write` |
| No deletion once `move_id` exists | `UserError` in `unlink` |
| `uom_id` defaults to the product UoM, `name` from `ir.sequence` code `lr.waste` | `create` |

---

## 6. Configuration and dependencies

| Dependency | Why it matters here |
|---|---|
| `stock` | `stock.quant` inventory mode, `stock.move`, `stock.location`, `property_stock_inventory`. |
| `la_recaida_kds` | Provides `pos.order.line.kds_station`, used to pick the source location when consumption creates wastes. |
| `la_recaida_pos_ops` | Provides `lr.pos.operation` (the count action is logged as `inventory_count`) and the POS split/operation plumbing. |
| `la_recaida_pos_admin` | Provides `product.template.lr_min_stock`, `lr_86_manual`, `lr_86_reason`, `pos.config.lr_auto_86`, the base `lr_inventory_data` / `lr_inventory_save` RPCs and the console screen. |

Addon manifest (`extra-addons/la_recaida_inventory/__manifest__.py`) loads the sequences (`data/ir_sequence_data.xml`), internal/consumption/loss locations (`data/stock_location_data.xml`), the audit rules (`data/auditlog_rules.xml`) and the scheduled retry (`data/ir_cron_data.xml`).

* Sequences are globalized — `hooks.py::_globalize_sequences` clears `company_id` on the addon's sequences so that numbering is shared across companies.
* Audit rules for the inventory models are (re)linked idempotently by `auditlog.rule.lr_ensure_inventory_audit_rules` — see [Inventory Audit Rule Configuration](inventory_audit_rule_configuration.md) and [auditlog Addon](../../audit_compliance_and_quality_assurance/auditlog_addon.md).

---

## 7. Error surface summary

| Exception | Where | Message intent |
|---|---|---|
| `AccessError` | `lr.inventory.count.create/write` | Count may only be applied through `action_apply` |
| `AccessError` | company mismatch checks (`count`, `waste`, `86`) | Record does not belong to the POS company |
| `UserError` | applied count edited | Applied counts are read-only except `note` |
| `UserError` | `_lr_apply_lines` | Count is stale; several quants per product; unresolved `stock.inventory_conflict` |
| `ValidationError` | count location | Only internal locations; company consistency |
| `ValidationError` | `lr.inventory.count.line.counted_qty` | Negative counted quantity |
| `ValidationError` | `lr.waste` | Non-positive qty; missing `reason_text`; UoM category mismatch |
| `UserError` | `lr.waste` write/unlink | Waste with stock movement is immutable |

---

## 8. Testing

The inventory flows have a dedicated end-to-end suite: the `qa/package.json` script `test:inventario` (see [QA and Audit](../../audit_compliance_and_quality_assurance/qa_and_audit.md)). The whole addon is documented at [la_recaida_inventory Addon](../la_recaida_inventory_addon.md).
