# Auditlog Rule Engine

The **decision and interception layer** of the vendored OCA `auditlog` addon
(`extra-addons/auditlog`, module *Audit Log*, version `20.0.2.0.2`).

`extra-addons/auditlog/models/auditlog_rule.py` owns a single, central question: *which ORM calls
must produce an audit trail, and what exact values must be captured?* It answers it by
**monkey-patching the ORM methods** (`create`, `read`, `write`, `unlink`, `export_data`) of every
model that has a **confirmed** rule, capturing old/new field values around the real call, and
handing the resulting dictionaries to the storage models ([`auditlog.log`](auditlog_addon_log_storage.md) /
`auditlog.log.line`).

Part of the [auditlog addon](../auditlog_addon.md) inside
[Audit capture, reporting, and compliance](../../Audit_capture,_reporting,_and_compliance.md).

> Related pages: [log storage](auditlog_addon_log_storage.md) ·
> [HTTP context](auditlog_addon_http_context.md)

---

## 1. Purpose and scope

| Concern | Owner |
| --- | --- |
| **Which models/operations are audited, how the ORM is patched, how values are captured and diffed** | **this page** |
| Persist header + detail rows, snapshot columns, flattened read model | [log storage](auditlog_addon_log_storage.md) |
| Resolve current HTTP session/request ids, retention (`autovacuum`) | [HTTP context](auditlog_addon_http_context.md) |

Three code components live in `auditlog_rule.py`:

| Component | Kind | Role |
| --- | --- | --- |
| `AuditlogRule` | `models.Model` (`auditlog.rule`) | Configuration record (one per model) **and** the runtime engine: builds method wrappers, patches/reverts them, writes log rows. |
| `DictDiffer` | plain Python class | Set-based diff of two `{field: value}` dicts (`added`, `removed`, `changed`, `unchanged`). |
| `ThrowAwayCache` | context manager | Temporarily clears the shared transaction/recordset cache so `read()`/cache snapshots return *database* values without poisoning the environment cache. |

Two module-level constants drive behaviour: `FIELDS_BLACKLIST` (never logged) and `EMPTY_DICT` (a
shared empty dict used to avoid allocations in the hot path).

---

## 2. The rule model (`auditlog.rule`)

One rule per model — enforced in SQL by the constraint `_model_uniq`
(`unique(model_id)`, message *"There is already a rule defined on this model."*). This constraint is
the reason downstream addons must *link* existing rules instead of creating duplicates; see
§9.

### 2.1 Fields

| Field | Type | Semantics |
| --- | --- | --- |
| `name` | `Char`, required | Human label. |
| `model_id` | `Many2one(ir.model)`, indexed, `ondelete="set null"` | The audited model. Mandatory at `create`/`write` (guarded with `UserError`). |
| `model_name` / `model_model` | `Char`, readonly | Denormalised snapshots of `ir.model.name` / `ir.model.model`, refreshed whenever `model_id` is written. |
| `user_ids` | `Many2many(res.users)` via `audittail_rules_users` | Users the rule applies to; **empty = all users**. (Informational only: the engine does not filter on it — it filters on `users_to_exclude_ids`.) |
| `users_to_exclude_ids` | `Many2many(res.users)`, `context={"active_test": False}` | Changes made by these users are not logged (checked inside every wrapper). |
| `fields_to_exclude_ids` | `Many2many(ir.model.fields)` (domain on `model_id`) | Fields never logged for this rule. |
| `log_create` | `Boolean`, default `True` | Patch `create`. |
| `log_read` | `Boolean`, default `False` | Patch `read`. |
| `log_write` | `Boolean`, default `True` | Patch `write`. |
| `log_unlink` | `Boolean`, default `True` | Patch `unlink`. |
| `log_export_data` | `Boolean`, default `True` | Patch `export_data`. |
| `log_type` | `Selection[full, fast]`, required, default `full` | Capture strategy (see §5). |
| `capture_record` | `Boolean` (*"Log values on deletion"*) | In `unlink`, also log the full value snapshot of the deleted record. |
| `state` | `Selection[draft, confirmed]`, required, default `draft` | Only `confirmed` rules patch anything. |
| `action_id` | `Many2one(ir.actions.act_window)` | The *"View logs"* shortcut created on confirm and removed on draft. |

### 2.2 Lifecycle

