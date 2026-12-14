# Order & Session Signals (`pos_audit_operational_capture_order_session_signals`)

Server-side **signal layer** of the La Recaída audit addon. Three model extensions
(`pos.order`, `pos.order.line`, `pos.session`) watch the native POS flow and translate
operational facts into immutable `lr.audit.event` records:

* **tips** — edited or deleted after payment,
* **queue / offline** — orders that reached the server late, from a device with a
  skewed clock, or duplicated by a retry,
* **session close** — cash over/short when a session is closed from the POS.

The layer is *capture only*: it never validates permissions and never blocks a sale, a
payment or a session close. If the audit catalog is incomplete or an event cannot be
written, the POS flow continues. Enforcement lives in the
[operation bridge](pos_audit_operational_capture_operation_bridge.md) and in the
employee/POS guards documented outside this addon.

---

## 1. Position inside the system

```mermaid
flowchart TB
    subgraph POS["Native POS flow (Odoo 20 + La Recaida addons)"]
        O["pos.order write/create"]
        OL["pos.order.line write/unlink"]
        S["pos.session close_session_from_ui"]
        CRON["ir.cron hourly: _lr_audit_scan_offline"]
    end

    subgraph SIG["This module: order & session signals"]
        PO["PosOrder extension"]
        POL["PosOrderLine extension"]
        PS["PosSession extension"]
    end

    subgraph EV["lr.audit.event (immutable, hash chained)"]
        LOG["_lr_log(kind_code, ...)"]
    end

    subgraph CONS["Consumers"]
        REP["lr.audit.report (offline / tips / exceptions)"]
        REV["lr.audit.review (daily checklist)"]
        PAN["pos.config.lr_audit_panel (POS console tab)"]
    end

    O --> PO
    OL --> POL
    S --> PS
    CRON --> PO
    PO --> LOG
    POL --> LOG
    PS --> LOG
    LOG --> REP
    LOG --> REV
    LOG --> PAN
```

| Component | File | Role |
|---|---|---|
| `PosOrder` | `extra-addons/la_recaida_audit/models/pos_order.py` | Offline/queue computed flags, hourly anomaly scanner, `tip_amount` change capture |
| `PosOrderLine` | `extra-addons/la_recaida_audit/models/pos_order_line.py` | Tip-line identification, KDS duration metrics, tip edit/removal capture |
| `PosSession` | `extra-addons/la_recaida_audit/models/pos_session.py` | Live cash reconciliation fields, non-stored search filter, `drawer_difference` on close |

Related pages: [POS Audit Operational Capture](../pos_audit_operational_capture.md) (parent),
[operation bridge](pos_audit_operational_capture_operation_bridge.md),
[POS config panel](pos_audit_operational_capture_pos_config_panel.md),
[taxonomy & events](../audit_taxonomy_and_events.md),
[reporting & review](../audit_reporting_and_review.md).

---

## 2. Constants and capture windows

All three files work with the same money-truth window (`PAID_STATES`) and explicit
thresholds; nothing is hidden in configuration.

| Constant | File | Value | Meaning |
|---|---|---|---|
| `PAID_STATES` | `pos_order.py`, `pos_order_line.py` | `("paid", "done", "invoiced")` | An order in these states is "already charged": editing its tip is an audit event |
| `PAID_STATES` | `pos_session.py` | `("paid", "done")` | Orders counted in the session reconciliation (see §6 and the note in §9) |
| `TIP_DEDUPE_SECONDS` | `pos_order.py` | `5` | Window used to avoid logging the same tip edit twice |
| `SYNC_LAG_THRESHOLD_MINUTES` | `pos_order.py` | `5.0` | Lag above which an order is "synced late" |
| `OFFLINE_SCAN_DAYS` | `pos_order.py` | `2` | Look-back window of the hourly scanner ("older log is already sealed") |

Event kinds are declared in `extra-addons/la_recaida_audit/data/lr_audit_kind_data.xml`
(`noupdate="1"`), which fixes severity, `needs_money` and `requires_approver` for each
code used here:

| Code | Severity | Money | Requires approver | Emitted by |
|---|---|---|---|---|
| `tip_edited` | warn | yes | no | order / order line |
| `tip_removed` | critical | yes | yes | order line `unlink` |
| `offline_sync_late` | warn | yes | no | hourly scanner |
| `offline_clock_skew` | warn | no | no | hourly scanner |
| `offline_duplicate` | critical | yes | yes | hourly scanner |
| `drawer_difference` | critical | yes | yes | session close (and cash drawer bridge) |

---

## 3. Event creation contract

