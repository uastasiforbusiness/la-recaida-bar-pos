# Audit Log Addon (`auditlog_addon`)

## 1. Introduction and purpose

`auditlog_addon` is the **vendored OCA `auditlog` module** shipped in
`extra-addons/auditlog` (module *Audit Log*, version `20.0.2.0.2`, author
"ABF OSIELL, Odoo Community Association (OCA)", license AGPL-3, upstream
<https://github.com/OCA/server-tools>). It is the **generic, model-agnostic audit
engine** of this repository: every other audit feature in the project (POS cash
drawers, inventory movements, employee changes, the `la_recaida_audit` reporting
app) is either produced by this module's logs or layered on top of its rule
model.

Its purpose is to answer, for any record of any Odoo model:

1. **Who** changed it (user, HTTP session, HTTP request),
2. **When** (log `create_date`, timezone-converted `display_name`),
3. **What** changed (per-field old/new values, with readable text for
   relational fields),
4. **Which operation** did it (`create`, `read`, `write`, `unlink`,
   `export_data`),
5. and, optionally, **what the record looked like at deletion time**.

It achieves this **without touching business models**: rules are stored as data
(`auditlog.rule`) and the addon *patches the ORM methods at runtime* for the
models referenced by confirmed rules. There is no inheritance of business
models, no controller, and no HTTP endpoint — the module depends only on
`base`.

Key characteristics:

| Aspect | Value |
| --- | --- |
| Technical name | `auditlog` |
| Dependencies | `base` only |
| Application flag | `application: True` (own *Audit* top menu) |
| Capture modes | `full` (snapshot before/after) and `fast` (log assigned values only) |
| Captured operations | `create`, `read`, `write`, `unlink`, `export_data` — each toggleable per rule |
| Storage | `auditlog.log` (one row per record affected) + `auditlog.log.line` (one row per field) |
| Context tables | `auditlog.http.session`, `auditlog.http.request` |
| Retention | `auditlog.autovacuum` wizard driven by an (inactive by default) daily cron |
| Packaging | OCA `whool` build backend (`extra-addons/auditlog/pyproject.toml`) |

---

## 2. Position inside the platform

The addon is the lowest layer of the
[Audit capture, reporting and compliance](../Audit_capture,_reporting,_and_compliance.md)
branch of the wiki.

```mermaid
flowchart TB
    base["Odoo base (ir.model, ir.model.fields, res.users)"]
    al["auditlog_addon<br/>extra-addons/auditlog"]
    lra["la_recaida_audit_addon<br/>restaurant audit app, dashboard, reviews"]
    admin["la_recaida_pos_admin<br/>lr_ensure_pos_audit_rules"]
    inv["la_recaida_inventory<br/>lr_ensure_inventory_audit_rules"]
    ops["scripts/fix_auditlog_rules.py<br/>xmlid repair on restored DBs"]

    base --> al
    al --> lra
    admin -->|"extends auditlog.rule"| al
    inv -->|"extends auditlog.rule"| al
    ops -->|"uses auditlog.rule API"| al
```

Consumers / integrators documented elsewhere:

| Consumer | Relationship | Documentation |
| --- | --- | --- |
| `extra-addons/la_recaida_audit` | Restaurant-specific audit domain (kinds, events, reviews, reports) that layers on top of the same requirement of "everything is traced". | [la_recaida_audit_addon](la_recaida_audit_addon.md) |
| `extra-addons/la_recaida_pos_admin/models/auditlog_rule.py` | `_inherit = "auditlog.rule"`, adds `lr_ensure_pos_audit_rules()`: creates or re-links (`ir.model.data`) confirmed rules per POS model, tolerating the `unique(model_id)` constraint on restored databases. | [pos_admin_backend_models](../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_backend_models.md) |
| `extra-addons/la_recaida_inventory/models/auditlog_rule.py` | Same pattern with `lr_ensure_inventory_audit_rules()` for inventory models. | [addon_bootstrap_and_audit_configuration](../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/addon_bootstrap_and_audit_configuration.md) |
| `scripts/fix_auditlog_rules.py` | Manual/auditable shell script (`CONFIRM_DESTRUCTIVE=1 odoo shell ... < scripts/fix_auditlog_rules.py`) that calls `lr_ensure_pos_audit_rules()` to heal databases where the rule exists without its xmlid. | [odoo_operations_and_data_scripts_pos_session_recovery](../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_pos_session_recovery.md) |

---

## 3. Architecture overview

### 3.1 Data model

```mermaid
erDiagram
    AUDITLOG_RULE ||--o{ AUDITLOG_LOG : "model_id / filters"
    AUDITLOG_LOG ||--o{ AUDITLOG_LOG_LINE : "line_ids"
    AUDITLOG_LOG }o--|| IR_MODEL : "model_id"
    AUDITLOG_LOG }o--|| RES_USERS : "user_id"
    AUDITLOG_LOG }o--|| AUDITLOG_HTTP_REQUEST : "http_request_id"
    AUDITLOG_LOG }o--|| AUDITLOG_HTTP_SESSION : "http_session_id"
    AUDITLOG_LOG_LINE }o--|| IR_MODEL_FIELDS : "field_id"
    AUDITLOG_HTTP_SESSION ||--o{ AUDITLOG_HTTP_REQUEST : "http_request_ids"
    AUDITLOG_RULE }o--o{ RES_USERS : "user_ids / users_to_exclude_ids"
    AUDITLOG_RULE }o--o{ IR_MODEL_FIELDS : "fields_to_exclude_ids"
    AUDITLOG_LOG_LINE_VIEW }o--|| AUDITLOG_LOG : "SQL join"
    AUDITLOG_LOG_LINE_VIEW }o--|| AUDITLOG_LOG_LINE : "SQL join"
```

`auditlog.log.line.view` is an `_auto = False`, `_log_access = True` SQL view
(`SELECT ... FROM auditlog_log_line JOIN auditlog_log`) that flattens the
line+log pair so field-level changes can be searched/filtered (by model, user,
res_id, method, HTTP request) from a single screen.

### 3.2 Component inventory

| File | Component | Role |
| --- | --- | --- |
| `__manifest__.py` | module descriptor | Deps `base`, loads `security/res_groups.xml`, `security/ir.access.csv`, `data/ir_cron.xml`, `views/menu.xml` and the four entity view files. |
| `__init__.py`, `models/__init__.py`, `wizards/__init__.py` | package bootstrap | Register models in load order (`http_request` → `http_session` → `log` → `log_line` → `log_line_view` → `rule`) and the `auditlog.autovacuum` wizard so the cron record can resolve `model_auditlog_autovacuum`. |
| `models/auditlog_rule.py` | `AuditlogRule`, `DictDiffer`, `ThrowAwayCache` | The engine: rule configuration, runtime ORM method patching, field-diff computation, log assembly. |
| `models/auditlog_log.py` | `AuditlogLog` | Log header (`auditlog.log`) — one row per affected record and operation; keeps denormalised `model_name` / `model_model`; `show_res_ids()` action for export logs. |
| `models/auditlog_log_line.py` | `AuditlogLogLine` | Per-field detail (`auditlog.log.line`) with `old_value` / `new_value` and their human-readable `*_text` counterparts. |
| `models/auditlog_log_line_view.py` | `AuditlogLogLineView` | SQL view model for flattened search. |
| `models/auditlog_http_request.py` | `AuditlogHTTPRequest` | Per-request context row; `current_http_request()`. |
| `models/auditlog_http_session.py` | `AuditlogHTTPSession` | Per-session context row; `current_http_session()`. |
| `wizards/autovacuum.py` | `AuditlogAutovacuum` | Retention wizard: `autovacuum(days, chunk_size)`. |
| `migrations/19.0.1.0.0/post-migration.py` | `migrate(cr, version)` | Renames rule state `subscribed` → `confirmed`. |
| `pyproject.toml` | build metadata | OCA `whool` backend (`requires = ["whool"]`). |

### 3.3 Capture pipeline

```mermaid
flowchart LR
    caller["Business code / RPC call<br/>model.write(vals)"]
    patch["Patched ORM method<br/>(write_full / write_fast)"]
    snap["Snapshot old values<br/>ThrowAwayCache + sudo().read()"]
    origin["Original ORM method<br/>(method.origin)"]
    new["Read new values (full) or<br/>assigned vals (fast)"]
    logs["AuditlogRule.create_logs()"]
    diff["DictDiffer<br/>added / changed / removed"]
    line["auditlog.log.line rows"]
    head["auditlog.log row"]
    ctx["http.request / http.session<br/>current_*()"]

    caller --> patch
    patch --> snap
    snap --> origin
    origin --> new
    new --> logs
    logs --> diff
    diff --> line
    logs --> head
    ctx --> head
    line --> head
```

Detailed sequence for a `write` in `full` mode:

```mermaid
sequenceDiagram
    participant C as Caller
    participant M as Patched write (write_full)
    participant T as ThrowAwayCache
    participant R as auditlog.rule
    participant L as auditlog.log
    participant H as auditlog.http.request

    C->>M: model.write(vals)
    M->>M: skip if (model, ids) already in context auditlog_guard
    M->>T: enter (clears transaction field cache)
    T->>R: get_auditlog_fields(model) then sudo().read(fields)
    T->>T: exit (restores user cache)
    M->>M: write_full.origin(self, vals) then flush_recordset()
    alt current user in users_to_exclude_ids
        M-->>C: return result (no log)
    else logged
        M->>T: enter again
        T->>R: read new values
        M->>R: create_logs(uid, model, ids, "write", old, new, {log_type})
        R->>H: current_http_request()
        R->>L: create(log + line_ids)
        M-->>C: return result
    end
```

---

## 4. Sub-modules

The module splits into three documented slices plus packaging/maintenance that
is documented together with the HTTP context slice.

### 4.1 Rule engine — [auditlog_addon_rule_engine.md](auditlog_addon/auditlog_addon_rule_engine.md)

The heart of the addon (`models/auditlog_rule.py`):

* **`AuditlogRule`** (`auditlog.rule`) — configuration per model
  (`unique(model_id)`): `log_create`, `log_read`, `log_write`, `log_unlink`,
  `log_export_data`, `log_type` (`full` / `fast`), `state`
  (`draft` / `confirmed`), `capture_record`, `user_ids`,
  `users_to_exclude_ids`, `fields_to_exclude_ids`, `action_id`.
* **Runtime patching** — `_register_hook()` (called by the registry at load)
  searches confirmed rules and calls `_patch_methods()`, which wraps
  `create`, `read`, `write`, `unlink`, `export_data` on the *model class*
  (`model.env.registry[model._name]`), keeps the original in `method.origin`,
  and marks the model with a `auditlog_ruled_<method>` flag to stay idempotent.
  `_revert_methods()` unwraps them and calls `_update_registry()` (sets
  `registry.registry_invalidated = True`) so other workers reload.
* **`create_logs()`** — single writer of audit data: resolves `model_id` from
  the pool cache, builds one `auditlog.log` per `res_id`, computes the diff with
  **`DictDiffer`** (`added/removed/changed/unchanged`), delegates to
  `_create_log_line_on_{create,read,write}`, resolves field metadata through
  `_get_field()` (a cached `ir.model.fields` lookup that also walks
  `inherited_model_ids` and tolerates dummy fields), and attaches the current
  HTTP request/session.
* **`ThrowAwayCache`** — context manager that swaps out the transaction's field
  cache containers and each env's `_field_cache_memo`, so logging can read
  values **as superuser** (and freshly flushed values mid-write) without
  poisoning or invalidating the end user's cache.
* **Recursion guards** — `auditlog_disabled_read` in the context stops logs from
  being produced by the addon's own reads, and `auditlog_guard` (a set of
  `(model, ids)` tuples) prevents a `write` triggered inside a logged `write`
  from re-entering.
