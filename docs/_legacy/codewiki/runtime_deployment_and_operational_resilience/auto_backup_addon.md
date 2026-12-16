# Auto Backup Add-On (`auto_backup`)

`extra-addons/auto_backup` is the vendored **OCA `server-tools` "Database Auto-Backup"** module (version `20.0.1.0.0`, AGPL-3). It adds a single configuration model, `db.backup`, that performs **logical database dumps from inside Odoo**, stores them on local disk or on a remote SFTP server, deletes backups older than a configured retention window, and reports every run on the record's `mail.thread` chatter.

It is a *third-party* add-on: `AGENTS.md` and `ruff.toml` both mark `extra-addons/auto_backup` as **not to be edited and not to be linted**. It complements — it does not replace — the host-driven backup job `scripts/backup_odoo.sh`, which is the mechanism actually in production. See [Runtime Deployment Configuration](runtime_deployment_configuration.md) §9 for that script and §12.1 for the lint exclusion.

**Current deployment status:** the code is present inside the container (mounted from `./extra-addons` at `/mnt/extra-addons` by `docker-compose.yml`) but the module is **not installed**, because its Python external dependencies (`paramiko<4.0.0`, `pysftp`, `cryptography`) are not shipped in the stock `odoo:20.0` image and the repository has no `Dockerfile` to add them. This is recorded in [Runtime Deployment Configuration](runtime_deployment_configuration.md) §9 and §15.

---

## 1. Purpose and Scope

| Concern | Handled by `auto_backup` | Handled by `scripts/backup_odoo.sh` instead |
|---|---|---|
| Trigger | in-app `ir.cron` (daily) or manual button | host `cron` / manual |
| Dump engine | `odoo.modules.db.dump` (runs **inside** the Odoo process) | `pg_dump -Fc` via `docker exec` on the `db` container |
| Filestore | included only when `backup_format = zip` | separate `tar czf` of the filestore |
| Storage targets | local folder, SFTP (SSH tunnel via `pysftp`) | local host folder `/home/recaida/backups` |
| Retention | `days_to_keep`, per configuration | `KEEP_DAYS` (default 14), `find -mtime -delete` |
| Notification | chatter message on `db.backup` + mail subtype | none (aborts on `set -euo pipefail`) |
| Completion marker | none | `ir.config_parameter` `la_recaida.backup.last` |
| Offsite copy | yes (SFTP) | no (manual) |

Design intent: **in-app, self-service, per-configuration backups** with an offsite option and a UI audit trail, for operators who do not have host shell access.

---

## 2. Module Layout

```mermaid
flowchart TD
    manifest["__manifest__.py v20.0.1.0.0"]
    init["__init__.py"]
    minit["models/__init__.py"]
    model["models/db_backup.py DbBackup"]
    cron["data/ir_cron.xml"]
    subtype["data/mail_message_subtype.xml"]
    access["security/ir.access.csv"]
    view["view/db_backup_view.xml"]
    tests["tests/test_db_backup.py"]
    readme["readme/*.md + README.rst"]
    i18n["i18n/*.po (~80 locales)"]
    pyproject["pyproject.toml whool build backend"]

    manifest --> cron
    manifest --> subtype
    manifest --> access
    manifest --> view
    init --> minit
    minit --> model
    cron -->|"model.action_backup_all()"| model
    subtype -->|"subtype_id de backup_log"| model
    view -->|"botones y accion de servidor"| model
    access -->|"permisos sobre db.backup"| model
    tests -->|"TransactionCase"| model
    readme -.-> manifest
    i18n -.-> model
```