```mermaid
stateDiagram-v2
    [*] --> draft : create()
    draft --> confirmed : set_to_confirmed()
    confirmed --> draft : set_to_draft()
    draft --> [*] : unlink() forces set_to_draft() first
```

```mermaid
sequenceDiagram
    participant U as User
    participant R as auditlog.rule
    participant A as ir.actions.act_window
    participant Reg as registry
    U->>R: set_to_confirmed()
    R->>A: sudo().create(name "View logs", res_model auditlog.log, domain model_id=rule, res_id=active_id)
    R->>R: write(state confirmed, action_id)
    R->>R: write() override -> _register_hook() -> _patch_methods()
    R->>Reg: _update_registry() sets registry_invalidated (unless import_file)
    U->>R: set_to_draft()
    R->>R: _revert_methods() (delattr wrappers, delattr auditlog_ruled_* flags)
    R->>A: unlink(action_id)
    R->>R: write(state draft)
```

Notes:

* `create(vals_list)` validates `model_id`, fills `model_name`/`model_model`, then calls
  `_register_hook()` per new record; if anything got patched, `_update_registry()` fires.
* `write(vals)` refuses an empty `model_id` (*"Field 'model_id' cannot be empty."*), refreshes the
  snapshots, then re-runs `_register_hook()` — so toggling a `log_*` flag takes effect immediately
  in the current worker.
* `unlink()` calls `set_to_draft()` first; this reverts the patches **before** the rule rows vanish,
  otherwise the ORM would keep wrappers pointing at dead rules.
* `_update_registry()` flags `registry.registry_invalidated` (pattern borrowed from
  `base_automation`) so *other* workers reload the registry and re-run `_register_hook` on their
  next request.

---

## 3. Architecture

```mermaid
flowchart TB
    subgraph engine["auditlog_rule.py (rule engine)"]
        rule["auditlog.rule<br/>AuditlogRule<br/>configuration + create_logs()"]
        hook["_register_hook()<br/>_patch_methods() / _revert_methods()"]
        mk["_make_create / _make_read / _make_write<br/>_make_unlink / _make_export_data"]
        diff["DictDiffer"]
        cache["ThrowAwayCache"]
        lines["_create_log_line_on_create/read/write<br/>_prepare_log_line_vals_on_*"]
        getfield["_get_field()"]
    end

    subgraph pool["registry-scoped caches (self.pool)"]
        mc["_auditlog_model_cache<br/>model name to ir.model id"]
        fc["_auditlog_field_cache<br/>model to field name to ir.model.fields dict or False"]
    end

    subgraph storage["sibling slice"]
        log["auditlog.log"]
        line["auditlog.log.line"]
    end

    subgraph http["sibling slice"]
        req["auditlog.http.request.current_http_request()"]
        sess["auditlog.http.session.current_http_session()"]
    end

    subgraph consumers["rule producers"]
        posadmin["la_recaida_pos_admin<br/>lr_ensure_pos_audit_rules()"]
        inventory["la_recaida_inventory<br/>lr_ensure_inventory_audit_rules()"]
        script["scripts/fix_auditlog_rules.py"]
    end

    rule --> hook --> mk
    mk --> diff
    mk --> cache
    rule --> lines --> diff
    lines --> getfield --> fc
    rule --> mc
    rule -->|create_logs| log --> line
    rule --> req
    rule --> sess
    posadmin --> rule
    inventory --> rule
    script --> posadmin
```

### 3.1 Entry point: `_register_hook()`

Odoo invokes `_register_hook()` on every model class after the registry is loaded; the engine uses
that callback (plus its own `create`/`write` overrides) as its *installation point*.

```mermaid
flowchart TD
    A["_register_hook()"] --> B["ensure pool._auditlog_field_cache and pool._auditlog_model_cache exist"]
    B --> C{"self empty?"}
    C -->|yes| D["self = search(state = confirmed)"]
    C -->|no| E["use self"]
    D --> F["_patch_methods()"]
    E --> F
    F --> G["for each rule: skip unless state confirmed and model exists in pool"]
    G --> H["model_cache[model_name] = model_id.id"]
    H --> I{"log_X enabled and not hasattr(model, auditlog_ruled_X)?"}
    I -->|yes| J["_patch_method(model, method, check_attr)"]
    J --> K["build wrapper via _make_* factory<br/>wrapper.origin = original method<br/>setattr model_class method wrapper<br/>setattr auditlog_ruled_* flag True"]
    I -->|no| L["skip"]
    K --> M["return updated (bool)"]
```

