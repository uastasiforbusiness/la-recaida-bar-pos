# Customer Display Controller

The **Customer Display Controller** (`LrCustomerDisplay`) is the public HTTP/JSON-RPC surface of the `la_recaida_pos_admin` add-on. It renders a second, customer-facing screen for a point of sale ("Pantalla de cliente") and keeps it in sync with the draft order that the cashier is building in the POS UI.

It is deliberately small and self-contained:

| Aspect | Value |
| --- | --- |
| Source file | `extra-addons/la_recaida_pos_admin/controllers/customer_display.py` |
| Exported by | `extra-addons/la_recaida_pos_admin/controllers/__init__.py` (`from . import customer_display`) |
| Registered class | `LrCustomerDisplay` (inherits `http.Controller`) |
| Routes | `GET /lr/customer-display/<int:config_id>/<token>` (HTML), `POST /lr/customer-display/data` (JSON-RPC) |
| Authentication | `auth="public"` + per-POS secret (`pos.config.access_token`) |
| Data access | All ORM reads run with `sudo()` after the token check |
| Refresh strategy | Client-side polling every **5 seconds** |

The controller has no models, no stored configuration and no JavaScript asset bundle: the page (HTML + inline CSS + inline JS) is generated as a Python string on every request.

---

## Architecture

```mermaid
flowchart TB
    subgraph Browser["Customer screen (any device)"]
        Page["HTML page served by /lr/customer-display/{config}/{token}"]
        Poller["Inline JS poller - setInterval 5s"]
    end

    subgraph Odoo["Odoo - la_recaida_pos_admin"]
        Ctrl["LrCustomerDisplay page route"]
        DataRoute["LrCustomerDisplay data route (jsonrpc, csrf=False)"]
        Auth["_lr_get_config - token check with consteq"]
        Payload["_lr_order_payload - draft order serialization"]
        Render["_lr_render_page - html_escape of every value"]
    end

    subgraph Data["Odoo data model"]
        Config["pos.config (access_token, currency, company)"]
        Session["pos.session (state = opened)"]
        Order["pos.order (state = draft, table_id)"]
        Line["pos.order.line (product, qty, price, note)"]
        Table["restaurant.table (table_number)"]
    end

    Page --> Poller
    Poller -->|"POST JSON-RPC"| DataRoute
    Page -->|"first paint"| Ctrl
    Ctrl --> Auth
    DataRoute --> Auth
    Auth --> Config
    Ctrl --> Payload
    DataRoute --> Payload
    Payload --> Session
    Payload --> Order
    Payload --> Line
    Payload --> Table
    Ctrl --> Render
    Render --> Page
```

### Component dependency graph

```mermaid
flowchart LR
    Init["controllers/__init__.py"] --> CD["controllers/customer_display.py - LrCustomerDisplay"]
    CD -->|"reads access_token, currency_id, company_id"| PCfg["pos.config - see pos_admin_core_models"]
    CD -->|"open session lookup"| PSess["pos.session"]
    CD -->|"draft order + lines"| POrd["pos.order / pos.order.line"]
    CD -->|"table_number for the header"| RTable["restaurant.table - extended by la_recaida_pos_ops"]
    PCfg -->|"exposes customer_display_url"| Console["POS admin console config tab"]
    Console -->|"operator opens / prints the URL"| PageUrl["/lr/customer-display/{id}/{token}"]
```

The URL that the operator must open on the second screen is **not** hardcoded in the UI; it is produced server-side by `PosConfig.lr_config_data()` in [pos_admin_core_models.md](pos_admin_core_models.md) as `values.customer_display_url = f"/lr/customer-display/{config.id}/{config.access_token}"`, which keeps both halves of the contract (route shape and token) in production code paths.

---

## Request lifecycle

### 1. Initial page load (HTTP)