Every signal ends in `lr.audit.event._lr_log(kind_code, **vals)`, implemented in
`extra-addons/la_recaida_audit/models/lr_audit_event.py`. Properties relied upon here:

* **Fail-soft.** If the kind code is missing from the catalog, `_lr_log` returns an empty
  recordset instead of raising — a broken catalog cannot break a sale.
* **Append-only.** `write()` and `unlink()` on `lr.audit.event` raise `AccessError`;
  the record is sealed with a SHA-256 chain (`hash_prev` → `hash_self`) whose head lives
  on `res.company.lr_audit_head_hash`, giving tamper-evident sequencing per company.
* **Defaults injected by the logger.** `company_id` (current company),
  `occurred_at` (now, unless the caller passes the real event time), `user_id`
  (current user), `currency_id` (company currency).
* **sudo.** Signals write events with `sudo()` because a POS cashier has no create
  rights on the audit log.

See [taxonomy & events](../audit_taxonomy_and_events.md) for the full event model and
[company audit settings](../company_audit_settings.md) for retention and delivery.

---

## 4. Tip signals (`pos.order` + `pos.order.line`)

### 4.1 How a tip is identified

In this deployment the tip is **a POS order line of the configured tip product**, not
`pos.order.tip_amount` (which the core does not fill):

```python
# pos_order_line.py
lr_is_tip = fields.Boolean(
    compute="_compute_lr_is_tip", store=True, index=True,
)
# depends on: product_id, order_id.config_id.tip_product_id,
#             order_id.config_id.iface_tipproduct
```

The flag is stored and indexed so the report, the panel and the reconciliation can
aggregate tips by period, POS, session and employee without recomputing per line. Three
stored related fields exist for exactly that purpose:

| Field | Related to | Used for |
|---|---|---|
| `lr_employee_id` | `order_id.employee_id` | tips per employee in `lr.audit.report` |
| `lr_order_date` | `order_id.date_order` | period filtering of tip lines |
| `lr_session_id` | `order_id.session_id` | session tip total (`PosSession.lr_audit_tip_total`) |

### 4.2 Capture on edit

```mermaid
sequenceDiagram
    autonumber
    participant POS as POS client
    participant Line as pos.order.line.write
    participant Ord as pos.order.write
    participant Ev as lr.audit.event

    POS->>Line: write qty / price_unit on tip line
    Line->>Line: snapshot (total, qty, price) for lr_is_tip lines
    Line->>Line: super().write(vals)
    Line->>Ev: _lr_log("tip_edited", amount=delta, prev/new JSON)
    POS->>Ord: write tip_amount (order total)
    Ord->>Ord: snapshot (tip_amount, is_tipped)
    Ord->>Ord: super().write(vals)
    Ord->>Ev: search tip_edited for this order in last 5 s
    Ev-->>Ord: 1 event already exists -> skip
```

Both hooks follow the same shape:

1. snapshot the previous values **before** `super()`;
2. call `super()`;
3. if the order is already charged (`state in PAID_STATES`) and was tipped, compute the
   rounded delta of the tip amount in company currency;
4. skip a zero delta;
5. log the event with `prev_value` / `new_value` as JSON.

Differences between the two:

| | `pos.order.line.write` | `pos.order.write` |
|---|---|---|
| Tracked fields | `price_unit`, `qty` | `tip_amount` |
| Delta source | `price_subtotal_incl` | `tip_amount` |
| Guard | `order.is_tipped` and paid | `was_tipped` and paid |
| `line_id` on the event | yes | no |
| Duplicate protection | none (it is the primary writer) | skips if a `tip_edited` event exists for the order within `TIP_DEDUPE_SECONDS` |

**Why the dedupe.** The POS writes the tip line first and the order total afterwards, so
the line hook emits the event and the order hook finds it inside the 5-second window and
does nothing. The reverse write order would produce two events (the line hook performs no
dedupe) — see §9.

### 4.3 Capture on removal

`pos.order.line.unlink()` freezes a snapshot of every tip line that belongs to a charged,
tipped order **before** calling `super().unlink()`, then emits `tip_removed` per victim
with amount, currency, employee, session, POS and company taken from the snapshot (the
line no longer exists at that point). Because `tip_removed` requires an approver in the
catalog and the event carries none, it lands in the daily review checklist as
"missing approver" — that is the intended way of surfacing a silent tip deletion.

### 4.4 KDS duration metrics (reporting, no events)

`pos.order.line` also derives three stored durations from KDS timestamps owned by
[la_recaida_kds](../../../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md)
(`kds_sent_at`, `kds_started_at`, `kds_ready_at`, `kds_done_at`):

