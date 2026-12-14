# Inventory Consumption and 86 Tracking

Part of [la_recaida_inventory add-on](../la_recaida_inventory_addon.md).

This page documents the **ingredient consumption engine** and the **86 (sold-out) cause
tracker** of the `la_recaida_inventory` add-on. These two models are the operational
heart of the add-on: they are what turns a kitchen ticket into stock movements, and what
keeps a dish out of the POS menu until the kitchen can actually serve it again.

- `lr.consume.event` — an **idempotent, replayable ledger record** describing "these
  ingredients were consumed (or returned) for this POS line". It freezes the recipe at
  the moment of sale and builds native `stock.move` records.
- `lr.inventory.86` — one **cause row per reason** a dish is off the menu, so a dish can
  be down for several reasons at once and only comes back when the last cause closes.

Both are deliberately **non-blocking**: consumed stock is a back-office concern and must
never stop a waiter from ringing up a table or a cook from bumping a ticket
(invariant `I13`). Everything on this page follows from that rule.

---

## 1. Purpose and scope

| Concern | Model / entry point | Documented here? |
| --- | --- | --- |
| Freeze recipe → build stock moves on prep | `lr.consume.event` | **Yes** |
| Register / close sold-out causes, cascade & release | `lr.inventory.86` | **Yes** |
| POS line hooks that trigger consumption (prep, qty edit, recall, cancel, delete) | `pos.order.line` | **Yes** (consumption side) |
| Recipe authoring, versions, units, cost | `lr.recipe*`, `product.product`, `uom.uom` | No → [Recipes, catalog and units](inventory_recipes_catalog_and_units.md) |
| Counts, manual waste, stock adjustments | `lr.inventory.count`, `lr.waste` (manual flow) | Partially → [Counting, waste and stock adjustments](inventory_counting_waste_and_stock_adjustments.md) |
| Sequences, audit rules, install hooks | `hooks.py`, `auditlog_rule.py` | No → [Bootstrap and audit configuration](addon_bootstrap_and_audit_configuration.md) |
| POS console RPC surface (`lr_inventory_data`, `lr_event_retry`, `lr_split_apply`) | `pos.config` | Referenced → [POS inventory integration](pos_inventory_integration.md) |
| Console UI that drives cascade/release/retry | `LrInventoryScreen` | Referenced → [POS admin inventory screen](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_frontend_screens/pos_admin_frontend_screens_inventory.md) |

---

## 2. Component map

```mermaid
flowchart TB
    subgraph TERMINAL["POS terminal and KDS"]
        KDS["KDS transitions<br/>kds_set_state"]
        LINE["pos.order.line<br/>qty edit / unlink"]
        ORDER["pos.order<br/>state cancel"]
        SCREEN["LrInventoryScreen<br/>la_recaida_pos_admin"]
    end

    subgraph INV["la_recaida_inventory"]
        EV["lr.consume.event<br/>ledger of consumption"]
        CAUSE["lr.inventory.86<br/>open 86 causes"]
        WASTE["lr.waste<br/>source = consume"]
        SM["stock.move<br/>lr_consume_event_id"]
        CFG["pos.config<br/>cascade / release / retry RPC"]
        REC["lr.recipe.version<br/>published snapshot source"]
    end

    subgraph ODOO["Odoo core / other add-ons"]
        QUANT["stock.quant and quants<br/>via _lr_quantities_by_product"]
        TEMPL["product.template<br/>available_in_pos / lr_86_*"]
        POSADM["la_recaida_pos_admin<br/>lr_inventory_save / _lr_recompute_86"]
        CORE["pos.config.lr_split_apply<br/>la_recaida_pos_ops"]
    end

    KDS --> LINE
    LINE -->|"register + apply"| EV
    ORDER --> LINE
    LINE -->|"read published version"| REC
    EV -->|"one move per ingredient"| SM
    EV -->|"D6 waste, no move"| WASTE
    EV -->|"lr_refresh_86"| TEMPL
    EV -->|"pending / error events"| CFG
    CFG -->|"_lr_86_releasable"| CAUSE
    CFG -->|"_lr_86_mark"| CAUSE
    CFG -->|"available_in_pos"| TEMPL
    CFG --> QUANT
    SCREEN -->|"orm.call"| CFG
    POSADM -->|"lr_inventory_save override"| CAUSE
    POSADM -->|"_lr_recompute_86"| TEMPL
    CORE -->|"lr_split_apply override"| EV
```

Two directions of ownership are worth remembering:

- **Consumption flows upward from the kitchen**: `pos.order.line` → `lr.consume.event` →
  `stock.move` / `lr.waste`.
- **86 flows outward to the menu**: `pos.config` computes causes, writes
  `product.template.available_in_pos` (with `sudo`, because
  `point_of_sale.group_pos_manager` only has read access on products).

---

## 3. `lr.consume.event` — the consumption ledger

### 3.1 Field reference

| Field | Type | Purpose |
| --- | --- | --- |
| `name` | Char, required | Sequence-generated reference (`lr.consume.event` code, shared across companies by `_globalize_sequences`). Shown in the console and used as `stock.move.origin`. |
| `kind` | Selection, indexed | `initial`, `delta`, `reversal`, `cancel_waste` — see §3.3. |
| `seq` | Integer | Per `(line_uuid, kind)` counter. Part of the unique key; makes replays collide instead of duplicating. |
| `state` | Selection, indexed | `pending` → `applied` / `error`; `reverted` for events undone by a recall. |
| `order_id`, `line_id` | Many2one, `ondelete=set null` | Soft links; the ledger survives order cleanup. |
| `line_uuid` | Char, required, indexed | **The real identity of a POS line.** Survives check splitting, because the split gives the copy a new record id but the UUID ties the event to a logical line. |
| `station` | Selection `bar` / `kitchen` | Copied from the line's `kds_station` at registration. |
| `location_id` | Many2one `stock.location`, `restrict` | Source: bar/kitchen shelf for forward events; the consumption location for `reversal`. |
| `location_dest_id` | Many2one `stock.location`, `restrict` | Destination: the virtual production location `la_recaida_inventory.stock_location_consumption`. |
| `qty_signed` | Float | Signed **sold units** delta covered by the event. For `reversal`/`cancel_waste` it is negative. |
| `consumed_after` | Float | Value of the line's `lr_consumed_qty` once the event was applied (audit trail of the counter). |
| `recipe_id`, `recipe_version_id` | Many2one | Provenance of the snapshot. |
| `recipe_snapshot` | Json | **Frozen ingredient list** — the event never re-reads the recipe. |
| `move_ids` | One2many `stock.move` (`lr_consume_event_id`) | Moves generated by this event. |
| `waste_ids` | One2many `lr.waste` (`event_id`) | Wastes documented by this event. |
| `attempts`, `last_error` | Integer / Text | Failure bookkeeping for the retry cron. `last_error` is truncated to 2000 chars. |
| `employee_id`, `user_id`, `session_id`, `company_id` | Many2one | Attribution and multi-company scoping (`user_id` and `company_id` required). |
| `active` | Boolean | Archival flag used by `_lr_cron_archive`. |

**Constraints**

- `_lr_line_kind_seq_uniq`: `UNIQUE (line_uuid, kind, seq)` — the database-level
  idempotency guarantee.
- `_lr_qty_signed_required`: `CHECK (qty_signed IS NOT NULL)` — a consumption event
  always carries a quantity, even when it is `0` for an "absolute" event whose real
  quantities live in the snapshot.

### 3.2 The recipe snapshot

The snapshot is the contract between the kitchen and the warehouse: **stock is always
moved according to what the recipe said when the dish was prepared**, never according to
today's recipe.

`_lr_snapshot_from_version(version)` produces relative entries (per one sold unit):

```json
{
  "absolute": false,          // absent/false for relative entries
  "ingredient_id": 42,
  "qty": 0.05,                // recipe quantity, one sold unit
  "uom_id": 7,                // recipe unit
  "waste_pc": 8.0,            // preparation loss percentage
  "stock_uom_id": 3,          // ingredient's own unit
  "stock_qty": 0.054         // already converted + waste applied
}
```

`stock_qty` is produced by `lr.recipe.line._lr_stock_qty(1.0)`, which multiplies by the
recipe unit quantity, adds `waste_pc`, and converts to the ingredient's unit with
`HALF-UP` rounding. Zero-quantity ingredients are dropped.

`_lr_snapshot_absolute(pairs)` produces entries with `"absolute": true`, where
`stock_qty` is already a total (not a per-unit rate) and `location_id` records the
original source location of each ingredient. This is used by `reversal` and
`cancel_waste`, because those must return/document **the quantities actually consumed**,
not a recomputation from the current recipe.

```mermaid
flowchart LR
    V["lr.recipe.version<br/>state = published"] --> SNAP["_lr_snapshot_from_version"]
    SNAP -->|"skip is_modifier"| SNAPQ["snapshot entries<br/>relative"]
    SNAP -->|"skip zero qty"| SNAPQ
    SNAPQ --> EV["recipe_snapshot Json"]
    PAIRS["absolute pairs from<br/>previous applied events"] --> ABS["_lr_snapshot_absolute"]
    ABS -->|"absolute = true"| EV
```

