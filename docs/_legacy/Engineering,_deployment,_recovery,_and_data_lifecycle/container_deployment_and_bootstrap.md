# Container Deployment and Bootstrap

The **container topology and bootstrap layer** of the UASTASI / La Recaída Bar Odoo 20 POS stack: the declarative Docker Compose runtime (PostgreSQL, Odoo production, Odoo staging, TLS reverse proxy, virtual-printer emulators), the first-run bootstrap script that materialises `.env`, `config/odoo.conf` and the TLS certificate, the custom Odoo entrypoint that injects the master password without writing it to a versioned file, the nginx TLS terminal, the DB + filestore backup job, and the read-only mirror of upstream Odoo 20 sources used as an implementation reference.

Everything on this page is **host-side orchestration**: no Odoo model, no addon and no POS business logic lives here. The addons themselves are documented in their own modules (see [§8](#8-cross-module-references)).

> Parent module: [Engineering, deployment, recovery, and data lifecycle](../Engineering,_deployment,_recovery,_and_data_lifecycle.md)
> Sibling modules: [Repository tooling and config](repository_tooling_and_config.md) · [Auto backup addon](auto_backup_addon.md) · [Odoo operations and data scripts](odoo_operations_and_data_scripts.md)

---

## 1. Purpose and Scope

Starting from a clean checkout, this module takes the repository to a **running, TLS-protected, backed-up POS environment** in three steps (`./setup.sh` → `docker compose up -d` → `./scripts/backup_odoo.sh`), and provides the recovery path when the database or filestore is lost.

| Concern | Artefact | File |
| --- | --- | --- |
| Service topology, volumes, healthchecks, networks | Compose stack (`uastasi-odoo20-pos`) | `docker-compose.yml` |
| First-run bootstrap: secrets, Odoo config, TLS certs | Bash bootstrap | `setup.sh` |
| Master-password injection (Odoo `FileOnlyOption`) | Container entrypoint | `config/odoo-entrypoint.sh` |
| Odoo runtime configuration (addons path, dbfilter, proxy mode) | Generated INI consumed by the container | `config/odoo.conf` (generated) |
| HTTPS termination + WebSocket pass-through | nginx reverse proxy | `config/nginx/nginx.conf` |
| Database + filestore backup with retention and completion marker | Bash backup job | `scripts/backup_odoo.sh` |
| Read-only Odoo 20 upstream reference (shallow + sparse clone) | Bash fetch script | `scripts/fetch-odoo-src.sh` |
| Secrets contract and defaults | Env template | `.env.example` → `.env` (generated, never committed) |

Deliberately **out of scope** of this page:

* Printing-side emulator internals (`scripts/virtual_printers.py`, `scripts/epos_usb_bridge.py`, `scripts/systemd/lr-epos-bridge.service`) → [POS hardware printing bridge](../Kitchen_fulfillment_and_peripheral_printing/pos_hardware_printing_bridge.md)
* The vendored OCA in-app backup addon → [Auto backup addon](auto_backup_addon.md)
* ORM-level repair/bootstrap scripts (`la_recaida_setup.py`, `close_pos_session.py`, …) → [Odoo operations and data scripts](odoo_operations_and_data_scripts.md)
* Linter/type-checker/agent configuration → [Repository tooling and config](repository_tooling_and_config.md)

---

## 2. Architecture Overview

```mermaid
flowchart TB
    subgraph host["Host (Linux workstation / bar server)"]
        SETUP["setup.sh<br/>bootstrap"]
        ENVFILE[".env (chmod 600)<br/>POSTGRES_USER, POSTGRES_PASSWORD,<br/>ODOO_MASTER_PASSWORD, ODOO_LIST_DB"]
        ODOOCONF["config/odoo.conf<br/>generated, no secrets"]
        CERTS["config/nginx/certs/<br/>larecaida.crt + .key"]
        BACKUP["scripts/backup_odoo.sh"]
        BKDIR[("BACKUP_DIR<br/>/home/recaida/backups")]
    end

    subgraph net["Docker network uastasi-odoo20-net"]
        PROXY["proxy — nginx:alpine<br/>0.0.0.0:8443 (TLS)"]
        ODOO["odoo — odoo:20.0<br/>127.0.0.1:8069<br/>DB odoo_pos"]
        DEV["odoo-dev — odoo:20.0<br/>profile: dev · 127.0.0.1:8070<br/>DB odoo_pos_staging"]
        DB["db — postgres:16<br/>pg_isready healthcheck"]
        VP["virtual-printers<br/>:9100 / :9101 / :9102 / :9103"]
    end

    VOLDB[("odoo-db-data")]
    VOLWEB[("odoo-web-data<br/>filestore")]
    VOLVP[("uastasi-virtual-printer-data")]

    SETUP -->|"creates once"| ENVFILE
    SETUP -->|"regenerates always"| ODOOCONF
    SETUP -->|"if missing"| CERTS

    ENVFILE -->|"variable substitution"| PROXY
    ENVFILE -->|"HOST/PORT/USER/PASSWORD/ADMIN_PASSWD"| ODOO
    ENVFILE -->|"same vars"| DEV
    ENVFILE -->|"POSTGRES_*"| DB

    ODOOCONF --> ODOO
    CERTS --> PROXY

    PROXY -->|"http://odoo:8069"| ODOO
    ODOO -->|"service_healthy"| DB
    DEV -->|"service_healthy"| DB
    PROXY -->|"odoo healthy"| ODOO

    DB --- VOLDB
    ODOO --- VOLWEB
    DEV --- VOLWEB
    VP --- VOLVP

    BACKUP -->|"pg_dump -Fc"| DB
    BACKUP -->|"tar filestore"| ODOO
    BACKUP -->|"ir.config_parameter<br/>la_recaida.backup.last"| ODOO
    BACKUP --> BKDIR
    ENVFILE -->|"POSTGRES_* credentials"| BACKUP
```

Two structural decisions dominate the design:

1. **Only the proxy is exposed on a routable interface.** Odoo's HTTP port is bound to `127.0.0.1:8069` for local diagnosis only; LAN tablets reach the POS exclusively through nginx on `0.0.0.0:8443` with TLS. The staging instance is likewise loopback-only on `127.0.0.1:8070`.
2. **Production and staging share the DB server but never the database.** Odoo's global `dbfilter = ^odoo_pos$` in `config/odoo.conf` restricts production to one database; `odoo-dev` bypasses it with an explicit `--db-filter=^odoo_pos_staging$`, letting developers work on staging without restarting or exposing production.

---

## 3. `docker-compose.yml` — Service Catalogue

Project name `uastasi-odoo20-pos`, single user-defined bridge network `uastasi-odoo20-net`, three named volumes.

### 3.1 Services

| Service | Container | Image | Published ports | Profile | Restart |
| --- | --- | --- | --- | --- | --- |
| `db` | `uastasi-odoo20-db` | `postgres:16` | none (internal only) | default | `unless-stopped` |
| `odoo` | `uastasi-odoo20` | `odoo:20.0` | `127.0.0.1:8069:8069` | default | `unless-stopped` |
| `odoo-dev` | `uastasi-odoo20-dev` | `odoo:20.0` | `127.0.0.1:8070:8069` | `dev` | default (no restart policy) |
| `proxy` | `uastasi-odoo20-proxy` | `nginx:alpine` | `0.0.0.0:8443:8443` | default | `unless-stopped` |
| `virtual-printers` | `uastasi-odoo20-virtual-printers` | `odoo:20.0` | `0.0.0.0:9100-9103` | default | `unless-stopped` |

### 3.2 Volumes and mounts

| Volume | Docker name | Purpose |
| --- | --- | --- |
| `odoo-db-data` | `odoo-db-data` | PostgreSQL data directory (`/var/lib/postgresql/data`) |
| `odoo-web-data` | `odoo-web-data` | Odoo data dir — **contains the filestore** (`/var/lib/odoo`) |
| `virtual-printer-data` | `uastasi-virtual-printer-data` | Emulated ticket store (`/data`) |

Note that `odoo-web-data` is mounted into **both** `odoo` and `odoo-dev`; the filestore is shared by production and staging, which is why the filestore backup in `scripts/backup_odoo.sh` archives the whole `<db>` subdirectory of the base path and keys every file by database name (`${DB}_...`).

Bind mounts (read-only unless stated otherwise):

| Host path | Container path | Service |
| --- | --- | --- |
| `./config/odoo.conf` | `/etc/odoo/odoo.conf:ro` | `odoo`, `odoo-dev` |
| `./config/odoo-entrypoint.sh` | `/odoo-entrypoint.sh:ro` | `odoo`, `odoo-dev` |
| `./extra-addons` | `/mnt/extra-addons` (**rw**) | `odoo`, `odoo-dev` |
| `./config/nginx/nginx.conf` | `/etc/nginx/conf.d/default.conf:ro` | `proxy` |
| `./config/nginx/certs` | `/etc/nginx/certs:ro` | `proxy` |
| `./scripts/virtual_printers.py` | `/scripts/virtual_printers.py:ro` | `virtual-printers` |

`./extra-addons` is mounted read-write on purpose: Odoo writes compiled assets and byte-compiled modules next to the addon sources, so `odoo` and `odoo-dev` cannot use a read-only mount.

### 3.3 Healthchecks and startup ordering

```mermaid
flowchart LR
    DB["db<br/>pg_isready -U POSTGRES_USER -d postgres<br/>5s interval · 20 retries"]
    ODOO["odoo<br/>GET /web/login on 127.0.0.1:8069<br/>15s interval · 10 retries · 90s start_period"]
    PROXY["proxy<br/>no healthcheck<br/>(depends on odoo healthy)"]
    VP["virtual-printers<br/>GET :9100/health<br/>15s interval · 4 retries · 5s start_period"]

    DB -->|"condition: service_healthy"| ODOO
    ODOO -->|"condition: service_healthy"| PROXY
    DB -->|"condition: service_healthy"| DEV["odoo-dev (profile dev)"]
```

* **`db`** waits on `pg_isready`; `depends_on: condition: service_healthy` guarantees Odoo never starts against an unready PostgreSQL.
* **`odoo`** is considered healthy only when `/web/login` answers HTTP 200. The 90-second `start_period` absorbs first-run module initialisation (asset bundles, registry load) before failures are counted.
* **`proxy`** starts only after `odoo` is healthy, so nginx never caches a `502` from a half-booted upstream.
* **`virtual-printers`** is independent of the rest of the stack and healthchecks its own HTTP surface.

### 3.4 Required environment

`docker-compose.yml` uses `${VAR:?message}` interpolation for three variables, so Compose **refuses to start** rather than silently booting with empty credentials:

| Variable | Consumed by | Failure mode if missing |
| --- | --- | --- |
| `POSTGRES_USER` | `db`, `odoo`, `odoo-dev` | Compose aborts: *"Define POSTGRES_USER en .env"* |
| `POSTGRES_PASSWORD` | `db`, `odoo`, `odoo-dev` | Compose aborts |
| `ODOO_MASTER_PASSWORD` | `odoo`, `odoo-dev` (as `ADMIN_PASSWD`) | Compose aborts |

`ODOO_LIST_DB` is *not* read by Compose — it is consumed once by `setup.sh` to render `list_db` into `config/odoo.conf` (see [§4.1](#41-setupsh--first-run-bootstrap)).

---

## 4. Bootstrap Sequence (`setup.sh`)

`setup.sh` is the only entry point that must run before `docker compose up -d`. It is **idempotent by design**: `.env` is created once and never overwritten; `config/odoo.conf` and the TLS certificate are regenerated only when missing (cert) or always (config, from the current `.env`).

### 4.1 `setup.sh` — first-run bootstrap

```mermaid
flowchart TD
    START([" ./setup.sh "]) --> HASENV{".env exists?"}
    HASENV -->|"no"| GEN["cp .env.example .env<br/>generate secrets"]
    HASENV -->|"yes"| LOAD
    GEN --> SEC["generate_secret()<br/>openssl rand -hex 24<br/>fallback: /dev/urandom + od"]
    SEC --> PATCH["python3 rewrites<br/>POSTGRES_PASSWORD and<br/>ODOO_MASTER_PASSWORD in .env"]
    PATCH --> CHMOD["chmod 600 .env"]
    CHMOD --> LOAD["set -a · source .env · set +a"]
    LOAD --> REQ{"POSTGRES_USER,<br/>POSTGRES_PASSWORD,<br/>ODOO_MASTER_PASSWORD set?"}
    REQ -->|"no"| ABORT["abort with :? message"]
    REQ -->|"yes"| MK["mkdir -p config extra-addons"]
    MK --> WRITE["render config/odoo.conf<br/>(addons_path, db_*, http_*,<br/>proxy_mode, dbfilter, list_db)"]
    WRITE --> CERT{"crt and key<br/>present?"}
    CERT -->|"no"| SELFSIGN["openssl req -x509 -newkey rsa:2048<br/>825 days · CN=LaRecaidaBar<br/>SAN: DNS LaRecaidaBar, localhost, IP 127.0.0.1"]
    CERT -->|"yes"| DONE
    SELFSIGN --> PERM["crt 644 · key 600"]
    PERM --> DONE(["docker compose up -d"])
```

Key behaviours:

* **Secret generation never uses predictable values.** `generate_secret()` prefers `openssl rand -hex 24` and falls back to `head -c 24 /dev/urandom | od -An -tx1`. Both passwords are patched into the freshly copied `.env` with a Python regex rewrite (line-anchored, multiline) rather than `sed`, avoiding delimiter-escaping bugs.
* **Secret bootstrap is one-shot; configuration render is not.** Running `setup.sh` again with an existing `.env` re-renders `config/odoo.conf` from the current values — enabling, for example, `ODOO_LIST_DB=True ./setup.sh` to temporarily re-enable `/web/database/manager` without touching credentials.
* **Certificate generation is idempotent and conditional on both files.** The `if [[ ! -f crt || ! -f key ]]` guard regenerates the pair if *either* is missing, preventing the "cert without key" half-state that would make nginx fail at startup.
* **No secret ever reaches a versioned file.** `config/odoo.conf` carries `db_user` but no password; the master password is injected at container start by [§5](#5-configodoo-entrypointsh--secret-injection).

### 4.2 Generated `config/odoo.conf`

| Option | Value | Rationale |
| --- | --- | --- |
| `addons_path` | `/mnt/extra-addons,/usr/lib/python3/dist-packages/odoo/addons` | Custom addons first, then the addons bundled in the `odoo:20.0` image |
| `db_host` / `db_port` / `db_user` | `db` / `5432` / `${POSTGRES_USER}` | Compose service DNS name; password intentionally absent |
| `http_interface` / `http_port` | `0.0.0.0` / `8069` | Bind inside the container so the published loopback port works |
| `proxy_mode` | `True` | Odoo trusts `X-Forwarded-*` from nginx |
| `dbfilter` | `^odoo_pos$` | Production serves exactly one database |
| `list_db` | `${ODOO_LIST_DB:-False}` | Database manager disabled in production; `odoo-dev` overrides the dbfilter on the CLI, not here |

The file is written with `chmod 644` (it holds no secrets) while `.env` is `chmod 600`.

---

## 5. `config/odoo-entrypoint.sh` — Secret Injection

Odoo's `admin_passwd` is a **`FileOnlyOption`**: it cannot be passed on the command line. The entrypoint therefore wraps the image's own `/entrypoint.sh`:

```mermaid
sequenceDiagram
    participant Compose as docker compose
    participant EP as /odoo-entrypoint.sh
    participant Tmp as /tmp/odoo.conf
    participant Img as /entrypoint.sh (image)
    participant Odoo as odoo server

    Compose->>EP: start with ADMIN_PASSWD env var
    EP->>EP: set -e · umask 077
    EP->>Tmp: cp /etc/odoo/odoo.conf /tmp/odoo.conf
    EP->>Tmp: append "admin_passwd = ${ADMIN_PASSWD}"
    EP->>Tmp: chmod 600
    EP->>EP: export ODOO_RC=/tmp/odoo.conf
    EP->>Img: exec /entrypoint.sh "$@"
    Img->>Odoo: exec odoo (command: ["odoo"])
    Note over Odoo: reads ODOO_RC, never the 644 source file
```

Three properties worth preserving when editing this file:

1. **`umask 077` runs before the copy**, so the temporary config is created non-world-readable from the very first byte, and the later `chmod 600` is belt-and-braces.
2. **`ODOO_RC` is exported**, redirecting Odoo to the enriched copy; the mounted `/etc/odoo/odoo.conf` stays secret-free and read-only.
3. **`exec` preserves signal handling and the argument vector.** Because `docker-compose.yml` sets `entrypoint: ["/odoo-entrypoint.sh"]` on the service, it *replaces the image entrypoint* — and the image entrypoint is what normally clears `CMD` when overridden. That is why the service also declares an explicit `command: ["odoo"]`; without it the container would have no command and exit immediately. `odoo-dev` uses the same mechanism with an extended command array.

---

## 6. `config/nginx/nginx.conf` — TLS Reverse Proxy

A single `server` block terminating TLS on **8443** and forwarding to `http://odoo:8069` over the Compose network.

| Directive | Value | Why it matters for the POS |
| --- | --- | --- |
| `listen 8443 ssl`, `server_name _` | catch-all | The bar's LAN IP is not a stable FQDN, so no name-based virtual host |
| `ssl_certificate` / `ssl_certificate_key` | `/etc/nginx/certs/larecaida.{crt,key}` | Mounted from `config/nginx/certs`, produced by `setup.sh` |
| `ssl_protocols` | `TLSv1.2 TLSv1.3` | Legacy protocols refused |
| `ssl_session_cache` / `ssl_session_timeout` | `shared:SSL:10m` / `10m` | Avoids a full handshake per asset request from each tablet |
| `client_max_body_size` | `50m` | Large POS asset bundles and attachment uploads |
| `proxy_http_version 1.1` | — | Required for WebSocket upgrade |
| `Upgrade` / `Connection "upgrade"` | echo client headers | Keeps `/websocket` and `/bus` long-polling alive for the realtime POS |
| `X-Forwarded-Proto https` | — | Pairs with Odoo's `proxy_mode = True` to build correct absolute URLs |
| `proxy_read_timeout` / `proxy_send_timeout` | `720s` | Longer than the bus idle window, so idle WebSocket connections are not cut |
| `proxy_buffering off` | — | Streamed/long-lived responses must not be held by nginx |

The certificate is self-signed (`CN=LaRecaidaBar`, SAN `DNS:LaRecaidaBar, DNS:localhost, IP:127.0.0.1`) for 825 days. Replacing it with a real CA certificate is a **file swap only** — nginx reads whatever is in `config/nginx/certs/larecaida.crt/.key`, and no other configuration changes. Note that the current SAN list contains only `127.0.0.1`, so LAN clients reach the POS at the LAN IP will see a name/IP mismatch warning until a certificate covering that address is installed.

---

## 7. Operational Lifecycle Scripts

### 7.1 `scripts/backup_odoo.sh` — database + filestore backup

```mermaid
flowchart TD
    A["load .env"] --> B["resolve env with defaults<br/>ODOO_DB=odoo_pos<br/>ODOO_CONTAINER=uastasi-odoo20<br/>DB_CONTAINER=uastasi-odoo20-db<br/>BACKUP_DIR=/home/recaida/backups<br/>KEEP_DAYS=14"]
    B --> C["mkdir -p BACKUP_DIR<br/>STAMP = date +%Y%m%d_%H%M%S"]
    C --> D["docker exec db container<br/>pg_dump -U POSTGRES_USER -Fc -d DB<br/>stdout to DB_STAMP.dump"]
    D --> E{"filestore dir<br/>exists in odoo container?"}
    E -->|"yes"| F["docker exec odoo container<br/>tar -C FILESTORE_BASE -czf - DB<br/>to DB_STAMP_filestore.tar.gz"]
    E -->|"no"| G["print AVISO and continue<br/>(dump alone is still valid)"]
    F --> H["odoo shell -d DB --no-http<br/>ir.config_parameter<br/>la_recaida.backup.last = STAMP"]
    G --> H
    H --> I["commit transaction"]
    I --> J["find BACKUP_DIR -mtime +KEEP_DAYS -delete<br/>for *.dump and *_filestore.tar.gz"]
    J --> K(["exit 0"])
```

| Aspect | Behaviour |
| --- | --- |
| Dump format | `pg_dump -Fc` (custom format) — restorable with `pg_restore`, supports parallel restore |
| Credentials | `PGPASSWORD` is passed with `docker exec -e`, never on a persistent file or an argv visible to other users of the host |
| Filestore coupling | Archived separately and keyed by the same `STAMP`, so dump + attachments can be restored as a matched pair |
| Completion marker | Written into the live database (`ir.config_parameter.la_recaida.backup.last`) so operators and audit reports can query the last successful run from inside Odoo |
| Retention | `KEEP_DAYS` (default 14) applied with `-mtime`, scoped to files matching the `${DB}_` prefix so unrelated files in `BACKUP_DIR` are never deleted |
| Failure mode | `set -euo pipefail`; a failing `pg_dump` aborts the script before the marker is written, so a failed backup never claims success |

Configurable knobs (all optional environment overrides): `ODOO_DB`, `ODOO_CONTAINER`, `DB_CONTAINER`, `BACKUP_DIR`, `FILESTORE_BASE`, `KEEP_DAYS`.

> The `odoo shell` step hardcodes `--db_host db --db_user ${POSTGRES_USER} --db_password ${POSTGRES_PASSWORD}`, i.e. it assumes it runs **on the Docker host** where the Compose service name `db` resolves inside the container network. Running it from another machine requires overriding those values or running it through `docker compose run`.

### 7.2 `scripts/fetch-odoo-src.sh` — read-only upstream reference

Clones `odoo/odoo` branch `20.0` into `reference/odoo-20.0` as a **shallow + sparse** mirror, used to read the real upstream POS implementation (models, OWL frontend, core tours) without vendoring third-party code into `extra-addons/`.

Sparse paths: `addons/point_of_sale`, `addons/pos_restaurant`, `addons/pos_hr`, `addons/pos_self_order`, `addons/account`, `addons/product`, `addons/hr`.

```mermaid
flowchart TD
    A(["fetch-odoo-src.sh DEST"]) --> B{"git available?"}
    B -->|"no"| EXIT2["exit 2"]
    B -->|"yes"| C{"DEST exists<br/>and is not a git clone?"}
    C -->|"non-empty"| EXIT3A["exit 3<br/>refuse, delete nothing"]
    C -->|"empty or missing"| G
    C -->|"is a git clone"| D{"origin matches odoo/odoo?"}
    D -->|"no"| EXIT3B["exit 3<br/>foreign clone, untouched"]
    D -->|"yes"| E{"working tree dirty?"}
    E -->|"yes and FORCE != 1"| EXIT3C["exit 3<br/>ask for FORCE=1"]
    E -->|"clean, or FORCE=1"| F["git fetch --depth 1 origin 20.0<br/>git reset --hard FETCH_HEAD"]
    E -->|"no / after reset"| G2
    C -->|"git clone path"| G["git clone --depth 1 --filter=blob:none<br/>--sparse --branch 20.0"]
    F --> G2["git sparse-checkout set<br/>POS addons and dependencies"]
    G --> G2
    G2 --> H["append reference/ to .gitignore<br/>(idempotent, grep -qxF)"]
    H --> I(["print HEAD commit + key paths"])
```

| Exit code | Meaning |
| --- | --- |
| `0` | Clone created or updated |
| `2` | `git` missing from `PATH` |
| `3` | Unsafe pre-existing state: non-git non-empty destination, foreign remote, or dirty clone without `FORCE=1` |
| `4` | `git clone` / `fetch` / `sparse-checkout` failure (network, missing branch) |

The script is deliberately **non-destructive**: every ambiguous state aborts with code `3` and an explanatory message instead of deleting data, and `reference/` is added to `.gitignore` so the mirror never enters version control.

---

## 8. Cross-Module References

```mermaid
flowchart TB
    subgraph thismod["container_deployment_and_bootstrap (this page)"]
        COMPOSE["docker-compose.yml"]
        SETUP["setup.sh"]
        EP["config/odoo-entrypoint.sh"]
        NGINX["config/nginx/nginx.conf"]
        BK["scripts/backup_odoo.sh"]
        FETCH["scripts/fetch-odoo-src.sh"]
    end

    subgraph kds["Kitchen fulfillment and peripheral printing"]
        PRINT["pos_hardware_printing_bridge<br/>virtual_printers.py · epos_usb_bridge.py"]
        KDSADDON["la_recaida_kds_addon"]
    end

    subgraph ops["Odoo operations and data scripts"]
        ORMSCRIPTS["la_recaida_setup.py<br/>close_pos_session.py · backfill_*.py"]
    end

    subgraph backupmod["Auto backup addon"]
        AUTO["extra-addons/auto_backup"]
    end

    subgraph auditmod["Audit capture, reporting, and compliance"]
        AUDIT["auditlog + la_recaida_audit"]
    end

    subgraph posmod["Restaurant POS configuration and service operations"]
        POSCFG["la_recaida_pos_* addons"]
    end

    subgraph tooling["Repository tooling and config"]
        DBHUB[".omp/dbhub.toml"]
    end

    COMPOSE -->|"mounts and runs virtual_printers.py<br/>as the virtual-printers service"| PRINT
    COMPOSE -->|"mounts ./extra-addons into /mnt/extra-addons"| KDSADDON
    COMPOSE -->|"same mount"| POSCFG
    COMPOSE -->|"same mount"| AUDIT
    COMPOSE -->|"same mount"| AUTO
    ORMSCRIPTS -->|"docker exec / odoo shell into odoo container"| COMPOSE
    BK -->|"la_recaida.backup.last marker"| AUDIT
    DBHUB -->|"read-only DSN to production DB odoo_pos"| COMPOSE
    FETCH -->|"upstream reference for"| KDSADDON
    FETCH -->|"upstream reference for"| POSCFG
```

| This module's artefact | Depends on / feeds | Direction |
| --- | --- | --- |
| `docker-compose.yml` | `./extra-addons` tree (all `la_recaida_*` and vendored addons) | Mounts the addons documented in the POS, KDS, audit, workforce, UX and backup modules |
| `docker-compose.yml` | `scripts/virtual_printers.py`, `scripts/configure_virtual_printers.py` | Runs the emulators → [POS hardware printing bridge](../Kitchen_fulfillment_and_peripheral_printing/pos_hardware_printing_bridge.md) |
| `docker-compose.yml` | `config/odoo.conf`, `config/odoo-entrypoint.sh`, `config/nginx/*` | All produced by `setup.sh` or committed in `config/` |
| `setup.sh` | `.env.example` | Template for the generated `.env` |
| `scripts/backup_odoo.sh` | `.env`, running `uastasi-odoo20` and `uastasi-odoo20-db` containers | Requires the stack to be up; writes the marker read by audit reporting |
| `scripts/backup_odoo.sh` | `extra-addons/auto_backup` | Complementary mechanisms — the addon provides in-app scheduled backups, the script is the host-level production backup ([auto backup addon](auto_backup_addon.md)) |
| `.omp/dbhub.toml` | production database `odoo_pos` created and served by this stack | [Repository tooling and config](repository_tooling_and_config.md) reads it read-only |
| `scripts/fetch-odoo-src.sh` | `reference/odoo-20.0` | Read-only input for addon development in the POS/KDS modules |
| Operational scripts | `docker exec` / `odoo shell` into `uastasi-odoo20` | [Odoo operations and data scripts](odoo_operations_and_data_scripts.md) depend on this stack running |

---

## 9. Operator Runbook

### 9.1 From zero to a running POS

```bash
cp .env.example .env          # optional: setup.sh does this itself
./setup.sh                    # generates .env (secrets), config/odoo.conf, TLS certs
docker compose up -d          # db, odoo, proxy, virtual-printers
docker compose ps             # wait until odoo is "healthy"
# POS on the bar tablets:  https://<lan-ip>:8443
# Local diagnosis only:     http://127.0.0.1:8069
```

### 9.2 Staging work without touching production

```bash
docker compose --profile dev up -d odoo-dev
docker compose --profile dev logs -f odoo-dev
# http://127.0.0.1:8070  -> serves only odoo_pos_staging
```

`odoo-dev` runs `--dev=all --workers=0 --max-cron-threads=0`: single process, autoreload, and **no cron threads**, so a developer's staging instance cannot fire scheduled actions against the shared DB server.

### 9.3 Backups

```bash
./scripts/backup_odoo.sh                                   # defaults
KEEP_DAYS=30 BACKUP_DIR=/mnt/nas/backups ./scripts/backup_odoo.sh
```

### 9.4 Temporary database manager access

```bash
ODOO_LIST_DB=True ./setup.sh    # re-renders config/odoo.conf with list_db = True
docker compose restart odoo
# ... create/drop databases at /web/database/manager ...
ODOO_LIST_DB=False ./setup.sh   # re-render with list_db = False and restart again
```

### 9.5 Refreshing the upstream reference

```bash
./scripts/fetch-odoo-src.sh                 # update reference/odoo-20.0
FORCE=1 ./scripts/fetch-odoo-src.sh         # discard local changes in the mirror
```

### 9.6 Recovery from a lost database

1. Stop the writers: `docker compose stop odoo odoo-dev proxy`.
2. Restore the custom-format dump into the `db` container with `pg_restore` (drop/recreate `odoo_pos` first if it exists).
3. Restore the matching filestore archive: `docker run --rm -v odoo-web-data:/var/lib/odoo -v "$BACKUP_DIR":/backup odoo:20.0 tar -C /var/lib/odoo/.local/share/Odoo/filestore -xzf /backup/odoo_pos_<STAMP>_filestore.tar.gz`.
4. `docker compose up -d` and confirm `/web/login` answers before re-enabling the proxy.
5. Verify `la_recaida.backup.last` and the audit dashboards from [Audit capture, reporting, and compliance](../Audit_capture,_reporting,_and_compliance.md) after the restore, since restored state may be older than the audit expectations.

The dump and the filestore archive **must be restored as a matched `STAMP` pair** — attachments referenced by database rows live in the filestore and a mismatch produces missing-asset errors in the POS UI.

---

## 10. Configuration Reference

| Variable | Where defined | Consumed by | Notes |
| --- | --- | --- | --- |
| `POSTGRES_USER` | `.env` (from `.env.example`) | `db`, `odoo`, `odoo-dev`, `backup_odoo.sh` | Default `odoo`; also rendered into `config/odoo.conf` as `db_user` |
| `POSTGRES_PASSWORD` | `.env` (generated, `chmod 600`) | `db`, `odoo`, `odoo-dev`, `backup_odoo.sh` | Never written to `config/odoo.conf` |
| `ODOO_MASTER_PASSWORD` | `.env` (generated) | `odoo`, `odoo-dev` as `ADMIN_PASSWD` → injected into `/tmp/odoo.conf` | Master password for `/web/database/manager`, **not** the `admin` user password |
| `ODOO_LIST_DB` | `.env` | `setup.sh` only | Rendered into `config/odoo.conf` as `list_db`; default `False` |
| `ODOO_DB`, `ODOO_CONTAINER`, `DB_CONTAINER`, `BACKUP_DIR`, `FILESTORE_BASE`, `KEEP_DAYS` | shell environment | `scripts/backup_odoo.sh` | Optional overrides with in-script defaults |
| `FORCE` | shell environment | `scripts/fetch-odoo-src.sh` | `1` allows `git reset --hard` on a dirty reference clone |

| Port | Bind | Service | Purpose |
| --- | --- | --- | --- |
| `8443/tcp` | `0.0.0.0` | `proxy` | **HTTPS entry point** for POS tablets (TLS + WebSocket) |
| `8069/tcp` | `127.0.0.1` | `odoo` | Loopback-only plain HTTP diagnosis |
| `8070/tcp` | `127.0.0.1` | `odoo-dev` | Loopback-only staging instance |
| `9100`–`9103/tcp` | `0.0.0.0` | `virtual-printers` | Emulated panel / bar / kitchen / ePOS cash-drawer endpoints |

---

## 11. Constraints and Known Caveats

* **`.env` must stay alphanumeric or quoted.** `setup.sh` sources it with `set -a` and `docker-compose.yml` interpolates it; unquoted shell metacharacters break both. The generated secrets are hex, so they are always safe.
* **Compose interpolation is fail-fast, but `setup.sh` is not mandatory for `.env`.** Hand-writing `.env` works; the script only automates secret generation and `config/odoo.conf` rendering.
* **The self-signed certificate's SAN set is loopback-only** (`DNS:LaRecaidaBar`, `DNS:localhost`, `IP:127.0.0.1`). Tablets connecting to a LAN IP will show a certificate warning until either the SANs are extended (`setup.sh` or an ad-hoc `openssl req`) or a real CA certificate is dropped into `config/nginx/certs`.
* **`odoo-web-data` is shared between production and staging.** Any operation that wipes the volume affects both; and the filestore backup in `backup_odoo.sh` archives the entire `<db>` subtree, so a same-name database in another context would be indistinguishable.
* **`backup_odoo.sh` has no lock or scheduler of its own.** It performs one run per invocation and relies on an external timer (cron/systemd) if periodic backups are required; the completion marker only records the last successful `STAMP`.
* **`odoo-dev` has no healthcheck and no `restart` policy** — it is an interactive developer service on a profile, not a supervised production workload.
* **The `virtual-printers` service runs as `user: "0:0"`** so it can bind and write under `/data`; it is intended for development and acceptance testing, not as a production printing path (production uses the host-side systemd bridge, see [POS hardware printing bridge](../Kitchen_fulfillment_and_peripheral_printing/pos_hardware_printing_bridge.md)).
* **`reference/odoo-20.0` is a read-only mirror.** Nothing in the deployment reads it at runtime; edits made there are lost on the next `fetch-odoo-src.sh`.
