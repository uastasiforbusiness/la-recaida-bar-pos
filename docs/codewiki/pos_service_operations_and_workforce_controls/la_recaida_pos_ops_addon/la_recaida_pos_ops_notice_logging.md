# Notice Logging (`la.pos.notice` + `notice_log.js`)

Backend + frontend pair that **persists every error and warning the cashier sees in the POS**
into the `lr.pos.notice` table, so the manager can review *what went wrong, on which terminal,
for which order, and how to fix it* after the fact.

It lives inside the [`la_recaida_pos_ops`](../la_recaida_pos_ops_addon.md) add-on and is made of
exactly two collaborating pieces:

| Layer | Component | File |
|---|---|---|
| Backend | `LrPosNotice` (`lr.pos.notice`) | `extra-addons/la_recaida_pos_ops/models/notice.py` |
| Frontend | queue + `buildPayload()` + `setNoticeRecorder()` registration | `extra-addons/la_recaida_pos_ops/static/src/js/notice_log.js` |

The *presentation* of the notice (readable title/message/hint, sticky toasts, RPC error
translation) belongs to the branding add-on — see
[readable errors](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_readable_errors.md).
This module only **stores** what the presenter hands over, and never in a way that can block a sale.

---

## 1. Position in the system

```mermaid
flowchart TB
    subgraph POS["POS client (browser)"]
        A["la_recaida_branding<br/>lrNotify / lrNotifyError"] --> B["recordNotice<br/>notify.js internal"]
        B --> C["setNoticeRecorder<br/>callback registered by notice_log.js"]
        C --> D["enqueue<br/>buildPayload"]
        D --> E["localStorage<br/>lr_pos_notice_queue"]
        E --> F["flushQueue<br/>batch of 20 / 1.5s delay"]
        F --> G["pos.data.orm.call<br/>lr.pos.notice.lr_log"]
    end

    subgraph SRV["Odoo server"]
        G --> H["LrPosNotice.lr_log"]
        H --> I["_lr_prepare_notice<br/>whitelist + truncate"]
        I --> J["_lr_attributed_record<br/>exists + company check"]
        J --> K["dedupe 10 min<br/>rate limit 60/h/user"]
        K --> L[("lr.pos.notice")]
    end

    L --> M["Backoffice views<br/>list / form / search"]
    L --> N["cron_lr_pos_notice_purge<br/>daily retention purge"]
    P["la_recaida_audit<br/>lr.audit.event"] -. "separate evidence chain,<br/>not fed by notices" .-> L
```

