# Inventory Counting, Waste and Stock Adjustments

This module of `la_recaida_inventory` owns the **two authoritative ways stock leaves or is corrected by a human**: physical count sheets (`lr.inventory.count`) and waste records (`lr.waste`). It is the counterpart to the automatic path documented in [Inventory Consumption and 86 Tracking](inventory_consumption_and_86_tracking.md): consumption subtracts ingredients when a kitchen or bar line is prepared, while this module reconciles reality against the system afterwards.

The design principle throughout is **never write stock directly from user input**. Both documents are *intent* records; the actual inventory effect is produced by reusing native Odoo mechanisms — `stock.quant` in `inventory_mode` for counts (via `action_apply_inventory`) and `stock.move` (+ `_action_done()`) for waste. Every model therefore behaves as a small workflow with explicit guards, audit-trail participation and immutable history.

---

## 1. Where this module sits

```mermaid
flowchart TD
    subgraph UI["User interfaces"]
        FORM["Backend forms: Conteos / Mermas<br/>views/lr_inventory_count_views.xml<br/>views/lr_waste_views.xml"]
        SCREEN["POS console<br/>LrInventoryScreen<br/>la_recaida_pos_admin/static/src/js/inventory_screen.js"]
    end

    subgraph RPC["pos.config console API (pos_config_inventory.py)"]
        OPEN["lr_count_open"]
        SAVE["lr_count_save"]
        APPLY["lr_count_apply"]
        WLOG["lr_waste_log"]
    end

    subgraph THIS["This module"]
        COUNT["lr.inventory.count<br/>LrInventoryCount"]
        LINE["lr.inventory.count.line<br/>LrInventoryCountLine"]
        WASTE["lr.waste<br/>LrWaste"]
    end

    subgraph NATIVE["Native Odoo stock machinery"]
        QUANT["stock.quant<br/>inventory_mode"]
        WIZ["stock.inventory.conflict wizard"]
        MOVE["stock.move + stock.move.line"]
        LOSS["property_stock_inventory<br/>(loss location)"]
    end

    subgraph OTHER["Sibling concerns"]
        EVENTS["lr.consume.event<br/>derived waste"]
        R86["lr.inventory.86<br/>auto 86 recompute"]
        OPS["lr.pos.operation.log"]
        AUDIT["auditlog.rule"]
    end

    SCREEN --> OPEN --> COUNT
    SCREEN --> SAVE --> LINE
    SCREEN --> APPLY --> COUNT
    SCREEN --> WLOG --> WASTE
    FORM --> COUNT
    FORM --> WASTE

    COUNT --> LINE
    COUNT -->|"action_apply / _lr_apply_lines"| QUANT
    QUANT --> WIZ
    COUNT --> R86
    APPLY --> OPS

    WASTE -->|"manual: _lr_create_stock_move"| MOVE
    MOVE --> LOSS
    EVENTS -->|"source = consume"| WASTE

    COUNT --> AUDIT
    WASTE --> AUDIT
```

**Dependencies (declared in `extra-addons/la_recaida_inventory/__manifest__.py`)**: `stock`, `la_recaida_kds`, `la_recaida_pos_ops`, `la_recaida_pos_admin`. The module contributes `views/lr_inventory_count_views.xml`, `views/lr_waste_views.xml`, `security/ir.access.csv`, `data/ir_sequence_data.xml` and `data/auditlog_rules.xml` to the add-on. See [Addon Bootstrap and Audit Configuration](addon_bootstrap_and_audit_configuration.md) for the manifest-level wiring.

---

## 2. Data model

```mermaid
erDiagram
    LR_INVENTORY_COUNT ||--o{ LR_INVENTORY_COUNT_LINE : "line_ids"
    LR_INVENTORY_COUNT }o--|| STOCK_LOCATION : "location_id (internal)"
    LR_INVENTORY_COUNT }o--|| HR_EMPLOYEE : "employee_id"
    LR_INVENTORY_COUNT }o--|| RES_USERS : "applied_by_id"
    LR_INVENTORY_COUNT }o--|| RES_COMPANY : "company_id"
    LR_INVENTORY_COUNT_LINE }o--|| PRODUCT_PRODUCT : "product_id (is_storable)"
    LR_INVENTORY_COUNT_LINE }o--|| UOM_UOM : "uom_id (related, stored)"

    LR_WASTE }o--|| PRODUCT_PRODUCT : "product_id"
    LR_WASTE }o--|| UOM_UOM : "uom_id"
    LR_WASTE }o--|| STOCK_LOCATION : "location_id (internal)"
    LR_WASTE }o--|| STOCK_MOVE : "move_id (manual only)"
    LR_WASTE }o--|| LR_CONSUME_EVENT : "event_id (derived)"
    LR_WASTE }o--|| POS_ORDER : "order_id"
    LR_WASTE }o--|| HR_EMPLOYEE : "employee_id"
    LR_WASTE }o--|| RES_USERS : "user_id"
    LR_WASTE }o--|| RES_COMPANY : "company_id"

    STOCK_MOVE }o--|| LR_CONSUME_EVENT : "lr_consume_event_id"
```

