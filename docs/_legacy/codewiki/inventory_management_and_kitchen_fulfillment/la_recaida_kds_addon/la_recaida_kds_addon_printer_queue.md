# KDS Printer Queue (`kds.printer` / `kds.print.job`)

The printer queue is the physical-fulfilment half of the La Recaída KDS addon: it turns a
kitchen/bar *comanda* into ESC/POS bytes for an 80 mm thermal printer, **persists** the
pending ticket in the database, and delivers it over raw TCP **after** the Odoo transaction
commits, with a progressive retry and a dead-letter state that an operator can requeue.

Two models implement it:

| Model | File | Role |
|---|---|---|
| `kds.printer` | `extra-addons/la_recaida_kds/models/kds_printer.py` | Printer registry, network hardening, station/floor/table scoping, ESC/POS payload builder, ticket enqueueing |
| `kds.print.job` | `extra-addons/la_recaida_kds/models/kds_print_job.py` | Persistent queue: one row per (ticket × printer), delivery state machine, retry backoff, cron and manual retry |

Everything the queue prints is triggered by the line lifecycle documented in
[la_recaida_kds_addon_line_lifecycle.md](la_recaida_kds_addon_line_lifecycle.md); the web
board that shows the same tickets on screen lives in
[la_recaida_kds_addon_kds_board_http.md](la_recaida_kds_addon_kds_board_http.md).

---

## 1. Where the module fits

```mermaid
flowchart LR
    subgraph KDS["la_recaida_kds addon"]
        LINE["pos.order.line / restaurant.order.course<br/>_kds_print (line lifecycle)"]
        PR["kds.printer<br/>registry + ESC/POS builder"]
        JOB[("kds.print.job<br/>persistent queue")]
        CRON["ir.cron<br/>_cron_retry (1 min)"]
    end
    subgraph EXT["Outside the addon"]
        NET["Printer on bar LAN (TCP 9100)"]
        VP["virtual-printers container<br/>:9101 bar / :9102 kitchen"]
        MENU["Backend menus<br/>Impresoras / Cola de impresion"]
    end
    LINE --> PR --> JOB --> NET
    JOB --> VP
    CRON --> JOB
    MENU --> PR
    MENU --> JOB
```

Dependencies declared in `extra-addons/la_recaida_kds/__manifest__.py`: `point_of_sale` and
`pos_restaurant`. The queue's XML data (`views/kds_printer_views.xml`,
`views/kds_print_job_views.xml`, `data/ir_cron_data.xml`, `security/ir.access.csv`) ships
with the same addon, so the queue is always installed together with the rest of the KDS.

Related pages:

* [la_recaida_kds_addon.md](../la_recaida_kds_addon.md) — addon overview
* [la_recaida_kds_addon_line_lifecycle.md](la_recaida_kds_addon_line_lifecycle.md) — what triggers a print
* [la_recaida_kds_addon_kds_board_http.md](la_recaida_kds_addon_kds_board_http.md) — `/kds`, `/kds/ticket` reprints
* [operational_scripts_virtual_printers.md](../../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_virtual_printers.md) — emulators used for testing
* [la_recaida_pos_ops_split_check.md](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon/la_recaida_pos_ops_split_check.md) — `lr_split_root_id`, consulted for the customer note fallback

---

## 2. `kds.printer` — the registry

`kds.printer` describes a physical printer and knows how to build a ticket for it.

### Fields

| Field | Type | Notes |
|---|---|---|
| `name` | Char, required | Display name |
| `company_id` | Many2one `res.company`, required, indexed | Defaults to `self.env.company`; printers are matched against `order.company_id` |
| `station` | Selection `bar` / `kitchen`, required | Which production station this printer serves |
| `ip` | Char, required | **Validated**: must be a private IP literal (no DNS name) |
| `port` | Integer, default `9100`, required | Validated 1–65535 |
| `auto_print` | Boolean, default `True` | If unchecked, the printer is skipped by `_queue_ticket` (manual prints only) |
| `lr_floor_ids` | Many2many `restaurant.floor` | Scope by floor |
| `lr_table_ids` | Many2many `restaurant.table` | Scope by table |
| `active` | Boolean, default `True` | Only active printers receive queued tickets |

