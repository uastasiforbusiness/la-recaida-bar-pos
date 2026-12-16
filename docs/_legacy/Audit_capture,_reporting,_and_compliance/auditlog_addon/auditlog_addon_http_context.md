# Audit Log Addon — HTTP Context (`auditlog_addon_http_context`)

## 1. Introduction

This page documents the **HTTP context slice** of the vendored OCA `auditlog` addon
(`extra-addons/auditlog`, module *Audit Log*, version `20.0.2.0.2`). Its single
responsibility is to answer two questions for every audited ORM operation:

1. *Which HTTP user session produced this change?* → `auditlog.http.session`
2. *Which HTTP request (path, root URL, ORM context) produced this change?* → `auditlog.http.request`

Those two records are then attached as foreign keys to every `auditlog.log` row by the
rule engine (`AuditlogRule.create_logs`), turning an otherwise anonymous "user X changed
field Y" trail into a **web-traceable** audit trail (session → request → log → field diff).
The same two tables are also the retention boundary: `auditlog.autovacuum` purges them
together with the CRUD logs.

The slice contains no business logic of its own beyond *capture*, *deduplication within a
request*, and *housekeeping*.

> Related pages: parent [auditlog addon](../auditlog_addon.md) ·
> [log storage](auditlog_addon_log_storage.md) ·
> [rule engine](auditlog_addon_rule_engine.md) ·
> [Audit capture, reporting and compliance](../../Audit_capture,_reporting,_and_compliance.md)

---

## 2. Scope and component inventory

| File | Component | Role in this slice |
| --- | --- | --- |
| `extra-addons/auditlog/__init__.py` | `__file__` | Package entry point: imports `models` then `wizards`, so both the models and the autovacuum wizard are registered on module load. |
| `extra-addons/auditlog/__manifest__.py` | `__file__` | Module descriptor: `depends: ["base"]`, `application: True`, and `data` list that loads security groups, access CSV, the cron (`data/ir_cron.xml`) and the HTTP request/session views. |
| `extra-addons/auditlog/models/__init__.py` | `__file__` | Registers the model modules in load order (`auditlog_http_request`, `auditlog_http_session`, then log/log-line/log-line-view/rule) and re-imports `AuditlogAutovacuum` so `auditlog.autovacuum` exists before the cron record is loaded. |
| `extra-addons/auditlog/models/auditlog_http_session.py` | `AuditlogHTTPSession` (`auditlog.http.session`) | Deduplicated log of HTTP user sessions; `current_http_session()`. |
| `extra-addons/auditlog/models/auditlog_http_request.py` | `AuditlogHTTPRequest` (`auditlog.http.request`) | Deduplicated log of HTTP requests; `current_http_request()`. |
| `extra-addons/auditlog/wizards/autovacuum.py` | `AuditlogAutovacuum` (`auditlog.autovacuum`) | Transient wizard exposing `autovacuum(days, chunk_size)` used by the cron to purge logs **and** HTTP context rows. |
| `extra-addons/auditlog/wizards/__init__.py` | `__file__` | Imports the autovacuum wizard. |
| `extra-addons/auditlog/migrations/19.0.1.0.0/post-migration.py` | `migrate` | Module-level migration (`auditlog_rule.state` `subscribed` → `confirmed`). It does not touch the HTTP tables but ships in the same package; see [rule engine](auditlog_addon_rule_engine.md). |
| `extra-addons/auditlog/pyproject.toml` | `pyproject.toml` | OCA build metadata (`whool` backend); no runtime effect. See [repository tooling and config](../../Engineering,_deployment,_recovery,_and_data_lifecycle/repository_tooling_and_config.md). |

Supporting data files loaded by the manifest that make this slice usable:

| File | Contribution |
| --- | --- |
| `extra-addons/auditlog/views/auditlog_http_session_views.xml` | Form/list/search views + `action_auditlog_http_session_tree` + menu entry (sequence 40). |
| `extra-addons/auditlog/views/auditlog_http_request_views.xml` | Form/list/search views (with group-by root URL, path, date, user, session) + `action_auditlog_http_request_tree` + menu entry (sequence 50). |
| `extra-addons/auditlog/views/menu.xml` | Root `Audit` menu under `base.menu_custom`, restricted to `base.group_system`. |
| `extra-addons/auditlog/security/res_groups.xml` | `auditlog.group_auditlog_user` / `group_auditlog_manager`; `base.group_system` implies the manager group. |
| `extra-addons/auditlog/security/ir.access.csv` | Read-only access on `auditlog.http.session` / `auditlog.http.request` for *Auditlog User*; full CRUD for *Auditlog Manager*. |
| `extra-addons/auditlog/data/ir_cron.xml` | `ir_cron_auditlog_autovacuum`: daily cron, **inactive by default**, code `model.autovacuum(180)`. |

