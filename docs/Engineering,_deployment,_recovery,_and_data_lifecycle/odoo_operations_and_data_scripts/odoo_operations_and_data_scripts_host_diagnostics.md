# Host Diagnostics Scripts (MCP DSN Builder, POS80 Printer Probe, UI Token Guard)

The **host-side diagnostic layer** of the UASTASI / La Recaída Bar Odoo 20 POS repository: three self-contained scripts that answer three questions the operator asks *before* touching Odoo —

1. *"Can I reach the POS database in read-only mode from my agent/tooling?"* → `scripts/mcp_dsn.py`
2. *"Can this laptop talk to the physical POS80 receipt printer at the kernel level?"* → `scripts/pos80_fase1.py`
3. *"Is the shared POS UI still obeying the design-token contract?"* → `scripts/ui_check.sh`

| Script | Language | Runs on | Touches Odoo (`env`) | Mutates anything | Exit codes |
|---|---|---|---|---|---|
| `scripts/mcp_dsn.py` | Python 3 (stdlib only) | Host workstation | No | No — prints one DSN line | `0`, `1` (missing secret) |
| `scripts/pos80_fase1.py` | Python 3 (stdlib only) | Host workstation | No | Writes bytes to a `/dev` node (paper, cash drawer) | `0`, `2`, `3` |
| `scripts/ui_check.sh` | Bash (`set -euo pipefail`) | Host workstation | No | No — read-only `grep` | `0`, `1` |

> These files are **operational tooling, not addon code**: they live in `scripts/`, are never imported by Odoo and never run inside `odoo shell`. Unlike their siblings they do **not** need a container: they are the *outside-the-stack* probes that validate the host, the printer device node and the CSS source tree.
>
> Parent page: [Odoo operations and data scripts](../odoo_operations_and_data_scripts.md) — full script catalogue and the shared execution doctrine.
> Sibling modules: [POS session recovery](odoo_operations_and_data_scripts_pos_session_recovery.md) · [Catalog data maintenance](odoo_operations_and_data_scripts_catalog_data_maintenance.md) · [La Recaída bootstrap](odoo_operations_and_data_scripts_la_recaida_bootstrap.md)

---

## 1. Why these three scripts exist

```mermaid
flowchart TD
    A["Agent / developer wants SQL visibility into odoo_pos"] --> B["Cannot write the password into .omp/dbhub.toml: it is versioned"]
    B --> C["scripts/mcp_dsn.py builds a URL-encoded DSN from .env and prints it"]
    C --> D[".omp/dbhub.toml consumes it as DSN env var, execute_sql readonly"]

    E["Ticket printer is silent: is it Odoo, CUPS, usblp or the cable?"] --> F["scripts/pos80_fase1.py prerrequisite checks"]
    F --> G["Direct ESC/POS write to /dev/lr-pos80: text, raster, drawer"]
    G --> H["Decision: is the ePOS to ESC/POS translation path viable?"]

    I["New POS screen adds a hardcoded hex colour or a local --lr-admin-* var"] --> J["Theme drifts, dark mode and rebranding break silently"]
    J --> K["scripts/ui_check.sh fails the build of the branch"]
```

Three concrete failure modes drive the module:

1. **Secrets must not be versioned, but tooling needs a connection string.** `.omp/dbhub.toml` declares the DBHub MCP source as `dsn = "${DSN}"` — the value is injected at runtime, never written to the tree. `scripts/mcp_dsn.py` is the documented way to synthesise that value from `.env`, with correct URL-encoding (`urllib.parse.quote(value, safe="")`) so a random hex password containing `@`, `:` or `/` does not corrupt the DSN.
2. **A printer problem has four candidate layers.** The POS80 path has an *unusual* shape — the host prints through a kernel character device, not through a network service. Before writing any translation code (`scripts/epos_usb_bridge.py`, see [POS hardware printing bridge](../../Kitchen_fulfillment_and_peripheral_printing/pos_hardware_printing_bridge.md)) someone must decide whether `/dev/usb/lp0` is reachable and exclusive. `scripts/pos80_fase1.py` is that go/no-go gate: it distinguishes *"no device node"* from *"no write permission"* from *"CUPS is polling the port"* from *"the printer is fine"*.
3. **CSS drift is invisible until a screen looks wrong.** The POS UI is themed by a single token file (`extra-addons/la_recaida_branding/static/src/css/tokens.css`) consumed by eight screen stylesheets. Nothing in Odoo's asset pipeline stops an addon from reintroducing a literal hex colour or a screen-scoped variable. `scripts/ui_check.sh` is the static guard.