* **Confirm/draft lifecycle** — `set_to_confirmed()` creates an
  `ir.actions.act_window` *"View logs"* bound to the model (`binding_model_id`,
  domain on `model_id` + `active_id`) and stores it in `action_id`;
  `set_to_draft()` reverts the patches and deletes the action; `unlink()` forces
  draft first.

### 4.2 Log storage — [auditlog_addon_log_storage.md](auditlog_addon/auditlog_addon_log_storage.md)

The persistence layer:

* **`AuditlogLog`** (`auditlog.log`) — `name` (record display name captured at
  log time), `model_id` + denormalised `model_name` / `model_model`, `res_id`,
  `res_ids` (used by `export_data` logs, exported as a browsable domain by
  `show_res_ids()` via `safe_eval`), `user_id`, `method`, `log_type`,
  `http_session_id`, `http_request_id`, `line_ids`. `create`/`write` enforce a
  non-empty `model_id` (`UserError`) and keep the denormalised model labels in
  sync.
* **`AuditlogLogLine`** (`auditlog.log.line`) — `field_id` (required, enriched
  with `field_name` / `field_description`), `old_value` / `new_value`
  (raw, JSON-serialisable) and `old_value_text` / `new_value_text` (readable
  form; for `*2many` fields a list of `(id, display_name)` pairs, with
  `"DELETED"` placeholders for targets that no longer exist).
