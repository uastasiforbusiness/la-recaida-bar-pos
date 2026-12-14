# La Recaída KDS Addon (`la_recaida_kds`)

The **Kitchen Display System (KDS)** addon of La Recaída Bar: it turns the POS order
lines into live preparation tickets for two stations — **Barra** (`bar`) and **Cocina**
(`kitchen`) — drives their state from *por preparar* to *entregado*, and prints
ESC/POS comandas to Ethernet ticket printers through a persistent queue that survives
printer outages.

- **Odoo module:** `la_recaida_kds` — version `20.0.1.6.0`
- **Depends on:** `point_of_sale`, `pos_restaurant`
- **Manifest:** `extra-addons/la_recaida_kds/__manifest__.py`
- **Category / License:** Point of Sale / LGPL-3
- **Parent module page:** [inventory_management_and_kitchen_fulfillment](../inventory_management_and_kitchen_fulfillment.md)

The addon is deliberately dependency-light: it ships its own zero-cost KDS (the manifest
summary is *"Pantalla de comandas para Barra y Cocina (KDS) sin costo"*) instead of
relying on a paid IoT/kitchen-display service. Printers are reached directly over TCP
socket 9100, and the two screens it serves (`/kds`, `/lr/pickup/...`) are plain
server-rendered HTML pages that poll JSON-RPC endpoints.

---

## 1. Architecture Overview

```mermaid
flowchart TB
    subgraph frontend["Browser surfaces"]
        BOARD["/kds?station=bar|kitchen<br/>3-column live board"]
        PICKUP["/lr/pickup/config/token<br/>public customer screen"]
        TICKET["/kds/ticket and /kds/cuenta<br/>80mm thermal documents"]
    end

    subgraph controller["controllers/kds.py — KdsController"]
        R1["/kds/data"]
        R2["/kds/set"]
        R3["/lr/pickup/data"]
        R4["/kds/ticket, /kds/cuenta"]
    end

    subgraph models["models/"]
        LINE["pos.order.line<br/>KDS state + guards"]
        ORDER["pos.order<br/>cancel event"]
        COURSE["restaurant.order.course<br/>course firing"]
        CAT["pos.category.kds_station"]
        PRINTER["kds.printer<br/>ESC/POS bytes"]
        JOB["kds.print.job<br/>persistent queue"]
    end

    subgraph infra["Infrastructure"]
        SOCK["TCP socket :9100"]
        CRON["ir.cron every 1 min<br/>_cron_retry()"]
        THREAD["postcommit daemon thread"]
        VP["virtual-printers<br/>(dev emulator, 9100-9103)"]
    end

    BOARD --> R1
    BOARD --> R2
    PICKUP --> R3
    TICKET --> R4
    R1 --> LINE
    R2 --> LINE
    R3 --> LINE
    R4 --> LINE
    LINE --> CAT
    LINE --> PRINTER
    COURSE --> LINE
    ORDER --> LINE
    PRINTER --> JOB
    PRINTER --> THREAD
    THREAD --> SOCK
    CRON --> JOB
    JOB --> SOCK
    SOCK --> VP
```

### Layering

| Layer | Responsibility | Files |
|---|---|---|
| **Presentation** | Server-rendered HTML/CSS/JS pages (`PAGE`, `PICKUP`, `TICKET`, `CUENTA` string templates) + JSON-RPC polling | `controllers/kds.py` |
| **Domain** | Station routing, per-line KDS state machine, comanda event variants, write guards | `models/pos_order_line.py`, `models/pos_order.py`, `models/pos_category.py`, `models/restaurant_order_course.py` |
| **Output** | ESC/POS payload rendering, printer scoping by floor/table, persistent send queue with retry + backoff | `models/kds_printer.py`, `models/kds_print_job.py` |

Everything that *creates* KDS work is server-side: the POS frontend never writes
`kds_state`, `kds_sent_at` or any other technical field. The single mutation entry point
for state is the `kds_set_state()` method, reachable through `/kds/set`.

---

## 2. Sub-module Documentation

Detailed documentation lives in the following sub-pages:

| Sub-module | Page | Scope |
|---|---|---|
| **KDS board & HTTP surface** | [la_recaida_kds_addon_kds_board_http.md](la_recaida_kds_addon/la_recaida_kds_addon_kds_board_http.md) | Routes (`/kds`, `/kds/data`, `/kds/set`, `/kds/ticket`, `/kds/cuenta`, `/lr/pickup/*`), ticket grouping per table+course, event ranking, secure public pickup view, printed HTML documents |
| **Line lifecycle & station routing** | [la_recaida_kds_addon_line_lifecycle.md](la_recaida_kds_addon/la_recaida_kds_addon_line_lifecycle.md) | `pos.order.line` KDS fields, `_kds_visible()` / `_kds_prep_ready()` predicates, `kds_set_state()` transitions, internal-write sentinel `_LR_KDS_INTERNAL`, `create`/`write`/`unlink` hooks, partial-cancel flagging, `pos.category.kds_station`, course firing with row locks |
| **Printer queue & ESC/POS output** | [la_recaida_kds_addon_printer_queue.md](la_recaida_kds_addon/la_recaida_kds_addon_printer_queue.md) | `kds.printer` network validation and floor/table scoping, `_ticket_bytes()` layout (PC437, 48/24 columns), delta tickets for added quantities, `kds.print.job` queue, post-commit dispatcher thread, exponential backoff and cron retry |

---

## 3. Core Data Model

```mermaid
classDiagram
    class PosCategory {
        +kds_station : bar|kitchen|none
    }
    class PosOrderLine {
        +kds_station : computed stored
        +kds_state : new|preparing|ready|done
        +kds_sent_at : datetime
        +kds_started_at : datetime
        +kds_ready_at : datetime
        +kds_done_at : datetime
        +lr_kds_event : new|modified|partial_cancel|cancel
        +lr_kds_confirmed_at : datetime
    }
    class KdsPrinter {
        +name
        +station : bar|kitchen
        +ip, port
        +auto_print : bool
        +lr_floor_ids
        +lr_table_ids
    }
    class KdsPrintJob {
        +printer_id
        +order_id
        +station
        +payload : Binary
        +state : pending|sent|failed
        +attempts
        +next_attempt_at
        +last_error
    }
    class RestaurantOrderCourse {
        +fired : bool
    }

    PosCategory "1" --o "*" PosOrderLine : "routes station"
    PosOrderLine "*" --> "1" RestaurantOrderCourse : "course_id"
    KdsPrinter "1" --o "*" KdsPrintJob : "queue per printer"
```

`kds_station` is **computed and stored** from the product's POS categories: `kitchen`
wins over `bar`, and a line whose categories map to `none` gets no station and therefore
never reaches a board or a printer.

---

## 4. End-to-End Comanda Flow

```mermaid
sequenceDiagram
    participant POS as POS frontend
    participant ORM as pos.order.line
    participant KDS as PosOrderLine.create / write
    participant PR as kds.printer
    participant Q as kds.print.job
    participant TH as postcommit thread
    participant P as "Printer ip:9100"
    participant CR as "ir.cron (1 min)"

    POS->>ORM: order synced (lines created)
    ORM->>KDS: create(vals_list)
    KDS->>KDS: mark kds_sent_at, lr_kds_event = new or modified
    KDS->>KDS: _kds_visible_lines()
    KDS->>PR: _queue_ticket(order, station, lines)
    PR->>PR: _ticket_bytes() builds ESC/POS payload
    PR->>Q: create pending jobs (sudo)
    PR->>TH: cr.postcommit.add(_dispatch_jobs)
    TH->>Q: _send_once() in own cursor
    TH->>P: socket sendall
    P-->>TH: ok -> state sent
    TH-->>Q: failure -> pending + backoff, or failed after 5 attempts
    CR->>Q: _cron_retry(limit=50) every minute
```

The payload is rendered *inside* the transaction but the socket is opened *after* the
commit, in a daemon thread with its own cursor. Two consequences:

1. the POS sync never waits for a printer (a dead printer cannot block the till), and
2. an aborted transaction never prints anything.

---

## 5. Lifecycle of a Command Line

