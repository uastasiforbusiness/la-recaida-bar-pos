# Order and Tip Forensics (`pos_order.py`, `pos_order_line.py`)

Forensic extensions of `pos.order` and `pos.order.line` inside the
`la_recaida_audit` add-on. This sub-module answers three questions that the
POS core does not answer on its own:

1. **Did this order travel through the local POS queue?** — measured as the gap
   between the device clock (`date_order`) and the server arrival
   (`create_date`), plus clock skew and duplicate UUID detection.
2. **Was a tip touched after the payment was closed?** — detected by comparing
   the tip line (a product, not `pos.order.tip_amount`) before and after any
   `write()`/`unlink()`.
3. **How long did the kitchen/bar take?** — stored minutes derived from the KDS
   timestamps.

All three feed the immutable `lr.audit.event` ledger, so the evidence ends up
hashed into the per-company chain described in
[audit_catalog_and_events.md](../audit_catalog_and_events.md).

---

## 1. Architectural position

This module sits on the **write path of the POS models**: it does not own a
model, a menu or a controller. It adds stored/computed fields and wraps
`write()` / `unlink()` to emit audit events.

```mermaid
flowchart TB
    subgraph POS["POS models (Odoo core)"]
        ORD["pos.order"]
        LINE["pos.order.line"]
    end

    subgraph FOR["Order and tip forensics (this module)"]
        F1["_compute_lr_audit_offline"]
        F2["_compute_lr_audit_clock_skew"]
        F3["_lr_audit_scan_offline (cron)"]
        W1["PosOrder.write (tip_amount)"]
        F4["_compute_lr_is_tip"]
        W2["PosOrderLine.write (price_unit/qty)"]
        U1["PosOrderLine.unlink"]
        F5["_compute_lr_audit_kds_minutes"]
    end

    subgraph KINDS["Catalog: lr.audit.kind codes"]
        K1["offline_sync_late"]
        K2["offline_clock_skew"]
        K3["offline_duplicate"]
        K4["tip_edited"]
        K5["tip_removed"]
    end

    EV["lr.audit.event (immutable, hash-chained)"]
    KDS["la_recaida_kds: kds_sent_at / started / ready / done"]
    REP["lr.audit.report._lr_offline_data"]
    PANEL["pos.config.lr_audit_panel (POS console)"]
    SESS["pos.session reconciliation (lr_is_tip sums)"]

    ORD --> F1
    ORD --> F2
    ORD --> W1
    LINE --> F4
    LINE --> W2
    LINE --> U1
    LINE --> F5
    KDS --> LINE
    KDS --> F5

    F3 --> K1
    F3 --> K2
    F3 --> K3
    W1 --> K4
    W2 --> K4
    U1 --> K5

    K1 --> EV
    K2 --> EV
    K3 --> EV
    K4 --> EV
    K5 --> EV

    F1 --> REP
    F2 --> REP
    F4 --> SESS
    F4 --> REP
    F1 --> PANEL
```

Related pages:

- [pos_audit_integration.md](../pos_audit_integration.md) — parent module overview.
- [pos_audit_integration_operation_events.md](pos_audit_integration_operation_events.md) — the `lr.pos.operation` → event bridge and `pos.session` closing events (sibling sub-module).
- [pos_audit_integration_console_and_exports.md](pos_audit_integration_console_and_exports.md) — the `pos.config` panel/export surface (sibling sub-module).

---

## 2. `pos.order` — offline / sync forensics

`extra-addons/la_recaida_audit/models/pos_order.py`

### 2.1 Fields

| Field | Type | Stored | Purpose |
|---|---|---|---|
| `lr_audit_sync_lag_minutes` | Float, digits `(12,1)` | yes (computed) | Minutes between `date_order` (device) and `create_date` (server arrival). Clamped at `0.0` for negative values so a lead — not a lag — is reported as zero. |
| `lr_audit_offline` | Boolean | yes (computed) | `lag > SYNC_LAG_THRESHOLD_MINUTES` (5.0). Order went through the local POS queue. |
| `lr_audit_clock_skew` | Boolean | **no** (computed) | `date_order > now + 1 min`: the device clock ran ahead. Deliberately **not** stored: it is time-relative. |

Module constants driving the behaviour:

| Constant | Value | Meaning |
|---|---|---|
| `PAID_STATES` | `("paid","done","invoiced")` | States in which an order counts as charged. |
| `TIP_DEDUPE_SECONDS` | `5` | Window in which a second `tip_edited` event for the same order is suppressed. |
| `SYNC_LAG_THRESHOLD_MINUTES` | `5.0` | Lag above which an order is considered late. |
| `OFFLINE_SCAN_DAYS` | `2` | Look-back window of the hourly scan. |