> **Modifiers are intentionally not consumed.** `_lr_snapshot_from_version` skips lines
> flagged `is_modifier`; those ingredients depend on attributes captured on the ticket and
> the pilot does not auto-consume them, to avoid discounting ingredients the customer
> never asked for.

### 3.3 Event kinds

| Kind | `qty_signed` | Effect | Stock moves | Waste |
| --- | --- | --- | --- | --- |
| `initial` | `> 0` | First consumption of a line (line had `lr_consumed_qty == 0`). | Source → consumption location. | — |
| `delta` | `> 0` | Line quantity grew after prep. | Source → consumption location, using the stored snapshot multiplied by the delta. | — |
| `delta` | `< 0` | Line quantity shrank after prep (`D6`). | **None** — stock is not returned. | Proportional waste, reason `prep`. |
| `reversal` | `-consumed` | Recall: ticket goes back to `new` from `preparing`/`ready` (`D3`). | Consumption location → per-ingredient original location. | — |
| `cancel_waste` | `-consumed` | Cancellation or deletion after prep. | **None** — stock already left. | Waste with reason `cancel_after_prep`. |

`CONSUMING_KINDS = ("initial", "delta")` is the set that the reversal path treats as
"the consumptions that must be reverted".

### 3.4 State machine

```mermaid
stateDiagram-v2
    [*] --> pending: "_lr_register"
    pending --> applied: "_lr_apply success"
    pending --> error: "exception in savepoint"
    error --> applied: "action_retry / cron / lr_event_retry"
    error --> error: "retry fails again"
    applied --> reverted: "reversal event applied"
    applied --> applied: "further delta applied"
    reverted --> [*]: "cron archive sets active = false"
    applied --> [*]: "cron archive sets active = false"
```

`pending` is intentionally short-lived: `pos.order.line._lr_consume_current_qty_one` calls
`event._lr_apply()` immediately after registering. `pending` only persists if the process
dies in between, which is exactly what `_lr_cron_retry` exists to repair.

---

## 4. Consumption lifecycle

### 4.1 Who triggers consumption

| Trigger | Hook | Method called |
| --- | --- | --- |
| Ticket sent to the kitchen and accepted (`kds_state` → `preparing`) | `pos.order.line.kds_set_state` | `_lr_consume_current_qty()` |
| Ticket recalled (`kds_state` → `new` from `preparing`/`ready`) | `pos.order.line.kds_set_state` | `_lr_reverse_consumption()` |
| Line quantity edited (after prep started) | `pos.order.line.write` (`qty` in vals) | `_lr_consume_current_qty()` |
| Line cancelled from the KDS (`lr_kds_event == "cancel"`) | `pos.order.line.write` | `_lr_waste_cancelled()` |
| Order cancelled (`pos.order.write` with `state == "cancel"`) | `pos.order.write` | `lines._lr_waste_cancelled()` |
| Line deleted while consumed | `pos.order.line.unlink` | `_lr_waste_cancelled_one()` |
| Check split | `pos.config.lr_split_apply` | `_lr_split_rebalance_consumption()` (no new events) |

`kds_set_state` snapshots the previous `kds_state` of every line before delegating, so the
transition is only consumed on an **actual** change (`preparing → preparing` is a no-op).

### 4.2 Guards before consuming

`_lr_consume_current_qty_one` returns early — without side effects and without raising —
when any of the following holds:

1. `pos.config.lr_inventory_enabled` is off, or the line has no `kds_station`.
2. `order_id.is_refund` or `qty <= 0` — **a refund line never replenishes ingredients**
   (`I3`).
3. `kds_state` is not in `preparing`/`ready`/`done` **and** `lr_consumed_qty` is zero —
   consumption is born at preparation time (`R2`); editing a quantity before that is free.
4. `qty - lr_consumed_qty` rounds to zero in the product's unit.

Then `delta = qty - lr_consumed_qty` decides the branch:

- **`delta > 0`**: a published recipe version must exist
  (`lr.recipe._lr_published_version_for`), and both a source and a destination location
  must resolve; otherwise a warning is logged and nothing is created. Kind is `initial`
  when `lr_consumed_qty` is zero, `delta` otherwise. A forward event whose snapshot would
  be empty returns `False` and no event is created.