```mermaid
stateDiagram-v2
    [*] --> new: "line created with kds_sent_at (or course fired)"
    new --> preparing: "kds_set_state('preparing') + kds_started_at"
    preparing --> ready: "kds_set_state('ready') + kds_ready_at"
    ready --> done: "kds_set_state('done') + kds_done_at"
    new --> new: "recall: kds_set_state('new') resets all timestamps + event=new"
    preparing --> new: recall
    ready --> new: recall
    done --> [*]: "line leaves the board (no longer _kds_visible)"
```

A line is on the board **only while** `_kds_visible()` is true: it has an order, a
station, `qty > 0`, is not a refund, its course (if any) is fired, the order is not
`cancel`, `kds_sent_at` is set and `kds_state != done`. Payment deliberately does not
remove a line from the board — kitchen tickets survive the payment of the check.

**Event variants** (`lr_kds_event`) tell the station *why* a card changed, and are
combined per ticket with a gravity order
`new (0) < modified (1) < partial_cancel (2) < cancel (3)`:

| Event | Raised when |
|---|---|
| `new` | line is first sent to a station (or after a recall) |
| `modified` | a line is added to a check that already had a sent comanda, or a visible line's quantity increases |
| `partial_cancel` | a sent line's quantity decreases, or a sent line is unlinked — the surviving lines of the ticket are flagged |
| `cancel` | the whole order is cancelled (`pos.order.write(state='cancel')`) |

Cancelled tickets are *not* silently removed: they stay on the board in red until the
station confirms them, which sets `kds_state='done'` plus `lr_kds_confirmed_at`.

---

## 6. Board Endpoints and Screens

```mermaid
flowchart LR
    subgraph kdsboard["Station board /kds"]
        D["POST /kds/data<br/>jsonrpc, auth=user"]
        S["POST /kds/set<br/>jsonrpc, auth=user"]
        T["GET /kds/ticket<br/>reprint comanda"]
        C["GET /kds/cuenta<br/>pre-check"]
    end
    subgraph pickup["Customer pickup screen"]
        PP["GET /lr/pickup/config_id/token<br/>auth=public"]
        PD["POST /lr/pickup/data<br/>jsonrpc, auth=public, csrf=False"]
    end

    D -->|"pos.order.line._kds_board_lines(station)"| DB[("pos_order_line")]
    S -->|"kds_set_state()"| DB
    T --> DB
    C --> DB
    PP --> PD
    PD -->|"_kds_pickup_data(config=...)"| DB
```

- **`/kds`** renders a 3-column board (*Por preparar / En preparación / Listo*) that
  polls `/kds/data` every 5 s, beeps when the count of `new` tickets grows, updates the
  tab title with the pending count, and exposes per-line and per-ticket buttons
  (*Empezar / Listo / Entregar*, *Recall*, *Imprimir*, *Cuenta*).
- **Grouping:** tickets are keyed by `(table, course)` so that several checks of the same
  table (split checks) show as **one** kitchen ticket; bar tabs without a table are
  grouped by order. Tickets are sorted by descending age in minutes; a card turns red
  after 10 minutes.
- **`/lr/pickup/<config_id>/<token>`** is the customer-facing TV screen. It is `auth=public`
  but protected by the POS config's `access_token`, compared with `odoo.tools.consteq`
  and embedded in JS via `json.dumps(...).replace("<", "\\u003c")`. It shows only product
  names and quantities — no prices, no internal notes.
- **`/kds/ticket`** and **`/kds/cuenta`** return 80 mm HTML documents that auto-print via
  `window.print()`; all free text is escaped with `markupsafe.escape`.

Every route calls `KdsController._check()`, which raises `request.not_found()` (not a
`403`, so the surface is not enumerable) unless the user belongs to
`point_of_sale.group_pos_user`. The ticket/check routes additionally require
`order.has_access("read")`.

Full details: [board & HTTP surface](la_recaida_kds_addon/la_recaida_kds_addon_kds_board_http.md).

---

## 7. Printing Subsystem

