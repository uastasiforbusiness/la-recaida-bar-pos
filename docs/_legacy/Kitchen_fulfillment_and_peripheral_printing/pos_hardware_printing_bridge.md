# POS Hardware Printing Bridge (`pos_hardware_printing_bridge`)

The **host-side / peripheral side** of the printing stack of *La Recaída Bar*. Unlike every
other page in this wiki, this module contains **no Odoo addon**: it is a set of
dependency-free Python 3 scripts (plus one systemd unit) that sit *next to* Odoo and make
the physical printers work.

It solves three concrete problems:

| Problem | Component |
| --- | --- |
| The **cash-drawer / receipt printer (POS80)** is attached over **USB**, but Odoo's POS only speaks **Epson ePOS over HTTP/SOAP** | `scripts/epos_usb_bridge.py` — a translator that accepts the ePOS request the browser would send to a network printer and writes **ESC/POS** to `/dev/lr-pos80` |
| There is **no bar/kitchen printer** on a developer machine, so KDS comanda printing cannot be exercised | `scripts/virtual_printers.py` — a stdlib-only **printer emulator** (two raw ESC/POS TCP servers + one ePOS HTTP server + a web dashboard of the last 50 tickets per printer) |
| Registering those emulators in Odoo by hand is error-prone and risks duplicating comandas | `scripts/configure_virtual_printers.py` — an idempotent `odoo shell` script that writes the `kds.printer` and `pos.printer` records |

Everything here is **operationally critical but not product code**: it never touches the
database schema, it is not installed by Odoo, and it is deployed either as a
`docker-compose` service (`virtual-printers`) or as a systemd unit on the cashier host
(`lr-epos-bridge`).

> The *comanda* (station ticket) printing pipeline that consumes the virtual ESC/POS
> servers lives in the addon — see
> [KDS printing](la_recaida_kds_addon/la_recaida_kds_addon_printing.md). This page does not
> repeat that logic.

---

## 1. Where this module sits

```mermaid
flowchart TB
    subgraph Browser["Navegador del POS (caja)"]
        POSJS["point_of_sale<br/>epson_printer.js<br/>use_lna = Si"]
        KDSJS["_kds_print() -> pos.order.line"]
    end

    subgraph Odoo["Contenedor odoo:20.0"]
        POSPRN["pos.printer<br/>receipt / epson_epos"]
        KDSPRN["kds.printer<br/>kds.print.job"]
        PREP["motor de impresion nativo<br/>PREPARATION (desactivado)"]
    end

    subgraph Bridge["Esta pagina: pos_hardware_printing_bridge"]
        EPOS["epos_usb_bridge.py<br/>127.0.0.1:9200"]
        VIRT["virtual_printers.py<br/>:9100 panel · :9101 Barra<br/>:9102 Cocina · :9103 Caja ePOS"]
        CFG["configure_virtual_printers.py<br/>odoo shell, idempotente"]
    end

    subgraph HW["Hardware"]
        USB["POS80 USB<br/>/dev/lr-pos80"]
        LAN["Impresora Ethernet<br/>IP:9100"]
    end

    POSJS -->|"HTTP POST /cgi-bin/epos/service.cgi"| EPOS
    EPOS -->|"ESC/POS por /dev/lr-pos80"| USB
    POSPRN -.->|"config: printer_ip"| POSJS
    KDSJS --> KDSPRN
    KDSPRN -->|"TCP raw 9100"| LAN
    KDSPRN -.->|"QA sin hardware"| VIRT
    CFG -->|"escribe kds.printer y pos.printer"| KDSPRN
    CFG --> POSPRN
    PREP -.->|"se evita a proposito"| KDSPRN
```

Two different transports, two different drivers, one shared vocabulary (ESC/POS):

* **Receipts (customer)** → `pos.printer` with `printer_type=epson_epos` → the browser sends
  a SOAP envelope → `epos_usb_bridge.py` → USB ESC/POS.
