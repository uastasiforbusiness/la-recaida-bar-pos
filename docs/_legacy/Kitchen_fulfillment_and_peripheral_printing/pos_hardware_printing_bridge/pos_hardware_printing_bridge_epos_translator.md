# ePOS → ESC/POS USB Translator — `lr-epos-bridge`

> **Module:** `pos_hardware_printing_bridge` → `pos_hardware_printing_bridge_epos_translator`
> **Source files:** `scripts/epos_usb_bridge.py` (service), `scripts/systemd/lr-epos-bridge.service` (unit)
> **Runtime:** host-level systemd service, loopback `127.0.0.1:9200`, writes to `/dev/lr-pos80`

## 1. Introduction

The Odoo 20 POS prints the **cash-register receipt** from the **browser**, not from the
server: when a `pos.printer` record is configured as `epson_epos`, the web client renders the
receipt to a raster canvas and POSTs an **Epson ePOS XML/SOAP** request to
`http://<printer_ip>/cgi-bin/epos/service.cgi`. Epson's own TM printers speak that protocol
natively; a generic 80 mm **USB ESC/POS** printer does not.

`scripts/epos_usb_bridge.py` is the **protocol shim** that closes that gap. It is a small
standard-library HTTP server that:

1. Listens on loopback and accepts the **exact same request** the Odoo POS emits to the
   ePOS emulator (see [virtual printers](pos_hardware_printing_bridge_virtual_printers.md), which
   accepts the byte-identical envelope for testing).
2. Parses the SOAP envelope, translates every printable element of the
   `epos-print` body into **ESC/POS** commands, and writes the resulting byte stream to a
   character device (`/dev/lr-pos80` → the USB receipt printer).
3. Answers with a SOAP `<response success="true|false" code="…">`, so the POS believes it is
   talking to an Epson printer and never blocks on a missing device.

