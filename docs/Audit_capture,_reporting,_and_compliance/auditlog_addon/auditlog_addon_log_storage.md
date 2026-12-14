# Auditlog Log Storage

Persistence layer of the `auditlog` addon: the two concrete tables that hold every captured change
(`auditlog.log` header + `auditlog.log.line` details) and the read-only SQL view model
(`auditlog.log.line.view`) used to report across records.

Part of the [auditlog addon](../auditlog_addon.md) inside
[Audit capture, reporting, and compliance](../../Audit_capture,_reporting,_and_compliance.md).
Who *decides* that something must be logged, and how the ORM is patched, is documented in
[auditlog rule engine](auditlog_addon_rule_engine.md); how request/session columns are populated is
documented in [auditlog HTTP context](auditlog_addon_http_context.md).

---

## 1. Purpose and scope

| Concern | Owner |
| --- | --- |
| Decide what to log, patch `create/read/write/unlink/export_data` | [rule engine](auditlog_addon_rule_engine.md) |
| Resolve current HTTP session/request ids, autovacuum cron | [HTTP context](auditlog_addon_http_context.md) |
| **Persist header + detail rows, keep durable snapshots, expose flattened read model** | **this page** |

The storage layer guarantees three properties that the rest of the addon relies on:

1. **One header row per audited record operation.** `auditlog.log` stores *who* (`user_id`), *on
   what* (`model_id`, `res_id`, `name`), *how* (`method`), *when* (`create_date`, auto-stamped) and
   *in which HTTP context* (`http_session_id`, `http_request_id`).
2. **One line per touched field.** `auditlog.log.line` stores `old_value` / `new_value` plus
   human-readable `*_value_text` variants for the technical and relational values.
3. **Durability through denormalised text snapshots.** `model_name`, `model_model`, `field_name`
   and `field_description` are copied at write time so the log stays readable after `ir.model` /
   `ir.model.fields` rows are deleted or renamed (both foreign keys are `ondelete="set null"`).

---

## 2. Component map

```mermaid
classDiagram
    class AuditlogLog {
        _name : auditlog.log
        _order : create_date desc
        name : Char
        model_id : Many2one
        model_name : Char
        model_model : Char
        res_id : Integer
        res_ids : Char
        user_id : Many2one
        method : Char
        log_type : Selection
        line_ids : One2many
        http_session_id : Many2one
        http_request_id : Many2one
        create(vals_list)
        write(vals)
        show_res_ids()
    }
    class AuditlogLogLine {
        _name : auditlog.log.line
        field_id : Many2one
        log_id : Many2one
        old_value : Text
        new_value : Text
        old_value_text : Text
        new_value_text : Text
        field_name : Char
        field_description : Char
        create(vals_list)
        write(vals)
    }
    class AuditlogLogLineView {
        _name : auditlog.log.line.view
        _inherit : auditlog.log.line
        _auto : False
        _log_access : True
        model_id : Many2one
        res_id : Integer
        user_id : Many2one
        method : Char
        http_session_id : Many2one
        http_request_id : Many2one
        log_type : Selection
        _select_query()
        _from_query()
        _table_sql : SQL
    }
    AuditlogLog "1" --> "*" AuditlogLogLine : line_ids
    AuditlogLogLine <|-- AuditlogLogLineView : SQL projection
```

### Model summary

| Model (`_name`) | Type | Table | Writable | Purpose |
| --- | --- | --- | --- | --- |
| `auditlog.log` | `models.Model` | `auditlog_log` | yes | Operation header, one per record per method |
| `auditlog.log.line` | `models.Model` | `auditlog_log_line` | yes | Field-level old/new values |
| `auditlog.log.line.view` | `models.Model`, `_auto = False` | SQL view `auditlog_log_line_view` | no (read-only) | Line flattened with its header for reporting |

Views and ACLs for both concrete models ship in the module data list of
`extra-addons/auditlog/__manifest__.py` (`views/auditlog_log_views.xml`,
`views/auditlog_log_line_views.xml`, `security/ir.access.csv`, `data/ir_cron.xml`).

---

## 3. Data model

