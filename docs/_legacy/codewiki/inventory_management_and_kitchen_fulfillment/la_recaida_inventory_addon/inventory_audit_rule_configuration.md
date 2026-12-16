# Inventory Audit Rule Configuration

Module: `extra-addons/la_recaida_inventory` — Odoo 20.0.1.6.0 (`La Recaída Inventario`)

> **Scope of this page.** The add-on bootstrapping layer of `la_recaida_inventory`: the manifest and
> `data` pipeline, the install-time hooks, the `20.0.1.1.0` migration, and the idempotent
> `auditlog.rule` provisioning (`AuditlogRule.lr_ensure_inventory_audit_rules`). The business models of
> the add-on are documented in [recipe_consumption_and_stock_integration.md](recipe_consumption_and_stock_integration.md),
> [inventory_control_and_availability.md](inventory_control_and_availability.md) and
> [pos_inventory_integration.md](pos_inventory_integration.md). Parent page: [la_recaida_inventory_addon.md](../la_recaida_inventory_addon.md).

---

## 1. Purpose

`la_recaida_inventory` adds recipes, consumption, waste and physical counts to the POS. Because those
records are **the evidence for food-cost and shrink disputes**, every write on them must be traceable.
This configuration slice is responsible for:

1. **Declaring the add-on** to Odoo (name, version `20.0.1.6.0`, dependency chain, XML data files,
   `post_init_hook`).
2. **Guaranteeing one `auditlog.rule` per inventory model** — created if missing, adopted if it already
   exists — *without ever breaking an install or a `-u la_recaida_inventory` upgrade*, despite the
   `auditlog_rule_model_uniq` constraint on `auditlog.rule`.
3. **Stamping the stable XML IDs** (`ir.model.data`, `noupdate=True`) on those rules so future upgrades
   resolve to the same records instead of attempting a duplicate insert.
4. **Normalising the add-on's sequences** (`lr.consume.event`, `lr.waste`, `lr.inventory.count`) to be
   company-agnostic, both at install time (`post_init_hook`) and on upgrade (`20.0.1.1.0` migration).

The design goal, stated in the source comments, is *idempotency*: running install, upgrade or a data
reload any number of times must converge on the same four confirmed rules and the same four XML IDs.

---

## 2. Component inventory

| Component | File | Role |
|---|---|---|
| `__file__` (package init) | `extra-addons/la_recaida_inventory/__init__.py` | Imports `models` (registers the model extensions) and `post_init_hook` from `hooks.py`. |
| `__file__` (manifest) | `extra-addons/la_recaida_inventory/__manifest__.py` | Declares dependencies, the ordered `data` list (including `data/auditlog_rules.xml`) and the `post_init_hook`. |
| `post_init_hook` / `_globalize_sequences` | `extra-addons/la_recaida_inventory/hooks.py` | Install-time hook: strips `company_id` from the three inventory sequences so they are shared across companies. |
| `migrate` | `extra-addons/la_recaida_inventory/migrations/20.0.1.1.0/post-global-sequences.py` | Same sequence globalisation, applied once when upgrading from a version below `20.0.1.1.0`. |
| `__file__` (models init) | `extra-addons/la_recaida_inventory/models/__init__.py` | Import order of model extensions; `auditlog_rule` is imported first. |
| `AuditlogRule` | `extra-addons/la_recaida_inventory/models/auditlog_rule.py` | `_inherit = "auditlog.rule"`, adds `lr_ensure_inventory_audit_rules()` and the `AUDIT_RULES` catalogue. |
| Data trigger | `extra-addons/la_recaida_inventory/data/auditlog_rules.xml` | `<function model="auditlog.rule" name="lr_ensure_inventory_audit_rules" eval="[]"/>` — runs on every install **and** every module update. |