This is **Fase 2** of `PLAN_IMPRESORA_CAJA_USB.md` (the plan referenced from the systemd
unit's `Documentation=` line): the prototype translator plus its Phase 3 packaging
(`lr-epos-bridge.service`).

```mermaid
flowchart LR
    ODOO["Odoo POS web client<br/>epson_epos driver"] -->|"POST ePOS XML to 127.0.0.1:9200"| BR["epos_usb_bridge.py<br/>BridgeServer + EposHandler"]
    BR -->|"translate() to ESC/POS bytes"| DEV["/dev/lr-pos80<br/>char device, group lp"]
    DEV --> PRN["80 mm USB thermal printer<br/>576 dot head, RJ11 drawer"]
    BR -->|"SOAP response success true/false"| ODOO
```

---

## 2. Where this module fits

```mermaid
flowchart TB
    subgraph client["POS client (browser, loaded over https://LAN:8443)"]
        JS["point_of_sale<br/>epson_printer.js raster + cut + pulse"]
    end

    subgraph host["Docker host"]
        BRIDGE["lr-epos-bridge.service<br/>epos_usb_bridge.py :9200"]
        USB["/dev/lr-pos80"]
        VP["virtual-printers container<br/>ePOS emulator :9103"]
    end

    subgraph odoo["odoo container :8069"]
        POSPR["pos.printer<br/>printer_type=epson_epos"]
    end

    subgraph lan["LAN"]
        ETHER["kds.printer Ethernet ESC/POS<br/>bar :9101 kitchen :9102"]
    end

    POSPR -.->|"printer_ip"| JS
    JS -->|"ePOS HTTP POST (production)"| BRIDGE
    JS -->|"ePOS HTTP POST (testing)"| VP
    BRIDGE --> USB
    POSPR -.->|"raw ESC/POS TCP, committable tickets"| ETHER
```

The bridge is **only** responsible for the *cash register receipt* path. It does not touch:

* **Kitchen/bar comandas** — emitted server-side by `kds.printer` / `kds.print.job` as raw
  ESC/POS over TCP; see [la_recaida_kds printing](../la_recaida_kds_addon/la_recaida_kds_addon_printing.md).
* **The emulator used for QA** — a separate process that decodes and renders tickets in a web
  dashboard instead of printing them; see
  [virtual printers](pos_hardware_printing_bridge_virtual_printers.md).
* **Container orchestration** — the bridge runs on the **host**, outside Docker, because it
  needs a real character device. Container wiring is documented in
  [container deployment and bootstrap](../../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md).

Related documentation:

* Parent module: [pos_hardware_printing_bridge](../pos_hardware_printing_bridge.md)
* Wire-format test suite for this translator: [pos_hardware_printing_bridge_epos_test_suite](pos_hardware_printing_bridge_epos_test_suite.md)
* Emulator that accepts the same ePOS request: [pos_hardware_printing_bridge_virtual_printers](pos_hardware_printing_bridge_virtual_printers.md)
* Printer administration models: [la_recaida_kds_addon_printing](../la_recaida_kds_addon/la_recaida_kds_addon_printing.md)
* Odoo addon that configures the virtual printers through the ORM: see the
  [virtual printers](pos_hardware_printing_bridge_virtual_printers.md) page

---

## 3. Architecture

### 3.1 Component map of `scripts/epos_usb_bridge.py`

```mermaid
flowchart LR
    subgraph http_layer["HTTP layer"]
        EH["EposHandler<br/>BaseHTTPRequestHandler"]
        BS["BridgeServer<br/>ThreadingHTTPServer"]
    end

    subgraph core["Core"]
        BG["Bridge<br/>dataclass + lock"]
        RS["Result<br/>dataclass"]
    end

    subgraph translate_layer["Pure translation functions"]
        TR["translate(xml to ESC/POS)"]
        RB["raster_bytes<br/>GS v 0"]
        TB["text_bytes"]
        CB["cut_bytes"]
        FB["feed_bytes"]
        DB["drawer_bytes"]
        SR["soap_response"]
    end

    subgraph io_layer["Device / disk I/O"]
        WR["Bridge._write<br/>os.open + chunked write"]
        DU["Bridge._dump<br/>epos.xml + escpos.bin"]
    end

    EH -->|"POST service.cgi"| BG
    EH -->|"GET /health"| BG
    BS -->|"holds bridge reference"| BG
    BG --> TR
    BG --> RS
    TR --> RB
    TR --> TB
    TR --> FB
    TR --> CB
    TR --> DB
    BG --> WR
    BG --> DU
    EH --> SR
    WR --> DEV["/dev/lr-pos80"]
    DU --> DIR["dump dir, last 20 jobs"]
```

| Component | Type | Responsibility |
|-----------|------|----------------|
| `EposHandler` | `BaseHTTPRequestHandler` | HTTP surface: ePOS `POST`, `OPTIONS` preflight, `GET /health`; adds CORS / Private-Network headers; renders SOAP responses |
| `BridgeServer` | `ThreadingHTTPServer` | Thread-per-connection server (`daemon_threads`, `allow_reuse_address`) carrying the shared `Bridge` instance |
| `Bridge` | dataclass | Job pipeline: dedupe window, translation, device write, counters, dumps, `/health` payload. Serialised by an internal `threading.Lock` |
| `Result` | dataclass | Outcome of one job: `ok`, `code`, `detail`, `duplicate`, `escaped` (payload byte count); `__str__` renders a log line |
| `translate()` | function | Parses the SOAP envelope and dispatches each element to an ESC/POS emitter; returns `(payload, ignored_tags)` |
| `raster_bytes()` | function | Converts an ePOS `<image>` raster bitmap into an ESC/POS `GS v 0` bit image, padded/offset to the 576-dot head |
| `text_bytes()` / `feed_bytes()` / `cut_bytes()` / `drawer_bytes()` | functions | Element-level ESC/POS emitters (see §4.2) |
| `soap_response()` | function | Builds the `s:Envelope`/`response` document the POS expects |
| `serve()` | function | Binds the server, warns if the bind is not loopback |
| `main()` | function | CLI argument parsing, logging setup, bind-error handling, serve loop |

### 3.2 Concurrency model

```mermaid
flowchart TB
    A["Thread 1: POST receipt"] --> L{"Bridge._lock acquired"}
    B["Thread 2: POST cash drawer pulse"] --> L
    L --> C["_is_duplicate(digest) — prunes expired entries"]
    C --> D["translate() outside I/O concerns"]
    D --> E["_write(payload) chunked 4096 B writes"]
    E --> F["update _seen, counters, last payload"]
    F --> G["_dump(body, payload, digest)"]
    G --> H["release lock, return Result"]
```

* `BridgeServer` serves each connection in its own **daemon thread** (the POS may open a
  receipt request and a drawer request back-to-back).
* `Bridge.handle()` takes the lock for the **whole job**, so the dedupe bookkeeping, the
  device write and the counters can never interleave: two identical receipts racing each other
  cannot both be printed.
* Translation is performed *while holding the lock*, which is cheap (pure CPU, bounded by
  `MAX_RASTER_PIXELS`) and keeps the ordering guarantee simple.

### 3.3 Constants and tuning surface

| Constant | Value | Meaning |
|----------|-------|---------|
| `EPOS_PATH` | `/cgi-bin/epos/service.cgi` | The only accepted POST route; identical to the Epson printer path and to the emulator's |
| `DEFAULT_PORT` | `9200` | Loopback port configured in `pos.printer.printer_ip` |
| `DEFAULT_DEVICE` | `/dev/lr-pos80` | udev symlink for the USB printer (falls back to `/dev/usb/lp0` before Phase 3) |
| `MAX_BODY_BYTES` | `8 MiB` | Request body ceiling; larger or empty bodies are refused with `EXTRERR` |
| `MAX_RASTER_PIXELS` | `16 Mi` | Raster sanity bound (rejects absurd image dimensions before decoding) |
| `WRITE_CHUNK` | `4096` | Granularity of the device write loop |
| `MAX_JOBS_KEPT` | `20` | Retention of `.epos.xml` / `.escpos.bin` pairs in the dump dir |
| `EXIT_PORT_BUSY` | `98` | Exit status for "port already bound"; paired with `RestartPreventExitStatus=98` in the unit |
| `STRUCTURAL_TAGS` | `Envelope, Body, epos-print, response, parameter, connection` | SOAP / ePOS wrapper elements that are *not* printable work |
| `UNSUPPORTED_TAGS` | `logo, barcode, symbol, hline, rectangle, page` | Known ePOS elements this prototype does not render; logged, never fatal |

ESC/POS command bytes emitted by the translator:

| Sequence | Constant | Purpose |
|----------|----------|---------|
| `1B 40` | `ESC_INIT` | Initialise the printer (always the first bytes of every payload) |
| `1B 74 00` | `CP437` | Select code page PC437 so Spanish accents (`ñ`, `á`, …) print correctly |
| `1B 45 01/00` | `BOLD_ON/OFF` | `em="1"` on `<text>` |
| `1B 2D 01/00` | `UNDERLINE_ON/OFF` | `ul="1"` on `<text>` |
| `1D 21 11/00` | `DOUBLE_ON/OFF` | `dw="1"` or `dh="1"` (double width/height) |
| `1B 61 00/01/02` | `ALIGN` | `align="left" / "center" / "right"` |
| `1B 64 n` | — | `<feed>`, n lines |
| `1B 64 04` + `1D 56 41 00` | — | `<cut type="feed">` — feed 4 lines, full cut |
| `1B 64 04` + `1D 56 42 00` | — | `<cut type="partial">` — feed 4 lines, partial cut |
| `1B 70 00 19 FA` | — | `<pulse>` — drawer kick, pin 2 (`--drawer-pin 1` → pin 5) |
| `1D 76 30 00 …` | — | `GS v 0` raster bit image produced from `<image>` |

---

## 4. Translation pipeline

### 4.1 End-to-end flow of one print job

```mermaid
sequenceDiagram
    participant POS as POS browser (epson_printer.js)
    participant H as EposHandler
    participant B as Bridge
    participant T as translate()
    participant D as /dev/lr-pos80

    POS->>H: OPTIONS /cgi-bin/epos/service.cgi (PNA preflight)
    H-->>POS: 204 + Access-Control-Allow-Private-Network true
    POS->>H: POST /cgi-bin/epos/service.cgi body = ePOS XML
    H->>H: validate Content-Length (1 .. 8 MiB)
    H->>B: handle(body)
    B->>B: sha256(body), lock, _is_duplicate
    alt duplicate within dedupe_window
        B-->>H: Result ok, duplicate True
    else new job
        B->>T: translate(body, head_dots, drawer_pin)
        T-->>B: payload (ESC/POS), ignored tags
        B->>B: reject if payload <= ESC_INIT + CP437 (nothing printable)
        B->>D: os.open O_WRONLY + O_NOCTTY, write in 4096 B chunks
        D-->>B: write errors propagate as Result code EXTRERR
        B->>B: record digest in _seen, printed += 1, dump job
        B-->>H: Result ok, escaped = len(payload)
    end
    H-->>POS: 200 text/xml SOAP response success true/false
```

**Failure policy:** the POS must never stall. Every failure mode — malformed XML, invalid
base64, oversized body, missing device, `EACCES` on the device, nothing printable — is
converted into a SOAP `<response success="false" code="EXTRERR">` with HTTP status 200. The
cashier sees the normal POS behaviour and can reprint.

### 4.2 Element mapping

Each element of the `epos-print` body is visited **in document order** by `root.iter()`, so
the emitted ESC/POS stream preserves the order the POS composed:

```mermaid
flowchart TB
    X["ePOS element"] --> I{"image"}
    X --> TX{"text"}
    X --> FE{"feed"}
    X --> CU{"cut"}
    X --> PU{"pulse"}
    X --> ST{"structural tag"}
    X --> UN{"anything else"}
    I --> I2["raster_bytes: GS v 0, centred by zero padding"]
    TX --> TX2["text_bytes: align + em/ul/dw/dh + cp437 encode"]
    FE --> FE2["1B 64 n, from line= or unit=/30"]
    CU --> CU2["feed 4 lines + full or partial cut"]
    PU --> PU2["1B 70 m 25 250 (RJ11 drawer kick)"]
    ST --> ST2["skipped silently"]
    UN --> UN2["recorded in ignored list, logged as warning"]
```

| ePOS element | Attributes honoured | ESC/POS result |
|--------------|---------------------|----------------|
| `<image>` | `width`, `height`, `align`, base64 text | `GS v 0` raster bit image (§4.3) |
| `<text>` | `align`, `em`, `ul`, `dw`, `dh` | Alignment + style toggles around the CP437-encoded text (nesting closed in reverse order) |
| `<feed>` | `line` (integer) or `unit` (dots, 30 dots ≈ 1 line) | `1B 64 n`, n clamped to `0..255`, minimum 1 |
| `<cut>` | `type` (`feed` → full, `partial` → partial) | Always 4 feed lines first, then the cut |
| `<pulse>` | — (pin chosen by `--drawer-pin`) | `1B 70 m 25 250` |
| SOAP envelope tags | — | Skipped (`STRUCTURAL_TAGS`) |
| `logo`, `barcode`, `symbol`, `hline`, `rectangle`, `page`, … | — | Collected in `ignored`, surfaced in logs and in `/health` under `unsupported_tags` |

### 4.3 Raster conversion (`<image>` → `GS v 0`)

The receipt is one large bitmap; this is the only non-trivial translation step:

```mermaid
flowchart TB
    A["width, height, base64 payload"] --> B["_decode_raster: dimension bounds, base64 validation, exact byte length"]
    B --> C["target = max(head_dots, ceil(width/8)*8)"]
    C --> D["offset from align: 0 / half / full leftover"]
    D --> E["lead = zeros of offset//8 bytes (warns if offset not multiple of 8)"]
    E --> F["per row: lead + _row_bytes(source, width, y) + right filler"]
    F --> G["1D 76 30 00 + row_size lo/hi + height lo/hi + rows"]
```

Key properties:

* **Head geometry.** The POS80 head is **576 dots**. The receipt canvas is **512 dots**
  (80 mm) or **360 dots** (58 mm); `raster_bytes` pads to 576 and centres the image with zero
  bytes on the left, because `GS v 0` has no alignment attribute. The 58 mm offset (108 dots)
  is rounded down to a byte boundary (104 dots = 13 zero bytes) and a warning is logged.
* **Bit packing.** ePOS packs raster bits *contiguously* (no per-row padding). `_row_bytes`
  slices whole bytes when `width % 8 == 0` (the common case) and falls back to a per-pixel
  bit-shift loop otherwise, so a 13-pixel-wide test image still renders correctly.
* **Loud failures.** Invalid base64, non-matching byte length or out-of-range dimensions raise
  `ValueError`, which `Bridge.handle` turns into `EXTRERR`. The design intent recorded in the
  tests is explicit: *a visible error is better than a blank receipt* — the cashier retries.
* **Empty-payload guard.** If the translated output is only `ESC_INIT` + `CP437` (4 bytes),
  nothing printable was found and the job is rejected rather than emitting a blank line.

### 4.4 Duplicate suppression

The Odoo POS can retry a receipt (browser retry, double click, `timeout` expiry). Reprinting a
receipt silently is a real financial risk, so `Bridge` keeps a **time-window digest cache**:

```mermaid
flowchart LR
    A["sha256(body)"] --> B{"digest in _seen and now - seen <= dedupe_window"}
    B -->|"yes"| C["duplicates += 1, Result ok duplicate True"]
    B -->|"no"| D["translate + write"]
    D --> E{"write ok"}
    E -->|"yes"| F["_seen[digest] = monotonic()"]
    E -->|"no"| G["errors += 1, digest NOT stored, so a retry can still print"]
```

* Window default: **10 s** (`--dedupe-window`, `0` disables it entirely).
* Expired entries are pruned on every `handle()` call.
* A **failed** write never records the digest — the retry the cashier performs must go through.
* Two different receipts, or a receipt and a drawer pulse, are distinct digests and all print.

---

## 5. HTTP surface

```mermaid
flowchart TB
    REQ["incoming request"] --> M{"method"}
    M -->|OPTIONS| O["204, CORS + PNA headers, empty body"]
    M -->|POST| P{"path == /cgi-bin/epos/service.cgi"}
    P -->|no| N404["404 text/plain: ruta no encontrada"]
    P -->|yes| L{"1 <= Content-Length <= 8 MiB"}
    L -->|no| C1["close_connection = True, SOAP success false EXTRERR"]
    L -->|yes| H["Bridge.handle(body) -> SOAP response"]
    M -->|GET| G{"path == /health"}
    G -->|no| N404
    G -->|yes| J["200 application/json health payload"]
```

Headers added to **every** response (including errors) — the browser POST is **cross-origin**
(the POS UI is served from `https://<lan-ip>:8443` and posts to `http://127.0.0.1:9200`):

| Header | Value | Why |
|--------|-------|-----|
| `Access-Control-Allow-Origin` | `*` | Loopback-only service; the POS origin is not known at build time |
| `Access-Control-Allow-Methods` | `GET, POST, OPTIONS` | POST for jobs, OPTIONS for preflight |
| `Access-Control-Allow-Headers` | `Content-Type` | SOAP requests carry `text/xml` |
| `Access-Control-Allow-Private-Network` | `true` | **Required**: a private/secure origin reaching a loopback address triggers a Private Network Access preflight |
| `X-Content-Type-Options` | `nosniff` | Hardening |

Route table:

| Method | Path | Response |
|--------|------|----------|
| `POST` | `/cgi-bin/epos/service.cgi` (query string ignored — Odoo appends `?devid=…&timeout=…`) | `200 text/xml`, SOAP envelope with `success` + `code` |
| `OPTIONS` | any | `204`, empty body, CORS/PNA headers |
| `GET` | `/health` | `200 application/json` |

### `/health` payload

```json
{
  "status": "ok",
  "device": "/dev/lr-pos80",
  "device_present": true,
  "dry_run": false,
  "printed": 12,
  "duplicates": 2,
  "errors": 0,
  "unsupported_tags": []
}
```

`device_present` is an `os.path.exists` probe taken at request time, so `curl`ing `/health` is
the fastest way to confirm that the udev symlink resolved — without generating a ticket.

Logging: `EposHandler.log_message` is downgraded to `DEBUG` on the `epos-usb-bridge` logger,
so the journal carries only meaningful events (printed byte counts, duplicate skips, rejected
requests, unsupported tags).

---

## 6. Device write path

`Bridge._write` is deliberately strict — writing ESC/POS garbage to the wrong node is worse
than refusing the job:

```mermaid
flowchart TB
    A["_write(payload)"] --> B{"dry_run"}
    B -->|"yes"| OK["return empty string = success"]
    B -->|"no"| C{"os.path.exists(device)"}
    C -->|"no"| E1["return dispositivo ausente"]
    C -->|"yes"| D{"stat.S_ISCHR(mode)"}
    D -->|"no"| E2["return no es un dispositivo de caracteres"]
    D -->|"yes"| F{"os.open O_WRONLY with O_NOCTTY"}
    F -->|"OSError"| E3["log EACCES/ENOENT, return error"]
    F -->|"fd"| G["os.write loop, 4096 B slices"]
    G -->|"written below 1"| E4["return escritura incompleta"]
    G -->|"OSError"| E5["return error, always os.close(fd)"]
    G -->|"done"| OK
```

* `O_NOCTTY` prevents the process from acquiring a controlling terminal.
* The `memoryview` slicing loop handles short writes, which character devices can produce.
* The file descriptor is closed in a `finally` block, so an error mid-write never leaks an fd.
* Any error string becomes `Result(ok=False, code="EXTRERR", detail=…)` **with**
  `escaped=len(payload)`, and increments `Bridge.errors`.

**Job dumping** (`--dump-dir`): on success the pair
`<YYYYMMDD-HHMMSS>-<digest12>.epos.xml` / `.escpos.bin` is written so a problematic receipt can
be replayed offline; only the newest `MAX_JOBS_KEPT = 20` pairs are retained. Dump failures are
warnings, never job failures. Under systemd the directory is
`/var/lib/lr-epos-bridge` (`StateDirectory=`).

---

## 7. Deployment: `scripts/systemd/lr-epos-bridge.service`

```mermaid
flowchart LR
    UDEV["/etc/udev/rules.d/99-lr-pos80.rules<br/>symlink /dev/lr-pos80"] --> DEV["/dev/lr-pos80 (root:lp 0660)"]
    GRP["SupplementaryGroups=lp"] --> DEV
    UNIT["lr-epos-bridge.service"] --> PROC["python3 epos_usb_bridge.py<br/>--host 127.0.0.1 --port 9200<br/>--device /dev/lr-pos80<br/>--dump-dir /var/lib/lr-epos-bridge"]
    PROC --> DEV
    PROC --> STATE["StateDirectory=lr-epos-bridge<br/>/var/lib/lr-epos-bridge, 0750"]
    PROC --> PORT["127.0.0.1:9200"]
```

Prerequisites (from the unit's header comments, install-time only):

1. **udev rule** mapping the USB printer to a stable symlink: `/etc/udev/rules.d/99-lr-pos80.rules`
   → `/dev/lr-pos80`.
2. **Group membership**: the service user must be in `lp` (`sudo usermod -aG lp recaida`).
   The unit grants `SupplementaryGroups=lp`, so the session does not need to be re-logged.
3. **Repo path**: `WorkingDirectory=` and `ExecStart=` must point at the real checkout (the unit
   currently hard-codes `/home/recaida/Desktop/UASTASI`).

Install and verify:

```bash
sudo install -m 0644 scripts/systemd/lr-epos-bridge.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now lr-epos-bridge
systemctl status lr-epos-bridge --no-pager
journalctl -u lr-epos-bridge -n 50 --no-pager
curl -s http://127.0.0.1:9200/health
```

### 7.1 Unit semantics worth knowing

| Directive | Value | Rationale |
|-----------|-------|-----------|
| `After` | `network.target` | **No USB dependency**: the service stays up when the printer is unplugged and answers SOAP errors per job, so the POS never blocks and the symlink may appear later |
| `SupplementaryGroups` | `lp` | The node is `root:lp 0660`; without the group the write fails with `EACCES` |
| `ExecStart` | `--host 127.0.0.1 --port 9200 --device /dev/lr-pos80 --dump-dir /var/lib/lr-epos-bridge` | Loopback bind keeps the unauthenticated translator off the LAN |
| `StateDirectory` / `StateDirectoryMode` | `lr-epos-bridge` / `0750` | The only writable path allowed under `ProtectSystem=strict`; owned by the service user |
| `Restart` / `RestartSec` | `on-failure` / `5` | Transient device errors self-heal |
| `RestartPreventExitStatus` | `98` | `EXIT_PORT_BUSY`: a port conflict must **not** become a restart loop. The unit goes to `failed` and the journal shows the reason once |
| `StartLimitIntervalSec` / `StartLimitBurst` | `60` / `3` | Backstop against pathological loops |
| `TimeoutStopSec` | `15` | No job may hang shutdown forever |
| Hardening | `NoNewPrivileges`, `PrivateTmp`, `ProtectSystem=strict`, `ProtectHome=read-only`, `ProtectControlGroups`, `ProtectKernelModules`, `ProtectKernelTunables`, `RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX`, `RestrictNamespaces`, `LockPersonality`, `MemoryDenyWriteExecute`, `SystemCallArchitectures=native`, `UMask=0027` | The process only needs to read the repo (hence `ProtectHome=read-only`), bind loopback and write one character device |

The `98` contract is one half of a pair: `main()` returns `EXIT_PORT_BUSY` on `EADDRINUSE`
after logging the `ss -ltnp 'sport = :9200'` diagnostic, and the unit turns that exit status
into "stop, do not retry".

### 7.2 Odoo-side configuration

The translator is a drop-in for an Epson TM printer; the `pos.printer` record for the cash
register is configured exactly as it would be for real Epson hardware:

| Field | Value | Note |
|-------|-------|------|
| `printer_type` | `epson_epos` | Selects the browser ePOS driver (`epson_printer.js`) |
| `use_type` | `receipt` | Cash register role |
| `printer_ip` | `127.0.0.1:9200` | Host loopback where the bridge listens (the emulator uses `<host>:9103` instead) |
| `use_lna` | `Si` / `True` | **Required**: the Odoo 20 driver only uses plain HTTP when LNA is on, and the bridge speaks plain HTTP |
| `paper_size` | `80` | Drives the 512-dot canvas that `raster_bytes` centres on the 576-dot head |
| `use_cashdrawer` | `Si` / `True` | Enables the separate `<pulse>` request handled by `drawer_bytes` |
| `timeout` | `5000` | Milliseconds; keeps a stuck request from freezing the cashier screen |

The POS client is served through the nginx TLS proxy in `config/nginx/nginx.conf`
(`https://<lan-ip>:8443`); the cross-origin loopback POST from that page is what the CORS /
Private-Network headers exist for.

---

## 8. Design decisions (and why)

| Decision | Reason |
|----------|--------|
| Plain HTTP instead of HTTPS | The Odoo 20 driver (`epson_printer.js`) falls back to HTTP whenever `use_lna` is on; matching the driver avoids certificate handling on loopback |
| Answer `200` with SOAP `success="false"` on failure | The POS surfaces printer errors through the SOAP contract; a 4xx/5xx would surface as a generic network failure |
| Four feed lines before every cut | The driver sends `type="feed"`; without advancing, the blade cuts through the last text line |
| Feed lines derived from `unit` dots (30 dots ≈ 1 line) | ePOS addresses feed in dots; ESC/POS nibble commands address lines |
| Centre the raster by zero padding | `GS v 0` cannot align; receipt canvases (512/360) are narrower than the 576-dot head |
| Reject unparseable rasters loudly | A silently blank receipt is worse than a visible error the cashier can retry |
| Never fail on unknown elements | The POS must not be blocked by an element the prototype cannot draw; unknown tags are logged and reported through `/health` |
| Service does not `Requires` the USB device | Keeps the POS responsive and lets the symlink appear after boot |
| Exit 98 on a busy port | Distinguishes "another instance / another program owns 9200" from a transient failure that deserves a restart |
| Bind loopback by default | The endpoint is unauthenticated; `serve()` logs an explicit warning if the host is anything other than `127.0.0.1`, `::1` or `localhost` |

---

## 9. Observability and troubleshooting

```mermaid
flowchart TB
    S1["POS prints nothing"] --> Q1{"curl /health"}
    Q1 -->|"connection refused"| A1["service down or wrong port: systemctl status, ss -ltnp 'sport = :9200'"]
    Q1 -->|"device_present false"| A2["udev symlink missing: check /etc/udev/rules.d/99-lr-pos80.rules"]
    Q1 -->|"errors > 0"| A3["read journal: device absent, EACCES, EXTRERR detail"]
    Q1 -->|"unsupported_tags non-empty"| A4["element ignored by the prototype: barcode / logo / hline / rectangle / page"]
    Q1 -->|"ok, printed increases"| A5["translator fine: check the printer paper, head and cable"]
```

| Symptom | Likely cause | Where to look |
|---------|--------------|---------------|
| Service exits immediately, status `failed` | Port 9200 already taken (`EXIT_PORT_BUSY = 98`); e.g. a second copy or the virtual ePOS emulator | `journalctl -u lr-epos-bridge`, then `ss -ltnp 'sport = :9200'` |
| `EXTRERR` with `dispositivo ausente` | udev rule missing, or the printer is unplugged | `/health` → `device_present` |
| `EXTRERR` with a permission string | Service user not in the `lp` group, or a non-char device at the path | `ls -l /dev/lr-pos80`, `journalctl` |
| Browser console `CORS` / preflight errors | `use_lna` off, so the driver posts over HTTPS, or the request never reached the OPTIONS handler | `pos.printer` config; `curl -X OPTIONS -i http://127.0.0.1:9200/cgi-bin/epos/service.cgi` |
| Receipt prints but is shifted or clipped | Wrong `paper_size` for the loaded roll (512-dot vs 360-dot canvas) | `paper_size` on `pos.printer`; journal warns when an offset is not byte-aligned |
| Duplicate receipts | Retries outside the 10 s dedupe window | `--dedupe-window`; check the `duplicates` counter |
| Nothing prints, no error | Payload contained only unsupported elements | `unsupported_tags` in `/health`, journal warning |
| Need to inspect a real job | Replay from the dump dir | `--dump-dir`, newest 20 `.epos.xml` / `.escpos.bin` pairs |

`--dry-run` performs the full translation and updates all counters **without** touching the
device — the recommended way to test a new printer model or a changed receipt layout.

---

## 10. Testing

The translator's behaviour is pinned by `scripts/test_epos_usb_bridge.py`, which exercises the
pure translation functions (`translate`, `raster_bytes`, `text_bytes`, `cut_bytes`,
`feed_bytes`, `drawer_bytes`), the HTTP surface (SOAP answer, CORS, preflight, `/health`,
unknown route, empty body) and the startup contract (exit code 98 on a busy port). It uses
fixed ePOS XML fixtures (`recibo_80.xml`, `recibo_58.xml`, `pulso.xml`, `texto.xml`) and runs
against `Bridge(dry_run=True)` so no hardware is required.

See [pos_hardware_printing_bridge_epos_test_suite](pos_hardware_printing_bridge_epos_test_suite.md)
for the full test breakdown.

Style: the file is linted under the repository `ruff.toml` (`target-version = "py312"`,
`line-length = 120`); `scripts/` is *not* in the exclude list, unlike the vendored addons.

---

## 11. Limitations and out of scope

* **Prototype scope.** Only `<image>`, `<text>`, `<feed>`, `<cut>` and `<pulse>` are
  implemented. `logo`, `barcode`, `symbol`, `hline`, `rectangle` and `page` are logged as
  unsupported and reported through `/health`, so a receipt using them prints partially. Adding
  an element means adding one `elif` branch in `translate()` plus a fixture and a test.
* **No authentication.** The service is unauthenticated by design; it is safe only because it
  binds loopback. `serve()` warns loudly otherwise.
* **One device per process.** `--device` is a single character device; running two receipt
  printers means two instances on two ports (`EXIT_PORT_BUSY` makes that explicit).
* **Text is CP437 only.** Accented Spanish characters are covered; other scripts would need a
  different code page selection.
* **Stateless counters.** `printed` / `duplicates` / `errors` live in memory and reset when the
  service restarts; long-term observability comes from the journal and the dump dir.
* **Not responsible for committable tickets.** Kitchen and bar comandas travel a completely
  different path (server-side TCP) — see
  [la_recaida_kds printing](../la_recaida_kds_addon/la_recaida_kds_addon_printing.md).
