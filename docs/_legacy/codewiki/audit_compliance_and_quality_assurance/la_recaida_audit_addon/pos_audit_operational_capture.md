# POS Audit Operational Capture

**Parent addon:** [la_recaida_audit_addon](../la_recaida_audit_addon.md)
**Addon path:** `extra-addons/la_recaida_audit/`
**Addon dependency chain (from `extra-addons/la_recaida_audit/__manifest__.py`):** `point_of_sale`, `pos_hr`, `auditlog`, `la_recaida_branding`, `la_recaida_pos_ops`, `la_recaida_pos_admin`, `la_recaida_employees`, `la_recaida_kds`, `la_recaida_inventory`

## Purpose

This module is the **operational capture layer** of the La Recaída audit addon. It converts everyday POS activity into immutable rows of `lr.audit.event` without changing the business rules it observes, and it exposes the manager-facing read/export endpoints of the POS console.

It does three things:

1. **Captures evidence** — model `write()`/`unlink()`/`log()` overrides on `pos.order`, `pos.order.line`, `pos.session`, `lr.pos.operation`, `lr.pos.cash.drawer` and `hr.employee` emit an `lr.audit.event` with the actor, approver, reason, amount and JSON snapshots of the change.
2. **Derives risk signals** — offline queue lag, device clock skew, duplicated UUIDs, post-payment tip edits and cash shortfalls are recomputed from raw timestamps, not stored in a queue table.
3. **Serves the shift panel** — `pos.config.lr_audit_panel()`, `lr_audit_export_csv()`, `lr_audit_export_pdf()` and `lr_audit_report_pin_failure()` back the POS manager console.

**Non-goals.** Permission validation is *not* reimplemented here: capability checks, PIN approval and cash-move authorization live in `la_recaida_employees` and `la_recaida_pos_ops`. This layer only preserves the evidence that those guards already produced. Taxonomies (kinds, reasons, severity) are owned by [audit_taxonomy_and_events.md](audit_taxonomy_and_events.md); aggregate reporting by [audit_reporting_and_review.md](audit_reporting_and_review.md).

## Architecture

```mermaid
flowchart TB
    subgraph POS["POS operational models (observed, never blocked)"]
        OP["lr.pos.operation<br/>void / split / override / transfer"]
        DRAWER["lr.pos.cash.drawer<br/>cash count"]
        ORDER["pos.order<br/>tip_amount, create_date, uuid"]
        LINE["pos.order.line<br/>tip line, KDS marks"]
        SESSION["pos.session<br/>close_session_from_ui"]
        EMP["hr.employee<br/>_lr_approver_from_pin"]
        CFG["pos.config<br/>thresholds + panel API"]
    end

    subgraph BRIDGE["Evidence emitters"]
        B1["_lr_audit_from_operation"]
        B2["write() state change"]
        B3["write() / unlink() tip guard"]
        B4["drawer_difference on close"]
        B5["pin_failed evidence"]
    end

    EVENT["lr.audit.event._lr_log<br/>(hash-chained, immutable)"]
    REPORT["lr.audit.report<br/>_lr_data / _lr_labor_data<br/>_lr_floor_data / _lr_inventory_data<br/>_lr_offline_data"]
    CONSOLE["POS manager console<br/>lr_audit_panel / CSV / PDF"]

    OP --> B1 --> EVENT
    DRAWER --> B2 --> EVENT
    ORDER --> B3 --> EVENT
    LINE --> B3 --> EVENT
    SESSION --> B4 --> EVENT
    EMP --> B5 --> EVENT
    CFG --> EVENT
    EVENT --> REPORT
    ORDER --> REPORT
    CFG --> CONSOLE
    REPORT --> CONSOLE
    CONSOLE -. "read-only JSON" .-> CFG
```

### Capture flow (sequence)

```mermaid
sequenceDiagram
    participant UI as POS frontend
    participant OPS as lr.pos.operation.log
    participant AUD as PosOrder/LrPosOperation (this module)
    participant EV as lr.audit.event

    UI->>OPS: log("void", source_order_id=..., reason=..., approver_id=...)
    OPS->>OPS: validate capability, set user_id/company_id, create record
    OPS-->>AUD: operation record
    AUD->>AUD: KIND_BY_OPERATION.get(operation_type)
    alt order already paid/done/invoiced
        AUD->>AUD: escalate to "void_after_payment"
    end
    AUD->>EV: _lr_log(kind_code, occurred_at, employee, approver, amount, payload)
    EV->>EV: create + _lr_seal (sha256 chain per company)
    EV-->>AUD: event recordset (or empty if kind missing)
    Note over EV: create/write/unlink overrides raise AccessError<br/>so evidence cannot be edited or deleted
```

## Core components

