# Audit Rule Configuration (`la_recaida_pos_admin`)

## Introduction

This module is the **seeding / binding seam** of `la_recaida_pos_admin`
(`extra-addons/la_recaida_pos_admin/`). It answers one question:

> *Which models of the POS administration surface must be audited, and how do we
> guarantee that the corresponding `auditlog.rule` records exist — and stay bound
> to their XML IDs — in every database, however that database was created?*

It does **not** implement auditing itself. The recording machinery (method patching,
log creation, diffs) lives in the `auditlog` addon and is documented in
[Auditlog Addon – Rule Engine](../../audit_compliance_and_quality_assurance/auditlog_addon/auditlog_addon_rule_engine.md)
and [Auditlog Addon – Log Models](../../audit_compliance_and_quality_assurance/auditlog_addon/auditlog_addon_log_models.md).
What this module adds is a small, defensive **declarative rule catalogue** plus an
**idempotent reconciliation routine** that is executed at install time, on every
module upgrade, and on demand from a script.

| Component | Kind | Responsibility |
|-----------|------|----------------|
| `__manifest__.py` | manifest | Declares `auditlog` as a dependency and loads `data/auditlog_rules.xml`; registers `post_init_hook`. |
| `__init__.py` | package init | Imports `hooks`, `models`, `controllers` and re-exports `post_init_hook`. |
| `hooks.py::post_init_hook(env)` | install hook | Calls the reconciliation routine on first install, swallowing any error so an installation can never be blocked. |
| `models/auditlog_rule.py::AuditlogRule.lr_ensure_pos_audit_rules()` | `models.Model` (`_inherit = "auditlog.rule"`) | The catalogue (`AUDIT_RULES`) and the create-or-bind algorithm over `auditlog.rule` + `ir.model.data`. |
| `data/auditlog_rules.xml` | data file | A single `<function model="auditlog.rule" name="lr_ensure_pos_audit_rules" eval="[]"/>` executed on every `-u` upgrade. |
| `scripts/fix_auditlog_rules.py` | operational script | Manual, auditable entry point that runs the same routine from `odoo shell` against a database in doubt. |

Related pages:
[POS Admin Addon](../la_recaida_pos_admin_addon.md) ·
[Core Models](pos_admin_core_models.md) ·
[Customer Display](customer_display_controller.md) ·
[Frontend Screens](pos_admin_frontend_screens.md) ·
[Inventory Audit Rule Configuration](../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/inventory_audit_rule_configuration.md)

---

## Role in the System

```mermaid
flowchart TD
    subgraph Decl["Declaration (this module)"]
        MANIFEST["__manifest__.py<br/>depends: auditlog<br/>data: data/auditlog_rules.xml"]
        CATALOG["AUDIT_RULES tuple<br/>8 modelos"]
        ENSURE["auditlog.rule<br/>lr_ensure_pos_audit_rules()"]
        HOOK["hooks.py post_init_hook"]
        XML["data/auditlog_rules.xml<br/>function call"]
    end

    subgraph Recovery["Manual recovery"]
        SCRIPT["scripts/fix_auditlog_rules.py<br/>odoo shell + CONFIRM_DESTRUCTIVE=1"]
    end

    subgraph Engine["auditlog addon"]
        RULE["auditlog.rule<br/>_model_uniq unique(model_id)"]
        REG["_register_hook / _patch_methods"]
        LOG["auditlog.log + auditlog.log.line"]
    end

    subgraph Data["Framework tables"]
        IMD["ir.model.data<br/>module=la_recaida_pos_admin"]
        IRM["ir.model"]
    end

    subgraph Target["Audited models"]
        T1["pos.config · pos.order · pos.session"]
        T2["hr.employee · kds.printer"]
        T3["lr.pos.operation · lr.table.reservation · lr.pos.cash.drawer"]
    end

    MANIFEST --> HOOK --> ENSURE
    MANIFEST --> XML --> ENSURE
    SCRIPT --> ENSURE
    CATALOG --> ENSURE
    ENSURE -->|"search / create"| RULE
    ENSURE -->|"create / write xmlid"| IMD
    ENSURE -->|"resolve model"| IRM
    RULE --> REG
    REG -->|"patches CRUD"| T1
    REG --> T2
    REG --> T3
    REG --> LOG
```

