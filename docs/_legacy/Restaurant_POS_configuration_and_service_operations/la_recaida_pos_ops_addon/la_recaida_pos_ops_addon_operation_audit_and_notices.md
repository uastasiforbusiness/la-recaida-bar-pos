# Operation Audit and Notices (`la_recaida_pos_ops`)

This page documents the **forensic/observability slice** of the `la_recaida_pos_ops`
addon (La Recaída POS Ops, v20.0.2.0.2): the two models that turn POS activity into
durable evidence — `lr.pos.operation` (audited operations) and `lr.pos.notice`
(error/notice log) — plus the browser-side producers that feed them
(`notice_log.js`, `delete_sent_line.js`) and the data migrations that backfill the
new columns on upgrade.

For the rest of the addon see the parent page
[la_recaida_pos_ops_addon](../la_recaida_pos_ops_addon.md) and its siblings
[Order Lifecycle](la_recaida_pos_ops_addon_order_lifecycle.md),
[Table Service](la_recaida_pos_ops_addon_table_service.md) and
[Split Check](la_recaida_pos_ops_addon_split_check.md).

---

## 1. Purpose

The module answers two operational questions for a busy bar:

| Question | Model / Flow |
| --- | --- |
| *"Who did what to this check, who authorized it, and why?"* | `lr.pos.operation` (written by every mutating POS operation) |
| *"What broke on the tablet at 23:14, and what hint did we show the cashier?"* | `lr.pos.notice` + `notice_log.js` queue (written by the POS presenter) |

Both flows are deliberately **non-blocking and non-trusting**:

* The sale is never blocked by a logging failure (`notice_log.js` retries in the
  background and eventually discards; `lr.pos.operation.log()` runs with `sudo`).
* Client payloads are never trusted: known keys only, text truncated, record ids
  re-validated against the user's company, and the author/company always taken
  from `self.env` (never from the payload).

These two models are the **upstream evidence source** for the immutable, hash-chained
audit trail in
[la_recaida_audit_addon](../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon.md),
which overrides `lr.pos.operation.log()` and converts each operation into an
`lr.audit.event`.

---

## 2. Component map

```mermaid
flowchart TB
    subgraph FE["POS browser bundle (point_of_sale._assets_pos)"]
        NOTICELOG["notice_log.js<br/>localStorage queue + flush"]
        DELSENT["delete_sent_line.js<br/>OrderSummary patch"]
    end

    subgraph OPS["la_recaida_pos_ops (this module)"]
        NOTICE["lr.pos.notice<br/>notice.py"]
        OPERATION["lr.pos.operation<br/>operation.py"]
        LINE["pos.order.line<br/>lr_delete_sent_line"]
        ORDER["pos.order / reservation /<br/>table_state / split_check"]
    end

    subgraph DEPS["Dependent / neighbouring addons"]
        BRANDING["la_recaida_branding<br/>notify.js setNoticeRecorder"]
        EMPLOYEES["la_recaida_employees<br/>capabilities, actor, PIN approver"]
        AUDIT["la_recaida_audit<br/>lr.audit.event"]
        INVENTORY["la_recaida_inventory<br/>extra operation_type values"]
        KDS["la_recaida_kds<br/>kds_sent_at / kds_state"]
    end

    BRANDING -->|emits notice detail| NOTICELOG
    NOTICELOG -->|"RPC lr_log, batch of 20"| NOTICE
    DELSENT -->|RPC lr_delete_sent_line| LINE
    LINE -->|log delete_sent_line| OPERATION
    ORDER -->|log reservation, split, table ops| OPERATION
    EMPLOYEES --> LINE
    KDS -.->|kds_sent_at decides path| DELSENT
    OPERATION -->|audit override| AUDIT
    INVENTORY -->|selection_add| OPERATION
```

Notes on the edges:

* `la_recaida_branding` owns the **presentation** of notices; `notice_log.js`
  registers itself through `setNoticeRecorder()` from
  `la_recaida_branding/static/src/js/notify.js` and only **persists** what the
  presenter emits (see
  [la_recaida_branding_addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md)).