| Path | Role |
|---|---|
| `__init__.py` | `from . import models` — the only entry point |
| `__manifest__.py` | metadata, `depends: ["mail"]`, data file list, Python external dependencies |
| `models/__init__.py` | imports `db_backup` |
| `models/db_backup.py` | the whole feature: model, dump shim, SFTP transport, cron entry point |
| `data/ir_cron.xml` | `noupdate="1"` daily scheduler record |
| `data/mail_message_subtype.xml` | `Backup Successful` / `Backup Failed` subtypes |
| `security/ir.access.csv` | Odoo 19+/20 `ir.access` model ACLs |
| `view/db_backup_view.xml` | form / list / search views, menu, server action |
| `tests/test_db_backup.py` | `common.TransactionCase` suite |
| `readme/{DESCRIPTION,CONFIGURE,USAGE,INSTALL,ROADMAP,CONTRIBUTORS}.md` | OCA readme fragments that generate `README.rst` |
| `i18n/` | 80+ `.po` files plus `auto_backup.pot` |
| `static/description/` | module icon used by the Apps list |
| `pyproject.toml` | `build-backend = "whool.buildapi"` (OCA packaging; not used by the running stack) |

---

## 3. Manifest Contract

From `extra-addons/auto_backup/__manifest__.py`:

| Key | Value | Consequence |
|---|---|---|
| `name` / `summary` | "Database Auto-Backup" / "Backups database" | Apps label |
| `version` | `20.0.1.0.0` | no `migrations/` directory is needed yet |
| `depends` | `["mail"]` | `db.backup` inherits `mail.thread`; chatter and subtypes are available |
| `data` | `data/ir_cron.xml`, `data/mail_message_subtype.xml`, `security/ir.access.csv`, `view/db_backup_view.xml` | all loaded at install |
| `external_dependencies.python` | `paramiko<4.0.0`, `pysftp`, `cryptography` | **blocks installation** in `odoo:20.0` unless pip-installed |
| `license` | `AGPL-3` | third-party, non-editable per `AGENTS.md` |

> **Install blocker:** `models/db_backup.py` performs `import pysftp` at module import time, so the `external_dependencies` check is not cosmetic — Odoo refuses to install and, if the module is ever force-loaded, the import error kills the registry load.

---

## 4. The `db.backup` Model

`models/db_backup.py::DbBackup` — `_name = "db.backup"`, `_inherit = "mail.thread"`.

### 4.1 Fields

| Field | Type | Default | Purpose |
|---|---|---|---|
| `name` | Char, **computed + stored** | — | summary label; `"<folder> @ localhost"` for local, `"sftp://user@host:port<folder>"` for SFTP |
| `folder` | Char, required | `_default_folder()` | absolute destination path (local dir or remote dir) |
| `days_to_keep` | Integer, required | `0` | retention window; `0` disables auto-deletion |
| `method` | Selection | `local` | `local` (Local disk) or `sftp` (Remote SFTP server) |
| `sftp_host`, `sftp_user`, `sftp_password`, `sftp_private_key` | Char | — | SFTP endpoint and credentials |
| `sftp_port` | Integer | `22` | SFTP port |
| `backup_format` | Selection | `zip` | `zip` (includes filestore) or `dump` (pg_dump custom format, no filestore) |

`_default_folder()` resolves to `os.path.join(tools.config["data_dir"], "backups", self.env.cr.dbname)`, i.e. **`/var/lib/odoo/.local/share/Odoo/backups/odoo_pos`** inside the `uastasi-odoo20` container — on the `odoo-web-data` volume that is also mounted into `odoo-dev` (see [Runtime Deployment Configuration](runtime_deployment_configuration.md) §3.2).

### 4.2 SQL constraints (Odoo 20 declarative form)

| Constraint | Rule | Effect |
|---|---|---|
| `_name_unique` | `UNIQUE(name)` | two configurations cannot share the same computed summary — for `method = local` this means **two local configurations cannot share a destination folder** |
| `_days_to_keep_positive` | `CHECK(days_to_keep >= 0)` | message: *"I cannot remove backups from the future."* |

### 4.3 `_check_folder` — recursive-backup guard

```python
if record.method == "local" and record.folder.startswith(
    tools.config.filestore(self.env.cr.dbname)
):
    raise exceptions.ValidationError(...)
```