---

## The Audited Model Catalogue

`AUDIT_RULES` is a tuple of `(xmlid_name, technical_model, visible_label)` entries
defined at module level in `models/auditlog_rule.py`. Every rule is created in
`state = "confirmed"` with `log_create`, `log_write` and `log_unlink` enabled —
i.e. the full CRUD write/delete/create trail, but **no** read logging (`log_read`
stays `False`) and no export logging.

| XML ID (module `la_recaida_pos_admin`) | Model | Label | Why it is audited |
|---|---|---|---|
| `audit_rule_pos_config` | `pos.config` | Auditoria pos.config | Console/printer/cash-control settings of a point of sale. |
| `audit_rule_pos_order` | `pos.order` | Auditoria pos.order | Order-level tampering (totals, state, refunds). |
| `audit_rule_pos_session` | `pos.session` | Auditoria pos.session | Session open/close and bank deposit fields enforced by [Core Models – Session Deposit](pos_admin_core_models/pos_admin_core_models_session_deposit.md). |
| `audit_rule_hr_employee` | `hr.employee` | Auditoria hr.employee | Cashier/PIN identity changes owned by [Employees Addon](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md). |
| `audit_rule_kds_printer` | `kds.printer` | Auditoria kds.printer | Kitchen printer routing from [KDS Addon](../../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md). |
| `audit_rule_lr_pos_operation` | `lr.pos.operation` | Auditoria lr.pos.operation | Sensitive POS operations (discounts, cancellations, approvals) logged by [POS Ops Addon](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md). |
| `audit_rule_lr_reservation` | `lr.table.reservation` | Auditoria lr.table.reservation | Table reservations on the floor plan. |
| `audit_rule_lr_pos_cash_drawer` | `lr.pos.cash.drawer` | Auditoria lr.pos.cash.drawer | Cash drawer movements. |

---

## Why a Python Routine Instead of `<record>` Data

`auditlog` enforces a **hard uniqueness constraint per model** on the rule table:

```python
_model_uniq = models.Constraint(
    "unique(model_id)",
    "There is already a rule defined on this model. ...",
)
```

Consequences for declarative XML seeding:

* A plain `<record model="auditlog.rule">` for `pos.order` fails with a
  `unique(model_id)` violation whenever the database already holds a rule for that
  model — which is exactly the state of a **restored production dump** or a database
  where an administrator created the rule by hand through the UI.
* Because the failure happens during module loading, `-u la_recaida_pos_admin`
  (and therefore any deployment that upgrades the addon, see
  [Runtime Deployment Configuration](../../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md))
  aborts.
* Rules created through the UI also have **no XML ID**, so later data updates
  cannot reference them at all.

`lr_ensure_pos_audit_rules()` replaces the declarative record with a **reconcile**
step that adopts whatever rule already exists for a model and only then (re)binds
the XML ID in `ir.model.data` with `noupdate=True`, so routine upgrades do not
overwrite manual tuning (e.g. adding `users_to_exclude_ids`).

---

## Reconciliation Algorithm

