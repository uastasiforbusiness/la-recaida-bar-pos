# KDS Printing (`la_recaida_kds_addon_printing`)

Physical **comanda printing** layer of the *La Recaída KDS* addon: two models —
`kds.printer` (`extra-addons/la_recaida_kds/models/kds_printer.py`) and
`kds.print.job` (`extra-addons/la_recaida_kds/models/kds_print_job.py`) — that render
80 mm ESC/POS tickets for the **bar** and **kitchen** stations and deliver them over
raw TCP (port 9100 by default) to Ethernet thermal printers.

The design goal is that **printing never blocks the POS and never loses a comanda**:

* the ticket payload is rendered *inside* the transaction that creates/sends the order,
  so an aborted transaction prints nothing;
* the socket is opened *after the commit*, in a background thread, so the POS sync
  does not wait on a printer;
* every ticket is persisted first as a `kds.print.job` row, so a printer that is
  off-line at that moment is retried by a cron with exponential back-off.

Everything that decides **what** is printed (line visibility, stations, delta
quantities, course firing) lives in `pos.order.line` — see
[board and state](la_recaida_kds_addon_board_and_state.md). Everything that renders
**paper on demand** from the browser (reprint ticket, pre-bill) lives in the
controller — see [screens](la_recaida_kds_addon_screens.md). This page documents the
network printing pipeline only.

---

## 1. Position inside the KDS addon

```mermaid
flowchart TB
    subgraph Triggers["Disparadores (pos.order.line)"]
        CRE["create()<br/>linea nueva enviada a estacion"]
        WRI["write() qty++<br/>delta de comanda"]
        CRS["restaurant.order.course<br/>write(fired=True)"]
    end

    subgraph Board["la_recaida_kds_addon_board_and_state"]
        PRINT["_kds_print()<br/>agrupa por order + station"]
    end

    subgraph Printing["Esta pagina: impresion fisica"]
        QUEUE["kds.printer._queue_ticket()<br/>busca impresoras y arma payload"]
        TICKET["_ticket_bytes()<br/>ESC/POS 48 columnas"]
        JOB["kds.print.job<br/>cola persistente"]
        POST["cr.postcommit.add()<br/>_dispatch_jobs()"]
        SEND["_send_once()<br/>_send_payload() socket TCP"]
    end

    subgraph Edge["Destinos"]
        BAR["Impresora Barra<br/>IP:9100"]
        KIT["Impresora Cocina<br/>IP:9100"]
        VIRT["virtual-printers<br/>9101 / 9102 (dev)"]
    end

    subgraph Recovery["Recuperacion"]
        CRON["ir_cron_kds_print_retry<br/>cada 1 minuto"]
        BTN["Boton Reintentar<br/>action_retry()"]
    end

    CRE --> PRINT
    WRI --> PRINT
    CRS --> PRINT
    PRINT --> QUEUE
    QUEUE --> TICKET
    QUEUE --> JOB
    QUEUE --> POST
    POST --> SEND
    SEND --> BAR
    SEND --> KIT
    SEND -.-> VIRT
    CRON --> SEND
    BTN --> CRON
```

Manifest dependencies are only `point_of_sale` and `pos_restaurant`, plus the XML
data loaded by `extra-addons/la_recaida_kds/__manifest__.py`:

| Artifact | Role |
| --- | --- |
| `views/kds_printer_views.xml` | List/form for `kds.printer`, "Probar" button, menu *Impresoras* (`path=lr-impresion`) |
| `views/kds_print_job_views.xml` | Read-only list for `kds.print.job`, "Reintentar" button, menu *Cola de impresión* (`path=lr-cola-impresion`) |
| `data/ir_cron_data.xml` | Cron `ir_cron_kds_print_retry` → `model._cron_retry()`, every 1 minute |
| `security/ir.access.csv` | Model access for `kds.printer` and `kds.print.job` |
| `security/la_recaida_kds_security.xml` | Multi-company record rule on `kds.printer` |