### 2.1 `lr.inventory.count` — Physical count sheet (`LrInventoryCount`)

A sheet is a **snapshot plus intent**: it stores what the system believed at the moment it was opened (`expected_qty` per line) and what the person counted (`counted_qty`), then applies the delta in one shot.

| Field | Type | Notes |
| --- | --- | --- |
| `name` | Char, required, `copy=False`, default `"/"` | Display reference (see §7 for the sequence observation) |
| `date` | Datetime, default now | Count date |
| `location_id` | `stock.location`, `ondelete="restrict"` | Must be `usage == "internal"` and belong to the sheet's company |
| `employee_id` | `hr.employee` | Person responsible |
| `state` | Selection `draft` / `applied`, indexed | Driven **only** by `action_apply` |
| `applied_at`, `applied_by_id` | Datetime / `res.users`, readonly | Stamp the apply transition |
| `line_ids` | One2many to `lr.inventory.count.line` | Cascade with the sheet |
| `note` | Text | The **only** field editable after apply |

### 2.2 `lr.inventory.count.line` — Count line (`LrInventoryCountLine`)

| Field | Type | Notes |
| --- | --- | --- |
| `count_id` | Many2one, `ondelete="cascade"`, indexed | Parent sheet |
| `product_id` | Many2one, domain `[("is_storable","=",True)]` | Non-storable products are not countable |
| `uom_id` | Related `product_id.uom_id`, stored | Unit of the line |
| `expected_qty` | Float, readonly | System stock snapshot taken when the sheet was opened |
| `counted_qty` | Float | Physical count; must be `>= 0` |
| `is_counted` | Boolean | Set automatically when `counted_qty` is written; gates participation in `action_apply` |
| `applied_qty` | Float, readonly | Set to `counted_qty` after the quant was adjusted |
| `difference` | Computed `counted_qty - expected_qty` | Read-only indicator |
| `reason` | Char | Free-text justification of the difference |
| `company_id` | Related stored from `count_id` | Enables multi-company record rules |

### 2.3 `lr.waste` — Waste record (`LrWaste`)

| Field | Notes |
| --- | --- |
| `name` | Sequence `lr.waste` (`MERMA/%(year)s/00001`), assigned in `create` when blank or `/` |
| `product_id`, `qty`, `uom_id` | `qty > 0`; `uom_id` defaults to the product's UoM and must share a UoM **root** with it |
| `location_id` | Internal location where the waste was detected |
| `reason` | `expired`, `prep`, `spill`, `damage`, `overproduction`, `cancel_after_prep`, `other` — `other` requires `reason_text` |
| `source` | `manual` (**generates a stock move**) or `consume` (**documentation only**: the stock already left) |
| `move_id` | Set for manual waste; its presence makes `qty` immutable and blocks `unlink` |
| `order_id`, `line_uuid`, `event_id` | Traceability back to the POS order, POS line and `lr.consume.event` for derived waste |
| `employee_id`, `user_id`, `company_id` | Who recorded it, in which company |

### 2.4 `stock.move` extension (`StockMove`)

`models/stock_move.py` adds a single index-linked field, `lr_consume_event_id` (Many2one to `lr.consume.event`), which lets a movement be traced back to the consumption event that created it. This is the join used by the consumption module and by the derived-waste traceability above; the booking logic itself lives in [Inventory Consumption and 86 Tracking](inventory_consumption_and_86_tracking.md).

---

## 3. Count sheet lifecycle

### 3.1 State machine

```mermaid
stateDiagram-v2
    [*] --> draft: create() (POS console or backend)
    draft --> draft: write() except apply fields
    draft --> applied: action_apply()
    applied --> applied: write({"note": ...})
    applied --> applied: everything else raises UserError
    applied --> [*]
```

### 3.2 Applying a sheet — sequence

The apply path is the most defensive code in the module because it is the only place where a human number becomes stock. `_lr_apply_lines()` is deliberately conservative: **if the world moved since the sheet was opened, it refuses instead of guessing.**