| Field | Span | Digits |
|---|---|---|
| `lr_audit_kds_wait_minutes` | sent → started | `(10, 2)` |
| `lr_audit_kds_prep_minutes` | started → ready | `(10, 2)` |
| `lr_audit_kds_total_minutes` | sent → done | `(10, 2)` |

`_lr_minutes_between(start, end)` returns `0.0` when either mark is missing or the order
of the marks is inverted, so partially progressed lines never produce negative service
times. These fields emit no events; they are queried by dashboards and exports.

---

## 5. Queue / offline signals (`pos.order`)

### 5.1 Detection without a queue table

There is no local-queue table: the trace of an offline order is the gap between the
**device clock** (`date_order`, written by the client) and **server arrival**
(`create_date`). Three fields expose that:

| Field | Compute | Semantics |
|---|---|---|
| `lr_audit_sync_lag_minutes` | stored, depends `date_order`, `create_date` | `max(0, create_date − date_order)` in minutes, `digits=(12, 1)` |
| `lr_audit_offline` | stored, same depends | `lag > SYNC_LAG_THRESHOLD_MINUTES` |
| `lr_audit_clock_skew` | **not** stored, same depends | `date_order > now + 1 min` — the device clock ran ahead |

`lr_audit_clock_skew` deliberately ignores a legitimate late payment (a table charged
hours after being opened is *not* skew) because it compares against **now**, not against
`create_date`.

The stored flags are consumed directly by `lr.audit.report._lr_offline_data()`, which
reports late count and amount, max/avg lag, skew count and duplicated UUIDs for the
selected period.

### 5.2 Hourly scanner

`PosOrder._lr_audit_scan_offline()` is wired to the cron
`cron_lr_audit_offline_scan` in `extra-addons/la_recaida_audit/data/ir_cron_data.xml`
(`interval_number = 1`, `interval_type = hours`).

```mermaid
flowchart TD
    A["start: orders with create_date >= now - 2 days"] --> B["count order.uuid occurrences in the window"]
    B --> C{"next order"}
    C --> D["raw lag = (create_date - date_order) minutes"]
    D --> E{"raw lag > 5 min?"}
    E -->|yes| F["code = offline_sync_late"]
    E -->|no| G{"date_order > now + 1 min?"}
    G -->|yes| H["code = offline_clock_skew"]
    G -->|no| I{"same uuid seen more than once?"}
    I -->|yes| J["code = offline_duplicate"]
    I -->|no| C
    F --> K{"event already exists for order + kind?"}
    H --> K
    J --> K
    K -->|yes| C
    K -->|no| L["_lr_log(code, prev_value = date_order, new_value = create_date, lag, uuid)"]
    L --> C
```

Design points:

* **Short window, one event per (order, kind).** The scanner re-reads only the last
  `OFFLINE_SCAN_DAYS` days and skips any order that already has an event of that kind,
  so an hourly run cannot inflate the log.
* **Lag is recomputed from raw data.** A stored compute may predate the moment
  `create_date` was fixed; the scanner therefore recomputes `create_date − date_order`
  from the database values.
* **Mutually exclusive classification.** The `elif` chain means one pass assigns at most
  one code per order (late wins over skew, skew wins over duplicate); the duplicate check
  is the fallback for retries that arrived on time.
* **Evidence payload.** `prev_value` carries `date_order`, `new_value` carries
  `create_date`, the rounded lag and the `uuid`, and the note text quantifies the delay.
* Return value: number of events created (useful for tests and cron logs).

---

## 6. Session cash reconciliation (`pos.session`)

`PosSession` extends the audit view of a session with live money totals. All fields are
**computed and not stored on purpose**: a stale audit report is worse than a slow one,
and each compute resolves with batched `_read_group` calls.

```
lr_audit_order_total   = Σ pos.order.amount_total   (state in paid, done)
lr_audit_payment_total = Σ pos.payment.amount        (all payments of the session)
lr_audit_change_total  = −(Σ pos.payment.amount where amount < 0)
lr_audit_tax_total     = Σ pos.order.amount_tax
lr_audit_tip_total     = Σ pos.order.line.price_subtotal_incl where lr_is_tip and lr_session_id = session
lr_audit_difference    = lr_audit_payment_total − lr_audit_order_total
lr_audit_balanced      = currency.is_zero(lr_audit_difference)
```

`lr_audit_difference` is the invariant **I2** (Σ payments = total orders): a non-zero
value is a finding, not a rounding artefact — everything is rounded through
`currency.round()` and the balance check uses `currency.is_zero()`.