* **`AuditlogLogLineView`** (`auditlog.log.line.view`) — non-stored SQL view
  (`_auto = False`, `_table_sql`) joining lines and logs for cross-cutting
  search; exposed read-only to `base.group_erp_manager`.

### 4.3 HTTP context and maintenance — [auditlog_addon_http_context.md](auditlog_addon/auditlog_addon_http_context.md)

* **`AuditlogHTTPSession`** (`auditlog.http.session`) —
  `current_http_session()` deduplicates on `(session sid, uid)` during a request
  cycle and returns the row id, or `False` outside an HTTP request.
* **`AuditlogHTTPRequest`** (`auditlog.http.request`) —
  `current_http_request()` stores `path`, `url_root`, `user_id`, `user_context`
  and the session; the id is memoised on the werkzeug request object
  (`httprequest.auditlog_http_request_id`) and re-validated with a raw SQL
  `SELECT` before reuse, because the row may have been rolled back after a
  concurrency error.
* **`AuditlogAutovacuum`** (`auditlog.autovacuum`) — `autovacuum(days,
  chunk_size)` deletes rows older than `days` from `auditlog.log`,
  `auditlog.http.request` and `auditlog.http.session`, ordered
  `create_date asc` and bounded by `chunk_size`; invoked by the cron
  `ir_cron_auditlog_autovacuum` (`data/ir_cron.xml`, daily, **inactive by
  default**, `code = model.autovacuum(180)`).