* `la_recaida_employees` supplies the capability system
  (`_lr_has_capability`), the acting employee (`_lr_actor_employee`) and PIN
  resolution (`_lr_approver_from_pin`) used by the sent-line deletion guard and by
  every approval-producing operation (see
  [la_recaida_employees_addon](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon.md)).
* `la_recaida_inventory` extends the `operation_type` selection with
  `inventory_split_rebalance`, `inventory_reversal` and `inventory_count`
  (`selection_add`, `ondelete="cascade"`).

---

## 3. `lr.pos.operation` — audited operations

`models/operation.py` defines the audit-trail record. Ordering is
`create_date desc, id desc`, one row per mutation worth explaining after the fact.

### 3.1 Fields

| Field | Meaning |
| --- | --- |
| `operation_type` | Selection, required, indexed — the taxonomy in §3.2 |
| `source_order_id` / `target_order_id` | Check the operation acted on / produced (split children, combined checks) |
| `line_ids` (`pos.order.line` m2m), `qty` | Affected lines and quantity moved/deleted |
| `reservation_id`, `table_id` | Dining-room context |
| `user_id` | `res.users` actor, always `self.env.user` |
| `requester_id` | `hr.employee` who *asked* for the action |
| `approver_id` | `hr.employee` manager who *authorized* it (typically via PIN) |
| `is_approval` | Stored computed: `approver_id` set **and** `requester_id != approver_id` — separation of duties, mirrors `lr.audit.kind.requires_approver` |
| `reason` | Free-text justification typed by the operator |
| `payload` | Human-readable detail; also carries the idempotency `operation_uuid` for split/combine/undo |
| `company_id` | Always `self.env.company` |

### 3.2 Operation taxonomy

| Group | Values |
| --- | --- |
| Reservations | `reservation_create`, `reservation_cancel`, `reservation_no_show`, `reservation_seat` |
| Checks & splits | `split_check`, `combine_check`, `undo_split`, `move_item`, `split_item`, `transfer_table`, `transfer_server` |
| Kitchen | `fire_course` |
| Overrides (money/authority) | `void`, `delete_sent_line`, `discount_override`, `refund_override`, `price_override`, `cancel_override`, `cash_override`, `preset_override` |
| Table state | `table_check_requested`, `table_cleaning`, `table_blocked`, `table_state_clear`, `table_abandoned` |
| Inventory (added by `la_recaida_inventory`) | `inventory_split_rebalance`, `inventory_reversal`, `inventory_count` |

### 3.3 The single writer: `log()`

```python
@api.private
@api.model
def log(self, operation_type, **vals):
    vals["operation_type"] = operation_type
    vals["user_id"] = self.env.user.id          # never from the caller
    vals["company_id"] = self.env.company.id    # never from the caller
    return self.sudo().create(vals)
```

Design consequences:

1. **Not callable over RPC.** `@api.private` removes `log()` from the remote
   callable surface, so a browser cannot forge an operation row directly. Every
   product-facing need has its own validated entry point (e.g.
   `lr_log_preset_override`, `pos.order.line.lr_delete_sent_line`,
   `pos.config.lr_split_apply`).
2. **Attribution is tamper-proof.** Actor and company come from the environment,
   so an RPC caller cannot attribute an operation to another user or company.
3. **Always succeeds for the caller's flow.** The write uses `sudo()`, because a
   cashier has no direct create right on the model.
4. **Extensible by inheritance.** `la_recaida_audit` overrides this method to
   mirror every operation into `lr.audit.event` (see §5).

### 3.4 Validated entry point: `lr_log_preset_override`

Changing the *order type* (Bar / Takeaway / Dine-in) of a check that has already
been fired to a station is a privileged action:

* `point_of_sale.group_pos_manager` is checked **server-side** (`AccessError`
  otherwise) — the UI is explicitly not a security barrier.
* `reason` is mandatory (`ValidationError` when blank).
* The order must still exist and be `draft`.
* Logs `preset_override` with `payload = "preset anterior: <preset name>"` and
  returns the created operation id so the frontend can correlate it.

### 3.5 Producers inside this addon