- **`delta < 0`**: the last applied event (`lr_last_consume_event_id`, or the newest
  applied event) supplies the version, snapshot and locations, so the negative `delta` is
  documented against **the recipe that was actually consumed**.

**Source location resolution (`D5`).** `_lr_source_location` maps the line's
`kds_station` to `pos.config.lr_bar_location_id` or `lr_kitchen_location_id`, falling
back to `config.picking_type_id.default_location_src_id`. The destination is the
company-shared virtual production location `la_recaida_inventory.stock_location_consumption`
(`usage = production`, `company_id` empty — see
`extra-addons/la_recaida_inventory/data/stock_location_data.xml`).

### 4.3 End-to-end flow

```mermaid
sequenceDiagram
    participant KDS as KDS ticket bump
    participant Line as pos.order.line
    participant Ev as lr.consume.event
    participant SM as stock.move
    participant Waste as lr.waste
    participant Tmpl as product.template

    KDS->>Line: kds_set_state("preparing")
    Line->>Line: delta = qty - lr_consumed_qty
    Line->>Ev: _lr_register(line, "initial", delta, version, source, dest)
    Ev->>Ev: freeze recipe_snapshot from published version
    Line->>Ev: _lr_apply()
    Ev->>Ev: try_lock_for_update + savepoint
    Ev->>SM: _lr_create_moves(pairs, source, dest)
    SM->>SM: create + _action_done()
    Ev->>Line: lr_consumed_qty = max(prev + delta, 0), consumed_after
    Ev->>Tmpl: _lr_refresh_86 -> config._lr_recompute_86(templates)
    Ev->>Ev: state = applied, attempts += 1
    Note over Ev: any exception -> state = error, KDS continues
```

On error the exception is caught inside `_lr_apply`, `last_error` is stored, a warning is
logged, and the caller — the KDS transition, the order write, the unlink — **proceeds**.
This is the single most important behavioural contract of this module.

### 4.4 Recall (reversal)

`_lr_reverse_consumption_one` aggregates the applied `initial`/`delta` events of the line
into `(ingredient, uom, source location) → qty` totals using `stock_qty * qty_signed`, and
registers a single `reversal` event:

- `qty_signed = -lr_consumed_qty`;
- snapshot produced by `_lr_snapshot_absolute` (so the exact amounts consumed are returned);
- `location_id` = consumption location, `location_dest_id` = the original source location;
- `_lr_build_stock_moves` takes the `reversal` branch with `dest_by_pair=True`, so **each
  ingredient goes back to the location it came from** (bar or kitchen), not to a single
  destination.

When applying, `_lr_apply_side_effects` zeroes `lr_consumed_qty` and calls
`_lr_mark_reverted`, which flips every applied `initial`/`delta` event of that
`line_uuid` to `reverted`. The events are **not deleted**: the ledger keeps the full
history, and `_lr_next_seq` counts them (including archived ones) so re-preparing the same
ticket produces a fresh `seq` without colliding with the unique key.

If there are no pairs to compensate (e.g. the snapshot is empty), only the counter is
zeroed — no event is created.

### 4.5 Cancellation waste

`_lr_waste_cancelled_one` is the `cancel_waste` path, guarded twice for idempotency: it
does nothing when `lr_consumed_qty <= 0`, and it also skips when a `cancel_waste` event
already exists for the `line_uuid` (the `_lr_register` sequence lookup would otherwise
produce a fresh `seq` on each call).

The totals are rebuilt exactly like the reversal, but the resulting event creates **no
stock move**: `_lr_build_stock_moves` delegates to `_lr_create_wastes(reason="cancel_after_prep")`.
All those wastes carry `source = "consume"`, so they never generate a second stock move
(only manual waste does — see [Counting, waste and stock adjustments](inventory_counting_waste_and_stock_adjustments.md)).

### 4.6 Stock move construction

`_lr_create_moves` creates one `stock.move` per ingredient with:

- `product_uom_qty` and `uom_id` in the ingredient's stock unit, already rounded;
- `picked = True` and an inline `move_line_ids` (`Command.create`) carrying the full
  quantity, so `_action_done()` can complete immediately;
- `origin = event.name`;
- `lr_consume_event_id = event.id` (the inverse field lives on `stock.move`, added by
  `extra-addons/la_recaida_inventory/models/stock_move.py`).

A missing source or destination raises `UserError`, which lands the event in `error`
rather than silently moving stock between wrong locations.

---

## 5. Idempotency, concurrency and failure isolation

