# ePOS USB Bridge Test Suite (`scripts/test_epos_usb_bridge.py`)

## Purpose

`scripts/test_epos_usb_bridge.py` is the automated regression suite for the ePOS → ESC/POS translator that runs the cash-drawer thermal printer (`POS80 Series`) of the restaurant. It exercises three layers of the bridge without any physical hardware:

1. **Translation layer** — `translate()` XML → ESC/POS byte generation for rasters, text, feeds, cuts and drawer pulses.
2. **Behaviour layer** — `Bridge.handle()` deduplication, error accounting and device handling.
3. **Transport / startup layer** — `EposHandler` HTTP surface (SOAP, CORS, health, 404) and `main()`'s port-busy exit code.

The suite is deliberately written against *real* payload shapes: the fixtures in `scripts/fixtures/epos/` mirror the SOAP envelopes that Odoo 20's ePOS driver actually sends (a `<image>` raster of the canvas plus `<cut type="feed">`, or a bare `<pulse>` for the drawer). Captured production traffic can replace those fixtures via the bridge's `--dump-dir` option and the assertions keep working.

Related pages: the code under test is described in [ePOS USB translator](pos_hardware_printing_bridge_epos_translator.md); the sibling fake-printing stack is in [virtual printers](pos_hardware_printing_bridge_virtual_printers.md); the parent overview is [POS hardware printing bridge](../pos_hardware_printing_bridge.md).

---

## Test Module Anatomy

| Element | Kind | Role |
|---|---|---|
| `bridge` (module global) | dynamically loaded module | `scripts/epos_usb_bridge.py` loaded by file path via `importlib.util.spec_from_file_location` |
| `FIXTURES` | `Path` | `scripts/fixtures/epos/`, resolved relative to the test file, so the suite is CWD-independent |
| `PREFIX` | `bytes` | `bridge.ESC_INIT + bridge.CP437`, the mandatory prologue of every ESC/POS payload |
| `fixture(name)` | helper | reads a fixture file as `bytes` |
| `envelope(inner)` | helper | wraps an arbitrary `<epos-print>` body into a complete SOAP envelope |
| `raster_block(payload)` | helper | locates the `GS v 0` raster command (`\x1d\x76\x30\x00`), decodes `rows`/`height` from the 4-byte header and slices the pixel body — used to assert geometry independently of the surrounding ESC/POS |
| `TranslateRaster` | `TestCase` | raster geometry, centering, bit packing, malformed raster rejection |
| `TranslateOther` | `TestCase` | drawer pulse, text/encoding, emphasis, cut modes, unknown-tag reporting |
| `BridgeBehaviour` | `TestCase` | dedupe window, error paths, counters, missing device |
| `HttpSurface` | `TestCase` | real `BridgeServer` on an ephemeral port driven over `http.client` |
| `Arranque` | `TestCase` | process-start contract: busy port → `EXIT_PORT_BUSY` (98) |

### Why the module is loaded by path

`scripts/` is not an importable package and the bridge is a standalone script with a `main()` entry point. The suite therefore bootstraps the module manually:

```python
_spec = importlib.util.spec_from_file_location(
    "epos_usb_bridge", pathlib.Path(__file__).with_name("epos_usb_bridge.py"))
bridge = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = bridge   # dataclasses necesita el modulo registrado
_spec.loader.exec_module(bridge)
```

The `sys.modules` registration is mandatory: `Bridge` and `Result` are `@dataclass` classes, and `dataclasses` resolves postponed annotations through `sys.modules[cls.__module__]`. Removing that line breaks class creation. Because of this pattern, no `pytest` plugin or package layout is required; the suite runs under plain `unittest`.

---

## Architecture and Component Relationships