It forbids pointing a local `folder` **inside the filestore**, which would otherwise make every dump include previous dumps. Note the check is a plain string prefix test against `tools.config.filestore(dbname)` (`.../filestore/odoo_pos`), so it also rejects sibling paths that merely share that prefix.

---

## 5. Dump Backend — the Odoo 20 Shim

```python
def _dump_db(db_name, stream, backup_format):
    is_temporary = stream is None
    if is_temporary:
        stream = tempfile.TemporaryFile(mode="w+b")
    db.dump(db_name, stream, backup_format=backup_format,
            with_filestore=backup_format == "zip")
    if is_temporary:
        stream.seek(0)
    return stream
```

Why the module-level helper exists: `odoo.service.db.dump_db` no longer exists in **Odoo 20**, and the surviving `odoo.modules.db.dump` only writes into an **already-open file object**. `_dump_db` adapts both call styles used by the model:

| Caller | `stream` | Result |
|---|---|---|
| local branch of `action_backup` | an open `"wb"` file in the destination folder | dump written directly to its final location |
| SFTP branch | `None` | dump written to a `tempfile.TemporaryFile`, rewound, streamed to the remote host, then closed |

`with_filestore` is bound to `backup_format == "zip"`, so **only `zip` produces a self-contained, filestore-inclusive archive**; a `dump` configuration yields a `pg_dump` custom-format file that is useless without a separately-restored filestore.

---

## 6. Backup Execution Flow

```mermaid
flowchart TD
    start["action_backup()"] --> loc["for rec in filtered(method == local)"]
    loc --> lf["filename(now, ext=backup_format)"]
    lf --> llog["with rec.backup_log()"]
    llog --> mkdir["os.makedirs(rec.folder, exist_ok=True)"]
    mkdir --> q{"backup en cache?"}
    q -- "si" --> copy["shutil.copyfileobj del dump cacheado al destino"]
    q -- "no" --> dump["_dump_db(dbname, destino, format)"]
    dump --> setcache["backup = ruta del archivo"]
    copy --> ok["successful |= rec"]
    setcache --> ok
    ok --> sftp{"hay registros sftp?"}
    sftp -- "no" --> cleanup
    sftp -- "si" --> sdump["_dump_db(dbname, None, format) a TemporalFile"]
    sdump --> conn["with rec.sftp_connection() as remote"]
    conn --> rmkdir["remote.makedirs(rec.folder) en try/except"]
    rmkdir --> ropen["remote.open(folder/filename, wb)"]
    ropen --> stream["shutil.copyfileobj(cached, destiny)"]
    stream --> ok2["successful |= rec"]
    ok2 --> cleanup["successful.cleanup()"]
```

Key behaviours:

- **One dump for many local configurations.** The first local record dumps the database; every later local record re-uses that file (`backup = backup or destiny.name`) and merely copies it. With *N* local + *M* SFTP records, the number of actual dumps is **1 + M**.
- **SFTP never reuses the local cache.** Each SFTP record performs its own `_dump_db`, so a mixed configuration pays one `pg_dump` per SFTP record.
- **Destination directory is created lazily** (local: `os.makedirs(..., exist_ok=True)`; remote: `remote.makedirs`, guarded only against `pysftp.ConnectionException`).
- **Cleanup runs only for records that succeeded** (`successful.cleanup()`), so a failed run never deletes the last good backup.
- **Nothing is returned.** `action_backup()` has no return value; its only observable outputs are files on disk, the SFTP upload, log lines and chatter messages.

---

## 7. Scheduling and Manual Execution