Both menus are restricted to `point_of_sale.group_pos_manager`.

---

## 2. Domain model

```mermaid
erDiagram
    RES_COMPANY ||--o{ KDS_PRINTER : owns
    KDS_PRINTER ||--o{ KDS_PRINT_JOB : "recibe trabajos"
    POS_ORDER ||--o{ KDS_PRINT_JOB : origin
    RESTAURANT_FLOOR ||--o{ KDS_PRINTER : "alcance (opcional)"
    RESTAURANT_TABLE ||--o{ KDS_PRINTER : "alcance (opcional)"
    RESTAURANT_TABLE }o--|| RESTAURANT_FLOOR : "floor_id"

    KDS_PRINTER {
        char name
        m2o company_id
        selection station "bar|kitchen"
        char ip
        int port "default 9100"
        bool auto_print
        bool active
        m2m lr_floor_ids
        m2m lr_table_ids
    }

    KDS_PRINT_JOB {
        m2o printer_id "required, cascade"
        m2o order_id "set null"
        selection station
        m2o company_id "related, stored"
        binary payload "attachment"
        selection state "pending|sent|failed"
        int attempts
        datetime next_attempt_at
        datetime last_attempt_at
        datetime sent_at
        text last_error
    }
```

### 2.1 `kds.printer`

An **Ethernet ESC/POS** printer anchored to one station of one company.

| Field | Semantics |
| --- | --- |
| `station` | `bar` or `kitchen`. Only orders whose lines were classified into this station generate tickets here |
| `ip` / `port` | Raw TCP target. Validated on write (see §2.3) |
| `auto_print` | Master switch per printer. `False` keeps the printer for manual `print_test` only |
| `company_id` | Required; `_queue_ticket` filters on the order's company |
| `lr_floor_ids` | *Salas atendidas*. Empty **and** `lr_table_ids` empty → the printer serves **everything** |
| `lr_table_ids` | *Mesas atendidas*. Table-level override inside the floor scope |
| `active` | Only active printers are queued |

### 2.2 `kds.print.job`

A **persistent outbox row**: one row per (ticket × matching printer), created in the
same transaction as the order change.

| Field | Semantics |
| --- | --- |
| `printer_id` | Required, `ondelete="cascade"`, indexed |
| `order_id` | `ondelete="set null"` — the job outlives the order, so the audit trail of "we tried to print this" survives |
| `company_id` | `related="printer_id.company_id"`, stored + indexed (multi-company reporting/filters) |
| `payload` | `fields.Binary(attachment=True, required=True)`: the exact ESC/POS byte stream |
| `state` | `pending` → `sent` \| `failed` |
| `attempts` | Counter, compared against `_MAX_ATTEMPTS = 5` |
| `next_attempt_at` | Schedule for the next try; set at creation to `now()` |
| `last_attempt_at`, `sent_at`, `last_error` | Diagnostics shown in the list view |

`_payload_bytes()` normalises whatever the ORM hands back — `BinaryValue`
(`.content`), base64 `str` (decoded), or raw `bytes`.

### 2.3 Target validation

`KdsPrinter._check_network_target` (`@api.constrains("ip", "port")`) rejects:

* anything that is not a parseable IP address;
* **loopback, link-local, and non-private addresses** — the printer must sit on the
  bar's private LAN;
* ports outside `1..65535`.

This makes the model a deliberately narrow SSRF surface: an operator mis-typing the
field cannot point the server at `127.0.0.1` or at an Internet host. The module also
declares `USB_DEVICE_RE = ^/dev/(?:usb/lp|ttyUSB|ttyACM|lp)\d+$` as an allow-list for
local device paths; the shipped implementation is network-only, so the constant is a
hardening artefact rather than an active code path.

---

## 3. Station scoping — `_lr_accepts(order)`

