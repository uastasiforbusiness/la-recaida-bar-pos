# POS Audit Integration

`pos_audit_integration` is the **Point-of-Sale side of the La Recaída audit system**. It is the layer
that *observes* the POS while the restaurant is working and turns every economically or operationally
sensitive act into an immutable evidence record — without ever blocking the payment flow.

It lives inside the `la_recaida_audit` addon
([La Recaída Audit addon](../la_recaida_audit_addon.md)) and consists of seven `_inherit` model
extensions plus the RPC surface the POS console and the POS frontend call.

Two responsibilities:

| Responsibility | Direction | Where |
| --- | --- | --- |
| **Capture** — convert POS facts into `lr.audit.event` rows | inbound hooks on POS models | operation events, order/tip forensics |
| **Serve** — expose read-only audit data and exports to the POS | RPC called from the browser | console & exports |

> The events themselves, their catalogue, hashing chain and retention rules are documented in
> [Audit catalog and events](audit_catalog_and_events.md). The reporting/dashboard that consumes the
> same data is in [Audit review, reporting and dashboard](audit_review_reporting_and_dashboard.md).
> This page only covers **how the POS produces that data**.

---

## Architecture

```mermaid
flowchart TB
    subgraph pos["POS frontend (point_of_sale assets)"]
        PANEL["pos_audit_panel.js<br/>tab Auditoria + rail entry"]
        PINF["pos_pin_failure.js<br/>reportPinFailure"]
        OPS["POS operations<br/>void, split, discount, move..."]
    end

    subgraph core["Odoo POS backend (other addons)"]
        OP["lr.pos.operation.log()<br/>la_recaida_pos_ops"]
        DRW["lr.pos.cash.drawer<br/>la_recaida_employees"]
        EMP["hr.employee<br/>_lr_approver_from_pin"]
        SES["pos.session<br/>close_session_from_ui"]
        ORD["pos.order / pos.order.line<br/>pos.config"]
    end

    subgraph mod["pos_audit_integration (this module)"]
        MOP["LrPosOperation<br/>operation -> event"]
        MDRW["LrPosCashDrawer<br/>write hook"]
        MEMP["HrEmployee<br/>PIN failure evidence"]
        MSES["PosSession<br/>reconciliation + close event"]
        MORD["PosOrder<br/>offline / tip forensics"]
        MLINE["PosOrderLine<br/>tip lines + KDS times"]
        MCFG["PosConfig<br/>console RPC + exports"]
    end

    EV["lr.audit.event<br/>append-only, hash-chained"]
    REP["lr.audit.report<br/>shared calculation"]
    BS["bus / cron<br/>_lr_audit_scan_offline"]

    OPS --> OP --> MOP --> EV
    OPS --> DRW --> MDRW --> EV
    EMP --> MEMP --> EV
    SES --> MSES --> EV
    ORD --> MORD --> EV
    ORD --> MLINE
    BS --> MORD

    PANEL -->|"orm.call pos.config"| MCFG
    PINF -->|"orm.call pos.config"| MCFG
    MCFG --> EV
    MCFG --> REP
    REP --> ORD
```

### Capture strategy: hook, don't re-validate

Every `_inherit` in this module follows the same rule: **the business validation already happened in
the owning addon; the audit module only preserves the evidence.** Concretely:

- `LrPosOperation.log()` calls `super()` first and only then writes the event
  (`_lr_audit_from_operation`). Permission checks, PIN validation and capability guards stay in
  `la_recaida_pos_ops` / `la_recaida_employees`.
- All emitters go through `self.env["lr.audit.event"]._lr_log(kind_code, ...)`, which returns an
  **empty recordset** when the kind code is missing from the catalogue. An incomplete catalogue can
  therefore never break a payment, a void or a cash close.
- `_lr_log` defaults `occurred_at`, `user_id`, `currency_id` and `company_id`, and the event model
  seals itself with the company hash chain on `create`.