```mermaid
flowchart TD
    A["_lr_register called"] --> B{"event exists for<br/>line_uuid + kind + seq?"}
    B -->|yes| C["return existing event"]
    B -->|no| D["create inside savepoint"]
    D --> E{"IntegrityError?"}
    E -->|yes, other tablet won| F["search and return existing"]
    E -->|no| G["new pending event"]
    G --> H["_lr_apply"]
    H --> I{"try_lock_for_update"}
    I -->|not acquired| J["skip - other request applying"]
    I -->|acquired| K["invalidate_recordset + recheck state"]
    K --> L["savepoint: build moves + side effects"]
    L -->|ok| M["state = applied"]
    L -->|exception| N["state = error, last_error, warning"]
```

Three layers protect against duplicate consumption, which matters because two tablets can
bump the same ticket at the same time:

1. **Deterministic key** — `seq` is the historical event count for
   `(line_uuid, kind)` computed with `active_test=False`, so replays of the same logical
   transition map to the same row.
2. **Database unique constraint** — `UNIQUE (line_uuid, kind, seq)`; the `create` runs in a
   savepoint and an `IntegrityError` resolves to the row the other writer just created.
3. **Row lock** — `_lr_apply` calls `try_lock_for_update()` and re-reads the recordset
   after acquiring it, so a losing request simply returns instead of applying twice.

Additional hardening: `_lr_apply` skips events already in `applied`/`reverted`, and it
mutates the *locked* record, not the caller's stale cache.

Recovery paths:

| Entry point | Who calls it | Behaviour |
| --- | --- | --- |
| `action_retry()` | backend button / RPC | `check_access("write")` first (`INV-6`), then applies the recordset's `pending`/`error` events. |
| `_lr_cron_retry(limit=50)` | `cron_lr_consume_retry`, every 5 min | Applies the 50 oldest `pending`/`error` events. |
| `pos.config.lr_event_retry(config_id, event_id)` | POS console | Manager-only, company-scoped; only `pending`/`error`; returns the resulting state. |

---

## 6. 86 tracking — `lr.inventory.86`

### 6.1 One row per cause

A dish can be unavailable for several simultaneous reasons (two ingredients out, plus a
manual mark). Reactivating one ingredient must **not** put it back on sale while another
cause is open. The model therefore stores **causes**, not a boolean:

| Field | Purpose |
| --- | --- |
| `product_tmpl_id` | The dish (product template) that is off the menu. Indexed, `cascade`. |
| `source_tmpl_id` | The exhausted **ingredient** that triggered the 86. Empty for a manual mark. |
| `kind` | `manual`, `cascade`, or `stock` (automatic by stock level). |
| `reason` | Free-text reason, mirrored to `product.template.lr_86_reason`. |
| `company_id`, `user_id`, `marked_at` | Attribution; `marked_at` defaults to now. |
| `released_at` | **Empty means the cause is open.** Setting it closes the cause. |

`_lr_open_for(template)` returns the open causes of a dish, filtered by company.
`_lr_mark(template, kind, source, reason)` opens a cause idempotently: the domain is
`(product_tmpl_id, kind, source_tmpl_id, released_at = False, company_id)`, so re-marking
refreshes the reason on the existing row instead of creating a duplicate.

Closing a cause **never touches the product**. That decision belongs exclusively to
`pos.config.lr_inventory_86_release`, which reactivates only when no cause remains open.

> Automatic stock-driven 86 (`pos.config._lr_recompute_86` from `la_recaida_pos_admin`)
> flips `available_in_pos` directly without creating a cause row. Those marks are handled
> by the *ingredient-discard* branch of `_lr_86_releasable` (§6.3), which is why the
> `stock` value of `kind` exists in the selection without a writer in this add-on.

### 6.2 Cascade: an ingredient runs out

```mermaid
flowchart TD
    A["manager marks an ingredient 86<br/>lr_inventory_save is_86 = true"] --> B["lr.inventory.86._lr_mark<br/>kind = manual"]
    B --> C["console calls lr_inventory_86_impact<br/>read only"]
    C --> D{"pending dependents?"}
    D -->|no| E["done: only the ingredient is down"]
    D -->|yes| F["ConfirmationDialog in LrInventoryScreen"]
    F -->|cancel| E
    F -->|confirm| G["lr_inventory_86_cascade"]
    G --> H["_lr_86_dependents<br/>published recipes using the ingredient"]
    H --> I["write available_in_pos = False,<br/>lr_86_manual = True, lr_86_reason"]
    I --> J["cause _lr_mark kind = cascade,<br/>source_tmpl_id = ingredient"]
```