* **Comandas (stations)** → `kds.printer` → raw TCP ESC/POS from the Odoo server → either a
  real Ethernet printer or the virtual emulator.

---

## 2. Sub-modules

| Sub-module page | Files | Responsibility |
| --- | --- | --- |
| [virtual printers](pos_hardware_printing_bridge/pos_hardware_printing_bridge_virtual_printers.md) | `scripts/virtual_printers.py`, `scripts/configure_virtual_printers.py` | The stdlib-only **emulator** (`TicketStore`, ESC/POS and ePOS decoders, raw TCP + HTTP servers, HTML dashboard) and the **idempotent registration script** that points Odoo's `kds.printer` / `pos.printer` records at it |
| [ePOS translator](pos_hardware_printing_bridge/pos_hardware_printing_bridge_epos_translator.md) | `scripts/epos_usb_bridge.py`, `scripts/systemd/lr-epos-bridge.service` | The **ePOS → ESC/POS translator**: XML parser, raster re-alignment to the 576-dot head, text/cut/pulse emitters, duplicate suppression, `Bridge` state, HTTP surface with CORS/Private-Network headers, and the hardened systemd unit that runs it as the cashier user |
| [ePOS test suite](pos_hardware_printing_bridge/pos_hardware_printing_bridge_epos_test_suite.md) | `scripts/test_epos_usb_bridge.py` | The `unittest` suite that pins the translator's behaviour: byte-exact raster/cut/pulse/text expectations from the `scripts/fixtures/epos/` fixtures, dedupe and error semantics, HTTP/CORS surface, and the `EXIT_PORT_BUSY = 98` contract with systemd |

---

## 3. Port map

| Port | Bind | Protocol | Consumer |
| --- | --- | --- | --- |
| `9100` | `0.0.0.0` (container) | HTTP | `/` HTML dashboard, `/health` JSON, `/ticket/<printer>/<id>` |
| `9101` | `0.0.0.0` (container) | Raw TCP ESC/POS | `kds.printer` station `bar` → *VIRTUAL Barra* |
| `9102` | `0.0.0.0` (container) | Raw TCP ESC/POS | `kds.printer` station `kitchen` → *VIRTUAL Cocina* |
| `9103` | `0.0.0.0` (container) | HTTP ePOS/SOAP | `pos.printer` *VIRTUAL Caja* (`printer_ip=<host>:9103`) |
| `9200` | `127.0.0.1` (host) | HTTP ePOS/SOAP | `pos.printer` USB (`printer_ip=127.0.0.1:9200`) |

The emulator deliberately reuses the **real** conventions (`9100` raw ESC/POS, ePOS at
`/cgi-bin/epos/service.cgi`) so that the emulator and the production printer are
interchangeable from Odoo's point of view: only the IP changes.

---

## 4. The two data flows

### 4.1 Cash receipt → USB printer (production)

```mermaid
sequenceDiagram
    participant B as Navegador POS
    participant H as EposHandler :9200
    participant Br as Bridge
    participant Dev as /dev/lr-pos80

    B->>H: OPTIONS /cgi-bin/epos/service.cgi<br/>Access-Control-Request-Private-Network
    H-->>B: 204 + CORS + Allow-Private-Network
    B->>H: POST XML SOAP (image 512xN + cut type=feed)
    H->>H: valida ruta, Content-Length <= 8 MiB
    H->>Br: handle(body)
    Br->>Br: sha256 + ventana de dedupe (10 s)
    Br->>Br: translate(xml) -> ESC/POS
    Note over Br: raster centrado en 576 puntos<br/>cut = avance 4 lineas + GS V
    Br->>Dev: os.open O_WRONLY, writes de 4096 B
    Br-->>H: Result(ok, escaped=n bytes)
    H-->>B: 200 SOAP response success="true"
    Note over B,H: el POS no se bloquea nunca:<br/>un fallo devuelve success="false" code="EXTRERR"
```

Key properties (details in the [translator page](pos_hardware_printing_bridge/pos_hardware_printing_bridge_epos_translator.md)):

