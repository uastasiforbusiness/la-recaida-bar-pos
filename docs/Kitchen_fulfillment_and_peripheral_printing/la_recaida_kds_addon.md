# La Recaída KDS Addon (`la_recaida_kds`)

Odoo 20 addon `extra-addons/la_recaida_kds` (version `20.0.1.6.0`, license LGPL-3,
`depends: ["point_of_sale", "pos_restaurant"]`) that implements the bar's **Kitchen
Display System**: live *comanda* boards for **Barra** and **Cocina**, a customer-facing
pickup TV, and 80 mm ESC/POS ticket printing to Ethernet thermal printers.

It is the customisation used instead of a paid KDS product: a kitchen/bar display built
directly on `pos.order.line`, so the board survives page reloads, POS syncs, split checks
and refunds without a second source of truth.

![KDS con recall](../capturas/kds-recall.png)

This page is the **entry point** for the addon. It explains what the addon does, how its
three internal halves fit together, and how it connects to the rest of the La Recaída
suite. The detailed behaviour of each half lives in the sub-pages linked below.

* Parent page: [Kitchen fulfillment and peripheral printing](../Kitchen_fulfillment_and_peripheral_printing.md)
* Sibling module: [POS hardware printing bridge](pos_hardware_printing_bridge.md) — the
  external Epson ePOS bridge for the cash-drawer / receipt printer (different transport,
  different hardware).

---

## 1. Sub-module documentation index

The addon is documented as three sub-modules. Read the one you need:

| Sub-module | Page | Scope |
|---|---|---|
| **Board & comanda state** | [la_recaida_kds_addon_board_and_state.md](la_recaida_kds_addon/la_recaida_kds_addon_board_and_state.md) | Station routing (`pos.category.kds_station`), the `kds.*` fields on `pos.order.line`, the `new → preparing → ready → done` state machine, course firing, cancellation / partial-cancel / recall, and the server-only write guards. |
| **Screens** | [la_recaida_kds_addon_screens.md](la_recaida_kds_addon/la_recaida_kds_addon_screens.md) | The `KdsController` HTTP surface: `/kds`, `/kds/data`, `/kds/set`, `/kds/ticket`, `/kds/cuenta`, `/lr/pickup/<config>/<token>`, `/lr/pickup/data`, the four inline HTML templates and their polling JavaScript. |
| **Printing** | [la_recaida_kds_addon_printing.md](la_recaida_kds_addon/la_recaida_kds_addon_printing.md) | `kds.printer` (scope by floor/table, IP validation) and `kds.print.job` (persistent queue, post-commit dispatch thread, exponential back-off retry cron), plus the 48-column ESC/POS payload builder. |

---

## 2. Purpose and design constraints

The addon answers one operational question: **what is still owed by the bar and by the
kitchen right now?** Four rules shape every method in it (they are the KDS slice of
`docs/pos-invariantes.md`):

| Rule | Consequence |
|---|---|
| **Paying and delivering are independent** | Closing a table prints and sends nothing; the board keeps showing handled-but-undelivered items. |
| **Sending to a station is idempotent** | `kds_sent_at` is the single source of truth; re-firing a course or re-syncing an order never duplicates a comanda. |
| **A dead printer never blocks a sale** | Any print error is logged and swallowed; the payload is retried later from a persistent queue. |
| **The KDS state is server-only** | A POS client cannot write `kds_state` over RPC to hide an unprepared item; only the KDS screen endpoint and internal flows can. |

---

## 3. Position in the system

```mermaid
flowchart TB
    subgraph Devices["Bar devices"]
        TAB["Tablet de estacion<br/>/kds?station=bar|kitchen"]
        TV["TV mostrador<br/>/lr/pickup/&lt;config_id&gt;/&lt;token&gt;"]
        POS["POS frontend<br/>pos_restaurant sync"]
    end

    subgraph KDS["la_recaida_kds"]
        CTL["screens<br/>KdsController"]
        STATE["board and state<br/>pos.order.line + pos.order + courses"]
        PRINT["printing<br/>kds.printer + kds.print.job"]
    end

    subgraph Physical["Hardware"]
        P1["Impresora Barra<br/>TCP 9100 ESC/POS"]
        P2["Impresora Cocina<br/>TCP 9100 ESC/POS"]
        VIRT["virtual-printers<br/>emulador 9100-9103"]
    end

    TAB -->|"/kds, /kds/data, /kds/set"| CTL
    TV -->|"/lr/pickup/data"| CTL
    POS -->|"sync pos.order.line"| STATE
    CTL -->|"_kds_board_lines, kds_set_state"| STATE
    STATE -->|"_kds_print()"| PRINT
    PRINT -->|"post-commit socket"| P1
    PRINT -->|"post-commit socket"| P2
    PRINT -.->|"pruebas locales"| VIRT
```