```mermaid
sequenceDiagram
    participant U as User / POS console
    participant C as LrInventoryCount
    participant L as count lines
    participant Q as stock.quant (sudo)
    participant W as stock.inventory.conflict

    U->>C: action_apply()
    C->>C: skip if state == applied
    C->>L: filter is_counted lines
    loop each counted line
        C->>Q: search(product_id, location_id)
        C->>C: sum quantities, compare with expected_qty (uom.compare)
        Note over C: mismatch -> UserError "recuento desactualizado"
        C->>C: len(quants) > 1 -> collect into split_lines
        C->>C: quant.is_outdated -> UserError
    end
    C->>C: split_lines non-empty -> UserError listing up to 5 products
    loop each counted line
        alt quant exists
            C->>Q: write({inventory_quantity: counted_qty})
        else no quant
            C->>Q: create with inventory_mode=True
        end
        C->>Q: action_apply_inventory()
        Q-->>W: possible conflict wizard
        W-->>C: res_model == stock.inventory_conflict -> UserError
        C->>L: applied_qty = counted_qty
    end
    C->>C: write state=applied, applied_at, applied_by_id with sentinel context
```

### 3.3 Why the guards exist

| Guard | Failure it prevents |
| --- | --- |
| Context sentinel `_LR_COUNT_APPLY` checked in `create()` and `write()` | A client cannot RPC `state: "applied"` or patch `applied_at` / `applied_by_id` directly. Only `action_apply` passes the sentinel (`lr_count_apply`), and identity comparison on a private `object()` cannot be forged from JSON. |
| Applied sheets accept only `note` | An applied count is immutable history; its numbers must keep matching the stock moves it produced. |
| `expected_qty` revalidated against live quants | Prevents applying a stale sheet whose delta would push stock to an unintended value. |
| More than one quant for the same product in the location | The sheet stores **one total per product**; if the location holds several quants (different lot, package or owner) the total cannot be split without inventing a lot, so the whole sheet is rejected with the product names and a pointer to *Inventario > Ajustes de inventario*. |
| `quant.is_outdated` | A concurrent process changed the quant between the read and the write. |
| `stock.inventory.conflict` wizard returned by `action_apply_inventory()` | Native conflict resolution path; the count refuses to auto-resolve. |
| `is_counted` gate | Blank lines from the POS console (products listed but never touched) never generate adjustments — only lines with a real number. |
| `location_id.usage == "internal"` + company match (constraint `_lr_check_location`) | Prevents counting virtual/transit locations or another company's warehouse. |

### 3.4 How the POS console drives it

The POS `LrInventoryScreen` never touches `lr.inventory.count` directly; it goes through manager-guarded `pos.config` RPCs in `pos_config_inventory.py`:

| RPC | Effect |
| --- | --- |
| `lr_count_open(config_id, location_id)` | Builds the snapshot: every storable product in the location plus recipe ingredients, `expected_qty` rounded with the product UoM, then `create`s the sheet with those lines. |
| `lr_count_save(config_id, count_id, lines)` | Validates each `line_id` belongs to the sheet, `counted_qty >= 0`, and writes `counted_qty` + `reason`. |
| `lr_count_apply(config_id, count_id)` | Calls `count.action_apply()`, then recomputes automatic 86 (`_lr_recompute_86`) over the counted products when `lr_auto_86` is on, and logs `lr.pos.operation` type `inventory_count`. |

All three call `_lr_admin_require_manager()` first, so counts are a manager-only action even though POS users can *read* the models. See [POS Admin Frontend Screens – Inventory](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_frontend_screens/pos_admin_frontend_screens_inventory.md) and [POS Inventory Integration](pos_inventory_integration.md).

---

## 4. Waste lifecycle

### 4.1 Manual waste (`source = manual`)

```mermaid
flowchart TD
    A["lr.waste.create(vals)"] --> B{"name blank or '/'"}
    B -->|yes| C["next_by_code('lr.waste')"]
    B -->|no| D
    C --> D{"uom_id missing but product_id set"}
    D -->|yes| E["uom_id = product.uom_id"]
    D -->|no| F["super().create()"]
    E --> F
    F --> G{"source == manual and no move_id"}
    G -->|yes| H["_lr_create_stock_move()"]
    G -->|no| I["done: documentation only"]
    H --> J{"location_id.usage == internal"}
    J -->|no| X["UserError"]
    J -->|yes| K{"product.is_storable"}
    K -->|no| X
    K -->|yes| L["convert qty to product UoM<br/>rounding_method HALF-UP"]
    L --> M{"uom.is_zero(qty)"}
    M -->|yes| X
    M -->|no| N["stock.move create + _action_done()<br/>location to property_stock_inventory"]
    N --> O["waste.move_id = move"]
```