### 2.2 Why `create_date − date_order` is the queue trace

The POS keeps no local queue table on the server, so the only surviving trace of
an offline sale is the timestamp pair. `date_order` is written by the device at
the moment of sale; `create_date` is stamped by the server when the order is
finally accepted. A positive, large difference means the ticket waited in the
browser queue (no network, or offline mode).

Because `date_order` may legitimately be **later** than `create_date` in one
scenario — a table opened hours ago and charged now, where `create_date` is the
server arrival of the charge — the skew computation only flags *future*
timestamps (`> now + 1 min`), never a past one. The inline help text encodes
this distinction explicitly.

### 2.3 Hourly scan: `_lr_audit_scan_offline()`

Wired as cron **`cron_lr_audit_offline_scan`** (`extra-addons/la_recaida_audit/data/ir_cron_data.xml`,
interval 1 hour, `model._lr_audit_scan_offline()`).

```mermaid
flowchart TD
    A["cron: model._lr_audit_scan_offline()"] --> B["search pos.order, create_date >= now - 2 days (sudo)"]
    B --> C["build uuid_count: multiplicity per order.uuid"]
    C --> D{"iterate orders"}
    D --> E["raw_lag = (create_date - date_order) / 60"]
    E --> F{"raw_lag > 5 min?"}
    F -->|yes| G["code = offline_sync_late"]
    F -->|no| H{"date_order > now + 1 min?"}
    H -->|yes| I["code = offline_clock_skew"]
    H -->|no| J{"uuid_count[uuid] > 1?"}
    J -->|yes| K["code = offline_duplicate"]
    J -->|no| D
    G --> L{"event already exists for (order, code)?"}
    I --> L
    K --> L
    L -->|yes| D
    L -->|no| M["lr.audit.event._lr_log(code, ...)"]
    M --> N["created += 1"]
    N --> D
```

Design notes visible in the code:

- **Recomputed from raw data.** The lag is recalculated from
  `create_date`/`date_order` instead of reading the stored
  `lr_audit_sync_lag_minutes`, because a stored computed value could predate the
  moment `create_date` was fixed on the record.
- **One event per order and kind.** The guard
  `Event.search_count([("order_id","=",id), ("kind_id.code","=",code)])` makes
  the cron idempotent, so running it hourly never inflates the ledger.
- **Short window.** `OFFLINE_SCAN_DAYS = 2` stops the scan from revisiting
  periods whose evidence has already been reviewed and sealed.
- **Classification precedence.** `late` wins over `skew`, which wins over
  `duplicate`, so each order produces at most one finding per pass.
- **Both raw values are preserved.** `prev_value` stores the device timestamp;
  `new_value` stores `create_date`, `lag_minutes` and `uuid` — everything needed
  to re-derive the finding later.
- **Amount attached.** `amount=order.amount_total`, matching
  `needs_money=True` on `offline_sync_late` and `offline_duplicate`.

### 2.4 Catalog codes emitted

Defined in `extra-addons/la_recaida_audit/data/lr_audit_kind_data.xml`
(`noupdate="1"`):

| Code | Severity | Requires approver | Emitted by |
|---|---|---|---|
| `offline_sync_late` | warn | no | hourly cron |
| `offline_clock_skew` | warn | no | hourly cron |
| `offline_duplicate` | **critical** | **yes** | hourly cron |

`offline_duplicate` is the double-charge finding: it demands a distinct
approver, so an untouched occurrence stays `missing_approver=True` and shows up
in the exception reports.

---

## 3. Tip forensics

### 3.1 The tip is a product line, not a header field

`PosOrderLine.lr_is_tip` encodes the central modelling assumption:

> The tip is a **line of the product configured on the POS**
> (`pos.config.tip_product_id`) when `iface_tipproduct` is on — **not**
> `pos.order.tip_amount`, which the core does not populate.

```mermaid
flowchart LR
    A["line.order_id.config_id"] --> B{"iface_tipproduct?"}
    B -->|no| X["lr_is_tip = False"]
    B -->|yes| C{"tip_product_id set?"}
    C -->|no| X
    C -->|yes| D{"line.product_id == tip_product_id?"}
    D -->|no| X
    D -->|yes| Y["lr_is_tip = True"]
```

`lr_is_tip` is stored and indexed, which is what makes the tip reports cheap.
The consequence is a documented **gap**: `lr.audit.report._lr_payroll_gap()`
compares tips found in lines (`lr_is_tip`) against
`pos.order.tip_amount`, and reports the difference as `tip_gap`. Any nonzero gap
means a client populated the header field instead of using the tip product, and
`lr.audit.report` surfaces it in both CSV and PDF exports.