```mermaid
flowchart TD
    A{"Sin lr_floor_ids<br/>y sin lr_table_ids?"} -->|si| ALL["Imprime todo"]
    A -->|no| B{"order.table_id existe?"}
    B -->|no| NO["No imprime<br/>venta de mostrador fuera de alcance"]
    B -->|si| C{"Mesa en lr_table_ids?"}
    C -->|si| YES["Imprime"]
    C -->|no| D{"Sala de la mesa<br/>en lr_floor_ids?"}
    D -->|si| YES
    D -->|no| NO
```

A printer with **no scope** is the default and prints every order of its station
(including counter sales). As soon as a floor or a table is set, the printer becomes
zone-bound and **orders without a table are excluded** — this is the mechanism used to
give Cocina only the dining room and Barra the whole venue, or vice versa.

---

## 4. Ticket rendering — `_ticket_bytes(order, station, lines, qty_by_line)`

Rendered in Python, 80 mm paper, `COLS = 48` (`COLS_BOLD = 24` because double-width
halves the columns).

### 4.1 Byte-level layout

| Step | Bytes | Meaning |
| --- | --- | --- |
| Init | `\x1b@` | ESC/POS reset |
| Code page | `\x1bt\x00` | PC437 — covers Spanish accents |
| Header | `\x1ba\x01`, `\x1d!\x11` | Centered, double-size `La Recaída Bar` |
| Station | `\x1d!\x01` | `COCINA` / `BARRA`, plus ` - AGREGADO` for delta tickets |
| Body | `\x1ba\x00` | Left aligned: `<mesa|nombre> <HH:MM>` |
| Note | `\x1d!\x01` + wrapped lines | `NOTA CLIENTE` block, wrapped at 48 |
| Separator | `-` × 48 | |
| Lines | `\x1d!\x01` … `\x1d!\x00` | `<qty>x <display_name>` wrapped at 24 |
| Modifiers | | Category attributes + custom attributes, comma-joined, wrapped at 45 |
| Footer | `-` × 48, `order.name` | |
| Cut | `\n\n\n` + `\x1dV\x00` | Feed and full cut |

### 4.2 Table label resolution

The header label falls back in this order:

1. `Mesa <table_number>` when `order.table_id` is set;
2. `order.floating_order_name` (pos_restaurant floating orders);
3. `order.preset_id.name`;
4. `order.name` when it is not the placeholder `"/"`;
5. `Mostrador`.

Time is rendered with `fields.Datetime.context_timestamp(order, ...)` so the ticket
carries the venue's local `HH:MM`, not UTC.

### 4.3 Delta tickets

When `qty_by_line` is passed (a line was **increased** after the ticket was already
sent — see `PosOrderLine.write`):

* the header gains ` - AGREGADO`;
* `lines` is filtered to lines present in the delta with a positive quantity;
* the printed quantity is the **delta**, never `line.qty`, because reprinting `line.qty`
  would duplicate what the kitchen already has on paper.

If the delta is empty, `_ticket_bytes` returns `b""` and `_queue_ticket` short-circuits
with `False` — no empty ticket, no job row.

### 4.4 ESC/POS injection defence

`_enc()` removes every control character except tab and newline
(`[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]`) before encoding to `cp437` with
`errors="replace"`. A customer note, a product name or a modifier therefore cannot
smuggle printer commands (cash-drawer kick, cut, font switch) into the stream.

### 4.5 Order-level note and split checks

`order.general_customer_note` is printed as `NOTA CLIENTE`. When empty, the code falls
back to the split root's note **only if `lr_split_root_id` exists on the model**
(`"lr_split_root_id" in order._fields`), keeping the addon installable without the
split-check addon (see
[split check](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_split_check.md)).

---

## 5. Queue and post-commit dispatch

