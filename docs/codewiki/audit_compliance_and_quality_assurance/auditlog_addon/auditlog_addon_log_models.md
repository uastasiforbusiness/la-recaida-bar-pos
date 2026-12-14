# Auditlog Addon – Log Models

## Introduction

The **log models** of the `auditlog` addon are the storage layer of the audit trail: they
persist *what changed, on which record, by whom, and in which HTTP context*.

Three models make up this module:

| Model | Type | Role |
|-------|------|------|
| `auditlog.log` (`AuditlogLog`) | persistent | One row per audited operation (create / read / write / unlink / export) on a resource. Head of the log. |
| `auditlog.log.line` (`AuditlogLogLine`) | persistent | One row per **field** touched by that operation, holding old and new values plus a human-readable (text) rendering. |
| `auditlog.log.line.view` (`AuditlogLogLineView`) | SQL view (`_auto = False`) | Flattened, read-only join of log lines with their parent log, used by the "Log Lines" list/search UI. |

They are written to **only** by the rule engine
([Rule Engine](auditlog_addon_rule_engine.md)) and are read back through the Odoo UI,
the "View logs" shortcut created on each audited model, and the `auditlog_log` /
`auditlog_log_line_view` menus shipped by `extra-addons/auditlog/__manifest__.py`.

Related pages: [Auditlog Addon](../auditlog_addon.md) ·
[Rule Engine](auditlog_addon_rule_engine.md) ·
[HTTP Tracking](auditlog_addon_http_tracking.md) ·
[La Recaída Audit Addon](../la_recaida_audit_addon.md)

---

## Architecture and Component Relationships

```mermaid
flowchart TD
    subgraph RuleLayer["Rule engine (write path)"]
        RULE["auditlog.rule (AuditlogRule)"]
        CL["create_logs()"]
        DIFF["DictDiffer"]
        RULE --> CL
        CL --> DIFF
    end

    subgraph LogModels["Log models (this module)"]
        LOG["auditlog.log (AuditlogLog)"]
        LINE["auditlog.log.line (AuditlogLogLine)"]
        VIEW["auditlog.log.line.view (AuditlogLogLineView)"]
        LINE -->|"log_id (ondelete cascade)"| LOG
        VIEW -.->|"SQL JOIN on log_id"| LINE
        VIEW -.->|"SQL JOIN"| LOG
    end

    subgraph ContextLayer["HTTP context (read-only references)"]
        HS["auditlog.http.session"]
        HR["auditlog.http.request"]
    end

    subgraph Base["Odoo base data"]
        IM["ir.model"]
        IMF["ir.model.fields"]
        RU["res.users"]
    end

    CL -->|"one-to-many create"| LOG
    CL -->|"Command.create lines"| LINE
    LOG --> HS
    LOG --> HR
    LOG --> IM
    LOG --> RU
    LINE --> IMF
    VIEW -->|"list / search views"| UI["Audit Log menu: Log Lines"]
    LOG -->|"form / list views + 'View logs' action"| UI2["Audit Log menu: Logs"]
```

### Dependency summary

- **Inbound (who writes these tables):** `auditlog.rule.create_logs()` and its
  `_create_log_line_on_*` / `_prepare_log_line_vals_on_*` helpers. See
  [Rule Engine](auditlog_addon_rule_engine.md).
- **Outbound (what the log models reference):**
  - `auditlog.http.session` / `auditlog.http.request` — provisioned by
    `current_http_session()` / `current_http_request()`; see
    [HTTP Tracking](auditlog_addon_http_tracking.md).
  - `ir.model`, `ir.model.fields`, `res.users` — standard Odoo base data.
- **Retention:** `auditlog.autovacuum` (`extra-addons/auditlog/wizards/autovacuum.py`)
  deletes `auditlog.log` rows older than a configurable number of days (cron defined in
  `extra-addons/auditlog/data/ir_cron.xml`). Because `log_id` is declared with
  `ondelete="cascade"`, lines disappear together with their parent log.
- **Downstream consumers:** the business-level audit addon `la_recaida_audit` builds its
  own `lr.audit.*` documents on top of operational events; see
  [La Recaída Audit Addon](../la_recaida_audit_addon.md).

---

## Data Model

