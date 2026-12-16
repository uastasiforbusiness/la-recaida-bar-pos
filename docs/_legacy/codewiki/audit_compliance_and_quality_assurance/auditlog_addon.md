# Auditlog Addon (`extra-addons/auditlog`)

## Purpose

`auditlog` is the **generic, model-agnostic audit-trail engine** of this platform. It is a
third-party OCA module (`OCA/server-tools`, authored by ABF OSIELL) shipped inside
`extra-addons/` and mounted into the Odoo container, and it is the low-level substrate on
which every custom audit feature in this repository is built.

Its job is to answer the question *"who changed what, when, from which HTTP session and
request?"* for **any** Odoo model — without touching the business code of that model.

Key characteristics (from `extra-addons/auditlog/__manifest__.py`):

| Property | Value |
| --- | --- |
| Technical name | `auditlog` |
| Display name | Audit Log |
| Version | `20.0.2.0.2` |
| Dependencies | `base` only (no POS / stock / HR dependency) |
| Application | Yes (`"application": True`) |
| License | AGPL-3 |
| Data files | `security/res_groups.xml`, `security/ir.access.csv`, `data/ir_cron.xml`, `views/menu.xml`, plus 5 view XML files |
| Packaging | PEP 517 build via `wholo` backend (`extra-addons/auditlog/pyproject.toml`) |

The addon provides three things:

1. **Rule-driven ORM instrumentation** — declared rules monkey-patch `create`, `read`,
   `write`, `unlink` and `export_data` on the target model class at registry-hook time.
2. **Field-level diff storage** — every intercepted call becomes an `auditlog.log` record
   with one `auditlog.log.line` per changed (or read/created) field.
3. **HTTP context correlation plus retention** — logs are attached to the current
   `auditlog.http.session` / `auditlog.http.request`, and a cron-driven `auditlog.autovacuum`
   wizard purges old rows.

> **Scope note.** This addon knows nothing about La Recaída's business domain. Business
> semantics (audit kinds, reasons, packs, cash-drawer reviews, POS dashboards) live in the
> sibling module [`la_recaida_audit`](la_recaida_audit_addon.md); see
> [Audit, Compliance and Quality Assurance](../audit_compliance_and_quality_assurance.md) for
> the whole picture.

---

## Architecture Overview

```mermaid
flowchart TB
    subgraph rule["Rule engine (auditlog_addon_rule_engine)"]
        AR["auditlog.rule"]
        DD["DictDiffer"]
        TAC["ThrowAwayCache"]
    end

    subgraph storage["Log storage (auditlog_addon_log_models)"]
        AL["auditlog.log"]
        ALL["auditlog.log.line"]
        ALLV["auditlog.log.line.view (SQL view)"]
    end

    subgraph httpctx["HTTP context (auditlog_addon_http_tracking)"]
        HS["auditlog.http.session"]
        HR["auditlog.http.request"]
    end

    subgraph house["Housekeeping"]
        AV["auditlog.autovacuum (TransientModel)"]
        CRON["ir.cron: Auto-vacuum audit logs"]
    end

    TARGET["Target model class (patched create/read/write/unlink/export_data)"]

    AR -->|"_patch_method on _register_hook"| TARGET
    AR --> DD
    AR --> TAC
    TARGET -->|"create_logs(...)"| AR
    AR -->|"creates"| AL
    AL -->|"line_ids"| ALL
    ALL -->|"JOIN source"| ALLV
    AR -->|"current_http_request()"| HR
    AR -->|"current_http_session()"| HS
    HR -->|"http_session_id"| HS
    AL -->|"http_request_id / http_session_id"| HR
    CRON --> AV
    AV -->|"unlink by create_date"| AL
    AV --> HS
    AV --> HR
```

### Data model

```mermaid
erDiagram
    AUDITLOG_RULE ||--o| IR_MODEL : "model_id"
    AUDITLOG_RULE ||--o{ AUDITLOG_LOG : "creates"
    AUDITLOG_RULE }o--o{ RES_USERS : "user_ids (audittail_rules_users)"
    AUDITLOG_RULE }o--o{ IR_MODEL_FIELDS : "fields_to_exclude_ids"
    AUDITLOG_LOG ||--o{ AUDITLOG_LOG_LINE : "line_ids"
    AUDITLOG_LOG }o--|| IR_MODEL : "model_id"
    AUDITLOG_LOG }o--|| RES_USERS : "user_id"
    AUDITLOG_LOG }o--|| AUDITLOG_HTTP_SESSION : "http_session_id"
    AUDITLOG_LOG }o--|| AUDITLOG_HTTP_REQUEST : "http_request_id"
    AUDITLOG_LOG_LINE }o--|| IR_MODEL_FIELDS : "field_id"
    AUDITLOG_HTTP_SESSION ||--o{ AUDITLOG_HTTP_REQUEST : "http_request_ids"
    AUDITLOG_HTTP_SESSION }o--|| RES_USERS : "user_id"
    AUDITLOG_HTTP_REQUEST }o--|| RES_USERS : "user_id"
```