```mermaid
flowchart TB
    A["pos.order.line create / write / course fired"] --> B["_kds_print(qty_by_line=None)"]
    B --> C{"group by (order, station)"}
    C --> D["KdsPrinter._queue_ticket()"]
    D --> E{"printers active<br/>station + company + auto_print<br/>and _lr_accepts(order)"}
    E -->|none| Z["return False (no print)"]
    E -->|N printers| F["_ticket_bytes() -> BinaryBytes"]
    F --> G["create kds.print.job rows (sudo)"]
    G --> H["cr.postcommit.add(_dispatch_jobs)"]
    H --> I["Thread: own cursor, _send_once(), commit"]
    I --> J{"socket ok?"}
    J -->|yes| K["state=sent, sent_at"]
    J -->|no| L["attempts+1, pending + next_attempt_at backoff min(2^n, 60) min"]
    L --> M{"attempts >= 5?"}
    M -->|yes| N["state=failed"]
    M -->|no| O["ir.cron _cron_retry() picks it up"]
```

Key properties:

- **Printer scoping.** A printer with no `lr_floor_ids`/`lr_table_ids` prints everything;
  with scope configured it only prints comandas from tables of those floors/tables, and
  it ignores table-less (counter) sales. `_check_network_target()` rejects non-private,
  loopback or link-local IPs and ports outside `1..65535` — the printer must live on the
  bar's private network.
- **ESC/POS layout.** Init, codepage PC437 (Spanish accents), 48-column paper, 24-column
  bold wrapping, dashed separators, "La Recaída Bar" header with the station label
  (`BARRA` / `COCINA`, plus `- AGREGADO` for delta tickets), table label, client note,
  items with course, modifiers and notes, order name, feed and cut. Control characters
  are stripped before encoding so a note cannot inject ESC/POS commands.
- **Delta tickets.** When a visible line's quantity increases, only the difference is
  printed (`qty_by_line`), instead of duplicating what was already sent.
- **Never-break contract.** `_kds_print()` swallows all exceptions and logs them: a
  printing failure must never break order creation or sync.
- **`print_test`** is restricted to `point_of_sale.group_pos_manager`; ACLs give POS
  users read access to `kds.printer`, CRUD to managers, and read on `kds.print.job` only
  to managers (the queue itself is manipulated with `sudo()` by the cron and the
  dispatcher).

Full details: [printer queue & ESC/POS output](la_recaida_kds_addon/la_recaida_kds_addon_printer_queue.md).

---

## 8. Security and Integrity Rules

| Rule | Mechanism |
|---|---|
| Only the server sets `kds_sent_at` | `_lr_check_kds_sent_write()` raises `AccessError` on any client change |
| Only the server sets KDS technical state | `_lr_check_kds_technical_write()` blocks direct writes to `kds_state`, timestamps and event fields for every non-internal context |
| Internal mutations are possible | Context sentinel `lr_kds_internal=_LR_KDS_INTERNAL` (a private object identity, not a guessable string) |
| Board mutations go through one method | `kds_set_state()` is `@api.private`, reachable only via `/kds/set` |
| Station validation | `/kds/set` filters lines by `kds_station == station` and skips `cancel` orders |
| Public pickup view | `pos.config.access_token` compared with `consteq` |
| Printer target sanity | `_check_network_target()` private-network IP + valid port |
| Concurrency | Course firing takes a `SELECT ... FOR UPDATE` row lock (`_lr_lock_courses`) so two requests cannot print the same comanda twice |
| XSS | `markupsafe.escape` on every interpolated value in tickets/checks; `esc()` helpers in the browser templates |

---

## 9. Integration with Other Modules

```mermaid
flowchart LR
    KDS["la_recaida_kds"]
    BRAND["la_recaida_branding<br/>CSS tokens, fonts, logo,<br/>LrSalonCart, notify"]
    OPS["la_recaida_pos_ops<br/>split check, order type,<br/>lr.pos.operation log"]
    EMP["la_recaida_employees<br/>lr_skip_capacity_check"]
    AUD["la_recaida_audit<br/>audit surfaces"]
    INV["la_recaida_inventory<br/>consumption on order line"]
    INFRA["runtime/dev: virtual_printers.py<br/>:9100-:9103 emulators"]

    KDS -->|"static CSS/fonts/logo URLs in /kds and /lr/pickup"| BRAND
    OPS -->|"lr_kds_internal context, kds fields copied on split,<br/>lrSentLines() uses kds_sent_at"| KDS
    EMP -->|"context flags on line writes"| KDS
    AUD -.->|"reads KDS state columns"| KDS
    INV -.->|"same line lifecycle"| KDS
    KDS -->|"TCP 9100 ESC/POS"| INFRA
```

