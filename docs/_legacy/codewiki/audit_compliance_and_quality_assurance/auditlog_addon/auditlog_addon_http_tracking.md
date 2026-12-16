# auditlog_addon_http_tracking

HTTP request/session provenance layer of the OCA **Audit Log** addon (`extra-addons/auditlog`, version `20.0.2.0.2`).

This sub-module documents the two models that give every audit log entry its network context —
`auditlog.http.session` and `auditlog.http.request` — plus the lazy capture helpers
(`current_http_session()`, `current_http_request()`) and the retention path in
`auditlog.autovacuum` that finally deletes them.

> Scope note: the CRUD rule engine, the `auditlog.log` / `auditlog.log.line` storage and the
> autovacuum *wizard* are documented in sibling pages. This page only covers what is specific to
> **HTTP tracking** (models, capture logic, retention, UI and access).

Related pages:

| Topic | Page |
| --- | --- |
| Addon overview, manifest, migrations, packaging | [auditlog_addon.md](../auditlog_addon.md) |
| Log / log line storage models | [auditlog_addon_log_models.md](auditlog_addon_log_models.md) |
| Rules, method patching, `create_logs()` | [auditlog_addon_rule_engine.md](auditlog_addon_rule_engine.md) |
| Downstream business audit layer (reports, reviews) | [la_recaida_audit_addon.md](../la_recaida_audit_addon.md) |
| Which models are actually audited in this deployment | [audit_rule_configuration.md](../../pos_administration_and_configuration/la_recaida_pos_admin_addon/audit_rule_configuration.md) |
| Container / deployment context | [runtime_deployment_configuration.md](../../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md) |

---

## 1. Purpose

`auditlog.log` answers **what** changed and **who** changed it (`user_id`). HTTP tracking answers the
follow-up forensic questions:

* **From which session?** — `auditlog.http.session` groups all requests issued by one logged-in
  browser session (`request.session.sid`), so a whole POS shift on one tablet can be isolated.
* **From which endpoint?** — `auditlog.http.request` stores the path (`name`), the root URL, the
  user id and the Odoo context that were active when the log was produced.

This matters in this repository because the audit trail is written from several concurrent HTTP
surfaces (back-office web UI, POS sessions on tablets, the customer display controller, the KDS
controller, the ePOS/USB bridge). Provenance is the only way to attribute a change to one terminal
rather than to "a user".

Design principle: **capture is lazy and side-effect free**. Rows are created only when a rule
actually emits an `auditlog.log`, and only once per HTTP request / session cycle, so read-heavy
traffic that is not under an `auditlog.rule` costs nothing.

---

## 2. Component architecture

```mermaid
flowchart TB
    subgraph HTTP["Odoo HTTP layer (werkzeug)"]
        REQ["request.httprequest<br/>path, url_root"]
        SESS["request.session<br/>sid"]
    end

    subgraph AUDIT["auditlog.http.* models"]
        HS["auditlog.http.session<br/>AuditlogHTTPSession"]
        HR["auditlog.http.request<br/>AuditlogHTTPRequest"]
    end

    subgraph CORE["auditlog core (other pages)"]
        RULE["auditlog.rule.create_logs()"]
        LOG["auditlog.log"]
        LINE["auditlog.log.line"]
    end

    subgraph HOUSE["Retention"]
        VAC["auditlog.autovacuum.autovacuum(days, chunk_size)"]
        CRON["ir.cron ir_cron_auditlog_autovacuum"]
    end

    RULE -->|"current_http_session()"| HS
    RULE -->|"current_http_request()"| HR
    RULE --> LOG
    LOG --> LINE
    LOG -->|"http_session_id"| HS
    LOG -->|"http_request_id"| HR

    HS -.->|"lookup sid + uid"| SESS
    HR -.->|"lookup path, url_root, uid, ctx"| REQ
    HR -->|"http_session_id"| HS

    CRON --> VAC
    VAC -->|"unlink older than N days"| LOG
    VAC --> HR
    VAC --> HS
```