| File | Model | Role |
|---|---|---|
| `models/lr_pos_operation.py` | `LrPosOperation` (`_inherit = lr.pos.operation`) | Maps 16 operation types to audit kind codes and writes one event per authorized operation |
| `models/lr_pos_cash_drawer.py` | `LrPosCashDrawer` (`_inherit = lr.pos.cash.drawer`) | Emits `drawer_difference` when a drawer transitions to `closed` with a non-zero difference |
| `models/hr_employee.py` | `HrEmployee` (`_inherit = hr.employee`) | Adds `pin_failed` evidence when a supervisor PIN cannot be resolved (PIN is never stored) |
| `models/pos_order.py` | `PosOrder` (`_inherit = pos.order`) | Offline/sync-lag fields, the 2-day offline scan, post-payment `tip_edited` detection |
| `models/pos_order_line.py` | `PosOrderLine` (`_inherit = pos.order.line`) | `lr_is_tip` flag, stored tip/session/employee/date helpers, KDS minute metrics, tip edit/removal events |
| `models/pos_session.py` | `PosSession` (`_inherit = pos.session`) | Live payments-vs-orders reconciliation fields and `drawer_difference` on session close |
| `models/pos_config.py` | `PosConfig` (`_inherit = pos.config`) | Audit policy thresholds, retention, the read-only POS panel and the CSV/PDF shift exports |

## Sub-modules

| Sub-module page | Covers |
|---|---|
| [pos_audit_operational_capture_operation_bridge.md](pos_audit_operational_capture/pos_audit_operational_capture_operation_bridge.md) | `lr.pos.operation` → event bridge, cash-drawer close evidence, failed supervisor PIN evidence |
| [pos_audit_operational_capture_order_session_signals.md](pos_audit_operational_capture/pos_audit_operational_capture_order_session_signals.md) | Order/line/session overrides: tip tampering, offline queue signals, session reconciliation and close shortfall |
| [pos_audit_operational_capture_pos_config_panel.md](pos_audit_operational_capture/pos_audit_operational_capture_pos_config_panel.md) | Audit policy fields on `pos.config`, the shift panel endpoint, CSV/PDF exports, client-reported PIN failures |

## Event kind codes emitted

Every emission goes through `lr.audit.event._lr_log(kind_code, ...)`, which resolves `lr.audit.kind` by `code` + company and **returns an empty recordset if the kind is missing** — a partial catalog can never break a sale, a void or a session close.

| Kind code | Emitted by | Trigger |
|---|---|---|
| `void`, `void_after_payment` | `LrPosOperation._lr_audit_from_operation` | operation `void`; escalated when the order is `paid`/`done`/`invoiced` |
| `line_deleted_sent` | same | operation `delete_sent_line` |
| `discount_override`, `price_override`, `refund_override` | same | matching `*_override` operations |
| `cancel_order`, `cash_out`, `preset_override` | same | `cancel_override`, `cash_override`, `preset_override` |
| `table_transfer`, `check_split`, `check_merge`, `undo_split`, `move_item`, `split_item`, `transfer_server`, `abandoned_order` | same | `table_transfer`, `split_check`, `combine_check`, `undo_split`, `move_item`, `split_item`, `transfer_server`, `table_abandoned` |
| `drawer_difference` | `LrPosCashDrawer.write`, `PosSession.close_session_from_ui` | drawer closed with a difference; session closed with cash surplus/shortfall (`origin="session_close"`) |
| `tip_edited`, `tip_removed` | `PosOrder.write`, `PosOrderLine.write` / `unlink` | tip line or `tip_amount` changed or deleted on an already paid order |
| `offline_sync_late`, `offline_clock_skew`, `offline_duplicate` | `PosOrder._lr_audit_scan_offline` | `create_date − date_order > 5 min`; future `date_order`; duplicated `uuid` |
| `pin_failed` | `HrEmployee._lr_approver_from_pin`, `PosConfig.lr_audit_report_pin_failure` | server-side or client-side incorrect supervisor PIN |

The operation → kind table lives in `KIND_BY_OPERATION` in `models/lr_pos_operation.py`; the full taxonomy, severities and reason catalog are documented in [audit_taxonomy_and_events.md](audit_taxonomy_and_events.md).

## Design invariants