```mermaid
erDiagram
    IR_MODEL ||--o{ AUDITLOG_LOG : "model_id (set null)"
    IR_MODEL_FIELDS ||--o{ AUDITLOG_LOG_LINE : "field_id (set null)"
    RES_USERS ||--o{ AUDITLOG_LOG : "user_id"
    AUDITLOG_HTTP_SESSION ||--o{ AUDITLOG_LOG : "http_session_id"
    AUDITLOG_HTTP_REQUEST ||--o{ AUDITLOG_LOG : "http_request_id"
    AUDITLOG_LOG ||--o{ AUDITLOG_LOG_LINE : "log_id (cascade)"

    AUDITLOG_LOG {
        char name "display_name of resource, 64 chars"
        many2one model_id "indexed"
        char model_name "snapshot of ir.model.name"
        char model_model "snapshot of ir.model.model"
        int res_id "record id"
        char res_ids "python literal, export_data only"
        many2one user_id "res.users"
        char method "create|read|write|unlink|export_data"
        selection log_type "full|fast"
        text user_context
        datetime create_date "ordering key, desc"
    }
    AUDITLOG_LOG_LINE {
        many2one log_id "indexed, cascade delete"
        many2one field_id "indexed, set null"
        text old_value "raw stored value"
        text new_value "raw stored value"
        text old_value_text "label list for x2many, full log"
        text new_value_text "label list for x2many, full log"
        char field_name "technical snapshot"
        char field_description "label snapshot"
    }
```

### 3.1 `auditlog.log` fields

| Field | Type | Notes |
| --- | --- | --- |
| `name` | `Char(size=64)` | Filled by the rule engine with the audited record's `display_name`; for `export_data` logs it is the technical model name instead. |
| `model_id` | `Many2one(ir.model)`, indexed, `ondelete="set null"` | Mandatory at creation (see `create`/`write` guards). |
| `model_name` / `model_model` | `Char`, readonly | Snapshots of `ir.model.name` and `ir.model.model`, refreshed whenever `model_id` is written. |
| `res_id` | `Integer` | Audited record id (single-record log). |
| `res_ids` | `Char` | Python literal list of ids, only populated for `export_data` logs; consumed by `show_res_ids()`. |
| `user_id` | `Many2one(res.users)` | Actor (`env.uid` at capture time). |
| `method` | `Char(size=64)` | `create`, `read`, `write`, `unlink` or `export_data`. |
| `line_ids` | `One2many(auditlog.log.line, log_id)` | Detail rows. |
| `http_session_id` | `Many2one(auditlog.http.session)`, indexed | Filled from the HTTP context; see [HTTP context](auditlog_addon_http_context.md). |
| `http_request_id` | `Many2one(auditlog.http.request)`, indexed | Filled from the HTTP context. |
| `log_type` | `Selection[full, fast]` | Mirrors the rule's `log_type` at capture time; drives whether `*_value_text` carries resolved x2many labels. |

### 3.2 `auditlog.log.line` fields

| Field | Type | Notes |
| --- | --- | --- |
| `field_id` | `Many2one(ir.model.fields)`, indexed, `ondelete="set null"` | Mandatory at creation. |
| `log_id` | `Many2one(auditlog.log)`, indexed, `ondelete="cascade"` | Deleting a header removes all its lines. |
| `old_value` / `new_value` | `Text` | Raw values as stored (False for create/delete sides). |
| `old_value_text` / `new_value_text` | `Text` | Same values, but for `*2many` fields in `full` mode a list of `(id, display_name)` tuples; deleted targets appear as `(id, "DELETED")`. |
| `field_name` / `field_description` | `Char`, readonly | Snapshots of `ir.model.fields.name` and `field_description`. |

---

## 4. Protection and snapshot invariants

Both concrete models enforce their foreign key at Python level and re-derive the snapshot columns on
every write, so a log can never point at an "anonymous" model or field.

```mermaid
flowchart TD
    A["create(vals_list)"] --> B{"vals has model_id / field_id?"}
    B -->|no| E["raise UserError"]
    B -->|yes| C["sudo().browse(ir.model / ir.model.fields)"]
    C --> D["vals.update(model_name, model_model / field_name, field_description)"]
    D --> F["super().create(vals_list)"]
    G["write(vals)"] --> H{"key present and empty?"}
    H -->|yes| E
    H -->|no| C
```

Consequences worth knowing when extending:

* The snapshot update runs with `sudo()` so log creation never fails on `ir.model` ACLs for a
  non-admin actor.
* `write({"model_id": False})` and `write({"field_id": False})` raise `UserError`; the `set null`
  behaviour of the FK only applies when the *target* record is deleted, not when a user clears the
  field.
* `ir.model` / `ir.model.fields` deletions leave orphan logs whose `*_name` / `*_description`
  snapshots keep them readable — but their `field_id` is `False`, so the SQL view and any
  `field_id`-based grouping lose that link.