---

## 2. Architecture overview

```mermaid
flowchart TB
    subgraph host["Host (Linux workstation / bar server)"]
        ENVFILE[".env (chmod 600)"]
        MCPDSN["scripts/mcp_dsn.py"]
        POS80["scripts/pos80_fase1.py"]
        UICHK["scripts/ui_check.sh"]
        SCREENS[("8 screen CSS files under extra-addons")]
        TOKENS["la_recaida_branding/.../tokens.css"]
    end

    subgraph agent["Agent / MCP runtime"]
        MCPJSON[".omp/mcp.json (injects DSN)"]
        DBHUB[".omp/dbhub.toml (DBHub source)"]
        ALLOW[".omp/config.yml (allowedServers)"]
    end

    subgraph compose["Docker network uastasi-odoo20-net"]
        DBSVC["db — postgres:16"]
        PGDB[("database odoo_pos")]
    end

    DEVNODE["/dev/lr-pos80 -> /dev/usb/lp0 (udev 99-lr-pos80.rules)"]
    PRINTER["POS80 thermal printer / RJ11 cash drawer"]

    ENVFILE -->|"POSTGRES_USER / POSTGRES_PASSWORD"| MCPDSN
    MCPDSN -->|"one DSN line on stdout"| MCPJSON
    MCPJSON --> DBHUB
    ALLOW --> DBHUB
    DBHUB -->|"execute_sql readonly · max_rows 200"| DBSVC
    DBSVC --- PGDB

    POS80 -->|"stat · os.access · sysfs identity · /proc holders · systemctl"| DEVNODE
    DEVNODE -->|"chunked write, 4096 bytes per call"| PRINTER

    UICHK -->|"grep: literal hex, local vars, !important count"| SCREENS
    TOKENS -.->|"only legal declaration site for --lr-* tokens"| SCREENS
```

Three properties are common to all three scripts:

* **Stdlib-only, dependency-free.** No `psycopg2`, no `odoo`, no Node, no `python-dotenv`. They run on a bare host with `python3` / `bash`.
* **Read-only by construction or by intent.** `mcp_dsn.py` and `ui_check.sh` cannot mutate anything; `pos80_fase1.py` writes only to a device node, and only after every prerequisite check has passed.
* **Machine-readable exit codes.** Each script encodes its verdict in `$?` so it can be chained in a shell pipeline or a future CI job — see the table in §1 and the per-script reference below.

---

## 3. `scripts/mcp_dsn.py` — read-only DSN for the DB MCP server

### 3.1 Role

Builds the PostgreSQL connection string that the **DBHub MCP server** uses to inspect `odoo_pos` in strictly read-only mode. It is the bridge between the secret store (`.env`) and the MCP configuration, and it exists precisely so that credentials are **never printed separately and never written to a versioned file**.

```mermaid
sequenceDiagram
    participant OP as Operator / shell wrapper
    participant S as scripts/mcp_dsn.py
    participant E as .env (repo root)
    participant M as .omp/mcp.json
    participant H as DBHub MCP server
    participant P as db:5432 / odoo_pos

    OP->>S: python3 scripts/mcp_dsn.py
    S->>E: read text lines
    E-->>S: POSTGRES_USER, POSTGRES_PASSWORD
    S->>S: strip comments, blanks, surrounding quotes
    S->>S: urllib.parse.quote(user, safe="")
    S->>S: urllib.parse.quote(password, safe="")
    S-->>OP: single stdout line postgresql://user:pass@db:5432/odoo_pos
    OP->>M: export DSN from that line
    M->>H: start server with DSN env
    H->>P: execute_sql, readonly = true, max_rows = 200
    P-->>H: rows
```

### 3.2 Behaviour reference