### Cross-module relationships

| Relationship | Module / artefact | What it does |
|---|---|---|
| **State carrier** | `point_of_sale`, `pos_restaurant` | `pos.order.line`, `pos.order`, `restaurant.order.course`, `pos.category`, `pos.config.access_token` (used for the public pickup token). |
| **Split / combine checks** | [la_recaida_pos_ops_addon](../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon.md), [split check page](../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_split_check.md) | Copies/moves lines between checks while preserving `kds_*` fields, and calls `_lr_flag_partial_cancel` when a sent line is removed. `lr_split_root_id` is read by the ticket and pre-bill renderers so a table ticket covers every check at that table. |
| **Front-end look** | [la_recaida_branding_addon](../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md) | The board's HTML links `/la_recaida_branding/static/src/css/fonts.css`, `tokens.css` and `logo.png`, and uses the design tokens (`--lr-bg`, `--lr-accent`, `--lr-sand`, …). |
| **Inventory 86** | [la_recaida_inventory_addon](../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon.md) | "86" (out-of-stock) flags and recipe consumption ride on the same POS order lines; the KDS board is unaffected by them by design. |
| **Audit trail** | [la_recaida_audit_addon](../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon.md) | POS operations (including printed comandas) are logged through `lr.pos.operation` / auditlog rules defined in the audit and pos_ops addons. |
| **Runtime** | [container deployment & bootstrap](../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md) | `docker-compose.yml` mounts `./extra-addons` into Odoo 20 and runs the `virtual-printers` service that emulates the Barra (`9101`) and Cocina (`9102`) ESC/POS printers plus the `:9100` ticket panel. |

---

## 4. Addon anatomy

```
extra-addons/la_recaida_kds/
├── __init__.py                 # imports models + controllers
├── __manifest__.py             # depends: point_of_sale, pos_restaurant
├── controllers/
│   ├── __init__.py
│   └── kds.py                  # KdsController + 4 inline HTML templates
├── models/
│   ├── pos_category.py         # kds_station (bar | kitchen | none)
│   ├── pos_order_line.py       # kds_* fields, guards, board queries, _kds_print
│   ├── pos_order.py            # cancel -> lr_kds_event = cancel
│   ├── restaurant_order_course.py  # course firing with SELECT ... FOR UPDATE
│   ├── kds_printer.py          # ESC/POS payload + post-commit dispatch
│   └── kds_print_job.py        # persistent queue + retry
├── security/
│   ├── la_recaida_kds_security.xml   # multi-company rule for kds.printer
│   └── ir.access.csv                 # pos_user: read printer; pos_manager: crud
├── data/ir_cron_data.xml       # "KDS: reintentar comandas pendientes" (1 min)
└── views/                      # pos_category, kds, kds_printer, kds_print_job
```

| File | Responsibility |
|---|---|
| `models/pos_order_line.py` | Heart of the addon: KDS fields, visibility predicates (`_kds_prep_ready`, `_kds_visible`), `kds_set_state`, board queries (`_kds_board_lines`), pickup aggregation (`_kds_pickup_data`), send-on-create/course logic and the two write guards. |
| `models/pos_order.py` | Marks pending lines as `cancel` events when an order is cancelled (skipped for internal writes via the `lr_kds_internal` context sentinel). |
| `models/restaurant_order_course.py` | Fires a course exactly once: row locks with `FOR UPDATE`, sends unsent lines, prints. |
| `models/pos_category.py` | Routes a product to a station through its POS categories (kitchen wins over bar). |
| `models/kds_printer.py` | Printer master data, private-network validation, ESC/POS rendering, queueing with `cr.postcommit`. |
| `models/kds_print_job.py` | Durable outbox: one row per printer/ticket, `pending → sent | failed`, max 5 attempts. |
| `controllers/kds.py` | Screens and JSON-RPC endpoints; contains no business logic of its own. |
| `security/ir.access.csv` | `kds.printer`: read for `group_pos_user`, crud for `group_pos_manager`; `kds.print.job`: read for managers (the cron runs `sudo()`). |

---

## 5. Data model in one view