```mermaid
flowchart TB
    subgraph T["test_epos_usb_bridge.py"]
        H1["fixture() / envelope() / raster_block()"]
        C1["TranslateRaster"]
        C2["TranslateOther"]
        C3["BridgeBehaviour"]
        C4["HttpSurface"]
        C5["Arranque"]
    end

    subgraph F["scripts/fixtures/epos/"]
        F1["recibo_80.xml"]
        F2["recibo_58.xml"]
        F3["pulso.xml"]
        F4["texto.xml"]
    end

    subgraph B["scripts/epos_usb_bridge.py"]
        TR["translate()"]
        BR["Bridge"]
        RS["Result"]
        SV["serve() / BridgeServer"]
        EH["EposHandler"]
        SR["soap_response()"]
        MN["main()"]
        EX["EXIT_PORT_BUSY = 98"]
    end

    subgraph D["procesos ePOS en Odoo POS"]
        O1["Odoo 20 ePOS driver"]
    end

    F1 --> H1
    F2 --> H1
    F3 --> H1
    F4 --> H1
    H1 --> C1
    H1 --> C2
    H1 --> C3
    H1 --> C4
    C1 --> TR
    C2 --> TR
    C3 --> BR
    BR --> TR
    BR --> RS
    C4 --> SV
    SV --> EH
    EH --> BR
    EH --> SR
    C4 --> EH
    C5 --> MN
    MN --> SV
    MN --> EX
    O1 -.->|"misma forma de payload"| F1
```

---

## Test Distribution and Coverage Map

```mermaid
flowchart LR
    A["TranslateRaster<br/>4 tests"] --> A1["recibo_80 centrado + cut feed"]
    A --> A2["recibo_58 ancho 360 dots"]
    A --> A3["raster ancho no multiplo de 8"]
    A --> A4["base64 invalido -> ValueError"]

    B["TranslateOther<br/>4 tests"] --> B1["pulso pin 0 y pin 1"]
    B --> B2["texto CP437 + ESC E + cut parcial"]
    B --> B3["etiquetas desconocidas reportadas"]

    C["BridgeBehaviour<br/>7 tests"] --> C1["dedupe dentro de ventana"]
    C --> C2["payloads distintos imprimen"]
    C --> C3["error no guarda hash"]
    C --> C4["ventana / XML invalido / vacio"]
    C --> C5["dispositivo ausente"]

    D["HttpSurface<br/>5 tests"] --> D1["POST SOAP + CORS"]
    D --> D2["OPTIONS preflight privado"]
    D --> D3["GET /health"]
    D --> D4["POST vacio / ruta 404"]

    E["Arranque<br/>1 test"] --> E1["puerto ocupado -> 98"]
```

---

## Functional Documentation

### 1. Translation tests (`TranslateRaster`, `TranslateOther`)

The translator is described in detail in [ePOS USB translator](pos_hardware_printing_bridge_epos_translator.md). The assertions here pin its observable byte contract:

| Assertion | What it locks down |
|---|---|
| `payload.startswith(ESC_INIT + CP437)` | Every job begins with `ESC @` reset followed by the CP437 codepage select; the printer is left in a known state per job |
| 80 mm receipt → `(rows, height) == (72, 120)` | 72 bytes/row = 576 head dots; a 512-dot canvas is centred with 32 dots (4 zero bytes) of left margin |
| 58 mm receipt → `(rows, height) == (72, 90)`, 13 zero bytes | Centring uses the same 576-dot head; the padding is rounded down to a whole byte (104 dots = 13 bytes), which is why the margin is not exact |
| Non-byte-aligned width (`13 × 3` px, all black) → `\xff\xf8` then 70 zero bytes | Bit packing is continuous across the row (39 bits) and the row is zero-padded to the full 72-byte head width — no column drift across rows |
| Trailing `\x1b\x64\x04\x1d\x56\x41\x00` | `<cut type="feed">` maps to `ESC d 4` (feed 4 lines) + `GS V 65 0` (full cut with feed) |
| Accented text present as CP437 bytes (`"Recibo de prueba ñ"`) | Text is encoded as CP437, not UTF-8 or Latin-1, so `ñ` survives on the thermal head |
| `\x1b\x45\x01` / `\x1b\x45\x00` | Emphasis on/off maps to `ESC E` |
| `\x1b\x64\x03` + `\x1d\x56\x42\x00` | `<cut type="partial">` feeds 3 lines and emits `GS V 66 0` |
| `<pulse/>` → `PREFIX + \x1b\x70\x00\x19\xfa` | Drawer kick uses `ESC p` with `t1=0x19`, `t2=0xfa`; with `drawer_pin=1` the first parameter becomes `0x01` (configurable via `--drawer-pin`) |
| `<barcode>` → `ignored == ["barcode"]` | Unsupported ePOS elements are *reported*, not silently dropped, and the drawer pulse in the same envelope still prints |
| Malformed base64 in `<image>` raises `ValueError` | A blank receipt would be worse than a loud failure: the cashier retries |

