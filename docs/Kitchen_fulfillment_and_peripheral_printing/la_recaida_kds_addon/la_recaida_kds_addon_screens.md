# KDS Screens (`la_recaida_kds_addon_screens`)

Server-rendered screen layer of the **La Recaída KDS** addon. A single
`http.Controller` (`extra-addons/la_recaida_kds/controllers/kds.py::KdsController`)
exposes four full-page HTML screens — **kitchen/bar board**, **customer pickup TV**,
**reprintable comanda ticket** and **pre-bill** — plus the JSON-RPC endpoints those
screens poll.

The controller contains **no business logic of its own**: field semantics, grouping
rules, visibility and state transitions all live in `pos.order.line`
(see [board and state](la_recaida_kds_addon_board_and_state.md)) and ticket payloads
for physical printers live in `kds.printer` / `kds.print.job`
(see [printing](la_recaida_kds_addon_printing.md)). This page documents the HTTP
surface: routing, payload shaping, template rendering and access control.

---

## 1. Module position

```mermaid
flowchart LR
    subgraph Browser["Browser / device"]
        KDS["Tablet de estación<br/>ruta /kds con station bar o kitchen"]
        TV["TV mostrador<br/>ruta /lr/pickup con config y token"]
        POP["Ventana de impresión<br/>rutas /kds/ticket y /kds/cuenta"]
    end

    subgraph Addon["la_recaida_kds"]
        CTRL["KdsController<br/>controllers/kds.py"]
        TPL["Plantillas inline<br/>PAGE · PICKUP · TICKET · CUENTA"]
        HELP["Helpers<br/>_int_list · _order_label · _line_modifiers"]
    end

    subgraph Model["Modelos (capa de estado)"]
        LINES["pos.order.line<br/>_kds_board_lines · _kds_pickup_data<br/>kds_set_state"]
        ORDER["pos.order"]
    end

    subgraph Branding["la_recaida_branding (assets)"]
        CSS["tokens.css · fonts.css · logo.png"]
    end

    KDS --> CTRL
    TV --> CTRL
    POP --> CTRL
    CTRL --> TPL
    CTRL --> HELP
    CTRL --> LINES
    LINES --> ORDER
    TPL -.-> CSS
```

The KDS addon ships **no static assets of its own**: the board template links
`/la_recaida_branding/static/src/css/fonts.css`, `…/css/tokens.css` and
`…/img/logo.png`, all of which live in the branding addon
(`extra-addons/la_recaida_branding/static/src/`). The board therefore renders with the
correct palette and typography only when both addons are installed
(see [la_recaida_branding addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md)).
The pages are plain HTML documents — they do not load the Odoo web client or any asset
bundle, so a KDS tablet can run them without the POS app open.

Manifest dependencies are only `point_of_sale` and `pos_restaurant`
(`extra-addons/la_recaida_kds/__manifest__.py`); every cross-addon reference made by
the controller is **defensive**: `lr_split_root_id` is used only after
`"lr_split_root_id" in order._fields`, and the pickup screen degrades to
`request.not_found()` when `pos.config.access_token` is missing/empty.

---

## 2. HTTP surface

| Route | Method | `auth` | `type` | CSRF | Purpose |
| --- | --- | --- | --- | --- | --- |
| `/kds` | `kds_page` | `user` | `http` | n/a | KDS board HTML, `station` ∈ `{bar, kitchen}` |
| `/kds/data` | `kds_data` | `user` | `jsonrpc` | default | Tickets of a station, grouped and decorated |
| `/kds/set` | `kds_set` | `user` | `jsonrpc` | default | Advance / recall line states from the board |
| `/kds/ticket` | `kds_ticket` | `user` | `http` | n/a | 80 mm comanda reprint (`window.print()`) |
| `/kds/cuenta` | `kds_cuenta` | `user` | `http` | n/a | 80 mm pre-bill for one check |
| `/lr/pickup/<int:config_id>/<token>` | `pickup_page` | `public` | `http` | n/a | Customer-facing pickup TV |
| `/lr/pickup/data` | `pickup_data` | `public` | `jsonrpc` | `csrf=False` | Pickup payload, gated by config token |

Module-level constants:

- `STATIONS = {"bar": "Barra", "kitchen": "Cocina"}` — the whitelist used to validate
  every `station` parameter; unknown values silently fall back to `bar`.
