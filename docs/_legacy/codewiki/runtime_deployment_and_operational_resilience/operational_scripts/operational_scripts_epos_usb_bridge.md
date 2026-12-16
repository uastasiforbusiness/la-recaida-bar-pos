# ePOS → ESC/POS USB Bridge (`operational_scripts_epos_usb_bridge`)

## Purpose

This module documents the **local receipt-printing bridge** used by La Recaída Bar's
Odoo 20 POS: a small stdlib-only Python service that accepts the *ePOS* SOAP/HTTP
requests emitted by Odoo's `epson_printer.js` driver and re-emits them as **ESC/POS**
bytes on a raw USB character device (`/dev/usb/lp0`, or the stable udev symlink
`/dev/lr-pos80`).

It replaces the CUPS stack (and is the sibling of the ticket emulators described in
[virtual printers](operational_scripts_virtual_printers.md)). The bridge is *Fase 2/3*
of the `PLAN_IMPRESORA_CAJA_USB.md` plan; `scripts/pos80_fase1.py` is the *Fase 1*
hardware feasibility probe that the same plan uses to decide whether the direct
ESC/POS path is viable at all.

| File | Role |
| --- | --- |
| `scripts/epos_usb_bridge.py` | The bridge service itself (`Bridge`, `BridgeServer`, `EposHandler`, `Result`, translation helpers, CLI `main`) |
| `scripts/pos80_fase1.py` | Manual/hardware validation of the raw device (`Check`, payload generators, prerequisite probe) |
| `scripts/test_epos_usb_bridge.py` | Unit + HTTP integration tests (`TranslateRaster`, `TranslateOther`, `BridgeBehaviour`, `HttpSurface`, `Arranque`) |
| `scripts/systemd/lr-epos-bridge.service` | Production systemd unit (hardening, restart policy, `EXIT_PORT_BUSY` handling) |
| `scripts/udev/99-lr-pos80.rules` | Stable symlink `/dev/lr-pos80` → `/dev/usb/lpN` plus `GROUP="lp"`, `MODE="0660"` |
| `scripts/fixtures/epos/*.xml` | Captured/derived ePOS envelopes: `recibo_80.xml`, `recibo_58.xml`, `texto.xml`, `pulso.xml` |

---

## Architecture

```mermaid
flowchart LR
    subgraph Browser["POS browser (Chromium, HTTPS origin https://ip-lan:8443)"]
        JS["epson_printer.js<br/>use_lna = Si"]
    end

    subgraph Host["POS workstation (host, not Docker)"]
        subgraph Service["scripts/epos_usb_bridge.py (systemd: lr-epos-bridge)"]
            HS["BridgeServer<br/>ThreadingHTTPServer"]
            EH["EposHandler<br/>GET /health, POST /cgi-bin/epos/service.cgi, OPTIONS"]
            BR["Bridge<br/>lock + dedupe + counters"]
            TR["translate()<br/>raster / text / feed / cut / pulse"]
            WR["Bridge._write()<br/>chunked os.write"]
        end
        DEV["/dev/lr-pos80 -> /dev/usb/lp0<br/>char device, root:lp 0660"]
        UDEV["scripts/udev/99-lr-pos80.rules"]
        UNIT["scripts/systemd/lr-epos-bridge.service"]
        STATE["/var/lib/lr-epos-bridge<br/>last 20 job dumps"]
    end

    POS80["POS80 thermal printer<br/>576 dots, ESC/POS"]

    JS -->|"HTTP POST (SOAP envelope)"| EH
    EH --> HS
    EH --> BR
    BR --> TR
    BR --> WR
    WR --> DEV
    BR --> STATE
    UDEV -.->|"creates symlink"| DEV
    UNIT -.->|"runs + hardens"| Service
    DEV --> POS80
```