* **Packaging / registration** — the `__manifest__.py`, the three `__init__.py`
  files and the `19.0.1.0.0` post-migration live in the same slice and are
  documented there.

---

## 5. Configuration and operation

### 5.1 Creating a rule

1. Create an `auditlog.rule`, choose the model (`model_id`), decide which
   operations to log and the log type. Only **stored** fields are captured by
   default (`get_auditlog_fields()` returns non-computed/non-related fields plus
   stored computed/related ones — overridable per model).
2. Press **Confirm** (`set_to_confirmed()`): state becomes `confirmed`, the ORM
   methods are patched immediately and the *View logs* smart button is bound to
   the model.
3. Reverting to draft (`set_to_draft()`) unwraps the patches and removes the
   action; deleting a rule forces draft first.

Because a rule is unique per model and rule creation requires a valid
`model_id`, module-provided rules must be created idempotently — see the
`lr_ensure_*_audit_rules()` helpers in `la_recaida_pos_admin` and
`la_recaida_inventory` and the `scripts/fix_auditlog_rules.py` recovery script.

### 5.2 Capture modes

| Mode | Behaviour | Cost |
| --- | --- | --- |
| `full` | Reads the record before and after the operation (`sudo()`, `prefetch_fields=False`, wrapped in `ThrowAwayCache`) and stores every audited field, including stored computed fields that changed as a consequence. For `unlink`, the full record is stored when `capture_record` is enabled. | Extra SELECTs and log lines per operation |
| `fast` | Logs only the values explicitly assigned by `create` / `write` (`old_value` is `False`), giving a lighter trail. `_update_vals_list()` normalises empty recordsets to `False` so `deepcopy` works. | Minimal |

### 5.3 Filtering and exclusions

* **`user_ids`** — restrict the rule to specific users (empty = all users).
* **`users_to_exclude_ids`** — changes made by these users are never logged
  (checked before `create_logs`; reads of the record still happen in `full`
  mode before the check on `create`/`unlink`).