---

## 3. Architecture

```mermaid
flowchart TB
    subgraph pkg["auditlog addon package"]
        init["__init__.py"]
        mf["__manifest__.py<br/>Audit Log 20.0.2.0.2"]
        minit["models/__init__.py"]
    end

    subgraph ctx["HTTP context slice"]
        sess["auditlog.http.session<br/>AuditlogHTTPSession<br/>current_http_session()"]
        req["auditlog.http.request<br/>AuditlogHTTPRequest<br/>current_http_request()"]
        vac["auditlog.autovacuum<br/>AuditlogAutovacuum<br/>autovacuum(days, chunk_size)"]
    end

    subgraph sibling["sibling slices"]
        rule["auditlog.rule<br/>AuditlogRule.create_logs()"]
        log["auditlog.log<br/>AuditlogLog"]
        line["auditlog.log.line / .view"]
    end

    init --> minit
    minit --> sess
    minit --> req
    init --> vac
    mf -->|"loads views, security and ir_cron.xml"| ctx

    rule -->|"current_http_request()"| req
    rule -->|"current_http_session()"| sess
    req -->|"current_http_session()"| sess
    rule --> log
    log --> line
    log -->|"http_request_id"| req
    log -->|"http_session_id"| sess
    vac -->|"unlink old rows"| log
    vac -->|"unlink old rows"| req
    vac -->|"unlink old rows"| sess
```

### 3.1 Dependency direction

* `auditlog.http.request` depends on `auditlog.http.session` (it stores the session FK and
  asks the session model for the current session while creating itself).
* `auditlog.http.session` depends on nothing but `res.users`.
* `auditlog.rule` depends on both (it is the only caller during normal traffic).
* `auditlog.autovacuum` depends on all three data models (log, request, session).
* Only `base` is a module dependency — `__manifest__.py` declares `"depends": ["base"]`,
  so the HTTP context tables work on any database, with or without POS.

### 3.2 Entity relationship

```mermaid
erDiagram
    RES_USERS ||--o{ AUDITLOG_HTTP_SESSION : "user_id"
    RES_USERS ||--o{ AUDITLOG_HTTP_REQUEST : "user_id"
    AUDITLOG_HTTP_SESSION ||--o{ AUDITLOG_HTTP_REQUEST : "http_request_ids"
    AUDITLOG_HTTP_SESSION ||--o{ AUDITLOG_LOG : "http_session_id"
    AUDITLOG_HTTP_REQUEST ||--o{ AUDITLOG_LOG : "log_ids"

    AUDITLOG_HTTP_SESSION {
        char name "session sid, indexed"
        char display_name "compute, stored"
        many2one user_id "indexed"
    }
    AUDITLOG_HTTP_REQUEST {
        char name "request path"
        char root_url "url_root"
        char user_context "ORM context as text"
        many2one http_session_id "indexed"
    }
    AUDITLOG_LOG {
        many2one http_request_id "indexed"
        many2one http_session_id "indexed"
    }
```

---

## 4. The `auditlog.http.session` model

`AuditlogHTTPSession` (`extra-addons/auditlog/models/auditlog_http_session.py`)
records **one row per (session id, user) pair**, not one row per HTTP request.

| Field | Type | Notes |
| --- | --- | --- |
| `display_name` | `Char`, computed **stored** | `"<user name or ?> (<local create_date>)"`. Depends on `create_date`, `user_id`; the date is converted to the record's timezone via `fields.Datetime.context_timestamp`. |
| `name` | `Char` ("Session ID"), **`index=True`** | The raw Odoo session identifier (`request.session.sid`). Indexed because it is the lookup key of `current_http_session()`. |
| `user_id` | `Many2one(res.users)`, **`index=True`** | `request.env.uid` at capture time. Part of the deduplication key. |
| `http_request_ids` | `One2many(auditlog.http.request, http_session_id)` | Reverse side; shown in the form view. |

Model options: `_order = "create_date DESC"`, `_description = "Auditlog - HTTP User session log"`.

### 4.1 `current_http_session()` — algorithm