```mermaid
sequenceDiagram
    participant B as Customer screen browser
    participant C as LrCustomerDisplay.page
    participant A as _lr_get_config
    participant P as _lr_order_payload
    participant R as _lr_render_page

    B->>C: GET /lr/customer-display/{config_id}/{token}?table_id=
    C->>A: _lr_get_config(config_id, token)
    A->>A: int(config_id), browse pos.config sudo, consteq(token, access_token)
    alt token invalid or config missing or no access_token
        A-->>C: False
        C-->>B: 404 (request.not_found())
    else token valid
        A-->>C: pos.config record
        C->>P: _lr_order_payload(config, table_id)
        P-->>C: payload dict
        C->>R: _lr_render_page(config_id, token, table_id, payload)
        R-->>C: escaped HTML string
        C-->>B: 200 text/html; charset=utf-8
    end
```

The HTML response embeds `data-config-id`, `data-token` and `data-table-id` on the `#lr-customer-display` root element so the polling script can rebuild the request without re-parsing the URL.

### 2. Polling loop (JSON-RPC)

```mermaid
sequenceDiagram
    participant B as Browser poller
    participant D as LrCustomerDisplay.data
    participant P as _lr_order_payload

    loop every 5000 ms
        B->>D: POST /lr/customer-display/data {config_id, token, table_id}
        alt token invalid
            D-->>B: false (JSON-RPC result false)
            B->>B: update(false) - empties table, shows "Sin orden abierta."
        else token valid
            D->>P: _lr_order_payload(config, table_id)
            P-->>D: payload
            D-->>B: payload object
            B->>B: rewrite tbody, totals, order/table names
        end
    end
```

Notes on the transport:

- The route is declared `type="jsonrpc"` with `csrf=False`, because there is no session cookie to protect on a public kiosk screen.
- The client sends `{"jsonrpc": "2.0", "method": "call", "params": {...}}` and reads `data.result`.
- Network failures are swallowed (`catch(function () {})`), so a temporarily unreachable server simply freezes the last rendered frame instead of blanking the screen.

---

## Endpoint reference

| Route | Type | Auth | Signature | Response |
| --- | --- | --- | --- | --- |
| `/lr/customer-display/<int:config_id>/<token>` | `http` | `public` | `page(config_id, token, table_id=None, **kw)` | `text/html; charset=utf-8`; `404` when the token does not match |
| `/lr/customer-display/data` | `jsonrpc`, `csrf=False` | `public` | `data(config_id=None, token=None, table_id=None, **kw)` | JSON-RPC result: the payload dict, or `false` |

`table_id` is optional on both endpoints. It may arrive as a query-string value on the HTML route or inside the JSON-RPC `params` on the data route.

---

## Order selection algorithm

`_lr_order_payload(config, table_id)` is the single place that decides **which** order the customer sees.

```mermaid
flowchart TD
    Start["_lr_order_payload(config, table_id)"] --> Coerce{"table_id coercible to int?"}
    Coerce -->|"no / None"| TNone["table_int = None"]
    Coerce -->|"yes"| TInt["table_int = int(table_id)"]
    TNone --> Sess
    TInt --> Sess
    Sess["Find opened pos.session for config (limit 1)"] --> Recent["Find most recent draft order of the session (date_order desc, id desc, limit 1)"]
    Recent --> Match{"Order found, table_int set, and order.table_id != table_int?"}
    Match -->|"no"| Build
    Match -->|"yes"| Retry["Search draft order of the session with table_id = table_int (id asc, limit 1)"]
    Retry --> Empty{"Any order?"}
    Build --> Empty
    Empty -->|"no"| EmptyPayload["Return lines [], total 0.0, currency symbol or $"]
    Empty -->|"yes"| Full["Return company, order, table label, lines, total, currency"]
```

Behavioural details worth knowing:

1. **Only draft orders are shown.** An order that has been paid or cancelled disappears from the screen immediately, and the empty state ("Sin orden abierta.") is rendered instead.
2. **Only the currently open session is consulted.** Without an open session the domain degenerates (`session_id = False`) and the payload is empty.
3. **`table_id` is best-effort.** Non-numeric or absent values never raise; they simply fall back to "most recent draft order of the session". This matters because the ID is attacker- and operator-supplied over a public route.
4. **The table filter is applied lazily.** The base query fetches the newest draft order first and only re-queries by `table_id` when the newest order belongs to another table. This keeps the common single-table case to a single `search()` and makes multi-table venues (where several draft accounts coexist after a split) deterministic per table.
5. **Split checks.** In this deployment `pos.order` is extended by `la_recaida_pos_ops` with `lr_is_split_child`, `lr_split_root_id` and `lr_check_label`. The controller is agnostic to that: it reads `order.name`, `order.table_id.table_number` and never inspects split lineage, so a split child that happens to be the newest draft is what the screen shows for that table.

### Table label

```
table = "Mesa {table_number}" if order.table_id else "Barra"
```

`table_number` comes from the core `restaurant.table` model (also extended for floor state in [la_recaida_pos_ops_addon.md](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md)).

---

## Payload schema

The JSON object returned by `_lr_order_payload` (and embedded in the first HTML render) is:

```json
{
  "company": "La Recaída Bar",
  "order": "Orden 00042",
  "table": "Mesa 7",
  "lines": [
    {"name": "Chelada", "qty": 2, "price": 120.0, "note": "sin sal"}
  ],
  "total": 120.0,
  "currency": "$"
}
```

| Field | Source | Notes |
| --- | --- | --- |
| `company` | `config.company_id.name` | Printed in the page heading |
| `order` | `order.name` | Blank when the POS still uses the empty placeholder `"/"` |
| `table` | `order.table_id.table_number` | `"Barra"` when the order has no table |
| `lines[].name` | `line.product_id.display_name` | |
| `lines[].qty` | `line.qty` | Rendered as `int` when the quantity is whole (`2.0` → `2`) |
| `lines[].price` | `line.price_subtotal_incl` | Tax-included subtotal of the line |
| `lines[].note` | `line.customer_note` | Empty string when unset |
| `total` | `order.amount_total` | |
| `currency` | `config.currency_id.symbol` | Falls back to `"$"` when the currency has no symbol |

Empty-state payload: `{"lines": [], "total": 0.0, "currency": <symbol or "$>"}` — note the absence of `company`, `order` and `table`, which the client tolerates with `payload.company || ""`.

---

## Rendering and injection safety

`_lr_render_page()` builds the page from two module-level templates (`PAGE_TEMPLATE`, `LINE_TEMPLATE`, `EMPTY_LINE`). Every dynamic value interpolated on the server goes through `odoo.tools.html_escape`:

- `config_id` is re-cast with `int()`, so it cannot inject markup.
- `token`, `table_id`, `company`, `order`, `table`, `total`, `currency` and every line cell (`name`, `qty`, `price`, `note`) are escaped individually, including the already-formatted `<tr>` rows concatenated into `{lines}`.
- The empty-state message gets `style="display:none"` only when the payload actually has lines.

On the client side the polling code **never uses `innerHTML`**: values are written with `node.textContent = value` and rows are created with `document.createElement("tr") / "td"`. A product name containing markup, or a `customer_note` typed by a cashier, therefore cannot become HTML in the customer screen. Note that the server-rendered *initial* table rows and the client-rendered *refreshed* rows share the same four columns in the order `name, qty, price, note`, matching the `<thead>` header.

CSS is inline and dark-themed (`background: #111`, accent `#f90`) to stay legible on a bar counter screen; there are no external assets, so the page renders even if asset bundles are unavailable.

---

## Security model

```mermaid
flowchart LR
    Req["Request: config_id + token"] --> Cast["int(config_id)"]
    Cast --> Exists["pos.config.sudo().browse(id).exists()"]
    Exists --> Checks{"config and token is str, non-empty and config.access_token set?"}
    Checks -->|"no"| Deny["False -> 404 (HTML) / false (JSON-RPC)"]
    Checks -->|"yes"| ConstEq{"consteq(token, config.access_token)?"}
    ConstEq -->|"no"| Deny
    ConstEq -->|"yes"| Grant["Return config with sudo data access"]
```