| Aspect | Implementation |
|---|---|
| Env file location | `Path(__file__).resolve().parent.parent / ".env"` — resolved from the *script*, so the script works from any working directory |
| Parsing | `read_env()` skips blank lines and `#` comments, splits on the **first** `=`, strips surrounding `"` or `'`. Missing file returns `{}` (no error) |
| User resolution | `.env` → process env → hardcoded fallback `odoo` |
| Password resolution | `.env` → process env → **abort** (`SystemExit("POSTGRES_PASSWORD ausente en .env")`, exit `1`) |
| Encoding | `urllib.parse.quote(value, safe="")` — every reserved character percent-encoded, so hex secrets are safe |
| Output contract | **exactly one line**, a DSN, on stdout. Nothing else is printed — no banner, no user name, no password |
| Target endpoint | Hardcoded: host `db`, port `5432`, database `odoo_pos` |

### 3.3 Consumers and secret hygiene

* `.omp/dbhub.toml` declares `[[sources]] id = "odoo_pos"`, `dsn = "${DSN}"` and a single tool `execute_sql` with `readonly = true` and `max_rows = 200` — read-only enforcement is on the **MCP side**, not on the PostgreSQL role. The DSN builder is therefore a convenience, not a security boundary: a DSN with write privileges would still be filtered by `readonly = true`.
* `.omp/config.yml` restricts the loaded MCP servers to `codegraph`, `odoo-db` and `playwright`, so the DB MCP is the only database surface an agent has.
* Both files are documented in [repository tooling and config](../repository_tooling_and_config.md); this page only covers the *producer* of the DSN.
* Because the DSN host is the Compose service name `db`, the DBHub process must be able to resolve it — i.e. it has to run inside (or attached to) the `uastasi-odoo20-net` network defined in `docker-compose.yml`. On the bare host the name `db` does not resolve; that is expected, see [container deployment and bootstrap](../container_deployment_and_bootstrap.md).

### 3.4 Failure modes

| Symptom | Cause | Remedy |
|---|---|---|
| `POSTGRES_PASSWORD ausente en .env` (exit 1) | `.env` not bootstrapped, or password moved to the shell environment only | run `./setup.sh`, or export `POSTGRES_PASSWORD` before calling the script |
| DSN rejected / cannot resolve host | DBHub running outside the Compose network | run the MCP server inside the Compose network |
| Wrong database or user | Values are hardcoded/derived: database `odoo_pos`, user from `POSTGRES_USER` | edit the script (intentionally a one-line, reviewable change) |
| Secret leaking into shell history | Operator ran `echo $(python3 scripts/mcp_dsn.py)` | pass the output straight into the process env, never echo it |

---

## 4. `scripts/pos80_fase1.py` — physical ESC/POS probe (Phase 1 of the USB plan)

### 4.1 Role

A **standalone hardware feasibility test**: it writes raw ESC/POS bytes directly to the kernel character device of the POS80 printer, bypassing Odoo, Docker and CUPS entirely. Its purpose is to decide — before a single line of bridge code is written — whether *route A* (translate ePOS network payloads into ESC/POS on the host) is viable on this machine.

It is the *physical* counterpart of the emulator layer: `scripts/virtual_printers.py` and `scripts/epos_usb_bridge.py` implement the production path and are documented in [POS hardware printing bridge](../../Kitchen_fulfillment_and_peripheral_printing/pos_hardware_printing_bridge.md).

### 4.2 Component map

```mermaid
flowchart LR
    subgraph cli["CLI entry"]
        MAIN["main(argv) — argparse"]
    end

    subgraph probes["prerequisite probes (read-only)"]
        PICK["pick_device(explicit)"]
        RUNCHK["run_checks(device)"]
        ID["usb_identity(device) — /sys/class/usbmisc"]
        HOLD["device_holders(device) — /proc/*/fd"]
        SVC["service_state(name) — systemctl is-active"]
        GRP["group_names() — grp"]
    end

    subgraph payloads["payload builders (pure bytes)"]
        TEXT["text_payload(cut_type)"]
        RASTER["raster_payload(width=384, height=72)"]
        DRAWER["drawer_payload()"]
        ENC["enc() — cp437 · cut() · feed()"]
    end

    subgraph io["device I/O"]
        SEND["send(device, payload) — O_WRONLY, 4096-byte chunks"]
        HEX["hexdump(payload, limit=48)"]
    end

    OUT["Check.render() lines on stdout"]

    MAIN --> PICK --> RUNCHK
    RUNCHK --> ID
    RUNCHK --> HOLD
    RUNCHK --> SVC
    RUNCHK --> GRP
    RUNCHK --> OUT
    MAIN --> TEXT
    MAIN --> RASTER
    MAIN --> DRAWER
    TEXT --> ENC
    RASTER --> ENC
    DRAWER --> ENC
    MAIN --> SEND
    MAIN --> HEX
    OUT --> MAIN
```

