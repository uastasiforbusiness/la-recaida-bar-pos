# Addon Bootstrap and Audit Configuration (`la_recaida_inventory`)

> Module: `la_recaida_inventory` · Version `20.0.1.6.0` · Category *Point of Sale* · License LGPL-3
> Path: `extra-addons/la_recaida_inventory/`
> Parent: [La Recaida Inventario addon](../la_recaida_inventory_addon.md) · Hub: [Workforce and inventory resource controls](../../Workforce_and_inventory_resource_controls.md)

This page documents the **installation boundary** of the `la_recaida_inventory` addon: how Odoo
registers the module, what the dependency chain locks in, the data records it seeds (sequences,
the shared consumption location, crons), the security group/ACL bootstrap, and the
**idempotent audit-rule configuration** that keeps `auditlog.rule` rows and their XML ids in sync
across installs, upgrades and restored databases.

Everything the boundary *enables* is documented in the sibling pages:

| Concern | Page |
|---|---|
| Recipes, published versions, units of measure, catalog fields | [inventory_recipes_catalog_and_units.md](inventory_recipes_catalog_and_units.md) |
| Consumption events, KDS hook, 86-by-ingredient cascade | [inventory_consumption_and_86_tracking.md](inventory_consumption_and_86_tracking.md) |
| Waste sheets, physical counts, stock adjustments | [inventory_counting_waste_and_stock_adjustments.md](inventory_counting_waste_and_stock_adjustments.md) |
| POS console endpoints (`lr_inventory_*`), split rebalancing, `lr.pos.operation` | [pos_inventory_integration.md](pos_inventory_integration.md) |

---

## 1. Purpose of the bootstrap layer

The bootstrap layer answers five questions on every install, upgrade or restored database:

1. **Does the module load at all?** — `stock`, `la_recaida_kds`, `la_recaida_pos_ops` and
   `la_recaida_pos_admin` must be present, and the manifest `data` list must run in an order where
   security records exist before anything referencing them.
2. **Do the document sequences exist and are they shared?** — the three pilot sequences
   (`lr.consume.event`, `lr.waste`, `lr.inventory.count`) must be usable from *any* company,
   because consumption events are created in POS/tablet context.
3. **Does the virtual consumption location exist?** — `la_recaida_inventory.stock_location_consumption`
   is the fixed destination of every ingredient that leaves the bar/kitchen.
4. **Are the groups and model ACLs wired?** — `group_lr_recipe_manager` plus per-model `ir.access`
   rows (Odoo 20 unified record rules) and the CSV model ACLs.
5. **Is auditing configured without duplicating rules?** — `auditlog.rule` has a hard
   `unique(model_id)` constraint, so a blind `<record>` would break on any database where the rule
   already exists. A Python bootstrap function creates-or-links and records the XML id.

---

## 2. Component inventory

| File | Component | Role in the bootstrap |
|---|---|---|
| `__init__.py` | module root | `from . import models` then `from .hooks import post_init_hook`; exports the symbol the manifest string resolves. |
| `__manifest__.py` | manifest | Dependencies, ordered `data` list, `"post_init_hook": "post_init_hook"`. |
| `hooks.py` | `_globalize_sequences`, `post_init_hook`, `SEQUENCE_CODES` | Install-time idempotent globalization of the three sequences. |
| `migrations/20.0.1.1.0/post-global-sequences.py` | `migrate(cr, version)` | The same globalization as an upgrade script, for databases that installed before the hook existed. |
| `models/__init__.py` | registry | Import order of the 15 model modules; `auditlog_rule` is imported **first**. |
| `models/auditlog_rule.py` | `AuditlogRule.lr_ensure_inventory_audit_rules`, `AUDIT_RULES` | Idempotent create-or-link of the 4 audit rules and their XML ids. |
| `data/auditlog_rules.xml` | `<function …>` record | Calls the bootstrap function on **every** module update. |
| `data/ir_sequence_data.xml` | `ir.sequence` × 3 (`noupdate="1"`) | `CONSUME/`, `MERMA/`, `CONTEO/` sequences, `company_id = False`. |
| `data/stock_location_data.xml` | `stock.location` (`noupdate="1"`) | `stock_location_consumption`, `usage = production`, `company_id = False`. |
| `data/ir_cron_data.xml` | `ir.cron` × 2 | `cron_lr_consume_retry` (5 min) and `cron_lr_consume_archive` (1 month). |
| `security/la_recaida_inventory_security.xml` | `res.groups` + `ir.access` | `group_lr_recipe_manager` and the multi-company record rules. |
| `security/ir.access.csv` | model ACLs | `pos_user` → read; `group_pos_manager` / `group_lr_recipe_manager` → `crud`. |

