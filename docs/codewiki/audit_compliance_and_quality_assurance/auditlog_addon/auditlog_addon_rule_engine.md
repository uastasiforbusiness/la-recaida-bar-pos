# Auditlog Addon – Rule Engine

## Introduction

The **rule engine** is the capture layer of the `auditlog` addon
(`extra-addons/auditlog/models/auditlog_rule.py`). It answers one question:
*which ORM operations on which models must be recorded, by which users, and in how
much detail?*

Its mechanism is **runtime method patching**: for every confirmed rule, the engine
replaces the target model's `create`, `read`, `write`, `unlink` and `export_data`
methods with generated wrappers that snapshot data before/after the original call and
then delegate the actual persistence to the log models
([Log Models](auditlog_addon_log_models.md)).

One file, three responsibilities:

| Component | Kind | Responsibility |
|-----------|------|----------------|
| `AuditlogRule` (`auditlog.rule`) | `models.Model` | Configuration (what to log, for whom, how much) **and** the patching/capture machinery (`_register_hook`, `_patch_methods`, `_make_*`, `create_logs`). |
| `DictDiffer` | plain Python class | Set-based diff between a *past* and a *current* dict; drives which fields become log lines. |
| `ThrowAwayCache` | context manager | Swaps the transaction's field cache for an empty one so the engine can read *fresh* / *superuser* values without poisoning the user's cache or dropping unsaved writes. |

Related pages: [Auditlog Addon](../auditlog_addon.md) ·
[Log Models](auditlog_addon_log_models.md) ·
[HTTP Tracking](auditlog_addon_http_tracking.md) ·
[Audit Rule Configuration](../../pos_administration_and_configuration/la_recaida_pos_admin_addon/audit_rule_configuration.md)

---

## Role in the System

```mermaid
flowchart TD
    subgraph Business["Business addons (rule seeding)"]
        POSADMIN["la_recaida_pos_admin<br/>lr_ensure_pos_audit_rules()"]
        INV["la_recaida_inventory<br/>lr_ensure_inventory_audit_rules()"]
        FIX["scripts/fix_auditlog_rules.py"]
        XML["data/auditlog_rules.xml"]
    end

    subgraph Engine["Rule engine (extra-addons/auditlog/models/auditlog_rule.py)"]
        RULE["auditlog.rule"]
        HOOK["_register_hook / _patch_methods"]
        MAKE["_make_create / _make_read / _make_write / _make_unlink / _make_export_data"]
        LOGS["create_logs()"]
        DD["DictDiffer"]
        TAC["ThrowAwayCache"]
        RULE --> HOOK --> MAKE --> LOGS
        LOGS --> DD
        MAKE --> TAC
    end

    subgraph Target["Audited models (patched at runtime)"]
        ORM["pos.order, pos.session, lr.recipe, ..."]
    end

    subgraph Storage["Log models (separate page)"]
        LOG["auditlog.log"]
        LINE["auditlog.log.line"]
        REQ["auditlog.http.request"]
        SES["auditlog.http.session"]
    end

    POSADMIN --> RULE
    INV --> RULE
    FIX --> POSADMIN
    XML --> RULE
    MAKE -.->|"setattr on registry class"| ORM
    ORM -->|"CRUD call intercepted"| MAKE
    LOGS --> LOG
    LOGS --> LINE
    LOGS --> REQ
    LOGS --> SES
```

- **Upstream:** business addons create/repair rules; see
  [Audit Rule Configuration](../../pos_administration_and_configuration/la_recaida_pos_admin_addon/audit_rule_configuration.md)
  and [Inventory Audit Rule Configuration](../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/inventory_audit_rule_configuration.md).
- **Downstream:** the engine only writes through `auditlog.log.create()`; the log
  models, their denormalisation invariants and the SQL view live in
  [Log Models](auditlog_addon_log_models.md). Request/session context is resolved by
  [HTTP Tracking](auditlog_addon_http_tracking.md).
- **Business reporting** (`la_recaida_audit`) builds its own `lr.audit.*` documents on
  operational events rather than reading `auditlog.log` directly; see
  [La Recaída Audit Addon](../la_recaida_audit_addon.md).

---

## The `auditlog.rule` Configuration Model

File: `extra-addons/auditlog/models/auditlog_rule.py` · `_name = "auditlog.rule"`