### 4.3 The `Check` value object

`Check` is the diagnostic verdict record: a tiny, dependency-free struct that makes the probe output uniform and greppable.

| Member | Signature | Meaning |
|---|---|---|
| `__init__` | `(level: str, label: str, detail: str = "")` | `level` is one of `" OK "`, `"WARN"`, `"FAIL"` (padded to width 4 so columns align) |
| `render()` | `-> str` | `"[ OK ] label: detail"`, or `"[ OK ] label"` when `detail` is empty |
| `failed` | `@property -> bool` | `True` only when `level == "FAIL"`; `WARN` never blocks a print job |

### 4.4 Prerequisite checks (`run_checks`)

Evaluated in order; a missing device node short-circuits everything else.

| # | Label | Pass condition | Level on failure |
|---|---|---|---|
| 1 | `nodo de dispositivo` | `os.path.exists(device)` — else return immediately | `FAIL` (+ hint: printer off / `usblp` not loaded) |
| 2 | `tipo de nodo` | `stat.S_ISCHR` | `FAIL` |
| 3 | `permiso de escritura` | `os.access(device, os.W_OK)` | `FAIL` (+ hint `sudo usermod -aG lp $USER`) |
| 4 | `identidad USB` | `(idVendor, idProduct) == ("0416", "5011")` and serial `83700000000` | `WARN` |
| 5 | `procesos con el nodo abierto` | scan of `/proc/<pid>/fd` readlinks against the device realpath finds no holder | `WARN` (usually `cupsd`) |
| 6 | `servicio cups` / `servicio cups-browsed` | `systemctl is-active` is **not** `active` | `WARN` (+ hint to stop both before the test) |

Notes on the implementation:

* **Identity resolution** walks `/sys/class/usbmisc/<node>` (falling back to `/sys/class/usb/<node>`), resolves the realpath and inspects up to five parent directories for `idVendor`, `idProduct` and `serial` — the attributes live on the USB parent, not on the `usbmisc` class node.
* **Holder detection** is a brute-force `/proc` scan (no `fuser`/`lsof` dependency); PIDs are returned sorted numerically.
* **`systemctl` is best-effort**: a 5-second timeout and `(OSError, SubprocessError)` guard return the literal `desconocido` instead of crashing on a host without systemd.
* **Permission hint** names the group `lp` — the same group that `scripts/udev/99-lr-pos80.rules` assigns when it creates the stable `/dev/lr-pos80` symlink.

### 4.5 ESC/POS payload builders

| Builder | Bytes | Purpose |
|---|---|---|
| `enc(text)` | `text.encode("cp437", errors="replace")` | CP437 is selected with `ESC t 0`, so accents (`áéíóúñÑ¿¡`) print correctly and never raise |
| `text_payload(cut_type)` | `ESC @` init → `ESC t 0` CP437 → centred double-size `LA RECAIDA BAR` → bold `PRUEBA FASE 1 - TEXTO` → left-aligned timestamp → 5 test lines → `ESC d 4` feed → cut | Verifies text, code page, styles, alignment and the cutter in one job |
| `raster_payload(384, 72)` | `GS v 0 0 m xL xH yL yH` header + 1-bit bitmap | Border box, filled square **top-left** (mirrored output proves horizontal flip), diagonal, and tick marks every 48 dots (≈ 6 mm at 203 dpi) to measure scaling and resolution |
| `drawer_payload()` | `ESC p 0 25 250` | Pulse on RJ11 pin 2 — opens the cash drawer |
| `cut(cut_type)` | `GS V 65 0` (full, with feed) or `GS V 66 0` (partial, with feed) | Selected with `--cut` |
| `feed(lines)` | `ESC d n`, clamped to `0..255` | Paper advance before the cut |