### Scope resolution (`_lr_accepts`)

Printer scope is a two-level allow-list evaluated per order:

```mermaid
flowchart TD
    A["_lr_accepts(order)"] --> B{"lr_floor_ids and lr_table_ids both empty?"}
    B -- "yes" --> ALL["Accepts every order"]
    B -- "no" --> C{"order.table_id set?"}
    C -- "no" --> NO["Rejects: counter sales are not<br/>printed by a scoped printer"]
    C -- "yes" --> D{"table in lr_table_ids?"}
    D -- "yes" --> YES["Accepts"]
    D -- "no" --> E{"table.floor_id in lr_floor_ids?"}
    E -- "yes" --> YES
    E -- "no" --> NO
```

Practical consequence: a printer that declares a scope never receives tickets for orders
without a table (bar counter / takeaway), which is the documented behaviour of the field
help text.

### Network hardening (`_check_network_target`)

A `@api.constrains("ip", "port")` guard was added after the SSRF finding recorded in
`audit_findings.json` (*"Printer IP/port not validated — SSRF risk via kds.printer.create"*):

* The host must parse as an IP address with `ipaddress.ip_address` — hostnames are rejected.
* Loopback, link-local and any non-private address are rejected, so `127.0.0.1`,
  `169.254.169.254` (cloud metadata) and public IPs cannot be used as print targets.
* The port must be in `1..65535`.

Because loopback is rejected, the emulated printers in the `virtual-printers` container
(docker-compose.yml, ports 9101/9102) must be addressed by a private LAN/container IP —
exactly what `scripts/configure_virtual_printers.py` enforces through the
`VIRTUAL_PRINTER_HOST` variable, which it validates with `ipaddress.ip_address` before
writing any `kds.printer` record.

> `USB_DEVICE_RE` (`^/dev/(?:usb/lp|ttyUSB|ttyACM|lp)\d+$`) is defined in the module as a
> reserved allow-list pattern for USB device nodes; the current model exposes only Ethernet
> printers (`ip` + `port`), so no code path consumes it yet.

### Manual connectivity test (`print_test`)

`print_test()` performs an immediate, synchronous socket write — it does **not** go through
the queue — and is restricted to `point_of_sale.group_pos_manager` (raises `AccessError`
otherwise). The payload is a minimal ESC/POS banner: init, PC437 code page, centred bold
`La Recaída Bar`, `PRUEBA DE IMPRESION`, feed and cut. Any unreachable printer is collected
and reported in a single `UserError` listing the failed display names. It is exposed as the
**Probar** button on the printer list view.

---

## 3. Ticket composition (`_ticket_bytes`)

The payload is built **inside** the transaction so that the physical layout is a pure
function of the order state, and it is stored as a binary attachment (never re-rendered
later). Print width constants: `COLS = 48` (80 mm paper), `COLS_BOLD = 24` (double-width
capable columns).

### Layout

| Block | Content | ESC/POS |
|---|---|---|
| Init | `ESC @`, code page `ESC t 0` | PC437 covers Spanish accents |
| Header | Centred, double size: `La Recaída Bar` | `ESC a 1`, `GS ! 0x11` |
| Station | `COCINA` or `BARRA` (plus ` - AGREGADO` for delta tickets) | bold |
| Context line | Table label + `HH:MM` in the order's timezone | left aligned, `ESC a 0` |
| Customer note | `NOTA CLIENTE` header + note wrapped to 48 cols | present only if a note exists |
| Separator | `-` × 48 | |
| Lines | `qty`x `product.display_name` wrapped to 24 cols, bold; course name; modifiers; line note — all indented 3 spaces, wrapped to 45 cols | `GS ! 0x01` / `GS ! 0x00` |
| Footer | separator, `order.name`, 3 feeds, cut | `GS V 0` |