* **`fields_to_exclude_ids`** — field names skipped when building log lines.
* **`FIELDS_BLACKLIST`** — always skipped: `id`, `create_uid`, `create_date`,
  `write_uid`, `write_date`, `display_name`, `__last_update`.
* **`log_read`** — disabled by default; enabling it writes one log per read call
  with all read fields, which is very verbose. Reads issued by the addon itself
  carry `auditlog_disabled_read` and are never logged.
* **`log_export_data`** — enabled by default; produces a single "log without
  lines" row whose `res_ids` records the exported ids (`show_res_ids()` renders
  them).

### 5.4 Retention

The autovacuum cron ships **inactive**: activate `Auto-vacuum audit logs` and
adjust the `model.autovacuum(N)` argument to the retention period in days. Logs,
HTTP requests and HTTP sessions are deleted together; there is no archive step,
so exporting before shrinking the window is the only way to keep history.

---

## 6. Access control

`security/res_groups.xml` defines a dedicated privilege *Auditlog Rights* with:

* `auditlog.group_auditlog_user` — read-only on `auditlog.rule`, `auditlog.log`,
  `auditlog.log.line`, `auditlog.http.session`, `auditlog.http.request`, and
  CRUD on the `auditlog.autovacuum` wizard;
* `auditlog.group_auditlog_manager` — full CRUD on the five entities, implied to
  `base.group_system`;
* `auditlog.log.line.view` — read-only for `base.group_erp_manager`
  (`security/ir.access.csv`).

The addon writes logs as `sudo()`, so logging never depends on the end user's
access rights; the values themselves are captured through
`ThrowAwayCache` so the elevated read does not leak into the user's cache.

---

## 7. Performance, caveats and maintenance

* **Registry hook cost** — `_register_hook()` runs whenever the registry loads
  and re-patches every confirmed rule; `_update_registry()` marks the registry
  invalidated so peer workers reload after a rule change.
* **Growing tables** — `auditlog_log` / `auditlog_log_line` grow with every
  audited operation; use `fast` mode, `fields_to_exclude_ids`, user exclusions,
  and the autovacuum cron for high-traffic models (`pos.order`,
  `pos.order.line`, `stock.move`).
* **Logging writes from inside logging** — the `auditlog_guard` context and the
  `auditlog_disabled_read` flag exist precisely to break these loops; keep them
  when extending the patched methods.
* **Field metadata cache** — `pool._auditlog_field_cache` and
  `pool._auditlog_model_cache` memoise `ir.model.fields` reads and
  model-name → `ir.model` id mapping; they are per-registry and rebuilt on
  registry reload.
* **Unique rule per model** — `models.Constraint("unique(model_id)")` is the
  reason data files declaring rules must be adapted on restored databases (see
  `lr_ensure_*_audit_rules()` and `scripts/fix_auditlog_rules.py`).
* **Migrations** — the bundled `19.0.1.0.0/post-migration.py` renames the rule
  state `subscribed` → `confirmed`; any future rename must ship a similar
  migration because rules are data.
* **Build** — `extra-addons/auditlog/pyproject.toml` uses the OCA `whool`
  backend; see
  [repository_tooling_and_config](../Engineering,_deployment,_recovery,_and_data_lifecycle/repository_tooling_and_config.md).

---

## 8. Related pages

* Upstream wiki branch: [Audit capture, reporting and compliance](../Audit_capture,_reporting,_and_compliance.md)
* Sub-modules: [rule engine](auditlog_addon/auditlog_addon_rule_engine.md) ·
  [log storage](auditlog_addon/auditlog_addon_log_storage.md) ·
  [HTTP context & maintenance](auditlog_addon/auditlog_addon_http_context.md)
* Application layer: [la_recaida_audit_addon](la_recaida_audit_addon.md)
* Rule bootstrapping: [pos_admin_backend_models](../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_backend_models.md),
  [addon_bootstrap_and_audit_configuration](../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/addon_bootstrap_and_audit_configuration.md),
  [odoo_operations_and_data_scripts_pos_session_recovery](../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_pos_session_recovery.md)
* Deployment context (addons path, Odoo entrypoint): [container_deployment_and_bootstrap](../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md)