```mermaid
erDiagram
    AUDITLOG_LOG ||--o{ AUDITLOG_LOG_LINE : "line_ids / log_id"
    AUDITLOG_HTTP_SESSION ||--o{ AUDITLOG_LOG : "http_session_id"
    AUDITLOG_HTTP_SESSION ||--o{ AUDITLOG_HTTP_REQUEST : "http_request_ids"
    AUDITLOG_HTTP_REQUEST ||--o{ AUDITLOG_LOG : "http_request_id"
    IR_MODEL ||--o{ AUDITLOG_LOG : "model_id"
    IR_MODEL_FIELDS ||--o{ AUDITLOG_LOG_LINE : "field_id"
    RES_USERS ||--o{ AUDITLOG_LOG : "user_id"

    AUDITLOG_LOG {
        char name "resource display name (size 64)"
        int model_id "ir.model, indexed"
        char model_name "denormalised"
        char model_model "denormalised technical name"
        int res_id "target record id"
        char res_ids "exported ids (literal list)"
        int user_id "res.users"
        char method "create/read/write/unlink/export_data"
        int http_session_id "indexed"
        int http_request_id "indexed"
        selection log_type "full or fast"
    }

    AUDITLOG_LOG_LINE {
        int log_id "cascade delete, indexed"
        int field_id "ir.model.fields, indexed"
        text old_value
        text new_value
        text old_value_text "human readable"
        text new_value_text "human readable"
        char field_name "denormalised"
        char field_description "denormalised"
    }
```

### `auditlog.log` — `AuditlogLog`

File: `extra-addons/auditlog/models/auditlog_log.py`

| Field | Type | Notes |
|-------|------|-------|
| `name` | Char, `size=64` | Display name of the audited resource (`record.display_name`), or the model name for `export_data` logs. This is the default `_rec_name`. |
| `model_id` | Many2one `ir.model`, `index=True`, `ondelete="set null"` | Audited model. `set null` keeps historical logs even if the model disappears. |
| `model_name` / `model_model` | Char, `readonly=True` | Denormalised copy of the `ir.model` name / technical name, so history survives deletion of the `ir.model` row. |
| `res_id` | Integer | ID of the audited record (empty for `export_data`). |
| `res_ids` | Char | Stringified list of exported record IDs (only filled for `export_data`). |
| `user_id` | Many2one `res.users` | User who performed the operation. |
| `method` | Char, `size=64` | Operation name: `create`, `read`, `write`, `unlink`, `export_data`. |
| `line_ids` | One2many `auditlog.log.line` (`log_id`) | Field-level detail, string "Fields updated". |
| `http_session_id` | Many2one `auditlog.http.session`, `index=True` | HTTP session context (empty for non-HTTP work such as crons). |
| `http_request_id` | Many2one `auditlog.http.request`, `index=True` | HTTP request context. |
| `log_type` | Selection `full` / `fast` | Echo of the rule's `log_type`, allowing `fast` logs to be filtered out when reconstructing full history. |

`_order = "create_date desc"` — the log list is newest-first.

