# Runtime Deployment Configuration

This module owns **everything required to take the La Recaída Bar Odoo 20 + Point of Sale stack from a bare clone to a running, TLS-protected, backed-up, observable deployment**: the Docker Compose topology, the Odoo entrypoint and configuration files, the nginx TLS reverse proxy, the idempotent bootstrap script (`setup.sh`), the backup job (`scripts/backup_odoo.sh`), the reference Odoo source mirror (`scripts/fetch-odoo-src.sh`), the systemd unit for the host-side ePOS→ESC/POS bridge, and the static-analysis / agent-tooling configuration (`ruff.toml`, `ty.toml`, `.omp/*`).

It is the *deployment substrate* of the parent module — see [Runtime Deployment and Operational Resilience](../runtime_deployment_and_operational_resilience.md) for the operational-resilience overview. Application-level operational tooling (POS fixes, print emulators, ERP scripts) lives in [Operational Scripts](operational_scripts.md), and the OCA backup add-on lives in [Auto Backup Add-On](auto_backup_addon.md).

---

## 1. Purpose and Scope

| Concern | Artifact | Runtime effect |
|---|---|---|
| Container topology, ports, volumes, healthchecks | `docker-compose.yml` | 5 services: `db`, `odoo`, `odoo-dev`, `proxy`, `virtual-printers` |
| Bootstrap, secrets, generated config, TLS certs | `setup.sh` | creates `.env`, `config/odoo.conf`, `config/nginx/certs/*` |
| Secret injection & process hand-off | `config/odoo-entrypoint.sh` | merges `admin_passwd` into a private copy of `odoo.conf` |
| Odoo runtime options | `config/odoo.conf` (generated) | `addons_path`, `db_host`, `proxy_mode`, `dbfilter`, `list_db` |
| HTTPS termination + WebSocket pass-through | `config/nginx/nginx.conf` | `:8443` → `http://odoo:8069` |
| Backup & retention | `scripts/backup_odoo.sh` | `pg_dump -Fc` + filestore tarball + `ir.config_parameter` marker |
| Read-only Odoo 20 reference source | `scripts/fetch-odoo-src.sh` | shallow + sparse clone into `reference/odoo-20.0` |
| Host service for the USB cash printer | `scripts/systemd/lr-epos-bridge.service` (+ `scripts/udev/99-lr-pos80.rules`) | systemd unit `lr-epos-bridge` on `127.0.0.1:9200` |
| Lint / type-check policy | `ruff.toml`, `ty.toml` | excludes third-party addons, ignores Odoo import resolution |
| UI layer gate | `scripts/ui_check.sh` | fails on literal colors and re-declared CSS variables |
| Agent/tooling sandbox | `.omp/config.yml`, `.omp/dbhub.toml` | only 3 MCP servers; DB access strictly read-only |

---

## 2. Component Map

```mermaid
flowchart TD
    compose["docker-compose.yml"]
    setup["setup.sh"]
    conf["config/odoo.conf (generado)"]
    env[".env (generado, ignorado por git)"]
    entry["config/odoo-entrypoint.sh"]
    nginx["config/nginx/nginx.conf"]
    certs["config/nginx/certs (autofirmado)"]
    backup["scripts/backup_odoo.sh"]
    fetch["scripts/fetch-odoo-src.sh"]
    unit["scripts/systemd/lr-epos-bridge.service"]
    udev["scripts/udev/99-lr-pos80.rules"]
    ruff["ruff.toml"]
    ty["ty.toml"]
    ui["scripts/ui_check.sh"]
    ompc[".omp/config.yml"]
    ompdb[".omp/dbhub.toml"]

    setup --> env
    setup --> conf
    setup --> certs
    env --> compose
    env --> backup
    conf --> compose
    entry --> compose
    nginx --> compose
    certs --> nginx
    udev --> unit
    unit -->|"ejecuta"| bridge["scripts/epos_usb_bridge.py"]
    ompdb -->|"DSN via ${DSN}"| mcpdsn["scripts/mcp_dsn.py"]
    mcpdsn --> env
```

---

## 3. Deployment Topology

`docker-compose.yml` defines project `uastasi-odoo20-pos`, network `uastasi-odoo20-net`, and three named volumes.