| Caller | Operation(s) logged |
| --- | --- |
| `pos.order.create()` | `reservation_seat` when a reservation is auto-seated; `split_check` when a split child's lineage is reconciled |
| `pos.order.write()/unlink()` | `reservation_cancel` when the check is cancelled/removed and the linked reservation is cancelled |
| `lr.table.reservation.action_cancel` / `action_no_show` | `reservation_cancel` (also from order cancel), `reservation_no_show` |
| `restaurant.table._lr_clear_floor_state` | `table_state_clear` when a floor state expires (e.g. "check requested" after the last open check is paid) |
| `pos.config.lr_checks_combine` / `lr_checks_undo` / `lr_split_apply` | `combine_check`, `undo_split`, `split_check` |
| `pos.order.line.lr_delete_sent_line` / `_lr_log_sent_line_delete` | `delete_sent_line` with requester, approver, reason, qty and per-line payload |
| `LrPosOperation.lr_log_preset_override` | `preset_override` |

`split_check` rows double as **idempotency records**: their `payload` holds the
`operation_uuid` sent by the tablet, and `pos.config._lr_split_replay()` searches
`("operation_type","=","split_check"), ("payload","=",uuid)` to return the already
created child instead of splitting twice.

---

## 4. `lr.pos.notice` — persistent POS notices and errors

`models/notice.py` stores what the POS presenter showed the cashier (errors,
warnings, hints, technical detail), deduplicated and rate-limited so a broken
screen cannot flood the database.

### 4.1 Fields and limits

| Field | Notes |
| --- | --- |
| `level` | `error` / `warning` / `success` / `info`, required, indexed, default `error` |
| `title` (140), `message` (2000), `hint` (2000), `technical` (4000) | Truncated server-side |
| `source` (32) | Default `pos` |
| `screen` (64) | POS screen name captured client-side |
| `config_id`, `session_id`, `order_id` | Linked POS context, `ondelete="set null"` |
| `order_reference` (64) | `order_uuid` at the time of the notice |
| `user_id`, `company_id` | Required; **taken from `self.env`**, never from the payload |
| `count`, `last_seen` | Occurrence counter and timestamp of last occurrence of the same notice |

Defaults set in `_lr_prepare_notice` if classification is missing: an unknown
level degrades to `error`; a missing title becomes *"Error del POS"*; a missing
message becomes the title; entries with neither title nor message are dropped.

### 4.2 Pipeline: browser to database

```mermaid
sequenceDiagram
    participant P as POS presenter (branding)
    participant Q as notice_log.js queue (localStorage)
    participant S as PosStore / ORM RPC
    participant N as lr.pos.notice.lr_log
    participant DB as PostgreSQL

    P->>Q: setNoticeRecorder callback(pos, detail)
    Q->>Q: buildPayload + enqueue (cap 200)
    Q->>Q: scheduleFlush (1500 ms debounce)
    Q->>S: orm.call("lr.pos.notice", "lr_log", [batch of 20])
    S->>N: RPC (skip if offline)
    N->>N: _lr_prepare_notice per raw dict (cap 50, sanitise, truncate)
    N->>N: attributed records: pos.order / pos.config / pos.session in-company
    N->>DB: hourly count of the user's notices (budget 60)
    loop each prepared notice
        N->>DB: search duplicate in last 10 minutes
        DB-->>N: existing row? increment count + last_seen
        N->>DB: otherwise create (sudo) while budget remains
    end
    N-->>S: number written
    S->>Q: on success remove the batch ids from the queue
    S->>Q: on failure: attempts += 1, discard at 5
```

### 4.3 Server-side guarantees (`lr_log`)

1. **Shape validation** — a non-list payload raises `ValidationError`
   (*"El lote de avisos debe ser una lista."*); at most `_MAX_BATCH = 50` entries
   are inspected per call.
2. **Whitelisting** — only known keys are copied; every string goes through
   `_lr_text()` (type check, strip, hard truncation per `_LIMITS`).
3. **Attribution re-validation** — `_lr_attributed_record()` parses the id,
   requires `exists()` and, for models carrying `company_id`, requires the record
   to belong to the current company. Cross-company or stale ids are downgraded to
   empty, so a client cannot attach a notice to another company's check.