```mermaid
flowchart TD
    A["caller: create_logs() or current_http_request()"] --> B["current_http_session()"]
    B --> C{"odoo.http.request available?"}
    C -->|"no: cron, pure ORM, tests"| Z["return False"]
    C -->|"yes"| D{"request.session truthy?"}
    D -->|"no"| Z
    D -->|"yes"| E["search(name = sid, user_id = uid, limit = 1)"]
    E --> F{"existing row?"}
    F -->|"yes"| G["return existing id"]
    F -->|"no"| H["create(name = sid, user_id = uid)"]
    H --> I["return new id"]
```

Design notes:

* **Idempotent during a request cycle.** The comment states the method "can be called
  several times during the HTTP query/response cycle, it will only log the user session
  on the first call" — the guarantee is implemented by the `search → create` pair, not by
  an in-memory cache. The consequence is one `SELECT` per logged operation.
* **Deduplication key includes the user.** The same physical session id used by two
  different users (login switch inside the same browser session) yields two rows, which is
  intentional: the row is the *session-within-a-user*.
* **Graceful degradation.** Outside an HTTP context (cron jobs, `odoo shell`, unit tests,
  RPC performed in a worker without a `request`) the method returns `False` and the
  resulting `auditlog.log.http_session_id` stays `NULL`. `False` is a valid `Many2one`
  value here — there is no error path.
* `request.env.uid` (not `self.env.uid`) is used, so the recorded user is the *HTTP*
  request user even when the logging chain runs in `sudo()` (which it does: the rule
  engine calls `rule_model.sudo().create_logs(...)`).

---

## 5. The `auditlog.http.request` model

`AuditlogHTTPRequest` (`extra-addons/auditlog/models/auditlog_http_request.py`)
records **one row per real HTTP request**, cached on the Werkzeug request object.

| Field | Type | Notes |
| --- | --- | --- |
| `display_name` | `Char`, computed **stored** | `"<path or ?> (<local create_date>)"`; `create_date` parsed with `fields.Datetime.from_string` and localized with `context_timestamp`. |
| `name` | `Char` ("Path") | `request.httprequest.path` (e.g. `/web/dataset/call_kw`, `/pos/sync`). |
| `root_url` | `Char` | `request.httprequest.url_root` (scheme + host + mount point), useful to separate instances/reverse proxies. |
| `user_id` | `Many2one(res.users)` | `request.env.uid`. |
| `http_session_id` | `Many2one(auditlog.http.session)`, **`index=True`** | Filled with `current_http_session()`. |
| `user_context` | `Char` ("Context") | `request.env.context` assigned verbatim; the ORM coerces the dict to text, which is why search/group-by on it is not part of the views. |
| `log_ids` | `One2many(auditlog.log, http_request_id)` | All logs produced while handling this request. |

Model options: `_order = "create_date DESC"`, `_description = "Auditlog - HTTP request log"`.

### 5.1 `current_http_request()` — algorithm

```mermaid
flowchart TD
    A["AuditlogRule.create_logs()"] --> B["current_http_request()"]
    B --> C{"odoo.http.request available?"}
    C -->|"no"| Z["return False"]
    C -->|"yes"| D{"request.httprequest present?"}
    D -->|"no"| Z
    D -->|"yes"| E{"attribute auditlog_http_request_id set on request.httprequest?"}
    E -->|"yes"| F["SELECT id FROM auditlog_http_request WHERE id = cached"]
    F --> G{"row exists?"}
    G -->|"yes"| H["return cached id"]
    G -->|"no: rolled back by concurrency error"| I["create auditlog.http.request"]
    E -->|"no"| I
    I --> J["vals: name, root_url, user_id, http_session_id = current_http_session(), user_context"]
    J --> K["store new id on request.httprequest.auditlog_http_request_id"]
    K --> H
```

Design notes and pitfalls:

* **Per-request cache.** The generated id is stashed as a Python attribute
  (`request.httprequest.auditlog_http_request_id`) on the live Werkzeug request object.
  This attribute is *not* a DB column — it lives for the duration of one HTTP
  request/response cycle only, so no migration/field change is needed and no extra table.
* **Existence re-check with raw SQL.** The attribute can become stale: if the surrounding
  transaction hits a concurrency error (`serialization failure`), the earlier `INSERT` is
  rolled back while the Python attribute survives. The guard re-reads the row with
  `self.env.cr.execute("SELECT id FROM %s WHERE id = %s", (AsIs(self._table), cached))`
  and creates a fresh row when the `fetchone()` returns nothing. `psycopg2.extensions.AsIs`
  is used for the **table name** (identifier, cannot be bound) while the id stays a bound
  parameter.