### Model relationships

```mermaid
classDiagram
    class AuditlogHTTPSession {
        +name : Char
        +user_id : Many2one
        +display_name : Char
        +http_request_ids : One2many
    }
    class AuditlogHTTPRequest {
        +name : Char
        +root_url : Char
        +user_id : Many2one
        +http_session_id : Many2one
        +user_context : Char
        +display_name : Char
        +log_ids : One2many
    }
    class AuditlogLog {
        +name : Char
        +res_id : Integer
        +method : Char
        +user_id : Many2one
        +http_session_id : Many2one
        +http_request_id : Many2one
    }

    AuditlogHTTPSession "1" --> "many" AuditlogHTTPRequest : http_request_ids
    AuditlogHTTPRequest "1" --> "many" AuditlogLog : log_ids
    AuditlogHTTPSession "1" --> "many" AuditlogLog : http_session_id
```

`auditlog.log` carries **both** foreign keys on purpose (see
[auditlog_addon_log_models.md](auditlog_addon_log_models.md)): a log created outside any HTTP request
(shell, cron, `--no-http` scripts) still gets a session when one exists, and both are indexed so
reporting queries can filter by terminal without a join-heavy plan.

---

## 3. `auditlog.http.session` — `AuditlogHTTPSession`

File: `extra-addons/auditlog/models/auditlog_http_session.py`

| Field | Type | Notes |
| --- | --- | --- |
| `display_name` | Char, computed + **stored** | `"<user name> (<local create date>)"` |
| `name` | Char, **indexed** | Raw `request.session.sid` (session identifier) |
| `user_id` | Many2one `res.users`, **indexed** | `request.env.uid` at capture time |
| `http_request_ids` | One2many `auditlog.http.request` | Inverse of `http_session_id` |

Model order: `create_date DESC` (newest session first).

### `current_http_session()` (model method, `@api.model`)

```python
if not request:                                     # no HTTP cycle → False
    return False
httpsession = request.session
if httpsession:
    existing_session = self.search(
        [("name", "=", httpsession.sid), ("user_id", "=", request.env.uid)],
        limit=1,
    )
    if existing_session:
        return existing_session.id
    return self.create({"name": httpsession.sid, "user_id": request.env.uid}).id
return False
```

Behavioural contract:

1. **Idempotent** — safe to call several times during the same query/response cycle; the second
   call returns the existing row id.
2. **Keyed on the pair `(sid, uid)`** — reusing a browser session with a different authenticated
   user produces a *new* session row instead of overwriting the first one, so accountability is
   never mixed.
3. **Returns `False`** outside an HTTP context (cron, `odoo shell`, `--no-http`).
4. No `sudo()`: the lookups run with the acting user's rights. This is why
   `auditlog.log` creation is performed by `auditlog.rule.sudo().create_logs(...)` (see
   [auditlog_addon_rule_engine.md](auditlog_addon_rule_engine.md)), which is also what allows
   restricted users (e.g. POS employees using `group_auditlog_user`, read-only) to have their
   activity logged.

### `_compute_display_name`

Tz-aware label. It tolerates unsaved records by falling back to `fields.Datetime.now()`, and it is
**stored**, so the many2one label used in list views of the HTTP request model does not need to
recompute.

---

## 4. `auditlog.http.request` — `AuditlogHTTPRequest`

File: `extra-addons/auditlog/models/auditlog_http_request.py`

| Field | Type | Notes |
| --- | --- | --- |
| `display_name` | Char, computed + **stored** | `"<path> (<local create date>)"` |
| `name` | Char | `httprequest.path` (endpoint, no query string) |
| `root_url` | Char | `httprequest.url_root` — differentiates LAN/HTTPS host or reverse-proxy mount |
| `user_id` | Many2one `res.users` | `request.env.uid` |
| `http_session_id` | Many2one `auditlog.http.session`, **indexed** | parent session |
| `user_context` | Char | string dump of `request.env.context` |
| `log_ids` | One2many `auditlog.log` | inverse of `http_request_id` |