```mermaid
flowchart TD
    START["lr_ensure_pos_audit_rules()"] --> LOOP{"for each entry in AUDIT_RULES"}
    LOOP --> FIND["rule = auditlog.rule.search(<br/>model_id.model = model_name, limit=1)"]
    FIND --> EXISTS{"rule found?"}
    EXISTS -- "yes" --> DATA["ir.model.data.search(<br/>module=la_recaida_pos_admin, name=xmlid)"]
    EXISTS -- "no" --> MODEL["ir.model.search(model = model_name)"]
    MODEL --> HASMODEL{"ir.model exists?"}
    HASMODEL -- "no" --> WARN["_logger.warning: modelo inexistente,<br/>regla omitida"] --> LOOP
    HASMODEL -- "yes" --> CREATE["auditlog.rule.create(<br/>state=confirmed,<br/>log_create/write/unlink=True)"]
    CREATE --> INC["created += 1"] --> DATA
    DATA --> DATAEXISTS{"xmlid record found?"}
    DATAEXISTS -- "no" --> DCREATE["ir.model.data.create(<br/>model=auditlog.rule, res_id=rule.id,<br/>noupdate=True)"] --> LINK["linked += 1"]
    DATAEXISTS -- "yes" --> DRIFT{"res_id, model or<br/>noupdate out of sync?"}
    DRIFT -- "no" --> LINK
    DRIFT -- "yes" --> DWRITE["ir.model.data.write(values)"] --> LINK
    LINK --> LOOP
    LOOP -- "done" --> LOG["_logger.info:<br/>enlazadas=%d creadas=%d"]
    LOG --> RET["return (linked, created)"]
```

Key behaviours:

| Behaviour | Detail |
|---|---|
| **Search by model, not by name** | Lookup is `("model_id.model", "=", model_name)`, so rules renamed by an administrator are still recognised. |
| **Missing model tolerated** | If `ir.model` has no row for a technical model (addon not installed / temporarily unavailable), the entry is skipped with a warning; the other rules are still processed. |
| **XML ID namespace** | All bindings live under module `la_recaida_pos_admin`, so they never collide with the parallel `la_recaida_inventory` catalogue. |
| **`noupdate=True`** | After the first binding, later upgrades refresh only the pointer, never the rule's own configuration. |
| **Return value** | `(linked, created)` counters, logged at INFO and printed by the manual script. |
| **No exceptions escaped** | Model resolution and creation errors are logged, not raised — except when the routine itself is invoked explicitly and the caller wants the error. The *hooks* swallow exceptions. |

---

## Trigger Paths

```mermaid
sequenceDiagram
    participant Op as Operator / CI
    participant Odoo as Odoo registry
    participant Hook as post_init_hook(hooks.py)
    participant XML as data/auditlog_rules.xml
    participant Rule as auditlog.rule
    participant IMD as ir.model.data

    Note over Op,IMD: Path 1 -- first install (-i la_recaida_pos_admin)
    Op->>Odoo: install module
    Odoo->>Hook: post_init_hook(env)
    Hook->>Rule: lr_ensure_pos_audit_rules()
    Rule->>IMD: create/write 8 xmlids (noupdate=True)
    Rule-->>Hook: (linked, created)
    Note over Hook: Exception -> logger.exception, install continues

    Note over Op,IMD: Path 2 -- upgrade (-u la_recaida_pos_admin)
    Op->>Odoo: upgrade module
    Odoo->>XML: execute function lr_ensure_pos_audit_rules
    XML->>Rule: lr_ensure_pos_audit_rules()
    Rule->>IMD: refresh pointers if drifted
    Note over XML: Hook does NOT run on upgrade -- the XML function does

    Note over Op,IMD: Path 3 -- manual recovery (odoo shell)
    Op->>Rule: scripts/fix_auditlog_rules.py
    Rule->>IMD: create/write 8 xmlids
    Op->>Odoo: env.cr.commit()
```

| Trigger | File | When | On error |
|---|---|---|---|
| `post_init_hook` | `hooks.py` (registered via `"post_init_hook": "post_init_hook"` in `__manifest__.py`) | Module **installation** only. | `try/except` + `_logger.exception` pointing at `scripts/fix_auditlog_rules.py`. Installation is never blocked. |
| `<function .../>` | `data/auditlog_rules.xml` | Every **upgrade** (`-u`) that reloads the module's data files. | Normal upgrade semantics: the error surfaces and the upgrade stops. |
| Manual run | `scripts/fix_auditlog_rules.py` | Any time, against a restored/legacy database. | Script raises; requires `CONFIRM_DESTRUCTIVE=1`. |

---

## Manual Recovery

When a database was restored from a dump where the POS rules exist without XML IDs, or
when the install hook was bypassed, run:

```bash
CONFIRM_DESTRUCTIVE=1 odoo shell -d odoo_pos_staging --no-http < scripts/fix_auditlog_rules.py
```