### 4.6 CLI reference

```
python3 scripts/pos80_fase1.py --check                 # prerequisites only, no bytes emitted
python3 scripts/pos80_fase1.py --dry-run               # sizes + optional hexdump, prints nothing
python3 scripts/pos80_fase1.py --repeat 3              # text + raster + drawer, three rounds
python3 scripts/pos80_fase1.py --device /dev/lr-pos80  # explicit node
```

| Flag | Default | Effect |
|---|---|---|
| `--device` | first existing of `/dev/lr-pos80`, `/dev/usb/lp0`; else `/dev/usb/lp0` | Device node. The symlink from `scripts/udev/99-lr-pos80.rules` is preferred because `/dev/usb/lpN` renumbers on reconnect |
| `--check` | off | Stop after the prerequisite table; exit `0` or `2` |
| `--dry-run` | off | Build every payload, print byte counts, write nothing; exit `0` **even if checks failed** |
| `--repeat N` | `1` | Rounds of the full job set (clamped to `>= 1`) |
| `--cut` | `full` | `full` or `partial` |
| `--no-drawer` | off | Drop the drawer job |
| `--delay` | `0.7` s | Pause between jobs |
| `--print-bytes` | off | Hexdump the first 48 bytes of each job |

### 4.7 Process flow

```mermaid
flowchart TD
    START["main(argv)"] --> PICK["pick_device(--device)"]
    PICK --> CHECKS["run_checks(device), print each Check.render()"]
    CHECKS --> Q1{"--check?"}
    Q1 -->|"yes"| R1["exit 0 if no FAIL else 2"]
    Q1 -->|"no"| JOBS["build jobs: texto, raster, gaveta (unless --no-drawer)"]
    JOBS --> Q2{"--dry-run?"}
    Q2 -->|"yes"| R2["print sizes (+hexdump), exit 0"]
    Q2 -->|"no"| Q3{"any FAIL?"}
    Q3 -->|"yes"| R3["print 'Se detiene', exit 2"]
    Q3 -->|"no"| LOOP["for round in 1..repeat: for each job: send(device, payload)"]
    LOOP --> Q4{"OSError while writing?"}
    Q4 -->|"yes"| R4["print FAIL, exit 3"]
    Q4 -->|"no"| TIMING["print bytes and elapsed ms, sleep --delay"]
    TIMING --> LOOP
    LOOP -->|"rounds done"| R0["print total time, exit 0"]
```

### 4.8 Interpreting the printed ticket

| Observation | Conclusion |
|---|---|
| Accented line reads `aeiou -> áéíóú ñ Ñ ¿? ¡!` | CP437 code page accepted (route A byte mapping is valid) |
| `LA RECAIDA BAR` printed double width **and** double height, centred | `GS !` and `ESC a 1` supported |
| Clean full cut with a few blank millimetres of feed | Cutter and `GS V 65 0` supported |
| Filled square on the **top-right** instead of top-left | Bitmap is horizontally mirrored — flip bit order in the translator |
| Ticks not ~6 mm apart | Resolution mismatch — the printer is not 203 dpi or the raster width is wrong |
| Nothing printed but all checks ` OK ` | Node writable but printer not listening (paper cover, offline, wrong interface) — see `WARN` rows for CUPS contention |

### 4.9 Relationship to the rest of the printing stack

* **`scripts/udev/99-lr-pos80.rules`** creates the stable `/dev/lr-pos80` symlink (`KERNEL=="lp[0-9]*"`, `SUBSYSTEM=="usbmisc"`, `ATTRS{idVendor}=="0416"`, `ATTRS{idProduct}=="5011"`, `ATTRS{serial}=="83700000000"`, `GROUP="lp"`, `MODE="0660"`). The probe's `EXPECTED_ID` / `EXPECTED_SERIAL` constants are the same contract, expressed in Python — change the printer and both must change.
* **`scripts/epos_usb_bridge.py`** is the production consumer of the same device node (systemd unit `scripts/systemd/lr-epos-bridge.service`). The probe is expected to be run **before** the bridge is enabled, and the `WARN` about an active `cups`/`cups-browsed` matters because CUPS polling the port steals partial jobs.
* **`scripts/virtual_printers.py`** provides the emulated printers on `:9100`–`:9103` used when no physical hardware is present; the probe is only meaningful with a real printer attached. Both are documented in [POS hardware printing bridge](../../Kitchen_fulfillment_and_peripheral_printing/pos_hardware_printing_bridge.md).

