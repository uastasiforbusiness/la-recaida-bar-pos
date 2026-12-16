# Audit Reporting and Review — Reports

The **reports** sub-module of `audit_reporting_and_review` is the *aggregation and delivery* engine of
the audit addon: a transient wizard (`lr.audit.report`) that turns raw POS orders, immutable audit
events, HR attendance, table service and inventory movements into one management summary, then
exports it as a **CSV** and a **PDF** — on demand from a menu, or automatically every morning by cron
to a list of e-mail recipients.

It is deliberately **not** a new source of truth. Every figure the bar owner, the shift manager and
the auditor see comes from the same handful of pure `@api.model` methods here
(`_lr_data`, `_lr_labor_data`, `_lr_floor_data`, `_lr_inventory_data`, `_lr_offline_data`), which are
also called by the role-based dashboard
([audit_reporting_and_review_dashboard.md](audit_reporting_and_review_dashboard.md)) and by the POS
manager console (`pos.config.lr_audit_panel`). The comment inside that console states the intent
literally: *"el cálculo vive en lr.audit.report para que la consola, el tablero y el PDF no puedan
dar cifras distintas"* — the console, the dashboard and the PDF must never disagree.

| Property | Value |
| --- | --- |
| Addon | `la_recaida_audit` (`extra-addons/la_recaida_audit`), version `20.0.1.0.0` |
| Python component | `extra-addons/la_recaida_audit/models/lr_audit_report.py` → `LrAuditReport` |
| Model | `lr.audit.report` (`models.TransientModel` — wizard, vacuumed) |
| Views | `views/lr_audit_report_views.xml` (`view_lr_audit_report_form`, `action_lr_audit_report`, `target = new`) |
| Menu | `menu_lr_audit_report` — *Resumen de auditoría (PDF/CSV)*, `views/menu.xml`, sequence 6 |
| Settings block | `views/res_config_settings_views.xml` → block *9. Auditoría y reportes* (thresholds, delivery) |
| Access rows | `security/ir.access.csv` — `access_lr_audit_report_viewer` and `access_lr_audit_report_external` (`crud`) |
| Automation | `data/ir_cron_data.xml` → `cron_lr_audit_delivery`, daily 07:30, `model._cron_send_delivery()` |
| Third-party runtime dep | `reportlab` (imported lazily inside `action_export_pdf`, never at module import) |

---

## 1. Where this module sits

```mermaid
flowchart TD
    subgraph Parent["audit_reporting_and_review"]
        REP["Reports<br/>lr.audit.report<br/>(this page)"]
        DASH["Dashboard<br/>lr.audit.dashboard"]
        REV["Daily review<br/>lr.audit.review"]
        PACK["Evidence pack<br/>lr.audit.pack"]
    end

    TAX["audit_taxonomy_and_events<br/>lr.audit.event / kind / reason"]
    SET["company_audit_settings<br/>res.company, pos.config"]
    CAP["pos_audit_operational_capture<br/>pos.order, pos.order.line, drawers"]
    INV["la_recaida_inventory_addon<br/>stock.move, lr.waste, counts"]
    HR["la_recaida_employees_addon<br/>hr.attendance"]

    REP -->|"search + _read_group"| TAX
    REP -->|"thresholds, currency, delivery flags"| SET
    REP -->|"amount_total, amount_tax, tips, table, offline flags"| CAP
    REP -->|"theoretical consumption, waste, count adjustments"| INV
    REP -->|"hours worked (sudo)"| HR
    REP -->|"imports _lr_csv_cell()"| PACK
    DASH -->|"calls _lr_labor_data / _lr_floor_data /<br/>_lr_inventory_data / _lr_offline_data"| REP
    SET -->|"pos.config.lr_audit_panel()<br/>calls the same helpers"| REP
    REV -.->|"not consumed: reviews are their own model"| REP
```

* **Taxonomy and events** ([audit_taxonomy_and_events.md](../audit_taxonomy_and_events.md)) is the only
  source for exception figures: `lr.audit.event` rows are aggregated by `kind_id.code`, `severity`,
  `approver_id` and `employee_id`. The report never recomputes whether an event is compliant — it
  reads the stored `missing_approver` / `severity` computed by the event model.