The script is ORM-only and idempotent: it calls
`env["auditlog.rule"].lr_ensure_pos_audit_rules()`, prints
`Reglas auditlog POS: enlazadas=… creadas=…`, and commits. Running it twice neither
duplicates rules (the `unique(model_id)` constraint would forbid it) nor renumbers
existing records. See
[Operational Scripts – POS Data and Session Fixes](../../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_pos_data_and_session_fixes.md)
for the surrounding maintenance tooling.

---

## What Happens After a Rule Is Created

Creating a confirmed rule is not passive: `auditlog.rule.create()` overrides call
`_register_hook()`, which patches the target model's ORM methods and invalidates the
registry so other workers reload. From that moment every `create`, `write` and
`unlink` on the eight models produces `auditlog.log` records with one
`auditlog.log.line` per changed field, using the default `log_type = "full"`
(previous values captured). The full mechanics — `DictDiffer`, `ThrowAwayCache`,
`create_logs()` — belong to
[Auditlog Addon – Rule Engine](../../audit_compliance_and_quality_assurance/auditlog_addon/auditlog_addon_rule_engine.md).

Note that the rule's `fields_to_exclude_ids` / `users_to_exclude_ids` are **not**
managed here: the catalogue only guarantees existence and identity, leaving
per-deployment tuning to the auditlog UI.

---

## Failure Modes and Troubleshooting

| Symptom | Likely cause | Resolution |
|---|---|---|
| `-u la_recaida_pos_admin` fails with *"There is already a rule defined on this model"* | An older version of the addon (or an ad-hoc SQL seed) created rules without XML IDs. | Run `scripts/fix_auditlog_rules.py`, then retry the upgrade. |
| Log line in server output: `la_recaida_pos_admin: enlace de reglas auditlog fallo` | `post_init_hook` hit an unexpected error. | Run the manual script and inspect the full traceback in the log. |
| Warning `modelo <name> inexistente, regla omitida` | A dependency addon providing that model is not installed in this database. | Install the dependency, then re-run the manual script. |
| No audit trail for one of the eight models | Rule exists but is in `draft`, or the XML ID pointer drifted. | Re-run `lr_ensure_pos_audit_rules()`; confirm the rule state in *Auditlog → Rules*. |
| Rules exist twice in the UI | Not possible for the same model (`unique(model_id)`); check for rules created by the parallel inventory catalogue on *different* models. | See [Inventory Audit Rule Configuration](../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/inventory_audit_rule_configuration.md). |

---

## Extending the Catalogue

To audit an additional model:

1. Add a tuple `("<xmlid>", "<technical.model>", "<visible label>")` to `AUDIT_RULES`
   in `extra-addons/la_recaida_pos_admin/models/auditlog_rule.py`.
2. Bump `version` in `__manifest__.py` (currently `20.0.1.7.0`).
3. Upgrade the module (`-u la_recaida_pos_admin`) or run the manual script; the new
   rule is created and bound on the next reconciliation pass.

Nothing else changes: the XML data file is a single function call, so no new
`<record>` blocks are needed and the uniqueness constraint can never be violated.

---

## References

* Code: `extra-addons/la_recaida_pos_admin/models/auditlog_rule.py`,
  `extra-addons/la_recaida_pos_admin/hooks.py`,
  `extra-addons/la_recaida_pos_admin/__manifest__.py`,
  `extra-addons/la_recaida_pos_admin/data/auditlog_rules.xml`,
  `scripts/fix_auditlog_rules.py`
* Sibling implementation:
  [Inventory Audit Rule Configuration](../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/inventory_audit_rule_configuration.md)
* Engine consumed by these rules:
  [Auditlog Addon – Rule Engine](../../audit_compliance_and_quality_assurance/auditlog_addon/auditlog_addon_rule_engine.md)
* Consumers of the audit trail:
  [La Recaída Audit Addon](../../audit_compliance_and_quality_assurance/la_recaida_audit_addon.md)
* Deployment context of the upgrade path:
  [Runtime Deployment Configuration](../../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md)