4. **Deduplication** — `_DEDUPE_MINUTES = 10`: a matching row (same user, company,
   level, title, message, `config_id`, `order_id`, created within the window) is
   *incremented* (`count + 1`, `last_seen = now`) rather than duplicated. Because
   the duplicate check runs before the budget check, repeated occurrences of an
   already-stored notice keep counting even when the hourly budget is exhausted.
5. **Rate limiting** — `_MAX_PER_HOUR = 60` new rows per user; `budget` is
   computed from the count of rows created in the previous hour, and new rows are
   skipped once it reaches zero. This caps the storage cost of a re-rendering
   error loop.
6. **Privilege handling** — creation happens with `sudo()`, which is exactly why
   the whitelist and attribution checks above are mandatory: `lr.pos.notice` is
   declared in `security/ir.access.csv` / `security/la_recaida_pos_ops_security.xml`
   with no direct create grant for cashiers.

### 4.4 Retention

`_cron_purge_notices()` is the scheduled cleanup:

```python
days = ir.config_parameter.la_recaida_pos_ops.notice_retention_days  # default 90, min 1
records = search([("create_date", "<", now - days)], limit=5000)
records.unlink()  # logs "lr.pos.notice: N avisos purgados (retencion D dias)"
```

The 5,000-row batch keeps a purge bounded; the cron entry is shipped in
`data/notice_data.xml` (declared in `__manifest__.py`).

### 4.5 Client-side guarantees (`notice_log.js`)

| Constant | Value | Purpose |
| --- | --- | --- |
| `QUEUE_KEY` | `lr_pos_notice_queue` | Queue survives an F5 / tablet restart |
| `MAX_QUEUE` | 200 | Oldest entries are dropped (`slice(-MAX_QUEUE)`) |
| `BATCH_SIZE` | 20 | One RPC per flush |
| `FLUSH_DELAY` | 1500 ms | Debounce after each enqueue |
| `MAX_ATTEMPTS` | 5 | Then the notice is discarded |

Behaviour:

* **Never blocks the till.** `writeQueue` swallows `localStorage` errors
  (full/blocked storage loses the batch, never the sale); `flushQueue` swallows
  RPC errors with `console.warn`, and the failure is **never** reported back as a
  new notice (no feedback loop).
* **Offline aware.** Flush is skipped while `pos.data.network.offline` is true,
  and retried on `window "online"`, on the custom `pos-network-online` event, on
  `PosStore.setup()` (startup) and after every new notice.
* **Bounded retries.** A failed batch increments each item's `attempts`; items
  reaching `MAX_ATTEMPTS` are dropped, and while the queue is non-empty the flush
  is re-scheduled, so a persistent failure is retried at most 5 times per notice
  and then forgotten.
* **Payload built once, at enqueue time** (`buildPayload`): level, title, message,
  hint, technical, `source: "pos"`, current screen (`pos.router.currentScreen()`),
  `config_id`, `session_id`, `order_id` and `order_uuid`. This preserves the
  context even if the flush happens later on another screen or after a reload.

---

## 5. From operation to immutable audit event

`la_recaida_audit` owns the compliance layer; this module only produces the
operations. The bridge is the `log()` override in
`la_recaida_audit/models/lr_pos_operation.py`, which calls
`_lr_audit_from_operation()` and writes an `lr.audit.event` using:

* `operation_type` → `kind_code` through `KIND_BY_OPERATION`, with `void`
  upgraded to `void_after_payment` when the order is already paid;
* `occurred_at = operation.create_date` (time of the fact, not of the ingestion);
* `employee_id = requester_id`, `approver_id = approver_id`, `reason_note = reason`,
  `new_value = payload`, plus session/config/order/line/table and the amount
  summed from `line_ids.price_subtotal_incl`.

```mermaid
flowchart LR
    OP["lr.pos.operation<br/>(this module)"] -->|"log override"| MAP{"KIND_BY_OPERATION<br/>has a kind?"}
    MAP -->|no| SKIP["No audit event"]
    MAP -->|yes| VOID{"kind == void and<br/>order paid?"}
    VOID -->|yes| VAP["kind = void_after_payment"]
    VOID -->|no| EV
    VAP --> EV["lr.audit.event._lr_log<br/>immutable, hash-chained"]
```