> **Note on layout.** The module tree lists a single `models/pos_config.py`; in the repository the
> POS-config extensions are split into `models/pos_config_inventory.py`, `models/pos_config_86.py`
> and `models/pos_config_events.py`, and all three are imported at the end of `models/__init__.py`.
> Their behaviour is documented in [pos_inventory_integration.md](pos_inventory_integration.md) and
> [inventory_consumption_and_86_tracking.md](inventory_consumption_and_86_tracking.md).

---

## 3. Dependency graph and registration

```mermaid
flowchart TD
    STOCK["stock<br/>stock.move, stock.quant, stock.location"]
    KDS["la_recaida_kds<br/>kds_state, kds_set_state, lr_kds_event"]
    OPS["la_recaida_pos_ops<br/>lr.pos.operation.log, split"]
    ADMIN["la_recaida_pos_admin<br/>lr_inventory_data, _lr_admin_config"]
    AUDITLOG["auditlog<br/>auditlog.rule, ir.model.data"]

    STOCK --> INV["la_recaida_inventory<br/>bootstrap layer"]
    KDS --> INV
    OPS --> INV
    ADMIN --> INV
    AUDITLOG --> ADMIN
    ADMIN -.->|"auditlog.rule available transitively"| INV

    INV --> SEQ["ir.sequence × 3<br/>company_id = False"]
    INV --> LOC["stock.location<br/>stock_location_consumption"]
    INV --> GRP["res.groups<br/>group_lr_recipe_manager"]
    INV --> RULES["auditlog.rule × 4<br/>+ ir.model.data xmlid"]
    INV --> CRONS["ir.cron × 2"]
```

**Why the order matters**

- `stock` supplies `stock.location`, `stock.move`, `stock.quant` and `stock.inventory.conflict`;
  the whole addon writes native moves, never its own stock model.
  See [inventory_counting_waste_and_stock_adjustments.md](inventory_counting_waste_and_stock_adjustments.md).
- `la_recaida_kds` supplies `kds_state`/`kds_set_state` — the trigger that starts consumption when a
  line moves to `preparing` ([la_recaida_kds_addon.md](../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md)).
- `la_recaida_pos_ops` supplies `lr.pos.operation` (extended here with `inventory_count`,
  `inventory_reversal`, `inventory_split_rebalance`) and the split-check API
  ([la_recaida_pos_ops_addon.md](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon.md)).
- `la_recaida_pos_admin` is the authority for the manager-only console entry points
  (`_lr_admin_require_manager`, `_lr_admin_config`, `lr_inventory_data`, `lr_inventory_save`) and is
  the module that *declares* `auditlog` as a dependency — that is why `auditlog.rule` exists in the
  registry by the time this addon's data files run.
  See [la_recaida_pos_admin_addon.md](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon.md).

### 3.1 Python registration order

```mermaid
sequenceDiagram
    participant Odoo as Odoo registry
    participant Init as la_recaida_inventory/__init__.py
    participant Models as models/__init__.py
    participant Data as data/*.xml + security
    participant Hook as post_init_hook(env)
    participant Rule as auditlog.rule

    Odoo->>Init: import addon package
    Init->>Models: from . import models
    Models-->>Odoo: 15 model modules registered
    Init->>Init: from .hooks import post_init_hook
    Odoo->>Data: security XML and ir.access.csv
    Odoo->>Data: sequences, consumption location, crons (noupdate=1)
    Odoo->>Rule: <function> lr_ensure_inventory_audit_rules()
    Note over Odoo,Hook: only when update_operation == install
    Odoo->>Hook: post_init_hook(env)
    Hook->>Hook: _globalize_sequences(env)
```