* **Never let the POS hang**: a missing printer, an unparseable body or an empty job all
  produce a *successful HTTP exchange* carrying `success="false" code="EXTRERR"`. The
  cashier sees the Odoo error and can retry; the bridge stays up.
* **At-most-once printing** within the dedupe window: the browser may retry the same SOAP
  body; `Bridge._is_duplicate` compares sha256 digests, and only a *successful* print
  records the digest — so a genuine failure is immediately re-printable.
* **The raster is re-aligned server-side**: ePOS sends a 512-px (80 mm) or 360-px (58 mm)
  canvas and the ESC/POS `GS v 0` command has no alignment of its own. The bridge pads
  each row so the image lands centred on the 576-dot head.
* **Unsupported ePOS elements do not block**: `logo`, `barcode`, `symbol`, `hline`,
  `rectangle`, `page` are collected into `rejected_tags`, logged as a warning, and exposed
  in `/health`.

### 4.2 Virtual printers → emulator (QA / development)

```mermaid
sequenceDiagram
    participant Odoo as Odoo (kds.printer)
    participant Raw as RawPrinterServer :9101/:9102
    participant H as VirtualHTTPServer :9103
    participant St as TicketStore
    participant Web as Panel :9100

    Odoo->>Raw: TCP raw ESC/POS (comanda completa)
    Raw->>Raw: recv hasta MAX_RAW_BYTES, timeout 10 s
    Raw->>St: add_escpos(printer, payload)
    St->>St: decode_escpos -> texto cp437
    St->>St: escribe <id>.escpos + <id>.txt en TICKET_DIR
    Web->>St: snapshot()
    St-->>Web: ultimos 50 tickets por impresora
    Note over St,Web: deque con maxlen 50 &#45;- el ticket expulsado<br/>tambien se borra del disco

    Odoo->>H: POST SOAP ePOS (recibo de caja)
    H->>St: add_epos(payload)
    St->>St: raster_to_png() (PNG puro con zlib)
    St-->>H: Ticket kind=png
```

Details, including the ESC/POS command-skipping decoder and the hand-rolled PNG encoder,
are in the [virtual printers page](pos_hardware_printing_bridge/pos_hardware_printing_bridge_virtual_printers.md).

---

## 5. Deployment surfaces

```mermaid
flowchart LR
    subgraph Compose["docker-compose.yml (servicio virtual-printers)"]
        IMG["odoo:20.0 image<br/>solo por tener python3"]
        RUN["entrypoint: python3 /scripts/virtual_printers.py"]
        VOL1["./scripts/virtual_printers.py:ro"]
        VOL2["volume virtual-printer-data:/data<br/>TICKET_DIR=/data"]
    end

    subgraph Host["Host de caja (systemd)"]
        UNIT["lr-epos-bridge.service<br/>User=recaida · SupplementaryGroups=lp"]
        STATE["StateDirectory=lr-epos-bridge<br/>/var/lib/lr-epos-bridge (0750)"]
        UDEV["regla udev 99-lr-pos80.rules<br/>/dev/lr-pos80"]
    end

    IMG --> RUN
    RUN --> VOL1
    RUN --> VOL2
    UNIT --> STATE
    UNIT --> UDEV
```

### 5.1 Emulator as a compose service

`docker-compose.yml` declares `virtual-printers` as a `restart: unless-stopped` service that
runs the script with `user: "0:0"`, publishes `9100`–`9103` on `0.0.0.0`, keeps tickets in
the named volume `uastasi-virtual-printer-data`, and health-checks
`http://127.0.0.1:9100/health`. It reuses the `odoo:20.0` image **only** because it already
contains `python3`; the script imports nothing outside the standard library. See
[container deployment and bootstrap](../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md)
for the surrounding stack (db, odoo, proxy, volumes, networks).

> The compose file publishes these ports on all interfaces — acceptable because the
> emulator only *prints to a browser page* and never touches the database, but it must not
> be left running on a production host.

