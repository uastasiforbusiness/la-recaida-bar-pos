# Virtual Printers — ESC/POS & Epson ePOS Emulators

> **Module:** `pos_hardware_printing_bridge` → `pos_hardware_printing_bridge_virtual_printers`
> **Source files:** `scripts/virtual_printers.py`, `scripts/configure_virtual_printers.py`
> **Deployment:** `docker-compose.yml` service `virtual-printers`

## 1. Introduction

This sub-module is a **zero-dependency, standard-library-only emulator of the restaurant's
physical peripheral fleet**. It lets developers and QA run the whole printing pipeline of the
La Recaída POS (kitchen tickets, bar tickets and the cash-register receipt) *without any real
hardware on the network*.

It emulates four endpoints:

| Port | Emulated device | Protocol | Data source |
|------|-----------------|----------|-------------|
| `9100` | Test **dashboard** panel (HTML) | HTTP | reads from the shared `TicketStore` |
| `9101` | **Barra** (bar) printer | ESC/POS raw over TCP | `kds.printer` with `port = 9101` |
| `9102` | **Cocina** (kitchen) printer | ESC/POS raw over TCP | `kds.printer` with `port = 9102` |
| `9103` | **Caja** (cash register) printer | Epson ePOS HTTP/SOAP | `pos.printer` `epson_epos` at `HOST:9103` |

Two things make it usable as a drop-in replacement for real printers:

1. **It speaks the real wire protocols.** Kitchen/bar comandas arrive as raw ESC/POS byte
   streams over a plain TCP socket (the same shape `la_recaida_kds` sends to a physical
   Ethernet printer). The cash register receives Epson ePOS XML posted by the browser at
   `/cgi-bin/epos/service.cgi` and answers with a SOAP envelope.
2. **It is configured through the Odoo ORM**, not by hand. `scripts/configure_virtual_printers.py`
   creates/updates the `kds.printer` and `pos.printer` records so the POS and KDS point at the
   emulators with a single command.

Everything the emulators receive is **decoded into human-readable form**, persisted to disk and
rendered as a web page: ESC/POS is stripped of control codes and decoded as CP437; ePOS raster
images are converted to PNG with a hand-written encoder. This turns "did the ticket print?"
into "open `http://<host>:9100/` and look".

