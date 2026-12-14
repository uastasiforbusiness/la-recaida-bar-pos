# KDS Board HTTP Surface (`la_recaida_kds_addon_kds_board_http`)

The HTTP layer of the `la_recaida_kds` addon: a single `http.Controller`
(`KdsController`) that renders the live kitchen/bar order boards as self-contained
HTML pages and serves them the JSON payloads they poll, plus the printable
tickets (`comanda`), pre-bills (`cuenta`) and the public customer pickup screen.

Everything else in the addon — the per-line KDS state machine, the station
computation, the ticket grouping rules and the printer queue — lives in the models
and is documented separately ([line lifecycle](la_recaida_kds_addon_line_lifecycle.md),
[printer queue](la_recaida_kds_addon_printer_queue.md)). This page covers only the
**transport**: routes, payload shapes, template rendering, access control and the
client-side behaviour embedded in the page templates.

---

## 1. Module configuration

| Item | Value |
| --- | --- |
| Addon name | `La Recaída KDS` (`extra-addons/la_recaida_kds/__manifest__.py`) |
| Version | `20.0.1.6.0` |
| Depends | `point_of_sale`, `pos_restaurant` |
| Python entry points | `__init__.py` → `models`, `controllers` (**models first**, the controller's payloads depend on `pos.order.line` fields) |
| Data files | security XML/CSV, 4 view files, `data/ir_cron_data.xml` (1-minute retry cron for `kds.print.job`) |
| License | LGPL-3 |

The controller imports `json`, `markupsafe.escape`, `odoo.fields`, `odoo.http`,
`odoo.http.request` and `odoo.tools.consteq` — the last one is the only reason
`crypto`-grade comparison is available for the pickup token.

---

## 2. Architecture

```mermaid
flowchart TB
    subgraph clients["Client surfaces"]
        KDS["KDS screen (bar / kitchen)<br/>browser, polls every 5 s"]
        TV["Pickup TV<br/>public URL with token"]
        PRN["Print iframe / popup<br/>80 mm ticket + cuenta"]
    end

    subgraph ctrl["KdsController (controllers/kds.py)"]
        R1["/kds"]
        R2["/kds/data"]
        R3["/kds/set"]
        R4["/kds/ticket"]
        R5["/kds/cuenta"]
        R6["/lr/pickup/config_id/token"]
        R7["/lr/pickup/data"]
        HLP["helpers: _check, _lr_pickup_config,<br/>_order_label, _line_modifiers,<br/>_kds_ticket_orders"]
    end

    subgraph tpl["Inline templates (module constants)"]
        PAGE["PAGE"]
        PICKUP["PICKUP"]
        TICKET["TICKET"]
        CUENTA["CUENTA"]
    end

    subgraph models["la_recaida_kds models"]
        POL["pos.order.line<br/>_kds_board_lines / _kds_pickup_data /<br/>_kds_visible / kds_set_state"]
        PO["pos.order<br/>table_id, preset_id, general_customer_note"]
    end

    subgraph brand["la_recaida_branding (static)"]
        CSS["tokens.css, fonts.css, logo.png"]
    end

    KDS --> R1
    KDS --> R2
    KDS --> R3
    PRN --> R4
    PRN --> R5
    TV --> R6
    TV --> R7

    R1 --> PAGE
    R6 --> PICKUP
    R4 --> TICKET
    R5 --> CUENTA

    R2 --> POL
    R3 --> POL
    R7 --> POL
    R4 --> POL
    R4 --> PO
    R5 --> PO
    R2 --> PO
    HLP --> R2
    HLP --> R4
    HLP --> R6

    PAGE --> CSS
    PICKUP --> CSS
```

The controller is deliberately **stateless**: it renders HTML from string
templates and derives every payload on demand from `pos.order.line`. There is no
stored board model, no cache and no `ir.websocket` bus — freshness comes from
client polling every 5 seconds, which keeps the addon free of long-lived
connections on the bar's Wi-Fi.

---

## 3. Route inventory

| Route | `auth` | `type` | CSRF | Purpose |
| --- | --- | --- | --- | --- |
| `/kds?station=bar\|kitchen` | `user` | `http` | default | Renders `PAGE` — the 3-column board |
| `/kds/data` | `user` | `jsonrpc` | default | Ticket array for the current station |
| `/kds/set` | `user` | `jsonrpc` | default | Advances/reverts line states |
| `/kds/ticket?order_id=&station=` | `user` | `http` | default | 80 mm reprint of the comanda, auto-prints |
| `/kds/cuenta?order_id=` | `user` | `http` | default | 80 mm pre-bill (`pre-cuenta`), auto-prints |
| `/lr/pickup/<int:config_id>/<token>` | `public` | `http` | default | Renders `PICKUP` — customer-facing TV |
| `/lr/pickup/data` | `public` | `jsonrpc` | `csrf=False` | Restaurant-wide preparing/ready list |

Both `/kds*` and `/lr/pickup*` paths flow through the standard Odoo HTTP
pipeline; behind the deployment proxy they are reached over TLS via
`config/nginx/nginx.conf` (single `location /` → `http://odoo:8069`, no
per-route exceptions), so the board is served at
`https://<lan-ip>:8443/kds?station=bar` on the bar's tablets.

---

## 4. Access control

```mermaid
flowchart LR
    A["Incoming request"] --> B{"route kind"}
    B -->|"/kds*"| C["_check()"]
    C --> D{"user in<br/>point_of_sale.group_pos_user?"}
    D -->|yes| E["proceed"]
    D -->|no| F["raise request.not_found()"]
    B -->|"/lr/pickup*"| G["_lr_pickup_config(config_id, token)"]
    G --> H{"config exists AND<br/>access_token set AND<br/>consteq(token)?"}
    H -->|yes| I["proceed with sudo()"]
    H -->|no| J["not_found() / return False"]
```

* **POS-user gate.** `_check()` is called at the top of every `/kds*` handler.
  It raises `request.not_found()` (404, *not* 403) when the caller is not a
  `point_of_sale.group_pos_user` member, so an unauthenticated probe cannot
  even confirm the board exists. `auth="user"` already forces login; `_check()`
  additionally filters logged-in back-office users who are not POS operators.
* **Public pickup screen, non-guessable URL.** `/lr/pickup/<config_id>/<token>`
  is `auth="public"` because the customer display runs on a TV with no Odoo
  session. Authorisation is the `pos.config.access_token`, compared with
  `odoo.tools.consteq` (constant-time) to avoid a timing oracle. A bad
  `config_id`, a missing token or a mismatch all render as `not_found()`.
  `/lr/pickup/data` is the only route with `csrf=False` — it is a pure read
  called by a session-less browser — and returns `False` instead of raising
  when the token is invalid, so the TV simply keeps the previous frame.
* **Record-level checks.** `/kds/ticket` and `/kds/cuenta` re-verify
  `order.has_access("read")` after `browse(...).exists()`, so an authenticated
  POS user cannot print an arbitrary order by guessing an id.
* **State changes only through the sanctioned method.** `/kds/set` calls
  `lines.kds_set_state(state)`; direct `write()` of `kds_state` and friends from
  the client is rejected by `_lr_check_kds_technical_write`, and direct writes to
  `kds_sent_at` by `_lr_check_kds_sent_write`. The controller therefore never
  becomes a bypass for the server-only state machine described in
  [line lifecycle](la_recaida_kds_addon_line_lifecycle.md).

---

## 5. `/kds/data` — how the board payload is assembled

The endpoint returns a **flat list of tickets sorted by waiting time, longest
first** (`key=lambda t: (-t["minutes"])`). Building it is the only non-trivial
piece of business logic in the controller:

```mermaid
flowchart TB
    A["pos.order.line._kds_board_lines(station)"] --> B["filter kds_station = station,<br/>kds_state in new/preparing/ready,<br/>session.state = opened, limit 300"]
    B --> C["for each line"]
    C --> D["table_key = t + table_id if order has table,<br/>else o + order_id"]
    D --> E["ticket_key = (table_key, course_id or 0)"]
    E --> F["create or reuse ticket dict"]
    F --> G["accumulate: order_ids, paid, event,<br/>order_note, minutes, state, lines"]
    G --> C
    F --> H["sort tickets by -minutes"]
```

Per-ticket aggregation rules:

| Field | Rule |
| --- | --- |
| `table` | `_order_label(order)` — `Mesa <table_number>` → `floating_order_name` → `preset_id.name` → `order.name` (unless `/`) → `Mostrador` |
| `order_ids` | All orders that contributed lines to the ticket (a table with several checks shows `N cuentas`) |
| `paid` | `AND` of `order.state in ("paid", "done")` across the ticket's orders |
| `state` | Worst (lowest-progress) line state, via the rank `new < preparing < ready` |
| `event` | Highest-severity line event, via `EVENT_RANK = {new: 0, modified: 1, partial_cancel: 2, cancel: 3}` |
| `minutes` | Max of `now - kds_sent_at`, in whole minutes, over the ticket's lines (rendered `.late` above 10) |
| `order_note` | First non-empty `order.general_customer_note` found in the ticket |
| `lines[]` | Per line: `id`, `product`, `qty`, `state`, `course`, `event`, `modifiers`, `customer_note`, `note`, `sent_at`, `started_at`, `ready_at` |

**Grouping by table + course, not by check.** The comment in the code states the
intent explicitly: one kitchen ticket per *table and course*, regardless of how
many split checks the table holds; bar tabs (orders without a table) fall back to
one ticket per order. This is why the payload carries both a primary `order_id`
(used by the print buttons) and the full `order_ids` list.

**Modifier resolution.** `_line_modifiers(line)` merges
`attribute_value_ids.mapped("display_name")` with the free-text
`custom_attribute_value_ids` rendered as `"<attribute>: <value>"`, which is what
the board prints under each product, in the ticket HTML and in the pre-bill.

The page's `card()` function then re-derives the actionable subsets client-side:
the main button targets `t.lines.filter(l => l.state === t.state)` (only the
lines *in the ticket's current state*), labelling it `Avanzar <estado> (n)` when
the ticket is mixed, and `Empezar` / `Listo` / `Entregar` when uniform.

---

## 6. `/kds/set` — state transitions from the board

```mermaid
sequenceDiagram
    participant U as Operator
    participant B as KDS page (JS)
    participant C as KdsController
    participant L as pos.order.line

    U->>B: click a line item
    B->>C: POST /kds/set {line_ids:[id], state:NEXT[state], station}
    C->>C: _check(), validate station / state / ids
    C->>L: browse(_int_list(line_ids)).exists()
    C->>C: filter kds_station == station AND order.state != cancel
    C->>L: kds_set_state(state)  (context lr_kds_internal)
    L-->>C: True
    C-->>B: true
    B->>C: POST /kds/data (reload)
```

* The client's own transition table is `NEXT = {new: preparing, preparing: ready, ready: done}`,
  matching the model's four states; the `Recall` button sends `state: "new"` for
  every line of the ticket, which `kds_set_state` handles by clearing
  `kds_started_at` / `kds_ready_at` / `kds_done_at`, re-stamping `kds_sent_at`
  and resetting `lr_kds_event` to `new`.
* **Server-side revalidation is strict**: an unknown `station`, an empty
  `line_ids` list, or a `state` outside `("new", "preparing", "ready", "done")`
  returns `False` instead of raising, so a malformed RPC is a no-op rather than a
  500 in the operator's console.
* Lines whose `kds_station` differs from the request's `station` are silently
  dropped — a bar screen cannot move kitchen lines.
* `_int_list` and `_int_or_none` swallow `TypeError` / `ValueError`, turning any
  junk id list into `[]`.

---

## 7. Printable documents

### 7.1 `TICKET` — comanda reprint (`/kds/ticket`)

Rendered from the `TICKET` constant: `@page { size: 80mm auto }`, monospace,
`window.print()` fired 300 ms after `load` so the popup (`width=380,height=640`)
prints without user interaction.

The interesting part is **which lines go on the ticket**:

* For an order with `table_id`, `_kds_ticket_orders(table, station)` collects
  *every* order on that table in an open session (state ≠ `cancel`) that still
  has visible lines for the station — the same set `/kds/data` groups into one
  ticket. Reprinting therefore reproduces the whole ticket, not just the first
  check.
* If the optional `lr_split_root_id` field exists (split-check support from
  `la_recaida_pos_ops`, see
  [split check](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon/la_recaida_pos_ops_split_check.md)),
  the root order is unioned in as well.
* Lines are filtered by `kds_station == station` **and** `_kds_visible()`.
* If nothing is visible, the ticket prints `Sin articulos pendientes` rather
  than an empty body.
* Customer notes are de-duplicated across checks and emitted once as
  `NOTA CLIENTE: …`; the footer lists `Comanda <name> · N cuentas: <names…>`
  when more than one check contributes.

### 7.2 `CUENTA` — pre-bill (`/kds/cuenta`)

Same 80 mm framing, but priced: each line shows `qty x product` and
`price_subtotal_incl` (falling back to `price_subtotal`), accumulated into a
`TOTAL` row. It iterates `order.lines` only (not the table's other checks — the
pre-bill is per check). The `general_customer_note` falls back to the split root
when the order is a split child. Waiter name is truncated to 20 characters.

### 7.3 Escaping discipline

Every value interpolated into the print templates goes through
`markupsafe.escape` (Python side) and every value interpolated into the board's
DOM goes through a `document.createElement("div")` / `textContent` helper `esc()`
(JS side) — so customer notes, product names and modifier text cannot inject
markup into either surface. In `pickup_page`, the token is embedded into
JavaScript with `json.dumps(token).replace("<", "\\u003c")`, preventing a
customised token from closing the `<script>` block. In `PAGE`, the literal `%%`
in the CSS (`width:100%%`) is required because the module-level template is
rendered with Python `%` formatting.

---

## 8. Client-side behaviour of the board page

`PAGE` is one self-contained HTML document (no Odoo assets bundle, no OWL):

```mermaid
flowchart LR
    LOAD["load()"] --> RPC["rpc('/kds/data')"]
    RPC --> SPLIT["split tickets by state"]
    SPLIT --> NEW["#list-new"]
    SPLIT --> PREP["#list-preparing"]
    SPLIT --> READY["#list-ready"]
    NEW --> BEEP{"count increased?"}
    BEEP -->|yes| AUDIO["beep() — 880 Hz sine, 0.35 s"]
    BEEP -->|no| IDLE["no sound"]
```

* **Polling**: `load()` on boot and every 5 000 ms; a separate 1 s timer drives
  the `HH:MM` clock.
* **New-ticket alert**: `lastNew` tracks the previous count of `new` tickets; an
  increase triggers a WebAudio beep and updates `document.title` with the pending
  count (`(3) KDS Cocina`), so a backgrounded tab still signals work.
* **Transport**: `rpc()` is a minimal JSON-RPC 2.0 `fetch` wrapper; a falsy
  `result` (which is what Odoo returns when the session has expired or the user
  lost the POS group) makes `load()` return silently instead of throwing.
* **Actions per card**: per-line click, bulk advance, `Recall`, `Imprimir`
  (opens `/kds/ticket`), `Cuenta` (opens `/kds/cuenta`).
* **Visual states**: `LR` design tokens from
  `extra-addons/la_recaida_branding/static/src/css/tokens.css` under the `.lr-app`
  container (`--lr-bg`, `--lr-tile`, `--lr-accent`, `--lr-ok`, `--lr-danger`,
  `--lr-sand`, `--lr-muted`), plus `fonts.css` for Geist / Plus Jakarta Sans /
  Geist Mono and the bar logo. Card borders encode state (`new` accent,
  `preparing` sand, `ready` green) and event (`ev-modified` amber,
  `ev-partial_cancel` / `ev-cancel` danger red). Because the page consumes only
  tokens, the light theme defined in the same file applies unchanged. See
  [branding addon](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md)
  for the token catalogue.
* Note that the board loads those CSS files by hard-coded static path, so
  `la_recaida_branding` must be installed alongside for correct rendering — the
  decoupling is stylistic rather than a module dependency in the manifest.

---

## 9. The public pickup screen

`/lr/pickup/<config_id>/<token>` renders `PICKUP` (two columns: *En preparación*
and *Listo, pasa por tu pedido*) with `CONFIG_ID` and a JS-safe `TOKEN` baked in.
The page then polls `/lr/pickup/data` every 5 s and renders only
`label` + `qty × name` per item.

The payload comes from `pos.order.line._kds_pickup_data(config=config)`:

* it iterates both stations and keeps only lines of the requested
  `pos.config` (the controller passes `config=`, the method also accepts
  `company=` for other callers);
* lines are bucketed into `preparing` (everything not `ready`) and `ready`;
* **bar and kitchen lines for the same table collapse into one card**, keyed by
  `table_id` (or order id for counter orders);
* the label is `Mesa <number>`, else `floating_order_name`, else the order name
  (unless `/`), else `Mostrador`;
* it exposes **no prices and no internal notes** — the screen faces customers.

Because this route is public, `sudo()` is used for the read and the token is the
only credential; rotating `pos.config.access_token` immediately invalidates any
TV that still has the old URL.

---

## 10. Dependencies and cross-module links

| Direction | Module / page | Relationship |
| --- | --- | --- |
| Same addon | [line lifecycle](la_recaida_kds_addon_line_lifecycle.md) | Supplies `kds_station`, `kds_state`, `lr_kds_event`, `_kds_board_lines`, `_kds_visible`, `kds_set_state`, `_kds_pickup_data` |
| Same addon | [printer queue](la_recaida_kds_addon_printer_queue.md) | `kds.printer` / `kds.print.job` — printing is triggered from the model layer, not the controller; `data/ir_cron_data.xml` retries failed jobs every minute |
| Consumer | [branding addon](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md) | Design tokens, fonts and logo consumed by `PAGE` and `PICKUP` |
| Consumer | [split check](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon/la_recaida_pos_ops_split_check.md) | `lr_split_root_id` / `lr_kds_internal` context: split operations propagate KDS state and must not be re-flagged as cancellations |
| Platform | [runtime deployment](../../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md) | nginx TLS proxy, `docker-compose.yml` service layout; the KDS URLs are reachable at `https://<lan-ip>:8443/kds?station=…` |
| QA | [qa and audit](../../audit_compliance_and_quality_assurance/qa_and_audit.md) | `qa/package.json` exposes `npm run test:kds` → Playwright `specs/kds.spec.mjs` against `odoo_pos_staging` |

---

## 11. Extension notes and gotchas

* **Adding a station** requires editing *both* `STATIONS` in `controllers/kds.py`
  and the `kds_station` selection on `pos.category` / `pos.order.line`; the
  controller's `STATIONS` dict is also the source of the displayed title and is
  the whitelist that unknown `station` parameters are coerced to (`bar`).
* **The 300-line cap** in `_kds_board_lines` bounds payload size; a station with
  more than 300 pending lines silently truncates the tail (ordered by `id asc`).
* **Grouping key** `(table_key, course_id or 0)` means an order whose lines have
  no course produces one card per table, while a two-course table produces two.
* **`has_access("read")`** on print routes is the only record-level guard; the
  `/kds/data` payload itself is limited by the POS group gate, not per config,
  so a bar tablet can view tickets from any open session in the database.
* **Only the two print routes open popups** — browsers must allow popups for the
  KDS origin or `Imprimir` / `Cuenta` will be blocked.
* The controller holds no ORM cache, so `lr_kds_event` severity and `minutes`
  ranking are recomputed on every poll; this is intentional (a 5 s poll on a
  handful of open tabs is negligible against the cost of stale state).