Details worth knowing:

* The move is created **confirmed + picked** with an explicit `stock.move.line`, then `_action_done()`d synchronously inside the same transaction, so the waste and its stock effect are atomic.
* Destination is `product.with_company(company).property_stock_inventory` (`_lr_loss_location()`); a missing value raises instead of silently booking to the wrong place.
* Once `move_id` is set, the record is frozen: `write()` rejects `qty` changes and `unlink()` refuses deletion ("registra el ajuste").
* The quantity is converted from the waste UoM to the product's stock UoM before the move, and a converted-to-zero quantity is rejected.

### 4.2 Constraints

| Constraint | Rule |
| --- | --- |
| `_check_qty` | `qty > 0` |
| `_check_reason_text` | `reason == "other"` requires `reason_text` |
| `_check_uom_category` | `uom_id._lr_category_root() == product_id.uom_id._lr_category_root()` — in Odoo 20 the UoM category is the root of `parent_path`; see [Inventory Recipes, Catalog and Units](inventory_recipes_catalog_and_units.md) for `_lr_category_root` |

### 4.3 Derived waste (`source = consume`)

Waste produced by trimming a prepared line or cancelling an order is created by `LrConsumeEvent._lr_create_wastes(reason, pairs)` with `source = "consume"`, `event_id`, `order_id` and `line_uuid` filled in and **no `move_id`** — the stock already left when the recipe was consumed. `reason` is `prep` for negative consumption deltas and `cancel_after_prep` for cancelled orders (`pos.order.write` → `lines._lr_waste_cancelled()`). The full production path is described in [Inventory Consumption and 86 Tracking](inventory_consumption_and_86_tracking.md).

---

## 5. Cross-cutting behaviour

### 5.1 Access rights (`security/ir.access.csv`)

| Model | `point_of_sale.group_pos_user` | `point_of_sale.group_pos_manager` |
| --- | --- | --- |
| `lr.waste` | read | CRUD |
| `lr.inventory.count` | read | CRUD |
| `lr.inventory.count.line` | read | CRUD |

Additionally, `la_recaida_inventory.group_lr_recipe_manager` (or `base.group_system`) is required to exercise the `pos.config` console RPCs, and `group_pos_user` is required even to read `lr_inventory_data`.

### 5.2 Audit trail

`data/auditlog_rules.xml` declares rules for `lr.waste` and `lr.inventory.count` (along with the recipe models), and `AuditlogRule.lr_ensure_inventory_audit_rules()` (in `models/auditlog_rule.py`) creates **or re-links** them without duplicating: a restored database may already contain a rule for the model without its xmlid, which would break a plain `<record>` insert on the per-model unique constraint. The routine returns `(linked, created)` and logs both counters. Rule engine semantics live in [Auditlog Addon – Rule Engine](../../Audit_capture,_reporting,_and_compliance/auditlog_addon/auditlog_addon_rule_engine.md).

### 5.3 Operation log

`lr.pos.operation` gains three inventory operation types via `models/lr_pos_operation.py::LrPosOperation`: `inventory_split_rebalance`, `inventory_reversal` and `inventory_count` (all `ondelete="cascade"`). `lr_count_apply` writes an `inventory_count` entry with the sheet name as reason, giving the cash-drawer/operation timeline a record of every count. See [La Recaída POS Ops – Operation Audit and Notices](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_operation_audit_and_notices.md).

### 5.4 Automatic 86 after counting

When `pos.config.lr_auto_86` is enabled, a count changes real stock levels and therefore can restore (or remove) availability: `lr_count_apply` calls `_lr_recompute_86()` over the counted products' templates. The 86 module is documented in [Inventory Consumption and 86 Tracking](inventory_consumption_and_86_tracking.md).

---

## 6. Module map and component responsibilities

```mermaid
flowchart LR
    subgraph counting["Counting"]
        IC["<b>LrInventoryCount</b><br/>state machine, apply guards,<br/>quant reconciliation"]
        ICL["<b>LrInventoryCountLine</b><br/>snapshot / counted / difference,<br/>is_counted auto-flag"]
    end

    subgraph wasting["Waste"]
        LW["<b>LrWaste</b><br/>validation, filtering by reason,<br/>manual stock move creation"]
    end

    subgraph shared["Shared plumbing"]
        SM["<b>StockMove</b><br/>lr_consume_event_id"]
        AR["<b>AuditlogRule</b><br/>lr_ensure_inventory_audit_rules"]
        SEQ["ir.sequence lr.waste / lr.inventory.count"]
    end

    IC --> ICL
    IC --> SM
    LW --> SM
    LW --> SEQ
    IC --> AR
    LW --> AR
```