| Model | Key fields added / used | Notes |
|---|---|---|
| `pos.category` | `kds_station` = `bar` / `kitchen` / `none` | Default `bar`; determined per product through `product_id.pos_categ_ids`. |
| `pos.order.line` | `kds_station` (stored compute), `kds_state` (`new|preparing|ready|done`), `kds_sent_at`, `lr_kds_event` (`new|modified|partial_cancel|cancel`), `kds_started_at`, `kds_ready_at`, `kds_done_at`, `lr_kds_confirmed_at` | A line is *on the board* when it is prep-ready, its order is not cancelled, its state is not `done` and `kds_sent_at` is set. |
| `pos.order` | `state`, `general_customer_note`, `table_id`, `floating_order_name` | Cancel propagates the `cancel` comanda variant. |
| `restaurant.order.course` | `fired` | Firing is the second trigger (besides line creation) for sending a comanda. |
| `kds.printer` | `station`, `ip`, `port`, `auto_print`, `lr_floor_ids`, `lr_table_ids`, `company_id`, `active` | IP must be a *private* address, port `1-65535`; scope filters restrict printing to selected floors/tables. |
| `kds.print.job` | `printer_id`, `order_id`, `station`, `payload` (binary), `state`, `attempts`, `next_attempt_at`, `last_error` | Payload is rendered inside the transaction and stored as an attachment. |

Only `kds_sent_at`, `kds_station` are shipped to the POS frontend
(`_load_pos_data_fields`); the rest of the KDS fields are read-only for the client.

---

## 6. End-to-end flow

### 6.1 From "enviar a cocina" to printed paper

```mermaid
sequenceDiagram
    participant POS as POS frontend
    participant ORM as pos.order.line
    participant CRS as restaurant.order.course
    participant PRN as kds.printer
    participant JOB as kds.print.job
    participant THR as post-commit thread
    participant HW as Impresora ESC/POS

    POS->>ORM: create(lines) / write(fired=True) on course
    CRS->>CRS: SELECT ... FOR UPDATE on courses (solo un request dispara)
    ORM->>ORM: fill kds_sent_at, lr_kds_event = new | modified
    ORM->>PRN: _kds_print() grouped by (order, station)
    PRN->>PRN: _ticket_bytes() 48 columnas ESC/POS
    PRN->>JOB: create(pending) with payload
    PRN-->>THR: cr.postcommit.add(_dispatch_jobs)
    Note over ORM,THR: la transaccion ya confirmo
    THR->>HW: socket.create_connection(ip, 9100), timeout 3s
    HW-->>THR: ok -> state=sent | error -> pending + backoff
```

### 6.2 Board state machine

```mermaid
stateDiagram-v2
    [*] --> new: line created/sent (kds_sent_at)
    new --> preparing: /kds/set state=preparing
    preparing --> ready: /kds/set state=ready
    ready --> done: /kds/set state=done
    preparing --> new: Recall (resetea tiempos y evento)
    ready --> new: Recall
    new --> new: order cancel / parcial (lr_kds_event)
    done --> [*]
```

* **Recall** (also visible in the screenshot above) sends the whole ticket back to
  *Por preparar* and clears `kds_started_at` / `kds_ready_at` / `kds_done_at`, the event
  variant and the cancellation confirmation stamp.
* **Cancel / partial cancel** do not delete the card: the ticket stays on the board in
  red until the station confirms with *Entregar* (which stamps `lr_kds_confirmed_at`).
* **Delta printing**: increasing `qty` on an already-sent line prints only the added
  quantity (`qty_by_line`); the line is flagged `modified`.

Step-by-step detail, the guards that block client-side writes, and the query helpers are
documented in [board and state](la_recaida_kds_addon/la_recaida_kds_addon_board_and_state.md).

---

## 7. HTTP surface (summary)

| Route | Auth | Purpose |
|---|---|---|
| `GET /kds?station=bar|kitchen` | `user` (`group_pos_user`) | The station board page (3 columns: por preparar / en preparación / listo), polls every 5 s, beeps on new tickets. |
| `POST /kds/data` | `user` | JSON list of tickets grouped by **table + course** (bar tabs by order), sorted by age in minutes. |
| `POST /kds/set` | `user` | Advances a set of line ids (`new|preparing|ready|done`), restricted to the station in the payload and to non-cancelled orders. |
| `GET /kds/ticket?order_id=&station=` | `user` | Re-printable comanda (browser print, 80 mm CSS). For a table, includes every open check at that table. |
| `GET /kds/cuenta?order_id=` | `user` | Pre-bill with modifiers, customer notes and total. |
| `GET /lr/pickup/<config_id>/<token>` | `public` | Customer pickup TV, authorised by the POS config's `access_token` compared with `consteq`. |
| `POST /lr/pickup/data` | `public`, `csrf=False` | Names and quantities only, grouped per table/order, split into *preparing* / *ready*. |

Full description, template structure and the token-handling details:
[screens](la_recaida_kds_addon/la_recaida_kds_addon_screens.md).

---