```mermaid
sequenceDiagram
    participant POS as POS sync / ORM
    participant Line as pos.order.line
    participant Printer as kds.printer
    participant Job as kds.print.job
    participant PC as cr.postcommit
    participant Thread as Thread _dispatch_jobs
    participant Net as Impresora TCP 9100

    POS->>Line: create / write qty++ / course fired
    Line->>Line: _kds_print() agrupa por (order, station)
    Line->>Printer: _queue_ticket(order, station, lines, qty_by_line)
    Printer->>Printer: search active + auto_print + company
    Printer->>Printer: filtered(_lr_accepts)
    Printer->>Printer: _ticket_bytes()
    Printer->>Job: create([...]) con BinaryBytes(payload)
    Printer->>PC: postcommit.add(_dispatch_jobs(job_ids, dbname, uid, context))
    Printer-->>Line: True
    Line-->>POS: respuesta sin esperar a la impresora
    Note over POS,PC: COMMIT
    PC->>Thread: arranca hilo daemon con cursor propio
    Thread->>Job: browse(job_ids)._send_once()
    Job->>Net: _send_payload(ip, port, bytes) timeout 3s
    Net-->>Job: ok / OSError
    Job->>Job: write(state, attempts, next_attempt_at, last_error)
    Thread->>Thread: cr.commit() y cr.close()
```

Key properties of `_queue_ticket`:

* **Fan-out**: one job row per matching printer, so a station with two printers (bar
  counter + terrace) prints both, and each printer retries independently.
* **No ORM/cursor in the thread before it is needed**: `_dispatch_jobs` opens its own
  `db_connect(dbname).cursor()` and a fresh `api.Environment(cr, uid, context)`
  (`extra-addons/la_recaida_kds/models/kds_printer.py`). It runs after the commit, when
  the request's transaction no longer exists.
* **UUID-free correlation**: `jobs.ids` is captured in the closure, so the thread sends
  exactly the rows it created.
* **Never fails the order**: `PosOrderLine._kds_print` wraps the whole loop in
  `try/except` and only logs (`"KDS: fallo al imprimir comanda"`). A printer problem
  cannot roll back a sale.

`_send_payload(ip, port, payload)` is deliberately ORM-free: it opens
`socket.create_connection((ip, port), timeout=3)`, `sendall`s the payload and returns a
boolean, logging a warning on `OSError`. Because it touches nothing but the socket, it
is safe both in the post-commit thread and in a cron worker.

---

## 6. Job lifecycle and retry

```mermaid
stateDiagram-v2
    [*] --> pending: _queue_ticket crea el job
    pending --> sent: _send_once ok<br/>sent_at = now
    pending --> pending: fallo y attempts < 5<br/>next_attempt_at = now + min(2^attempts, 60) min
    pending --> failed: fallo y attempts >= 5
    failed --> pending: action_retry (attempts = 0)
    sent --> pending: action_retry
    sent --> [*]
    failed --> [*]
```

### 6.1 `_send_once()`

Iterates with `self.sudo()` — the cron runs as a user that has **no write rights on the
queue** (see §9), and the job belongs to the system, not to the cashier who triggered
the comanda. For each job it writes `attempts`, `last_attempt_at` and one of:

* `state="sent"`, `sent_at=now`, `last_error=False` on success;
* on failure, `last_error="No se pudo conectar con la impresora."` and either
  `state="failed"` (after `_MAX_ATTEMPTS = 5`) or `state="pending"` with
  `next_attempt_at = now + min(2 ** attempts, 60) minutes`.

Back-off schedule for a printer that stays off-line: **2 → 4 → 8 → 16 minutes**, then
the job is marked `failed` on the fifth attempt (≈30 minutes of retrying), so a broken
printer stops generating load and becomes visible in the *Cola de impresión* list
(decorated `decoration-danger` for `failed`, `decoration-warning` for `pending`,
`decoration-success` for `sent`).

### 6.2 `_cron_retry(limit=50)`

Called by `ir_cron_kds_print_retry` every minute
(`extra-addons/la_recaida_kds/data/ir_cron_data.xml`). It selects
`state = pending` and `next_attempt_at <= now` ordered by `next_attempt_at, id`, capped
at 50 rows per run, and reuses the same `_send_once()` — so the cron path and the
post-commit path share one code path and one outcome-recording routine.

### 6.3 `action_retry()`