* **Evidence, not enforcement.** Capture helpers never validate permissions and never raise on a missing catalog entry; the guards already ran in `la_recaida_employees` / `la_recaida_pos_ops`.
* **No secrets.** PINs (and PIN hashes) are never written to events; `pin_failed` stores only the actor, POS and a fixed note.
* **Idempotent capture.** `close_session_from_ui` guards on `(session_id, drawer_difference, origin="session_close")`; the offline scan dedupes on `(order_id, kind_id.code)`; tip edits use a 5-second `TIP_DEDUPE_SECONDS` window because the POS writes the line before the order total.
* **Immutable audit trail.** `lr.audit.event` overrides `write()` and `unlink()` with `AccessError` and seals each row with a sha256 chain (`hash_prev` / `hash_self`) anchored on the company head. See [audit_taxonomy_and_events.md](audit_taxonomy_and_events.md).
* **Fail-soft on the POS.** The panel returns JSON-ready primitives only; the client PIN-report call is fire-and-forget and is bounded by `group_pos_user` on the server.
* **One source of truth for figures.** `lr_audit_panel` reuses `lr.audit.report` helpers so the console, the dashboard and the PDF can never disagree.
* **Spreadsheet-safety.** `_lr_audit_cell` prefixes strings starting with `=`, `+`, `-`, `@` with `'` before CSV export.

## Dependencies on other modules

```mermaid
flowchart LR
    THIS["pos_audit_operational_capture"]

    THIS --> OPSMOD["la_recaida_pos_ops<br/>lr.pos.operation"]
    THIS --> EMPMOD["la_recaida_employees<br/>lr.pos.cash.drawer, PIN approval,<br/>_lr_actor_employee, _lr_closing_actor"]
    THIS --> KDSMOD["la_recaida_kds<br/>kds_sent/started/ready/done_at"]
    THIS --> BRAND["la_recaida_branding<br/>pos.config helpers, lr_order_date"]
    THIS --> AUDI["lr.audit.event / lr.audit.kind (taxonomy)"]
    THIS --> REP["lr.audit.report (reporting)"]
    THIS --> UI["pos_audit_panel.js / pos_pin_failure.js"]
```

| External contract | Where it comes from | How it is used here |
|---|---|---|
| `lr.pos.operation.log()` | [la_recaida_pos_ops_addon](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md) | `super().log()` creates the operation, then the event is written |
| `lr.pos.cash.drawer` (`state`, `difference_amount`, `counted_by_id`) | [pos_employee_operations](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon/pos_employee_operations.md) | drawer-close evidence |
| `hr.employee._lr_approver_from_pin`, `_lr_actor_employee`, `_lr_has_capability` | [employee_master_and_access](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon/employee_master_and_access.md) | PIN failure evidence, actor resolution |
| `pos.session._lr_closing_actor`, `logged_employee_ids` | [pos_employee_operations](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon/pos_employee_operations.md) | who closed the session |
| `pos.config._get_cash_payment_method`, `_get_opening_balance`, `tip_product_id` | [la_recaida_pos_config_addon](../../pos_administration_and_configuration/la_recaida_pos_config_addon.md) / [la_recaida_branding_addon](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md) | close shortfall math, `lr_is_tip` computation |
| `kds_sent_at` / `kds_started_at` / `kds_ready_at` / `kds_done_at` | [la_recaida_kds_addon](../../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md) | `lr_audit_kds_*_minutes` computed metrics |
| `lr.audit.event._lr_log`, `lr.audit.kind`, `lr.audit.reason` | [audit_taxonomy_and_events.md](audit_taxonomy_and_events.md) | event storage and compliance flags |
| `lr.audit.report` data helpers | [audit_reporting_and_review.md](audit_reporting_and_review.md) | panel KPIs and panels |
| `lr.audit.report._lr_offline_data` reading `lr_audit_offline` / `lr_audit_clock_skew` | [audit_reporting_and_review.md](audit_reporting_and_review.md) | stored fields defined by `PosOrder` here |
| `pos.config.lr_audit_*` thresholds read by `LrAuditReport` | [company_audit_settings.md](company_audit_settings.md) | void/comp alert thresholds and retention |
| POS console and PIN-report frontend | [audit_pos_ui_assets.md](audit_pos_ui_assets.md) | calls `lr_audit_panel`, `lr_audit_export_*`, `lr_audit_report_pin_failure` |

## Operational notes

* The `lr.pos.cash.drawer` and `pos.order` hooks are triggered by ordinary writes, so no cron is required for most capture. The only scheduled piece is `PosOrder._lr_audit_scan_offline()`, which must run periodically (see the cron data file `extra-addons/la_recaida_audit/data/ir_cron_data.xml`).
* Offline detection has **no queue table**: the evidence is `create_date − date_order`, which is why the scan is limited to `OFFLINE_SCAN_DAYS = 2` — older records are already sealed.
* `PosSession` reconciliation fields are deliberately **non-stored** (`_compute_lr_audit_reconciliation`); the list-view filter `_search_lr_audit_difference` therefore resolves the domain in Python over visible sessions.
* Session-close cash differences go through `sudo()` and are skipped if the POS retries the same close after a network drop.
* Auditlog-rule maintenance scripts that keep `auditlog` rules consistent with these models are described in [operational_scripts_pos_data_and_session_fixes](../../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_pos_data_and_session_fixes.md).