- `EVENT_RANK = {"new": 0, "modified": 1, "partial_cancel": 2, "cancel": 3}` — gravity
  used when a ticket mixes lines with different comanda variants (worst variant wins).

---

## 3. Access control

```mermaid
sequenceDiagram
    participant B as Browser
    participant C as KdsController
    participant E as request.env
    participant M as pos.order.line

    B->>C: POST /kds/data {station}
    C->>C: _check()
    alt not in point_of_sale.group_pos_user
        C-->>B: 404 Not Found (request.not_found)
    else authorized
        C->>M: _kds_board_lines(station)
        M-->>C: recordset visible lines
        C-->>B: JSON tickets
    end
```

1. **Internal screens (board, ticket, bill, `/kds/set`)** — `_check()` requires
   `point_of_sale.group_pos_user`; any other user gets `request.not_found()` (404 rather
   than 403, so the routes are not enumerable).
2. **Record-level checks on print routes** — `/kds/ticket` and `/kds/cuenta` resolve
   `order_id` through `_int_or_none()` and reject the page unless the record exists and
   `order.has_access("read")`.
3. **Public pickup screen** — deliberately unauthenticated, but bound to a POS config
   token in the URL. `_lr_pickup_config()` coerces `config_id` to `int`, requires
   `config.access_token`, and compares it with `odoo.tools.consteq` (constant-time) to
   avoid timing leaks. Because the response is `sudo()`-ed, the token is the *only*
   gate — the TV must be given the URL by a manager (see the `_lr_pickup_action()`
   action on `pos.config` in
   [la_recaida_pos_config control center](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_config_addon/la_recaida_pos_config_control_center.md)).
4. **Escaping** — server-side `markupsafe.escape` guards every interpolated value in the
   ticket/bill HTML; the board and pickup templates sanitise client-side through a
   `div.textContent → innerHTML` helper (`esc()`).
5. **Token injection** — the pickup page embeds the token with
   `json.dumps(token).replace("<", "\\u003c")` so a customized token can neither break
   out of the JS string nor close the `<script>` block.
6. **Writes to KDS fields** — the board never writes `kds_state` directly; it calls
   `/kds/set`, which delegates to `pos.order.line.kds_set_state()` (the only writer,
   running under the internal context token). Direct writes from the POS client raise
   `AccessError` in `pos.order.line.write()`. See
   [board and state](la_recaida_kds_addon_board_and_state.md).

---

## 4. Board screen (`/kds`)

`kds_page()` renders the `PAGE` template — a self-contained HTML document (inline CSS +
inline JS, no Odoo web client, no bundles) with:

- three columns `#col-new` / `#col-preparing` / `#col-ready` and their counters
  `#n-*`,
- a `#clock` refreshed every second,
- a 5 s polling loop over `/kds/data`,
- an optional beep (`AudioContext` 880 Hz) fired **only when the `new` count grows**
  (`lastNew` guard), which also updates `document.title` with the pending count.

### Ticket grouping

`kds_data()` groups the lines returned by `_kds_board_lines(station)` into tickets keyed by
`(table_key, course_id)`, where `table_key` is `t<table_id>` for table service and
`o<order_id>` for counter/bar tabs. This is what makes *one physical ticket per table
and course* even when the table has been **split into several checks**.

Per ticket the controller computes:

| Field | Rule |
| --- | --- |
| `table` | `_order_label(order)` → `Mesa N`, floating name, preset name, order name, or `Mostrador` |
| `state` | minimum (least advanced) `kds_state` of its lines via `{"new":0,"preparing":1,"ready":2}` |
| `event` | maximum `EVENT_RANK` variant among its lines (`new` → `modified` → `partial_cancel` → `cancel`) |
| `minutes` | maximum elapsed minutes since `kds_sent_at` |
| `paid` | `True` only when **every** order in the ticket is `paid`/`done` |
| `order_ids` | all checks contributing to the ticket (rendered as `N cuentas` when > 1) |
| `order_note` | first non-empty `general_customer_note` of the orders |

Tickets are sorted by `minutes` descending (oldest first). Each line carries
`id, product, qty, state, course, event, modifiers, customer_note, note, sent_at,
started_at, ready_at`.

### Board interactions

```mermaid
stateDiagram-v2
    [*] --> new
    new --> preparing: Empezar (n)
    preparing --> ready: Listo (n)
    ready --> done: Entregar (n)
    new --> new: Recall
    preparing --> new: Recall
    ready --> new: Recall
    done --> [*]
```