Key mechanics:

* **Wrapping, not replacing.** The factory (`_make_*`) builds a closure and stores the original
  method on it as `new_method.origin`. Every wrapper calls `wrapper.origin(self, ...)` for the real
  work, so wrappers compose with other patches and can be unwound exactly.
* **Idempotency flags.** `auditlog_ruled_create`, `auditlog_ruled_read`, `auditlog_ruled_write`,
  `auditlog_ruled_unlink`, `auditlog_ruled_export_data` are set on the *model class*; they prevent
  double-wrapping on repeated registry reloads.
* **`_revert_methods()`** deletes the wrapper only if `getattr(model_class, method)` still has an
  `origin` attribute, and also removes the flag; it then calls `_update_registry()`.
* **Registry-scoped caches.** `self.pool._auditlog_model_cache` maps `model name → ir.model id`
  (read by `create_logs`, see §6) and `self.pool._auditlog_field_cache` caches `ir.model.fields`
  dicts (read by `_get_field`, see §7). Both live on the pool (registry) object, so they die with
  the registry.

---

## 4. Wrapper semantics

Each factory reads `log_type` and `users_to_exclude_ids` **at patch time** (they are captured in the
closure), i.e. a rule change requires a fresh `_register_hook()` / registry reload.

Two context keys protect the engine from auditing itself:

| Context key | Effect |
| --- | --- |
| `auditlog_disabled_read=True` | Set by every wrapper before it touches the ORM; `read` wrappers return early when they see it, so the engine's own reads (`ir.model`, `ir.model.fields`, `display_name`) never generate `read` logs. |
| `auditlog_guard` (a `set` of `(model_name, ids_tuple)`) | Re-entrancy guard for `write`: a nested write on the same recordset bypasses the wrapper. |

### 4.1 `create`

| Mode | Behaviour |
| --- | --- |
| `full` | Calls `origin` first, then walks `get_auditlog_fields(self)` and reads each value **from the cache** with `field.convert_to_read(...)` inside a `ThrowAwayCache`, so computed/related fields that only exist in cache are captured before flush. Logged as `create` with `old_values=None`. |
| `fast` | Normalises `vals_list` (`_update_vals_list` turns empty `BaseModel` values into `False`, because `deepcopy` of an empty recordset is unsafe), deep-copies it, calls `origin`, and logs the raw user-supplied `vals` as `new_values`. |

### 4.2 `read`

Logged regardless of `log_type`: the rows returned by `origin` are re-keyed by `id` and passed as
`old_values` (the "value read"); `new_values` is `None`. Returns the original result untouched.
Skipped entirely when `auditlog_disabled_read` is in context.

### 4.3 `write`

```mermaid
sequenceDiagram
    participant C as caller
    participant W as write_full wrapper
    participant R as underlying write
    participant T as ThrowAwayCache
    participant DB as PostgreSQL
    participant RM as auditlog.rule.create_logs

    C->>W: write(vals)
    W->>W: guard check on (model, ids tuple)
    W->>W: auditlog_disabled_read = True
    W->>W: records_write = self without NewId, sudo, prefetch_fields=False
    W->>T: enter (clear transaction/env caches)
    T->>DB: records_write.read(get_auditlog_fields(model))
    DB-->>W: old_values
    T->>T: exit (restore caches)
    W->>R: origin write(vals)
    W->>W: flush_recordset()
    W->>W: skip logging if env.user in users_to_exclude
    W->>T: enter
    T->>DB: records_write.read(fields_list)
    DB-->>W: new_values
    T->>T: exit
    W->>RM: create_logs(uid, model, ids, "write", old_values, new_values, log_type)
    W-->>C: result
```

* The **re-entrancy guard** stores `(self._name, tuple(self.ids))` in the `auditlog_guard` context
  set; a nested call on the same recordset goes straight to `origin` — this is what breaks the
  infinite recursion that would occur when `create_logs` itself writes to a model covered by a rule.
* **`NewId` records are filtered out** (`records_write`): rows being created through a one2many
  command in the same transaction have no database id yet, so they cannot be logged by `write`.