> **Design intent recorded by the tests:** `test_raster_invalido_falla_ruidoso` states the trade-off explicitly — the bridge prefers a visible error over a silently blank ticket. This propagates to `Bridge.handle()`, which converts the exception into an `EXTRERR` SOAP response instead of printing nothing.

### 2. Bridge behaviour tests (`BridgeBehaviour`)

```mermaid
sequenceDiagram
    participant T as "TestCase"
    participant B as "Bridge.handle()"
    participant TR as "translate()"
    participant W as "_write()"
    participant S as "self._seen (hash -> t)"

    T->>B: handle(body)
    B->>B: digest = sha256(body)
    B->>S: _is_duplicate(digest)?
    alt hash vigente en ventana
        S-->>B: True
        B-->>T: Result(ok=True, duplicate=True)
        Note over B: duplicates += 1, no se escribe al puerto
    else hash nuevo o expirado
        B->>TR: translate(body, head_dots, drawer_pin)
        alt XML invalido / raster invalido
            TR-->>B: ElementTree.ParseError | ValueError
            B-->>T: Result(ok=False, code="EXTRERR")
            Note over B: errors += 1, el hash NO se guarda
        else payload solo con preambulo
            B-->>T: Result(ok=False, code="EXTRERR")
        else payload imprimible
            B->>W: _write(payload)
            alt error de dispositivo
                W-->>B: "impresora ausente" / "no es un dispositivo de caracteres"
                B-->>T: Result(ok=False, code="EXTRERR")
                Note over B: errors += 1, el hash NO se guarda (reintento permitido)
            else exito o dry_run
                W-->>B: ""
                B->>S: self._seen[digest] = monotonic()
                B-->>T: Result(ok=True, escaped=len(payload))
                Note over B: printed += 1, self.last = payload
            end
        end
    end
```

Behaviours verified:

| Test | Contract |
|---|---|
| `test_duplicado_dentro_de_la_ventana` | Identical body twice within `dedupe_window=60` → second call `duplicate=True`, `printed == 1`, `duplicates == 1`. This is what stops the POS from printing the same ticket twice when its HTTP retry fires. |
| `test_payloads_distintos_imprimen` | 80 mm, 58 mm and pulse fixtures are all distinct hashes → `printed == 3`; dedupe is on content, not on timing |
| `test_error_no_guarda_hash` | Subclass `Fallando` overrides `_write` to fail twice: two `EXTRERR` results (`errors == 2`) and the third attempt prints. A failed job must remain retryable — only *successful* jobs are remembered. |
| `test_ventana_vencida_no_bloquea` | Uses `dedupe_window=0.01`; the test clears `b._seen` directly instead of sleeping, so it validates "once forgotten, a hash reprints" rather than the wall-clock expiry itself (the real expiry lives in the prune loop of `_is_duplicate`). |
| `test_xml_invalido` / `test_peticion_vacia` | Malformed XML and an empty `<epos-print>` both yield `EXTRERR` — the handler must answer SOAP with `success="false"` rather than crash the service |
| `test_dispositivo_ausente` | With `dry_run=False` and `device="/nonexistent/pos80"`, the result is `EXTRERR` **and** `health()["device_present"]` is `False` — a missing printer is a per-job error, never a service outage (matching the systemd unit, which deliberately has no USB dependency) |