`models/__init__.py` imports `auditlog_rule` **first** so the `auditlog.rule` extension is already
registered in the model registry before `data/auditlog_rules.xml` calls the `<function>` record; the
rest of the imports (`lr_recipe` → `product_product` → `lr_consume_event` → `lr_waste` →
`lr_inventory_count` → `lr_inventory_86` → `stock_move` → `uom_uom` → `pos_order_line` →
`pos_order` → `lr_pos_operation` → `pos_config_inventory` → `pos_config_86` → `pos_config_events`)
follow the dependency direction of the models themselves: masters before the transactional models
that reference them, transactional models before the POS extensions that call them.

### 3.2 Manifest `data` load order

```python
"data": [
    "security/la_recaida_inventory_security.xml",  # group + ir.access rows
    "security/ir.access.csv",                      # model ACLs reference the group above
    "data/ir_sequence_data.xml",                   # CONSUME / MERMA / CONTEO sequences
    "data/stock_location_data.xml",                # stock_location_consumption (production)
    "data/auditlog_rules.xml",                     # <function> lr_ensure_inventory_audit_rules
    "data/ir_cron_data.xml",                       # retry + archive crons
    "views/lr_recipe_views.xml",
    "views/lr_consume_event_views.xml",
    "views/lr_waste_views.xml",
    "views/lr_inventory_count_views.xml",
    "views/pos_config_views.xml",
    "views/menu.xml",
],
```

Security first (the CSV references `la_recaida_inventory.group_lr_recipe_manager`), then the seeds
that other records or Python code look up by XML id, then views and the menu.

### 3.3 XML ids other modules rely on

| XML id | Used by |
|---|---|
| `la_recaida_inventory.stock_location_consumption` | `PosOrderLine._lr_consumption_location()` (`env.ref(..., raise_if_not_found=False)`) — if missing, consumption aborts with a warning and no move is written. |
| `la_recaida_inventory.group_lr_recipe_manager` | `PosConfig._lr_inventory_require_recipe_manager()`, `security/ir.access.csv`. |
| `la_recaida_inventory.model_lr_consume_event` | Both cron records' `model_id`. |
| `la_recaida_inventory.audit_rule_lr_recipe` / `…_lr_recipe_version` / `…_lr_waste` / `…_lr_inventory_count` | `ir.model.data` rows created/updated by the audit bootstrap; referenced by support and by `scripts/fix_auditlog_rules.py`-style recovery. |

---

## 4. Sequences: `post_init_hook` and the 20.0.1.1.0 migration

The three document sequences are seeded with `noupdate="1"` and `company_id = False` in
`data/ir_sequence_data.xml`:

| XML id | Code | Prefix | Padding |
|---|---|---|---|
| `seq_lr_consume_event` | `lr.consume.event` | `CONSUME/%(year)s/` | 5 |
| `seq_lr_waste` | `lr.waste` | `MERMA/%(year)s/` | 5 |
| `seq_lr_inventory_count` | `lr.inventory.count` | `CONTEO/%(year)s/` | 5 |

`hooks.py` holds the single source of truth for the codes:

```python
SEQUENCE_CODES = ("lr.consume.event", "lr.waste", "lr.inventory.count")


def _globalize_sequences(env):
    """Deja las secuencias del piloto sin compañía (compartidas)."""
    sequences = env["ir.sequence"].sudo().search([("code", "in", SEQUENCE_CODES)])
    sequences.filtered("company_id").write({"company_id": False})


def post_init_hook(env):
    _globalize_sequences(env)
```

Because `noupdate="1"` freezes the XML, a database that installed the sequences while they were
still company-bound would never be corrected by the data file. Two paths fix that:

```mermaid
flowchart TD
    A["Install la_recaida_inventory"] --> B{"path"}
    B -->|"fresh install"| C["post_init_hook(env)"]
    B -->|"upgrade over 20.0.1.0"| D["migrations/20.0.1.1.0/post-global-sequences.py"]
    C --> E["_globalize_sequences(env)"]
    D --> F{"version falsy?"}
    F -->|yes| G["return (no-op)"]
    F -->|no| H["api.Environment(cr, SUPERUSER_ID, {})"]
    H --> I["search ir.sequence by code"]
    E --> I
    I --> J["filtered('company_id').write(company_id False)"]
    J --> K["Sequences are shared by every company"]
```

Operational notes:

- **Install-only hook.** Odoo 20 calls `post_init_hook` only when
  `update_operation == 'install'`; a `-u` upgrade does **not** re-run it.
  The migration script exists precisely to cover the upgrade path, and both are idempotent
  (`filtered("company_id")` writes only the rows that are still bound).
- The migration guards on `if not version: return` so a fresh install that runs migrations cannot
  fail on an empty version string.
- `sudo()` is used on purpose: sequence rows may belong to companies the module updater is not a
  member of.
- Both paths write `company_id = False`, not a "shared" record rule: Odoo treats a sequence without
  company as global, and `_lr_register` / `LrWaste.create` / `LrInventoryCount` all resolve the
  sequence with `env["ir.sequence"].sudo().next_by_code(...)` and fall back to `"/"` when missing.
  A missing sequence therefore degrades document numbering, not data integrity.

---

## 5. Shared consumption location

`data/stock_location_data.xml` (`noupdate="1"`) declares one virtual location:

| Field | Value |
|---|---|
| XML id | `la_recaida_inventory.stock_location_consumption` |
| Name | `Consumo La Recaída` |
| `usage` | `production` |
| `company_id` | `False` (shared across companies) |

It is the `location_dest_id` of every ingredient move issued by an `lr.consume.event`, and the
`location_id` (source) of every reversal. Design consequences visible from the bootstrap:

- Because `usage` is `production`, stock leaves the internal bar/kitchen location and is **never**
  received back into valuation through this path — the bar stock is the only real quantity.
- Because `company_id` is empty, a multi-company database shares one sink; the record rules in
  `security/la_recaida_inventory_security.xml` are what actually isolate the *documents*
  (`lr.consume.event`, `lr.waste`, …) per company, not the location.
- Consumption must start from an internal location: `PosOrderLine._lr_source_location()` picks
  `pos.config.lr_bar_location_id` for `kds_station = bar`, `lr_kitchen_location_id` for `kitchen`,
  and falls back to `config.picking_type_id.default_location_src_id`.

---

## 6. Scheduled jobs

`data/ir_cron_data.xml` registers two crons bound to `la_recaida_inventory.model_lr_consume_event`:

| Cron | Interval | Code | Purpose |
|---|---|---|---|
| `cron_lr_consume_retry` | every 5 minutes | `model._lr_cron_retry(limit=50)` | Re-applies events left in `pending`/`error` — the safety net for tablet losses. |
| `cron_lr_consume_archive` | monthly | `model._lr_cron_archive(days=180)` | Sets `active = False` on applied/reverted events older than 180 days. Never deletes stock moves. |

Both are pure ORM batch helpers on `LrConsumeEvent`; their semantics (idempotent registration,
locked application, `IntegrityError` reuse) are documented in
[inventory_consumption_and_86_tracking.md](inventory_consumption_and_86_tracking.md).

---

## 7. Security bootstrap

### 7.1 Group wiring (`security/la_recaida_inventory_security.xml`)

```mermaid
flowchart LR
    GRP["la_recaida_inventory.<br/>group_lr_recipe_manager"] -->|"implied_ids"| POSM["point_of_sale.group_pos_manager"]
    GRP --- PRIV["privilege:<br/>point_of_sale.res_groups_privilege_point_of_sale"]
    GRP -->|"crud on lr.recipe,<br/>lr.recipe.version, lr.recipe.line"| MODELS["recipe models"]
```

`group_lr_recipe_manager` is a **POS privilege** group and implies `point_of_sale.group_pos_manager`,
so a recipe manager is always also a POS manager. `PosConfig._lr_inventory_require_recipe_manager()`
accepts either `la_recaida_inventory.group_lr_recipe_manager` or `base.group_system` (the
break-glass path).