| Component | File | Responsibility |
| --- | --- | --- |
| `LrInventoryCount` | `models/lr_inventory_count.py` | Count sheet workflow: creation guards, immutability after apply, `action_apply`, and the `stock.quant` reconciliation in `_lr_apply_lines` |
| `LrInventoryCountLine` | `models/lr_inventory_count.py` | Line data, `difference` computation, `is_counted` auto-flag on create/write, non-negative validation |
| `LrWaste` | `models/lr_waste.py` | Waste validation, sequence assignment, UoM normalization, and the manual `stock.move` booking to the inventory-loss location |
| `StockMove` | `models/stock_move.py` | Adds `lr_consume_event_id` so movements can be traced to consumption events |
| `LrPosOperation` (extension) | `models/lr_pos_operation.py` | Adds the inventory operation types used by the count and consume flows |
| `AuditlogRule` (extension) | `models/auditlog_rule.py` | Idempotent creation/relinking of audit rules for `lr.waste` and `lr.inventory.count` |
| Console API | `models/pos_config_inventory.py` | `lr_count_open` / `lr_count_save` / `lr_count_apply` / `lr_waste_log`, all manager-guarded |
| Views | `views/lr_inventory_count_views.xml`, `views/lr_waste_views.xml` | Backend list/form/search with the *Aplicar conteo* button (confirmation prompt) and readonly applied fields |

---

## 7. Operational notes and known observations

* **`lr.inventory.count` name sequence is never consumed by the model.** The sequence `lr.inventory.count` (`CONTEO/%(year)s/00001`) is defined in `data/ir_sequence_data.xml` and globalized by `hooks.py::_globalize_sequences` together with `lr.consume.event` and `lr.waste`, but `LrInventoryCount.create()` does **not** call `next_by_code`. Sheets created from the POS console (`lr_count_open`) therefore keep the default `"/"` unless someone renames them; only `LrWaste` assigns its sequence automatically. Worth aligning if count sheets are meant to be referenced by number in `lr.pos.operation` reasons or in the audit log.
* **Counts are all-or-nothing.** A single stale line, split-quant product or conflict wizard rejects the whole sheet; the other lines are *not* partially applied because the loop raises before any `action_apply_inventory()` for that sheet.
* **Counts are a snapshot of expectations, not of products.** Only lines with `is_counted` are applied, so re-opening a sheet is not needed to skip products the operator did not reach.
* **Waste is immutable once it moved stock**, which makes it safe as an audit source: any correction must be a new adjustment, never an edit.
* **Multi-company**: both models carry `company_id` (required, indexed) and their locations/products are validated against it; `LrInventoryCountLine.company_id` is a stored related so record rules can filter lines too.
* **QA coverage**: the Playwright suite in `qa/` exposes an inventory-specific spec (`npm run test:inventario` → `playwright test specs/inventario.spec.mjs`, per `qa/package.json`), which is the quickest end-to-end check that the POS console count and waste dialogs still match this module's guards.

---

## 8. Related pages

* Parent add-on overview: [la_recaida_inventory add-on](../la_recaida_inventory_addon.md)
* Add-on bootstrap, sequences and audit rules: [Addon Bootstrap and Audit Configuration](addon_bootstrap_and_audit_configuration.md)
* Consumption events that produce derived waste: [Inventory Consumption and 86 Tracking](inventory_consumption_and_86_tracking.md)
* Recipes, `_lr_category_root` and storable products: [Inventory Recipes, Catalog and Units](inventory_recipes_catalog_and_units.md)
* POS console RPCs and location configuration: [POS Inventory Integration](pos_inventory_integration.md)
* POS inventory screen (counts and waste dialogs): [POS Admin Frontend Screens – Inventory](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_frontend_screens/pos_admin_frontend_screens_inventory.md)
* Audit rule engine: [Auditlog Addon – Rule Engine](../../Audit_capture,_reporting,_and_compliance/auditlog_addon/auditlog_addon_rule_engine.md)
* Inventory operations in the POS timeline: [POS Ops – Operation Audit and Notices](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_operation_audit_and_notices.md)
