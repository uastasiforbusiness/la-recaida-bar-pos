# Audit Report (`lr.audit.report`)

The audit report is the **period-closing document of the audit pipeline**: a transient wizard that
aggregates post-sale evidence (POS orders, tips, audit events, labour hours, table turnover,
inventory variance and offline sync anomalies) into a single per-employee summary, and renders it
as a semicolon-delimited CSV and a landscape PDF.

It is also the **canonical computation engine** of the add-on. Every "extra" metric that the
dashboard and the POS console show is produced by the public section methods of this model
(`_lr_data`, `_lr_labor_data`, `_lr_floor_data`, `_lr_inventory_data`, `_lr_offline_data`), so the
console, the dashboard and the PDF cannot drift apart into different numbers for the same period.

Finally, it owns the **scheduled e-mail delivery** of the summary (cron `Audit_audit: entrega
programada del resumen`), which is the only path where a report record is created without a user.

| Property | Value |
| --- | --- |
| Model | `lr.audit.report` (`models.TransientModel`) |
| File | `extra-addons/la_recaida_audit/models/lr_audit_report.py` |
| Add-on | `la_recaida_audit` (v20.0.1.0.0) |
| View / action | `views/lr_audit_report_views.xml` (`action_lr_audit_report`, dialog `target=new`) |
| Cron | `data/ir_cron_data.xml` → `cron_lr_audit_delivery` (daily, 07:30) |
| Access | `security/ir.access.csv` → CRUD for `group_lr_audit_viewer` and `group_lr_audit_external` |

---

## 1. Position in the system

```mermaid
flowchart TD
    subgraph capture["Evidence capture (other modules)"]
        EV["lr.audit.event<br/>immutable event log"]
        PO["pos.order<br/>sales, tips, offline flags"]
        PL["pos.order.line<br/>lr_is_tip, lr_employee_id"]
        AT["hr.attendance<br/>worked hours"]
        WT["lr.waste / stock.move<br/>consumption and waste"]
        IC["lr.inventory.count.line<br/>applied physical counts"]
    end

    subgraph engine["Canonical computation (this module)"]
        RPT["lr.audit.report<br/>_lr_data / _lr_labor_data /<br/>_lr_floor_data / _lr_inventory_data /<br/>_lr_offline_data"]
    end

    subgraph consumers["Consumers"]
        CSV["action_export_csv → csv_file"]
        PDF["action_export_pdf → pdf_file"]
        CRON["_cron_send_delivery → mail.mail + attachments"]
        DASH["lr.audit.dashboard.lr_dashboard"]
        CON["pos.config.lr_audit_panel"]
    end

    EV --> RPT
    PO --> RPT
    PL --> RPT
    AT --> RPT
    WT --> RPT
    IC --> RPT

    RPT --> CSV
    RPT --> PDF
    CSV --> CRON
    PDF --> CRON
    RPT --> DASH
    RPT --> CON
```

Related pages: the event log and its envelope are documented in
[audit_catalog_and_events](../audit_catalog_and_events.md), the offline/tip flags injected into
`pos.order` in [pos_audit_integration](../pos_audit_integration.md), the thresholds and delivery
settings in [audit_company_configuration](../audit_company_configuration.md), the sibling consumers
in [dashboard](audit_review_reporting_and_dashboard_dashboard.md) and
[daily review](audit_review_reporting_and_dashboard_daily_review.md).

---

## 2. Wizard surface (fields and contract)

| Field | Type | Notes |
| --- | --- | --- |
| `date_from` | `Date`, required | Defaults to the **first day of the current month**. |
| `date_to` | `Date`, required | Defaults to today. |
| `config_id` | `Many2one pos.config` | Empty = **every POS of the company**. Drives the threshold alerts. |
| `company_id` | `Many2one res.company`, required | Defaults to `env.company`; multi-company visible only with `base.group_multi_company`. |
| `currency_id` | `Many2one res.currency` | Related to `company_id.currency_id`, readonly. |
| `csv_file` | `Binary`, attachment, readonly | Written by `action_export_csv`. |
| `pdf_file` | `Binary`, attachment, readonly | Written by `action_export_pdf`. |

The dialog exposes only `PDF` and `CSV` buttons; both actions write the binary on the record and
return an `ir.actions.act_url` pointing at
`/web/content/lr.audit.report/<id>/csv_file?download=true` (or `pdf_file`), so the browser downloads
the file without a custom controller.

Two domain helpers define the data window:

* `_lr_bounds()` – raises `UserError` when `date_to < date_from`, then returns
  `[date_from 00:00:00, date_to 23:59:59.999999]`.