### 5.2 Translator as a systemd unit

`scripts/systemd/lr-epos-bridge.service` runs `epos_usb_bridge.py` as `recaida:recaida`
with `SupplementaryGroups=lp` (the `lp` group is what grants write access to
`/dev/lr-pos80`, owned `root:lp 0660`), a private state directory for `--dump-dir`,
`Restart=on-failure`/`RestartSec=5`, and a hardening block (`NoNewPrivileges`,
`ProtectSystem=strict`, `ProtectHome=read-only`, `RestrictAddressFamilies`, `MemoryDenyWriteExecute`,
`UMask=0027`, …). Two deliberate design points:

* **No dependency on the USB node**: the unit is `After=network.target` only, so the service
  starts even when the printer is unplugged; the symlink may appear later and `_write`
  reports the device as missing per job.
* **`RestartPreventExitStatus=98`** pairs with `EXIT_PORT_BUSY = 98`: a busy port means
  *another copy or another program* is listening, so the unit stops in `failed` instead of
  looping, and `journalctl` shows the reason once.

---

## 6. Configuration checklist

### 6.1 Cash receipt printer (USB, production)

| Where | Setting | Value |
| --- | --- | --- |
| `pos.printer` | `printer_type` | `epson_epos` |
| | `printer_ip` | `127.0.0.1:9200` |
| | `use_lna` | `Si` — this is what makes the driver use plain HTTP |
| | `paper_size` | `80` |
| | `use_cashdrawer` | `Si` (the `<pulse>` request is forwarded as `ESC p`) |
| | `timeout` | `5000` |
| `pos.config` | `other_devices` | `True` |
| systemd | `--device` | `/dev/lr-pos80` (udev alias), fall back to `/dev/usb/lp0` |
| systemd | `--drawer-pin` | `0` (pin 2 of the RJ11) or `1` (pin 5) |

`--dry-run` and `--dump-dir` are the two operational levers: dry-run prints nothing but
publishes decoded traffic in `/health`, and the dump directory keeps the last
`MAX_JOBS_KEPT = 20` `*.epos.xml` / `*.escpos.bin` pairs for offline inspection and for
regenerating `scripts/fixtures/epos/`.

### 6.2 Virtual printers (QA)

```bash
CONFIRM_DESTRUCTIVE=1 docker compose exec \
  -e CONFIRM_DESTRUCTIVE=1 -e VIRTUAL_PRINTER_HOST=<ip-lan> \
  odoo odoo shell -d odoo_pos --no-http < scripts/configure_virtual_printers.py
```

The script is **read-only unless `CONFIRM_DESTRUCTIVE=1`**, validates
`VIRTUAL_PRINTER_HOST` as an IP literal, is idempotent (search by name + company, then
`write` or `create`), clears the floor/table scope of the emulated `kds.printer` rows so
they receive *every* comanda, attaches the emulated receipt printer to
`pos.config.receipt_printer_ids`, and commits the transaction itself. `POS_CONFIG_ID`
defaults to `2`. Reload the POS afterwards so the browser picks up *VIRTUAL Caja*.

**It intentionally does not register Odoo's native preparation printers**: those would
duplicate every comanda already printed by
[the KDS printing pipeline](la_recaida_kds_addon/la_recaida_kds_addon_printing.md).

---

## 7. Interaction with the rest of the system