* **Company settings** ([company_audit_settings.md](../company_audit_settings.md)) supplies
  `company_id`, the currency of the summary, the alert thresholds (`pos.config.lr_audit_void_max_pct`,
  `lr_audit_comp_max_pct`) and the delivery configuration on `res.company`.
* **POS capture** ([pos_audit_operational_capture.md](../pos_audit_operational_capture.md)) provides the
  sales, tip and offline signals: `pos.order.amount_total / amount_tax / tip_amount / date_order`,
  `pos.order.line.lr_is_tip / lr_employee_id`, `pos.order.table_id / customer_count`, and the stored
  offline flags `lr_audit_offline`, `lr_audit_clock_skew`, `lr_audit_sync_lag_minutes`.
* **Inventory** ([la_recaida_inventory_addon.md](../../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon.md))
  feeds the variance section: `stock.move.lr_consume_event_id` (frozen recipe consumption),
  `lr.waste`, and `lr.inventory.count.line` of applied counts.
* **Evidence pack** ([audit_reporting_and_review_evidence_pack.md](audit_reporting_and_review_evidence_pack.md))
  is a *leaf* dependency: `lr_audit_report.py` imports `LrAuditPack` only to reuse the static helper
  `_lr_csv_cell()`, the spreadsheet-formula-injection guard. The import edge is one-way
  (`report → pack`), so the pack never depends on the reporting layer.
* The **daily review** ([audit_reporting_and_review_daily_review.md](audit_reporting_and_review_daily_review.md))
  is a sibling, not an input: the report reads events directly and does not consult review checklists
  (the dashboard, by contrast, counts pending/done reviews).

---

## 2. The wizard model

`lr.audit.report` is a `TransientModel`: an instance is created from the menu (or by the cron), used
once and vacuumed. Nothing about a run is persisted except its two binary fields, stored as
attachments.

| Field | Type | Role |
| --- | --- | --- |
| `date_from` | `Date`, required | Inclusive start of the period. Defaults to **the first day of the current month**. |
| `date_to` | `Date`, required | Inclusive end of the period. Defaults to **today**. |
| `config_id` | `Many2one pos.config` | Optional POS filter; empty means *all points of sale of the company* (stated in the field help). |
| `company_id` | `Many2one res.company`, required | Scope of every query and of the currency. Defaults to `env.company`. Shown only to `base.group_multi_company`. |
| `currency_id` | `Many2one res.currency`, related | `company_id.currency_id`, readonly. |
| `csv_file` | `Binary(attachment=True)`, readonly | Last generated CSV, written with `odoo.tools.binary.BinaryBytes`. |
| `pdf_file` | `Binary(attachment=True)`, readonly | Last generated PDF, written with `BinaryBytes`. |

The form (`view_lr_audit_report_form`) shows only the four input fields plus a footer with
**PDF**, **CSV** and **Cerrar** buttons — the two exports are `type="object"` buttons calling
`action_export_pdf` / `action_export_csv`, and each returns an `ir.actions.act_url` download of the
binary field through `/web/content/lr.audit.report/<id>/csv_file?download=true`.

> **Odoo 20 note.** Both writers use `BinaryBytes(...)` rather than base64 strings, matching the core
> convention in this repository. The delivery cron still defends itself against a legacy `str` payload
> (`base64.b64decode`), because a stored value read back from an attachment can arrive base64-encoded.

### Period validation and query domains

```python
def _lr_bounds(self):
    if self.date_to < self.date_from:
        raise UserError("La fecha final no puede ser anterior a la inicial.")
    start = datetime.combine(self.date_from, time.min)   # 00:00:00
    end   = datetime.combine(self.date_to,   time.max)   # 23:59:59.999999
```

`_lr_bounds()` is the single gate for date sanity: every data helper that reads a period calls it, so
an inverted range fails loudly once instead of silently producing zeros.

Two sibling domains are then derived, both **closed intervals** (`>=` / `<=`, unlike the half-open
interval the evidence pack uses) and both company-scoped, with the POS filter appended only when
`config_id` is set:

```mermaid
flowchart LR
    B["_lr_bounds()<br/>start 00:00:00 → end 23:59:59.999999"] --> OD["_lr_order_domain()"]
    B --> ED["_lr_event_domain()"]
    OD --> OD1["company_id = company<br/>date_order in [start, end]<br/>state in (paid, done, invoiced)"]
    OD --> OD2["+ config_id = config (optional)"]
    ED --> ED1["company_id = company<br/>occurred_at in [start, end]"]
    ED --> ED2["+ config_id = config (optional)"]
```

Only **paid, done and invoiced** orders count as sales — draft and cancelled orders are excluded from
every revenue, tip and count figure in the report.

---

## 3. Section calculations

All five sections are `@api.model` methods that return plain dicts/lists of primitives (no recordsets
leak out), which is what makes them safe to hand to JSON serialisation in the dashboard and the POS
console.

```mermaid
flowchart TD
    DATA["_lr_data()"] --> S1["Employee summary<br/>sales / IVA / base / tips<br/>voids · discounts · comps · drawer<br/>exceptions · missing approver"]
    DATA --> S2["_lr_payroll_gap()<br/>tip_lines vs tip_reported"]
    DATA --> S3["approvals<br/>_read_group by approver_id"]
    L["_lr_labor_data(data)"] --> LAB["Hours, sales/h, tips/h, orders/h"]
    F["_lr_floor_data()"] --> FLR["Table turnover, guests, average minutes"]
    I["_lr_inventory_data()"] --> INV["Theoretical vs waste vs count adjustment"]
    O["_lr_offline_data()"] --> OFF["Late syncs, clock skew, duplicate UUIDs"]
    DATA --> L
```

### 3.1 The tax contract: `_lr_split_taxes()`

The bar's price list is **final price, IVA included**, and the tip is a **separate line without
taxes** inside the order total. That makes the arithmetic non-obvious, so it is isolated in one
place:

```
venta (revenue)  = total − propina          # revenue = sales − tips
base             = venta − IVA              # base   = revenue − tax
IVA (tax)        = pos.order.amount_tax     # computed by Odoo core
```

`_lr_split_taxes(row)` therefore never touches the taxable base; it only derives `revenue` and `base`
from `sales`, `tips` and `tax`. **The tip never enters the taxable base** — this is repeated as a
footnote in the PDF, and the CSV prints *Venta (IVA incl.)*, *IVA*, *Base gravable*, *Propina* and
*Total cobrado* as five separate columns so a contador can reconcile them against the fiscal report.

`_lr_payroll_gap()` exists precisely to expose a mismatch in that chain: it compares the tip found on
the **lines** (`lr_is_tip = True`, sum of `price_subtotal_incl`) against `pos.order.tip_amount` and
returns `tip_gap = tip_lines − tip_reported`. The line sum is authoritative (see the field help of
`lr_is_tip`: *"no se toma de pos.order.tip_amount, que el core no llena"*), so a non-zero gap is a
signal that something wrote the header field instead of the tip product line.

### 3.2 Employee summary — `_lr_data()`

```mermaid
sequenceDiagram
    participant U as User / cron
    participant R as lr.audit.report
    participant O as pos.order
    participant L as pos.order.line
    participant E as lr.audit.event

    U->>R: _lr_data()
    R->>O: _read_group(order_domain, ["employee_id"],<br/>amount_total:sum, amount_tax:sum, id:count)
    O-->>R: (employee, total, tax, count)
    R->>O: search(order_domain).ids
    R->>L: _read_group([("order_id","in",ids),("lr_is_tip","=",True)],<br/>["lr_employee_id"], price_subtotal_incl:sum)
    L-->>R: tips per employee
    R->>E: search(_lr_event_domain())
    E-->>R: events
    R->>R: classify by kind.code → voids / discounts / comps / drawer
    R->>R: _lr_split_taxes(row) + void_pct + is_exception
    R->>R: sort desc by (voids_amount, sales) + build totals
    R->>E: _read_group(event_domain + approver_id != False)
    R-->>U: {rows, totals, alerts, approvals, thresholds, over_threshold, tip_*} 
```

Rows are keyed by employee (`0` = *"Sin empleado asignado"*), so orders without a cashier are never
dropped. Aggregation, not iteration, is used for orders and tips (`_read_group`), but events are
iterated one by one because each needs a `kind.code` classification:

| `kind.code` group | Constant in `lr_audit_report.py` | Accumulator |
| --- | --- | --- |
| `void`, `void_after_payment`, `line_deleted_sent` | `VOID_KINDS` | `voids_count`, `voids_amount` |
| `discount_override`, `price_override` | `DISCOUNT_KINDS` | `discounts_amount` |
| `comp` | `COMP_KINDS` | `comps_amount` |
| `drawer_difference` | `DRAWER_KINDS` | `drawer_difference` |

Every event also increments `exceptions` when `severity in ("warn", "critical")` and `missing_approver`
when the stored flag is set. Derived per row:

* `void_pct = voids_amount / sales * 100` (0 when there is no sale);
* `is_exception = exceptions or comps_amount or drawer_difference or missing_approver` — the set of
  rows that go to `alerts`.

Rows are sorted by `(voids_amount, sales)` descending, so the worst offender is the first line of the
report. The `totals` row is built from the same keys and then passed through `_lr_split_taxes()` too,
so the total row is arithmetically consistent with the detail rows rather than being summed from
already-derived columns.

`over_threshold` lists the rows whose `void_pct` exceeds `pos.config.lr_audit_void_max_pct`. Both
thresholds are returned (`void_threshold`, `comp_threshold`) but only the void threshold currently
drives a list — `comp_threshold` is exposed for consumers (the POS console returns it in its
`thresholds` block) and is not enforced anywhere. As the `pos.config` field help states, thresholds
**only alert**: they never block a payment, a void or a cash close.

### 3.3 Labour and productivity — `_lr_labor_data(data)`

Reads `hr.attendance` **with `sudo()`** — documented in the docstring: attendance record rules limit
each user to their own records, while this is a management report already gated to the groups that
see tips and drawer differences. The interval logic is careful about open shifts:

```mermaid
flowchart TD
    A["attendance domain:<br/>check_in at or before period end<br/>OR (check_out empty OR check_out at or after period start)"] --> B{"check_out set?"}
    B -->|"no (turno abierto)"| C["check_out = now"]
    B -->|"yes"| D["use check_out"]
    C --> E["begin = max(check_in, period_start)<br/>finish = min(check_out, period_end)"]
    D --> E
    E --> F{"finish > begin?"}
    F -->|"yes"| G["hours[employee] += (finish - begin) / 3600"]
    F -->|"no"| H["skip (shift wholly outside period)"]
    G --> I["union with employees that have sales but no hours"]
    I --> J["sales_per_hour, tips_per_hour, orders_per_hour<br/>(0.0 when hours == 0)"]
```

* A shift **open at report time counts up to `now`**, never as zero — the alternative would make a
  cashier still on the floor look infinitely unproductive.
* Shifts are **clipped to the period**, so a 20:00 → 02:00 shift appears in both days with its real
  share.
* The employee set is the **union** of employees with hours and employees with sales, so a row with
  sales but no attendance is preserved (with `hours = 0.0`), and vice versa.
* When the period contains **no attendance at all**, both exports print an explicit warning instead
  of a table of zeros: *"No hay horas de asistencia (hr.attendance) en el periodo…"*.

Totals are recomputed from the sums (not averaged from the per-row ratios), which is correct for a
time-weighted indicator.

### 3.4 Floor turnover — `_lr_floor_data()`

Only **orders with a table** (`table_id != False`) enter rotation; counter and bar sales stay in the
employee summary but out of this section, as the export footer notes. The method is defensive about
the optional `restaurant` field: if `"table_id" not in pos.order._fields`, it returns an empty
structure with `has_tables = False` instead of raising.

Duration mirrors the core semantics: **`create_date` → `date_order`**, and an order still in `draft`
is cut at `now`. Per table it aggregates orders, guests (`customer_count`), revenue, accumulated
minutes, the longest single turn and the set of distinct service days; `turns_per_day` divides the
order count by that set's size (a table used on two days of the period yields `orders / 2`).

Totals mix the two weightings deliberately: `avg_minutes` is an **order-weighted mean of the per-table
averages** (`Σ avg_minutes·orders / Σ orders`), while `max_minutes` is the maximum over tables.

### 3.5 Inventory variance — `_lr_inventory_data()`

Three **disjoint** buckets over the same period, kept separate so nothing is double counted:

| Bucket | Source | Meaning |
| --- | --- | --- |
| `theoretical` | `stock.move` with `lr_consume_event_id != False`, `state = done`, `date` in period | Recipe consumption **frozen at sale time** |
| `waste` | `lr.waste` with `date` in period | Recorded waste (manual and consumption-derived) |
| `adjustment` | `lr.inventory.count.line` with `is_counted`, of counts `state = applied` and `applied_at` in period | `counted_qty − expected_qty`: the surprise found when counting |

Every quantity is converted to the **product's UoM** before being accumulated (`uom._compute_quantity`),
because recipes may be stored in grams or litres while the product is stocked in kilos or units.
Per ingredient: `variance_pct = adjustment / theoretical * 100`,
`variance_value = adjustment * standard_price`, `theoretical_value = theoretical * standard_price`;
rows with all three buckets at zero are dropped and the rest sorted by `abs(variance_value)` so the
most expensive discrepancy is on top.

The **total** `variance_pct` is computed **in value, not in units** — summing grams of beef with
litres of beer would be meaningless, and the code says so in a comment.

### 3.6 Queue and offline — `_lr_offline_data()`

There is **no local-queue table** in the POS: the trace is the difference between the device clock
(`date_order`) and the moment the order reached the server (`create_date`). The section reports the
counts of `lr_audit_offline` (late sync, threshold 5 minutes — `SYNC_LAG_THRESHOLD_MINUTES` in
`pos_order.py`, echoed here as a hard-coded `threshold = 5.0`) and `lr_audit_clock_skew` (device clock
ahead, i.e. a payment timestamped in the future), the late amount, max/avg lag, and the number of
**repeated UUIDs** (`Σ(count − 1)`) which the POS console labels *"posible doble cobro"*.

The underlying events of this section (`offline_sync_late`, `offline_clock_skew`, `offline_duplicate`)
are sealed by the hourly cron `cron_lr_audit_offline_scan` → `pos.order._lr_audit_scan_offline()`,
described in [pos_audit_operational_capture_order_session_signals.md](../pos_audit_operational_capture/pos_audit_operational_capture_order_session_signals.md).
The report itself only reads the stored compute fields; it creates no events.

---

## 4. Exports

```mermaid
flowchart LR
    subgraph Wizard["lr.audit.report (form footer)"]
        BTN_CSV["CSV<br/>action_export_csv()"]
        BTN_PDF["PDF<br/>action_export_pdf()"]
    end
    BTN_CSV --> D1["_lr_data() + 4 helper sections"]
    BTN_PDF --> D1
    D1 --> CSV["io.StringIO → csv.writer<br/>delimiter ';', lineterminator LF<br/>utf-8-sig"]
    D1 --> PDF["reportlab SimpleDocTemplate<br/>A4 landscape, 28pt margins"]
    CSV --> F1["csv_file = BinaryBytes(...)"]
    PDF --> F2["pdf_file = BinaryBytes(...)"]
    F1 --> ACT1["ir.actions.act_url<br/>/web/content/.../csv_file?download=true"]
    F2 --> ACT2["ir.actions.act_url<br/>/web/content/.../pdf_file?download=true"]
```

Both actions recompute the whole dataset — the two exports are independent and either can be produced
without the other.

### 4.1 CSV layout

UTF-8 **with BOM** (Excel-friendly), semicolon delimiter, one document containing five stacked blocks
separated by blank rows. `_lr_csv_row(row, label=None)` renders the employee rows; the first cell of
every free-text column passes through `LrAuditPack._lr_csv_cell()` (see the evidence pack page for the
injection rule).

| Block | Header row | Notes |
| --- | --- | --- |
| Header | `Auditoría La Recaída`, company · `Periodo` · `Punto de venta` | POS prints *Todos* when `config_id` is empty |
| Employee summary | Empleado, Venta (IVA incl.), IVA, Base gravable, Propina, Total cobrado, Cuentas, Voids, Monto voids, % voids, Descuentos, Cortesías, Diferencia caja, Excepciones, Sin aprobador | followed by a `TOTAL` row |
| Tips reconciliation | `Propina en líneas TIPS`, `Propina en pos.order.tip_amount`, `Brecha de propina` | the `_lr_payroll_gap()` triple |
| Labour | Empleado, Horas, Cuentas, Cuentas/hora, Venta, Venta/hora, Propina, Propina/hora | warning rows when attendance is empty |
| Floor | Mesa, Salón, Lugares, Cuentas, Comensales, Venta, Ticket, Venta/comensal, Min. medio, Min. máx., Cuentas/día | + note that counter/bar are excluded |
| Inventory | Ingrediente, UoM, Consumo teórico, Mermas, Ajustes de conteo, Variación %, Costo teórico, Costo variación | + note that variance is the counting surprise |
| Queue/offline | key/value pairs | `Cuentas en el periodo`, late syncs, amounts, lag, skew, duplicate UUIDs |