* **`prefetch_fields=False`** avoids the wrapper's reads participating in prefetch, which would
  otherwise pull values into the user's cache and blur the old/new snapshots.
* `fast` mode does not read anything: it logs `old_values` as *each key of `vals` → `False`* and
  `new_values` as the user input, capturing intent rather than the final database state.

### 4.4 `unlink`

| Mode | Behaviour |
| --- | --- |
| `full` | Reads `get_auditlog_fields(self)` before deletion, then calls `origin`. If `capture_record` is set on the rule, the values become log lines; otherwise the header is still created (by `create_logs` with `old_values` only used when `capture_record`). |
| `fast` | Logs a header with **no** values and then calls `origin`. |

`unlink_full` passes `old_values` (it reads them unconditionally); the *lines* are only produced
when `auditlog_rule.capture_record` is true (checked inside `create_logs`).

### 4.5 `export_data`

No values are captured. `create_logs` creates a **single** header with `name = res_model` and
`res_ids = str(res_ids)` (a Python literal consumed by `auditlog.log.show_res_ids()`, see
[log storage](auditlog_addon_log_storage.md) §7).

---

## 5. `full` vs `fast`

| Aspect | `full` | `fast` |
| --- | --- | --- |
| Reads performed | `read()` of all auditlog fields before and/or after the operation, under `ThrowAwayCache` | none |
| `old_value` | real previous value | `False` placeholder |
| `*_value_text` for `*2many` | list of `(id, display_name)`, deleted targets as `(id, "DELETED")` | raw value |
| Cost | 2 extra `SELECT`s per write | negligible |
| Risk | heavier on wide models | cannot show what the value *was* |

`log_type` is copied onto every produced `auditlog.log` row (`additional_log_values`), so a rule
change does not retroactively alter old rows.

---

## 6. `create_logs()` — the write path into storage

`create_logs(uid, res_model, res_ids, method, old_values, new_values, additional_log_values)` is the
single funnel to the storage layer. It is called with `sudo()` from every wrapper.

```mermaid
flowchart TD
    A["create_logs(uid, res_model, res_ids, method, old, new)"] --> B["model_id = pool._auditlog_model_cache[res_model]"]
    B --> C["search auditlog.rule by model_id -> fields_to_exclude, capture_record"]
    C --> D["vals: model_id, method, user_id, http_request_id, http_session_id, log_type"]
    D --> E{"method == export_data?"}
    E -->|yes| F["create ONE log with name=res_model, res_ids=str(res_ids)"]
    E -->|no| G["for each res_id"]
    G --> H["diff = DictDiffer(new[res_id], old[res_id])"]
    H --> I{"method"}
    I -->|create| J["lines from diff.added()"]
    I -->|read| K["lines for the keys present in old_values[res_id]"]
    I -->|write| L["lines from diff.changed()"]
    I -->|unlink and capture_record| K
    I -->|unlink without capture_record| M["no lines"]
    J --> N["browse(res_id).fetch(display_name) -> name"]
    K --> N
    L --> N
    M --> N
    N --> O["auditlog.log.create(log_vals with line_ids commands)"]
```

Per-method line builders:

| Builder | Called for | Line values |
| --- | --- | --- |
| `_create_log_line_on_create` | `create` | `old_value = False`, `new_value` from the snapshot; x2many labels resolved in `full` mode. |
| `_create_log_line_on_read` | `read`, `unlink` + `capture_record` | `old_value` = the read value, `new_value = False`; x2many values resolved to `(id, display_name)` pairs. |
| `_create_log_line_on_write` | `write` | `old_value`/`new_value` from the two snapshots; in `full` mode x2many values are enriched with `display_name`s and ids that no longer exist are labelled `"DELETED"`. |

Field filtering is applied in **all three**: `FIELDS_BLACKLIST + fields_to_exclude` (rule-level
`fields_to_exclude_ids`). The blacklist is:

```
id, create_uid, create_date, write_uid, write_date, display_name, __last_update
```

---

## 7. `_get_field()` — the field metadata cache

Log lines require an `ir.model.fields` id, so the engine resolves every logged field name to field
metadata (cached per registry in `self.pool._auditlog_field_cache`):