| Counterpart | Relationship |
| --- | --- |
| [KDS printing](la_recaida_kds_addon/la_recaida_kds_addon_printing.md) | **Consumer of the emulator.** `kds.printer` sends raw ESC/POS to `:9101`/`:9102` when the *VIRTUAL* rows exist; the module's own queue, retry cron and payload rendering are documented there |
| [la_recaida_kds addon](la_recaida_kds_addon.md) | Owns the `kds.printer` and `kds.print.job` models that `configure_virtual_printers.py` writes to |
| [container deployment and bootstrap](../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md) | Declares the `virtual-printers` compose service, the volumes and the `odoo-net` network |
| [POS config control center](../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_config_addon/la_recaida_pos_config_control_center.md) | Hosts `pos.config`/`pos.printer` configuration; the `other_devices` flag and the receipt printer list edited by the script live in this area |
| [la_recaida_branding addon](../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md) | Patches `PosOrderReceiptPrint` — i.e. the *content* of the receipt whose *transport* this module provides |
| [ODoo operations and data scripts](../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts.md) | Sibling family of operator scripts run through `odoo shell`; same conventions (env-var gated destructive mode, explicit `SystemExit` messages) |
| [Kitchen fulfillment and peripheral printing](../Kitchen_fulfillment_and_peripheral_printing.md) | Parent module grouping |

---

## 8. Design principles (why it looks like this)

1. **Stdlib only.** No `pytest`, no `requests`, no `RPi.GPIO`: both scripts import nothing
   outside the Python standard library, so they run inside the `odoo:20.0` image, on a bare
   Raspberry Pi, or under systemd's hardened profile without an install step.
2. **Python 3.10+ typing discipline.** `from __future__ import annotations`, `dataclass`
   models (`Bridge`, `Result`, `Ticket`), and `cast()` on `self.server` to avoid `Any`.
3. **Fail loud, never block.** Both surfaces translate failures into *answers*
   (`success="false"`, `404`, `EXTRERR`) rather than hangs; `EXIT_PORT_BUSY = 98` is the one
   deliberate hard exit, because a conflicted port is not recoverable by restarting.
4. **The database is written only by the shell script**, and only when
   `CONFIRM_DESTRUCTIVE=1` is set; the emulator and the translator never hold a DB cursor.
5. **The browser is cross-origin.** The POS page is served over `https://<ip-lan>:8443`
   (nginx) and POSTs to a LAN address, so both HTTP surfaces emit
   `Access-Control-Allow-Private-Network: true` and answer the `OPTIONS` preflight — without
   it Chrome blocks the request as mixed-private-network traffic.
6. **Byte-exact contracts are tested, not assumed.** `scripts/test_epos_usb_bridge.py`
   asserts the exact ESC/POS bytes for raster alignment (576-dot head, 512 and 360 canvases
   and a non-multiple-of-8 width), the `cut`/`pulse` sequences, dedupe/error semantics and
   the port-busy exit code — see the
   [test suite page](pos_hardware_printing_bridge/pos_hardware_printing_bridge_epos_test_suite.md).

---

## 9. Known limits and follow-ups

* **Loopback bind by default.** `epos_usb_bridge.py --host` defaults to `127.0.0.1`, which
  matches the documented Odoo setting `printer_ip=127.0.0.1:9200` (the POS browser and the
  bridge on the same cashier machine). Binding wider is possible but logs a warning, because
  it turns the translator into a LAN-accessible "print anything" endpoint.
* **Supported ePOS subset.** Text, raster images, feed, cut and drawer pulse only. Logos,
  barcodes and shapes are reported but not rendered.
* **Encoding is fixed to CP437.** Both the translator and the emulator assume the Spanish
  accents of CP437; a printer needing another code page requires changing `CP437` in
  `epos_usb_bridge.py` and the decoder table in `virtual_printers.py`.
* **Dedupe is in-memory.** A service restart resets the digest window (`dedupe_window`,
  default 10 s); it protects against browser retries, not against an operator pressing
  "print" twice minutes apart.
* **udev rule is an operator prerequisite.** `99-lr-pos80.rules` and the `lp` group
  membership are not shipped in the repo; the systemd unit documents them in its header
  comment. Without them, use `--device /dev/usb/lp0` and accept the permission drift.
* **540-ish lines of untested decoder.** `decode_escpos` in `virtual_printers.py` is a
  best-effort text extractor (it skips known ESC/POS command lengths); exotic command sets
  may leak bytes into the dashboard text. The raw `.escpos` file is always kept for
  ground truth.