Empty sections print an **explicit one-line "Sin…" message** rather than disappearing, so a reader can
tell "no data" from "file truncated".

### 4.2 PDF layout

Built with `reportlab` (`Table`, `TableStyle`, `Paragraph`, `SimpleDocTemplate`), landscape A4, brand
orange `#e59a24` header row, zebra striping, repeating header rows. Sections, in order:

1. Title *"La Recaída Bar — Resumen de auditoría"* plus period / POS / currency subtitle.
2. KPI strip: revenue, IVA, base, tips, total charged, orders, voids, % voids, comps, drawer.
3. *Excepciones por empleado* — the full detail table.
4. *Mano de obra y productividad* — with the attendance warning when `hours == 0`.
5. *Salón: rotación de mesa y comensales* — plus the counter/bar footnote.
6. *Variación de inventario* — plus the freezing-semantics footnote.
7. *Cola y offline*.
8. *Por encima del umbral de voids* — only when `over_threshold` is non-empty; rendered with
   `highlight=True` (red background) and the word *revisar*.
9. *Aprobaciones por encargado* — only when `approvals` is non-empty: event count and amount per
   `approver_id`, which is the separation-of-duties view of who authorised what.
10. Final paragraph restating the tip/base reconciliation: net sale excluding tips, IVA, base, tip on
    lines, tip on the header field, gap — *"La propina no forma parte de la base gravable."*

`reportlab` is imported **inside** the method, so a missing library breaks only the PDF button and
never the module import or the cron's CSV path.

---

## 5. Scheduled delivery

`cron_lr_audit_delivery` (`data/ir_cron_data.xml`) runs **daily at 07:30** on `lr.audit.report` with
`model._cron_send_delivery()`. The cron target is the *transient* model: `@api.model` methods on
wizards are callable from `ir.cron`.

```mermaid
sequenceDiagram
    participant C as ir.cron 07:30
    participant R as lr.audit.report
    participant CO as res.company
    participant M as mail.mail
    participant A as ir.attachment

    C->>R: _cron_send_delivery()
    R->>CO: sudo().search([("lr_audit_delivery_enabled","=",True)])
    loop each company with delivery enabled
        R->>R: today = context_today(with_company(company))
        alt weekly and today.weekday() != 0
            R->>R: skip (weekly = Mondays only)
        else
            R->>R: _lr_send_delivery(company, today)
        end
    end
    R-->>C: True (never raises)
```

`_lr_send_delivery(company, today)` is also bound to the **«Enviar ahora»** button
(`res.config.settings.action_lr_audit_send_now`), so the owner can push a summary without waiting for
the cron.

```mermaid
flowchart TD
    A["_lr_send_delivery(company)"] --> B["date_to = today - 1 day<br/>weekly: date_from = today - 7 · daily: date_from = date_to"]
    B --> C["create report with_company(company)"]
    C --> D["action_export_csv() + action_export_pdf()"]
    D --> E{"emails configured?"}
    E -->|"no"| E1["write lr_audit_delivery_last_error =<br/>'Sin correos configurados.' then return False"]
    E -->|"si"| F["ir.attachment sudo per file (raw bytes,<br/>res_model res.company, res_id company)"]
    F --> G["mail.mail sudo with attachment_ids"]
    G --> H{"mail.send() raised?"}
    H -->|"yes"| H1["last_error = str(exc)[:500] then return False"]
    H -->|"no"| I{"mail.state is 'exception'?"}
    I -->|"yes"| I1["last_error = failure_reason[:500] then return False"]
    I -->|"no"| J["last_sent = now, last_error = False, return True"]
```

Design decisions worth internalising:

* **Weekly means Mondays.** `date_from = today − 7`, `date_to = yesterday`: a Monday run covers the
  previous Monday-to-Sunday week, a daily run covers yesterday only. The period is computed from the
  company's timezone (`fields.Date.context_today(self.with_company(company))`), not the cron user's.
* **The cron never dies.** Exceptions from `mail.send()` are caught (`noqa: BLE001` is explicit) and
  the failure is written to `company.lr_audit_delivery_last_error`; the settings form displays
  `lr_audit_delivery_last_sent` in muted text and `lr_audit_delivery_last_error` in red. Odoo's
  `send()` also does *not* raise when no mail server is configured — it only sets
  `mail.state = "exception"`, so the state is checked separately (with `failure_reason` fallback
  *"El correo no salió."*). Without both checks a silent mail outage would look like a successful run.
* **Attachments are separate `ir.attachment` records**, not a re-read of the transient binaries, so the
  files keep working after the wizard record is vacuumed. Names are
  `auditoria-<date_from>_<date_to>.{csv,pdf}`.
* Company defaults empty ⇒ the wizard is created with `config_id` **unset**, meaning the delivery
  always covers *all* points of sale of the company.

Configuration lives in `res.config.settings` (block *9. Auditoría y reportes*):
`lr_audit_delivery_enabled`, `lr_audit_delivery_period` (`daily` / `weekly`),
`lr_audit_delivery_emails` (comma-separated, placeholder `dueno@barra.mx, contador@barra.mx`), plus
the two readonly status fields. All of them are `related` to `company_id` fields defined in
[company_audit_settings.md](../company_audit_settings.md).

---

## 6. The shared aggregation contract

```mermaid
flowchart TD
    subgraph Engine["lr.audit.report — pure @api.model helpers"]
        H1["_lr_data()"]
        H2["_lr_labor_data(data)"]
        H3["_lr_floor_data()"]
        H4["_lr_inventory_data()"]
        H5["_lr_offline_data()"]
    end
    subgraph Consumers["Consumers"]
        CSV["CSV export"]
        PDF["PDF export"]
        MAIL["scheduled delivery"]
        DASH["lr.audit.dashboard.lr_dashboard()"]
        PANEL["pos.config.lr_audit_panel()"]
    end
    CSV --> Engine
    PDF --> Engine
    MAIL --> CSV
    MAIL --> PDF
    DASH -->|"report.new(...) then the helpers"| Engine
    PANEL -->|"report.new(...) then the helpers"| Engine
```

Both non-export consumers instantiate the wizard **in memory** (`self.env["lr.audit.report"].new({...})`)
and call the helpers directly — nothing is written, no record is created:

* `lr.audit.dashboard.lr_dashboard(role, period)` builds a report with `config_id = False` and
  `date_from`/`date_to` from its own period bounds, then folds the returned totals into its `kpis`
  and the top-6 rows of each section into `panels` (`floor`, `labor`, `inventory`).
* `pos.config.lr_audit_panel(config_id, period)` does the same but **scoped to one POS**, reusing the
  same helpers so the manager console and the PDF cannot drift apart.

Because `_lr_data()` is what `_lr_labor_data()` needs (it derives productivity from the sales rows),
the dashboard and the POS panel each trigger a full employee aggregation. That is the price of the
single-source-of-truth guarantee, and it is the reason these methods use `_read_group` instead of
per-record loops wherever possible.

---

## 7. Security, privacy and compliance properties

| Property | Mechanism |
| --- | --- |
| Access to the wizard | `security/ir.access.csv`: `group_lr_audit_viewer` and `group_lr_audit_external` get full CRUD on `lr.audit.report` (it is a transient wizard with no business data of its own). |
| Download authorisation | Both exports go through `/web/content`, which enforces the caller's read access on the record and its attachments. |
| Company isolation | Every domain carries `("company_id", "=", self.company_id.id)`; `company_id` is a required field on the wizard. The delivery cron iterates companies and casts with `with_company()`. |
| Privilege escalation scope | `lr.audit.event` is read with `sudo()` for aggregation (the report is already gated by audit groups), and `hr.attendance` is read with `sudo()` with the reason documented in the docstring. The POS console's own gate is stricter (audit viewer or `base.group_system`). |
| No PII beyond what auditing needs | PINs are never recorded (only the *fact* of a failed PIN, via `lr.audit.event`); the report adds no new personal data — it only aggregates what the event, order and attendance tables already hold. |
| Tip / tax separation | Tips are excluded from the taxable base in every export and the reconciliation gap is surfaced, not hidden. |
| Spreadsheet injection | CSV free-text cells are prefixed with `'` when starting with `=`, `+`, `-`, `@` (`LrAuditPack._lr_csv_cell`). |
| Failure transparency | Scheduled delivery errors are stored on the company and shown in the settings form; attendance-less periods print an explicit warning instead of zeros. |
| Read-only with respect to audit evidence | The report **creates no `lr.audit.event`** and modifies no POS record: it is a pure reader, so producing reports can never alter the hash chain. |
| Transient footprint | `TransientModel` + `ir.attachment`: exports are vacuumed by Odoo's autovacuum; only mail deliveries leave durable attachments. |