### 3. HTTP surface tests (`HttpSurface`)

`setUp` builds a real `BridgeServer` through `serve(bridge, "127.0.0.1", 0)` (port `0` → ephemeral, so tests never collide) and runs `serve_forever()` in a daemon thread; `tearDown` shuts the server down and joins the thread. Requests are made with the standard library `http.client` — no third-party HTTP client is required.

```mermaid
sequenceDiagram
    participant J as "POS web (https://192.168.1.8:8443)"
    participant H as "EposHandler"
    participant B as "Bridge"
    participant L as "impresora /dev/lr-pos80"

    J->>H: OPTIONS /epos-print (Access-Control-Request-Private-Network: true)
    H-->>J: 204 + CORS + Allow-Private-Network: true
    J->>H: POST /epos-print?devid=local_printer&timeout=5000
    H->>H: split path on "?", compare with EPOS_PATH
    H->>H: validate Content-Length (1 .. MAX_BODY_BYTES)
    H->>B: handle(body)
    B->>L: _write(ESC/POS payload) (salvo --dry-run)
    B-->>H: Result(ok, code)
    H-->>J: 200 text/xml SOAP success="true|false" code="..."
    J->>H: GET /health
    H-->>J: 200 application/json {status, device_present, dry_run, printed, ...}
```

| Test | Contract |
|---|---|
| `test_post_responde_soap_y_cors` | `200`, `Access-Control-Allow-Origin: *`, body contains `success="true"`; the query string (`?devid=...&timeout=...`) is tolerated |
| `test_preflight_options` | `204` plus `Access-Control-Allow-Private-Network: true` — required so a page served from HTTPS can talk to `http://127.0.0.1:9200` under Chrome's Private Network Access rules |
| `test_health` | `GET /health` → JSON with `status == "ok"`, `dry_run == True`, `printed == 0`; this is the endpoint used operationally (`curl -s http://127.0.0.1:9200/health`) |
| `test_post_vacio_no_imprime` | `Content-Length: 0` is rejected *before* the bridge is touched: HTTP 200 with `success="false"` and `printed` unchanged |
| `test_ruta_incorrecta` | Any path other than `EPOS_PATH` (or `/health` for GET) → `404` |

### 4. Startup contract (`Arranque`)

`test_puerto_ocupado_sale_con_codigo_98` binds a listening socket first, then calls `bridge.main(["--host", "127.0.0.1", "--port", <busy>, "--dry-run"])` and asserts the return code is `bridge.EXIT_PORT_BUSY` (98) and that the captured `epos-usb-bridge` log contains `"ocupado"`.

```mermaid
flowchart TD
    S["main(argv)"] --> P["serve(bridge, host, port)"]
    P --> B{"bind/listen"}
    B -->|"EADDRINUSE"| E1["log: puerto ocupado + ss -ltnp hint"]
    E1 --> R98["return EXIT_PORT_BUSY (98)"]
    B -->|"EACCES"| E2["log: sin permiso, usa puerto > 1024"]
    E2 --> R1["return 1"]
    B -->|"otro OSError"| E3["log: no se pudo escuchar"]
    E3 --> R1
    B -->|"ok"| SF["server.serve_forever()"]
    SF -->|"KeyboardInterrupt"| CL["server_close()"]
    CL --> R0["return 0"]
```

This exit code is load-bearing for deployment: `scripts/systemd/lr-epos-bridge.service` sets `RestartPreventExitStatus=98`, so a duplicate instance fails loudly and stays `failed` instead of looping in restart. See [container deployment and bootstrap](../../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md) and the unit file itself (`scripts/systemd/lr-epos-bridge.service`).

---

## Data Flow: Fixtures → Bridge → Assertions