---

## 5. Write path: how rows are created

Rows are always created by `auditlog.rule.create_logs()` (documented in
[rule engine](auditlog_addon_rule_engine.md)). The storage layer receives fully prepared values and,
for bulk operations, nested `Command.create` line values created in a single `create` call.

```mermaid
sequenceDiagram
    participant R as auditlog.rule.create_logs
    participant H as auditlog.http.request/session
    participant L as auditlog.log
    participant LL as auditlog.log.line

    R->>H: current_http_request(), current_http_session()
    H-->>R: ids or False
    R->>R: DictDiffer(new, old), filter fields_to_exclude + blacklist
    R->>L: create(vals with line_ids commands)
    L->>L: snapshot model_name / model_model
    L->>LL: create(line vals) via One2many commands
    LL->>LL: snapshot field_name / field_description
    Note over R,L: export_data logs are created once per operation (no per-record loop)
    R-->>R: unlink without capture_record creates header with no lines
```

Key behaviours of the resulting rows:

* **`create`** – `old_value` is `False`, `new_value` holds every audited field of the new record.
* **`write`** – only differing fields produce lines (`diff.changed()`), old and new values both set.
* **`read`** – `new_value` is `False`; lines exist only for the fields actually read.
* **`unlink`** – `new_value` is `False`; lines are produced only when the rule sets
  `capture_record` ("Log values on deletion").
* **`export_data`** – a single header with `name = res_model` and `res_ids = str(res_ids)`, no lines.
* **`fast` log type** – the rule engine does not read previous values; `old_value` carries `False`
  placeholders and `*_value_text` is not enriched with x2many labels.
* Fields listed in the rule's `fields_to_exclude_ids` (plus the addon's internal blacklist) never
  produce lines.

---

## 6. Read model: `auditlog.log.line.view`

`AuditlogLogLineView` inherits `auditlog.log.line` and is declared `_auto = False`, so Odoo creates
no table; the model maps a SQL view that joins a line with its header and exposes the header columns
next to the detail columns. `_log_access = True` keeps the audit columns (`create_date`,
`create_uid`, `write_date`, `write_uid`) selectable from the projection.

```mermaid
flowchart LR
    subgraph View["auditlog_log_line_view (SELECT ...)"]
        V1["line columns: field_id, log_id, old/new value, text, field_name, field_description"]
        V2["header columns: name, model_id, model_name, model_model, res_id, user_id, method"]
        V3["context columns: http_session_id, http_request_id, log_type"]
    end
    LL["auditlog_log_line alogl"] -- "JOIN alog.id = alogl.log_id" --> V1
    AL["auditlog_log alog"] --> V2
    AL --> V3
```

Implementation notes:

* `_select_query()` returns the flat column list, `_from_query()` returns the `JOIN` clause and
  `_table_sql` (Odoo 19+/20 style) composes them into `(SELECT ... FROM ...)`.
* `log_type` is declared with a lambda that borrows the selection from
  `auditlog.rule._fields["log_type"].selection` — this is the only runtime coupling of the storage
  layer to the rule model, and it keeps the two selections in sync in the UI.
* Because the underlying table is a `JOIN` of two base tables, filters are cheapest on columns
  already indexed in the base tables (`auditlog_log.model_id`, `auditlog_log.http_*_id`,
  `auditlog_log_line.log_id`, `auditlog_log_line.field_id`). For header-level browsing (by
  resource, user, method) query `auditlog.log` directly; use the view when you need one row per
  *field change* together with its resource context.
* The model is read-only by construction: writes on a `_auto = False` model are not supported, so
  corrections must target `auditlog.log.line` (and are themselves audited if a rule covers it).

---

## 7. Drilling back to the audited records

`AuditlogLog.show_res_ids()` builds an `ir.actions.act_window` on `self.model_id.model` whose domain
is `[("id", "in", safe_eval(self.res_ids))]`, titled *"Exported Records"*. It is the UI counterpart
of the `export_data` log rows (the only rows where `res_ids` is populated).

```mermaid
sequenceDiagram
    participant U as User
    participant L as auditlog.log (export_data row)
    participant A as ir.actions.act_window
    participant T as target model
    U->>L: click "Exported records"
    L->>L: safe_eval(self.res_ids)
    L->>A: open list/form on model_id.model, domain id in [...]
    A->>T: read the exported records
```

Caveats: the action assumes `model_id` is still set and `res_ids` holds a valid Python literal
(the rule engine writes `str(res_ids)`); on rows where `res_ids` is empty the domain is malformed.