Model order: `create_date DESC`.

### `current_http_request()` (model method, `@api.model`)

```python
if not request:                          # 1. no HTTP cycle
    return False
httprequest = request.httprequest
if httprequest:
    if hasattr(httprequest, "auditlog_http_request_id"):
        # 2. already captured in this request → verify the row still exists
        self.env.cr.execute(
            "SELECT id FROM %s WHERE id = %s",
            (AsIs(self._table), httprequest.auditlog_http_request_id),
        )
        if self.env.cr.fetchone():
            return httprequest.auditlog_http_request_id
    # 3. first capture for this request
    vals = {
        "name": httprequest.path,
        "root_url": httprequest.url_root,
        "user_id": request.env.uid,
        "http_session_id": http_session_model.current_http_session(),
        "user_context": request.env.context,
    }
    httprequest.auditlog_http_request_id = self.create(vals).id
    return httprequest.auditlog_http_request_id
```

Three notable implementation details:

* **Memoisation on the werkzeug request object.** The row id is stashed as a dynamic attribute
  `auditlog_http_request_id` on `request.httprequest`, so a single HTTP request producing 50 audit
  logs creates exactly one `auditlog.http.request`.
* **Existence re-check with raw SQL.** The cached attribute can survive a rolled-back transaction
  (notably after a concurrency/serialization error). Because the attribute lives on the request
  object and not in the transaction, blindly returning the id would create `auditlog.log` rows with
  a dangling `http_request_id`. The `SELECT` + `fetchone()` guard detects the vanished row and
  re-creates it. `AsIs` is used to inline the table name safely (it comes from `self._table`, not
  from user input).
* **Context storage.** `user_context` is a `Char` assigned a Python dict, so it is stored as the
  *repr* of the context — useful for spotting the language, `uid`, `active_id`, POS context keys,
  etc., but not machine-parseable. Do not build automation on it; it is a forensic breadcrumb.

### Capture is request-scoped, not record-scoped

```mermaid
sequenceDiagram
    participant U as "Browser / POS / KDS client"
    participant H as "Odoo HTTP dispatch"
    participant R as "auditlog.rule (patched ORM method)"
    participant HR as "auditlog.http.request"
    participant HS as "auditlog.http.session"
    participant L as "auditlog.log"

    U->>H: POST /web/dataset/call_kw pos.order write
    H->>R: patched write() runs
    R->>HS: current_http_session()
    HS-->>R: session id (search on sid + uid, create if missing)
    R->>HR: current_http_request()
    alt first capture for this request
        HR->>HS: current_http_session() (reused)
        HR-->>R: creates auditlog.http.request, caches id on httprequest
    else already captured
        HR-->>R: cached id, verified with SELECT id FROM auditlog_http_request
    end
    R->>L: create log with http_request_id + http_session_id
    L-->>R: ok
    R-->>H: original ORM result returned
    H-->>U: HTTP response
```

Consequences for troubleshooting:

* An `auditlog.http.request` row exists **only** if some rule produced a log during that request.
  Unlogged requests are invisible by design — this is not a web access log.
* Cron jobs, `odoo shell` scripts and the startup hooks produce logs with
  `http_request_id = False` and `http_session_id = False`.
* One session (`sid`) can accumulate many requests; one request many logs.

---

## 5. Retention: `auditlog.autovacuum`

File: `extra-addons/auditlog/wizards/autovacuum.py` (wizard usage documented in
[auditlog_addon.md](../auditlog_addon.md); the HTTP-tracking rows it removes are listed here).

```python
days = (days > 0) and int(days) or 0
deadline = datetime.now() - timedelta(days=days)
data_models = ("auditlog.log", "auditlog.http.request", "auditlog.http.session")
for data_model in data_models:
    records = self.env[data_model].search(
        [("create_date", "<=", fields.Datetime.to_string(deadline))],
        limit=chunk_size, order="create_date asc",
    )
    records.unlink()
```