| Trigger | Definition | Notes |
|---|---|---|
| Daily cron | `data/ir_cron.xml` → `ir_cron_backup_scheduler_0`, `code = model.action_backup_all()`, `interval_number = 1`, `interval_type = days`, `nextcall` = tomorrow at `03:00:00` | loaded with `<odoo noupdate="1">`, so operator edits survive module upgrade |
| Cron identity | `user_id = base.user_root` | runs as **superuser** — `ir.access` rules are bypassed |
| Manual (single/multiple) | form header button `Execute backup` → `action_backup()` | from the form view |
| Manual (from list) | server action `action_server_backup` bound to `model_db_backup`, code `records.action_backup()` → appears as **Action ▸ Execute backup(s)** | rendered by the list "gear" menu |
| Entry point used by cron | `action_backup_all()` = `self.search([]).action_backup()` | **no filter** — every `db.backup` record runs |

> **Operational trap:** there is **no per-record "enabled" flag**. `action_backup_all()` searches unconditionally, so the only way to stop one configuration from running is to delete it. Enabling the cron means enabling every configuration on the list.

---

## 8. Retention and Cleanup

`cleanup()` runs after a successful backup, only for records whose `days_to_keep` is truthy (`self.filtered("days_to_keep")`).

```mermaid
flowchart TD
    c0["cleanup()"] --> c1["now = datetime.now(timezone.utc)"]
    c1 --> c2["for rec in filtered('days_to_keep')"]
    c2 --> c3["bu_format = rec.backup_format"]
    c3 --> c4["file_extension = dump.zip si zip, si no bu_format"]
    c4 --> c5["oldest = filename(now - timedelta(days=days_to_keep), bu_format)"]
    c5 --> c6{"method"}
    c6 -- "local" --> c7["iglob(folder/*.file_extension)"]
    c7 --> c8{"basename(name) menor que oldest?"}
    c8 -- "si" --> c9["os.unlink(name)"]
    c6 -- "sftp" --> c10["remote.listdir(folder)"]
    c10 --> c11{"sufijo correcto y basename menor que oldest?"}
    c11 -- "si" --> c12["remote.unlink(folder/name)"]
```

The comparison is **lexicographic on the basename**, which is safe because `filename()` always emits a fixed-width, zero-padded UTC timestamp:

```
filename(when, ext) = "{when:%Y_%m_%d_%H_%M_%S}.{ext}"   ext = "dump.zip" if ext == "zip" else ext
```

| `backup_format` | Example file | Cleanup pattern | Contents |
|---|---|---|---|
| `zip` | `2026_12_13_03_00_00.dump.zip` | `*.dump.zip` | `pg_dump` + filestore |
| `dump` | `2026_12_13_03_00_00.dump` | `*.dump` | `pg_dump` custom format only |

With `days_to_keep = 7` and `now = 2026-12-13 03:00:00Z`, `oldest = 2026_12_06_03_00_00.dump.zip`; every matching file whose basename sorts below that string is deleted. `days_to_keep = 0` skips cleanup entirely.

> Because the filename derives from the **UTC** clock and cleanup compares strings, changing the server timezone or renaming files by hand breaks the ordering assumption.

---

## 9. SFTP Transport

```mermaid
sequenceDiagram
    participant U as Usuario en db.backup
    participant M as DbBackup
    participant P as pysftp
    participant S as Servidor SFTP
    U->>M: action_sftp_test_connection()
    M->>P: Connection(host, username, port, password o private_key)
    P->>S: handshake SSH
    S-->>P: sesion SFTP
    P-->>M: conexion
    M-->>U: client action display_notification success
    Note over M,U: en fallo se registra el traceback y se lanza UserError
```

`sftp_connection()` builds the parameter dict conditionally:

| Condition | Parameters passed to `pysftp.Connection` |
|---|---|
| `sftp_private_key` empty | `host`, `username`, `port`, `password=sftp_password` |
| `sftp_private_key` set, no password | `host`, `username`, `port`, `private_key` |
| `sftp_private_key` set **and** password | the above plus `private_key_pass=sftp_password` |

`action_sftp_test_connection()` opens and immediately closes the connection and returns a `display_notification` client action (`"Connection Test Succeeded!"`); on `CredentialException`, `ConnectionException` or `SSHException` it logs and raises `UserError("Connection Test Failed!")`.