`_lr_86_dependents(template, config)` is deliberately narrow: only **published** recipe
versions of the POS company, only **active** recipes, and only products that are active,
belong to the company (or are shared), and differ from the ingredient itself. An archived
or foreign-company product is not on the menu and is never touched.

Both `available_in_pos` and `lr_86_manual` are written, matching the manual-86 field pair,
so the automatic recompute cannot silently undo the cascade. The write is `sudo` because
`point_of_sale.group_pos_manager` has read-only access on products.

**The cascade is never automatic.** The console always asks; cancelling leaves only the
ingredient marked.

### 6.3 Release: the ingredient is back

`_lr_86_releasable(config, template)` decides which dishes this ingredient can bring back.
For every dependent currently off the menu:

1. **Ingredient discard first.** Collect the dish's other ingredients
   (`_lr_86_ingredients_of`, again restricted to published versions of active recipes of
   the company) and drop the dish if any of them is blocked.
   `_lr_86_is_blocked` means `lr_86_manual` is set, or `lr_min_stock > 0` and
   `available_in_pos` is false. This branch also covers marks created outside this flow
   (backend edits, stock automation), which leave no cause row.
2. **No cause at all** → the dish is releasable (legacy marks without provenance).
3. **Cause handling** → the dish must have an own cause
   (`source_tmpl_id == template`); otherwise this ingredient is not what keeps it down.
   Among the remaining causes, any cause **without** a source (a manual mark) or whose
   source is still blocked keeps the dish down. Only when nothing blocks it does the dish
   qualify.

`lr_inventory_86_release_impact` exposes that list read-only (with the competing
`sources` and a `manual` flag) so the console can show the manager why a dish would or
would not come back. `lr_inventory_86_release` then:

- closes the causes matching this ingredient, plus any `cascade` cause whose source is no
  longer blocked;
- re-queries `_lr_open_for(product)` and only when it is empty writes
  `available_in_pos = True`, `lr_86_manual = False`, `lr_86_reason = False`.

Both operations are idempotent: the second run finds nothing left to change.

### 6.4 Manual 86 through the shared console RPC

`pos.config.lr_inventory_save` lives in `la_recaida_pos_admin`; this add-on extends it
(`super()` first) and, when the payload carries `is_86`:

- `is_86 = true` → opens a `manual` cause with reason "Marcado en el POS".
- `is_86 = false` → closes **all** open causes of that product with `released_at = now`.
  Removing the 86 by hand is an explicit manager decision, so it clears every cause.

### 6.5 Refresh after consumption

`_lr_refresh_86` is called after every applied forward consumption event. It is a no-op
unless `pos.config.lr_auto_86` is on. When on, it collects the product templates of the
ingredients in the event's snapshot and calls `config._lr_recompute_86(templates)`, which
recomputes available quantities via `_lr_quantities_by_product` and flips
`available_in_pos` for storable, non-manual templates whose quantity is at or below
`lr_min_stock`.

---

## 7. Console API surface on `pos.config`

This add-on extends the POS inventory console (owned by `la_recaida_pos_admin`) with the
following RPCs and read extensions. All of them are manager-gated
(`_lr_admin_require_manager`) and company-scoped.

| RPC | Purpose |
| --- | --- |
| `lr_inventory_data(config_id)` | Extends the base payload with `events` (up to 50 `pending`/`error` consumption events of the company, with `attempts` and truncated `last_error`), `waste_reasons`, ingredient templates flagged `is_ingredient`, extra quants, and extended `counts` (`ingredients`, `events`). |
| `lr_event_retry(config_id, event_id)` | Retries a single pending/error consumption event; returns its resulting state. |
| `lr_inventory_86_impact(config_id, template_id)` | Read-only: which dishes would go 86 if this product runs out (`products`, `count`, `pending`). |
| `lr_inventory_86_cascade(config_id, template_id, reason=None)` | Marks the dependents 86 and records `cascade` causes. Returns `{updated, names}`. |
| `lr_inventory_86_release_impact(config_id, template_id)` | Read-only: which dishes this product can bring back, with their competing causes. |
| `lr_inventory_86_release(config_id, template_id)` | Closes this product's causes and reactivates the dishes left with no open cause. |
| `lr_inventory_save(config_id, template_id, vals)` | Overridden to record/close `manual` causes (see §6.4). |
| `lr_split_apply(config_id, source_order_id, label, items, operation_uuid=None)` | Overridden to rebalance consumption across a partial check split. |

Helper: `_lr_inventory_ingredients(config)` returns the ingredients of every published
recipe version of the company, which is how ingredient rows reach the console screen.