### 7.2 Model ACLs (`security/ir.access.csv`)

| Model | `point_of_sale.group_pos_user` | Manager group |
|---|---|---|
| `lr.recipe` | `r` | `crud` → `group_lr_recipe_manager` |
| `lr.recipe.version` | `r` | `crud` → `group_lr_recipe_manager` |
| `lr.recipe.line` | `r` | `crud` → `group_lr_recipe_manager` |
| `lr.consume.event` | `r` | `crud` → `group_pos_manager` |
| `lr.waste` | `r` | `crud` → `group_pos_manager` |
| `lr.inventory.count` | `r` | `crud` → `group_pos_manager` |
| `lr.inventory.count.line` | `r` | `crud` → `group_pos_manager` |
| `lr.inventory.86` | `r` | `crud` → `group_pos_manager` |

Recipes are the only models governed by the dedicated recipe-manager group; the operational
documents stay with the ordinary POS manager. Console writes never rely on the till user's ACLs to
go further than this: the endpoints in `pos_config_*` call `_lr_admin_require_manager()` /
`_lr_inventory_require_recipe_manager()` and then work with `sudo()`, and the technical consumption
fields on `pos.order.line` are additionally protected by the `_LR_TECHNICAL_FIELDS` /
`_LR_SKIP_CONSUME` sentinel pair
(see [pos_inventory_integration.md](pos_inventory_integration.md)).

### 7.3 Multi-company record rules (`ir.access`)

Odoo 20 merged record rules into `ir.access`: a record without a group is a global restriction, one
with a group is a permission. This module declares only global restrictions, one per model, all of
the form `[('<company path>', 'in', company_ids)]`:

| XML id | Model | Company path |
|---|---|---|
| `access_rule_lr_recipe_company` | `lr.recipe` | `company_id` |
| `access_rule_lr_recipe_version_company` | `lr.recipe.version` | `recipe_id.company_id` |
| `access_rule_lr_recipe_line_company` | `lr.recipe.line` | `version_id.company_id` |
| `access_rule_lr_consume_event_company` | `lr.consume.event` | `company_id` |
| `access_rule_lr_waste_company` | `lr.waste` | `company_id` |
| `access_rule_lr_inventory_count_company` | `lr.inventory.count` | `company_id` |
| `access_rule_lr_inventory_count_line_company` | `lr.inventory.count.line` | `count_id.company_id` |
| `access_rule_lr_inventory_86_company` | `lr.inventory.86` | `company_id` |

*Maintenance observation:* in the current file the ids `access_rule_lr_consume_event_company` and
`access_rule_lr_waste_company` are declared **twice** with identical values. Odoo simply updates the
same XML id the second time, so behaviour is unaffected, but the duplicates are dead weight worth
removing when the file is next touched.

Multi-company isolation is also enforced in Python: `PosOrderLine.create` explicitly backfills
`company_id` from the order, and the console endpoints reject documents from another company with
`AccessError`.

---

## 8. Audit configuration

### 8.1 The problem being solved

`auditlog.rule` carries a hard constraint:

```python
_model_uniq = models.Constraint(
    "unique(model_id)",
    "There is already a rule defined on this model. You cannot define another: please edit the existing one.",
)
```

A plain `<record model="auditlog.rule">` in a data file would therefore fail on any database where
the rule already exists without the module's XML id — a restored backup, a database where the rule
was created by hand, or a partially upgraded one. The rule engine itself (ORM patching, log
creation) is documented in
[auditlog_addon_rule_engine.md](../../Audit_capture,_reporting,_and_compliance/auditlog_addon/auditlog_addon_rule_engine.md).

### 8.2 What gets audited

`models/auditlog_rule.py` declares the target set:

```python
AUDIT_RULES = (
    ("audit_rule_lr_recipe", "lr.recipe", "Auditoria lr.recipe"),
    ("audit_rule_lr_recipe_version", "lr.recipe.version", "Auditoria lr.recipe.version"),
    ("audit_rule_lr_waste", "lr.waste", "Auditoria lr.waste"),
    ("audit_rule_lr_inventory_count", "lr.inventory.count", "Auditoria lr.inventory.count"),
)
```

| Model | Why it is audited |
|---|---|
| `lr.recipe` | The recipe master decides what leaves stock for every sale; edits are financially relevant. |
| `lr.recipe.version` | Versions carry the cost/ingredient snapshot used to compute consumption. |
| `lr.waste` | Waste is a direct stock loss a manager can create by hand. |
| `lr.inventory.count` | Applied counts move stock; only `note` may change afterwards. |

`lr.consume.event` is deliberately **not** audited by auditlog — it is already an append-only
forensic ledger with its own `attempts`/`last_error`/`kind`/`seq` columns and unique constraint.

### 8.3 The idempotent create-or-link algorithm

```mermaid
flowchart TD
    START["lr_ensure_inventory_audit_rules()"] --> LOOP["for xmlid_name, model_name, label in AUDIT_RULES"]
    LOOP --> FIND{"existing auditlog.rule<br/>for model_name?"}
    FIND -->|yes| XML
    FIND -->|no| MODELQ{"ir.model exists<br/>for model_name?"}
    MODELQ -->|no| SKIP["_logger.warning, continue"]
    MODELQ -->|yes| CREATE["create rule:<br/>state=confirmed<br/>log_create/write/unlink=True"]
    CREATE --> XML{"ir.model.data row for<br/>la_recaida_inventory.xmlid_name?"}
    XML -->|no| NEWDATA["ir.model.data.create<br/>model=auditlog.rule, noupdate=True"]
    XML -->|"yes but res_id/model wrong<br/>or noupdate False"| FIX["ir.model.data.write corrected<br/>res_id, model, noupdate"]
    XML -->|"yes and already correct"| NEXT
    NEWDATA --> NEXT["linked += 1"]
    FIX --> NEXT
    NEXT --> LOOP
    LOOP --> DONE["_logger.info<br/>return (linked, created)"]
```

Key properties:

- **Never duplicates.** It always searches the rule first by `model_id.model`, which is what the
  unique constraint keys on. Rules created by hand, by a backup restore, or by an earlier version
  are adopted rather than re-created.
- **Repairs the XML id.** If the `ir.model.data` row exists but points at a different rule (or
  `noupdate` is `False`), the row is rewritten. `noupdate=True` is enforced so a later `-u` cannot
  overwrite the operator's rule tuning (extra fields to exclude, users to exclude, `log_read`).
- **Missing model is not fatal.** If `ir.model` has no row for the model (partial database, model
  removed), it logs a warning and skips that rule, which keeps the module updatable.
- **Return value** `(linked, created)` is logged at INFO: `reglas auditlog enlazadas=N creadas=M`.
- **Native `sudo()` semantics:** the function runs as the updater; the rules are created
  `state = "confirmed"` so `_register_hook()` patches the ORM immediately, without the manager
  needing to visit `auditlog.rule` and confirm.

### 8.4 When the bootstrap runs

```mermaid
flowchart TD
    I["-i la_recaida_inventory"] --> F1["data/auditlog_rules.xml <function><br/>lr_ensure_inventory_audit_rules()"]
    U["-u la_recaida_inventory"] --> F1
    R["database restored / rules without xmlid"] --> S["odoo shell<br/>CONFIRM_DESTRUCTIVE=1<br/>< scripts/fix_auditlog_rules.py"]
    F1 --> L["create-or-link 4 rules + xmlids"]
    S --> L
    L --> OK["Rules confirmed and registered"]
```

- `data/auditlog_rules.xml` holds **no** `<record>`; only a `<function>` call:
  `<function model="auditlog.rule" name="lr_ensure_inventory_audit_rules" eval="[]"/>`.
  Because the enclosing `<odoo>` is *not* `noupdate`, the function runs on every install **and**
  every upgrade — this is the reason an upgrade heals a database whose rule lost its XML id, while
  `post_init_hook` alone would not (it is install-only).