Supporting (not part of this page's files, but required): the third-party `auditlog` add-on
(see [auditlog_addon_rule_engine.md](../../audit_compliance_and_quality_assurance/auditlog_addon/auditlog_addon_rule_engine.md))
and `auditlog.rule` itself.

---

## 3. Architecture

```mermaid
flowchart TD
    subgraph Manifest["__manifest__.py (20.0.1.6.0)"]
        DEP["depends: stock, la_recaida_kds, la_recaida_pos_ops, la_recaida_pos_admin"]
        DATA["data[] ordered load"]
        HOOK["post_init_hook"]
    end

    subgraph DataFiles["XML data pipeline"]
        SEC["security/la_recaida_inventory_security.xml + ir.access.csv"]
        SEQ["data/ir_sequence_data.xml"]
        LOC["data/stock_location_data.xml"]
        RULESXML["data/auditlog_rules.xml: function lr_ensure_inventory_audit_rules"]
        CRON["data/ir_cron_data.xml"]
        VIEWS["views/*.xml + views/menu.xml"]
    end

    subgraph Python["Python layer"]
        INIT["__init__.py"]
        HOOKS["hooks.py: post_init_hook -> _globalize_sequences"]
        MODELS["models/__init__.py"]
        AUDIT["models/auditlog_rule.py: AuditlogRule"]
        MIG["migrations/20.0.1.1.0/post-global-sequences.py: migrate"]
    end

    subgraph Targets["Records written"]
        AR["auditlog.rule (4 confirmed rules)"]
        IMD["ir.model.data (xmlid, noupdate=True)"]
        IRSEQ["ir.sequence (company_id = False)"]
        LOGS["auditlog.log / auditlog.log.line (generated at runtime)"]
    end

    DATA --> SEC --> SEQ --> LOC --> RULESXML --> CRON --> VIEWS
    HOOK --> HOOKS
    INIT --> MODELS
    MODELS --> AUDIT
    RULESXML --> AUDIT
    AUDIT --> AR
    AUDIT --> IMD
    HOOKS --> IRSEQ
    MIG --> IRSEQ
    AR --> LOGS
    DEP --> AUD
    AUD["auditlog add-on rule engine (auditlog.rule)"] --> AR
```

### 3.1 Dependency position

`la_recaida_inventory` sits on top of the POS operations stack:

```mermaid
flowchart LR
    STOCK["stock (Odoo core)"] --> INV["la_recaida_inventory"]
    KDS["la_recaida_kds"] --> INV
    OPS["la_recaida_pos_ops"] --> INV
    ADMIN["la_recaida_pos_admin"] --> INV
    AUDITLOG["auditlog"] -.->|transitive: declared by la_recaida_pos_admin| INV
    INV --> AUDIT["la_recaida_audit (depends on la_recaida_inventory)"]
```

> **Note on the `auditlog` dependency.** `__manifest__.py` does **not** list `auditlog` directly; it is
> pulled in transitively because `la_recaida_pos_admin` depends on it. The manifest XML
> (`data/auditlog_rules.xml`) calls a method on `auditlog.rule`, so the module will only load while
> `auditlog` is installed — which is guaranteed by the declared chain. If `la_recaida_pos_admin` ever
> drops its `auditlog` dependency, this add-on must add `auditlog` explicitly.

---

## 4. Audit rule catalogue

The `AUDIT_RULES` tuple in `models/auditlog_rule.py` is the single source of truth for what gets audited:

| XML ID (module `la_recaida_inventory`) | Audited model (`ir.model.model`) | Rule name | Target business area |
|---|---|---|---|
| `audit_rule_lr_recipe` | `lr.recipe` | `Auditoria lr.recipe` | Recipe header (product, active flag, company) |
| `audit_rule_lr_recipe_version` | `lr.recipe.version` | `Auditoria lr.recipe.version` | Published versions, yields, cost snapshots |
| `audit_rule_lr_waste` | `lr.waste` | `Auditoria lr.waste` | Waste tickets (qty, reason, stock move) |
| `audit_rule_lr_inventory_count` | `lr.inventory.count` | `Auditoria lr.inventory.count` | Physical count sheets and their apply action |

Each rule is created with:

```python
{
    "name": label,
    "model_id": model_record.id,
    "state": "confirmed",     # active: ORM methods get patched
    "log_create": True,
    "log_write": True,
    "log_unlink": True,
}
```

`log_read`, `log_export_data` and `capture_record` are **not** set, so the rules inherit the
`auditlog.rule` defaults (`log_read = False`, `log_export_data = True`, `capture_record = False`) and
`log_type = "full"`. Consequence:

- **Reads are not logged** — the query volume of the POS would be prohibitive.
- **`full` logging** means the *previous* value of every changed field is stored in
  `auditlog.log.line`, which is what makes a "who lowered the yield of this recipe" question answerable.
- `state = "confirmed"` means `auditlog.rule._register_hook()` patches `create` / `write` / `unlink`
  (and `export_data`) on those four models the next time the registry loads.

The exact mechanics of the patch (method wrapping, `DictDiffer` diffing, log line creation) belong to
the auditlog add-on and are documented in
[auditlog_addon_rule_engine.md](../../audit_compliance_and_quality_assurance/auditlog_addon/auditlog_addon_rule_engine.md).

---

## 5. Provisioning logic: `lr_ensure_inventory_audit_rules`

`AuditlogRule.lr_ensure_inventory_audit_rules()` is an `@api.model` method that returns
`(linked, created)` and is safe to call repeatedly.

### 5.1 Why not plain `<record>` XML?

`auditlog.rule` declares a hard uniqueness constraint:

```
_model_uniq = models.Constraint("unique(model_id)", "There is already a rule defined on this model.")
```

A restored database (production clone, backup restore, or a rule created by hand from the UI) can
contain a rule on `lr.waste` **without** the `la_recaida_inventory.audit_rule_lr_waste` XML ID. A plain
`<record id="audit_rule_lr_waste" model="auditlog.rule">` would then try to `create` a second rule on
the same model and abort the whole module update with a unique-constraint error. This is the failure
mode the module is written to avoid; the same pattern exists in
[la_recaida_pos_admin's audit rule configuration](../../pos_administration_and_configuration/la_recaida_pos_admin_addon/audit_rule_configuration.md).

### 5.2 Decision flow

```mermaid
flowchart TD
    START["lr_ensure_inventory_audit_rules()"] --> LOOP["for each (xmlid_name, model_name, label) in AUDIT_RULES"]
    LOOP --> SEARCH["Rule.search([model_id.model = model_name], limit=1)"]
    SEARCH --> FOUND{"rule found?"}
    FOUND -->|yes| LINK
    FOUND -->|no| MODEL{"ir.model exists for model_name?"}
    MODEL -->|no| WARN["_logger.warning: modelo inexistente, regla omitida"] --> NEXT["next item"]
    MODEL -->|yes| CREATE["Rule.create(name, model_id, state=confirmed, log_create/write/unlink=True)"]
    CREATE --> COUNT["created += 1"] --> LINK
    LINK["ir.model.data search by (module=la_recaida_inventory, name=xmlid_name)"]
    LINK --> EXISTS{"xmlid exists?"}
    EXISTS -->|yes| CHECK{"res_id != rule.id OR model != auditlog.rule OR noupdate is False?"}
    CHECK -->|yes| WRITE["existing.write(values)"] --> INC["linked += 1"]
    CHECK -->|no| INC
    EXISTS -->|no| NEW["ir.model.data.create(module, name, model=auditlog.rule, res_id, noupdate=True)"] --> INC
    INC --> NEXT
    NEXT --> DONE["_logger.info linked=%d created=%d; return (linked, created)"]
```

Key properties:

- **Adoption over duplication.** The lookup is by `model_id.model`, not by XML ID, so a pre-existing
  rule (with any name) is adopted and *rewritten in place* by the XML-ID linkage step rather than
  duplicated.
- **No exception on missing models.** If `lr.recipe.version` were removed, the loop logs a warning and
  skips that rule; the remaining rules are still provisioned. This keeps the module installable on
  partially migrated databases.
- **`noupdate=True`** protects the XML ID from being reset by later data reloads, so the rule keeps
  pointing at the same record even if the database is edited manually in between.
- **Self-healing linkage.** If a previous run created the XML ID pointing at a stale record, the
  `existing.res_id != rule.id` branch re-points it.

### 5.3 Trigger points

```mermaid
sequenceDiagram
    participant U as Operator
    participant O as Odoo module loader
    participant X as data/auditlog_rules.xml
    participant R as auditlog.rule
    participant D as ir.model.data
    participant H as hooks.py

    U->>O: install or -u la_recaida_inventory
    O->>O: load manifest data[] in order (security, sequences, locations, auditlog_rules, cron, views)
    O->>X: execute function element
    X->>R: lr_ensure_inventory_audit_rules()
    R->>R: search rule by model_id.model, create if missing, state=confirmed
    R->>D: ensure xmlid la_recaida_inventory.audit_rule_*
    R-->>X: return (linked, created)
    O->>H: post_init_hook(env) -- install only
    H->>H: _globalize_sequences(env): company_id = False on 3 sequences
    H-->>O: done
    Note over R: next registry load patches create/write/unlink on the 4 models
```

The XML `<function>` covers **both** install and update (data files are re-evaluated on `-u`), which is
what makes the rule linkage self-healing on every upgrade. `post_init_hook` runs only on fresh install
and does **not** call `lr_ensure_inventory_audit_rules()` — unlike `la_recaida_pos_admin`, whose hook
also ensures its rules under a `try/except`. The inventory XML function is therefore the sole trigger
for rule creation; manual curing of a broken database must call the method by hand (see §7).

---

## 6. Sequence globalisation

Two code paths do the same thing, for two different lifecycles.

`_globalize_sequences(env)` in `hooks.py`:

```python
SEQUENCE_CODES = ("lr.consume.event", "lr.waste", "lr.inventory.count")

def _globalize_sequences(env):
    sequences = env["ir.sequence"].sudo().search([("code", "in", SEQUENCE_CODES)])
    sequences.filtered("company_id").write({"company_id": False})
```

`migrate(cr, version)` in `migrations/20.0.1.1.0/post-global-sequences.py` builds an
`api.Environment(cr, SUPERUSER_ID, {})` and performs the same filter + write, returning early when
`version` is falsy (fresh install — the hook already covered it).

Behaviour and intent:

| Aspect | Detail |
|---|---|
| Affected sequences | `lr.consume.event` (consumption events), `lr.waste` (waste tickets), `lr.inventory.count` (count sheets) — all also defined in `data/ir_sequence_data.xml` with `company_id eval="False"` |
| Why global | The pilot ran single-company; on a multi-company database a company-bound sequence would leave a second company with no number series and break ticket creation |
| Idempotency | `filtered("company_id")` only writes rows that are still company-bound, so repeated runs are no-ops |
| Timing | Install → `post_init_hook`; upgrade from `< 20.0.1.1.0` → migration script |
| Privileges | Both run with `sudo()` / `SUPERUSER_ID`, so the operator does not need sequence write rights |

Note the two write paths use *different* lookup styles (`search()` + `filtered()` vs. `filtered("company_id")`
on a search) but the same `SEQUENCE_CODES` semantics; the migration hardcodes the tuple instead of
importing `SEQUENCE_CODES` from `hooks.py`, which is intentional — migration scripts must keep working
even if the live constant changes later.

---

## 7. Operations runbook

### Verify the rules after an install or upgrade

```text
auditlog.rule: filter on Model = lr.recipe / lr.recipe.version / lr.waste / lr.inventory.count
  - State must be "Confirmed"
  - Create / Write / Delete checkboxes must be ticked
  - Technical settings → External IDs: la_recaida_inventory.audit_rule_*
```

Or from an Odoo shell:

```python
rules = env["auditlog.rule"].search([("model_id.model", "like", "lr.%")])
print(rules.mapped(lambda r: (r.model_id.model, r.state, r.log_create, r.log_write, r.log_unlink)))
print(env["auditlog.rule"].lr_ensure_inventory_audit_rules())  # -> (linked, created)
```

### Cure a database where the rule exists without its XML ID

The method is idempotent, so simply re-run it (from a shell, or by upgrading the module):

```python
linked, created = env["auditlog.rule"].lr_ensure_inventory_audit_rules()
print(f"Reglas auditlog inventario: enlazadas={linked} creadas={created}")
env.cr.commit()
```

The equivalent manual, confirm-guarded script for the POS-admin rules is
[`scripts/fix_auditlog_rules.py`](../../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_pos_data_and_session_fixes.md)
(it calls `lr_ensure_pos_audit_rules`, not the inventory variant).

### Symptom → cause table

| Symptom | Likely cause | Action |
|---|---|---|
| `-u la_recaida_inventory` fails with `auditlog_rule_model_uniq` / "There is already a rule defined on this model" | A rule for `lr.waste` (or another) exists without the module XML ID and an old-style `<record>` is being loaded | Confirm the manifest loads `data/auditlog_rules.xml` (function, not record), then re-run the linkage method above |
| No entries in `auditlog.log` for recipe or waste changes | Rules left in `draft`, or `log_create/write/unlink` unticked | Run `lr_ensure_inventory_audit_rules()` — it does not flip `state` of an adopted rule, so confirm it manually in the UI |
| Repeated numbers after a multi-company setup (e.g. two companies both producing `MERMA/2025/00001`) | Sequences still bound to a company | Set `company_id` to empty on the three sequences, or re-run `_globalize_sequences` / the migration |
| Module install fails on a database missing a model | `auditlog` not present, or a target model removed | Check the install log for `la_recaida_inventory: modelo ... inexistente, regla omitida` (a warning, not an error) |

---

## 8. Manifest contract

The parts of `__manifest__.py` that this page owns:

```python
"version": "20.0.1.6.0",
"depends": ["stock", "la_recaida_kds", "la_recaida_pos_ops", "la_recaida_pos_admin"],
"data": [
    "security/la_recaida_inventory_security.xml",
    "security/ir.access.csv",
    "data/ir_sequence_data.xml",
    "data/stock_location_data.xml",
    "data/auditlog_rules.xml",      # <-- triggers lr_ensure_inventory_audit_rules
    "data/ir_cron_data.xml",
    "views/lr_recipe_views.xml",
    "views/lr_consume_event_views.xml",
    "views/lr_waste_views.xml",
    "views/lr_inventory_count_views.xml",
    "views/pos_config_views.xml",
    "views/menu.xml",
],
"post_init_hook": "post_init_hook",
"installable": True,
"license": "LGPL-3",
```

Ordering matters: access rights and sequences are loaded before `data/auditlog_rules.xml`, and views
after it. The rules themselves need only `auditlog.rule` and `ir.model.data`, both available at that
point.

---

## 9. How this fits the wider system

```mermaid
flowchart LR
    subgraph Inventory["la_recaida_inventory"]
        REC["lr.recipe / lr.recipe.version"]
        WASTE["lr.waste"]
        COUNT["lr.inventory.count"]
    end

    AUDIT["la_recaida_inventory.AuditlogRule"] -->|provisions| RULES["auditlog.rule x4 (confirmed)"]
    RULES -->|patches ORM| REC
    RULES -->|patches ORM| WASTE
    RULES -->|patches ORM| COUNT
    REC --> LOG["auditlog.log / auditlog.log.line (full diff)"]
    WASTE --> LOG
    COUNT --> LOG

    REC --> REPORT["la_recaida_audit: lr.audit.report inventory variance"]
    WASTE --> REPORT
    COUNT --> REPORT
    REPORT --> EVID["lr.audit.pack evidence pack / CSV / PDF"]
```

- **Downstream reporting.** `la_recaida_audit` (which depends on this module) builds its *Variación de
  inventario* section from the same three models (`stock.move` linked to consumption events, `lr.waste`,
  and applied `lr.inventory.count.line`). The auditlog trail provisioned here is the immutable
  counterpart of those aggregates — see [la_recaida_audit_addon.md](../../audit_compliance_and_quality_assurance/la_recaida_audit_addon.md).
- **Parallel implementations to keep in sync.** The same idempotent-provisioning pattern is used by
  [la_recaida_pos_admin](../../pos_administration_and_configuration/la_recaida_pos_admin_addon/audit_rule_configuration.md)
  (`lr_ensure_pos_audit_rules`, with a `<function>` in XML *and* a `post_init_hook` wrapper). Any change
  to the pattern (e.g. new `auditlog.rule` fields, excluding noisy fields via `fields_to_exclude_ids`)
  should be applied to both.
- **Deployment context.** The add-on is loaded by the Odoo container defined in `docker-compose.yml`
  (service `odoo`, extra add-ons path `extra-addons`); module versions here (`20.0.1.6.0`) are the ones
  upgraded by `-u` during deployment.

---

## 10. Design notes and caveats

1. **Rule names are plain ASCII without accents** (`Auditoria lr.recipe`) even though the rest of the
   add-on's user-facing strings are accented Spanish. Cosmetic, but it makes the rules easy to grep.
2. **`state` is not forced on adopted rules.** The method creates missing rules as `confirmed`, but if
   an existing rule was left in `draft` it only re-points the XML ID. An operator must confirm it in the
   UI for logging to start.
3. **No `fields_to_exclude_ids` tuning.** All fields are logged (`get_auditlog_fields` = all stored
   fields). On a recipe version with many computed-cost fields this produces wide `auditlog.log.line`
   rows; if log volume becomes a concern, add exclusions to the created rules rather than lowering
   `log_type` to `fast` (which would lose the previous values that make the audit useful).
4. **`post_init_hook` swallows nothing.** Unlike the POS-admin hook, `la_recaida_inventory.post_init_hook`
   is purely `_globalize_sequences(env)` and has no try/except; a failure there would block the install.
   The rule provisioning is deliberately kept out of the hook to avoid that risk and lives in the XML
   `<function>`, which Odoo evaluates during the module's data phase.
5. **Migration scripts are frozen.** `20.0.1.1.0/post-global-sequences.py` duplicates the sequence code
   list rather than importing it — do not refactor it to import from `hooks.py`.