### 7.1 Split-check rebalancing (`T10`)

A partial split reduces `qty` on the source line and copies it into a child order with a
**new uuid**. Without intervention, the reduced quantity would look like a negative delta
and generate a phantom waste. `lr_split_apply` therefore:

1. Snapshots `(qty, lr_consumed_qty)` per source line **before** delegating;
2. calls the base implementation inside the `lr_skip_inventory_consume = _LR_SKIP_CONSUME`
   context, so no consumption hook fires during the split;
3. for each moved item that stayed on the source order, finds the untouched copy in the
   child (`lr_consumed_qty == 0`, same product, matching quantity), moves the proportional
   consumed quantity onto the copy, and subtracts it from the source;
4. logs an `lr.pos.operation` row of type `inventory_split_rebalance` (the selection is
   extended in `pos_config.py`, alongside `inventory_reversal` and `inventory_count`).

A fully moved line (`source_line.order_id == child`) already carries its consumption
intact and is skipped. Replays are ignored when the base call reports `replayed`.

---

## 8. Cron jobs and data lifecycle

Defined in `extra-addons/la_recaida_inventory/data/ir_cron_data.xml`:

| Cron | Interval | Call | Notes |
| --- | --- | --- | --- |
| `cron_lr_consume_retry` | every 5 minutes | `model._lr_cron_retry(limit=50)` | Oldest-first retry of `pending`/`error` events. |
| `cron_lr_consume_archive` | monthly | `model._lr_cron_archive(days=180)` | Sets `active = False` on `applied`/`reverted` events older than 180 days. **Never deletes events or stock moves.** |

Archiving does not break the sequence logic: `_lr_next_seq` searches with
`active_test=False`, so archived events still count. It also does not break the reversion
bookkeeping, which re-reads events by `line_uuid` regardless of `active`.

---

## 9. Security and multi-company behaviour

- **Access rules** (`extra-addons/la_recaida_inventory/security/la_recaida_inventory_security.xml`):
  `access_rule_lr_consume_event_company` and `access_rule_lr_inventory_86_company` restrict
  both models to `[('company_id', 'in', company_ids)]`.
  *Caveat:* that file declares `access_rule_lr_consume_event_company` and
  `access_rule_lr_waste_company` twice each; since the xmlids and domains are identical the
  second record simply rewrites the first, so behaviour is unaffected, but the duplication
  is noise worth removing on the next edit.
- **Group** `la_recaida_inventory.group_lr_recipe_manager` implies
  `point_of_sale.group_pos_manager`, and `_lr_inventory_require_recipe_manager` gates
  recipe-manager actions (system admins also pass).
- **Technical field protection on POS lines** (`INV-1`): `pos.order.line.create` and
  `.write` reject any key in `_LR_TECHNICAL_FIELDS` (`lr_consumed_qty`,
  `lr_last_consume_event_id`, …) unless the call comes from `sudo` or from the internal
  sentinel.
- **Sentinel context** (`INV-2`): the skip flag is compared **by identity**
  (`skip is _LR_SKIP_CONSUME`) against a module-level object, so a client sending
  `lr_skip_inventory_consume: true` gets a plain boolean and can never bypass the hooks.
- **Elevated writes**: all stock and product writes triggered from the terminal use
  `sudo()` after the caller has already validated permissions, because POS managers lack
  write access on products and quants.
- **Audit**: the module's audit rules (`lr_ensure_inventory_audit_rules`, see
  [Bootstrap and audit configuration](addon_bootstrap_and_audit_configuration.md)) cover
  the inventory models through the `auditlog` add-on
  ([auditlog add-on](../../Audit_capture,_reporting,_and_compliance/auditlog_addon.md)).

---

## 10. Invariants quick reference

| Tag | Rule | Where enforced |
| --- | --- | --- |
| `I3` | A refund line never replenishes ingredients. | `_lr_consume_current_qty_one` (`order_id.is_refund`) |
| `I6` | Audit rules are linked, never duplicated, on restored databases. | `auditlog_rule.py` |
| `I13` | Inventory failures never block a KDS transition, a write or an unlink. | `kds_set_state`, `write`, `unlink`, `_lr_consume_current_qty`, `_lr_reverse_consumption` (all `try/except`) |
| `R2` | Consumption starts at preparation, not at order creation. | `_lr_consume_current_qty_one` (`kds_state` check) |
| `D3` | A recall returns ingredients with compensating moves. | `_lr_reverse_consumption_one` |
| `D5` | Source location is mapped per station, with POS picking type as fallback. | `_lr_source_location` |
| `D6` | A quantity reduction never returns stock; it documents waste. | `_lr_build_stock_moves` (`delta < 0`) |
| `T10` | A partial split must not produce a phantom waste. | `_lr_split_rebalance_consumption` |
| `INV-1` | Technical consumption fields are not writable from RPC. | `pos.order.line.create` / `write` |
| `INV-2` | Only the server can skip the consumption hooks. | identity check on `_LR_SKIP_CONSUME` |
| `INV-6` | Re-applying events requires write access. | `action_retry` (`check_access("write")`) |