* **Session ordering.** The request row is created with `http_session_id` already resolved,
  so a request can never be orphaned from its session when both exist.
* **No request → `False`.** Same graceful degradation contract as the session model.
* **Context snapshot.** `user_context` captures the ORM context in force during the
  request, which makes things like `allowed_company_ids`, `lang`, `tz` or the POS
  `uid`/`active_id` reconstructable after the fact.

### 5.2 Capture sequence (end to end)

```mermaid
sequenceDiagram
    participant C as HTTP client (POS tablet / web)
    participant W as Odoo HTTP worker
    participant R as auditlog.rule patched create/write/unlink
    participant S as auditlog.http.session
    participant Q as auditlog.http.request
    participant L as auditlog.log

    C->>W: POST /web/dataset/call_kw (or /pos/sync)
    W->>R: write(vals) on an audited model (rule state = confirmed)
    R->>R: snapshot old and new values, diff fields
    R->>Q: current_http_request()
    Q->>S: current_http_session()
    S->>S: search(name = sid, user_id = uid) then create if missing
    S-->>Q: session id (False outside HTTP)
    Q->>Q: create request row unless cached attribute is set
    Q-->>R: request id (False outside HTTP)
    R->>S: current_http_session() again (returns existing row)
    S-->>R: session id
    R->>L: create auditlog.log with http_request_id and http_session_id
    L->>L: create auditlog.log.line per changed field
    R-->>W: origin write() result
    W-->>C: response
```

Because `http_request_id`/`http_session_id` are ordinary indexed `Many2one` columns on
`auditlog.log`, the HTTP context is available in three places at once:

* the log form/list (columns `Session`, `HTTP Request`),
* the SQL read model `auditlog.log.line.view` (its `_select_query()` selects
  `alog.http_session_id` and `alog.http_request_id`, joining `auditlog_log_line` to
  `auditlog_log`), see [log storage](auditlog_addon_log_storage.md),
* any group-by/reporting query on `auditlog.log`.

---

## 6. Retention: `auditlog.autovacuum`

`AuditlogAutovacuum` (`auditlog.autovacuum`, a `TransientModel`) owns the lifecycle end of
this slice.

```mermaid
flowchart LR
    K["ir.cron ir_cron_auditlog_autovacuum<br/>daily, active = False<br/>code: model.autovacuum(180)"] --> M["autovacuum(days, chunk_size)"]
    M --> D["deadline = now - timedelta(days)"]
    D --> L1["auditlog.log<br/>create_date <= deadline"]
    L1 --> L2["auditlog.http.request<br/>create_date <= deadline"]
    L2 --> L3["auditlog.http.session<br/>create_date <= deadline"]
    L1 --> X["records.unlink() + log info"]
    L2 --> X
    L3 --> X
```

Behaviour:

* `days` is coerced: `(days > 0) and int(days) or 0` — a non-positive value becomes `0`,
  meaning the deadline is "now" and *everything* older than now is deleted. Callers must
  pass a positive value.
* Models are purged in the fixed order **log → http.request → http.session**. That order
  is safe because the FKs are plain `Many2one` (Odoo default `ondelete='set null'`), so
  removing a session nulls out `http_request.http_session_id` instead of cascading.
* `chunk_size` is passed straight to `search(..., limit=chunk_size, order="create_date asc")`,
  giving the cron a bounded batch per model per run (oldest first). With `chunk_size=None`
  the whole backlog is deleted in one transaction.
* Returns `True` and writes an `AUTOVACUUM - N '<model>' records deleted` line per model
  to the `odoo.addons.auditlog.wizards.autovacuum` logger.
* The cron record is created **inactive** (`data/ir_cron.xml`, `noupdate="1"`), so HTTP
  context tables grow unbounded until an administrator deliberately activates the cron
  (or runs `model.autovacuum(...)` manually). Size of `auditlog_http_request` is roughly
  one row per HTTP request that triggered at least one logged ORM operation.

---

## 7. Security and UI surface

Access is group-based, defined in `security/res_groups.xml` and bound in
`security/ir.access.csv`:

| Group | `auditlog.http.session` | `auditlog.http.request` |
| --- | --- | --- |
| `auditlog.group_auditlog_user` | `r` | `r` |
| `auditlog.group_auditlog_manager` | `crud` | `crud` |
| `base.group_system` | inherits manager (via `implied_ids`) | inherits manager |

* The **Audit** menu (`views/menu.xml`) sits under `base.menu_custom` and is restricted to
  `base.group_system`, so the HTTP tables are visible only from Settings by administrators.
* *User sessions* (sequence 40) and *HTTP Requests* (sequence 50) list views expose
  `user_id`, `create_date`, `name`, and the corresponding search views provide group-by
  filters on user, session, path, root URL and date — this is the "who did what from
  where" navigation entry point.
* Note that system-level users writing audit rows bypass record rules: the creation path
  is `sudo()` (through `AuditlogRule.create_logs`), which is what allows the ORM patch to
  insert `auditlog.http.request` rows even for users who have no write access to the audit
  models.

---

## 8. How this slice fits the wider system

```mermaid
flowchart LR
    subgraph sys["uastasi-odoo20-pos deployment"]
        pos["POS / web clients"] --> odoo["odoo:20.0 container<br/>/mnt/extra-addons mounted"]
        odoo --> ctx["auditlog HTTP context<br/>(this page)"]
        odoo --> rule["auditlog rule engine"]
        rule --> ctx
    end
    posadmin["la_recaida_pos_admin<br/>auditlog rules for POS models"] --> rule
    inv["la_recaida_inventory<br/>auditlog rules for inventory models"] --> rule
    ctx --> storage["auditlog.log / log.line.view"]
```

* **Module dependency chain.** `la_recaida_pos_admin` declares `"auditlog"` in its
  `depends` (`extra-addons/la_recaida_pos_admin/__manifest__.py`), so the auditlog tables —
  including the two HTTP context tables — are guaranteed present wherever the POS admin
  console is installed. `la_recaida_inventory` inherits the same rules through
  `auditlog.rule` (see
  [pos admin backend models](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_backend_models.md)
  and
  [inventory bootstrap and audit configuration](../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/addon_bootstrap_and_audit_configuration.md)).
* **Rule provisioning.** Both addons ship a `<function>` call
  (`lr_ensure_pos_audit_rules` / `lr_ensure_inventory_audit_rules`) rather than raw
  `<record>` data, because `auditlog.rule` has a unique constraint per model
  (`_model_uniq`). The same logic can be triggered from the CLI via
  `scripts/fix_auditlog_rules.py` (see
  [POS session recovery / audit scripts](../../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_pos_session_recovery.md)).
  Those rules are what actually cause `current_http_request()` / `current_http_session()`
  to be invoked for POS traffic.
* **Runtime placement.** The addon is plain Python inside `extra-addons/`, mounted into
  the Odoo container at `/mnt/extra-addons` (`docker-compose.yml`, services `odoo` and
  `odoo-dev`). No configuration key, env var or external service is needed for HTTP
  context capture; it is entirely driven by the Odoo HTTP stack. See
  [container deployment and bootstrap](../../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md).
* **Multi-worker behaviour.** In a multi-worker deployment, the in-memory request attribute
  cache is per worker process and per request — no cross-worker state is shared, and
  deduplication relies on the indexed `name`/`user_id` lookup in the database, which is
  consistent across workers. Two workers handling the same session concurrently may both
  try to create the session row; the resulting duplicate session rows are harmless
  (the next lookup with `limit=1` simply returns one of them).
* **Registry reloads.** Activating a rule triggers `_update_registry()`
  (`registry_invalidated = True`) in the rule engine, which resets workers; the HTTP
  context tables themselves hold no cached state in the registry, so nothing extra has to
  be invalidated here. See [rule engine](auditlog_addon_rule_engine.md).

---

## 9. Versioning, migrations and upgrade notes

* Current module version: `20.0.2.0.2` (`__manifest__.py`).
* The only migration shipped in the package is
  `migrations/19.0.1.0.0/post-migration.py` (rule state `subscribed` → `confirmed`). It has
  no effect on `auditlog_http_request` / `auditlog_http_session`; the HTTP tables are
  created by the standard ORM and have no data migration history.
* Because `display_name` is a **stored** computed field on both HTTP models, it is
  recomputed and stored on write; a large historical table after an upgrade may need
  `odoo -u auditlog` to have consistent display names for pre-existing rows.