**Deliberately decoupled from the presenter.** `la_recaida_branding` does *not* import
`notice_log.js`; it exposes a slot (`setNoticeRecorder`) and this module fills it. Removing
`la_recaida_pos_ops` therefore degrades the POS to "readable toast without persistence" instead of
breaking it. The reverse dependency is declared in the manifest
(`depends` includes `la_recaida_branding`, `la_recaida_kds`, `la_recaida_pos_config`,
`la_recaida_employees`, plus Odoo's `point_of_sale` and `pos_restaurant`).

---

## 2. Frontend: durable, non-blocking queue

`static/src/js/notice_log.js` is bundled into `point_of_sale._assets_pos` (see the add-on manifest).
It installs itself at module load time and patches `PosStore`.

### 2.1 Constants and their meaning

| Constant | Value | Why |
|---|---|---|
| `QUEUE_KEY` | `lr_pos_notice_queue` | `localStorage` key; survives an F5 / tablet restart |
| `MAX_QUEUE` | `200` | Oldest entries dropped first (keeps only the last 200) |
| `MAX_ATTEMPTS` | `5` | A notice that fails 5 RPC attempts is discarded, never retried forever |
| `BATCH_SIZE` | `20` | One RPC carries at most 20 notices |
| `FLUSH_DELAY` | `1500` ms | Debounce: a burst of errors becomes one RPC |

### 2.2 Functions

| Function | Responsibility |
|---|---|
| `readQueue()` | Parse `localStorage`; any parse/`SecurityError` yields `[]` |
| `writeQueue(items)` | Persist `items.slice(-MAX_QUEUE)`; a full/blocked storage is swallowed (`"se pierde el lote, nunca la venta"`) |
| `currentScreen(pos)` | `pos.router.currentScreen()` guarded by `try/catch` |
| `buildPayload(pos, detail)` | **The single payload factory** — whitelisted keys only (see §4) |
| `enqueue(pos, detail)` | Drops notices without title *and* message; pushes `{id, attempts: 0, payload}`; schedules a flush |
| `scheduleFlush(pos)` | Remembers `lastPos`, clears the previous timer, re-arms `flushTimer` |
| `flushQueue(pos)` | Sends the head of the queue via ORM, removes the sent ids, or increments `attempts` on failure |

### 2.3 Lifecycle hooks

```mermaid
sequenceDiagram
    participant U as Cashier action
    participant B as branding notify.js
    participant Q as localStorage queue
    participant S as lr.pos.notice.lr_log
    participant D as lr.pos.notice rows

    U->>B: lrNotifyError(pos, error)
    B->>B: lrExplainError / cleanText
    B->>Q: recordNotice -> enqueue(payload)
    Note over Q: attempts = 0, id = timestamp-random
    Q-->>B: flush scheduled in 1500 ms
    B->>Q: flushQueue reads head (max 20)
    Q->>S: orm.call("lr.pos.notice", "lr_log", [payloads])
    alt server accepts
        S->>D: create or bump count/last_seen
        S-->>Q: returns number written
        Q->>Q: remove sent ids
    else RPC throws / model missing
        S-->>Q: error
        Q->>Q: attempts + 1, drop when attempts >= 5
        Note over Q: console.warn only -- no UI, no re-notify
    end
    Note over Q: if the queue is still not empty,<br/>another flush is scheduled
```

Recovery paths that re-trigger a flush:

* `PosStore.setup()` patch → the first flush after page load (recovers the queue persisted across F5).
* `window "online"` and the custom `"pos-network-online"` event → immediate flush when the network returns.
* Any new notice → `scheduleFlush`.

Guards: `flushing` prevents concurrent flushes; `pos.data.network?.offline` and a missing
`pos.data.orm` short-circuit the flush (notices stay queued, they are **not** counted as attempts).

> **Contract for the whole feature:** *a failure to log a notice is never shown to the cashier and
> is never itself logged.* Every code path in `notice_log.js` swallows errors on purpose.

---

## 3. Backend: `lr.pos.notice`

Model defined in `models/notice.py`, imported by `models/__init__.py`, which is imported by the
add-on `__init__.py`. Ordering: `last_seen desc, id desc`; `_rec_name = title`.

### 3.1 Fields

| Field | Type | Notes |
|---|---|---|
| `level` | Selection `error` / `warning` / `success` / `info` | required, indexed, default `error` |
| `title` | Char | required, truncated to 140 |
| `message` | Text | required, truncated to 2000 |
| `hint` | Text | "how to fix it", truncated to 2000 |
| `technical` | Text | traceback / server debug, truncated to 4000 |
| `source` | Char | defaults to `"pos"` (max 32) |
| `screen` | Char | POS screen name at the moment of the error (max 64) |
| `config_id` | M2O `pos.config` | `ondelete=set null`, indexed |
| `session_id` | M2O `pos.session` | `ondelete=set null`, indexed |
| `order_id` | M2O `pos.order` | `ondelete=set null`, indexed |
| `order_reference` | Char | the order **UUID** as seen by the client (max 64) — useful when the order has not synced yet |
| `user_id` | M2O `res.users` | required, indexed, defaults to `env.user` (author always from the server env) |
| `company_id` | M2O `res.company` | required, indexed, defaults to `env.company` |
| `count` | Integer | repetition counter bumped by the dedupe, default 1 |
| `last_seen` | Datetime | indexed, defaults to now, refreshed on dedupe |

### 3.2 `lr_log(notices)` — the only public entry point

`@api.model`. RPC-callable; treats the payload as hostile browser input.

```mermaid
flowchart TD
    A["lr_log(notices)"] --> B{"notices is list or tuple?"}
    B -- no --> X["raise ValidationError<br/>'El lote de avisos debe ser una lista.'"]
    B -- yes --> C["slice to first 50 items"]
    C --> D["_lr_prepare_notice per item"]
    D --> E{"prepared list empty?"}
    E -- yes --> R0["return 0"]
    E -- no --> F["count notices of this user in last hour"]
    F --> G["budget = max(0, 60 - recent)"]
    G --> H["for each prepared notice"]
    H --> I{"same user+company+level+title+message<br/>+config+order created in last 10 min?"}
    I -- yes --> J["existing.write<br/>count + 1, last_seen = now"]
    I -- no --> K{"budget > 0?"}
    K -- no --> L["silently skipped"]
    K -- yes --> M["sudo().create(vals)<br/>budget - 1"]
    J --> N["written += 1"]
    M --> N
    L --> N
    N --> O["return written"]
```

Hard limits enforced server-side:

| Guard | Value | Constant |
|---|---|---|
| Items processed per call | 50 | `_MAX_BATCH` |
| Dedupe window | 10 minutes | `_DEDUPE_MINUTES` |
| Creations per user per hour | 60 | `_MAX_PER_HOUR` |
| Field truncation | see `_LIMITS` | `_LIMITS` |

### 3.3 Sanitisation helpers

| Helper | Behaviour |
|---|---|
| `_lr_prepare_notice(raw, company, now)` | Returns `None` when `raw` is not a `dict` or when **both** title and message are empty. Unknown `level` falls back to `error`. Empty title becomes `"Error del POS"`; empty message falls back to the title. Only the whitelisted keys are read — anything else in the payload is ignored. |
| `_lr_attributed_record(model, value, company)` | Resolves `config_id` / `session_id` / `order_id`. Non-positive or non-integer → empty recordset. Non-existent id → empty. Record whose `company_id` differs from `env.company` → empty. Result is always stored as `False` when invalid, so a client cannot attach a notice to another company's order. |
| `_lr_int(value)` | `int()` with `(TypeError, ValueError)` → `0` |
| `_lr_text(value, limit)` | Non-`str` → `""`; otherwise `strip()[:limit]` |

`user_id` and `company_id` are **always** injected from `self.env`, never from the payload, and the
`create` runs with `sudo()` because a cashier has no direct create/write permission on this model
(see §5).

### 3.4 Retention: `_cron_purge_notices()`

Runs from `data/notice_data.xml` as a daily `ir.cron` (`code = model._cron_purge_notices()`).

* Retention read from `ir.config_parameter` key
  `la_recaida_pos_ops.notice_retention_days`, default **90 days**, floored at 1 with `max(1, days)`.
* Deletes up to **5000** records created before the cutoff per run (keeps each purge cheap).
* Logs `lr.pos.notice: N avisos purgados (retencion D dias)` via `logging` and returns the count.

> In the development stack the cron worker is disabled
> (`docker-compose.yml` → `odoo-dev` runs with `--max-cron-threads=0`), so purges only happen on the
> production `odoo` service. See
> [runtime deployment configuration](../../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md).

---

## 4. Trust boundary: what the browser may send

`buildPayload()` is the mirror image of `_lr_prepare_notice()` — the client sends, the server
re-validates.

| Sent by `buildPayload` | Server field | Server-side verification |
|---|---|---|
| `level` | `level` | must be in `("error", "warning", "success", "info")`, else `error` |
| `title`, `message` | `title`, `message` | stripped + truncated; dropped when both empty |
| `hint`, `technical` | `hint`, `technical` | stripped + truncated |
| `source` (hardcoded `"pos"`) | `source` | stripped + truncated, default `"pos"` |
| `screen` | `screen` | `pos.router.currentScreen()`, stripped + truncated |
| `config_id` | `config_id` | `exists()` **and** same company |
| `session_id` | `session_id` | `exists()` **and** same company |
| `order_id` | `order_id` | `exists()` **and** same company |
| `order_uuid` | `order_reference` | stripped + truncated (free text, no FK) |
| — | `user_id`, `company_id` | **never accepted from the payload**; taken from `env` |
| — | `count`, `last_seen` | managed exclusively by the dedupe |

Notice that the transport key `order_uuid` is stored under the field name `order_reference`: the
client-side id is retained precisely for the window in which the order exists only in the browser.

---

## 5. Security, views and data

Declared in the manifest `data` list:
`security/la_recaida_pos_ops_security.xml`, `security/ir.access.csv`, `data/notice_data.xml`,
`views/notice_views.xml`, `views/report_views.xml`.

| Object | Definition | File |
|---|---|---|
| `access_lr_pos_notice_manager` | `point_of_sale.group_pos_manager` → `rud` (read/update/delete, no create from UI) | `security/ir.access.csv` |
| `access_lr_pos_notice_pos_user` | `point_of_sale.group_pos_user` → `cr` (read + create, no update/unlink) | `security/ir.access.csv` |
| `rule_lr_pos_notice_company` | multi-company rule `[('company_id', 'in', company_ids + [False])]` | `security/la_recaida_pos_ops_security.xml` |
| `cron_lr_pos_notice_purge` | daily `ir.cron` → `model._cron_purge_notices()` | `data/notice_data.xml` |
| `view_lr_pos_notice_list` / `_form` / `_search` | list with level badge decorations, form with statusbar + "Detalle tecnico" notebook, search with `Errores` / `Avisos` / `Hoy` filters and grouping by level, terminal, user, screen | `views/notice_views.xml` |
| `action_lr_pos_notices` + `menu_lr_pos_notices` | *Avisos y errores del POS* window, default filter `filter_error`, under *Point of Sale* for `group_pos_manager` | `views/notice_views.xml` |

Notes:

* The list view is `create="false" edit="false"` and the form is `create="false"`: notices are read-only
  evidence for the manager. `count` / `last_seen` are only mutated by the server-side dedupe.
* The menu is restricted to `group_pos_manager`, so a plain cashier never browses the log.
* `views/report_views.xml` belongs to the table-times / abandoned-orders / approvals reports of the
  same add-on and does **not** define a notice report — see
  [operation audit](la_recaida_pos_ops_operation_audit.md) and
  [order lifecycle](la_recaida_pos_ops_order_lifecycle.md).

---

## 6. Relationship with the audit trail

Notices and audit events answer different questions and are **intentionally separate**:

| | `lr.pos.notice` (this module) | `lr.audit.event` ([audit add-on](../../audit_compliance_and_quality_assurance/la_recaida_audit_addon.md)) |
|---|---|---|
| Question answered | "What error did the cashier hit and how do I fix it?" | "Who authorized what, with which reason?" |
| Origin | Browser payload, server-sanitised | Server-side `lr.pos.operation.log()` |
| Mutability | Mutable (`count`, `last_seen`), purged after N days | Immutable (`write`/`unlink` raise `AccessError`), hash-chained |
| Fed by | `notice_log.js` → `lr_log` | `la_recaida_audit` inheriting `lr.pos.operation` |

An offline/network failure that produces a notice does **not** create an audit event, and an
authorised operation that creates an audit event does **not** create a notice. If a business
operation triggers a readable error, the audit side records the *operation* (see
[operation audit](la_recaida_pos_ops_operation_audit.md)) while the notice records the *message the
cashier read*.

---

## 7. Consumers and producers of notices

Producers are every call to `lrNotify` / `lrNotifyError` and both global error handlers registered by
`la_recaida_branding/js/notify.js`, for example:

* `lrNotifyError(this.pos, error, { title: "No se pudo guardar el tipo de pedido", ... })` in
  `pos_ops/static/src/js/order_type.js` (see [order lifecycle](la_recaida_pos_ops_order_lifecycle.md)).
* `lrNotifyError(this.pos, error, { title: "No se pudo dividir la cuenta", ... })` in
  `pos_ops/static/src/js/split_screen.js` (see [split check](la_recaida_pos_ops_split_check.md)).
* The two `registry.category("error_handlers")` entries in `notify.js`:
  `lr-readable-server-errors` (sequence 20) records all RPC errors, mapped or not;
  `lr-record-client-errors` (sequence 90) records client-side exceptions while returning `false`, so
  the native POS dialog is unchanged.

Only `level` values `error` and `warning` are recorded — `recordNotice()` in `notify.js` filters
everything else before reaching `setNoticeRecorder`. `success` / `info` stay available in the model
schema (and in `lr_log` validation) for future server-side or manual use.

Because `notice_log.js` is loose-coupled, any other module can produce rows by either
calling `setNoticeRecorder` (replacing the sink) or calling
`pos.data.orm.call("lr.pos.notice", "lr_log", [[{...}]])` directly — the server applies the same
sanitisation either way.

---

## 8. Operational playbook

| Symptom | Cause | Action |
|---|---|---|
| Notices appear in the menu but `count` keeps growing with one row | 10-minute dedupe window matched | Expected. The row represents "same error, N times", `last_seen` shows the latest hit |
| No new notices beyond ~60/hour for a user | `_MAX_PER_HOUR` budget exhausted | Expected flood protection; the excess is silently dropped. Investigate the underlying error |
| "avisos sin enviar; se reintentaran" in the browser console | `lr_log` RPC failed (offline, upgrade, missing model) | Check `docker compose logs odoo`, verify the add-on is installed; the queue drains on the next `online` event or page reload |
| Notices never purge | Cron not running (`--max-cron-threads=0`, or `ir.cron` disabled) | Enable the cron worker; verify `cron_lr_pos_notice_purge` is active |
| Retention should change | `ir.config_parameter` `la_recaida_pos_ops.notice_retention_days` (default 90, min 1) | Update the parameter; no code change needed |
| Queue lost on a tablet | `localStorage` full or blocked → the batch is dropped | Expected: the queue never competes with the sale for storage |

Related operational material: backup/restore of the database in
[operational scripts](../../runtime_deployment_and_operational_resilience/operational_scripts.md) and
the deployment topology in
[runtime deployment configuration](../../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md).

---

## 9. Known limitations

* **No dedicated test suite.** `extra-addons/la_recaida_pos_ops/tests/` does not exist, and the
  Playwright QA specs in `qa/package.json` (`test:screens`, `test:kds`, `test:inventario`,
  `test:personal`, `test:dividir`, `test:reembolso`) do not cover notice logging.
* **Dedupe key omits `session_id` and `screen`**: two different screens in the same terminal raising
  the same error within 10 minutes collapse into one row.
* **Silent drop on overflow**: both the localStorage cap (200) and the hourly budget (60/user) discard
  notices without any counter or alert.
* **`count`/`last_seen` writes are not audited**, so a manager cannot prove the original occurrence
  time — only `create_date` of the first hit exists.
* **`order_reference` is free text** from the client, kept for correlation only; never join on it.
* **Direct create remains possible for `group_pos_user`** (`access_lr_pos_notice_pos_user = cr`).
  The `sudo()` inside `lr_log` exists to make the RPC work regardless of those rights, so the
  server-side guarantees (author/company from `env`, company-scoped attribution, truncation, rate
  limiting) only apply to calls that go through `lr_log`.

---

## 10. Quick reference

```
queue key            lr_pos_notice_queue   (localStorage)
RPC                  lr.pos.notice / lr_log(notices)  -> int (rows written)
payload keys         level, title, message, hint, technical, source, screen,
                     config_id, session_id, order_id, order_uuid
server limits        50 per call, 10 min dedupe, 60 creations/hour/user
field truncation     title 140, message 2000, hint 2000, technical 4000,
                     source 32, screen 64, order_reference 64
retention            ir.config_parameter  la_recaida_pos_ops.notice_retention_days (90)
cron                 cron_lr_pos_notice_purge  (daily, 5000 rows max per run)
add-on version       20.0.2.0.2   (extra-addons/la_recaida_pos_ops/__manifest__.py)
```

Parent: [La Recaída POS Ops add-on](../la_recaida_pos_ops_addon.md) ·
Module group: [POS service operations and workforce controls](../../pos_service_operations_and_workforce_controls.md)