`auditlog.log.line.view` is a read-only, non-automatic (`_auto = False`) model whose SQL
definition is a `auditlog_log_line JOIN auditlog_log` — a denormalised convenience surface
for searching log lines together with their parent log metadata.

---

## Sub-modules

| Sub-module | Documentation | Responsibility |
| --- | --- | --- |
| Rule engine | [auditlog_addon_rule_engine.md](auditlog_addon/auditlog_addon_rule_engine.md) | `auditlog.rule` configuration, ORM method patching/unpatching, the `full` / `fast` interceptors, field-level diff computation (`DictDiffer`) and cache isolation (`ThrowAwayCache`). |
| Log storage models | [auditlog_addon_log_models.md](auditlog_addon/auditlog_addon_log_models.md) | `auditlog.log`, `auditlog.log.line` and the SQL view model `auditlog.log.line.view`, including the denormalised `model_name` / `model_model`, `field_name` / `field_description` snapshots and the "View logs" action. |
| HTTP context tracking | [auditlog_addon_http_tracking.md](auditlog_addon/auditlog_addon_http_tracking.md) | `auditlog.http.session` and `auditlog.http.request` deduplicated capture of the live HTTP context, plus the housekeeping/autovacuum wizard, package manifest and migration that were merged into this page. |
| Packaging, autovacuum & migration | [auditlog_addon_http_tracking.md](auditlog_addon/auditlog_addon_http_tracking.md) (merged) | `auditlog.autovacuum` transient model + `ir.cron`, module `__init__`/manifest wiring and the `19.0.1.0.0` post-migration (state `subscribed` → `confirmed`). |