- **`la_recaida_branding`** — the `/kds` and `/lr/pickup` pages load
  `/la_recaida_branding/static/src/css/fonts.css`, `tokens.css` and the logo, and the POS
  shell uses `kds_sent_at` to decide whether a check can still be modified. See
  [la_recaida_branding_addon](../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md).
- **`la_recaida_pos_ops`** — split/combine/undo operations run with
  `lr_kds_internal=_LR_KDS_INTERNAL`, and `lr_split_apply` copies the KDS fields to the
  new child line, marking a *partial* copy as `kds_state='done'` (a split redistributes
  an already-sent comanda, it does not create a new task) and passing
  `lr_skip_kds_print=True` to avoid reprinting. The POS frontend helper `lrSentLines()`
  blocks deleting lines that already carry `kds_sent_at`. See
  [la_recaida_pos_ops_split_check](../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon/la_recaida_pos_ops_split_check.md).
- **`la_recaida_employees`** — capacity guards on order lines are bypassed for
  structural operations via `lr_skip_capacity_check`. See
  [la_recaida_employees_addon](../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md).
- **`la_recaida_inventory`** — the same `pos.order.line` lifecycle triggers recipe
  consumption; KDS merely observes the lines. See
  [la_recaida_inventory_addon](la_recaida_inventory_addon.md).
- **Operational infrastructure** — `scripts/virtual_printers.py` runs ESC/POS emulators on
  ports 9100–9103 in `docker-compose.yml` (`virtual-printers` service) so the queue and
  payloads can be exercised without hardware; the USB ESC/POS transport is handled
  separately by `scripts/epos_usb_bridge.py`. See
  [runtime deployment & operational resilience](../runtime_deployment_and_operational_resilience.md),
  [operational_scripts_virtual_printers](../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_virtual_printers.md)
  and
  [operational_scripts_epos_usb_bridge](../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_epos_usb_bridge.md).
- **QA** — `npm run test:kds` in `qa/package.json` runs the Playwright KDS suite
  (`specs/kds.spec.mjs`). See
  [qa_and_audit](../audit_compliance_and_quality_assurance/qa_and_audit.md).

---

## 10. Extension Points and Configuration

| Task | Where |
|---|---|
| Route a product's comanda to a station | `pos.category.kds_station` (`bar` / `kitchen` / `none`) — a category without routing excludes the product from the KDS |
| Add a station | `STATIONS` in `controllers/kds.py`, the `station` selections in `pos.order.line`, `kds.printer` and `kds.print.job`, plus the board's `H`/`NEXT`/`LABEL` maps |
| Register a printer | `kds.printer` (station, IP, port, `auto_print`, optional floor/table scope) |
| Change retry policy | `KdsPrintJob._MAX_ATTEMPTS` (5) and the `min(2 ** attempts, 60)` backoff in `_send_once()` |
| Change the cron cadence | `extra-addons/la_recaida_kds/data/ir_cron_data.xml` (`1` minute, `model._cron_retry()`) |
| Change paper width | `COLS` / `COLS_BOLD` in `models/kds_printer.py` (48 / 24 for 80 mm) |

---

## 11. Known Boundaries and Notes

- The board is **session-scoped**: `_kds_board_lines()` only returns lines whose
  `order.session_id.state == 'opened'` and caps the result at 300 lines, so a closed POS
  session stops feeding the board by design.
- The station board polls (5 s). There is no websocket/bus push: the beep is triggered
  client-side by a growing `new` count.
- `USB_DEVICE_RE` (an allow-list for `/dev/usb/lp*`, `/dev/ttyUSB*`, `/dev/ttyACM*`,
  `/dev/lp*`) is declared in `models/kds_printer.py` as the safe pattern for a future USB
  path field, but `KdsPrinter` currently only prints over the network; USB printers are
  served by the ePOS bridge described in
  [operational_scripts_epos_usb_bridge](../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_epos_usb_bridge.md).
- The browser HTML templates use `%%` escaping in CSS/JS because they are `%`-formatted
  Python strings; any edit to those constants must preserve that.