## 8. Printing pipeline (summary)

* **Rendering happens inside the transaction**; the socket is opened **after commit** in a
  daemon thread with its own cursor (`db_connect`). An aborted transaction prints nothing
  and the POS sync never waits on a printer.
* ESC/POS specifics: 48 columns (24 in double-width), codepage PC437 with control
  characters stripped by `_enc` so a customer note cannot inject printer commands.
* **Scope**: a printer with no floors/tables prints everything; with a scope it prints only
  tables in those floors/tables and skips table-less sales (counter tabs, delivery).
* **Durability**: each ticket is a `kds.print.job`. `_cron_retry` runs every minute
  (`data/ir_cron_data.xml`), retries pending jobs, and marks the job `failed` after
  `_MAX_ATTEMPTS = 5` with exponential back-off (`min(2**attempts, 60)` minutes).
  `action_retry()` resets a failed job from the UI.
* **Test print** (`print_test`) opens a real TCP connection and is restricted to
  `group_pos_manager`.

Details, including the job state machine and error paths:
[printing](la_recaida_kds_addon/la_recaida_kds_addon_printing.md). The local emulator used
to see those bytes, `scripts/virtual_printers.py` (panel `:9100`, Barra `:9101`, Cocina
`:9102`), is documented in
[pos hardware printing bridge](pos_hardware_printing_bridge.md).

---

## 9. Security model

| Control | Where |
|---|---|
| Every `/kds*` route requires `point_of_sale.group_pos_user`; invalid station names fall back to `bar`. | `KdsController._check` |
| `kds_state`, `kds_started_at`, `kds_ready_at`, `kds_done_at`, `lr_kds_event`, `lr_kds_confirmed_at` and `kds_sent_at` cannot be written by a client — only via `kds_set_state()` or internal writes carrying the `lr_kds_internal` sentinel context. | `_lr_check_kds_technical_write`, `_lr_check_kds_sent_write` |
| The pickup screen is public but non-guessable: POS config `access_token`, compared with `consteq`, embedded in JS via `json.dumps` with `<` escaped. | `KdsController._lr_pickup_config` / `pickup_page` |
| `kds.printer` IP must be a private, non-loopback, non-link-local address; `print_test` is manager-only. | `KdsPrinter._check_network_target`, `print_test` |
| Queue access: `pos_user` reads printers, `pos_manager` maintains them; the retry cron and the dispatch thread run as `sudo()`. | `security/ir.access.csv`, `kds_print_job.py` |
| `kds.print.job` is protected by the multi-company rule; jobs inherit `company_id` from the printer. | `security/la_recaida_kds_security.xml` |

---

## 10. Operations and verification

* **Install**: add `extra-addons` (mounted into the container by
  [`docker-compose.yml`](../../docker-compose.yml)) and install *La Recaída KDS*; the
  manifest loads the security rules, the four view files and the retry cron.
* **Configure**: set `kds_station` on POS categories, then create a `kds.printer` per
  physical printer (station, IP in the bar's private network, port 9100, optional
  floor/table scope) and use *Imprimir prueba* to validate connectivity.
* **Watch the queue**: *KDS → Comandas (jobs)* lists `pending`, `sent` and `failed` rows
  with `attempts`, `next_attempt_at` and `last_error`; `action_retry` re-queues a failure.
* **Local emulation**: the `virtual-printers` compose service
  (`scripts/virtual_printers.py`) accepts the raw ESC/POS bytes on `9101`/`9102` and shows
  the last 50 tickets per printer at `http://<host>:9100/`.
* **QA**: `npm run test:kds` in `qa/` runs `specs/kds.spec.mjs`, which logs in, opens
  `/kds?station=bar` and `/kds?station=kitchen` and asserts the three columns, their
  counters and the absence of console errors (read-only; it never changes KDS state).
  See [`qa/package.json`](../../qa/package.json).
* **Reverse proxy**: the KDS pages are served through the same nginx TLS endpoint
  (`config/nginx/nginx.conf`, `:8443 → odoo:8069`), so tablets reach
  `https://<ip-lan>:8443/kds?station=bar`; the pickup TV uses the same host with
  `/lr/pickup/<config_id>/<token>`.

---

## 11. Related reading

* [Board & comanda state](la_recaida_kds_addon/la_recaida_kds_addon_board_and_state.md)
* [Screens](la_recaida_kds_addon/la_recaida_kds_addon_screens.md)
* [Printing](la_recaida_kds_addon/la_recaida_kds_addon_printing.md)
* [POS hardware printing bridge](pos_hardware_printing_bridge.md)
* `docs/pos-invariantes.md` — invariants I13–I16 that the KDS relies on.