- **Line click** — sends `{"line_ids":[id], "state": NEXT[line.state], "station": STATION}`
  to `/kds/set` and reloads.
- **Card button** — advances *only* the lines currently in the card state; the label
  counts them (`Empezar (3)`); when the card mixes states it reads `Avanzar <estado>`.
- **Recall** — resets every line of the ticket back to `new`. On the model this also
  clears `kds_sent_at`, `kds_started_at`, `kds_ready_at`, `kds_done_at`,
  `lr_kds_confirmed_at`, resets `lr_kds_event` to `new` and re-stamps `kds_sent_at`, so
  the line prints its comanda again.
- **Imprimir / Cuenta** — open `/kds/ticket?...` and `/kds/cuenta?...` in a popup window
  (380×640) that auto-calls `window.print()` 300 ms after load.

`kds_set()` validates `station`, `state ∈ {new, preparing, ready, done}`, coerces ids
with `_int_list()`, then filters to lines whose `kds_station == station` and whose order
is not cancelled, before calling `kds_set_state()`. Invalid input returns `False`
instead of raising, so a stale tablet never produces a traceback in the POS logs.

---

## 5. Pickup screen (`/lr/pickup/...`)

A two-column customer display ("En preparación" / "Listo, pasa por tu pedido") polled
every 5 s from `/lr/pickup/data`. The payload comes from
`pos.order.line._kds_pickup_data(config=...)`: **product name and quantity only** — no
prices, no internal notes, no staff names. Bar and kitchen lines are merged into a single
card per table (or per order for counter tickets), labelled `Mesa N`, the floating order
name, the order name, or `Mostrador`, and sorted alphabetically.

```mermaid
flowchart TD
    A["GET /lr/pickup/2/a1b2c3"] --> B{"_lr_pickup_config()"}
    B -->|"id inválido / sin access_token / token distinto"| C["404 Not Found"]
    B -->|"consteq OK"| D["PICKUP template<br/>token embebido con json.dumps"]
    D --> E["JS: POST /lr/pickup/data<br/>{config_id, token}"]
    E --> F{"_lr_pickup_config()"}
    F -->|"inválido"| G["return false /* sin datos */"]
    F -->|"válido"| H["pos.order.line.sudo()<br/>._kds_pickup_data(config=cfg)"]
    H --> I["{preparing: [...], ready: [...], updated}"]
```

Because `/lr/pickup/data` is `auth="public"` and `csrf=False`, it must never be mounted
behind anything that logs the query string: the token travels in the JSON body, but the
page URL itself contains it.

---

## 6. Print-oriented HTML screens

### `/kds/ticket` — comanda reprint

`_kds_ticket_html()` reproduces the ticket that the station prints physically, for an
80 mm roll (`@page size: 80mm auto`, 72 mm body, dashed separators):

- when the order has a `table_id`, the line set is rebuilt from **all open checks of that
  table** plus their split roots (`_kds_ticket_orders()` → orders of the table in an
  opened session, not cancelled, having KDS-visible lines for the station), so a reprint
  covers every check on the table instead of only the first;
- lines are filtered with `_kds_visible()` so nothing already delivered reappears;
- each row prints quantity, product, course, `_line_modifiers()` (attribute values **plus**
  custom attribute values rendered as `Atributo: valor`) and the customer/kitchen note;
- distinct `general_customer_note` values across the ticket are emitted once each as
  `NOTA CLIENTE: ...`;
- the footer shows the order name and, when several checks are involved,
  `· N cuentas: <names>`.

### `/kds/cuenta` — pre-bill

`kds_cuenta()` renders the full check of a **single** order: every line with
`price_subtotal_incl` (fallback `price_subtotal`), modifiers, `customer_note`, the waiter
name (truncated to 20 chars) and a `TOTAL` row. When the order is a split child without
its own `general_customer_note`, the note is taken from `lr_split_root_id`, matching the
behaviour already implemented for ESC/POS payloads in `kds.printer._ticket_bytes()`.

Both screens share the same script:
`window.addEventListener("load", () => setTimeout(() => window.print(), 300))`, which lets
the browser auto-open the print dialog while the pages themselves stay side-effect free
(no state transitions, no DB writes).

---

## 7. Helper reference (`controllers/kds.py`)