Full details of the event model, compliance computation, hash chain and reporting
live in
[la_recaida_audit_addon](../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon.md)
and its operation-event page
[pos_audit_integration_operation_events](../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon/pos_audit_integration/pos_audit_integration_operation_events.md).

> **Note.** The audit override does **not** re-validate permissions: the
> validation happened in the calling entry point. It only preserves the evidence
> (reason, requester, approver).

---

## 6. Deleting a line already sent to the kitchen

`static/src/js/delete_sent_line.js` and
`pos.order.line.lr_delete_sent_line` implement the "R12 v2 + R15" flow: a sent
line may be removed only with a reason, and only by an employee holding
`lr_can_delete_sent_line` — otherwise a manager authorizes **in place** with a PIN
(no cashier switch).

```mermaid
flowchart TD
    A["Cashier presses Remove<br/>in quantity mode"] --> B["lrSentLines(line)<br/>expands combos, filters kds_sent_at"]
    B -->|none sent| Z["super._setValue()<br/>native behaviour"]
    B -->|sent lines found| C["TextInputPopup: Motivo del borrado"]
    C -->|empty| W["Warning toast, abort"]
    C -->|reason| D{"loggedCashier has<br/>lr_can_delete_sent_line?"}
    D -->|yes| F["RPC pos.order.line.lr_delete_sent_line<br/>(ids, reason, pin=false)"]
    D -->|no| E["NumberPopup: PIN del encargado<br/>(masked display)"]
    E -->|cancelled| W
    E -->|pin| F
    F --> G["Server: reason, single order,<br/>draft/opened, actor employee"]
    G --> H["Capability or PIN approver<br/>_lr_approver_from_pin"]
    H -->|rejected| X["Error toast, line stays<br/>nothing removed optimistically"]
    H -->|ok| I["_lr_log_sent_line_delete<br/>lr.pos.operation delete_sent_line"]
    I --> J["unlink with lr_skip_capacity_check"]
    J --> K["currentOrder.removeOrderline(line)"]
```

Server-side ordering matters: the operation row is written **before** the
`unlink()`, and the `unlink()` is performed with the internal
`lr_skip_capacity_check=_LR_SKIP_CAPACITY` sentinel so the generic capacity guard
in `pos.order.line._lr_check_sent_line_delete()` does not deny the very deletion
that was just authorized (and does not log a second operation).

Payload format written for `delete_sent_line`:

```
line=<id> product=<name> qty=<qty> kds=<state>;
solicitante=<employee_id>:<name>;
aprobador=<employee_id>:<name>
```

This exact layout is what migration `20.0.2.0.2` re-parses to populate the
`requester_id` / `approver_id` columns (§7.2).

---

## 7. Data migrations

```mermaid
flowchart LR
    subgraph M1["20.0.1.5.0 · backfill_opened_at"]
        A1["pos.order where<br/>lr_opened_at is empty<br/>and state = draft"] --> A2["lr_opened_at =<br/>date_order or create_date"]
    end
    subgraph M2["20.0.2.0.2 · backfill_approvers"]
        B1["lr.pos.operation where<br/>payload ilike 'aprobador='"] --> B2["regex solicitante=(\d+)<br/>aprobador=(\d+)"]
        B2 --> B3["hr.employee browse().exists()"]
        B3 --> B4["write requester_id / approver_id"]
    end
```

### 7.1 `20.0.1.5.0/backfill_opened_at.py`

Fills `lr_opened_at` for still-open checks created before the field existed, using
`date_order` and falling back to `create_date`. Without it,
`lr_service_minutes` (a stored compute over `lr_opened_at`/`lr_closed_at`, used to
flag slow tables) would be zero for every pre-upgrade check. The migration returns
immediately when `version` is falsy (fresh install).

### 7.2 `20.0.2.0.2/backfill_approvers.py`

Before the dedicated columns existed, `lr.pos.operation` only embedded the ids in
its free-text `payload`. The migration scans operations whose payload contains
`aprobador=`, extracts both ids with `REQUESTER_RE` / `APPROVER_RE`, verifies each
employee still exists, and writes `requester_id` / `approver_id`. This lets the
approval reports (and the stored `is_approval` compute) start populated instead of
empty after the upgrade.