Because the difference is not a SQL column, the list filter is a Python-side search:
`_search_lr_audit_difference(operator, value)` accepts `=` / `!=`, walks the visible
sessions and returns `[("id", "in", matching_ids)]`; any other operator returns
`NotImplemented` so the ORM raises instead of silently ignoring the filter.

---

## 7. Session close signal

### 7.1 Flow

`PosSession.close_session_from_ui(payment_method_closing)` is overridden to leave a
`drawer_difference` event for the cash over/short of the closing count, without touching
any accounting move (the core still creates the statement entry).

```mermaid
sequenceDiagram
    autonumber
    participant UI as POS closing dialog
    participant S as pos.session.close_session_from_ui
    participant Cfg as pos.config
    participant Core as super()
    participant Ev as lr.audit.event

    UI->>S: payment_method_closing dict (method id -> counted)
    S->>Cfg: _get_cash_payment_method()
    Cfg-->>S: cash payment method or empty
    S->>S: expected = bank_statement_id.balance_end or config._get_opening_balance()
    S->>S: remember was_closed = state == "closed"
    S->>Core: close_session_from_ui(...)
    Core-->>S: result
    S->>S: abort if no cash method, already closed, status falsy, or state != closed
    S->>S: counted = dict[cash_pm.id] (accepts str or int key), cast to float
    S->>S: difference = round(counted - expected)
    S->>S: abort if difference is zero
    S->>Ev: search drawer_difference with origin = session_close (retry guard)
    Ev-->>S: none found
    S->>Ev: _lr_log("drawer_difference", amount, origin = session_close, new_value = esperado/contado)
```

### 7.2 Design points

* **Idempotent.** The pre-check on `(session_id, drawer_difference, origin = "session_close")`
  prevents a duplicate when the POS retries the call after a network cut.
* **Only on a real transition.** It aborts when the session was already closed, when the
  core reports a falsy `status`, or when the state did not reach `closed` — so a rejected
  close leaves no misleading evidence.
* **Two independent sources, one kind.** Cash-drawer closes emit `drawer_difference` too
  (see [operation bridge](pos_audit_operational_capture_operation_bridge.md)); the
  `origin = "session_close"` marker keeps the dedupe scopes apart.
* **Actor resolution is defensive.** It prefers `self._lr_closing_actor()` (defined by
  `la_recaida_employees`, which resolves the cashier who authenticated in *this* session)
  and falls back to `hr.employee._lr_actor_employee()` when that helper is absent. The
  `hasattr` guard makes the module usable without the workforce addon.
* **Intentionally non-compliant.** `drawer_difference` requires an approver in the
  catalog and the event carries none, so `missing_approver` is `True`; the note states
  *"Sin una segunda persona que autorice el cierre."* The event therefore shows up in the
  daily review checklist generated by `lr.audit.review._cron_generate_reviews()`.

---

## 8. Dependencies

```mermaid
flowchart LR
    subgraph UP["Upstream (fields & helpers this module consumes)"]
        KDS["la_recaida_kds: kds_sent_at / started / ready / done"]
        EMP["la_recaida_employees: logged_employee_ids, _lr_actor_employee, _lr_closing_actor"]
        OPS["la_recaida_pos_ops: lr.pos.operation, lr_split_* , table_id"]
        ADM["la_recaida_pos_admin: lr.pos.cash.drawer, deposit fields"]
        CORE["point_of_sale: pos.order, pos.payment, pos.session"]
    end

    subgraph ME["order & session signals"]
        SIG["PosOrder / PosOrderLine / PosSession"]
    end

    subgraph DOWN["Downstream consumers"]
        EVT["lr.audit.event"]
        RPT["lr.audit.report"]
        RVW["lr.audit.review"]
        PNL["pos.config.lr_audit_panel"]
    end

    KDS --> SIG
    EMP --> SIG
    OPS --> SIG
    ADM --> SIG
    CORE --> SIG
    SIG --> EVT
    EVT --> RPT
    EVT --> RVW
    EVT --> PNL
```

* Module dependency list (`extra-addons/la_recaida_audit/__manifest__.py`): `point_of_sale`,
  `pos_hr`, `auditlog`, `la_recaida_branding`, `la_recaida_pos_ops`,
  `la_recaida_pos_admin`, `la_recaida_employees`, `la_recaida_kds`,
  `la_recaida_inventory`.
* `pos.config._get_cash_payment_method()` / `_get_opening_balance()` are POS config
  helpers provided elsewhere in the addon set; they are only called when a cash payment
  method exists.
* The technical audit trail of record changes (`auditlog`) is a separate addon — see
  [auditlog addon](../../auditlog_addon.md). This page covers the *business* event log.

---

## 9. Known limits and review notes