This "never block the till" contract is the single most important invariant of the module — see
[Design invariants](#design-invariants).

---

## Functional overview of the sub-modules

### 1. Operation, PIN, drawer and session events

➡️ [pos_audit_integration_operation_events](pos_audit_integration/pos_audit_integration_operation_events.md)

Turns the money-touching moments into events:

- **`LrPosOperation`** maps 16 POS operation types to audit kind codes through
  `KIND_BY_OPERATION` (`void` → `void`, or `void_after_payment` when the order is already
  `paid`/`done`/`invoiced`; `delete_sent_line` → `line_deleted_sent`; `split_check` → `check_split`;
  `table_abandoned` → `abandoned_order`, …) and copies requester, approver, table, amount, reason
  and payload onto the event.
- **`HrEmployee._lr_approver_from_pin`** records a `pin_failed` event when an authorisation PIN does
  not resolve to any manager. The PIN itself is **never stored**; only the fact that the attempt
  failed, scoped to the acting employee and the POS.
- **`LrPosCashDrawer.write`** detects the transition to `closed` with a non-zero
  `difference_amount` and logs `drawer_difference` (expected vs. counted in `new_value`).
- **`PosSession`** provides live reconciliation fields (orders vs. payments, tax, tips, change) plus
  a `drawer_difference` event emitted from `close_session_from_ui`, guarded against POS retries.

### 2. Order and tip forensics

➡️ [pos_audit_integration_order_and_tip_forensics](pos_audit_integration/pos_audit_integration_order_and_tip_forensics.md)

Reconstructs what happened on a device that may have been offline, and protects gratuities:

- **`PosOrder`** computes `lr_audit_sync_lag_minutes` from `create_date - date_order` and flags
  `lr_audit_offline` / `lr_audit_clock_skew`; `_lr_audit_scan_offline()` (hourly cron) seals
  `offline_sync_late`, `offline_clock_skew` and `offline_duplicate` events in a two-day window,
  deduplicated per order and kind.
- **`PosOrder.write`** logs `tip_edited` when the stored `tip_amount` of a paid order changes, with a
  5-second de-duplication window because the POS writes the tip line first and the total afterwards.
- **`PosOrderLine`** adds the analytics fields the reports need (`lr_is_tip`, `lr_employee_id`,
  `lr_order_date`, `lr_session_id`) and the three KDS timing measures, and logs `tip_edited` /
  `tip_removed` when a tip line is modified or deleted after payment.

### 3. On-POS console and exports

➡️ [pos_audit_integration_console_and_exports](pos_audit_integration/pos_audit_integration_console_and_exports.md)

The read-only RPC surface of `pos.config`:

- `lr_audit_panel(config_id, period)` — the whole console payload (`today` / `week` / `month`) in one
  call: KPIs, top events, per-employee ranking and the floor / labour / inventory panels reused from
  `lr.audit.report`. Returns JSON primitives only, so a strange event cannot break the render.
- `lr_audit_export_csv` / `lr_audit_export_pdf` — the same period as a file, base64-encoded, with
  spreadsheet-formula neutralisation (`_lr_audit_cell`).
- `lr_audit_report_pin_failure` — endpoint called by `pos_pin_failure.js`.
- The POS-level audit policy fields (`lr_audit_void_max_pct`, `lr_audit_comp_max_pct`,
  `lr_audit_review_required`, `lr_audit_retention_years`) with a 5-year retention floor enforced both
  by `@api.constrains` and by a SQL `CHECK` constraint.

---

## Data flow: from a POS action to the auditor

```mermaid
sequenceDiagram
    autonumber
    participant U as Cashier/Manager (POS)
    participant CORE as owning addon (ops, employees)
    participant MOD as pos_audit_integration
    participant EVT as lr.audit.event
    participant CFG as pos.config RPC
    participant UI as audit console tab

    U->>CORE: void an order with manager PIN
    CORE->>CORE: capability + PIN validation
    CORE->>MOD: lr.pos.operation.log("void", ...)
    MOD->>EVT: _lr_log("void_after_payment", amount, approver, reason)
    EVT-->>EVT: seal hash_prev/hash_self (company chain)
    MOD-->>U: operation returns normally (audit never raises)

    U->>UI: open "Auditoria" tab
    UI->>CFG: lr_audit_panel(config_id, "today")
    CFG->>EVT: search + read_group in period
    CFG->>CFG: reuse lr.audit.report labour/floor/inventory
    CFG-->>UI: JSON kpis + panels + events + employees
```

---

## Design invariants

| Invariant | Implementation |
| --- | --- |
| Audit never blocks the sale | `_lr_log` returns an empty recordset on unknown kind; frontend calls are fire-and-forget; the console catches every error inside the panel |
| Evidence is append-only | `lr.audit.event.write()` / `unlink()` raise `AccessError`; the chain is re-verified by `_lr_verify` |
| No credential is stored | PINs are never written to events; `pos_pin_failure.js` and `lr_audit_report_pin_failure` send only the POS id |
| Amounts are traceable to their source model | each event carries `order_id`, `line_id`, `session_id`, `config_id`, `table_id`, `employee_id`, `approver_id` |
| Reports cannot disagree | the console, the dashboard and the PDFs all call `lr.audit.report` helpers instead of recomputing |
| `lr.audit.event` date of the fact | `occurred_at` is the business time passed by the emitter (e.g. `operation.create_date`), not the write time |
| Retries do not duplicate | tip edits de-duplicate on a 5 s window; session close and offline scan check for an existing event first |

---

## Dependencies and how this module fits the system

```mermaid
flowchart LR
    AUD["la_recaida_audit<br/>(this addon)"]
    BRD["la_recaida_branding"]
    OPS["la_recaida_pos_ops"]
    EMP["la_recaida_employees"]
    KDS["la_recaida_kds"]
    INV["la_recaida_inventory"]
    ADM["la_recaida_pos_admin"]
    LOG["auditlog"]

    AUD --> BRD
    AUD --> OPS
    AUD --> EMP
    AUD --> KDS
    AUD --> INV
    AUD --> ADM
    AUD --> LOG

    EMP -. "acts on lr.pos.operation" .-> OPS
```

| Contract used | Provided by |
| --- | --- |
| `lr.pos.operation.log()` and its `operation_type` selection, `requester_id`, `approver_id`, `payload` | [la_recaida_pos_ops addon](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon.md) |
| `lr.pos.cash.drawer` (`state`, `difference_amount`, `expected_amount`, `counted_amount`, `counted_by_id`, `note`) | [la_recaida_employees addon](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon.md) |
| `hr.employee._lr_approver_from_pin`, `_lr_actor_employee`, capability presets | [la_recaida_employees addon](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon.md) |
| KDS timestamps `kds_sent_at`, `kds_started_at`, `kds_ready_at`, `kds_done_at` on `pos.order.line` | [la_recaida_kds addon](../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md) |
| `lr.waste`, `lr.inventory.count.line`, `stock.move.lr_consume_event_id` (read by the shared report, surfaced in the console panel) | [la_recaida_inventory addon](../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon.md) |
| `LrAdminScreen` (console screen) and `LrSidebar` (rail) patched by `pos_audit_panel.js` | [la_recaida_pos_admin addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon.md) and [la_recaida_branding addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md) |
| Low-level ORM change tracking on the audited models | [auditlog addon](../auditlog_addon.md) |
| POS session/order/settings fields, `_lr_admin_is_auditor()` use of `group_lr_audit_viewer` | [Audit company configuration](audit_company_configuration.md) |

### Access control

The capture hooks run as the acting user except where the audit has to read beyond the cashier's
record rules (session reconciliation, offline scan, event creation) — those paths use `sudo()`
deliberately and are documented per sub-module. The console RPC is restricted to
`la_recaida_audit.group_lr_audit_viewer` or `base.group_system` via `_lr_audit_scope`, which also
resolves the POS, the company and the period bounds in one place so the panel and the downloads can
never be scoped differently.

---

## Quick reference: emitters registered by this module

| Kind code written | Emitter | Trigger |
| --- | --- | --- |
| `void`, `void_after_payment` | `LrPosOperation` | `lr.pos.operation` of type `void` |
| `line_deleted_sent` | `LrPosOperation` | `delete_sent_line` |
| `discount_override`, `price_override`, `refund_override` | `LrPosOperation` | corresponding `*_override` operations |
| `cancel_order`, `cash_out`, `preset_override` | `LrPosOperation` | `cancel_override`, `cash_override`, `preset_override` |
| `table_transfer`, `check_split`, `check_merge`, `undo_split`, `move_item`, `split_item`, `transfer_server`, `abandoned_order` | `LrPosOperation` | table/check operations |
| `pin_failed` | `HrEmployee`, `PosConfig.lr_audit_report_pin_failure` | wrong authorisation PIN (server or POS) |
| `drawer_difference` | `LrPosCashDrawer`, `PosSession.close_session_from_ui` | cash drawer closed with a difference |
| `tip_edited`, `tip_removed` | `PosOrder`, `PosOrderLine` | gratuity changed or deleted after payment |
| `offline_sync_late`, `offline_clock_skew`, `offline_duplicate` | `PosOrder._lr_audit_scan_offline` | hourly cron over the last two days |

The kind records themselves (`severity`, `requires_reason`, `requires_approver`) come from
`data/lr_audit_kind_data.xml` in the addon manifest and are documented in
[Audit catalog and events](audit_catalog_and_events.md).

---

## Related pages

**This module's sub-modules**

- [pos_audit_integration_operation_events](pos_audit_integration/pos_audit_integration_operation_events.md) — operation, PIN, cash drawer and session-close events
- [pos_audit_integration_order_and_tip_forensics](pos_audit_integration/pos_audit_integration_order_and_tip_forensics.md) — offline/sync anomalies, gratuity tampering, KDS timings
- [pos_audit_integration_console_and_exports](pos_audit_integration/pos_audit_integration_console_and_exports.md) — `pos.config` console RPC, CSV/PDF exports, audit policy fields

**Inside the same addon**

- [La Recaída Audit addon](../la_recaida_audit_addon.md) — addon-level overview
- [Audit catalog and events](audit_catalog_and_events.md) — `lr.audit.event` / `lr.audit.kind` / reasons
- [Audit review, reporting and dashboard](audit_review_reporting_and_dashboard.md) — `lr.audit.report`, reviews and the backend dashboard
- [Audit company configuration](audit_company_configuration.md) — company/settings switches and groups
- [Audit frontend assets](audit_frontend_assets.md) — the OWL/JS assets that call the RPC described here

**Elsewhere in the wiki**

- [Audit capture, reporting, and compliance](../../Audit_capture,_reporting,_and_compliance.md) — parent section
- [auditlog addon](../auditlog_addon.md) — low-level ORM change tracking
- [la_recaida_pos_ops addon](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon.md) — source of `lr.pos.operation`
- [la_recaida_employees addon](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon.md) — capabilities, PIN approval and cash drawers
- [la_recaida_kds addon](../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md) — KDS timestamps used by the timing measures
- [la_recaida_inventory addon](../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon.md) — waste, counts and consumption behind the inventory panel