The only manual lever (button *Reintentar* in the job list, `type="object"`, hidden for
`sent` rows). It resets `state="pending"`, `attempts=0`,
`next_attempt_at=now`, clears `last_error`, and lets the next cron tick (≤ 1 minute)
pick the job up again. It does **not** resend immediately, which keeps the
"one socket writer" property.

---

## 7. Manual connectivity test — `print_test()`

The *Probar* button on `kds.printer` sends a small banner (init, PC437, centered bold
`La Recaída Bar`, `PRUEBA DE IMPRESION`, feed + cut) **synchronously** and reports the
result:

* gated by `self.env.user.has_group("point_of_sale.group_pos_manager")` →
  `AccessError`, because it opens an outbound TCP connection from the Odoo container;
* any printer that did not answer is collected and re-raised as a `UserError` naming the
  unreachable printers, so the operator sees the failure in the UI instead of in the
  logs.

This is the one place where the request thread waits on the network; it is an explicit,
manager-only, diagnostic action.

---

## 8. Integration points with the rest of the system

```mermaid
flowchart LR
    subgraph KDS["la_recaida_kds"]
        BS["board_and_state<br/>pos.order.line"]
        SC["screens<br/>KdsController"]
        PR["printing (esta pagina)<br/>kds.printer · kds.print.job"]
    end

    subgraph Ext["Otros modulos"]
        OPS["la_recaida_pos_ops<br/>lr_split_root_id · split checks"]
        BRAND["la_recaida_branding<br/>comanda.js · pos_shell.js"]
        BRIDGE["pos_hardware_printing_bridge<br/>virtual_printers · epos_usb_bridge"]
        DEPLOY["container_deployment_and_bootstrap<br/>docker-compose virtual-printers"]
    end

    BS -->|"_kds_print / _queue_ticket"| PR
    SC -->|"reimpresion HTML, no TCP"| BS
    OPS -->|"nota del split root"| PR
    BRIDGE -->|"impresoras virtuales para QA"| PR
    DEPLOY --> BRIDGE
    BRAND -.->|"no imprime a red"| BS
```

| Counterpart | Relationship |
| --- | --- |
| [board and state](la_recaida_kds_addon_board_and_state.md) | **Caller.** `PosOrderLine._kds_print()` groups lines by `(order_id, kds_station)` and calls `kds.printer._queue_ticket`; deltas are passed via `qty_by_line`. `create()` (new lines), `write()` (qty increase), `restaurant.order.course.write(fired=True)` and `unlink()`/cancel (`partial_cancel`/`cancel` events) are the triggers |
| [screens](la_recaida_kds_addon_screens.md) | `KdsController./kds/ticket` renders a **browser** 80 mm ticket (`window.print()`) for reprints. It shares the payload semantics but never touches `kds.printer` — no socket from the controller |
| [split check](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_split_check.md) | Provides `pos.order.lr_split_root_id`, used as the note fallback when a check has no note of its own |
| [pos_hardware_printing_bridge](../pos_hardware_printing_bridge.md) | ePOS/SOAP bridge for the *cash* printer (`pos.printer`) and the **virtual ESC/POS servers** used to validate KDS tickets without hardware |
| [container deployment](../../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md) | The `virtual-printers` service in `docker-compose.yml` exposes `:9100` (panel), `:9101` (Barra), `:9102` (Cocina) and `:9103` (Caja ePOS) |

**Note that receipt printing is out of scope here.** The customer receipt goes through
Odoo's own `pos.printer` (`printer_type=epson_epos`) and the ePOS bridge; this module
only prints *station comandas*.

---

## 9. Security model

| Principal | `kds.printer` | `kds.print.job` |
| --- | --- | --- |
| `point_of_sale.group_pos_user` | read | — |
| `point_of_sale.group_pos_manager` | CRUD | read |