> **Security note:** `sftp_password` is a plain `fields.Char` on the model — the form view masks it with `password="1"`, but the value is stored **unencrypted** in `ir_act_window`-style record data and readable by any user allowed to read `db.backup` (see §10). `sftp_private_key` is a *path* inside the Odoo container, so the key file must be mounted there with restrictive permissions.

---

## 10. Logging, Chatter and Error Surfacing

Both `backup_log()` and `cleanup_log()` are `@contextmanager` wrappers with the same shape:

```mermaid
sequenceDiagram
    participant CR as ir.cron o accion de servidor
    participant M as DbBackup.action_backup
    participant D as _dump_db / psql
    participant C as mail.thread chatter
    CR->>M: action_backup_all()
    M->>D: dump de la base
    alt exito
        D-->>M: archivo escrito
        M->>C: message_post "Database backup succeeded."
    else excepcion
        D-->>M: raise
        M->>M: _logger.exception con traceback
        M->>C: message_post HTML escapado con subtype Backup Failed
    end
    Note over M: la excepcion NO se propaga
```

| Element | Behaviour |
|---|---|
| Success | `_logger.info("Database backup succeeded: <name>")` + `message_post("Database backup succeeded.")` |
| Failure | `_logger.exception(...)` + `message_post` with the escaped traceback and `auto_backup.mail_message_subtype_failure` |
| Subtypes | `mail_message_subtype_success` (default `False`) and `mail_message_subtype_failure` (default `True`) so failure followers are auto-subscribed |
| Caller semantics | `backup_log` **swallows** the exception — a failed run does not fail the cron job |

**Resilience implication:** because exceptions never leave `backup_log`, the `ir.cron` record always completes "successfully". A silent failure is only visible in the server log or by subscribing to the `db.backup` record and watching the chatter. Any real monitoring of this add-on must read the chatter / `mail.message`, not the cron's status.

### 10.1 Known defect in `cleanup_log`

```python
subtype_id=self.env.ref("auto_backup.failure").id
```

The XML id `auto_backup.failure` does **not** exist; the subtype declared in `data/mail_message_subtype.xml` is `auto_backup.mail_message_subtype_failure`. When a cleanup raises, the `except` block itself raises `ValueError` while looking up the subtype, so the cleanup failure is reported as an unhandled error *outside* the guard. `backup_log` uses the correct id. Since the add-on is third-party and cannot be edited in place (`AGENTS.md`), fixing this requires an upstream patch or a local override module.

---

## 11. Security Model

`security/ir.access.csv` uses the Odoo 19+/20 `ir.access` shape:

| Record | Model | Group | Operation |
|---|---|---|---|
| `access_db_backup_write` | `db.backup` | `base.group_system` (Settings) | `crud` |
| `access_db_backup_read` | `db.backup` | `base.group_erp_manager` | `r` |

Consequences:

- Only **Settings** users can create or trigger a backup configuration — a backup writes an unrestricted copy of the entire database to disk/SFTP, so that is the right gate.
- **ERP managers** can read the configurations, which includes the plaintext `sftp_password` (see §9).
- The cron runs as `base.user_root`, so scheduled runs are unaffected by ACLs.
- The server action `action_server_backup` is bound to the model, so it only appears for users who already have write access.

---

## 12. Interaction with the Deployed Stack