| Helper | Behaviour |
| --- | --- |
| `_int_list(value)` | Coerces an RPC list of ids to `int`; any invalid entry yields `[]` |
| `_int_or_none(value)` | Safe `int()` for `order_id` route params |
| `_order_label(order)` | Human label: `Mesa N` → floating name → preset name → order name → `Mostrador` |
| `_line_modifiers(line)` | `attribute_value_ids.display_name` plus custom values as `attr: value` |
| `KdsController._check()` | Group gate (`group_pos_user`), 404 on failure |
| `KdsController._lr_pickup_config(config_id, token)` | Token-based config resolution for the public TV |
| `KdsController._kds_ticket_orders(table, station)` | All open checks of a table with visible lines for a station |
| `KdsController._kds_ticket_html(order, station)` | Ticket HTML assembly |

The four page bodies are module-level `%`-format strings (`PAGE`, `PICKUP`, `TICKET`,
`CUENTA`). Note that `PAGE` contains CSS `width:100%%`, the `%`-escaped form required to
survive `%` interpolation — any new literal `%` in those templates must be doubled.

---

## 8. Fulfilment flow seen from the screens

```mermaid
sequenceDiagram
    participant POS as POS (enviar / cobrar)
    participant L as pos.order.line
    participant D as /kds/data
    participant K as Tablet KDS
    participant T as /kds/ticket

    POS->>L: create() de líneas
    L->>L: kds_sent_at + lr_kds_event new|modified
    L-->>POS: comanda encolada a kds.print.job (fuera del request)
    loop cada 5 s
        K->>D: POST {station}
        D-->>K: tickets agrupados por mesa + curso
    end
    K->>L: POST /kds/set {line_ids, state}
    L->>L: kds_set_state() con contexto interno
    K->>T: window.open con order_id y station
    T-->>K: HTML 80 mm + window.print()
```

The screens are strictly **consumers** of the state machine: sending, modifying,
partially cancelling, cancelling, course firing and reprinting all originate in
`pos.order.line` / `restaurant.order.course` (see
[board and state](la_recaida_kds_addon_board_and_state.md)) and, for physical output,
in `kds.printer` / `kds.print.job` (see [printing](la_recaida_kds_addon_printing.md)).
When a check is split, additional guards apply — a copied line inherits the original
dispatch flags and is marked `done` unless the split happens before the send (see
[split check](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_split_check.md)).

---

## 9. Deployment and testing

- **Serving** — the routes are plain Odoo HTTP routes, so they are served by the `odoo`
  container and reached through the TLS reverse proxy on port 8443
  (`config/nginx/nginx.conf`, `docker-compose.yml`); `proxy_buffering off` and the
  WebSocket headers do not affect these pages, but the proxy is the only TLS terminator,
  which matters because the pickup token travels in the URL. See
  [container deployment and bootstrap](../../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md).
- **Devices** — the board is intended for a fixed tablet/Android browser per station;
  the poll interval (5 s) and the 300-line limit in `_kds_board_lines()` bound the load.
- **QA** — `qa/specs/kds.spec.mjs` (run with `npm run test:kds`, see `qa/package.json`)
  logs into a database, opens `/kds?station=bar` and `/kds?station=kitchen`, and asserts
  the header title (`.brand h1` contains `KDS Barra` / `KDS Cocina`), the presence of the
  three columns, numeric counters, and either `.card` or the `.empty` placeholder. The
  spec is read-only: it never calls `/kds/set`.

---

## 10. Extension checklist

- **New station** — add it to `STATIONS` (the pack's `Selection` fields on
  `pos.order.line`, `kds.printer` and `kds.print.job` must add it too) and extend the
  `STATION === "bar" ? "Barra" : "Cocina"` title expression in `PAGE`.
- **New board column** — extend the `H`, `NEXT`, `LABEL` maps, the `["new","preparing","ready"]`
  loop in `load()` and the matching `#col-*`, `#n-*`, `#list-*` elements.
- **New ticket field** — add it to the line dict in `kds_data()` and to `lineHtml()`.
- **New print variant** — prefer extending `kds.printer` (ESC/POS) or the `TICKET`/`CUENTA`
  templates; keep both in sync so the screen copy matches the paper copy.

Sibling pages: [La Recaída KDS addon](../la_recaida_kds_addon.md),
[board and state](la_recaida_kds_addon_board_and_state.md),
[printing](la_recaida_kds_addon_printing.md),
[POS hardware printing bridge](../pos_hardware_printing_bridge.md).