Details worth knowing:

* **Table label resolution order**: `table_id.table_number` → `floating_order_name` →
  `preset_id.name` → `order.name` (when not `/`) → `Mostrador`.
* **Customer note fallback**: `order.general_customer_note`, and if empty and the field
  `lr_split_root_id` exists on `pos.order`, the note of the split root check. This closes the
  gap reported in `audit_findings.json` for split checks.
* **Modifiers**: `line.attribute_value_ids.display_name` plus
  `custom_attribute_value_ids`, rendered as `attr: value` when a custom text value exists.
* **Note source per line**: `line.customer_note or line.note`.
* **Quantities**: printed as `int` when the value is whole, otherwise as-is.
* **Safety**: `_enc()` strips control characters
  (`[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]`, keeping tab and newline) before encoding to
  `cp437` with `errors="replace"`. A customer note or product name therefore cannot inject
  arbitrary ESC/POS commands (e.g. a cut or a cash-drawer kick).

### Delta tickets

`_queue_ticket(order, station, lines, qty_by_line=None)` supports a *delta* mode used when a
quantity is increased on an already-sent line (see the line-lifecycle page). When
`qty_by_line` is supplied:

* lines are filtered down to those with a positive delta (`lines.filtered(...)`), so only the
  added quantity is printed;
* the station label becomes `<STATION> - AGREGADO`;
* if no line survives the filter, `_ticket_bytes` returns `b""` and **no job is created**
  (`_queue_ticket` returns `False`).

This is the fix for the audit finding *"Delta print on qty increase … prints full line data"*.

---

## 4. Delivery pipeline

```mermaid
sequenceDiagram
    participant POS as POS sync / backend
    participant Line as pos.order.line
    participant Pr as kds.printer
    participant Job as kds.print.job
    participant Th as Print thread
    participant Hw as ESC/POS printer
    POS->>Line: create / write (send to station, course fire, qty increase)
    Line->>Pr: _kds_print -> _queue_ticket(order, station, lines, qty_by_line)
    Pr->>Pr: search station + active + auto_print + company_id
    Pr->>Pr: filter _lr_accepts(order)
    Pr->>Pr: _ticket_bytes, abort if empty payload
    Pr->>Job: sudo().create one job per printer (payload as BinaryBytes)
    Pr->>POS: cr.postcommit.add(_dispatch_jobs)
    Note over POS,Job: Nothing is sent before commit -- a rolled back transaction never prints
    POS->>Th: after commit, daemon thread opens its own cursor
    Th->>Job: browse(ids)._send_once()
    Job->>Hw: _send_payload(ip, port, bytes) TCP, 3 s timeout
    Hw-->>Job: success or OSError
    Job->>Job: write attempts, last_attempt_at, state, next_attempt_at
    Th->>Job: cr.commit()
```

Key design points:

1. **Payload inside the transaction, socket outside it.** `_queue_ticket` renders the bytes
   and creates the `kds.print.job` rows inside the current transaction. The socket is opened
   only from the `postcommit` hook, so the POS sync never waits for a printer and an aborted
   transaction produces no paper.
2. **`_dispatch_jobs` runs in a daemon thread with its own cursor** (`db_connect(dbname)` →
   `api.Environment(cr, uid, context)` → `_send_once()` → `commit()`; `rollback()` +
   `_logger.exception` on failure). It touches neither the ORM of the request nor its cursor,
   which is why `_send_payload` is a plain function that only uses `socket`.
3. **`_send_payload(ip, port, payload)`** uses `socket.create_connection(..., timeout=3)` and
   returns `bool`, logging a warning on `OSError`.
4. **Fan-out**: one job per matching printer, so a station with two printers produces two
   independent tickets with independent retry state.

### Job lifecycle