(from `extra-addons/la_recaida_kds/security/ir.access.csv`). The queue is therefore
**write-protected for every human user**: only `sudo()` code paths (`_queue_ticket`,
`_send_once`, `action_retry`) mutate it. A cashier cannot fabricate a job, cannot mark
one `sent`, and — since there is no write access — cannot exfiltrate the binary payload
through the list view in practice beyond the manager group.

Additional properties:

* Multi-company isolation via `ir.access` rule `rule_kds_printer_company`
  (`company_id in company_ids + [False]`);
* `print_test` requires the POS manager group (outbound TCP from the server);
* IP/port constraints block loopback, link-local and public targets (§2.3);
* ESC/POS control characters are stripped before encoding (§4.4);
* the ticket only exposes kitchen-facing data: table/preset label, quantities, product
  display names, course name, modifiers and notes. **No prices** ever reach a station
  printer or the customer pickup screen.

---

## 10. Configuration and verification

### 10.1 Production

1. *Point of Sale → KDS → Impresoras* (`path=lr-impresion`): create one `kds.printer`
   per physical printer with name, station (`Barra`/`Cocina`), IP, port (9100 default),
   `auto_print`, and optionally the floor/table scope.
2. Press **Probar** to verify the TCP path from the Odoo container to the printer.
3. Send a test comanda from the POS; confirm it in *Cola de impresión*
   (`path=lr-cola-impresion`). `failed` rows expose `last_error` and the *Reintentar*
   button.

Do **not** configure Odoo's native *preparation printers* on the same `pos.config`: they
would duplicate every comanda. `scripts/configure_virtual_printers.py` states this
explicitly and only touches `kds.printer` rows plus the `epson_epos` receipt printer.

### 10.2 Development / QA without hardware

The `virtual-printers` service in `docker-compose.yml` runs `scripts/virtual_printers.py`
and listens as a raw ESC/POS emulator on `:9101` (Barra) and `:9102` (Cocina), storing
decoded tickets under `TICKET_DIR`. Register the printers with:

```bash
CONFIRM_DESTRUCTIVE=1 docker compose exec \
  -e CONFIRM_DESTRUCTIVE=1 -e VIRTUAL_PRINTER_HOST=<ip-lan> \
  odoo odoo shell -d odoo_pos --no-http < scripts/configure_virtual_printers.py
```

The script is **read-only without `CONFIRM_DESTRUCTIVE=1`**, validates
`VIRTUAL_PRINTER_HOST` as an IP (same private-network rule as the model), and creates
`VIRTUAL Barra` / `VIRTUAL Cocina` `kds.printer` rows pointing at the emulators.
End-to-end KDS coverage runs with `npm run test:kds` in `qa/package.json`
(Playwright, `specs/kds.spec.mjs`).

---

## 11. Operating characteristics and maintenance notes

* **Throughput shape**: ticket rendering is cheap (string assembly); the only I/O is a
  3-second-timeout TCP write per job, executed off the request thread.
* **Ordering**: `_queue_ticket` creates job rows in printer order; the cron picks them
  by `next_attempt_at, id`, so retries of older tickets are attempted before newer ones.
  There is no strict guarantee that a station prints ticket A before ticket B when one
  was queued post-commit and the other by cron.
* **Growth**: `sent` rows are retained indefinitely (no autovacuum in this addon). The
  queue doubles as the print audit trail; if volume becomes a problem, prune `sent`
  rows older than the retention window with a scheduled `unlink` on `kds.print.job`.
* **Multi-printer duplicates** are intentional (fan-out), not a bug: if two printers on
  the same station share the same floor scope, both print the same comanda.
* **Printer off-line at service time** is fully degraded, never fatal: the order
  proceeds, the job sits `pending`, the cron retries with back-off, the operator can
  press *Reintentar*. The job keeps `order_id` (or loses it if the order is deleted,
  `ondelete="set null"`) so the failed print stays traceable.
* **Changing paper/encodings**: `COLS`, `COLS_BOLD` and `_enc()` are the single place to
  adapt for a 58 mm printer (32 columns) or a different code page; the rest of the
  layout is expressed through them.