### 3.2 Additional stored helpers on `pos.order.line`

| Field | Kind | Why it exists |
|---|---|---|
| `lr_is_tip` | computed, stored, indexed | Tip filter for all reports. |
| `lr_employee_id` | related `order_id.employee_id`, stored, indexed | Tips per employee without a join at report time. |
| `lr_order_date` | related `order_id.date_order`, stored, indexed | Period filter on lines (the report groups on `lr_order_date`). |
| `lr_session_id` | related `order_id.session_id`, stored, indexed | Ties tips to a shift; used by `pos.session._compute_lr_audit_reconciliation` for `lr_audit_tip_total`. |

### 3.3 Detecting a tip edited after payment

Two symmetric hooks exist, because the POS writes the **line first and then the
header total**:

```mermaid
sequenceDiagram
    participant UI as POS client
    participant L as pos.order.line
    participant O as pos.order
    participant E as lr.audit.event

    UI->>L: write price_unit / qty
    L->>L: snapshot lr_is_tip lines (subtotal, qty, price_unit)
    L->>L: super().write(vals)
    L->>L: guard: lr_is_tip AND order.state in PAID_STATES AND order.is_tipped
    L->>E: _lr_log("tip_edited", amount=delta, prev/new with qty+price+total)
    UI->>O: write tip_amount
    O->>O: snapshot (tip_amount, is_tipped)
    O->>O: super().write(vals)
    O->>E: search_count tip_edited for order in last 5 s
    alt recent event exists
        E-->>O: skip (dedupe)
    else no recent event
        O->>E: _lr_log("tip_edited", amount=delta, prev/new with tip_amount)
    end
```

Rules shared by both hooks:

- **Snapshot before, compare after.** `write()` captures `(tip_amount, is_tipped)`
  on the order and `(price_subtotal_incl, qty, price_unit)` on the line *before*
  delegating to `super()`, so delta is computed on real before/after values.
- **Only post-payment changes count.** The order must already be `is_tipped`
  and in `PAID_STATES`; a tip added during normal checkout produces no event.
- **Zero deltas are dropped.** `if not delta: continue` — the currency rounding
  happens *before* the check, so a sub-cent change is silenced.
- **`TIP_DEDUPE_SECONDS = 5`.** The header hook asks the ledger whether a
  `tip_edited` event for this order was created in the last 5 seconds; if the
  line hook already fired, it stays quiet. This is the only cross-hook
  coordination and it is deliberately time-based rather than flag-based, because
  the two writes happen in separate RPCs.

### 3.4 Detecting a deleted tip

`PosOrderLine.unlink()` collects the victims **before** calling `super().unlink()`,
because after deletion the tip amounts and the parent order reference are gone:

```mermaid
flowchart TD
    A["unlink() on pos.order.line"] --> B["collect victims: lr_is_tip AND order.state paid/done/invoiced AND order.is_tipped AND order.exists()"]
    B --> C["super().unlink()"]
    C --> D{"for each victim"}
    D --> E["_lr_log('tip_removed', amount=price_subtotal_incl, ...)"]
```

The order of operations matters: `order.exists()` is evaluated pre-unlink, since
cascade deletion of the order would take the tip line with it. `tip_removed` is
`critical` and requires an approver, so removing a tip after close always lands
in the exception list unless a second person authorises it.

---

## 4. KDS timing (read-only forensics)

Three stored floats expose kitchen/bar service times without introducing any new
timestamp fields; the sources belong to
[la_recaida_kds_addon.md](../../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md)
(`kds_sent_at`, `kds_started_at`, `kds_ready_at`, `kds_done_at`).

| Field | Pair | Meaning |
|---|---|---|
| `lr_audit_kds_wait_minutes` | `kds_sent_at → kds_started_at` | Queue time before the station picked the ticket up. |
| `lr_audit_kds_prep_minutes` | `kds_started_at → kds_ready_at` | Active preparation. |
| `lr_audit_kds_total_minutes` | `kds_sent_at → kds_done_at` | End-to-end including delivery. |

`_lr_minutes_between(start, end)` returns `0.0` when either mark is missing **or
when `end < start`** — a negative span is treated as "not measured", never as a
negative duration, so the sums in reports stay meaningful. Values are rounded to
2 decimals.

---

## 5. Failure-safety and compliance properties