```mermaid
stateDiagram-v2
    [*] --> pending: job created at commit
    pending --> sent: _send_payload returns True (sent_at, last_error cleared)
    pending --> pending: failure and attempts below 5 (backoff of min(2^attempts, 60) minutes)
    pending --> failed: failure and attempts reached 5
    failed --> pending: action_retry (attempts reset to 0, next_attempt_at = now)
    sent --> pending: action_retry (manual reprint)
    sent --> [*]
```

* `_MAX_ATTEMPTS = 5`. The first attempt happens right after commit; each failure computes
  `next_attempt_at = now + timedelta(minutes=min(2 ** attempts, 60))`, i.e. 2, 4, 8 and 16
  minutes for attempts 1–4, giving roughly half an hour of tolerance for a powered-off or
  rebooting printer before the row is parked as `failed`.
* `_send_once()` iterates `self.sudo()`: the cron runs under a user without rights on the
  queue, and a job belongs to the system, not to the cashier who fired the order. Every
  attempt is written back with `attempts`, `last_attempt_at`, and either
  `state=sent`/`sent_at` or `last_error` + next schedule.
* `action_retry()` (the **Reintentar** button in the *Cola de impresión* list) resets `state`,
  `attempts`, `next_attempt_at` and `last_error` so the next cron tick picks the job up again.

This persistent queue is the remediation of the audit finding *"Blocking print / ticket loss
on printer failure (no retry, no queue persistence)"*: a failed ticket is no longer lost
silently — it stays in `pending` or `failed` and is visible in the backend.

### Cron retry

`extra-addons/la_recaida_kds/data/ir_cron_data.xml` registers the job
`ir_cron_kds_print_retry` — *KDS: reintentar comandas pendientes* — on `model_kds_print_job`,
with `code = model._cron_retry()`, `interval_number = 1`, `interval_type = minutes`,
`active = True`.

`_cron_retry(limit=50)` searches `state = pending` and `next_attempt_at <= now`, ordered by
`next_attempt_at, id`, and caps the batch at 50 jobs per run; it returns the number of jobs
processed. The cap plus the ordering prevents a stalled printer from blocking the whole
queue behind it.

---

## 5. `kds.print.job` — the persistent queue

| Field | Type | Notes |
|---|---|---|
| `printer_id` | Many2one `kds.printer`, required, indexed, `ondelete="cascade"` | Deleting a printer removes its history |
| `order_id` | Many2one `pos.order`, indexed, `ondelete="set null"` | Kept for traceability even if the order is removed |
| `station` | Selection `bar` / `kitchen`, required | Denormalised for filtering |
| `company_id` | Related stored `printer_id.company_id`, indexed | Multi-company reporting |
| `payload` | Binary, required, `attachment=True` | Raw ESC/POS bytes, stored as an `ir.attachment` so the queue table stays small |
| `state` | Selection `pending` / `sent` / `failed`, default `pending`, indexed | Drives the cron domain |
| `attempts` | Integer, default `0` | Compared against `_MAX_ATTEMPTS` |
| `next_attempt_at` | Datetime, default `now`, indexed | Scheduler cursor for the cron |
| `last_attempt_at` | Datetime | Last socket attempt |
| `sent_at` | Datetime | Delivery confirmation |
| `last_error` | Text | Human-readable failure reason |

`_order = "create_date desc, id desc"` so the newest ticket is on top of the list view.

`_payload_bytes()` normalises the stored value across Odoo representations: `BinaryValue`
→ `.content`, `str` → `base64.b64decode`, otherwise raw `bytes`. It is required because the
value round-trips through `ir.attachment` and may be read back in any of those shapes.

### Access control

`extra-addons/la_recaida_kds/security/ir.access.csv`:

| Model | Group | Rights |
|---|---|---|
| `kds.printer` | `point_of_sale.group_pos_user` | read |
| `kds.printer` | `point_of_sale.group_pos_manager` | create / read / write / delete |
| `kds.print.job` | `point_of_sale.group_pos_manager` | read |