```mermaid
flowchart LR
    FX["scripts/fixtures/epos/*.xml"] -->|"read_bytes"| EN["envelope() / fixture()"]
    EN -->|"bytes"| TR["bridge.translate()"]
    TR -->|"payload, ignored"| PA["ESC/POS bytes"]
    PA --> RB["raster_block()"]
    RB -->|"rows, height, data"| AS["assertEquals sobre geometria y margenes"]
    PA --> AS2["assertIn / assertTrue sobre secuencias ESC/POS"]
    EN -->|"bytes"| BH["Bridge.handle()"]
    BH --> RES["Result"]
    RES --> AS3["assertTrue(ok) / assertEquals(code, EXTRERR)"]
```

| Fixture | Shape | Used by |
|---|---|---|
| `recibo_80.xml` | `<image width=512 height=120>` (80 mm canvas) + `<cut type="feed">` | `TranslateRaster`, `BridgeBehaviour`, `HttpSurface` |
| `recibo_58.xml` | `<image width=360 …>` (58 mm canvas) | `TranslateRaster`, `BridgeBehaviour` |
| `pulso.xml` | bare `<pulse/>` | `TranslateOther`, `BridgeBehaviour` |
| `texto.xml` | `<text>` with accents/emphasis + partial cut | `TranslateOther` |

---

## Running the Suite

```bash
# desde la raiz del repo
python3 -m unittest scripts/test_epos_usb_bridge.py -v

# o directamente (incluye unittest.main())
python3 scripts/test_epos_usb_bridge.py
```

Properties that make it safe to run anywhere:

* No hardware, no root, no network egress: all write paths are exercised under `dry_run=True` or against a non-existent device path, and the HTTP server binds an ephemeral port on `127.0.0.1`.
* No database and no Odoo import — the suite never touches the `odoo` container.
* Only the standard library (`base64`, `http.client`, `importlib.util`, `json`, `pathlib`, `socket`, `threading`, `unittest`).
* Runtime is dominated by thread start/stop and the `RestartPreventExitStatus`-related `main()` call, so it fits in the lint/verification loop described in [repository tooling and config](../../Engineering,_deployment,_recovery,_and_data_lifecycle/repository_tooling_and_config.md) (`ruff.toml` targets `py312` and applies `E4/E7/E9/F/B` to `scripts/`; `ty.toml` ignores unresolved imports because Odoo lives in the container).

Operational diagnostics that complement this suite live in [host diagnostics](../../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_host_diagnostics.md) (`scripts/pos80_fase1.py`, `scripts/ui_check.sh`), which probe the real `/dev/lr-pos80` node and the service port.

---

## Maintenance Guidance

* **Adding a fixture:** drop the captured `.epos.xml` (from `--dump-dir /var/lib/lr-epos-bridge`) into `scripts/fixtures/epos/` and write a test that asserts the *semantic* contract (geometry, cut mode, drawer pulse) rather than a full byte-for-byte golden payload — the `raster_block()` helper exists precisely to keep assertions readable.
* **Changing the head width:** `head_dots` defaults to 576; the centering tests encode `(576 - 512) / 2 = 32` dots and `(576 - 360) / 2 → 104`. Any change to the default requires updating both margin assertions.
* **Changing dedupe semantics:** `test_error_no_guarda_hash` is the guard rail that a failed write never suppresses a retry. Keep it failing loudly if `_seen[digest]` is ever written before `_write()` succeeds.
* **Changing the HTTP surface:** the CORS/Private-Network assertions are what make the browser-based POS able to reach the loopback bridge; any tightening of `_cors()` must be mirrored here and in the nginx configuration for the POS host.
* **Known test-suite shortcut:** `test_ventana_vencida_no_bloquea` clears `_seen` manually instead of waiting out the window. If the prune logic in `_is_duplicate` changes, add a test that exercises the real expiry path (`dedupe_window` smaller than the elapsed monotonic delta) so the shortcut does not hide a regression.
* **Hardware-specific mappings** (drawer pin, cut types, CP437) are validated here in isolation, but a full end-to-end print check still requires the physical printer and the KDS/printing paths described in [KDS printing](../la_recaida_kds_addon/la_recaida_kds_addon_printing.md).