- Contrast with the twin implementation in `la_recaida_pos_admin`, which owns
  `lr_ensure_pos_audit_rules` for its own model set and covers it from a `post_init_hook` **plus**
  its own `data/auditlog_rules.xml` `<function>`. This module follows the same pattern without
  needing a hook, since its only hook work is the sequence globalization.
  See [pos_admin_backend_models_audit_rule_bootstrap.md](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_backend_models/pos_admin_backend_models_audit_rule_bootstrap.md).
- Manual recovery for legacy databases is `scripts/fix_auditlog_rules.py`
  (`CONFIRM_DESTRUCTIVE=1 odoo shell -d DB --no-http < scripts/fix_auditlog_rules.py`), a pure-ORM,
  idempotent wrapper around the same create-or-link logic; see
  [odoo_operations_and_data_scripts.md](../../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts.md)
  and, for the shell invocation through the container entrypoint,
  [container_deployment_and_bootstrap.md](../../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md).

### 8.5 Verification checklist

After installing or upgrading:

1. `auditlog.rule` contains exactly one `confirmed` rule per model listed in §8.2 — no duplicates,
   no extra rules on the same `model_id`.
2. `ir.model.data` has four rows under module `la_recaida_inventory` with `noupdate = True` pointing
   at those rules.
3. The module log shows `la_recaida_inventory: reglas auditlog enlazadas=4 creadas=…`.
4. Editing a recipe, a waste or an applied count from the POS console produces `auditlog.log` rows
   (verify from the *View logs* action that `auditlog.rule.set_to_confirmed` attached to the model).
5. `ir.sequence` rows with codes `lr.consume.event`, `lr.waste`, `lr.inventory.count` all have an
   empty `company_id`.
6. `stock.location` `la_recaida_inventory.stock_location_consumption` exists with
   `usage = production` and empty `company_id`.
7. Crons `cron_lr_consume_retry` and `cron_lr_consume_archive` are active.

---

## 9. Failure modes owned by this layer

| Symptom | Root cause | Fix |
|---|---|---|
| `-u la_recaida_inventory` aborts with *"There is already a rule defined on this model"* | A rule exists without the module XML id, and the data file used a plain `<record>`. | Should not happen: the `<function>` creates-or-links. If a customisation reintroduced a record, restore the `<function>` and run the recovery script. |
| Documents numbered `"/"` | The sequence was not seeded (dropped database with `noupdate` remnants) or belongs to another company. | Re-run `-u la_recaida_inventory`; if the sequence exists but is company-bound, re-run the globalization (hook/migration logic is idempotent). |
| Consumption stops with *"El evento no tiene ubicación de destino"* / warnings about the consumption location | `stock_location_consumption` missing from the registry. | Re-install/upgrade the module; the location is `noupdate="1"`, so deleting it manually requires re-creating it with the same XML id. |
| Audit log empty even though the rule exists | Rule left in `draft` (never confirmed), or the auditor excluded the user/fields. | Confirm the rule from `auditlog.rule` (which patches the ORM) and check `users_to_exclude_ids` / `fields_to_exclude_ids`. |
| Recipe edits invisible to a `group_lr_recipe_manager` user | Group not implied from the POS privilege or user not in the group. | Assign `group_lr_recipe_manager`; the group implies `point_of_sale.group_pos_manager`. |

---

## 10. Related pages

- Addon overview: [la_recaida_inventory_addon.md](../la_recaida_inventory_addon.md)
- Hub: [Workforce and inventory resource controls](../../Workforce_and_inventory_resource_controls.md)
- Audit capture stack: [Audit_capture,_reporting,_and_compliance.md](../../Audit_capture,_reporting,_and_compliance.md)
  and [auditlog_addon.md](../../Audit_capture,_reporting,_and_compliance/auditlog_addon.md)
- Peer bootstrap with the same pattern: [addon_bootstrap_and_registration.md](../la_recaida_employees_addon/addon_bootstrap_and_registration.md)
- Deployment/bootstrap of the runtime that runs the code: [container_deployment_and_bootstrap.md](../../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md)