> **Test-only.** The module is explicitly a local-testing tool: endpoints are unauthenticated,
> bound to `0.0.0.0`, and the dashboard is titled *"Solo pruebas"*. See
> [§8 Security and limits](#8-security-limits-and-out-of-scope).

---

## 2. Where this module fits

```mermaid
flowchart TB
    subgraph browser["POS / KDS client (browser)"]
        POSUI["Odoo POS UI<br/>receipt printing (epson_epos)"]
    end

    subgraph odoo["odoo container :8069"]
        KDS["la_recaida_kds<br/>kds.printer / kds.print.job"]
        POSPR["point_of_sale<br/>pos.printer"]
    end

    subgraph host["Docker host / LAN"]
        VP["virtual-printers container<br/>virtual_printers.py"]
        BRIDGE["lr-epos-bridge systemd service<br/>epos_usb_bridge.py :9200"]
        USB["/dev/lr-pos80<br/>real USB cash printer"]
        ETHER["real Ethernet ESC/POS<br/>bar / kitchen printers"]
    end

    KDS -->|"raw ESC/POS TCP"| VP
    KDS -->|"raw ESC/POS TCP"| ETHER
    POSUI -->|"ePOS HTTP POST"| VP
    POSUI -->|"ePOS HTTP POST"| BRIDGE
    BRIDGE -->|"ESC/POS over char device"| USB
    POSPR -.->|"printer_ip"| POSUI
    VP -->|"decoded tickets"| DASH["dashboard :9100"]
```

The emulator deliberately **mirrors the production topology**:

* `la_recaida_kds` resolves printers by `station` + `company_id` and opens a raw TCP socket
  per job. Pointing a `kds.printer` at `HOST:9101` / `HOST:9102` instead of a real device is the
  only change needed — no code path changes.
* The cash receipt is printed by the **browser**, which POSTs ePOS XML to the address in
  `pos.printer.printer_ip`. In production that address is the host-side
  [ePOS→ESC/POS translator](pos_hardware_printing_bridge_epos_translator.md) on
  `127.0.0.1:9200`; in testing it is the virtual ePOS server on `HOST:9103`.

Related documentation:

* Parent module: [pos_hardware_printing_bridge](../pos_hardware_printing_bridge.md)
* Production counterpart: [pos_hardware_printing_bridge_epos_translator](pos_hardware_printing_bridge_epos_translator.md)
* Wire-format test suite for the translator: [pos_hardware_printing_bridge_epos_test_suite](pos_hardware_printing_bridge_epos_test_suite.md)
* KDS printing model this emulator consumes: [la_recaida_kds_addon_printing](../la_recaida_kds_addon/la_recaida_kds_addon_printing.md)
* Container wiring: [container_deployment_and_bootstrap](../../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md)

---

## 3. Architecture

### 3.1 Internal structure of `scripts/virtual_printers.py`

```mermaid
flowchart LR
    subgraph tcp["TCP listeners"]
        RPS["RawPrinterServer<br/>ThreadingTCPServer"]
        RPH["RawPrinterHandler<br/>BaseRequestHandler"]
    end

    subgraph http["HTTP listeners"]
        VHS["VirtualHTTPServer<br/>ThreadingHTTPServer"]
        VHH["VirtualHTTPHandler<br/>BaseHTTPRequestHandler"]
    end

    subgraph store["TicketStore"]
        TS["TicketStore<br/>dict[str, deque[Ticket]] + Lock"]
        TK["Ticket<br/>frozen dataclass"]
    end

    subgraph decode["Decoders (pure functions)"]
        DES["decode_escpos"]
        DEP["decode_epos"]
        R2P["raster_to_png"]
    end

    DISK[("TICKET_DIR<br/>/data/{bar,kitchen,cash}/")]
    DASH["dashboard()<br/>HTML renderer"]

    RPS --> RPH
    VHS --> VHH
    RPH -->|"add_escpos"| TS
    VHH -->|"add_epos"| TS
    TS --> DES
    TS --> DEP
    DEP --> R2P
    TS --> TK
    TS --> DISK
    VHH -->|"GET /"| DASH
    DASH --> TS
```

| Component | Type | Responsibility |
|-----------|------|----------------|
| `Ticket` | frozen dataclass | Immutable record: `ticket_id`, `created`, `kind` (`text`\|`png`), `text`, `content`, `files`; exposes `content_type` |
| `TicketStore` | class | Thread-safe per-printer ring buffer (last 50 tickets) + disk persistence under `TICKET_DIR` |
| `decode_escpos` | function | Strips ESC/POS control sequences, decodes payload as CP437 into readable text |
| `decode_epos` | function | Parses ePOS XML → either a raster PNG or the concatenated text nodes |
| `raster_to_png` | function | Converts Epson 1-bit raster data into a valid PNG (manual encoder) |
| `RawPrinterServer` / `RawPrinterHandler` | socketserver classes | Accept raw ESC/POS TCP connections on 9101 / 9102 |
| `VirtualHTTPServer` / `VirtualHTTPHandler` | http.server classes | Serve the ePOS SOAP endpoint (9103), the dashboard (9100), `/health` and ticket links |
| `dashboard` | function | Renders the auto-refreshing HTML status page |
| `main` | function | Builds the store, starts the four servers in daemon threads, handles SIGTERM/SIGINT |

### 3.2 Module constants (tuning surface)

```mermaid
flowchart LR
    C["constants at module top"] --> P["PRINTERS<br/>bar/kitchen/cash + ports + protocol"]
    C --> L["MAX_RAW_BYTES = 4 MiB<br/>MAX_HTTP_BYTES = 32 MiB<br/>MAX_RASTER_PIXELS = 16 Mi"]
    C --> H["HISTORY_SIZE = 50<br/>deque retention per printer"]
```

`PRINTERS` is the single source of truth for the dashboard sections, the `/health` payload and
the ticket URL space. Note that `9100` (the panel) is **not** a key in `PRINTERS` — it hosts no
tickets, it only reads the store.

---

## 4. Data flows

### 4.1 Kitchen / bar comanda (raw ESC/POS over TCP)

```mermaid
sequenceDiagram
    participant KDS as la_recaida_kds kds.print.job
    participant TCP as RawPrinterServer 9101/9102
    participant ST as TicketStore
    participant FS as TICKET_DIR
    participant DASH as dashboard :9100

    KDS->>TCP: connect + write ESC/POS payload
    TCP->>TCP: recv loop (65536 chunks, 10 s timeout, cap 4 MiB)
    alt empty or oversized
        TCP->>TCP: log warning, drop connection
    else payload accepted
        TCP->>ST: add_escpos(printer, payload)
        ST->>ST: decode_escpos -> text (cp437)
        ST->>FS: write ID.escpos (raw) + ID.txt (decoded)
        ST->>ST: appendleft to deque, evict oldest if len == 50
        ST->>FS: unlink evicted files
        Note over DASH: meta refresh every 5 s
        DASH->>ST: snapshot()
    end
```

The handler closes the socket as soon as the client finishes sending (`recv` returns empty), which
is exactly how a real ESC/POS Ethernet printer behaves, so `la_recaida_kds._send_payload` sees a
successful send.

### 4.2 Cash receipt (Epson ePOS HTTP/SOAP)

```mermaid
sequenceDiagram
    participant BR as POS browser
    participant HTTP as VirtualHTTPServer :9103 (epos=True)
    participant ST as TicketStore
    participant FS as TICKET_DIR

    BR->>HTTP: OPTIONS /cgi-bin/epos/service.cgi
    HTTP-->>BR: 204 + CORS / Private-Network headers
    BR->>HTTP: POST /cgi-bin/epos/service.cgi (ePOS XML)
    HTTP->>HTTP: validate Content-Length (1 .. 32 MiB)
    alt length invalid
        HTTP-->>BR: SOAP success="false" code="EXTRERR"
    else
        HTTP->>ST: add_epos(payload)
        alt XML / dimension / base64 error
            ST-->>HTTP: exception
            HTTP-->>BR: SOAP success="false" code="EXTRERR"
        else
            ST->>ST: decode_epos -> (png | text)
            ST->>FS: write ID.xml (raw) + ID.png or ID.txt (decoded)
            HTTP-->>BR: SOAP success="true" code="" status="0"
        end
    end
```

Two protocol details matter for real-world compatibility:

* **The response is always HTTP 200.** Epson's real service signals failure in the SOAP body
  (`success="false"` + `code="EXTRERR"`), not in the HTTP status, and the Odoo POS client parses
  the body.
* **CORS is permissive on purpose.** The POS runs in a browser whose page origin is
  `https://<lan-ip>:8443`, while the printer lives on a different origin. The handler therefore
  emits `Access-Control-Allow-Origin: *`, `Access-Control-Allow-Methods: GET, POST, OPTIONS`,
  `Access-Control-Allow-Headers: Content-Type` and
  `Access-Control-Allow-Private-Network: true` (needed for Chromium's Private Network Access
  preflight when a public/secure page talks to a LAN address).

### 4.3 ePOS XML decoding decision flow

```mermaid
flowchart TD
    A["decode_epos(payload)"] --> B["ElementTree.fromstring"]
    B --> C{"any element with local-name 'image'?"}
    C -->|yes| D["take first image, read width/height attrs"]
    D --> E["raster_to_png(width, height, base64 text)"]
    E --> F{"dimensions valid?<br/>1x1 .. 16 Mpx"}
    F -->|no| G["raise ValueError"]
    F -->|yes| H{"strict base64 ok and<br/>len == ceil(w*h/8)?"}
    H -->|no| G
    H -->|yes| I["build 1-bit PNG"]
    I --> J["kind='png'"]
    C -->|no| K["collect every 'text' element itertext()"]
    K --> L{"any non-empty text?"}
    L -->|yes| M["kind='text', joined with newlines"]
    L -->|no| N["kind='text'<br/>'Comando ePOS recibido:<br/>corte o pulso de cajon simulado.'"]
```

Namespaces are neutralised through `_local_name()` (splitting on `}`), so both the
`http://www.epson-pos.com/schemas/2011/03/epos-print` namespace and namespace-less XML
(such as the payloads produced by the test suite) are accepted.

### 4.4 ESC/POS control-sequence stripping

`decode_escpos` walks the byte stream and drops commands by length, appending everything else:

| Prefix | Command byte | Bytes skipped | Typical meaning |
|--------|--------------|---------------|-----------------|
| `0x1B` (ESC) | `!` `-` `3` `E` `M` `a` `t` | 3 (prefix + cmd + 1 arg) | emphasis, alignment, codepage, etc. |
| `0x1B` (ESC) | `p` | 5 (prefix + cmd + 3 args) | generate pulse / drawer kick |
| `0x1B` (ESC) | anything else | 2 | ESC `@` init, etc. |
| `0x1D` (GS) | `!` `V` | 3 | char size (`1d!`), cut (`1dV`) |
| `0x1D` (GS) | anything else | 2 | other GS commands |
| — | `0x00`, `0x10` | 1 | NUL / DLE, discarded |

The remaining bytes are decoded as **CP437** (`errors="replace"`), `\r` normalised to `\n`,
trailing whitespace stripped per line, and the whole text trimmed. If nothing printable remains,
the fallback `"Comando ESC/POS recibido sin texto."` is stored, so a payload that only contains
control codes (e.g. `_queue_ticket`'s `test` payload) is still visible in the dashboard.

### 4.5 Ticket retention

```mermaid
flowchart LR
    A["_add(printer, kind, text, content, raw, ext)"] --> B["ticket_id = time.time_ns()"]
    B --> C["write raw + display files<br/>to TICKET_DIR (subfolder per printer)"]
    C --> D{"len(deque) == 50?"}
    D -->|yes| E["remember last (oldest) ticket"]
    D -->|no| F["skip eviction"]
    E --> G["appendleft new ticket"]
    F --> G
    G --> H["unlink evicted ticket files"]
```

`ticket_id` is a monotonic nanosecond timestamp rendered as a decimal string — it doubles as the
URL segment (`/ticket/<printer>/<id>`, validated with `isdigit()`) and as the on-disk filename
base (`<id>.escpos` + `<id>.txt`, or `<id>.xml` + `<id>.png`). Retention is bounded in **both**
memory and disk, so long-running emulation never fills `TICKET_DIR`.

---

## 5. HTTP surface

| Method | Path | Server | Behaviour |
|--------|------|--------|-----------|
| `OPTIONS` | any | both | `204`, CORS + Private Network headers |
| `GET` | `/health` | both | `200` `application/json` → `{"status": "ok", "printers": ["bar","kitchen","cash"]}` |
| `GET` | `/` | panel (`:9100`) only | Auto-refreshing HTML dashboard (`200 text/html`); `404` on the ePOS server |
| `GET` | `/ticket/<printer>/<id>` | both | Ticket content: `image/png` or `text/plain; charset=utf-8`; `404` if unknown |
| `POST` | `/cgi-bin/epos/service.cgi` | ePOS (`:9103`) only | ePOS print job; SOAP envelope response |

All responses carry `X-Content-Type-Options: nosniff` and `Content-Length`.
The dashboard's ticket `<pre>` blocks are HTML-escaped (`html.escape`), so a ticket containing
markup cannot execute in the panel.

---

## 6. Odoo-side configuration: `scripts/configure_virtual_printers.py`

This script is **not** a module — it is an `odoo shell` snippet executed against a live database.
It wires the emulated printers into the ORM, and nothing else.

```mermaid
flowchart TD
    A["start: read env"] --> B{"VIRTUAL_PRINTER_HOST<br/>is a valid IP?"}
    B -->|no| X1["SystemExit<br/>'Define VIRTUAL_PRINTER_HOST con una IP valida.'"]
    B -->|yes| C{"pos.config POS_CONFIG_ID<br/>(default 2) exists?"}
    C -->|no| X2["SystemExit<br/>'No existe pos.config N.'"]
    C -->|yes| D["print current configuration<br/>(read-only preview)"]
    D --> E{"CONFIRM_DESTRUCTIVE == '1'?"}
    E -->|no| X3["SystemExit 0<br/>'Solo lectura'"]
    E -->|yes| F["upsert kds.printer 'VIRTUAL Barra' / 'VIRTUAL Cocina'"]
    F --> G["upsert pos.printer 'VIRTUAL Caja'"]
    G --> H["pos.config: other_devices=True<br/>link receipt printer"]
    H --> I["env.cr.commit()"]
    I --> J["print resulting record ids"]
```

### 6.1 Environment contract

| Variable | Required | Default | Meaning |
|----------|----------|---------|---------|
| `VIRTUAL_PRINTER_HOST` | **yes** | — | LAN IP where the `virtual-printers` container is reachable |
| `POS_CONFIG_ID` | no | `2` | `pos.config` to configure |
| `CONFIRM_DESTRUCTIVE` | no | unset | Anything other than `1` → preview only, no writes |

### 6.2 What it writes

**`kds.printer` records** (found by `name` + `company_id`, created if missing):

| Field | Value |
|-------|-------|
| `name` | `VIRTUAL Barra` / `VIRTUAL Cocina` |
| `station` | `bar` / `kitchen` |
| `port` | `9101` / `9102` |
| `ip` | `VIRTUAL_PRINTER_HOST` |
| `auto_print` | `True` |
| `active` | `True` |
| `lr_floor_ids`, `lr_table_ids` | cleared via `Command.clear()` → the emulator **accepts every table / floor** |

**`pos.printer` receipt record** — `VIRTUAL Caja`:

| Field | Value |
|-------|-------|
| `printer_type` | `epson_epos` |
| `use_type` | `receipt` |
| `printer_ip` | `<HOST>:9103` |
| `use_lna` | `True` |
| `use_cashdrawer` | `False` |
| `paper_size` | `80` |
| `timeout` | `5000` |
| `is_split_per_product` | `False` |

**`pos.config`** — sets `other_devices = True` and links `VIRTUAL Caja` into
`receipt_printer_ids` (with `Command.link`, so manual printers are preserved).

### 6.3 Two non-obvious constraints

1. **The host must be a private LAN IP, not `127.0.0.1`.** `kds.printer._check_network_target`
   (see [la_recaida_kds_addon_printing](../la_recaida_kds_addon/la_recaida_kds_addon_printing.md))
   rejects loopback, link-local and non-private addresses. The script's own `ipaddress.ip_address()`
   check only validates syntax; the ORM constraint is the one that enforces the private-range rule.
   Use the Docker host's LAN address (e.g. `192.168.1.8`), which is exactly how the emulator is
   published in `docker-compose.yml`.
2. **It writes no preparation printers.** The docstring is explicit: it must not *"registra[r]
   impresoras nativas de preparacion que dupliquen las comandas de la_recaida_kds"*. Comandas are
   owned by the KDS module; duplicating them in the POS would print every ticket twice.

It also does **not** close the POS session or touch orders — it is safe to run between services.

### 6.4 Usage

```bash
# Preview only (no writes)
docker compose exec -e VIRTUAL_PRINTER_HOST=192.168.1.8 \
  odoo odoo shell -d odoo_pos --no-http < scripts/configure_virtual_printers.py

# Apply
CONFIRM_DESTRUCTIVE=1 docker compose exec \
  -e CONFIRM_DESTRUCTIVE=1 -e VIRTUAL_PRINTER_HOST=192.168.1.8 \
  odoo odoo shell -d odoo_pos --no-http < scripts/configure_virtual_printers.py
```

The script commits its own transaction (`env.cr.commit()`, since the standalone shell owns it)
and reminds the operator to **reload the POS** so the browser picks up `VIRTUAL Caja`.

---

## 7. Deployment wiring

The emulator runs as the `virtual-printers` service in `docker-compose.yml`
(see [container_deployment_and_bootstrap](../../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md)):

| Aspect | Setting |
|--------|---------|
| Image | `odoo:20.0` (reused purely for its Python 3 interpreter) |
| Entrypoint | `python3 /scripts/virtual_printers.py` |
| User | `0:0` (root — required to write `/data`) |
| Env | `PYTHONDONTWRITEBYTECODE=1`, `TICKET_DIR=/data` |
| Volumes | `./scripts/virtual_printers.py:/scripts/virtual_printers.py:ro`, named volume `virtual-printer-data:/data` |
| Ports | `0.0.0.0:9100-9103` |
| Healthcheck | `urllib.request.urlopen('http://127.0.0.1:9100/health')`, 15 s interval, 4 retries, 5 s start period |
| Restart | `unless-stopped` |

Operational notes:

* The script is bind-mounted **read-only as a single file**; editing `scripts/virtual_printers.py`
  requires `docker compose restart virtual-printers`.
* Ticket history survives restarts because `/data` is the named volume
  `uastasi-virtual-printer-data`; in-memory deques are rebuilt empty, so the dashboard shows no
  tickets until the next print even though old files remain on disk.
* `main()` binds `0.0.0.0` and relies on Docker's port publishing for LAN exposure.
  `SIGTERM`/`SIGINT` trigger a graceful `shutdown()` + `server_close()` loop (bounded by the
  compose stop timeout).
* The ePOS server and the dashboard server are **separate `VirtualHTTPServer` instances** with
  the same handler class; `VirtualHTTPServer.epos` decides whether `POST /cgi-bin/epos/service.cgi`
  and `GET /` are served.

---

## 8. Security, limits and out-of-scope

**Deliberately absent:** authentication, TLS, origin allow-lists, rate limiting.

The emulators are intended for a trusted LAN during development. The controls that *are*
present are defensive rather than access controls:

* `MAX_RAW_BYTES` (4 MiB) and a 10 s socket timeout bound each TCP ticket.
* `MAX_HTTP_BYTES` (32 MiB) bounds each ePOS POST; oversized requests close the connection and
  answer `EXTRERR`.
* `MAX_RASTER_PIXELS` (16 Mpx) plus exact-length validation bound `raster_to_png`, preventing a
  malicious XML from forcing an enormous allocation. All parsing failures are caught and mapped
  to a `success="false"` SOAP response instead of an exception traceback.
* `X-Content-Type-Options: nosniff` on every response; dashboard text is `html.escape`d.
* `allow_reuse_address = True` avoids port-in-use failures on quick restarts.

**Explicitly out of scope** (and where the behaviour lives instead):

| Concern | Belongs to |
|---------|-----------|
| Converting ePOS XML to ESC/POS for a real USB printer | [pos_hardware_printing_bridge_epos_translator](pos_hardware_printing_bridge_epos_translator.md) |
| Duplicate-job suppression, device presence checks, job dumps | `epos_usb_bridge.Bridge` (translator) |
| Building comanda payloads, retry/backoff queue | [la_recaida_kds_addon_printing](../la_recaida_kds_addon/la_recaida_kds_addon_printing.md) |
| Journal / fire-and-forget guarantees on the cash receipt | `epos_usb_bridge` |

Note the emulator has **no dedupe window**: replaying the same ePOS body twice produces two
tickets, whereas the production translator ignores a repeated SHA-256 within `dedupe_window`
(10 s). That difference is intentional — QA wants to see every request that reached the printer.

---

## 9. Verification runbook

1. `docker compose up -d virtual-printers` — the healthcheck hitting `/health` must go green.
2. `curl -s http://<HOST>:9100/health` → `{"status": "ok", "printers": [...], ...}`.
3. Run `scripts/configure_virtual_printers.py` (preview, then `CONFIRM_DESTRUCTIVE=1`).
4. Open `http://<HOST>:9100/` in a browser; the page refreshes every 5 s.
5. From the POS, **send a comanda** for a bar item and a kitchen item → sections *Barra* and
   *Cocina* show decoded CP437 text (`COCINA`, `BARRA`, table, quantities, modifiers, `-` rules).
6. From the POS, **print a receipt** → the *Caja* section shows an inline PNG of the raster
   receipt (or the SOAP-level text if the ticket was text-only).
7. Confirm on disk: `docker compose exec virtual-printers ls /data/bar /data/kitchen /data/cash`
   — each ticket pair (`<id>.escpos|xml` raw + `<id>.txt|png` decoded) is present, max 50 per
   printer.
8. Negative check: `curl -s -X POST http://<HOST>:9103/cgi-bin/epos/service.cgi -d '<bad/>'`
   → SOAP `success="false" code="EXTRERR"`, and no ticket is added.

---

## 10. Quick reference

```mermaid
flowchart LR
    subgraph emu["virtual_printers.py (single process, no deps)"]
        P9100["9100 dashboard"]
        P9101["9101 bar ESC/POS"]
        P9102["9102 kitchen ESC/POS"]
        P9103["9103 cash ePOS"]
    end
    CFG["configure_virtual_printers.py<br/>odoo shell"] -->|"kds.printer x2"| P9101
    CFG -->|"kds.printer x2"| P9102
    CFG -->|"pos.printer VIRTUAL Caja"| P9103
    P9100 -->|"reads"| STORE["TicketStore<br/>memory deque(50) + /data files"]
    P9101 --> STORE
    P9102 --> STORE
    P9103 --> STORE
```

| Question | Answer |
|----------|--------|
| Dependencies | Python 3 standard library only |
| Entry point | `python3 scripts/virtual_printers.py` |
| Ticket storage | `TICKET_DIR` (default `/data`), 50 tickets per printer |
| Dashboard | `http://<HOST>:9100/`, refreshes every 5 s |
| Odoo config entry point | `odoo shell -d odoo_pos --no-http < scripts/configure_virtual_printers.py` |
| Records touched | `kds.printer` (`VIRTUAL Barra`, `VIRTUAL Cocina`), `pos.printer` (`VIRTUAL Caja`), `pos.config` |
| Sessions / orders modified | none |