**Create / write enrichment (invariants).** `create()` and `write()` always resolve the
`ir.model` behind `model_id` and overwrite `model_name` and `model_model`, so the
denormalised columns can never drift from the model selection. A missing/empty `model_id`
raises `UserError` ("No model defined to create log." / "The field 'model_id' cannot be
empty."), which makes the log table safe against incomplete programmatic inserts.

**`show_res_ids()`.** Opens an `ir.actions.act_window` on `self.model_id.model` with the
domain `[("id", "in", safe_eval(self.res_ids))]`, named "Exported Records". This is the
stat button shown on the log form when `res_ids` is set (see
`extra-addons/auditlog/views/auditlog_log_views.xml`). `safe_eval` is used because
`res_ids` is stored as a Python literal string; the value is only ever produced by
`create_logs()` from a list of integers.

### `auditlog.log.line` — `AuditlogLogLine`

File: `extra-addons/auditlog/models/auditlog_log_line.py`

| Field | Type | Notes |
|-------|------|-------|
| `field_id` | Many2one `ir.model.fields`, `index=True`, `ondelete="set null"` | Field that was touched. |
| `log_id` | Many2one `auditlog.log`, `index=True`, `ondelete="cascade"` | Parent log; deleting a log deletes its lines. |
| `old_value` | Text | Raw old value (as stored/read from the ORM). |
| `new_value` | Text | Raw new value. |
| `old_value_text` / `new_value_text` | Text | Human-readable rendering; for `*2many` fields in `full` mode this is a list of `(id, display_name)` tuples, with deleted targets rendered as `(id, "DELETED")`. |
| `field_name` | Char, `readonly=True` | Denormalised technical field name. |
| `field_description` | Char, `readonly=True` | Denormalised field label shown in the UI. |

**Create / write enrichment.** Same pattern as the log head: `create()` and `write()`
resolve `field_id` into `ir.model.fields` and stamp `field_name` /
`field_description`. An empty `field_id` raises `UserError` ("No field defined to create
line." / "The field 'field_id' cannot be empty.").

Lines carry no `_order`, so they are displayed in insertion (id) order — which matches the
field order produced by `AuditlogRule.get_auditlog_fields()`.

### `auditlog.log.line.view` — `AuditlogLogLineView`

File: `extra-addons/auditlog/models/auditlog_log_line_view.py`

A **read-only SQL view** (`_auto = False`, `_log_access = True`) that inherits
`auditlog.log.line`, so all line fields are available, and adds the parent-log columns
needed to answer questions such as *"which user changed this field, from which page, on
which record?"*.

```mermaid
flowchart LR
    A["auditlog_log_line alogl"] -->|"id = log_id"| B["auditlog_log alog"]
    A --> SEL["_select_query(): 23 columns"]
    B --> SEL
    SEL --> SQL["_table_sql: SQL('(SELECT ... FROM ... )')"]
    SQL --> V["auditlog.log.line.view"]
    V --> LIST["list view (create='0')"]
    V --> SEARCH["search view + group-by filters"]
```

Selection columns returned by the view:

- **From the line:** `id`, `create_date`, `create_uid`, `write_uid`, `write_date`,
  `field_id`, `log_id`, `old_value`, `new_value`, `old_value_text`, `new_value_text`,
  `field_name`, `field_description`.
- **From the parent log:** `name`, `model_id`, `model_name`, `model_model`, `res_id`,
  `user_id`, `method`, `http_session_id`, `http_request_id`, `log_type`.

`_log_access = True` is required because the ORM audit columns are explicitly selected and
the list view displays `create_date`.

The view declares `log_type` with
`selection=lambda r: r.env["auditlog.rule"]._fields["log_type"].selection`, keeping the
selection labels in sync with the rule's definition instead of duplicating them.

Extension points: `_select_query()` and `_from_query()` are plain methods that a
downstream addon can override to add columns; the `_table_sql` property composes them into
the `SQL` object used by Odoo to build the database view.

Because it is a database view, it is **read-only by construction** — no ORM `create`,
`write` or `unlink` is meaningful on it.

---

## Data Flow: How a Log and Its Lines Are Born

```mermaid
sequenceDiagram
    participant ORM as Patched ORM method
    participant Rule as auditlog.rule
    participant Log as auditlog.log
    participant Line as auditlog.log.line
    participant Req as auditlog.http.request
    participant Ses as auditlog.http.session
    participant IM as ir.model

    ORM->>Rule: create_logs(uid, res_model, res_ids, method, old_values, new_values, additional_log_values)
    Rule->>Req: current_http_request()
    Rule->>Ses: current_http_session()
    Rule->>Rule: DictDiffer(new, old).added()/changed()
    Rule->>Line: Command.create(prepared line vals) per field
    Line->>Line: create() resolves ir.model.fields to field_name, field_description
    Rule->>Log: create(vals with line_ids, res_id, name)
    Log->>IM: browse(model_id)
    IM-->>Log: name and model, stored as model_name and model_model
    Log-->>Rule: persisted log
```

Key points of the contract between the rule engine and these models:

1. **One log per resource ID.** `create_logs()` loops over `res_ids` and builds one
   `auditlog.log` per target record, except for `export_data`, which creates a single log
   with `res_ids` populated and no lines.
2. **Lines are only created when they carry information.** For `write`, only *changed*
   fields (from `DictDiffer.changed()`) become lines; for `create`, only *added* fields;
   for `read`, the fields that were actually read; for `unlink`, field values are logged
   only when the rule has `capture_record` enabled. If no line is produced and the method
   is not `unlink`, the log itself is skipped.
3. **`name` is a snapshot.** Before creating the log, `create_logs()` browses the target
   record and reads `display_name`. This is why the log remains readable even after the
   record is deleted (or its model removed).
4. **Excluded fields never reach the table.** Fields in `fields_to_exclude_ids` and the
   rule's blacklist list are filtered before line values are prepared.
5. **`log_type` is copied into every log**, so a `fast` log (new values only, old value
   `False`) can be identified and excluded when a full history is needed.

```mermaid
flowchart TD
    START["create_logs(...)"] --> Q1{"method == 'export_data'?"}
    Q1 -->|yes| EXP["create log with name=res_model, res_ids, no lines"]
    Q1 -->|no| LOOP["for each res_id"]
    LOOP --> Q2{"method?"}
    Q2 -->|create| LC["lines = added fields (new_value only)"]
    Q2 -->|read| LR["lines = read fields (old_value only)"]
    Q2 -->|write| LW["lines = changed fields (old + new)"]
    Q2 -->|unlink| Q3{"rule.capture_record?"}
    Q3 -->|yes| LU["lines = all field values (old_value only)"]
    Q3 -->|no| LUN["no lines"]
    LC --> Q4{"lines or method == unlink?"}
    LR --> Q4
    LW --> Q4
    LU --> Q4
    LUN --> Q4
    Q4 -->|no| SKIP["skip this res_id"]
    Q4 -->|yes| W["read display_name, create auditlog.log"]
    W --> END["done"]
```

---

## Read Path and User Interface

| Entry point | Model | Definition |
|-------------|-------|------------|
| Audit Log ▸ Logs | `auditlog.log` | form / list / search views in `extra-addons/auditlog/views/auditlog_log_views.xml`; list is `create="false"`, form shows "Fields updated" (`line_ids`) as an editable-looking but read-only list |
| Audit Log ▸ Log Lines | `auditlog.log.line.view` | list / search views in `extra-addons/auditlog/views/auditlog_log_line_views.xml`; action opens with `search_default_group_by_model_id` and `view_mode=list` |
| "View logs" button on each audited model | `auditlog.log` | `ir.actions.act_window` created by `AuditlogRule.set_to_confirmed()` with domain `[('model_id','=',<rule model>),('res_id','=',active_id)]` |

The log-line search view exposes group-by filters on user, model, field, resource ID,
date, HTTP session and HTTP request — all of which are columns provided by the view, so
grouping never needs to join back to `auditlog.log` in the UI layer.

---

## Security and Access Rights

Defined in `extra-addons/auditlog/security/ir.access.csv`:

| Model | `auditlog.group_auditlog_user` | `auditlog.group_auditlog_manager` | Other |
|-------|-------------------------------|-----------------------------------|-------|
| `auditlog.log` | read | CRUD | — |
| `auditlog.log.line` | read | CRUD | — |
| `auditlog.log.line.view` | — | — | read for `base.group_erp_manager` |

Consequences for maintainers:

- Logs are effectively **append-only** for regular audit users; only audit managers can
  edit or delete them, and bulk deletion is normally performed by the autovacuum cron.
- `auditlog.log.line.view` is restricted to `base.group_erp_manager` (Odoo's "Access
  Rights" group), so the flattened "Log Lines" menu is only visible to administrators.
- The audit trail itself is written with `sudo()` by the rule engine, which is why the
  log models do not need write access for the users who trigger the audited operations.

---

## Design Notes and Caveats

- **Denormalisation is deliberate** and enforced in `create()` / `write()` on both
  persistent models: `model_name`, `model_model`, `field_name`, `field_description` keep
  logs readable after metadata (models, fields) is removed or renamed. Never write these
  columns directly — always set the corresponding many2one.
- **`name` is limited to 64 characters** (`size=64`), so long record display names are
  truncated; rely on `res_id` + `model_id` for exact identification.
- **`res_ids` is a string, not a relation.** It is `safe_eval`-ed by `show_res_ids()`;
  changing its serialisation format requires updating that action too.
- **Deletion is cascading:** deleting `auditlog.log` records removes their lines. Any
  retention/archival strategy must operate on the log head (as `auditlog.autovacuum`
  does), not on lines.
- **The view is not materialised.** Queries on `auditlog.log.line.view` join
  `auditlog_log_line` to `auditlog_log`; large histories benefit from the indexes on
  `log_id`, `model_id`, `http_session_id` and `http_request_id`.
- **Consistency with `log_type`:** a mixture of `full` and `fast` logs can exist for the
  same model if the rule's type is changed over time; `log_type` on the log lets reports
  distinguish them.
- **Rule-driven creation path:** this module never computes diffs itself; all value
  comparison, exclusion filtering and text rendering lives in the rule engine — see
  [Rule Engine](auditlog_addon_rule_engine.md).
- **Operational helpers:** rules and therefore log production can be inspected/repaired
  from `scripts/fix_auditlog_rules.py` (see
  [POS data and session fixes](../../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_pos_data_and_session_fixes.md)),
  and POS-specific rules are seeded by
  `extra-addons/la_recaida_pos_admin/models/auditlog_rule.py` (see
  [Audit Rule Configuration](../../pos_administration_and_configuration/la_recaida_pos_admin_addon/audit_rule_configuration.md)).

---

## Related Documentation

- [Auditlog Addon](../auditlog_addon.md) — addon overview, installation and menus.
- [Rule Engine](auditlog_addon_rule_engine.md) — `auditlog.rule`, ORM patching,
  `DictDiffer`, value snapshotting, line preparation.
- [HTTP Tracking](auditlog_addon_http_tracking.md) — `auditlog.http.request` /
  `auditlog.http.session`, referenced by `http_request_id` / `http_session_id`.
- [La Recaída Audit Addon](../la_recaida_audit_addon.md) — business-level audit
  documents built for the POS operation.