| Field | Type | Default | Purpose |
|-------|------|---------|---------|
| `name` | Char, required | — | Human label of the rule. |
| `model_id` | Many2one `ir.model`, `index=True`, `ondelete="set null"` | — | Model to audit. **Required** — see error handling below. |
| `model_name` / `model_model` | Char, readonly | auto | Denormalised copies of `ir.model.name` and the technical `model`. |
| `user_ids` | Many2many `res.users` (`audittail_rules_users`: `user_id` / `rule_id`) | empty | Restricts auditability to specific users. *Empty = all users.* Note: this field is **informational only** in the capture path — the effective filter is `users_to_exclude_ids`. |
| `log_create` | Boolean | `True` | Patch `create`. |
| `log_write` | Boolean | `True` | Patch `write`. |
| `log_unlink` | Boolean | `True` | Patch `unlink`. |
| `log_read` | Boolean | `False` | Patch `read`. Expensive — enable only where required (audit of *access*, not just change). |
| `log_export_data` | Boolean | `True` | Patch `export_data` (logs the *fact* of an export, plus the exported IDs). |
| `log_type` | Selection `full` / `fast`, required | `full` | Capture depth — see [Full vs Fast](#full-vs-fast-logging). |
| `state` | Selection `draft` / `confirmed`, required | `draft` | Only **confirmed** rules are registered/patched. |
| `action_id` | Many2one `ir.actions.act_window` | — | The "View logs" shortcut bound to the audited model, created on confirmation. |
| `capture_record` | Boolean | `False` | In `full` mode, also dump all values of a record at deletion time. |
| `users_to_exclude_ids` | Many2many `res.users` (`context={"active_test": False}`) | empty | Changes made *by* these users are not logged. |
| `fields_to_exclude_ids` | Many2many `ir.model.fields`, domain `[('model_id','=',model_id)]` | empty | Field-level exclusion, applied on top of `FIELDS_BLACKLIST`. |

**One rule per model.** The constraint `_model_uniq`
(`unique(model_id)`, message *"There is already a rule defined on this model…"*) means a
model can never carry two rules. This is the reason downstream addons cannot seed rules
with plain `<record>` XML on restored databases — they use the idempotent
`lr_ensure_*` helpers described in [Rule Seeding and Repair](#rule-seeding-and-repair).

**Model consistency invariants.** `create()` and `write()` always resolve `ir.model` from
`model_id` and rewrite `model_name` / `model_model`, so the denormalised columns cannot
drift:

| Situation | Behaviour |
|-----------|-----------|
| `create()` without `model_id` (or falsy) | `UserError("No model defined to create line.")` |
| `write()` with empty `model_id` | `UserError("Field 'model_id' cannot be empty.")` |
| `unlink()` | Calls `set_to_draft()` first, so patched methods are reverted before the rule disappears. |

---

## Lifecycle: From Confirmation to a Patched Registry

```mermaid
stateDiagram-v2
    [*] --> draft: rule created
    draft --> confirmed: set_to_confirmed()
    confirmed --> draft: set_to_draft()
    draft --> [*]: unlink()
```

`set_to_confirmed()` performs two things per rule:

1. Creates an `ir.actions.act_window` on `auditlog.log` with
   `binding_model_id = rule.model_id.id` and domain
   `[('model_id','=',<id>),('res_id','=',active_id)]`, named *"View logs"* — this is the
   per-record shortcut that makes the audit trail reachable from the audited form.
2. Writes `state='confirmed'` and `action_id`.

Writing `state` triggers `AuditlogRule.write()`, which calls `_register_hook()` and, if
any method was patched, `_update_registry()`.

`set_to_draft()` is the mirror image: `_revert_methods()` restores the original ORM
methods, deletes the `auditlog_ruled_*` marker attributes, unlinks the shortcut and
writes `state='draft'`.

```mermaid
flowchart TD
    LOAD["registry load / rule create / rule write"] --> RH["_register_hook()"]
    RH --> CACHE["ensure pool._auditlog_field_cache<br/>and pool._auditlog_model_cache"]
    CACHE --> SEL["if no record: search(state='confirmed')"]
    SEL --> PM["_patch_methods()"]
    PM --> LOOP["for each rule"]
    LOOP --> Q1{"state == confirmed<br/>and model exists in pool?"}
    Q1 -->|no| SKIP["skip rule"]
    Q1 -->|yes| MC["pool._auditlog_model_cache[model] = model_id"]
    MC --> FLAGS["per flag: log_create / log_read /<br/>log_write / log_unlink / log_export_data"]
    FLAGS --> Q2{"marker attribute<br/>auditlog_ruled_* already set?"}
    Q2 -->|yes| FLAGS
    Q2 -->|no| PATCH["_patch_method(model, method, check_attr)"]
    PATCH --> WRAP["new_method.origin = old method<br/>setattr(model_class, method, new_method)<br/>setattr(model_class, check_attr, True)"]
    WRAP --> UPD["return updated = True"]
    UPD --> REG{"any updated?"}
    REG -->|yes| INVALID["_update_registry():<br/>registry.registry_invalidated = True"]
    REG -->|no| DONE["done"]
    INVALID --> DONE
```

Key properties of the patching mechanism:

- **Idempotent per model.** Each patched method gets a marker attribute
  (`auditlog_ruled_create`, `auditlog_ruled_read`, `auditlog_ruled_write`,
  `auditlog_ruled_unlink`, `auditlog_ruled_export_data`) set on the *model class*. If the
  marker exists the method is not patched again — safe across repeated `_register_hook()`
  calls and multiple workers.
- **Reversible.** The wrapper keeps a back-reference `new_method.origin` to the original
  function, so `_revert_methods()` can `delattr` the wrapper and restore the base method,
  and `write_full.origin(...)` can always reach the untouched implementation.
- **Patching is per-process.** Methods are replaced on `env.registry[model_name]`, i.e. in
  the Python class of each worker. `_update_registry()` sets
  `registry.registry_invalidated = True` (the same trick `base_automation` uses) so the
  other workers reload the registry; it is skipped when `context['import_file']` is set.
- **Registry hook on boot.** `_register_hook()` runs on registry load, so previously
  confirmed rules are re-applied without any user action.
- **The model cache is required.** `create_logs()` reads
  `self.pool._auditlog_model_cache[res_model]` to resolve `model_id` without a search,
  which is why `_patch_methods()` populates it before patching.

> **Maintainer note.** `_patch_methods()` resolves the model through
> `rule.model_id.model or rule.model_model`; because `model_id` has
> `ondelete="set null"`, a rule whose `ir.model` row was deleted falls back to the
> denormalised `model_model`. If the model no longer exists in the registry the rule is
> skipped (guarded by `self.pool.get(...)`).

---

## Capture Path: `_make_*` Wrappers

Each `_make_*` factory returns a closure that captures the rule's own settings
(`log_type`, `users_to_exclude`) at patch time and returns the `full` or `fast` variant
based on `self.log_type`.

| Patched method | `full` wrapper | `fast` wrapper | What is logged |
|----------------|----------------|----------------|----------------|
| `create` | `create_full` | `create_fast` | `full`: snapshot of every auditable field of the newly created records (from cache, not `read()`). `fast`: the incoming `vals` only. |
| `read` | `read` | `read` (same) | The fields actually returned, logged as `old_value` with `new_value = False`. |
| `write` | `write_full` | `write_fast` | `full`: before/after snapshots of all auditable fields, diffed by `DictDiffer.changed()`. `fast`: the raw `vals`, with `old_value` stamped `False`. |
| `unlink` | `unlink_full` | `unlink_fast` | `full`: all values read before deletion. `fast`: no line values (the log head is still created). |
| `export_data` | `export_data` | `export_data` | No lines; the log head gets `name = res_model` and `res_ids = str(ids)`. |

### Cross-cutting guards

Two context keys protect the engine from auditing itself:

| Context key | Set by | Effect |
|-------------|--------|--------|
| `auditlog_disabled_read` | Every `_make_*` wrapper | Makes the patched `read()` return immediately without logging. Prevents infinite "reads caused by auditing" loops (the engine itself reads `ir.model`, `ir.model.fields`, related records…). |
| `auditlog_guard` | `write_full` only | A `set` of `(model_name, tuple(ids))` keys. Before snapshotting, if the key is already present the wrapper calls the original method directly and skips logging — this stops re-entrant `write` cascades from producing duplicate logs for the same records in the same call chain. |

Excluded users short-circuit **after** the original call but **before** `create_logs()`,
so the business operation always succeeds and no log is written:

```python
result = write_full.origin(self, vals, **kwargs)
...
if self.env.user in users_to_exclude:
    return result
```

Note that in `unlink_full` / `unlink_fast` the exclusion check happens *before* the
`origin` call (the values were already read for the snapshot in `full` mode).

### Why full mode uses `ThrowAwayCache` and `read()`

`write_full` needs a *fresh* before-image and a *fresh* after-image from the database
without destroying the caller's pending in-memory writes, and without leaking
superuser-readable values into the user's field cache. It therefore:

1. filters out `NewId` records (`filtered(lambda r: not isinstance(r.id, NewId))`) and
   drops prefetch (`with_context(prefetch_fields=False)`),
2. wraps `records_write.read(fields_list)` in `with ThrowAwayCache(self.env)` for the
   *old* values,
3. calls the original `write()`, then `self.flush_recordset()` to push pending values to
   the database,
4. re-reads inside a second `ThrowAwayCache` for the *new* values.

`create_full` uses the opposite strategy: it reads the new values **straight from the
cache** via `field.convert_to_read(new_record[fname], new_record)` because
related/computed stored fields are only flushed at the end of the transaction, yet their
correct value already exists in cache.

### `get_auditlog_fields()` — the field whitelist

```python
def get_auditlog_fields(self, model):
    return list(
        n for n, f in model._fields.items()
        if (not f.compute and not f.related) or f.store
    )
```

By default: **all stored fields** (computed/related fields are included only when
stored). This is an `@api.model` method on the rule and the documented extension point:
override it on an `auditlog.rule` descendant to narrow or widen the auditable field set
for specific models.

### Full vs Fast logging

```mermaid
flowchart LR
    subgraph Full["log_type = 'full' (default)"]
        F1["old + new values per changed field"]
        F2["ThrowAwayCache + fresh read()"]
        F3["*2many logged as (id, display_name) tuples"]
        F4["unlink can capture the whole record"]
    end
    subgraph Fast["log_type = 'fast'"]
        S1["new values only (old_value = False)"]
        S2["no extra reads -> cheaper"]
        S3["*2many stored raw, no display_name"]
        S4["no capture_record support"]
    end
    Full -->|"richer, slower"| LOGS["auditlog.log / auditlog.log.line"]
    Fast -->|"cheaper, less detail"| LOGS
```

`log_type` is copied onto every `auditlog.log` row via `additional_log_values`, so a
`fast` log can be filtered out when reconstructing a full history (see
[Log Models](auditlog_addon_log_models.md)).

### `_update_vals_list()` — empty recordset tolerance

`create_fast` deep-copies `vals_list` before calling the original method. `deepcopy` of a
relational value holding an **empty** recordset raises in Odoo, so `_update_vals_list()`
first replaces any falsy `models.BaseModel` value with `False`. Without it, `fast` create
logging would crash on `vals` containing an empty x2many/x2one assignment.

---

## Log Assembly: `create_logs()` and Field-Level Lines

`create_logs(uid, res_model, res_ids, method, old_values, new_values,
additional_log_values)` is always invoked through `rule_model.sudo()`, so the audit trail
is written with superuser rights regardless of the triggering user.

```mermaid
sequenceDiagram
    participant W as Patched wrapper
    participant R as auditlog.rule
    participant DD as DictDiffer
    participant L as auditlog.log
    participant LL as auditlog.log.line
    participant IM as ir.model / ir.model.fields

    W->>R: sudo().create_logs(uid, res_model, ids, method, old, new, {log_type})
    R->>R: model_id = pool._auditlog_model_cache[res_model]
    R->>R: search rule by model_id -> fields_to_exclude, capture_record
    R->>R: http_request_id = current_http_request()
    R->>R: http_session_id = current_http_session()
    alt method == export_data
        R->>L: create(name=res_model, res_ids=str(ids))
        L-->>R: log (no lines)
    else create / read / write / unlink
        loop for each res_id
            R->>DD: DictDiffer(new, old)
            DD-->>R: added() / changed()
            R->>IM: _get_field(model_id, field_name) (cached)
            IM-->>R: field data or False
            R->>R: build line vals, filter exclusions
            R->>R: browse(res_id).fetch(['display_name'])
            R->>L: create(log_vals incl. line_ids)
            L->>LL: Command.create per field
        end
    end
```

Resolution rules worth knowing when extending the engine:

- **Which fields become lines.** `create` → `DictDiffer.added()`; `write` →
  `DictDiffer.changed()`; `read` → the keys that were actually returned; `unlink` → all
  captured fields, **only** when `capture_record` is on.
- **Always-excluded fields.** `FIELDS_BLACKLIST = ["id", "create_uid", "create_date",
  "write_uid", "write_date", "display_name", "__last_update"]`, concatenated with
  `fields_to_exclude_ids.mapped("name")` for every method.
- **`_get_field()` cache.** Resolved once per `(model.model, field_name)` into
  `pool._auditlog_field_cache`, and searched across the model **and its
  `inherited_model_ids`** — this is what makes inherited fields auditable. It reads with
  `load="_classic_write"` for speed. Fields without an `ir.model.fields` row (e.g. dummy
  fields such as `in_group_X` on `res.users`, or non-stored related fields) resolve to
  `False` and are **silently skipped**, because `auditlog.log.line.field_id` is required.
- **Human-readable values (`*_value_text`).** For `relation` fields of type `*2many`:
  - `create`/`write` in `full` mode → list of `(id, display_name)` tuples;
  - deleted targets in the *old* value are rendered as `(id, "DELETED")` (the IDs are
    filtered through `_search` first so no `display_name` is computed on missing rows);
  - `read` and `fast` mode → raw value.
- **`name` snapshot.** Before creating the log head, the target record is browsed and
  `display_name` fetched, so the log stays readable after the record (or its model) is
  gone. This is why `unlink` logs are always created even without lines.
- **Empty logs are dropped.** If a non-`unlink` operation produced no lines, no
  `auditlog.log` is created at all — the trail only stores operations that actually
  changed/witnessed something.
- **`EMPTY_DICT`** is a module-level shared empty dict used as a default for `old_values`
  / `new_values` to avoid per-call allocations in the hot path. Never mutate it.

---

## The Two Helper Classes

### `DictDiffer`

Set-algebra diff of two flat dictionaries, constructed as
`DictDiffer(current_dict, past_dict)`:

| Method | Returns |
|--------|---------|
| `added()` | keys present only in `current_dict` (used for `create`) |
| `removed()` | keys present only in `past_dict` |
| `changed()` | keys in both whose values differ (used for `write`) |
| `unchanged()` | keys in both whose values are equal |

Computed eagerly in `__init__` (`set_current`, `set_past`, `intersect`), which keeps the
wrapper hot path allocation-light: one object, one intersection, four cheap set
operations.

### `ThrowAwayCache`

A context manager over `env.transaction` that temporarily swaps out every cache container
of the shared transaction, and the per-env `_field_cache_memo`:

- `transaction_attributes = ["field_data", "field_data_patches", "field_dirty",
  "protected", "tocompute"]` — each is replaced by an emptied shallow copy
  (`copy.copy(instance)` then `.clear()`), and the original is stashed on the context
  manager as `_original_<attribute>`.
- `env._field_cache_memo` is stashed per environment (its contents differ per `env`) and
  cleared; environments are read-only objects, so on exit the stashed items are copied
  back into the cleared memo instead of restoring the dict object.

```mermaid
flowchart LR
    A["__enter__"] --> B["stash + clear 5 transaction containers"]
    B --> C["stash + clear _field_cache_memo per env"]
    C --> D["caller reads fresh / sudo values"]
    D --> E["__exit__"]
    E --> F["restore transaction containers"]
    F --> G["repopulate _field_cache_memo"]
```

Without it, the `read()` inside `write_full` would return the *dirty in-memory* values
(identical to the after-image, so nothing would appear changed) or values computed with
the wrong user's access rights.

---

## Rule Seeding and Repair

Because `unique(model_id)` forbids a second rule per model, a plain `<record>` in XML
fails on restored or hand-built databases where the rule exists **without** its
`ir.model.data` external ID. Two business addons therefore expose idempotent helpers on
`auditlog.rule`:

| Helper | Addon | Called from |
|--------|-------|-------------|
| `lr_ensure_pos_audit_rules()` | `la_recaida_pos_admin` (`extra-addons/la_recaida_pos_admin/models/auditlog_rule.py`) | `post_init_hook`, the `<function>` of `data/auditlog_rules.xml`, and `scripts/fix_auditlog_rules.py` |
| `lr_ensure_inventory_audit_rules()` | `la_recaida_inventory` (`extra-addons/la_recaida_inventory/models/auditlog_rule.py`) | its own post-init/hook path |

Both follow the same algorithm: for each `(xmlid_name, model_name, label)` in the
module's `AUDIT_RULES` table, search an existing rule **by model** (never by name);
create it already `confirmed` with `log_create`/`log_write`/`log_unlink` if missing; then
search `ir.model.data` for the external ID and either update it or create it with
`noupdate=True`. They never raise — a missing model logs a warning and is skipped, and the
POS variant is wrapped in a `try/except` in `post_init_hook` so an update is never
blocked.

```mermaid
flowchart TD
    S["lr_ensure_*_audit_rules()"] --> L["for xmlid, model_name, label in AUDIT_RULES"]
    L --> Q1{"rule on model_name?"}
    Q1 -->|no| Q2{"ir.model exists?"}
    Q2 -->|no| W["log warning, skip"]
    Q2 -->|yes| C["create rule: state=confirmed,<br/>log_create/write/unlink=True"]
    Q1 -->|yes| X["reuse existing rule"]
    C --> P["search ir.model.data (module, xmlid)"]
    X --> P
    P --> Q3{"external ID exists?"}
    Q3 -->|yes| U["update res_id / model / noupdate if needed"]
    Q3 -->|no| N["create ir.model.data, noupdate=True"]
    U --> I["log linked / created counters"]
    N --> I
```

The manual, auditable escape hatch is
`scripts/fix_auditlog_rules.py`: it requires `CONFIRM_DESTRUCTIVE=1`, calls
`env["auditlog.rule"].lr_ensure_pos_audit_rules()` and commits. Its docstring states the
motivation explicitly — an `-u la_recaida_pos_admin` on a database whose rule exists
without an XML ID would fail on the `unique(model_id)` constraint. See
[Módulo POS Data and Session Fixes](../../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_pos_data_and_session_fixes.md).

> **Operational caveat.** `_update_registry()` does not fire while
> `context['import_file']` is set, and rule seeding happens during module installation —
> so a freshly seeded rule becomes visible to all workers only after the registry reload
> that follows the install/update.

---

## Extending and Troubleshooting

| Need | Where to hook |
|------|---------------|
| Audit only some fields of a model | `fields_to_exclude_ids` on the rule (UI), or `FIELDS_BLACKLIST` for global exclusions |
| Audit inherited fields | Automatic — `_get_field()` searches `model.inherited_model_ids` |
| Change which fields are eligible | Override `get_auditlog_fields(model)` on an `auditlog.rule` subclass |
| Ignore a noisy user (e.g. integration user) | `users_to_exclude_ids` |
| Audit *access* to records | Enable `log_read` (raises write volume sharply) |
| Keep values of deleted records | Enable `capture_record` (only meaningful in `full` mode) |
| Seed rules without breaking `unique(model_id)` | `lr_ensure_*_audit_rules()` pattern (see above) |
| Stop a rule from logging | `set_to_draft()` — reverts the patched methods and drops the shortcut |

**Common failure modes**

- *No logs at all after installing a rule:* check `state == 'confirmed'`. A `draft` rule
  is never registered. Also confirm the model exists in the registry
  (`self.pool.get(model_name)`).
- *`UserError: There is already a rule defined on this model`* during module update: the
  XML seed is trying to create a duplicate; run the module's `lr_ensure_*` helper (or
  `scripts/fix_auditlog_rules.py`) to link the existing rule to its XML ID.
- *A field change is missing from the log:* the field is in `FIELDS_BLACKLIST`, excluded
  by `fields_to_exclude_ids`, non-stored and computed/related (filtered by
  `get_auditlog_fields`), or has no `ir.model.fields` row (`_get_field()` returns `False`).
- *Duplicate/absent logs during nested writes:* the `auditlog_guard` context set is keyed
  by `(model_name, tuple(ids))`; a legitimate second write to the **same** recordset
  inside the same call chain is intentionally suppressed.
- *"The change is logged but `old_value` equals `new_value`":* typically a `fast` rule, or
  a model whose values are only flushed at the end of the transaction — `full` mode
  handles this with `flush_recordset()` + `ThrowAwayCache`.
- *Retention:* the engine never deletes logs. Age-based cleanup is done by
  `auditlog.autovacuum` (`extra-addons/auditlog/wizards/autovacuum.py`, cron defined in
  `extra-addons/auditlog/data/ir_cron.xml`), which purges `auditlog.log`,
  `auditlog.http.request` and `auditlog.http.session` older than `days`; see
  [HTTP Tracking](auditlog_addon_http_tracking.md).