Because the packaging/housekeeping group fell below the documentation size threshold it was
merged into the HTTP tracking page; the autovacuum and migration details are nonetheless
summarised below in [Housekeeping](#housekeeping-and-retention).

---

## Core Workflow

### 1. Rule confirmation patches the ORM

A rule (`auditlog.rule`) is created in `draft` state. Only `confirmed` rules take effect.
Confirming a rule (`set_to_confirmed`) creates an `ir.actions.act_window` shortcut
("View logs") bound to the target model and flips the state.

```mermaid
stateDiagram-v2
    [*] --> draft: create()
    draft --> confirmed: set_to_confirmed() creates shortcut, then _register_hook()
    confirmed --> draft: set_to_draft() reverts methods and unlinks shortcut
    draft --> draft: write() re-registers hooks
    confirmed --> confirmed: write() re-registers hooks
    confirmed --> [*]: unlink() calls set_to_draft() first
```

`_register_hook()` runs at registry load (`_register_hook` hook on the model) and calls
`_patch_methods()`. For each confirmed rule, and for each enabled flag
(`log_create`, `log_read`, `log_write`, `log_unlink`, `log_export_data`), the original model
method is replaced by a closure produced by `_make_<method>()`; the original function is kept
as `new_method.origin` so the wrapper can call it, and a guard attribute
(`auditlog_ruled_<method>`) prevents double patching. Calling `_update_registry()` marks the
registry invalidated so other workers reload it.

### 2. Intercepted operation → log

```mermaid
sequenceDiagram
    participant C as Caller (business code)
    participant T as Target model class (patched)
    participant R as auditlog.rule
    participant H as auditlog.http.session / request
    participant L as auditlog.log

    C->>T: write(vals)
    T->>T: guard check on auditlog_guard (recursion protection)
    T->>R: get_auditlog_fields(self)
    T->>T: old values read inside ThrowAwayCache
    T->>T: write_full.origin(vals) then flush_recordset()
    T->>T: new values read inside ThrowAwayCache
    T->>R: create_logs(uid, model, ids, "write", old, new, log_type)
    R->>H: current_http_request()
    R->>H: current_http_session()
    R->>R: DictDiffer(new, old).changed()
    R->>L: create auditlog.log with line_ids
    L-->>C: operation result returned unchanged
```

The wrapper always returns the result of the original method — auditing is transparent to
business code. Logging itself runs as `sudo()`, so a user without write access to
`auditlog.*` still generates complete logs.

### 3. `full` vs `fast` log types

| `log_type` | Behaviour |
| --- | --- |
| `full` (default) | Before/after snapshots are read from the ORM inside a disposable cache; `*2many` values are additionally rendered as `(id, display_name)` pairs in `old_value_text` / `new_value_text`, deleted targets are rendered as `DELETED`. Stored computed fields affected by the change are captured. |
| `fast` | Only the raw `vals` passed to `create` / `write` are recorded (old values blanked). Cheaper, but less complete and blind to recomputation. |

---

## What Gets Logged

| Method | `old_value` | `new_value` | Notes |
| --- | --- | --- | --- |
| `create` | empty | snapshot of all audited fields | all auditlog fields are recorded as lines |
| `read` | values returned to the reader | empty | requires `log_read = True`; internal reads are suppressed through the `auditlog_disabled_read` context key |
| `write` | pre-write snapshot | post-write snapshot | only fields reported as *changed* by `DictDiffer` generate lines |
| `unlink` | snapshot (if `capture_record`) | empty | log is created before the records are deleted, so `name` resolves |
| `export_data` | — | — | one log record with `name = model`, `res_ids = str(ids)`; no lines |

Fields always skipped (`FIELDS_BLACKLIST` in `auditlog_rule.py`): `id`, `create_uid`,
`create_date`, `write_uid`, `write_date`, `display_name`, `__last_update`, on top of the
rule's own `fields_to_exclude_ids`.

Field metadata (`field_name`, `field_description`) and model metadata (`model_name`,
`model_model`) are **copied** into each log / log line at creation time, so the historical
trail survives later renames or deletion of fields and models (see
[auditlog_addon_log_models.md](auditlog_addon/auditlog_addon_log_models.md)).

---

## Security Model

Defined in `extra-addons/auditlog/security/res_groups.xml` and enforced through the ACL
files `security/ir.access.csv` (the modern, manifest-referenced format with an `operation`
column) and the legacy `security/ir.model.access.csv`:

```mermaid
flowchart LR
    U["auditlog.group_auditlog_user"] -->|"read only"| M1["auditlog.rule / log / log.line / http.session / http.request"]
    U -->|"full CRUD"| AV["auditlog.autovacuum"]
    MGR["auditlog.group_auditlog_manager"] -->|"inherits user"| U
    MGR -->|"full CRUD"| M1
    SYS["base.group_system"] -->|"implies manager"| MGR
    ERP["base.group_erp_manager"] -->|"read only"| V["auditlog.log.line.view"]
```

* Privilege category `Auditlog Rights` (`res.groups.privilege`) groups the two roles.
* `Auditlog Manager` implies `Auditlog User`; `base.group_system` implies `Auditlog Manager`,
  so administrators get the app menu without extra configuration.
* The denormalised view model `auditlog.log.line.view` is restricted to
  `base.group_erp_manager` and is read-only.
* Logs are written by the engine with `sudo()`, therefore users only ever need read access to
  consult them.

---

## Housekeeping and Retention

* `auditlog.autovacuum` (`extra-addons/auditlog/wizards/autovacuum.py`) is a `TransientModel`
  with a single API method `autovacuum(days, chunk_size=None)`. It deletes, in ascending
  `create_date` order and optionally chunked, every record of `auditlog.log`,
  `auditlog.http.request` and `auditlog.http.session` older than `days`, logging the deleted
  count per model. Log lines disappear through the `ondelete="cascade"` on
  `auditlog.log.line.log_id`.
* `extra-addons/auditlog/data/ir_cron.xml` ships the cron *Auto-vacuum audit logs*
  (daily, `model.autovacuum(180)`, i.e. 180-day retention) **disabled by default** (`active =
  False`, `noupdate="1"`); enable it in *Settings → Technical → Scheduled Actions* to activate
  retention.
* The wizard is also exposed with full CRUD rights to `auditlog.group_auditlog_user`, so it
  can be invoked manually or from a server action / script.
* See the merged housekeeping section of
  [auditlog_addon_http_tracking.md](auditlog_addon/auditlog_addon_http_tracking.md) for the
  module wiring (`__init__.py`, `models/__init__.py` re-exporting the wizard, `wizards/__init__.py`,
  `pyproject.toml`) and the `19.0.1.0.0` post-migration that renames the legacy rule state
  `subscribed` to `confirmed`:

  ```python
  cr.execute("update auditlog_rule set state = 'confirmed' where state = 'subscribed';")
  ```

---

## Integration in This Repository

`auditlog` is the shared dependency of several La Recaída addons. Two integration patterns
are used — both must respect the **`_model_uniq` constraint: exactly one rule per model**.

```mermaid
flowchart LR
    AL["auditlog.rule (this addon)"]
    PA["la_recaida_pos_admin: lr_ensure_pos_audit_rules()"]
    INV["la_recaida_inventory: lr_ensure_inventory_audit_rules()"]
    FIX["scripts/fix_auditlog_rules.py (odoo shell)"]
    LOG["auditlog.log / log.line"]

    PA -->|"create or link rule + xmlid (idempotent)"| AL
    INV -->|"create or link rule + xmlid (idempotent)"| AL
    FIX -->|"calls lr_ensure_pos_audit_rules()"| PA
    AL --> LOG
```

* **`la_recaida_pos_admin`** — `extra-addons/la_recaida_pos_admin/models/auditlog_rule.py`
  extends `auditlog.rule` with `lr_ensure_pos_audit_rules()`, which for each declared model
  finds the existing rule by `model_id.model` (never duplicating it), creates it in
  `confirmed` state with create/write/unlink logging if missing, and binds an
  `ir.model.data` xmlid (`noupdate=True`). It is called from the module's `post_init_hook` and
  a data `<function>`. Full description:
  [audit_rule_configuration.md](../pos_administration_and_configuration/la_recaida_pos_admin_addon/audit_rule_configuration.md).
* **`la_recaida_inventory`** — the same pattern via
  `extra-addons/la_recaida_inventory/models/auditlog_rule.py::lr_ensure_inventory_audit_rules`:
  [inventory_audit_rule_configuration.md](../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/inventory_audit_rule_configuration.md).
* **`scripts/fix_auditlog_rules.py`** — an auditable, ORM-only repair script (guarded by
  `CONFIRM_DESTRUCTIVE=1`, run through `odoo shell`) that links POS rules to their xmlids on
  restored databases, avoiding the `auditlog_rule_model_uniq` failure on `-u la_recaida_pos_admin`.
  Described in
  [operational_scripts_pos_data_and_session_fixes.md](../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_pos_data_and_session_fixes.md).
* **Business-level auditing** built on top of these primitives (events, kinds, reasons,
  reviews, reports, dashboards) lives in
  [la_recaida_audit_addon.md](la_recaida_audit_addon.md) and its children
  [audit_taxonomy_and_events.md](la_recaida_audit_addon/audit_taxonomy_and_events.md),
  [audit_reporting_and_review.md](la_recaida_audit_addon/audit_reporting_and_review.md) and
  [pos_audit_operational_capture.md](la_recaida_audit_addon/pos_audit_operational_capture.md).

---

## Operational Notes and Pitfalls

* **One rule per model.** `_model_uniq` is a database-level unique constraint on `model_id`;
  creating a second rule for the same model raises a constraint error. Provision rules
  idempotently (search-then-create), as the La Recaída addons do.
* **Registry reloads.** Creating, editing, confirming or setting a rule to draft triggers
  `_update_registry()` (except during `import_file`), which invalidates the registry so that
  every worker re-applies/removes the patches. Restarting or upgrading the module is the
  cleanest way to guarantee consistent patching across workers.
* **Use `full` only where the cost is justified.** `full` logging doubles the read cost of
  each write (two snapshots inside `ThrowAwayCache`) and amplifies on stored computed fields.
* **Recursion protection.** `auditlog_guard` (write) and `auditlog_disabled_read` (read) are
  inserted into the context by the wrappers so that auditlog's own reads and nested writes do
  not produce logs about logs.
* **Users exclusion.** `users_to_exclude_ids` short-circuits logging for e.g. batch imports;
  `user_ids` scopes a rule to specific users (empty = all users).
* **`ThrowAwayCache` relies on Odoo's transaction internals** (`field_data`,
  `field_data_patches`, `field_dirty`, `protected`, `tocompute`, `env._field_cache_memo`).
  Any change to those internals in an Odoo upgrade must be validated against this module.
* **PII / retention.** Field values are stored verbatim in `old_value` / `new_value` text
  columns; combine `fields_to_exclude_ids` with an enabled autovacuum cron to control what is
  kept and for how long.

---

## Related Documentation

* Parent: [Audit, Compliance and Quality Assurance](../audit_compliance_and_quality_assurance.md)
* Sibling addon: [la_recaida_audit_addon.md](la_recaida_audit_addon.md)
* Quality gate / test harness driving the QA checks: [qa_and_audit.md](qa_and_audit.md)
* Runtime deployment of the container that mounts `extra-addons/`:
  [runtime_deployment_and_operational_resilience.md](../runtime_deployment_and_operational_resilience.md)