| Deployment fact | File | Effect on `auto_backup` |
|---|---|---|
| `addons_path` includes `/mnt/extra-addons` | `config/odoo.conf` (generated by `setup.sh`) | the module is discoverable; no path change needed |
| `./extra-addons:/mnt/extra-addons` bind mount (rw) | `docker-compose.yml` | code is present inside the container; `__pycache__` is written back to the host |
| stock `odoo:20.0` image, **no `Dockerfile` in the repo** | `docker-compose.yml` | `paramiko`/`pysftp`/`cryptography` are missing → install fails; a `pip install` via `docker compose exec` is lost on container recreation |
| `dbfilter = ^odoo_pos$` | `config/odoo.conf` | the module only ever sees `odoo_pos` |
| `list_db = False` | `config/odoo.conf` | the OCA roadmap warns **"Backups won't work if `list_db=False` is configured"** — the database-manager API that exposes dumps is disabled. Running this add-on would require `ODOO_LIST_DB=True ./setup.sh`, which widens the attack surface of `/web/database/manager` |
| default `folder` inside `odoo-web-data` | `_default_folder()` | local dumps would live in the same volume as the filestore and be **shared with `odoo-dev`**; the volume itself is not backed up anywhere, so the dumps die with the deployment |
| `./backups` exists in the repo but is **not mounted** | `docker-compose.yml` | storing dumps on the host would require adding a bind mount (e.g. `./backups:/mnt/backups`) and setting `folder = /mnt/backups` |
| `odoo-dev` runs with `--max-cron-threads=0` | `docker-compose.yml` | the dev profile can never fire the backup cron, even though it shares `odoo-web-data` (so it *can* see production dumps on disk) |
| no `ir.config_parameter` marker written | vs. `scripts/backup_odoo.sh` | the "last backup" health check documented in [Runtime Deployment Configuration](runtime_deployment_configuration.md) §14.1 does not see add-on backups |

`_check_folder` is satisfied by the default folder (`.../backups/odoo_pos` is not a prefix-match of `.../filestore/odoo_pos`), so no configuration error arises there.

> **Resource caution** (upstream `readme/ROADMAP.md`): on a large database the dump runs **inside** the Odoo worker, so it competes with POS traffic for memory and the HTTP/cron time budget, and can be killed by worker limits. The roadmap's own advice — run the dump from outside the main Odoo instance — is exactly what `scripts/backup_odoo.sh` does.

---

## 13. Enablement Runbook (if the add-on is ever activated)

```bash
# 1. Add the Python dependencies to the image (persistent) or install them temporarily
docker compose exec odoo pip install 'paramiko<4.0.0' pysftp cryptography

# 2. (Only if the in-app dump path requires it) re-enable the database manager
ODOO_LIST_DB=True ./setup.sh && docker compose up -d odoo

# 3. Install the module
docker compose exec odoo odoo -d odoo_pos -i auto_backup --stop-after-init
docker compose restart odoo

# 4. Verify (read-only)
docker compose exec odoo odoo shell -d odoo_pos --no-http < /dev/null
# >>> env['db.backup']._default_folder()
```

In the UI: **Settings ▸ Technical ▸ Database Structure ▸ Automated Backup** (`backup_conf_menu`), create a configuration, optionally press **Test SFTP Connection**, then either press **Execute backup** on the form or **Action ▸ Execute backup(s)** from the list. Activate the *Backup Scheduler* scheduled action to run it daily (the record is created unpaused by default, but the in-app help text still instructs operators to enable it — verify `active` after install).

`docker compose exec odoo odoo -d odoo_pos --test-tags /auto_backup --stop-after-init` runs the module's own test suite.

---

## 14. Test Suite

`tests/test_db_backup.py` — `TestDbBackup(common.TransactionCase)`; the module name under test is referenced as `odoo.addons.auto_backup.models.db_backup`.

| Coverage area | Tests |
|---|---|
| `_compute_name` | `test_compute_name_sftp` |
| `_check_folder` recursion guard | `test_check_folder` (asserts `UserError`, which `ValidationError` subclasses) |
| SFTP connection test button | `test_action_sftp_test_connection_success` |
| Local dump + retention | `test_action_backup_local`, `test_action_backup_local_cleanup` (backdates a dump 3 days and asserts it is deleted) |
| SFTP upload protocol | `test_action_backup_sftp_remote_open` (asserts `remote.open(path, "wb")`) |
| Cron entry point | `test_action_backup_all_search`, `test_action_backup_all_return` |
| `sftp_connection` parameter assembly | `test_sftp_connection_init_passwd`, `test_sftp_connection_init_key`, `test_sftp_connection_return` |
| Filename generation | `test_filename_default`, `test_filename_zip`, `test_filename_dump` |