```mermaid
flowchart LR
    subgraph host["Host LaRecaidaBar (LAN 192.168.1.3)"]
        tablets["Tablets y laptops del salon"]
        cashbox["Navegador de caja"]
        sysd["systemd lr-epos-bridge :9200"]
        usb["Impresora USB POS80 /dev/lr-pos80"]
        subgraph net["docker network uastasi-odoo20-net"]
            proxy["proxy nginx:alpine 0.0.0.0:8443"]
            odoo["odoo :8069 (publicado solo 127.0.0.1)"]
            odooDev["odoo-dev :8069 -> host 127.0.0.1:8070 (profile dev)"]
            db["db postgres:16 :5432 (no publicado)"]
            vp["virtual-printers :9100-9103"]
        end
    end

    tablets -->|"https :8443"| proxy
    proxy -->|"http://odoo:8069"| odoo
    odoo -->|"psycopg"| db
    odooDev -->|"psycopg"| db
    cashbox -->|"ePOS HTTP 127.0.0.1:9200"| sysd
    sysd --> usb
    odoo -->|"ESC/POS TCP y ePOS HTTP"| vp
```

### 3.1 Services

| Service | Image | Published | Depends on | Healthcheck |
|---|---|---|---|---|
| `db` | `postgres:16` (`uastasi-odoo20-db`) | none (internal only) | — | `pg_isready -U ${POSTGRES_USER} -d postgres`, 5 s interval, 20 retries |
| `odoo` | `odoo:20.0` (`uastasi-odoo20`) | `127.0.0.1:8069` | `db` **service_healthy** | `urllib.request.urlopen('http://127.0.0.1:8069/web/login')`, 15 s interval, 10 retries, 90 s start period |
| `odoo-dev` | `odoo:20.0` (`uastasi-odoo20-dev`) | `127.0.0.1:8070` | `db` **service_healthy** | none |
| `proxy` | `nginx:alpine` (`uastasi-odoo20-proxy`) | `0.0.0.0:8443` | `odoo` **service_healthy** | none (covered by the `odoo` probe) |
| `virtual-printers` | `odoo:20.0` reused as a Python runtime (`uastasi-odoo20-virtual-printers`) | `0.0.0.0:9100-9103` | — | `http://127.0.0.1:9100/health`, 15 s interval, 4 retries |

Restart policy is `restart: unless-stopped` for `db`, `odoo`, `proxy` and `virtual-printers`. `odoo-dev` deliberately has no restart policy (it is a foreground debugging instance).

### 3.2 Volumes and mounts

| Volume | Name | Mounted at | Notes |
|---|---|---|---|
| DB data | `odoo-db-data` | `db:/var/lib/postgresql/data` | the only copy of production data |
| Odoo data | `odoo-web-data` | `odoo:/var/lib/odoo` **and** `odoo-dev:/var/lib/odoo` | holds the filestore; **shared** between prod and the dev profile |
| Virtual printer history | `virtual-printer-data` (`uastasi-virtual-printer-data`) | `virtual-printers:/data` | last 50 tickets per printer |

Bind mounts:

- `./config/odoo.conf:/etc/odoo/odoo.conf:ro` (generated by `setup.sh`, gitignored)
- `./config/odoo-entrypoint.sh:/odoo-entrypoint.sh:ro`
- `./extra-addons:/mnt/extra-addons` (read-write: Odoo writes `__pycache__`)
- `./config/nginx/nginx.conf:/etc/nginx/conf.d/default.conf:ro`
- `./config/nginx/certs:/etc/nginx/certs:ro`
- `./scripts/virtual_printers.py:/scripts/virtual_printers.py:ro`

> **Operational trap:** `./config/odoo.conf` is a file bind-mount. If `setup.sh` has never run, Docker creates a *directory* at that path and Odoo fails to start. Always run `setup.sh` before `docker compose up -d`.

### 3.3 Environment contract

`docker-compose.yml` uses `${VAR:?message}` interpolation for the secrets, so Compose refuses to start with an explicit message when a variable is missing:

| Variable | Required by | Purpose |
|---|---|---|
| `POSTGRES_USER` | `db`, `odoo`, `odoo-dev` | DB role |
| `POSTGRES_PASSWORD` | `db`, `odoo`, `odoo-dev` | DB password (never written to `odoo.conf`) |
| `ODOO_MASTER_PASSWORD` | `odoo`, `odoo-dev` via `ADMIN_PASSWD` | `admin_passwd` for `/web/database/manager` |
| `ODOO_LIST_DB` | `setup.sh` only | `list_db` flag in the generated `odoo.conf` (default `False`) |

`.env.example` documents this contract; `.env` is gitignored and generated with random secrets.

---

## 4. Bootstrap Flow (`setup.sh`)

`setup.sh` is the single entry point for a fresh machine and is **idempotent**: it never overwrites an existing `.env`, and only regenerates derived artifacts.

```mermaid
flowchart TD
    A["setup.sh"] --> B{".env existe?"}
    B -- "no" --> C["cp .env.example .env"]
    C --> D["generate_secret: openssl rand -hex 24 (fallback /dev/urandom + od)"]
    D --> E["reescribe POSTGRES_PASSWORD y ODOO_MASTER_PASSWORD con python3 re.sub, chmod 600"]
    B -- "si" --> F["set -a; source .env; set +a"]
    E --> F
    F --> G["valida POSTGRES_USER, POSTGRES_PASSWORD, ODOO_MASTER_PASSWORD"]
    G --> H["escribe config/odoo.conf (chmod 644)"]
    H --> I{"certs existen?"}
    I -- "no" --> J["openssl req -x509 -newkey rsa:2048 -days 825, CN=LaRecaidaBar"]
    I -- "si" --> K["fin: docker compose up -d"]
    J --> K
```

Generated `config/odoo.conf` (`[options]`):

| Key | Value | Why |
|---|---|---|
| `addons_path` | `/mnt/extra-addons,/usr/lib/python3/dist-packages/odoo/addons` | own addons + modules shipped in the image |
| `db_host` / `db_port` / `db_user` | `db` / `5432` / `${POSTGRES_USER}` | service name resolution inside `uastasi-odoo20-net` |
| `http_interface` / `http_port` | `0.0.0.0` / `8069` | container port published only on loopback |
| `proxy_mode` | `True` | Odoo trusts `X-Forwarded-*` from nginx and emits `https://…:8443` links |
| `dbfilter` | `^odoo_pos$` | production exposes exactly one database |
| `list_db` | `${ODOO_LIST_DB:-False}` | database manager off by default in production |
| *(absent)* | `admin_passwd`, password | injected at runtime (see §5) |

Self-signed certificate: `config/nginx/certs/larecaida.crt` / `.key`, RSA 2048, 825 days, subject `CN=LaRecaidaBar`, SAN `DNS:LaRecaidaBar, DNS:localhost, IP:127.0.0.1`, key `chmod 600`, cert `chmod 644`.