The job list view is declared with `create="false" edit="false" delete="false"`, so the queue
is an append-only audit surface for managers: the only allowed interaction is the
`action_retry` button. All writes performed by the queue itself (`create`, `write` in
`_send_once`, `action_retry`, `_queue_ticket`) use `sudo()`.

Menus (both under the KDS root menu, manager-only): **Impresoras** (`path="lr-impresion"`,
sequence 3) and **Cola de impresión** (`path="lr-cola-impresion"`, sequence 4). The job list
colours rows by state (`decoration-danger` failed, `decoration-warning` pending,
`decoration-success` sent).

---

## 6. Configuration and operations

### Registering printers

1. Backend → *KDS* → **Impresoras** → new record: name, station, private IP, port, optional
   floor/table scope, `auto_print`.
2. Press **Probar** to send the ESC/POS test banner. Only `group_pos_manager` may do this.
3. Fire a test order and watch *Cola de impresión*: rows should move to `sent` immediately.

### Local / staging with emulated printers

`docker-compose.yml` defines the `virtual-printers` service (`scripts/virtual_printers.py`):

| Port | Emulated device |
|---|---|
| 9100 | Web panel with the last tickets + `/health` |
| 9101 | Barra, ESC/POS raw TCP (target of `kds.printer` station `bar`) |
| 9102 | Cocina, ESC/POS raw TCP (target of `kds.printer` station `kitchen`) |
| 9103 | Caja, Epson ePOS HTTP (POS receipt printer, not this queue) |

`scripts/configure_virtual_printers.py` creates/updates `VIRTUAL Barra` (9101) and
`VIRTUAL Cocina` (9102) as `kds.printer` records with `auto_print=True` and cleared
floor/table scopes, plus the `VIRTUAL Caja` receipt printer. It is read-only unless
`CONFIRM_DESTRUCTIVE=1` is set, and it requires `VIRTUAL_PRINTER_HOST` to be a valid IP —
the emulated printers must be reachable on the private container network, since loopback and
non-private addresses are rejected by the model constraint.

### Troubleshooting checklist

| Symptom | Where to look |
|---|---|
| Nothing printed but order sent | *Cola de impresión*: is there a row? No row → no matching printer (station, `auto_print`, `active`, company, or floor/table scope) or the order has no table on a scoped printer |
| Row stuck in `pending` | Check `last_error`, `attempts`, `next_attempt_at`; confirm the cron *KDS: reintentar comandas pendientes* is active and firing every minute |
| Row in `failed` | 5 attempts exhausted; fix the network/printer, then **Reintentar** |
| `print_test` raises `UserError` | IP/port unreachable; the message lists the failing printers |
| Constraint error on save | `ip` is not a literal private IP (hostnames, own IP addresses and the `169.254.x.x` range are rejected) or `port` is out of range |
| Ticket text missing accents | Payload is encoded as PC437; characters outside the code page are replaced, not escaped |

Diagnostics are visible without shell access: the printer list view exposes IP, port,
station, scopes and the **Probar** button, and the job list view exposes `attempts`,
`next_attempt_at`, `sent_at` and `last_error` (hidden column, toggle with `optional="hide"`).

---

## 7. Design invariants

1. **No printing before commit.** Payload creation and job insertion share the request
   transaction; the socket is only touched from `cr.postcommit`.
2. **No silent loss.** Every delivery attempt is persisted with `attempts`, timestamps and a
   reason; unrecoverable failures land in `failed` where a manager sees them.
3. **Retry is bounded and spaced.** Five attempts with exponential backoff capped at 60
   minutes, drained by a per-minute cron in batches of 50.
4. **The queue belongs to the system.** Reads/writes for delivery use `sudo()`, while the
   queue UI is read-only for POS managers.
5. **A printer can only be a printer.** IP literal, private range, valid port — no hostnames,
   no loopback, no metadata endpoints.
6. **Ticket bytes are a function of the order.** Nothing is re-rendered at send time, so a
   retried ticket is byte-identical to the original.