```mermaid
flowchart LR
    A["_get_field(model_id, field_name)"] --> B{"cached for model.model?"}
    B -->|yes| E["return cached dict or False"]
    B -->|no| C["search ir.model.fields on model_id in [model] + model.inherited_model_ids"]
    C --> D{"found?"}
    D -->|no| F["cache False (dummy field, e.g. in_group_X on res.users)"]
    D -->|yes| G["field.read(load=_classic_write) stored in cache"]
    F --> E
    G --> E
```

* `_classic_write` loading is used deliberately (search then read, not `search_read`) so the cache
  holds plain column values.
* Inheritance is honoured by searching the model **and all its inherited models**.
* Fields without an `ir.model.fields` row (some related/dummy fields) yield `False` and produce
  **no** log line.

---

## 8. Helper classes

### 8.1 `DictDiffer`

```python
DictDiffer(current_dict, past_dict)
  .added()      # keys only in current
  .removed()    # keys only in past
  .changed()    # common keys with different values
  .unchanged()  # common keys with equal values
```

Set-algebra implementation: the constructor precomputes `set_current`, `set_past` and their
`intersect`; `added`/`removed` are set differences and `changed`/`unchanged` compare values of the
intersection. Used in `create_logs` to select which fields become lines (`added` for `create`,
`changed` for `write`).

### 8.2 `ThrowAwayCache`

A context manager that swaps out the **shared transaction cache** so reads hit the database:

```mermaid
sequenceDiagram
    participant CM as ThrowAwayCache
    participant T as env.transaction
    participant E as each env in transaction.envs
    CM->>T: for field_data, field_data_patches, field_dirty, protected, tocompute
    CM->>T: stash instance, install a cleared shallow copy
    CM->>E: stash env._field_cache_memo, clear it
    Note over CM,E: body runs with a clean slate (sudo reads cannot poison the user cache)
    CM->>T: restore original containers
    CM->>E: restore stashed memo contents
```

Why it is needed (both stated in the class docstring):

1. **Privilege isolation** — reading as `superuser` would otherwise leave values in the cache that
   the current user may not be allowed to see.
2. **Snapshot fidelity** — during a `write`, the wrapper must read *database* values without
   discarding the unsaved values the caller already has in cache.

---

## 9. Extension points and overrides

| Hook | Where | Use |
| --- | --- | --- |
| `get_auditlog_fields(model)` | `auditlog.rule`, `@api.model` | Returns the audited field names for a model. Default: all fields that are *not* computed/related, **or** are stored. Override to widen/narrow the snapshot. |
| `create_logs(...)` | `auditlog.rule` | Funnel to the storage layer; override to enrich `additional_log_values` or divert logs. |
| `auditlog_disabled_read` context key | set around internal reads | Suppress `read` logging in custom code. |
| `auditlog_guard` context key | set around `write` | Manual re-entrancy protection for custom writes. |
| `AuditlogRule` inherit | downstream addons | Add helpers; see §10. |

Downstream addons in this repository inherit `auditlog.rule` **only** to add idempotent rule
bootstrap helpers (they do not touch the patching machinery):

* `extra-addons/la_recaida_pos_admin/models/auditlog_rule.py::AuditlogRule.lr_ensure_pos_audit_rules()`
* `extra-addons/la_recaida_inventory/models/auditlog_rule.py::AuditlogRule.lr_ensure_inventory_audit_rules()`

Both search a rule by `model_id.model`, create a confirmed rule (`log_create`/`log_write`/
`log_unlink` on) if the model exists, and (re)link an `ir.model.data` xmlid with `noupdate=True`.
This exists because of the `unique(model_id)` constraint: a restored database may already contain
the rule *without* its xmlid, and a plain `<record>` would violate `auditlog_rule_model_uniq`.
`scripts/fix_auditlog_rules.py` is the manual, idempotent entry point for the same repair (requires
`CONFIRM_DESTRUCTIVE=1`). See
[POS admin backend models](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_backend_models.md)
and
[inventory addon bootstrap and audit configuration](../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/addon_bootstrap_and_audit_configuration.md)
for the concrete rule lists.

### 9.1 Migration

`extra-addons/auditlog/migrations/19.0.1.0.0/post-migration.py::migrate` rewrites legacy rule state
`subscribed` → `confirmed`. Without it, old rules would sit in a state the engine ignores
(`_patch_methods` requires `state == "confirmed"`).

---

## 10. Invariants, pitfalls and performance notes