> **Verification note:** `setup.sh` only writes those three SAN entries. Tablets that reach the server by its LAN IP (`192.168.1.3`) will therefore show a name-mismatch warning and require a manual accept — `README.md` claims the SAN includes `192.168.1.3`, which the script does not do. Add the IP to the `-addext subjectAltName` list (or replace the certs with Let's Encrypt ones) if the warning must disappear.

---

## 5. Odoo Runtime Configuration and Secret Injection

`admin_passwd` is an Odoo **FileOnlyOption**: it cannot be supplied on the command line. The custom entrypoint therefore materialises a private copy of the configuration containing the secret, then delegates to the stock image entrypoint.

```mermaid
sequenceDiagram
    participant DC as docker compose
    participant EP as /odoo-entrypoint.sh
    participant TMP as /tmp/odoo.conf
    participant IMG as /entrypoint.sh (imagen odoo:20.0)
    participant OD as proceso odoo
    DC->>EP: exec con ADMIN_PASSWD y command odoo
    EP->>EP: umask 077
    EP->>TMP: cp /etc/odoo/odoo.conf y append admin_passwd
    EP->>EP: chmod 600 y export ODOO_RC=/tmp/odoo.conf
    EP->>IMG: exec /entrypoint.sh odoo
    IMG->>OD: arranque con ODOO_RC
    OD->>OD: espera a db healthy, aplica dbfilter ^odoo_pos$
```

Properties of this design:

- `config/odoo.conf` stays **secret-free**, so it can be regenerated and (in principle) versioned; the secret never appears in a tracked file.
- `umask 077` + `chmod 600` means the copy is readable only by the container user.
- `exec /entrypoint.sh "$@"` preserves the image's own DB-wait logic; the Compose `command: ["odoo"]` is required because replacing the image entrypoint otherwise drops the default `odoo` CMD and the container would exit immediately.

---

## 6. TLS Reverse Proxy (`config/nginx/nginx.conf`)

A single `server` block terminates TLS on `:8443` and forwards everything to `http://odoo:8069`.

```mermaid
sequenceDiagram
    participant B as Navegador POS / tablet
    participant N as nginx proxy :8443
    participant O as odoo:8069
    B->>N: TLS 1.2 o 1.3, /web, /pos, /websocket, /bus
    N->>O: HTTP/1.1 con Host, X-Real-IP, X-Forwarded-For, X-Forwarded-Proto https
    N->>O: Upgrade y Connection upgrade (WebSocket)
    O-->>N: respuesta (proxy_buffering off, read y send timeout 720s)
    N-->>B: respuesta sobre TLS
```

Configuration highlights:

| Directive | Value | Reason |
|---|---|---|
| `listen` / `server_name` | `8443 ssl` / `_` | single-tenant LAN deployment |
| `ssl_certificate[_key]` | `/etc/nginx/certs/larecaida.crt` / `.key` | mounted from `config/nginx/certs` |
| `ssl_protocols` | `TLSv1.2 TLSv1.3` | TLS 1.0/1.1 rejected |
| `ssl_session_cache` / `ssl_session_timeout` | `shared:SSL:10m` / `10m` | avoids per-request handshakes on busy terminals |
| `client_max_body_size` | `50m` | large POS asset bundles and receipt rasters |
| `proxy_set_header Upgrade` / `Connection "upgrade"` | — | required by the POS realtime bus (`/websocket`, `/bus`) |
| `proxy_read_timeout` / `proxy_send_timeout` | `720s` | long-lived WebSocket connections |
| `proxy_buffering off` | — | streaming responses for the realtime channel |

Together with `proxy_mode = True` in `odoo.conf`, links generated by Odoo are emitted with the `https://…:8443` origin.

---

## 7. Development Instance (`odoo-dev`)

Enabled only through the `dev` Compose profile so that it is invisible to normal operation:

```bash
docker compose --profile dev up -d odoo-dev
docker compose --profile dev logs -f odoo-dev
```

```mermaid
flowchart LR
    dev["odoo-dev contenedor uastasi-odoo20-dev"] -->|"127.0.0.1:8070 -> :8069"| dev
    dev -->|"-d odoo_pos_staging --db-filter=^odoo_pos_staging$ --dev=all --workers=0 --max-cron-threads=0"| db["db postgres:16"]
    dev -->|"volumen compartido odoo-web-data"| fs["/var/lib/odoo filestore"]
```

Why it is safe to run next to production:

- `--db-filter=^odoo_pos_staging$` overrides the global `dbfilter = ^odoo_pos$` from `odoo.conf`, so the dev instance never touches `odoo_pos`.
- `--workers=0` and `--max-cron-threads=0` keep it single-process and **disable crons**, so a debug run cannot fire production scheduled actions.
- It binds to `127.0.0.1:8070` only.

> **Resilience caveat:** `odoo-dev` mounts the same `odoo-web-data` volume as production. With `--dev=all` (auto asset reload, template/keyword reload) it can regenerate attachments that production also reads. Keep dev sessions short and do not use it while a POS session is open.

---

## 8. Virtual Printers Emulator Service

`virtual-printers` reuses the `odoo:20.0` image purely as a Python runtime (`entrypoint: ["python3", "/scripts/virtual_printers.py"]`, `user: "0:0"`, `PYTHONDONTWRITEBYTECODE=1`, `TICKET_DIR=/data`) and publishes four ports:

| Port | Emulated device | Protocol |
|---|---|---|
| 9100 | web panel with the latest tickets + `/health` | HTTP |
| 9101 | Barra | ESC/POS raw over TCP |
| 9102 | Cocina | ESC/POS raw over TCP |
| 9103 | Caja | Epson ePOS HTTP |

The implementation, ticket decoding and test suite are documented in [Operational Scripts](operational_scripts.md). For the deployment view, the important facts are: it holds no state outside `uastasi-virtual-printer-data`, its `/health` endpoint drives the container healthcheck, and the host-side cash-printer bridge deliberately uses **port 9200** so it never collides with the emulator range 9100–9103.

---

## 9. Backup Operation (`scripts/backup_odoo.sh`)

```mermaid
flowchart TD
    S["scripts/backup_odoo.sh"] --> E["source .env"]
    E --> D["docker exec db pg_dump -U POSTGRES_USER -Fc -d odoo_pos > BACKUP_DIR/odoo_pos_STAMP.dump"]
    D --> F{"existe /var/lib/odoo/.local/share/Odoo/filestore/odoo_pos?"}
    F -- "si" --> T["tar czf - odoo_pos > BACKUP_DIR/odoo_pos_STAMP_filestore.tar.gz"]
    F -- "no" --> W["AVISO por stdout"]
    T --> P["odoo shell --no-http: ir.config_parameter la_recaida.backup.last = STAMP"]
    W --> P
    P --> R["find BACKUP_DIR -mtime +KEEP_DAYS -delete"]
```

| Variable | Default | Notes |
|---|---|---|
| `ODOO_DB` | `odoo_pos` | database name |
| `ODOO_CONTAINER` | `uastasi-odoo20` | container used for filestore + `odoo shell` |
| `DB_CONTAINER` | `uastasi-odoo20-db` | container running `pg_dump` |
| `BACKUP_DIR` | `/home/recaida/backups` | created with `mkdir -p` |
| `FILESTORE_BASE` | `/var/lib/odoo/.local/share/Odoo/filestore` | inside the Odoo container |
| `KEEP_DAYS` | `14` | retention window applied to both artifacts |

Operational properties:

- `set -euo pipefail` → any failure (missing `.env`, DB down, `pg_dump` error) aborts the run, so a partial backup never gets stamped as complete.
- Format is `pg_dump -Fc` (custom format), restorable with `pg_restore` into a *new* database without touching production.
- The filestore is captured inside the Odoo container, matching the paths the application actually writes to.
- The completion marker is stored in Odoo itself (`ir.config_parameter` key `la_recaida.backup.last`, ISO stamp `YYYYMMDD_HHMMSS`), which makes the last successful backup queryable through the ORM or the read-only MCP.
- Retention deletes `${DB}_*.dump` and `${DB}_*_filestore.tar.gz` older than `KEEP_DAYS`; there is no offsite copy — copies to external media remain a manual step.
- The script is idempotent-safe (timestamped filenames) and safe to schedule from `cron` on the host.

Restore outline (manual, destructive — requires explicit approval per `AGENTS.md`):

```bash
docker compose stop odoo
docker exec -i uastasi-odoo20-db createdb -U odoo odoo_pos_restore
docker exec -i uastasi-odoo20-db pg_restore -U odoo -d odoo_pos_restore < odoo_pos_YYYYMMDD_HHMMSS.dump
# restore filestore into /var/lib/odoo/.local/share/Odoo/filestore/odoo_pos_restore (renamed to odoo_pos)
docker compose start odoo
```

The optional in-app backup manager (OCA `auto_backup`, not installed in the current image because `paramiko`/`pysftp` are missing) is documented in [Auto Backup Add-On](auto_backup_addon.md).

---

## 10. Reference Odoo Source Mirror (`scripts/fetch-odoo-src.sh`)

Creates `reference/odoo-20.0` as a **read-only** shallow + sparse clone of `odoo/odoo` branch `20.0`, limited to the POS and its direct dependencies (`addons/point_of_sale`, `addons/pos_restaurant`, `addons/pos_hr`, `addons/pos_self_order`, `addons/account`, `addons/product`, `addons/hr`). It is the authoritative source for Odoo 20 model/field/API questions (see `AGENTS.md` invariant 7).

```mermaid
flowchart TD
    A["fetch-odoo-src.sh DEST=reference/odoo-20.0"] --> B{"git disponible?"}
    B -- "no" --> X2["exit 2"]
    B -- "si" --> C{".git existe en DEST?"}
    C -- "no, DEST no vacio" --> X3a["exit 3: no se borra nada"]
    C -- "no, DEST vacio o inexistente" --> CL["git clone --depth 1 --filter=blob:none --sparse --branch 20.0"]
    C -- "si" --> R{"remoto contiene odoo/odoo?"}
    R -- "no" --> X3b["exit 3"]
    R -- "si" --> S{"cambios locales?"}
    S -- "si, FORCE distinto de 1" --> X3c["exit 3"]
    S -- "si, FORCE=1" --> F1["fetch --depth 1 y reset --hard FETCH_HEAD"]
    S -- "no" --> F1
    CL --> SP["sparse-checkout set addons..."]
    F1 --> SP
    SP --> GI["agrega reference/ a .gitignore (idempotente)"]
    GI --> OK["exit 0: imprime commit de referencia y rutas utiles"]
```

Exit-code contract (relied upon by operators and agents):

| Code | Meaning |
|---|---|
| 0 | success (clone created or updated) |
| 2 | `git` missing from `PATH` |
| 3 | unsafe existing state (non-empty non-git destination, foreign remote, local changes without `FORCE=1`) |
| 4 | git/network failure (`clone`, `fetch`, `reset`, `sparse-checkout`) |

---

## 11. Host Service: Cash Printer Bridge (`lr-epos-bridge.service`)

The browser-side POS prints receipts over ePOS HTTP/SOAP, but the physical cash printer is a USB POS80 device that only exists on the host. The bridge script translates ePOS → ESC/POS and is supervised by systemd **outside** Docker (so USB re-enumeration never kills a container).

```mermaid
flowchart LR
    pos["Navegador POS pos.printer caja printer_ip=127.0.0.1:9200 use_lna=Si"] -->|"POST /cgi-bin/epos/service.cgi"| bridge["lr-epos-bridge.service systemd"]
    bridge -->|"--device /dev/lr-pos80"| dev["symlink /dev/lr-pos80 -> /dev/usb/lp0 root:lp 0660"]
    dev --> printer["Impresora POS80 USB 0416:5011"]
    udev["udev 99-lr-pos80.rules"] -.-> dev
    bridge -->|"--dump-dir /var/lib/lr-epos-bridge"| state["StateDirectory lr-epos-bridge 0750"]
```

Key unit properties:

| Setting | Value | Resilience rationale |
|---|---|---|
| `After` | `network.target` | no dependency on the USB node — the service stays up if the printer is unplugged and answers a SOAP error per job, so **the POS never blocks a payment** |
| `User` / `Group` / `SupplementaryGroups` | `recaida` / `recaida` / `lp` | the device node is `root:lp 0660`; without the supplementary group writes fail with `EACCES` |
| `ExecStart` | `/usr/bin/python3 …/scripts/epos_usb_bridge.py --host 127.0.0.1 --port 9200 --device /dev/lr-pos80 --dump-dir /var/lib/lr-epos-bridge` | loopback-only listener, deterministic device path |
| `StateDirectory` / `StateDirectoryMode` | `lr-epos-bridge` / `0750` | last 20 jobs persisted for diagnosis |
| `Restart` / `RestartSec` | `on-failure` / `5` | automatic recovery from transient faults |
| `RestartPreventExitStatus` | `98` | exit code 98 means "port already in use": no restart loop, unit stays `failed` with a single journal explanation |
| `TimeoutStopSec` | `15` | no job may hang shutdown forever |
| `StartLimitIntervalSec` / `StartLimitBurst` | `60` / `3` | caps crash-loop frequency |
| Hardening | `NoNewPrivileges`, `PrivateTmp`, `ProtectSystem=strict`, `ProtectHome=read-only`, `ProtectKernel*`, `RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX`, `RestrictNamespaces`, `LockPersonality`, `MemoryDenyWriteExecute`, `SystemCallArchitectures=native`, `UMask=0027` | least-privilege service; device access is intentionally left intact |

Installation prerequisites (one-time, idempotent):

```bash
sudo install -m 0644 scripts/udev/99-lr-pos80.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules && sudo udevadm trigger --subsystem-match=usbmisc --action=add
sudo usermod -aG lp recaida
sudo install -m 0644 scripts/systemd/lr-epos-bridge.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now lr-epos-bridge
curl -s http://127.0.0.1:9200/health
```

The udev rule pins vendor/product/serial (`0416:5011`, serial `83700000000`) so `/dev/lr-pos80` is stable across reconnects; changing the physical printer requires editing the rule. Odoo-side `pos.printer` settings for the cash printer: `printer_ip=127.0.0.1:9200`, `use_lna=Si`, `paper_size=80`, `use_cashdrawer=Si`, `timeout=5000`. Bridge internals and its test suite are covered in [Operational Scripts](operational_scripts.md).

---

## 12. Code Quality and UI Gates

### 12.1 `ruff.toml`

| Setting | Value | Rationale |
|---|---|---|
| `target-version` / `line-length` | `py312` / `120` | matches the container Python |
| `exclude` | `extra-addons/auditlog`, `auto_backup`, `web_dark_mode`, `web_responsive` | third-party addons are never linted or edited |
| `lint.select` | `E4`, `E7`, `E9`, `F`, `B` | real errors only (imports, pyflakes, bugbear) — no style noise |
| `lint.ignore` | `B904`, `E741` | Odoo raises `UserError` without `from`; `l` is the conventional line variable in domains/lambdas |
| per-file ignores | `**/__init__.py` → `F401`; `**/__manifest__.py` → `B018` | Odoo re-export and manifest literal conventions |

### 12.2 `ty.toml`

`import-not-found = "ignore"` — Odoo lives inside the container, so `import odoo`, `import psycopg2`, etc. cannot resolve on the host and are not real errors.

### 12.3 `scripts/ui_check.sh`

A CI-friendly gate for the shared POS UI layer, run from the repo root:

| Check | Behaviour |
|---|---|
| Literal colors (`#rgb`/`#rrggbb`) in the eight screen stylesheets | **fails** (exit 1); `url(...)` lines are excluded |
| `--lr-(admin\|inv\|emp\|split\|tools\|catalog\|floor)-*` declared outside `tokens.css` | **fails** — design tokens may only live in the token file |
| `!important` count across `extra-addons/la_recaida_*/static/src/css/*.css` | **informational** (budget target ≤ 150), never blocks |

The eight watched files come from `la_recaida_pos_admin`, `la_recaida_employees`, `la_recaida_pos_ops` and `la_recaida_branding`; see [La Recaída POS Admin Add-On](../pos_administration_and_configuration/la_recaida_pos_admin_addon.md), [La Recaída Employees Add-On](../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md), [La Recaída POS Ops Add-On](../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md) and [La Recaída Branding Add-On](../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md). The broader QA suite (Playwright specs, `audit_findings.json`) is documented in [QA and Audit](../audit_compliance_and_quality_assurance/qa_and_audit.md).

---

## 13. Agent and Tooling Configuration (`.omp/*`)

| File | Content | Effect |
|---|---|---|
| `.omp/config.yml` | `mcp.allowedServers: [codegraph, odoo-db, playwright]`, `memory.backend: local` | only those three MCP servers load in this project; keeps agent context small and prevents accidental tool exposure |
| `.omp/dbhub.toml` | one source `odoo_pos` with `dsn = "${DSN}"`; tool `execute_sql` with `readonly = true`, `max_rows = 200` | DB access from agents is **strictly read-only** and row-capped |
| `.omp/mcp.json` (not versioned secrets) | `odoo-db` runs `bytebase/dbhub:2.1.0` on network `uastasi-odoo20-net` with `DSN: "!python3 scripts/mcp_dsn.py"` | the DSN is computed at connect time |

```mermaid
sequenceDiagram
    participant AG as Agente / cliente MCP
    participant MCP as mcp.json (server odoo-db)
    participant DSN as scripts/mcp_dsn.py
    participant ENV as .env
    participant DB as db:5432 en uastasi-odoo20-net
    AG->>MCP: tool execute_sql
    MCP->>DSN: ejecuta y lee stdout
    DSN->>ENV: lee POSTGRES_USER y POSTGRES_PASSWORD
    DSN-->>MCP: postgresql://user:pass@db:5432/odoo_pos (URL-encoded)
    MCP->>DB: SELECT de solo lectura, max 200 filas
    DB-->>AG: filas
```

Rules enforced by `AGENTS.md` that this configuration backs up:

- Secrets never appear in code, commits, logs or `.omp/*.json`; the DSN exists only as `${DSN}` resolved from `.env` at runtime.
- No `psql` writes: data mutations go through the Odoo ORM, `data/` files, or idempotent scripts guarded by `CONFIRM_DESTRUCTIVE=1`.
- No new MCP servers may be added to `allowedServers`.
- Third-party addons are never edited; extend via own modules.

---

## 14. Operational Runbook

### 14.1 Standard lifecycle

```bash
./setup.sh                                   # idempotente: .env, config/odoo.conf, certs
docker compose up -d                         # db + odoo + proxy + virtual-printers
docker compose ps                            # estado y healthchecks
docker compose logs -f odoo                  # logs
./scripts/backup_odoo.sh                     # respaldo BD + filestore + marca en Odoo
```

Diagnostic endpoints:

| Check | Command |
|---|---|
| Odoo liveness | `curl -fsS http://127.0.0.1:8069/web/login >/dev/null` |
| Proxy/TLS | `curl -kfsS https://127.0.0.1:8443/web/login >/dev/null` |
| Virtual printers | `curl -fsS http://127.0.0.1:9100/health` |
| USB bridge | `curl -fsS http://127.0.0.1:9200/health` |
| Last backup | read `ir.config_parameter` `la_recaida.backup.last` |

### 14.2 Failure modes and designed response

| Failure | Detected by | Designed behaviour |
|---|---|---|
| Missing `.env` / secret | Compose `${VAR:?}` interpolation | refuses to start with a Spanish, actionable message |
| `config/odoo.conf` absent | Odoo fails to start (path mounted as a directory) | run `setup.sh`; documented in §3.2 |
| DB not ready | `db` healthcheck (`pg_isready`) | `odoo`, `odoo-dev`, `proxy` wait on `service_healthy` |
| Odoo still booting | `odoo` healthcheck with 90 s `start_period` | `proxy` does not start until Odoo answers `/web/login` |
| Printer USB absent | bridge answers SOAP error per job | bridge stays `active`, POS shows retry dialog, **sale is never blocked** |
| Bridge port already taken | exit code 98 | `RestartPreventExitStatus=98` → single `failed` unit instead of a crash loop |
| Bridge crash | `Restart=on-failure`, `RestartSec=5`, `StartLimitBurst=3/60s` | automatic restart, then rate-limited |
| Unplugged/re-enumerated printer | udev rule by serial | `/dev/lr-pos80` reappears; `--device` path is stable |
| Backup failure mid-run | `set -euo pipefail` | script aborts before writing the `la_recaida.backup.last` marker, so staleness is visible |
| Disk growth from backups / tickets | `find -mtime +KEEP_DAYS -delete`; per-printer ring buffer of 50 tickets | bounded by default (`KEEP_DAYS=14`) |
| Reference source drift | `fetch-odoo-src.sh` refuses to touch a dirty or foreign clone | exit 3 with instructions; `FORCE=1` is the explicit override |

---

## 15. Relationships to Other Modules

| Module page | Relationship |
|---|---|
| [Runtime Deployment and Operational Resilience](../runtime_deployment_and_operational_resilience.md) | parent page; overall operational-resilience narrative |
| [Operational Scripts](operational_scripts.md) | the Python tools these services execute: `virtual_printers.py`, `epos_usb_bridge.py`, `mcp_dsn.py`, setup/fix scripts |
| [Auto Backup Add-On](auto_backup_addon.md) | optional OCA `auto_backup`; complements `scripts/backup_odoo.sh` (not installed: `paramiko`/`pysftp` missing from `odoo:20.0`) |
| [QA and Audit](../audit_compliance_and_quality_assurance/qa_and_audit.md) | Playwright suite and `audit_findings.json`; `scripts/ui_check.sh` is the static UI gate that runs before it |
| [La Recaída POS Admin Add-On](../pos_administration_and_configuration/la_recaida_pos_admin_addon.md) | owns the receipt-printer settings surface (`pos.printer` fields) the USB bridge must match |
| [La Recaída POS Config Add-On](../pos_administration_and_configuration/la_recaida_pos_config_addon.md) | config export/import JSON and the checklist that tracks printers |
| [Auditlog Add-On](../audit_compliance_and_quality_assurance/auditlog_addon.md) | audit rules rely on the DB being reachable through this deployment |