```mermaid
flowchart LR
    A["ir.cron<br/>ir_cron_auditlog_autovacuum<br/>code: model.autovacuum(180)"] --> B["autovacuum(days, chunk_size)"]
    B --> C["compute deadline = now - days"]
    C --> D["auditlog.log older than deadline"]
    D --> E["auditlog.http.request older than deadline"]
    E --> F["auditlog.http.session older than deadline"]
    F --> G["return True"]
```

Operational notes:

* Deletion order is **logs → requests → sessions** (as declared in `data_models`), so the child side
  of the hierarchy goes first; `auditlog.http.session.http_request_ids` therefore empties before the
  session rows disappear.
* `chunk_size` is honoured per model and the ordering is `create_date asc`, i.e. oldest first —
  the intended pattern is to call it repeatedly in batches.
* `days <= 0` (or non-numeric) collapses to `0`, which means *delete everything older than now*.
  Treat `days = 0` as a destructive full purge.
* In this repository the cron is **shipped inactive** (`data/ir_cron.xml`: `active = False`,
  interval 1 day, `model.autovacuum(180)`), so a fresh database keeps 180 days once an
  administrator enables it. Nothing in the repo enables it automatically, and the
  `odoo-dev` service in `docker-compose.yml` runs with `--max-cron-threads=0`, so retention never
  fires inside that profile.
* The wizard is reachable with `auditlog.group_auditlog_user` (`crud` on
  `auditlog.autovacuum` in `security/ir.access.csv`).

---

## 6. Security and UI surface

### Access rights (`extra-addons/auditlog/security/ir.access.csv`)

| Model | `auditlog.group_auditlog_user` | `auditlog.group_auditlog_manager` |
| --- | --- | --- |
| `auditlog.http.session` | `r` | `crud` |
| `auditlog.http.request` | `r` | `crud` |
| `auditlog.autovacuum` | `crud` | — |

HTTP tracking rows are **append-only by convention**: ordinary auditors read them, only managers can
edit/unlink them, and the intended deletion path is the autovacuum wizard rather than manual edits.

### Menus and views

Both models are exposed under the addon's `menu_audit` root, in
`extra-addons/auditlog/views/auditlog_http_session_views.xml` and
`extra-addons/auditlog/views/auditlog_http_request_views.xml` (both loaded from the manifest
`data` list):

* **User sessions** (sequence 40) — list of `user_id`, `create_date`, `name`; form shows the session
  with its nested `HTTP Requests` list; search groups by user and creation date.
* **HTTP Requests** (sequence 50) — list of `name`, `create_date`, `http_session_id`; form shows
  `root_url`, `name`, `create_date`, `user_context`, `http_session_id` and the `Logs` list; search
  groups by root URL, path, creation date, user and user session.

Practical drill-down path for an investigation:

> Session (`sid`) → HTTP Requests → `log_ids` (the `auditlog.log` entries) → `line_ids`
> (field-level old/new values, see [auditlog_addon_log_models.md](auditlog_addon_log_models.md)).

---

## 7. Fit within the overall system

```mermaid
flowchart LR
    subgraph A["auditlog (base capture)"]
        R["auditlog.rule<br/>patched create/read/write/unlink/export_data"]
        HS["auditlog.http.session"]
        HR["auditlog.http.request"]
        L["auditlog.log + auditlog.log.line"]
    end
    subgraph B["la_recaida_pos_admin"]
        AR["auditlog.rule extension<br/>lr_ensure_pos_audit_rules()"]
    end
    subgraph C["la_recaida_audit (business layer)"]
        EV["lr.audit.event"]
        RP["lr.audit.report / lr.audit.review"]
        DB["lr.audit.dashboard"]
    end

    AR -->|"creates/links confirmed rules"| R
    R --> L
    R --> HR
    R --> HS
    L -->|"read by reports and dashboard"| EV
    EV --> RP
    EV --> DB
```