Key structural decisions (all driven by Odoo 20's `epson_printer.js`):

* The driver only speaks plain **HTTP** when `use_lna = Si`; therefore the bridge is
  HTTP-only (no TLS) and binds to loopback.
* A receipt is a `<image>` (raster of the canvas) followed by `<cut type="feed">`; the
  cash drawer is a **separate** request containing `<pulse>`.
* The POS page is a different origin than `127.0.0.1:9200`, so the handler must answer
  CORS **preflight** requests and advertise `Access-Control-Allow-Private-Network`.

### Component responsibilities

| Component | Responsibility |
| --- | --- |
| `BridgeServer(ThreadingHTTPServer)` | `daemon_threads = True`, `allow_reuse_address = True`; owns the single `Bridge` instance shared by all handler threads |
| `EposHandler(BaseHTTPRequestHandler)` | Routes `POST /cgi-bin/epos/service.cgi`, `GET /health`, `OPTIONS` preflight; adds CORS/nosniff headers; always answers SOAP `200` with `success="true|false"` for ePOS calls |
| `Bridge` | Dataclass holding device config and counters; serialises work under a `threading.Lock`; hashes the request body with SHA-256 for duplicate suppression; translates, writes, dumps, and reports health |
| `Result` | Value object (`ok`, `code`, `detail`, `duplicate`, `escaped`) printed as `ok (N bytes)` / `error EXTRERR` / `duplicado` |
| `translate()` | Pure function: XML bytes → `(escpos_payload, ignored_tags)` |
| `raster_bytes()` / `_decode_raster()` / `_row_bytes()` | ePOS raster payload → `GS v 0` bit-image block, re-padded to a 576-dot head |
| `text_bytes()`, `feed_bytes()`, `cut_bytes()`, `drawer_bytes()` | Remaining ePOS elements → ESC/POS sequences |
| `soap_response()` | Builds the ePOS-print SOAP `<response>` envelope the POS driver expects |
| `main()` | CLI, logging setup, `serve()` startup, distinct exit codes |

---

## Request lifecycle

```mermaid
sequenceDiagram
    participant POS as POS Browser (epson_printer.js)
    participant H as EposHandler
    participant B as Bridge
    participant T as translate()
    participant D as /dev/lr-pos80

    POS->>H: OPTIONS /cgi-bin/epos/service.cgi (preflight)
    H-->>POS: 204 + CORS + Access-Control-Allow-Private-Network#58 true
    POS->>H: POST /cgi-bin/epos/service.cgi?devid=local_printer&timeout=5000
    H->>H: validate Content-Length (1 .. 8 MiB)
    H->>B: handle(body)
    B->>B: sha256(body) + dedupe window check
    B->>T: translate(body, head_dots, drawer_pin)
    T-->>B: payload, ignored_tags
    B->>B: reject if payload has no printable content
    B->>D: chunked os.write (4096 B per call)
    B-->>H: Result(ok, escaped=len(payload))
    H-->>POS: 200 text/xml SOAP success="true"
```

### HTTP surface

| Method | Path | Behaviour |
| --- | --- | --- |
| `OPTIONS` | any | `204` + CORS headers incl. `Access-Control-Allow-Private-Network: true` |
| `POST` | `/cgi-bin/epos/service.cgi` (query string ignored) | Reads body, calls `Bridge.handle`, always replies `200` with a SOAP `<response>`; oversized/empty body ⇒ `success="false" code="EXTRERR"` and connection closed |
| `POST` | anything else | `404 text/plain` |
| `GET` | `/health` | JSON: `status`, `device`, `device_present`, `dry_run`, `printed`, `duplicates`, `errors`, `unsupported_tags` |
| `GET` | anything else | `404 text/plain` |

Every response carries the CORS headers plus `X-Content-Type-Options: nosniff`.
Request logging is delegated to `LOGGER.debug` (`server_version = "LR-EposBridge/0.1"`).

### ePOS element → ESC/POS mapping

`translate()` walks the whole tree, dispatching on the *local* tag name (namespace
prefix stripped):

| ePOS element | ESC/POS output | Notes |
| --- | --- | --- |
| `<image width height align>` | `GS v 0` bit-image, header `row_bytes`/`height` little-endian | Centred by zero-padding: `(target - width) // 2`; `target = max(head_dots, ceil(width/8)*8)`. A non-multiple-of-8 offset logs a warning and rounds down |
| `<text em ul dw dh align>` | `ALIGN` + `BOLD_ON/OFF` (`ESC E`) + `UNDERLINE_ON/OFF` (`ESC -`) + `DOUBLE_ON/OFF` (`GS !`) + CP437 bytes | Attributes are opened and closed *around* the text; encoding is `cp437` with `errors="replace"` |
| `<feed line \| unit>` | `ESC d n` | `unit` is scaled at 30 dots ≈ 1 line at 203 dpi, clamped to 1…255 |
| `<cut type>` | `ESC d 4` then `GS V A 0` (full) or `GS V B 0` (partial) | Four feed lines are always inserted first so the blade does not slice text |
| `<pulse>` | `ESC p m 25 250` | `m=0` (pin 2) by default, `m=1` (pin 5) via `--drawer-pin 1` |
| `Envelope`, `Body`, `epos-print`, `response`, `parameter`, `connection` | — | Structural, silently skipped |
| `logo`, `barcode`, `symbol`, `hline`, `rectangle`, `page` | — | Collected in `UNSUPPORTED_TAGS`, reported in the journal and in `/health.unsupported_tags`; the POS is never blocked |
| anything else | — | Also collected as ignored and returned to the caller |

Every payload starts with `ESC @` + `ESC t 0` (initialise + select CP437).

### Raster pipeline

```mermaid
flowchart TD
    A["ePOS &lt;image&gt; base64 text"] --> B["_decode_raster()<br/>whitespace strip + strict b64"]
    B -->|"width*height &gt; 16 Mi pixel or bad length"| X["ValueError -> EXTRERR"]
    B --> C["_row_bytes(source, width, y)"]
    C -->|"width % 8 == 0 (fast path)"| C1["slice source bytes"]
    C -->|"width % 8 != 0"| C2["bit-shift into zero-padded row"]
    C1 --> D["offset = pad for center/right on target width"]
    C2 --> D
    D --> E["GS v 0 + row_bytes/height header + rows"]
    E --> F["payload returned to Bridge.handle"]
```

The head-dots default is **576** (POS80), while the receipt canvas is 512 dots
(80 mm) or 360 dots (58 mm); the padding therefore yields 32 dots (4 zero bytes) and
108 dots (rounded to 104, 13 bytes) respectively — exactly what `TranslateRaster`
asserts.

---

## Resilience and failure semantics

```mermaid
flowchart TD
    S["POST body"] --> H{"sha256 within dedupe_window?"}
    H -->|yes| DUP["Result(ok=True, duplicate=True)<br/>printed unchanged, duplicates++"]
    H -->|no| T{"translate()"}
    T -->|"ParseError / ValueError"| E1["Result(False, 'EXTRERR')<br/>errors++, hash NOT stored"]
    T -->|ok, empty payload| E2["Result(False, 'EXTRERR', 'sin elementos imprimibles')"]
    T -->|ok, payload| W{"_write()"}
    W -->|"device missing / not char / OSError"| E3["Result(False, 'EXTRERR', detail) errors++ hash NOT stored"]
    W -->|"success"| OK["Result(ok=True) printed++, seen[digest]=now, optional dump"]
```

Resilience properties of the design:

* **Never blocks the POS**: every failure is communicated as a SOAP
  `success="false" code="EXTRERR"` with HTTP 200, so the POS browser surfaces a
  retryable error instead of hanging.
* **No false positives on retry**: the hash is stored *only after* a successful write,
  so a failed job can be immediately retried (tested by `BridgeBehaviour.test_error_no_guarda_hash`).
* **Duplicate suppression**: identical bodies inside `--dedupe-window` (default 10 s)
  are acknowledged as success but not re-printed (`Bridge._is_duplicate` prunes expired
  entries on each call).
* **Fail loud on bad raster**: malformed base64 or a pixel/length mismatch raises
  `ValueError` rather than printing a blank receipt, so the cashier retries.
* **Bounded inputs**: `MAX_BODY_BYTES = 8 MiB`, `MAX_RASTER_PIXELS = 16 Mi pixels`,
  writes are chunked in 4096-byte `os.write` calls with short-write detection.
* **Startup failures are distinguishable**: `errno.EADDRINUSE` ⇒ exit **98**
  (`EXIT_PORT_BUSY`) with a hint to inspect `ss -ltnp 'sport = :9200'`; `EACCES` ⇒
  exit 1 with "use a port above 1024"; any other bind error ⇒ exit 1. The unit sets
  `RestartPreventExitStatus=98` so an occupied port leaves the service `failed` once
  instead of looping.
* **Privilege hygiene**: the device must be a character device
  (`stat.S_ISCHR`) and is opened with `O_WRONLY | O_NOCTTY`; a missing node is
  reported as `dispositivo ausente` and reflected in `/health.device_present`.

### Process exit codes

| Script | Code | Meaning |
| --- | --- | --- |
| `epos_usb_bridge.py` | `0` | Clean shutdown (Ctrl-C / SIGTERM) |
| `epos_usb_bridge.py` | `98` | Port already in use (`EXIT_PORT_BUSY`) |
| `epos_usb_bridge.py` | `1` | Permission or other bind error |
| `pos80_fase1.py` | `0` | Checks OK / dry-run / all jobs sent |
| `pos80_fase1.py` | `2` | Prerequisite failure (`FAIL` checks) |
| `pos80_fase1.py` | `3` | Write to the device failed |

---

## Deployment and operation

### 1. Stable device node (udev)

`scripts/udev/99-lr-pos80.rules` matches `KERNEL=="lp[0-9]*", SUBSYSTEM=="usbmisc"`
with `ATTRS{idVendor}=="0416"`, `ATTRS{idProduct}=="5011"`, `ATTRS{serial}=="83700000000"`
and creates `SYMLINK+="lr-pos80"` with `GROUP="lp"`, `MODE="0660"`. Because the serial
is pinned, swapping printers requires editing the rule.

```bash
sudo install -m 0644 scripts/udev/99-lr-pos80.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=usbmisc --action=add
ls -l /dev/lr-pos80    # -> /dev/usb/lp0, root:lp, 0660
```

### 2. Service process (systemd)

`scripts/systemd/lr-epos-bridge.service` runs the bridge as user `recaida` with
`SupplementaryGroups=lp` (required for the `0660 root:lp` node), `StateDirectory=lr-epos-bridge`
(→ `/var/lib/lr-epos-bridge`, mode `0750`, used as `--dump-dir`), `Restart=on-failure`,
`TimeoutStopSec=15`, and a hardening profile (`ProtectSystem=strict`,
`ProtectHome=read-only`, `NoNewPrivileges`, `MemoryDenyWriteExecute`,
`RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX`, `UMask=0027`, …). Notably it has
**no dependency on the USB node**, so the service stays up and answers SOAP errors when
the printer is unplugged and the symlink can appear later.

```bash
sudo install -m 0644 scripts/systemd/lr-epos-bridge.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now lr-epos-bridge
systemctl status lr-epos-bridge --no-pager
journalctl -u lr-epos-bridge -n 50 --no-pager
curl -s http://127.0.0.1:9200/health
```

The unit's `ExecStart` path is hard-coded (`/home/recaida/Desktop/UASTASI`); change it
if the checkout moves.

### 3. Odoo configuration

Create the POS cash-drawer printer (`pos.printer`) in Odoo with:

| Field | Value |
| --- | --- |
| `printer_ip` | `127.0.0.1:9200` |
| `use_lna` | `Si` (this is what makes the driver use HTTP) |
| `paper_size` | `80` |
| `use_cashdrawer` | `Si` |
| `timeout` | `5000` |

The bridge runs on the **host**, not in Compose: the `odoo` container in
`docker-compose.yml` is not given access to `/dev/lr-pos80`. The Kubernetes-free,
single-container topology (db / odoo / proxy / virtual-printers) is described in
[runtime deployment configuration](../runtime_deployment_configuration.md); when the
real drawer printer is unavailable, the ePOS emulator on `:9103` of the
`virtual-printers` service is the drop-in alternative (see
[virtual printers](operational_scripts_virtual_printers.md)).

### 4. Bridge CLI

```bash
# Rehearsal: translate and dump, write nothing
python3 scripts/epos_usb_bridge.py --dry-run --dump-dir /tmp/epos

# Production shape (what the unit runs)
python3 scripts/epos_usb_bridge.py --port 9200 --device /dev/lr-pos80 \
        --dump-dir /var/lib/lr-epos-bridge

# Without the udev rule, fall back to the raw kernel node
python3 scripts/epos_usb_bridge.py --device /dev/usb/lp0
```

| Flag | Default | Purpose |
| --- | --- | --- |
| `--host` | `127.0.0.1` | Bind address; a non-loopback bind logs a warning ("exposes the translator off loopback") |
| `--port` | `9200` | Listen port (`DEFAULT_PORT`) |
| `--device` | `/dev/lr-pos80` | Character device to write ESC/POS to |
| `--head-dots` | `576` | Print-head width in dots; drives raster centring and minimum row width |
| `--drawer-pin` | `0` | `0` ⇒ RJ11 pin 2, `1` ⇒ pin 5 |
| `--dedupe-window` | `10.0` | Seconds a body hash suppresses a repeat print; `<= 0` disables |
| `--dry-run` | off | Translate and count but skip `_write` |
| `--dump-dir` | none | Store `<stamp>-<hash12>.epos.xml` + `.escpos.bin`, keeping only the last `MAX_JOBS_KEPT = 20` pairs |
| `--log-level` | `INFO` | `logging` level for the `epos-usb-bridge` logger |

### 5. Observability

* **`GET /health`** is the liveness/status probe: it reports `device_present`
  (an `os.path.exists` on the node, evaluated per request), `dry_run`, cumulative
  `printed` / `duplicates` / `errors` counters, and `unsupported_tags` — the set of
  ePOS elements the POS has sent that this prototype cannot render.
* **Journal**: `journalctl -u lr-epos-bridge` shows one line per printed job with byte
  count and hash prefix, plus warnings for unsupported tags, missing device and port
  conflicts.
* **Job dumps** in `/var/lib/lr-epos-bridge` are the primary forensic/regression
  artifact: replacing `scripts/fixtures/epos/*.xml` with a real capture keeps the test
  suite valid.

---

## Phase 1 hardware probe (`scripts/pos80_fase1.py`)

`pos80_fase1.py` is the standalone "can we even write ESC/POS to this node?" probe. It
uses no Odoo, no Docker and no CUPS.

```bash
python3 scripts/pos80_fase1.py --check      # prerequisites only (exit 0 / 2)
python3 scripts/pos80_fase1.py --dry-run --print-bytes
python3 scripts/pos80_fase1.py --repeat 3   # texto + raster 384x72 + gaveta
python3 scripts/pos80_fase1.py --device /dev/lr-pos80 --cut partial --no-drawer
```

`run_checks()` returns a list of `Check(level, label, detail)` rows (`OK` / `WARN` /
`FAIL`) covering: node existence, character-device type with major:minor, write
permission (with the `sudo usermod -aG lp $USER` remedy), USB identity against
`EXPECTED_ID = ("0416", "5011")` and `EXPECTED_SERIAL`, processes holding the node
(`/proc/*/fd` scan — usually `cupsd`), and whether `cups` / `cups-browsed` are active
(they poll the USB device and should be stopped for the test).

Three payloads are generated: `text_payload()` (CP437 accents, bold, double-width,
feed + full/partial cut), `raster_payload()` (`GS v 0` 384×72 pattern with border, a
top-left filled box, a diagonal and ticks every 48 dots — it reveals mirroring,
inversion, width and resolution at a glance), and `drawer_payload()` (`ESC p 0 25 250`).
With `--dry-run` nothing is written, but a `FAIL` check still stops a real print run.

---

## Test coverage (`scripts/test_epos_usb_bridge.py`)

The suite loads `epos_usb_bridge.py` via `importlib` (registering it in `sys.modules`
because the module uses dataclasses) and reads fixtures from `scripts/fixtures/epos/`.

| Test class | What it locks down |
| --- | --- |
| `TranslateRaster` | 80 mm receipt centred with 4 zero bytes of left margin and full cut; 58 mm with 13 bytes; width not a multiple of 8 re-packed correctly; malformed base64 raises `ValueError` |
| `TranslateOther` | Drawer pulse on pin 2 and pin 5; CP437 text with accents, bold on/off, feed and partial cut; unknown tags (`barcode`) reported while the rest still prints |
| `BridgeBehaviour` | Duplicate inside the window is acknowledged but not reprinted; distinct payloads all print; failed writes do not poison the dedupe map and keep `errors` accurate; invalid XML and empty envelopes yield `EXTRERR`; a missing device yields `EXTRERR` and `device_present == False` |
| `HttpSurface` | Real `BridgeServer` on an ephemeral port: SOAP success + CORS on `POST`, `204` preflight with `Access-Control-Allow-Private-Network`, `/health` JSON, empty body ⇒ `success="false"` with `printed == 0`, unknown route ⇒ `404` |
| `Arranque` | Binding an already-occupied port makes `main()` return `EXIT_PORT_BUSY` (98) and log the "ocupado" message the systemd unit relies on |

Run with `python3 -m unittest scripts/test_epos_usb_bridge.py` (or the repo's pytest
configuration — see [runtime deployment configuration](../runtime_deployment_configuration.md)
for the lint/type settings in `ruff.toml` and `ty.toml`).

---

## Limits and known constraints

* **Raster only** for images: `<logo>`, `<barcode>`, `<symbol>`, `<hline>`,
  `<rectangle>` and `<page>` are ignored and surfaced via `unsupported_tags`.
* **CP437 only**: characters outside CP437 become `?`; the POS must keep receipts in
  code page 437 (or the driver must rasterise them, as it does for the canvas image).
* **Single printer**: one `Bridge` = one device node; multiple drawers need multiple
  bridge instances on distinct ports.
* **Loopback by design**: binding to `0.0.0.0` exposes an unauthenticated print
  endpoint; the unit keeps `--host 127.0.0.1`.
* **Offset granularity**: centring pads in whole bytes, so an odd dot offset is
  rounded down with a warning (negligible for 576/512/360-dot geometries).
* **The dedupe map is in-memory**: a restart forgets recent hashes, so an immediate
  replay after a restart will print twice.
* **Prototype scope**: `server_version = "LR-EposBridge/0.1"`; the module hard-codes a
  single ePOS path and one `Content-Type` handling (no chunked request bodies).

## Related pages

* [Operational scripts](../operational_scripts.md) — parent index of all maintenance scripts
* [Virtual printers](operational_scripts_virtual_printers.md) — the `:9103` ePOS emulator that accepts the same SOAP envelope
* [Runtime deployment configuration](../runtime_deployment_configuration.md) — Compose topology, nginx/TLS, lint configuration
* [POS data and session fixes](operational_scripts_pos_data_and_session_fixes.md) — nearby POS maintenance tooling