* `_lr_order_domain()` – `company_id`, `date_order` inside the window and `state in
  ('paid', 'done', 'invoiced')`, plus `config_id` when the wizard is scoped.
* `_lr_event_domain()` – `company_id`, `occurred_at` inside the window, plus `config_id`.

Because `lr.audit.report` is a `TransientModel`, its rows are vacuumed; only the attachments of a
delivered summary (created against `res.company`, see §6) survive.

---

## 3. The main aggregation: `_lr_data()`

```mermaid
flowchart LR
    A["_lr_order_domain()"] --> B["pos.order._read_group<br/>by employee_id<br/>amount_total, amount_tax, id:count"]
    A --> C["pos.order.search().ids"]
    C --> D["pos.order.line._read_group<br/>lr_is_tip = True, by lr_employee_id"]
    E["_lr_event_domain()"] --> F["lr.audit.event.search"]
    F --> G["classify by kind.code"]
    B --> H["row per employee"]
    D --> H
    G --> H
    H --> I["_lr_split_taxes()"]
    I --> J["void_pct, is_exception"]
    J --> K["sorted rows + TOTAL"]
    A --> L["_lr_payroll_gap()"]
    F --> M["approvals _read_group by approver_id"]
    K --> N["result dict"]
    L --> N
    M --> N
```

### 3.1 Per-employee row