* `data/ir_cron.xml` is under `noupdate="1"`, so an upgrade will **not** re-enable a cron
  that an administrator turned on — and will not fix a renamed `code` if you customized it.

---

## 10. Extension and override points

| Need | Where to hook |
| --- | --- |
| Record extra request attributes (e.g. POS config, tablet id) | Override `AuditlogHTTPRequest.current_http_request()` with `super()` and extend the created `vals`; or add fields and write to the returned record. |
| Change what counts as "same session" | Override `AuditlogHTTPSession.current_http_session()` (e.g. ignore `user_id`, or key on a device cookie). |
| Disable HTTP capture entirely | Override `current_http_request()` / `current_http_session()` to `return False` — the log rows simply keep `NULL` FKs and everything else keeps working. |
| Custom retention policy | Call `env["auditlog.autovacuum"].autovacuum(days, chunk_size)` from your own cron, or override `autovacuum()` to skip `auditlog.http.request` for forensic retention. |
| Add context columns to reports | Read `auditlog.log.line.view` (already exposes `http_session_id`, `http_request_id`) via SQL view inheritance. |

---

## 11. Known limitations and operational caveats

1. **`user_context` is opaque text.** It is a stringified dict; it cannot be filtered in
   SQL without casting. Use `user_id`, `name` (path) and `root_url` for filtering instead.
2. **One `SELECT` per call.** `current_http_session()` re-queries for every `create_logs()`
   call. On writes producing many log rows this adds one indexed lookup per ORM operation
   (the log rows themselves are then created in batch per res_id).
3. **Rows are only created for audited operations.** With **no confirmed rule**, no HTTP
   request/session rows appear at all — the tables are a by-product of the rule engine, not
   a generic web access log.
4. **Session rows survive the browser session.** Deleting a browser session does not
   remove the `auditlog.http.session` row; only autovacuum does.
5. **Self-inflicted logging is avoided** by the `auditlog_disabled_read` context propagated
   by the rule engine, so browsing the HTTP request/session lists does not recursively
   create new HTTP context rows (read logging is skipped inside auditlog's own processing).
6. **`days <= 0` deletes everything** in `autovacuum()` — never expose `days=0` to a user
   in a scheduled job by accident.
7. **Blank `display_name` fallback.** If `create_date` is unavailable, both compute methods
   fall back to `fields.Datetime.now()`; a record touched before flush may briefly show
   "now" until the stored value is recomputed.

---

## 12. Quick reference

| Symbol | Location | Contract |
| --- | --- | --- |
| `AuditlogHTTPSession.current_http_session()` | `models/auditlog_http_session.py` | `@api.model`; returns the id of the `auditlog.http.session` row for `(request.session.sid, request.env.uid)`, creating it on first use in the request cycle; `False` when no HTTP request/session is available. |
| `AuditlogHTTPRequest.current_http_request()` | `models/auditlog_http_request.py` | `@api.model`; returns the id of the `auditlog.http.request` row for the current request, cached on `request.httprequest.auditlog_http_request_id`; re-validates the row via raw SQL before trusting the cache; `False` when no HTTP request is available. |
| `AuditlogAutovacuum.autovacuum(days, chunk_size=None)` | `wizards/autovacuum.py` | `@api.model`; deletes `auditlog.log`, `auditlog.http.request`, `auditlog.http.session` rows with `create_date <= now - days`, `chunk_size` per model, oldest first; returns `True`. |
| `migrate(cr, version)` | `migrations/19.0.1.0.0/post-migration.py` | Renames `auditlog_rule.state` `'subscribed'` → `'confirmed'`. |

## 13. References

* [Audit Log addon overview](../auditlog_addon.md)
* [Audit Log — log storage (`auditlog.log`, `auditlog.log.line`, SQL view)](auditlog_addon_log_storage.md)
* [Audit Log — rule engine (`auditlog.rule` ORM patching)](auditlog_addon_rule_engine.md)
* [Audit capture, reporting and compliance](../../Audit_capture,_reporting,_and_compliance.md)
* [La Recaída audit addon](../la_recaida_audit_addon.md) — the business-level audit layer that runs on top of the same database
* [POS admin backend models](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_backend_models.md)
* [Inventory addon bootstrap and audit configuration](../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/addon_bootstrap_and_audit_configuration.md)
* [Container deployment and bootstrap](../../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md)
* [Repository tooling and config](../../Engineering,_deployment,_recovery,_and_data_lifecycle/repository_tooling_and_config.md)