| Topic | Detail |
| --- | --- |
| **One rule per model** | `unique(model_id)` — the second rule raises *"There is already a rule defined on this model."* Always search-then-link (see §9). |
| **Draft = no patching** | `_patch_methods` and `_register_hook` skip non-confirmed rules; `state` writes trigger `_register_hook()` immediately in the current worker. |
| **Cross-worker consistency** | `_update_registry()` sets `registry.registry_invalidated`, so other workers rebuild the registry and re-run `_register_hook`; within a request that flag is not honoured, which is fine because the local worker already patched. During `import_file` the flag is skipped. |
| **Double wrapping** | Prevented by the `auditlog_ruled_*` class attributes; `_revert_methods` only unwraps methods that still carry `origin`. |
| **Recursion** | `write` is guarded by the `auditlog_guard` context set; `read` by `auditlog_disabled_read`; both are required because `create_logs` itself browses/reads the audited record (`fetch(["display_name"])`) and writes to `auditlog.log`. |
| **`NewId` records** | Filtered out of `write` snapshots; `create` logs them only after `origin` assigned real ids. |
| **Caches are per registry** | `_auditlog_model_cache` / `_auditlog_field_cache` are plain dicts on the pool; a field added at runtime is only picked up after a registry reload. |
| **`create_logs` needs the cache entry** | It reads `self.pool._auditlog_model_cache[res_model]` directly — a model whose rule was never patched in this registry will `KeyError` if something calls `create_logs` for it manually. |
| **`log_type` is frozen at patch time** | Changing `log_type` requires the rule write (which re-runs `_register_hook`) or a registry reload for **other** workers. |
| **Reads are noisy** | `log_read` logs every `read()` of the model; enable it selectively. |
| **x2many labels** | `full` mode resolves `(id, display_name)`; missing targets are labelled `"DELETED"` rather than raising. |
| **`users_to_exclude_ids` uses `active_test=False`** | Archived users still suppress their own changes. |

---

## 11. End-to-end flow

```mermaid
sequenceDiagram
    participant App as Business code (e.g. POS admin)
    participant W as patched create/write/unlink
    participant TC as ThrowAwayCache
    participant R as auditlog.rule
    participant H as auditlog.http.request/session
    participant L as auditlog.log / line

    App->>W: write(vals) on audited model
    W->>TC: enter, snapshot old values
    W->>W: origin write(vals), flush_recordset
    W->>TC: enter, snapshot new values
    W->>R: create_logs(uid, model, ids, "write", old, new, log_type)
    R->>H: current_http_request(), current_http_session()
    R->>R: DictDiffer -> changed fields, drop blacklist + fields_to_exclude_ids
    R->>R: _get_field() per field (registry cache)
    R->>R: build (id, display_name) text for x2many in full mode
    R->>L: auditlog.log.create(vals with line_ids commands)
    R-->>W: done
    W-->>App: original write result
```

---

## 12. Quick reference — file map

| File | Content |
| --- | --- |
| `extra-addons/auditlog/models/auditlog_rule.py` | This page: `AuditlogRule`, `DictDiffer`, `ThrowAwayCache`, `FIELDS_BLACKLIST`, `EMPTY_DICT`. |
| `extra-addons/auditlog/models/auditlog_log.py`, `auditlog_log_line.py`, `auditlog_log_line_view.py` | [log storage](auditlog_addon_log_storage.md). |
| `extra-addons/auditlog/models/auditlog_http_request.py`, `auditlog_http_session.py`, `wizards/autovacuum.py` | [HTTP context](auditlog_addon_http_context.md). |
| `extra-addons/auditlog/migrations/19.0.1.0.0/post-migration.py` | `subscribed` → `confirmed` rule state migration (§9.1). |
| `extra-addons/auditlog/__manifest__.py`, `__init__.py`, `models/__init__.py` | Packaging and model load order — see [auditlog addon](../auditlog_addon.md). |
| `extra-addons/la_recaida_pos_admin/models/auditlog_rule.py` | `lr_ensure_pos_audit_rules()`. |
| `extra-addons/la_recaida_inventory/models/auditlog_rule.py` | `lr_ensure_inventory_audit_rules()`. |
| `scripts/fix_auditlog_rules.py` | Manual xmlid repair via the POS helper (`CONFIRM_DESTRUCTIVE=1`). |