`_lr_empty_row()` fixes the schema. Rows are keyed by `employee_id` (key `0` = "Sin empleado
asignado"), so an order without a cashier still shows up instead of being dropped.

| Column | Source |
| --- | --- |
| `sales` | `pos.order.amount_total` grouped by `employee_id` (tax **included**). |
| `tax` | `pos.order.amount_tax` (computed by the core). |
| `orders` | Count of orders in the window. |
| `tips` | `pos.order.line.price_subtotal_incl` of lines flagged `lr_is_tip`, grouped by `lr_employee_id` (stored related to the order's employee). |
| `voids_count` / `voids_amount` | Events whose kind code is in `VOID_KINDS`. |
| `discounts_amount` | Events in `DISCOUNT_KINDS`. |
| `comps_amount` | Events in `COMP_KINDS`. |
| `drawer_difference` | Events in `DRAWER_KINDS`. |
| `exceptions` | Events with `severity in ('warn', 'critical')`. |
| `missing_approver` | Events flagged `missing_approver` by the compliance compute of `lr.audit.event`. |

The tip aggregation is only executed when the period actually contains orders
(`if tip_domain[0][1][1]`), which keeps the query count low on empty ranges.

Kind-code buckets are module constants at the top of the file:

```python
VOID_KINDS     = ("void", "void_after_payment", "line_deleted_sent")
DISCOUNT_KINDS = ("discount_override", "price_override")
COMP_KINDS     = ("comp",)
DRAWER_KINDS   = ("drawer_difference",)
```

Adding a new event family to the report is therefore a one-line change here, provided the kind
exists in the catalogue (see
[audit_catalog_and_events](../audit_catalog_and_events.md)).

### 3.2 Tax/tip separation (`_lr_split_taxes`)

Menu prices are **final prices** (VAT included) and the tip is a **tax-free line** inside the total.
The report therefore decomposes without ever moving the taxable base:

```
venta (revenue) = total − propina
base  (base)    = venta − IVA        (IVA = pos.order.amount_tax from the core)
```

This is applied to each employee row **and** to the `TOTAL` row (recomputed after summing the raw
columns, never averaged).

### 3.3 Derived flags, sorting and totals

* `void_pct = voids_amount / sales * 100` (0 when `sales` is 0).
* `is_exception = exceptions or comps_amount or drawer_difference or missing_approver`.
* Rows are sorted by `(voids_amount, sales)` descending – the riskiest cashier surfaces first.
* `alerts` = rows where `is_exception` is true.

### 3.4 Thresholds and alerts

Thresholds come from `pos.config.lr_audit_void_max_pct` (default 5.0) and
`lr_audit_comp_max_pct` (default 4.0) – both **advisory only**, they never block a sale (§
[audit_company_configuration](../audit_company_configuration.md)). The result dict exposes them as
`void_threshold` / `comp_threshold`, and computes `over_threshold` = rows above the void threshold.
That list is produced **only when the wizard is scoped to a single POS** (`config_id` set) and the
threshold is non-zero; a company-wide report has no single policy to compare against. The comp
threshold is published in the payload but no dedicated over-threshold list is built yet – the
obvious extension point.

### 3.5 Tip reconciliation (`_lr_payroll_gap`)

`pos.order.tip_amount` is not reliably filled by the core POS, so the report compares both sources:

| Key | Meaning |
| --- | --- |
| `tip_lines` | Sum of `price_subtotal_incl` of `lr_is_tip` lines (the trustworthy figure). |
| `tip_reported` | Sum of `pos.order.tip_amount`. |
| `tip_gap` | `tip_lines − tip_reported`. |

A non-zero gap is a forensic signal (tips edited after payment, or a tip product not wired on a
config), not a bug to be smoothed over.

### 3.6 Approvals

`approvals` is a `_read_group` over the same event domain filtered to `approver_id != False`,
grouped by approver, returning `{name, count, amount}`. It shows **who authorises what**, which is
the separation-of-functions view required on the printed summary.

---

## 4. Section builders (reused by dashboard and POS console)

All four are `@api.model` methods on the report, so `lr.audit.dashboard.lr_dashboard` and
`pos.config.lr_audit_panel` call them on a non-persisted record created with
`self.env["lr.audit.report"].new({...})`. Nothing in these methods writes.

### 4.1 Labour and productivity – `_lr_labor_data(data)`

```mermaid
flowchart LR
    A["hr.attendance.sudo().search<br/>check_in <= end AND<br/>(check_out empty OR check_out >= start)"] --> B["clip each shift to the window<br/>open shift → clipped to now"]
    B --> C["hours per employee"]
    D["data['rows'] from _lr_data"] --> E["union of employees with<br/>hours OR sales"]
    C --> E
    E --> F["orders_per_hour, sales_per_hour,<br/>tips_per_hour"]
    F --> G["sorted by hours desc + totals"]
```

* `hr.attendance` belongs to HR and its record rules restrict each user to their own attendances, so
  it is read with `sudo()` – this is a **management** report whose audience already sees tips and
  drawer differences.
* An open shift is **clipped to now**, never counted as zero.
* An employee with hours but no sales is kept in the table (created from `_lr_empty_row` and renamed
  from `hr.employee`), and an employee with sales but no attendance shows `hours = 0` with zero
  per-hour ratios instead of a division error.

### 4.2 Floor turnover – `_lr_floor_data()`

* Feature-detected: if `pos.order` has no `table_id` field the section returns an empty payload with
  `has_tables: False` instead of raising.
* Only orders **with a table** are considered; counter and bar tickets stay out of turnover (they are
  still in the sales summary).
* Duration mirrors the core: `create_date → date_order`, and for a still-open order the end is
  `now`.
* Per table: `orders`, `guests` (from `customer_count`), `revenue`, `avg_ticket`, `per_guest`,
  `avg_minutes`, `max_minutes`, `turns_per_day` (orders ÷ distinct service days of that table).
* Totals average `avg_minutes` weighted by order count, and report `days` = distinct service days.

### 4.3 Inventory variance – `_lr_inventory_data()`

Three **disjoint** buckets over the same outputs:

| Bucket | Source | Meaning |
| --- | --- | --- |
| `theoretical` | `stock.move` with `lr_consume_event_id` set, `state = done`, in window | Recipe consumption frozen at sale time. |
| `waste` | `lr.waste` in window | Recorded waste. |
| `adjustment` | `lr.inventory.count.line` of `applied` counts, `is_counted = True`, delta `counted_qty − expected_qty` | What the physical count uncovered. |

* Quantities are converted to the **product UoM** (`uom._compute_quantity(..., round=False)`) because
  recipes may store grams or litres while the product uses another unit.
* `variance_pct = adjustment / theoretical * 100`, `variance_value = adjustment * standard_price`,
  `theoretical_value = theoretical * standard_price`.
* Products with no movement at all are dropped; rows sort by `abs(variance_value)`.
* The **total** `variance_pct` is value-weighted (`Σ variance_value / Σ theoretical_value`), because
  adding litres to kilograms says nothing.

Variance is the adjustment discovered by counting, and deliberately **does not double count waste**.
Sources live in
[la_recaida_inventory_addon](../../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon.md).

### 4.4 Queue and offline – `_lr_offline_data()`

There is no "queue table": the trail is the difference between the device clock (`date_order`) and
the server arrival (`create_date`), exposed by the stored fields on `pos.order`
(`lr_audit_sync_lag_minutes`, `lr_audit_offline`, `lr_audit_clock_skew`, see
[pos_audit_integration](../pos_audit_integration.md)).

| Key | Meaning |
| --- | --- |
| `orders` | Orders in the window. |
| `late` / `late_amount` | Orders flagged `lr_audit_offline`, and their `amount_total`. |
| `max_lag` / `avg_lag` | Lag statistics over the late orders (minutes). |
| `skew` | Orders flagged `lr_audit_clock_skew` (future-dated sales). |
| `duplicates` | Extra occurrences of a repeated `uuid` – the signature of a retry that became a double charge. |
| `threshold` | 5.0 minutes, mirroring the capture-side constant. |

---

## 5. Exports

### 5.1 CSV – `action_export_csv()`

* Written with `csv.writer(delimiter=";", lineterminator="\n")` and encoded `utf-8-sig`, so the file
  opens correctly in the Spanish-locale spreadsheet the bar actually uses.
* Every free-text cell passes through `LrAuditPack._lr_csv_cell`, the shared **formula-injection
  guard** (values starting with `=`, `+`, `-` or `@` are prefixed with `'`). Reusing the pack's
  helper keeps the report and the evidence pack (§
  [audit_catalog_and_events](../audit_catalog_and_events.md)) consistent.
* Section order: header (company, period, POS) → per-employee exception table → `TOTAL` → tip
  reconciliation → labour → floor → inventory → offline → notes explaining each section.
* Empty sections emit an explicit "no records" line, and labour emits an `AVISO` row when there are
  no attendances, so a reader can tell "zero" from "no data".
* Stored with `BinaryBytes` (Odoo 20 raw-bytes binary API) and returned as an `act_url` download.

### 5.2 PDF – `action_export_pdf()`

Built with **ReportLab** (`landscape(A4)`, margins 28) using a local `table()` helper that applies
the brand colour `#e59a24` header, 7 pt grid and zebra rows; `highlight=True` paints a red body for
the over-threshold table.

```mermaid
flowchart TD
    S["Story"] --> T1["Totals strip:<br/>venta, IVA, base, propina,<br/>total, cuentas, voids, %,<br/>cortesías, caja"]
    T1 --> T2["Excepciones por empleado"]
    T2 --> T3["Mano de obra y productividad"]
    T3 --> T4["Salón: rotación de mesa"]
    T4 --> T5["Variación de inventario"]
    T5 --> T6["Cola y offline"]
    T6 --> T7["Por encima del umbral de voids<br/>(only if over_threshold)"]
    T7 --> T8["Aprobaciones por encargado<br/>(only if approvals)"]
    T8 --> T9["Footnotes: tax/tip reconciliation<br/>and method notes"]
```

ReportLab is imported **inside** the method, so the add-on installs without it and the failure is
confined to the export. The closing paragraph restates the tax/tip reconciliation (net sales, VAT,
taxable base, tip lines vs `tip_amount`, gap) because those are the figures that must match the
accounting, not the UI.

---

## 6. Scheduled delivery

`_cron_send_delivery()` (cron `cron_lr_audit_delivery`, daily 07:30 in
`extra-addons/la_recaida_audit/data/ir_cron_data.xml`) iterates the companies with
`lr_audit_delivery_enabled` and calls `_lr_send_delivery(company)`:

```mermaid
sequenceDiagram
    participant CRON as ir.cron
    participant RPT as lr.audit.report
    participant CO as res.company
    participant ATT as ir.attachment
    participant MAIL as mail.mail

    CRON->>RPT: _cron_send_delivery()
    loop each company with lr_audit_delivery_enabled
        alt period = weekly and today is not Monday
            Note over RPT: skip (weekly only on weekday 0)
        else
            RPT->>CO: _lr_send_delivery(company)
            RPT->>RPT: create report (yesterday, or last 7 days)
            RPT->>RPT: action_export_csv() #59 action_export_pdf()
            RPT->>CO: read lr_audit_delivery_emails
            alt no recipients
                RPT->>CO: lr_audit_delivery_last_error = "Sin correos configurados."
            else recipients present
                RPT->>ATT: create raw attachment per file (res_model = res.company)
                RPT->>MAIL: create with attachment_ids and send()
                alt send() raised or state = exception
                    RPT->>CO: lr_audit_delivery_last_error = reason (trimmed to 500)
                else delivered
                    RPT->>CO: lr_audit_delivery_last_sent = now, clear error
                end
            end
        end
    end
```

Design points worth preserving:

* **Daily vs weekly window.** `daily` = yesterday only; `weekly` = `today − 7 … yesterday`, sent on
  Mondays.
* **Company-scoped context.** The report is created with `.with_company(company)` so
  `context_today` and the default currency follow the company being processed.
* **Attachments survive the wizard.** Files are attached to `res.company`, not to the transient
  record, so the owner can re-read them later. The bytes are written with `raw=`; a `str` value
  (base64) is decoded first for compatibility with both Odoo binary serialisations.
* **Failures are recorded, never propagated.** `mail.send()` is wrapped in `try/except` and the
  post-send `state == "exception"` case (missing mail server) is checked separately, because `send()`
  does not raise in that situation. Both paths write `lr_audit_delivery_last_error` (truncated to 500
  chars) so the cron keeps running for the other companies and the owner sees the problem in
  Settings.
* `res.config.settings` exposes those values plus `action_lr_audit_send_now()`, which calls
  `_lr_send_delivery` directly and turns `last_error` into a notification (see
  [audit_company_configuration](../audit_company_configuration.md)).

---

## 7. Permissions

* `security/ir.access.csv` grants `crud` on `lr.audit.report` to `group_lr_audit_viewer` (implied by
  `point_of_sale.group_pos_manager`) and `group_lr_audit_external` (external auditor), which implies
  `base.group_user`.
* The report itself reads `lr.audit.event` **with `sudo()`** – a viewer may not read the event model
  through the standard rules, but the aggregates derived from it are exactly what the audit group is
  meant to see. `hr.attendance` is read with `sudo()` for the same reason (§4.1).
* Delivery runs `sudo()` on the company, attachments and mail, since the cron user is not the owner.
* The POS console and dashboard add their own group checks in `pos.config._lr_audit_scope` and
  `lr.audit.dashboard._lr_check_role`; those live in the sibling pages
  [dashboard](audit_review_reporting_and_dashboard_dashboard.md) and
  [pos_audit_integration](../pos_audit_integration.md).

---

## 8. Design conventions and caveats

1. **No custom SQL.** Every aggregate goes through `_read_group` / `search`, keeping the module
   compatible with Odoo's ORM and multi-company rules (the same convention as the whole add-on).
2. **One engine, three consumers.** The dashboard (`lr.audit.dashboard.lr_dashboard`) and the POS
   panel (`pos.config.lr_audit_panel`) call `.new({...})` on this model and reuse the four section
   builders. Never re-implement these calculations in a view or a JS client.
3. **Advisory thresholds.** `lr_audit_void_max_pct` / `lr_audit_comp_max_pct` only flag rows; they
   never block a payment or a cancellation.
4. **Tips are lines, not headers.** `lr_is_tip` (stored, indexed) is the source of truth; the
   `pos.order.tip_amount` mismatch is reported as `tip_gap`, not silently preferred.
5. **Tips never touch the taxable base.** `_lr_split_taxes` keeps `base + tax = revenue`.
6. **Empty data is explained.** Sections emit notes ("Sin cuentas con mesa…", "no hay horas de
   asistencia…") so absence of data is distinguishable from zero.
7. **Known gaps / extension points.**
   * `comp_threshold` is exposed but has no equivalent `over_threshold_comp` list.
   * `over_threshold` requires `config_id`; a company-wide report silently skips it.
   * `hr.attendance` requires the `hr` app (pulled in through the `pos_hr` dependency of the
     manifest) – without attendance records, productivity ratios are zero and a warning row is
     printed.
   * ReportLab is a runtime dependency of the PDF path only.

---

## 9. Dependency summary

| Direction | Component | Purpose |
| --- | --- | --- |
| Reads | `pos.order`, `pos.order.line` | Sales, taxes, tips, offline flags, table turnover. |
| Reads | `lr.audit.event` (+ `lr.audit.kind.code`) | Voids, discounts, comps, drawer differences, approvals, exceptions. |
| Reads | `hr.attendance`, `hr.employee` | Worked hours and productivity denominators. |
| Reads | `stock.move`, `lr.waste`, `lr.inventory.count.line` | Inventory variance. |
| Reads | `pos.config` | Void/comp thresholds, currency. |
| Reads | `res.company` | Delivery settings and last-send state. |
| Reuses | `lr.audit.pack._lr_csv_cell` | CSV formula-injection guard (see [audit_catalog_and_events](../audit_catalog_and_events.md)). |
| Writes | own `csv_file` / `pdf_file`, `ir.attachment`, `mail.mail`, `res.company` delivery state | Outputs and delivery bookkeeping. |
| Called by | `res.config.settings.action_lr_audit_send_now`, `ir.cron` `cron_lr_audit_delivery` | Delivery triggers. |
| Called by | `lr.audit.dashboard.lr_dashboard`, `pos.config.lr_audit_panel` | Reuse of section builders. |