---

## 11. Operational runbook

**"Some events are stuck in error."**
The console shows them under pending events with `attempts` and `last_error`. The usual
causes are a missing source/destination location (`UserError` from `_lr_create_moves`) or a
product without inventory tracking. Fix the configuration, then use the per-event retry
(`lr_event_retry`) or wait for `cron_lr_consume_retry`. Retries are safe: registration is
idempotent and the unique key prevents double dipping.

**"A dish is off the menu and nobody remembers why."**
Query the open causes (`lr.inventory.86` with `released_at` empty): `kind`,
`source_tmpl_id` and `reason` tell you whether it was a manual mark, a cascade from an
ingredient, or a stock-driven mark. Closing causes does not reactivate the product; use
`lr_inventory_86_release` (or clear the 86 from the console, which closes all causes).

**"A dish came back but should not have."**
Check `lr_86_manual` on the template and the remaining `source_tmpl_id` values of the open
causes. `_lr_86_releasable` only releases when no other ingredient is blocked and no manual
cause is open.

**"Consumed quantities look wrong after a split."**
Inspect the `lr.pos.operation` rows of type `inventory_split_rebalance`; the log entry
records the source order, the child order and the moved quantity. If
`_lr_split_rebalance_consumption` logged "no se encontró la copia del split", the child
line could not be matched — the consumption stays on the original line and no waste is
created.

---

## 12. Known limitations

Documented gaps that touch this module (see the inventory backlog for the full list and
prioritisation):

- **No lots or serial numbers.** `_lr_create_moves` builds the move line without `lot_id`,
  so an ingredient whose `tracking` is not `none` cannot be consumed correctly today. Any
  future FIFO/FEFO or by-lot counting work must extend this move builder first.
- **No accounting impact.** Inventory valuation in this deployment is `standard` /
  `periodic`, so neither the consumption moves nor the derived wastes generate journal
  entries. The consumption location is a virtual *production* location used only for stock
  traceability — never a sales account.
- **No internal transfers.** Each station deducts from its fixed location
  (`lr_bar_location_id` / `lr_kitchen_location_id`); there is no bar ↔ kitchen ↔ warehouse
  transfer, so a station can go negative if stock physically sits elsewhere. Negative
  stock is permitted by design (`lr_shortage_policy = allow_warn`); the alternative,
  `block_prep`, is not wired into the consumption path — the KDS is never blocked.
- **Modifier ingredients are skipped** in the snapshot (§3.2); their consumption is
  intentionally out of the pilot's scope.

---

## 13. Related pages

- [la_recaida_inventory add-on](../la_recaida_inventory_addon.md) — add-on overview.
- [POS inventory integration](pos_inventory_integration.md) — the `pos.config` console
  RPCs these flows depend on, including split-check, counts and manual waste entry.
- [Counting, waste and stock adjustments](inventory_counting_waste_and_stock_adjustments.md) —
  `lr.inventory.count`, manual `lr.waste` and the stock moves they create.
- [Recipes, catalog and units](inventory_recipes_catalog_and_units.md) — recipe versions,
  `_lr_stock_qty`, ingredient units and cost/margin.
- [Bootstrap and audit configuration](addon_bootstrap_and_audit_configuration.md) —
  sequences, install hooks and audit rules that record these events.
- [POS admin inventory screen](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_frontend_screens/pos_admin_frontend_screens_inventory.md)
  — the UI that offers the cascade/release dialogs and the retry button.
- [KDS add-on](../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md) —
  the `kds_state` transitions that start and reverse consumption.
- [POS ops: split check](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_split_check.md)
  — the base `lr_split_apply` that this add-on rebalances.
- QA checklist [cascada de 86 por ingrediente](../../checklist-cascada-86.md) — manual
  verification of the cascade dialog, case by case.
- Inventory backlog: [pendientes del módulo `la_recaida_inventory`](../../pendientes-inventario.md)
  — delivered phases, gaps and roadmap.