These are deliberate trade-offs or edge cases worth knowing when extending the module:

1. **Tip dedupe is one-directional.** The 5-second window is checked only by
   `PosOrder.write`. If a client ever writes the order total before the line, two
   `tip_edited` events are produced for the same edit.
2. **Session reconciliation state window.** `PosSession.PAID_STATES` contains
   `("paid", "done")` while the order/line modules use `("paid", "done", "invoiced")`.
   Payments are summed without a state filter, so an order left in `invoiced` would
   contribute to `lr_audit_payment_total` but not to `lr_audit_order_total`, showing a
   false `lr_audit_difference`. Align the tuples if that state is used in practice.
3. **`_search_lr_audit_difference` does not scale.** It resolves in Python over
   `self.search([])`; on large databases prefer reading `lr_audit_difference` per record.
4. **Non-stored reconciliation.** Every read of the session audited fields re-runs the
   `_read_group` batches; acceptable for a manager console, not for bulk list exports.
5. **Scanner assumptions.** `_lr_audit_scan_offline()` compares `order.date_order`
   directly in the skew branch; an order with no `date_order` would raise. The scanner
   also only inspects `create_date` within `OFFLINE_SCAN_DAYS`, so an older anomaly must
   be found through `lr.audit.report._lr_offline_data()` instead.
6. **`close_session_from_ui` needs the counted amount in the payload.** If the client
   omits the cash method key, no event is written (the session still closes).
7. **Approver-less events are the norm here.** `tip_removed`, `offline_duplicate` and the
   session-close `drawer_difference` will always report `missing_approver = True`; that
   is how they reach the daily review, not a bug.

---

## 10. Adding a new signal

1. Declare the kind in `extra-addons/la_recaida_audit/data/lr_audit_kind_data.xml`
   (`code`, `name`, `severity`, `needs_money`, `requires_reason`, `requires_approver`,
   `sequence`). Without the record, `_lr_log` silently returns empty.
2. Snapshot the previous state **before** `super()` and emit **after**, as done in the
   tip hooks; keep the payload JSON-serialisable in `prev_value` / `new_value`.
3. Guard on `state in PAID_STATES` when the signal only makes sense on charged orders,
   and round money through `order.currency_id.round(...)` before comparing.
4. Add an explicit idempotency guard (a `search_count` on the entity + kind code, as in
   the scanner and the session close) if the entry point can be retried.
5. Never raise: the POS must keep working even if the audit log fails.

---

## 11. References

**In this repository**
- `extra-addons/la_recaida_audit/models/pos_order.py`, `pos_order_line.py`, `pos_session.py`
  — the three components documented here.
- `extra-addons/la_recaida_audit/models/lr_audit_event.py` — `_lr_log`, hash chain,
  compliance computes.
- `extra-addons/la_recaida_audit/models/lr_audit_report.py` — `_lr_offline_data()`,
  `_lr_data()` (consumes `lr_is_tip`, `lr_session_id`), exports.
- `extra-addons/la_recaida_audit/models/lr_audit_review.py` — daily checklist consuming
  the `critical`/`warn` events created here.
- `extra-addons/la_recaida_audit/data/ir_cron_data.xml` — `cron_lr_audit_offline_scan`
  (hourly), `cron_lr_audit_review` (daily), `cron_lr_audit_delivery` (daily).
- `extra-addons/la_recaida_audit/data/lr_audit_kind_data.xml` — kind catalog.
- `extra-addons/la_recaida_audit/__manifest__.py` — dependencies and assets.

**Related documentation pages**
- [POS Audit Operational Capture](../pos_audit_operational_capture.md)
- [Operation bridge](pos_audit_operational_capture_operation_bridge.md) — operations →
  events, cash drawer, PIN failures.
- [POS config panel](pos_audit_operational_capture_pos_config_panel.md) — thresholds,
  retention, panel/export endpoints reading these signals.
- [Taxonomy & events](../audit_taxonomy_and_events.md) ·
  [Reporting & review](../audit_reporting_and_review.md) ·
  [Company audit settings](../company_audit_settings.md) ·
  [Audit POS UI assets](../audit_pos_ui_assets.md)
- [La Recaída audit addon](../../la_recaida_audit_addon.md) ·
  [Audit & QA module](../../../audit_compliance_and_quality_assurance.md) ·
  [QA and audit](../../qa_and_audit.md)
- [POS employee operations](../../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon/pos_employee_operations.md) ·
  [POS admin core models](../../../pos_administration_and_configuration/la_recaida_pos_admin_addon/pos_admin_core_models.md) ·
  [La Recaída KDS addon](../../../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md) ·
  [POS ops addon](../../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md)