Both scripts follow the same Odoo pattern: `migrate(cr, version)`, guard on
`version`, build `api.Environment(cr, SUPERUSER_ID, {})`, and write only the
fields they own — they are safe to re-run against partially migrated databases.

---

## 8. Module wiring

| Artifact | Role |
| --- | --- |
| `__manifest__.py` | Depends on `point_of_sale`, `pos_restaurant`, `la_recaida_branding`, `la_recaida_kds`, `la_recaida_pos_config`, `la_recaida_employees`; loads `security/la_recaida_pos_ops_security.xml`, `security/ir.access.csv`, `data/notice_data.xml` (cron), `views/notice_views.xml`, `views/report_views.xml` |
| `__init__.py`, `models/__init__.py` | Register `notice`, `operation` (with the rest of the addon's models: `pos_order`, `pos_order_line`, `reservation`, `split_check`, `table_state`) |
| `assets → point_of_sale._assets_pos` | Bundles `notice_log.js`, `delete_sent_line.js` together with the service screen assets (`floor_reservation.js`, `guest_count.js`, `order_type.js`, `split_screen.*`, `split_lineage.js`, `table_status.*`) |
| `assets → web.assets_tests` | `static/tests/tours/*` tours covering the POS flows |
| Migrations | `migrations/20.0.1.5.0/backfill_opened_at.py`, `migrations/20.0.2.0.2/backfill_approvers.py` |

The addon is mounted into the Odoo containers through
`./extra-addons:/mnt/extra-addons` in
[docker-compose.yml](../../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md);
upgrades are the only moment the two migrations above execute, so a
production upgrade also acts as the backfill of the audit columns.

---

## 9. Configuration

| Setting | Where | Default |
| --- | --- | --- |
| `la_recaida_pos_ops.notice_retention_days` | `ir.config_parameter` (read by `_cron_purge_notices`) | `90`, forced to `>= 1` |
| Purge batch size | `_cron_purge_notices` | `5000` rows per run |
| Notice batch cap | `_lr_prepare_notice` loop in `lr_log` | `50` entries per RPC |
| Notice dedupe window | `notice.py` | `10` minutes |
| Notices per user per hour | `notice.py` | `60` new rows |
| Client queue / batch / retries | `notice_log.js` | `200` / `20` / `5` attempts |

---

## 10. Security and failure posture summary

* **`log()` is `@api.private`** — operations cannot be forged over RPC; each
  caller must pass a validated entry point that checks manager group, reason,
  order state and the capability/PIN system.
* **`lr_log()` is public but paranoid** — list shape, whitelisted keys, truncated
  text, ids re-validated for existence and company, author and company taken from
  the environment, dedupe, hourly budget, `sudo` confined to a sanitised row.
* **`is_approval` encodes separation of duties** — a "not an approval" row is one
  where requester and approver are the same employee (or no approver at all);
  this is the same rule later enforced by `lr.audit.event._compute_is_compliant`.
* **Failures never cascade into the sale** — the client queue drops what it cannot
  deliver after 5 attempts, and server-side audit mirroring returns empty when the
  audit catalogue lacks a kind instead of raising.

---

## 11. Related pages

* [la_recaida_pos_ops_addon](../la_recaida_pos_ops_addon.md) — addon overview
* [Order Lifecycle](la_recaida_pos_ops_addon_order_lifecycle.md) — `pos.order`/`pos.order.line` fields and order-type rules
* [Table Service](la_recaida_pos_ops_addon_table_service.md) — reservations and floor state (producers of table/reservation operations)
* [Split Check](la_recaida_pos_ops_addon_split_check.md) — split/combine/undo (producers of split operations and idempotency uuids)
* [la_recaida_audit_addon](../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon.md) — immutable audit events built from these operations
* [la_recaida_employees_addon](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon.md) — capabilities, actor resolution and PIN approvals
* [la_recaida_branding_addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md) — the notice presenter that feeds `notice_log.js`
* [Container Deployment and Bootstrap](../../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md) — how the addon is mounted and upgraded