---

## 5. `scripts/ui_check.sh` — CSS design-token guard

### 5.1 Role

A static, repository-wide check that the **shared POS UI layer** still obeys its token contract. It never launches a browser and never touches Odoo: it `grep`s the CSS source tree and fails the run if a screen stylesheet hardcodes a colour or re-declares a screen-scoped variable outside the token file.

```mermaid
flowchart TD
    A["ui_check.sh starts, cd to repo root"] --> B["Gate 1: literal hex colours"]
    B --> C{"hash + 3..8 hex digits found in a screen sheet?"}
    C -->|"yes"| F1["print FALLA + matching lines, fail=1"]
    C -->|"no"| D["Gate 2: screen-scoped variables"]
    D --> E{"--lr-admin/inv/emp/split/tools/catalog/floor- declared outside tokens.css?"}
    E -->|"yes"| F2["print FALLA + matching lines, fail=1"]
    E -->|"no"| G["Gate 3: !important budget (informational)"]
    G --> H{"fail == 0?"}
    F1 --> H
    F2 --> H
    H -->|"yes"| OK["Resultado: OK, exit 0"]
    H -->|"no"| KO["Resultado: FALLA, exit 1"]
```

### 5.2 The three gates

| Gate | Scope | Rule | Blocking |
|---|---|---|---|
| **1 — literal colours** | the 8 sheets in the `screens` array | No `#` + 3–8 hex digits unless preceded by `-` and unless the line contains `url(` | **Yes** |
| **2 — screen-scoped variables** | `extra-addons/*/static/src/css/*.css` | `^\s*--lr-(admin|inv|emp|split|tools|catalog|floor)-` must appear **only** in `tokens.css` | **Yes** |
| **3 — `!important` budget** | `extra-addons/la_recaida_*/static/src/css/*.css` | Total counted and reported per file; stated objective is **150 or fewer** | No — informative |

The eight sheets covered by gate 1 (skipped silently if a path does not exist):

| Addon | Stylesheet | Documented in |
|---|---|---|
| `la_recaida_pos_admin` | `admin_screen.css`, `inventory_screen.css` | [POS admin frontend screens](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_frontend_screens.md) |
| `la_recaida_employees` | `employee_screen.css` | [Employee POS frontend](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon/employee_pos_frontend.md) |
| `la_recaida_pos_ops` | `split_screen.css`, `table_status.css` | [POS ops addon](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon.md) |
| `la_recaida_branding` | `branding.css`, `pos_shell.css`, `components.css` | [Branding addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md) |

### 5.3 Implementation details worth knowing

* **Root resolution** — `root="$(cd "$(dirname "$0")/.." && pwd)"` then `cd "$root"`, so the script can be invoked from anywhere and its `grep` paths are repo-relative.
* **`set -euo pipefail`** makes the script fail fast; the `!important` counter therefore guards its `grep -c` calls with `|| true` (a `grep -c` returning `0` matches still exits non-zero) and gate 1/2 wrap their `grep` in `if matches=$(...)`, which is exempt from `errexit`.
* **Gate 1 pattern** — `grep -nE '(^|[^-])(#[0-9a-fA-F]{3,8})\b' "$file" | grep -v 'url('`. The `(^|[^-])` prefix avoids matching a `#` that follows a hyphen, and `url(` lines are excluded so that inlined `data:`/SVG references are not flagged.
* **Gate 2 pattern** — `grep -rnE '^\s*--lr-(admin|inv|emp|split|tools|catalog|floor)-' extra-addons/*/static/src/css/*.css | grep -v 'tokens.css'`. Any new screen that needs a token must add it to `tokens.css` (bundled in `point_of_sale._assets_pos` **and** `point_of_sale.customer_display_assets` by `extra-addons/la_recaida_branding/__manifest__.py`) rather than declare a local one.
* **Silent skip** — a stylesheet moved or renamed drops out of gate 1 without any message. If a screen sheet is ever relocated, update the `screens` array in the same commit.
* **Not wired into CI** — there is no `.github/workflows` in this repository and `qa/package.json` does not call it; the script is an explicit developer/operator command, like the rest of `scripts/`.