---

## 8. Operations and known constraints

* **Menu path.** *Punto de venta → Auditoría La Recaída → Resumen de auditoría (PDF/CSV)*
  (`menu_lr_audit_report`, sequence 6 of the root menu declared with
  `group_lr_audit_viewer, group_lr_audit_external`). The same wizard is reachable from
  *Ajustes → 9. Auditoría y reportes*.
* **Default period is the month to date**, not yesterday — a manual run of the PDF answers "how are we
  doing this month" by default.
* **Multiple full aggregations per export.** Each export calls `_lr_data()` once for the employee
  table and then re-derives the four sections; the dashboard and the POS panel do the same. Reports
  over a full quarter with many events are the heaviest path in the addon.
* **`_lr_data()` resolves `Order.search(order_domain).ids`** in memory to feed the tip-line domain;
  the safety valve is the employee count, not the order count.
* **`comp_threshold` is exposed but unused** for flagging: only `void_pct` produces an
  `over_threshold` list. The comp KPI is still shown; the alert list is voids-only by design today.
* **Offline threshold duplication.** `SYNC_LAG_THRESHOLD_MINUTES` lives in `pos_order.py`; the report
  returns `threshold = 5.0` as a literal for display. Changing the event-scan threshold must be
  mirrored here or the PDF caption will lie.
* **No `table_id` field ⇒ empty floor section.** With a POS install that has no restaurant tables,
  `_lr_floor_data()` returns `has_tables = False` and both exports print "Sin cuentas con mesa".
* **`reportlab` must be installed** for the PDF (and therefore for the delivery cron, which produces
  both files). A missing library currently surfaces as a delivery failure in
  `lr_audit_delivery_last_error`, not as an import error.
* **Mail server required for delivery.** Without an outgoing server, `mail.state` becomes `exception`
  and the error is recorded — the cron still reports success and keeps running.

---

## 9. Related documentation

* [audit_reporting_and_review.md](../audit_reporting_and_review.md) — the parent module: how the
  dashboard, reports, daily review and evidence pack compose the reporting layer.
* [audit_reporting_and_review_dashboard.md](audit_reporting_and_review_dashboard.md) — the role-based
  dashboard that calls these helpers.
* [audit_reporting_and_review_daily_review.md](audit_reporting_and_review_daily_review.md) — the daily
  exception checklist (sibling, not an input).
* [audit_reporting_and_review_evidence_pack.md](audit_reporting_and_review_evidence_pack.md) —
  `lr.audit.pack` and the shared `_lr_csv_cell()` helper.
* [audit_taxonomy_and_events.md](../audit_taxonomy_and_events.md) — `lr.audit.event` / `kind` /
  `reason`, the event catalogue whose codes this report classifies (`VOID_KINDS`, `DISCOUNT_KINDS`,
  `COMP_KINDS`, `DRAWER_KINDS`).
* [company_audit_settings.md](../company_audit_settings.md) — the `res.company` delivery flags and
  `pos.config` thresholds.
* [pos_audit_operational_capture.md](../pos_audit_operational_capture.md) — the POS-side capture
  (orders, tips, offline flags, PIN failures) feeding the aggregation.
* [la_recaida_audit_addon.md](../../la_recaida_audit_addon.md) — the whole addon.
* [audit_compliance_and_quality_assurance.md](../../../audit_compliance_and_quality_assurance.md) —
  the audit and QA area overview.