| Property | Mechanism |
|---|---|
| **Never blocks the sale** | All events go through `lr.audit.event._lr_log()`, which returns an empty recordset when the kind code is absent from the catalog. A missing catalog therefore cannot break a charge. |
| **No silent duplicate evidence** | The offline scan dedupes by `(order_id, kind_id.code)`; the tip path dedupes by a 5-second window on `tip_edited`. |
| **Events are immutable** | `lr.audit.event.write()` and `.unlink()` raise `AccessError`; sealing happens in `create()` via a per-company hash chain keyed on `res.company.lr_audit_head_hash`. |
| **Retention** | `retention_until` is stamped at creation from `pos.config.lr_audit_retention_years` (minimum enforced: 5 years, checked by a SQL constraint and a Python `@api.constrains`). |
| **Evidence only, never authority** | This module performs **no** permission validation and **no** blocking: authorisation already lives in `la_recaida_employees` / `la_recaida_pos_ops`. It records what happened, with JSON `prev_value` / `new_value`. |

---

## 6. Downstream consumers

```mermaid
flowchart LR
    O["pos.order fields"] --> R1["lr.audit.report._lr_offline_data()"]
    O --> P1["pos.config.lr_audit_panel: offline_late, offline_max_lag, offline_skew"]
    L["pos.order.line fields"] --> S1["pos.session._compute_lr_audit_reconciliation: lr_audit_tip_total"]
    L --> R2["lr.audit.report._lr_data(): tips per employee"]
    L --> P2["pos.config.lr_audit_panel: tips KPI"]
    L --> G1["lr.audit.report._lr_payroll_gap(): tip_lines / tip_reported / tip_gap"]
    K["KDS minute fields"] --> R3["per-line service-time analysis"]
```

- `lr.audit.report._lr_offline_data()` re-reads `lr_audit_offline`,
  `lr_audit_clock_skew` and `lr_audit_sync_lag_minutes`, and re-counts UUID
  duplicates on its own, publishing `late`, `late_amount`, `max_lag`, `avg_lag`,
  `skew`, `duplicates` and a hard-coded `threshold` of `5.0`. See
  [audit_review_reporting_and_dashboard.md](../audit_review_reporting_and_dashboard.md).
- `pos.config.lr_audit_panel()` surfaces `offline_late`, `offline_max_lag` and
  `offline_skew` in the read-only POS console. See
  [pos_audit_integration_console_and_exports.md](pos_audit_integration_console_and_exports.md).
- `pos.session.lr_audit_tip_total` groups `pos.order.line` by `lr_session_id` and
  `lr_is_tip` — the stored helpers on the line are what make that a single
  `_read_group`. See
  [pos_audit_integration_operation_events.md](pos_audit_integration_operation_events.md).

### Reporting rules that depend on this module

The audit CSV/PDF exports make two claims that rest directly on the field
definitions here:

1. **Tips are outside the taxable base.** Price on the menu is the final price
   (VAT included) and the tip is a tax-free line inside the total, so
   `revenue = total − tip` and `base = revenue − VAT`.
2. **The tip gap is a red flag, not a rounding error.** It is computed as
   `(sum of lr_is_tip lines) − (sum of pos.order.tip_amount)`.

---

## 7. Extension checklist

When adding a new forensic finding here:

1. Add the `lr.audit.kind` record in
   `extra-addons/la_recaida_audit/data/lr_audit_kind_data.xml` with the intended
   `severity`, `needs_money`, `requires_reason` and `requires_approver`.
   Remember the block is `noupdate="1"`: existing databases keep their old rows
   and need an explicit migration.
2. Emit through `self.env["lr.audit.event"]._lr_log(code, ...)`, passing
   `employee_id`, `session_id`, `config_id`, `order_id`, `amount`,
   `currency_id`, `reason_note`, `prev_value`, `new_value` and `company_id` —
   the same shape the two existing hooks use, because the report layer aggregates
   on those columns.
3. Serialise `prev_value` / `new_value` with `json.dumps`; the ledger stores them
   as free text but every existing consumer expects JSON.
4. Make the write idempotent: either a double `search_count` guard (offline scan)
   or a bounded time window (tip edit).
5. Wrap the emission so a failure cannot abort the POS write path — the ledger's
   `_lr_log` already swallows a missing catalog entry, but any extra query you add
   should be defensive.

---

## 8. Summary

| Concern | Implementation |
|---|---|
| Offline detection | `create_date − date_order` > 5 min, plus future timestamps and duplicate UUIDs |
| Scan cadence | hourly cron `cron_lr_audit_offline_scan`, 2-day window, one event per (order, kind) |
| Tip identity | `lr_is_tip` = line matches `pos.config.tip_product_id` and `iface_tipproduct` |
| Tip tampering | `write()` snapshots + delta on `pos.order` and `pos.order.line`, 5 s dedupe; `unlink()` snapshots first |
| Service times | three stored minute floats derived from KDS timestamps, negative spans normalised to zero |
| Evidence contract | all findings land in the immutable, hash-chained `lr.audit.event` ledger with JSON before/after values |