Run it as:

```
./scripts/ui_check.sh          # exits 1 on any blocking gate
```

### 5.4 Failure modes

| Message | Meaning | Fix |
|---|---|---|
| `FALLA <file>` + line list (hex) | A screen sheet hardcodes a colour | Replace with the matching `--lr-*` token from `tokens.css` |
| `FALLA: variables locales reintroducidas` | A `--lr-admin-*` / `--lr-inv-*` / … variable is declared outside `tokens.css` | Move the declaration into `tokens.css` |
| `Total en el POS: N (objetivo: 150 o menos)` | Budget exceeded | Advisory only — refactor specificity instead of adding `!important` |
| A known screen sheet is not listed | File missing/renamed → gate 1 skipped it | Update the `screens` array |

---

## 6. Operating doctrine

```mermaid
flowchart TD
    A{"What do you need to know?"} -->|"SQL access from an agent"| M["python3 scripts/mcp_dsn.py → DSN env for .omp/dbhub.toml"]
    A -->|"is the physical printer usable?"| P["python3 scripts/pos80_fase1.py --check, then a full run"]
    A -->|"did the UI tokens survive a change?"| U["./scripts/ui_check.sh"]
    M --> SAFE1["never mutate: DBHub execute_sql readonly, max_rows 200"]
    P --> SAFE2["device-level only: no Odoo, no DB, no CUPS"]
    U --> SAFE3["reads CSS only: no assets rebuild, no server"]
```

Rules that the three scripts share, and that a reviewer should enforce on any new host diagnostic:

1. **Host-only.** These scripts must not require `docker compose exec`, `odoo shell` or a live Odoo process. Anything that needs the ORM belongs in the sibling modules ([POS session recovery](odoo_operations_and_data_scripts_pos_session_recovery.md), [catalog data maintenance](odoo_operations_and_data_scripts_catalog_data_maintenance.md), [La Recaída bootstrap](odoo_operations_and_data_scripts_la_recaida_bootstrap.md)).
2. **No credentials on stdout other than the single-line, URL-encoded DSN** — and never a separate user/password echo.
3. **Distinguish *blocked* from *warned*.** `pos80_fase1.py` models this explicitly with `Check.failed`; a `WARN` must never silently become a hard failure, and a `FAIL` must never be ignored.
4. **Exit codes are the API.** `0` success, `1`/`2` "prerequisites or guards failed, nothing was done", `3` "the write itself failed". Callers must branch on `$?`, not on the wording of the output.
5. **Python style** follows `ruff.toml` (`target-version = "py312"`, `line-length = 120`, `select = ["E4","E7","E9","F","B"]`) — the scripts are in scope of the lint, unlike the vendored addons excluded there. See [repository tooling and config](../repository_tooling_and_config.md).

---

## 7. Cross-module references

| Topic | Page |
|---|---|
| Full operational script catalogue, execution doctrine | [Odoo operations and data scripts](../odoo_operations_and_data_scripts.md) |
| `odoo shell` scripts: session close, capability backfill, auditlog rules | [POS session recovery](odoo_operations_and_data_scripts_pos_session_recovery.md) |
| Tip product repair, product costs, catalog bootstrap | [Catalog data maintenance](odoo_operations_and_data_scripts_catalog_data_maintenance.md) |
| `la_recaida_setup*.py` and inventory pilot | [La Recaída bootstrap](odoo_operations_and_data_scripts_la_recaida_bootstrap.md) |
| Compose topology, `.env` bootstrap, generated `odoo.conf`, DB service name `db` | [Container deployment and bootstrap](../container_deployment_and_bootstrap.md) |
| `ruff.toml`, `ty.toml`, `.omp/config.yml`, `.omp/dbhub.toml` | [Repository tooling and config](../repository_tooling_and_config.md) |
| ESC/POS bridge, systemd unit, virtual printers | [POS hardware printing bridge](../../Kitchen_fulfillment_and_peripheral_printing/pos_hardware_printing_bridge.md) |
| `tokens.css`, `components.css`, screen shells | [Branding addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md) |