---

## 8. Lifecycle: how log data is removed

`auditlog.log` and `auditlog.log.line` rows are removed only by the retention job, never by user
deletes in normal operation (see [HTTP context](auditlog_addon_http_context.md) for
`auditlog.autovacuum.autovacuum(days, chunk_size)` and its cron declared in
`extra-addons/auditlog/data/ir_cron.xml`):

```mermaid
sequenceDiagram
    participant C as ir.cron
    participant V as auditlog.autovacuum
    participant L as auditlog.log
    participant LL as auditlog.log.line
    participant HR as auditlog.http.request/session
    C->>V: autovacuum(days, chunk_size)
    V->>L: search(create_date <= deadline, limit chunk, order asc), unlink()
    L->>LL: cascade delete line_ids
    V->>HR: same batched search/unlink
```

Chunked deletion (`chunk_size`) keeps transactions short on large tables. Note the deletion order:
HTTP requests/sessions go last, after the logs that reference them.

---

## 9. Integration map

```mermaid
flowchart TD
    Rule["auditlog.rule\n(rule engine)"] -->|create_logs| Log["auditlog.log"]
    Log --> Line["auditlog.log.line"]
    Line --> View["auditlog.log.line.view"]
    Http["auditlog.http.request / session"] --> Log
    Cron["auditlog.autovacuum + data/ir_cron.xml"] --> Log
    Cron --> Http
    PosAdmin["la_recaida_pos_admin / la_recaida_inventory\nauditlog.rule helpers"] --> Rule
    Log --> UI["views/auditlog_log_views.xml\nviews/auditlog_log_line_views.xml"]
    View --> UI
```

Related pages:

* [auditlog rule engine](auditlog_addon_rule_engine.md) — patching of ORM methods, `log_type`,
  field exclusion, blacklist, and the `_create_log_line_on_*` helpers that produce the values stored
  here.
* [auditlog HTTP context](auditlog_addon_http_context.md) — `auditlog.http.session` /
  `auditlog.http.request`, `current_http_*()`, and the retention wizard.
* [auditlog addon](../auditlog_addon.md) — module packaging, manifest, security, migration
  (`migrations/19.0.1.0.0/post-migration.py` rewrites rule state `subscribed` → `confirmed`).
* [POS admin backend models](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_backend_models.md)
  and
  [inventory audit configuration](../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/addon_bootstrap_and_audit_configuration.md)
  — idempotent helpers (`lr_ensure_pos_audit_rules`, `lr_ensure_inventory_audit_rules`) that create
  confirmed rules, which in turn produce the rows described here.
* [La Recaída audit catalog and events](../la_recaida_audit_addon/audit_catalog_and_events.md) —
  a *different*, complementary store: `lr.audit.event` is a business-level, immutable, hash-chained
  trail with retention dates, whereas `auditlog.log*` is the generic ORM-level change log described
  on this page.

---

## 10. Extending or troubleshooting the storage layer

| Goal | Where to change | Notes |
| --- | --- | --- |
| Log an extra column on the header | extend `auditlog.log` and pass it via `additional_log_values` in `create_logs` | `log_type` is already passed this way. |
| Log a custom representation of a field's value | override the matching `_prepare_log_line_vals_on_create/write/read` in the rule engine | values must stay JSON/py-literal friendly (`Text` columns). |
| Skip noisy fields | rule's `fields_to_exclude_ids` | the addon's internal blacklist is applied on top. |
| Add a reportable column to the flat view | extend `AuditlogLogLineView` and override `_select_query()` / `_from_query()` | keep the column order consistent with the declared fields. |
| Change retention | `auditlog.autovacuum` cron arguments (`days`, `chunk_size`) | batching protects long transactions. |

Common failure modes:

* `UserError: No model defined to create log.` / `The field 'model_id' cannot be empty.` — a log is
  being created or rewritten without its model; typically a hand-written import or a custom caller of
  `auditlog.log.create` bypassing the rule engine.
* `UserError: No field defined to create line.` — a log line without `field_id`; related or dummy
  fields (e.g. `in_group_X` on `res.users`) have no `ir.model.fields` entry and are skipped by the
  rule engine for exactly this reason.
* Missing `field_id` on old lines after an `ir.model.fields` cleanup — expected (`set null`); rely on
  `field_name` / `field_description` snapshots.
* Duplicate line volume in **full** mode comes from stored computed fields being re-logged after a
  write; switch the rule to **fast** logging if only explicit `vals` matter.