* **Rule configuration lives elsewhere.** The set of audited models for this deployment is defined
  in [audit_rule_configuration.md](../../pos_administration_and_configuration/la_recaida_pos_admin_addon/audit_rule_configuration.md)
  (`la_recaida_pos_admin/models/auditlog_rule.py::lr_ensure_pos_audit_rules`, invoked by a hook and
  a data function, and re-runnable from `scripts/fix_auditlog_rules.py`). HTTP tracking is only
  exercised through those confirmed rules — a model without a confirmed `auditlog.rule` never
  produces an HTTP request row either.
* **Downstream consumers** (`la_recaida_audit`, see
  [la_recaida_audit_addon.md](../la_recaida_audit_addon.md)) build operational events, reviews
  and dashboards on top of `auditlog.log`. Because `auditlog.log` carries `http_request_id` and
  `http_session_id`, a business event can be traced back to a terminal/session without extra
  plumbing.
* **Deployment.** The addon is loaded from the bind-mounted `./extra-addons` directory of the
  `odoo` (and `odoo-dev`) containers in `docker-compose.yml`; the custom entrypoint
  `config/odoo-entrypoint.sh` only injects `admin_passwd` and does not affect audit capture. Nothing
  in the addon needs extra configuration to enable HTTP tracking — it is active as soon as a rule
  is confirmed.

---

## 8. Known limitations and things to keep in mind

1. **Not a web access log.** Only requests that trigger an audited change are recorded.
2. **No client identity.** No IP address, user agent, HTTP verb, status code, payload or duration is
   stored — `name` (path) and `root_url` are the whole request fingerprint. Attribution to a
   physical terminal relies on the session `sid` plus `user_context`.
3. **`user_context` is a repr, not JSON.** Do not parse it programmatically.
4. **Growth profile.** Session/request rows are proportional to audited traffic, not to total
   traffic; the autovacuum cron is disabled by default, so plan retention before enabling more
   rules.
5. **`days <= 0` purges everything** — never pass `0` (or a non-positive value) from automation.
6. **Rollback edge case is handled but write-amplified.** After a transaction rollback the request
   row is re-created on the next capture; expect occasional duplicate request rows with the same
   `name`/`create_date` for a single request cycle.
7. **Reverse proxy / host differences** show up as distinct `root_url` values (e.g. `https://<lan
   ip>:8443` via the nginx `proxy` service vs. the local `http://127.0.0.1:8069` diagnostic
   endpoint). Filtering by `root_url` is therefore meaningful in this deployment.

---

## 9. Quick reference

| Item | File |
| --- | --- |
| Session model | `extra-addons/auditlog/models/auditlog_http_session.py::AuditlogHTTPSession` |
| Request model | `extra-addons/auditlog/models/auditlog_http_request.py::AuditlogHTTPRequest` |
| Retention of HTTP rows | `extra-addons/auditlog/wizards/autovacuum.py::AuditlogAutovacuum` |
| Retention cron | `extra-addons/auditlog/data/ir_cron.xml` (`ir_cron_auditlog_autovacuum`, inactive) |
| Access rights | `extra-addons/auditlog/security/ir.access.csv` |
| Views / menus | `extra-addons/auditlog/views/auditlog_http_session_views.xml`, `.../auditlog_http_request_views.xml` |
| Rule state migration (19.0.1.0.0) | `extra-addons/auditlog/migrations/19.0.1.0.0/post-migration.py` (`subscribed` → `confirmed`) |
| Module registration | `extra-addons/auditlog/models/__init__.py`, `extra-addons/auditlog/__init__.py` |
| Version / packaging | `extra-addons/auditlog/__manifest__.py` (`20.0.2.0.2`), `extra-addons/auditlog/pyproject.toml` |