Notes and gaps:

- `setUp` deletes `_default_folder()` before every test, so the suite **really writes dumps into the container's `data_dir`** — it needs a writable `/var/lib/odoo`.
- **Three tests are never collected** because their names start with an underscore: `_test_action_sftp_test_connection_fail`, `_test_action_backup_sftp_mkdirs`, `_test_action_backup_sftp_mkdirs_conn_exception`. The connection-failure path of the test button and the `remote.makedirs` behaviour are therefore **untested** by this suite.
- The SFTP tests mock `pysftp.Connection` (or `sftp_connection` with a `PropertyMock`), so no real SSH server is required.
- `mock_assets()` patches `db`, `os` and `shutil` in the model module namespace — this works because `_dump_db` resolves `db` from that namespace.
- There is no test for `cleanup_log` and none for the SFTP cleanup branch, which is where the `auto_backup.failure` XML-id defect (§10.1) hides.

---

## 15. Known Issues and Gaps

| # | Issue | Impact | Mitigation |
|---|---|---|---|
| 1 | `paramiko<4.0.0` / `pysftp` / `cryptography` absent from `odoo:20.0` | module cannot be installed in the current stack | use `scripts/backup_odoo.sh`; or build a derived image |
| 2 | `cleanup_log` references `auto_backup.failure` (should be `mail_message_subtype_failure`) | a cleanup failure escapes the guard and raises `ValueError` | upstream patch / override module |
| 3 | `backup_log` swallows every exception | failed backups look like successful cron runs | subscribe to the record, or alert on `mail.message` |
| 4 | `list_db = False` in the generated `config/odoo.conf` | OCA-documented incompatibility with in-app dumps | keep the host-side script, or enable `list_db` deliberately |
| 5 | `action_backup_all()` searches with no filter, no per-record `active` | cannot pause a single configuration | delete it, or disable the cron |
| 6 | default `folder` sits inside `odoo-web-data` | dumps share a volume with the filestore **and** with `odoo-dev`, and are lost with the volume | bind-mount a host directory and point `folder` there |
| 7 | `sftp_password` stored in clear text | credential exposure to `base.group_erp_manager` readers | prefer `sftp_private_key`; restrict read access |
| 8 | dump runs inside the Odoo worker | memory / timeout pressure on a large DB during POS hours | schedule off-hours or stay with `pg_dump` outside the container |
| 9 | `zip` format pulls the whole filestore into the dump stream; `dump` format omits it | a `dump`-only configuration is not a complete restore point | always pair it with a filestore copy |
| 10 | three `_test_*` methods are not collected | failure paths untested | upstream patch |
| 11 | module excluded from `ruff.toml` and from `AGENTS.md` edit scope | defects cannot be fixed in place here | upstream first, or wrap in a local module |

---

## 16. Relationships to Other Modules

| Page | Relationship |
|---|---|
| [Runtime Deployment and Operational Resilience](../runtime_deployment_and_operational_resilience.md) | parent page: the installability verdict and the resilience story |
| [Runtime Deployment Configuration](runtime_deployment_configuration.md) | Docker Compose topology (where the module is mounted), the generated `odoo.conf` (`list_db`, `dbfilter`), the lint exclusion, and the production backup job `scripts/backup_odoo.sh` this add-on complements |
| [Operational Scripts](operational_scripts.md) | the Python tools that run inside the same containers; the pattern of keeping privileged or dependency-heavy work outside the Odoo process |
| [Auditlog Add-On](../audit_compliance_and_quality_assurance/auditlog_addon.md) | the supported mechanism for tracing changes — note `db.backup` activity is only in the chatter, not in `auditlog` |
| [QA and Audit](../audit_compliance_and_quality_assurance/qa_and_audit.md) | the verification harness; `auto_backup` has no Playwright spec (it is not installed) |