Design points and trade-offs:

- **Per-POS capability token.** Authentication reuses the standard `pos.config.access_token`. Any change to that token immediately invalidates printed links and open screens.
- **Constant-time comparison.** `odoo.tools.consteq` avoids leaking token length/prefix through timing.
- **`sudo()` after the check.** The controller renders for anonymous devices, which have no POS read rights; elevating *after* validation is what lets a kiosk show product names and prices.
- **No enumeration or error detail.** Both failure modes (bad config id, bad token) collapse into the same `404` / `false` answer.
- **Public exposure by design.** Because `auth="public"`, the URL is reachable without login, and the token travels in the path (HTML route) and in the request body (JSON-RPC). Expect it in browser history, screen bookmarks and any proxy access log — rotate `access_token` if a device is retired.
- **Unisolated read.** The HTML route intentionally returns `text/html` without `X-Frame-Options`/CSP headers; if the screen is embedded in a third-party kiosk shell, add those headers at the reverse proxy.
- **Minimal data surface.** Only product display names, quantities, prices, notes, totals and the table label leave the server — no partner, employee, payment or customer PII.
- **Read-only.** Neither route writes to the database, so a leaked link cannot mutate POS state.

---

## Deployment and runtime context

- The routes are plain HTTP controllers inside Odoo, so they are served by the standard worker on port `8069` and, in this stack, published through the TLS reverse proxy described in [runtime_deployment_configuration.md](../../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md) (`config/nginx/nginx.conf`, `server.listen 8443 ssl`, `location / { proxy_pass http://odoo:8069; }`).
- Because the proxy is a plain pass-through for `/`, the customer display is reachable at `https://<host>:8443/lr/customer-display/<config_id>/<token>`. No extra nginx location, asset route or `ir.rule` is required for the page to work.
- The add-on manifest (`extra-addons/la_recaida_pos_admin/__manifest__.py`) lists **no** `data` or asset entry for this controller: it is registered purely by importing `controllers` from the package `__init__` chain, so a module upgrade is enough to (re)load it (`-u la_recaida_pos_admin`).
- No cron, bus channel or websocket is involved. The `la_recaida_pos_admin` cron (`data/ir_cron.xml`) belongs to the auto-86 feature described in [pos_admin_core_models.md](pos_admin_core_models.md), not to this screen.

---

## Operational usage

1. A manager opens the POS admin console ([pos_admin_frontend_screens.md](pos_admin_frontend_screens.md)) and reads the *customer display URL* from the configuration tab, which is populated from `PosConfig.lr_config_data()["values"]["customer_display_url"]`.
2. The URL is opened on the customer-facing device (tablet, second monitor, TV) in any browser.
3. The cashier rings up the order in the POS. Every 5 seconds the screen refreshes with the newest draft order of the open session.
4. When the order is paid, cancelled, or the session is closed, the payload becomes empty and the screen shows "Sin orden abierta.".
5. Multi-table venues can pin the screen to one table by appending `?table_id=<restaurant.table id>` to the HTML URL; the polling script forwards that id inside the JSON-RPC params.

---

## Related documentation

- [la_recaida_pos_admin_addon.md](../la_recaida_pos_admin_addon.md) — add-on overview (manifest, hooks, assets).
- [pos_admin_core_models.md](pos_admin_core_models.md) — `PosConfig.lr_config_data()` that publishes `customer_display_url`, plus the session/order helpers this controller reads.
- [pos_admin_frontend_screens.md](pos_admin_frontend_screens.md) — the admin console where the URL is surfaced.
- [audit_rule_configuration.md](audit_rule_configuration.md) — audit rules installed by the same add-on.
- [la_recaida_pos_ops_addon.md](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md) — table/order extensions (`table_number` consumers, split checks) that shape what is displayed.
- [runtime_deployment_configuration.md](../../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md) — nginx TLS proxy and container topology that expose the route.
