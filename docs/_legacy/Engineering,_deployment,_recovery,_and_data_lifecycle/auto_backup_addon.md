# auto_backup addon — Database Auto-Backup

`extra-addons/auto_backup` is the **in-app database backup engine** of the UASTASI / La Recaída Odoo 20 stack. It provides a single configuration model (`db.backup`) that dumps the live PostgreSQL database (optionally including the filestore), writes the artifact either to a local folder or to a remote SFTP server, keeps a rolling retention window, and reports success/failure into the chatter of the configuration record.

It is the *application-level* counterpart of the host-level script `scripts/backup_odoo.sh` (see [container_deployment_and_bootstrap](container_deployment_and_bootstrap.md)); both mechanisms coexist and are documented side by side in the [deployment integration](#integration-with-the-deployment-stack) section below.

---

## 1. Module at a glance

| Aspect | Value |
| --- | --- |
| Technical name | `auto_backup` |
| Display name | *Database Auto-Backup* |
| Version / series | `20.0.1.0.0` (Odoo 20) |
| Publisher | OCA (`OCA/server-tools`), repackaged in `extra-addons/` |
| License | AGPL-3 |
| Category | Tools |
| Odoo dependencies | `mail` (chatter, subtypes, notifications) |
| Python dependencies | `paramiko<4.0.0`, `pysftp`, `cryptography` (declared in `__manifest__.py`) |
| Build backend | `whool` (`extra-addons/auto_backup/pyproject.toml`) |
| Primary model | `db.backup` (`mail.thread` mixin, `models/db_backup.py::DbBackup`) |
| Scheduled entry point | `ir.cron` "Backup Scheduler" → `model.action_backup_all()` |

Data files loaded by the manifest (`__manifest__.py`):

| File | Purpose |
| --- | --- |
| `data/ir_cron.xml` | Daily `ir.cron` (root user, 03:00 next day) calling `model.action_backup_all()`; `noupdate="1"` so admin tuning survives upgrades |
| `data/mail_message_subtype.xml` | `mail.message.subtype` records `mail_message_subtype_success` / `mail_message_subtype_failure` |
| `security/ir.access.csv` | `base.group_erp_manager` read on `db.backup`, `base.group_system` CRUD |
| `view/db_backup_view.xml` | Form/list/search views, menu under *Settings → Database Structure*, server action *Execute backup(s)* |

---

## 2. Architecture

```mermaid
flowchart TB
    subgraph Host["Host / repo"]
        SH["setup.sh"]
        ENV[".env"]
        SH --> ENV
        SH --> ODOOCONF["config/odoo.conf"]
        SH --> ENTRY["config/odoo-entrypoint.sh"]
        BASH_BK["scripts/backup_odoo.sh<br/>(host-level pg_dump + filestore tar)"]
    end

    subgraph Compose["docker-compose.yml"]
        DB["service db<br/>postgres:16<br/>volume odoo-db-data"]
        ODOO["service odoo<br/>odoo:20.0<br/>volume odoo-web-data"]
        PROXY["service proxy<br/>nginx TLS 8443"]
        VP["service virtual-printers"]
    end

    subgraph Addon["extra-addons/auto_backup (mounted at /mnt/extra-addons)"]
        MANIFEST["__manifest__.py<br/>depends: mail<br/>data: cron, subtypes, ACL, views"]
        MODEL["models/db_backup.py<br/>DbBackup (db.backup)"]
        DUMP["_dump_db()"]

        subgraph UI["UI / automation surface (view/db_backup_view.xml)"]
            CRON["ir.cron<br/>'Backup Scheduler'"]
            ACTION["ir.actions.server<br/>Execute backup(s)"]
            FORM["form button<br/>Execute backup"]
            SFTPBTN["form button<br/>Test SFTP Connection"]
        end
    end

    subgraph Targets["Backup destinations"]
        LOCAL["Local folder<br/>default: {data_dir}/backups/{dbname}"]
        SFTP["Remote SFTP server<br/>pysftp / paramiko"]
    end

    LOCAL --> VOLW["volume odoo-web-data<br/>(inside container)"]
    BASH_BK --> HOSTBK["/home/recaida/backups<br/>(host filesystem)"]
    BASH_BK --> ODOO
    BASH_BK --> DB

    ODOO --> MODEL
    ODOO --> DB
    PROXY --> ODOO
    ODOO --> ENV
    ODOO --> ENTRY
    ODOO --> ODOOCONF

    MANIFEST --> MODEL
    MANIFEST --> CRON
    MANIFEST --> ACTION
    CRON --> MODEL
    ACTION --> MODEL
    FORM --> MODEL
    SFTPBTN --> MODEL
    MODEL --> DUMP
    DUMP --> DB
    MODEL --> LOCAL
    MODEL --> SFTP
```

**Layering summary**

| Layer | Component | Responsibility |
| --- | --- | --- |
| Presentation | `view/db_backup_view.xml` | Configuration form, list, search, menu item, server action binding |
| Automation | `data/ir_cron.xml` | Once-per-day execution of every configured backup |
| Domain model | `models/db_backup.py::DbBackup` | Configuration, dump orchestration, retention, SFTP transport, logging |
| Infrastructure shim | `models/db_backup.py::_dump_db` | Abstracts the Odoo 20 database-dump API |
| Notification | `mail.thread` + `data/mail_message_subtype.xml` | Success/failure records in the record chatter |
| Security | `security/ir.access.csv` | Read for ERP managers, CRUD for system administrators |

---

## 3. The `db.backup` model

`DbBackup` inherits `mail.thread` and is registered as `db.backup`. Two declarative constraints guard the data (`models.Constraint`, the Odoo 19/20 replacement for `_sql_constraints`):

* `_name_unique` — `UNIQUE(name)`: *"Cannot duplicate a configuration."*
* `_days_to_keep_positive` — `CHECK(days_to_keep >= 0)`: retention can never be negative.

### 3.1 Field reference

| Field | Type | Default | Notes |
| --- | --- | --- | --- |
| `name` | Char (computed, stored) | — | Summary built from `folder` + `method` + SFTP coordinates |
| `folder` | Char, required | `_default_folder()` | Absolute destination path; for SFTP it is the remote path |
| `days_to_keep` | Integer, required | `0` | `0` disables automatic deletion |
| `method` | Selection | `local` | `local` (Local disk) or `sftp` (Remote SFTP server) |
| `backup_format` | Selection | `zip` | `zip` (includes filestore) or `dump` (`pg_dump` custom format, DB only) |
| `sftp_host` / `sftp_port` | Char / Integer | `22` | Remote host and SSH/SFTP port |
| `sftp_user` | Char | — | Remote user, **not** the Odoo user |
| `sftp_password` | Char | — | SSH password, or the passphrase when a key is used |
| `sftp_private_key` | Char | — | Path to a private key file readable by the Odoo user |

`_default_folder()` resolves to `{data_dir}/backups/{dbname}`, i.e. under `tools.config["data_dir"]` of the running server — in the container image that is `/var/lib/odoo/.local/share/Odoo/backups/odoo_pos`, which lives on the `odoo-web-data` Docker volume.

### 3.2 Name computation and validation

```mermaid
flowchart LR
    A["_compute_name()<br/>depends: folder, method, sftp_host, sftp_port, sftp_user"] --> B{"method == 'local'?"}
    B -->|yes| C["'&lt;folder&gt; @ localhost'"]
    B -->|no, sftp| D["'sftp://user@host:port&lt;folder&gt;'"]
    E["_check_folder()<br/>constrains: folder, method"] --> F{"local AND folder starts with filestore(dbname)?"}
    F -->|yes| G["ValidationError<br/>'Do not save backups on your filestore'"]
    F -->|no| H["OK"]
```

`_check_folder` is a **recursive-backup guard**: a local destination inside the instance filestore would archive the archives. Note the check is a plain `str.startswith` comparison against `tools.config.filestore(dbname)`.

---

## 4. Backup execution pipeline

`DbBackup.action_backup()` is the single orchestration routine. It is reached from three surfaces (form button, server action, cron via `action_backup_all()`), all of which funnel into the same method.

```mermaid
flowchart TB
    START["action_backup()"] --> LOCALPASS["Loop over records where method == 'local'"]
    LOCALPASS --> MKDIR["os.makedirs(folder, exist_ok=True)"]
    MKDIR --> CACHE{"A dump already cached<br/>in this run?"}
    CACHE -->|yes| COPY["shutil.copyfileobj<br/>reuse first local dump"]
    CACHE -->|no| DUMP1["_dump_db(dbname, destiny, backup_format)"]
    DUMP1 --> SETCACHE["backup = destiny.name"]
    COPY --> MARK1["successful |= rec"]
    SETCACHE --> MARK1
    MARK1 --> SFTPPASS["Loop over records where method == 'sftp'"]
    SFTPPASS --> DUMP2["_dump_db(dbname, None, backup_format)<br/>returns temp file"]
    DUMP2 --> CONN["sftp_connection() context"]
    CONN --> MD["remote.makedirs(folder)<br/>(ConnectionException logged)"]
    MD --> PUSH["remote.open(folder/filename, 'wb')<br/>shutil.copyfileobj"]
    PUSH --> MARK2["successful |= rec"]
    MARK2 --> CLEAN["successful.cleanup()"]
    CLEAN --> END["return None"]
```

Key behavioural details:

* **Local deduplication.** When several local configurations are processed in the same run, only the *first* triggers a dump; the rest copy the cached file. This keeps a multi-destination setup from dumping the database repeatedly.
* **Failure isolation.** Each record is wrapped in the `backup_log()` context manager, which swallows exceptions after logging them and posting to the chatter. A failure on one record does not abort the loop — and, because `successful |= rec` sits *inside* the `with` block, a record whose dump raised is **excluded from `cleanup()`**, so a broken backup never triggers deletion of good older files.
* **`action_backup_all()`** is `self.search([]).action_backup()` — it runs *every* `db.backup` record; there is no per-record "enabled" flag, so disabling a configuration means deleting it or changing the cron.

### 4.1 `_dump_db` — the Odoo 20 compatibility shim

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

Rationale (documented in the source): `odoo.service.db.dump_db` no longer exists in Odoo 20, and `odoo.modules.db.dump` only writes into an **existing file object**. The helper therefore accepts either a caller-provided stream (local path) or creates and rewinds a `TemporaryFile` (SFTP path). `with_filestore` is enabled only for the `zip` format, matching the field help text.

### 4.2 File naming and retention

`filename(when, ext="zip")` is a `@staticmethod` producing `{:%Y_%m_%d_%H_%M_%S}.{ext}`, where `ext` is normalised so that `zip` becomes `dump.zip` and `dump` stays `dump`. Names therefore look like `2024_05_31_03_00_02.dump.zip`.

Because the timestamp is zero-padded and fixed-width, **lexicographic ordering equals chronological ordering** — which `cleanup()` relies on when it compares `os.path.basename(name) < oldest`.

```mermaid
flowchart TB
    C0["cleanup()"] --> C1["now = datetime.now(timezone.utc)"]
    C1 --> C2["For each record with days_to_keep != 0<br/>wrapped in cleanup_log()"]
    C2 --> C3["oldest = filename(now - timedelta(days=days_to_keep), backup_format)"]
    C3 --> C4{"method"}
    C4 -->|local| C5["iglob(folder/*.dump.zip | *.dump)"]
    C5 --> C6["unlink names where basename < oldest"]
    C4 -->|sftp| C7["remote.listdir(folder)"]
    C7 --> C8["remote.unlink matching names where basename < oldest"]
    C6 --> C9["_logger.info success"]
    C8 --> C9
```

Retention notes:

* `days_to_keep = 0` short-circuits the whole loop (`filtered("days_to_keep")`).
* Only files whose extension matches the record's own `backup_format` are considered, so a folder shared by a `zip` job and a `dump` job does not cross-delete.
* The cutoff is computed at run time from *now*; deletion happens only for successful backups (see §4).

### 4.3 SFTP transport

`sftp_connection()` builds `pysftp.Connection(**params)` from `sftp_host`, `sftp_user`, `sftp_port`, then branches on the authentication mode:

```mermaid
flowchart LR
    A["sftp_connection()"] --> B["params: host, username, port"]
    B --> C{"sftp_private_key set?"}
    C -->|yes| D["private_key = sftp_private_key<br/>private_key_pass = sftp_password (if any)"]
    C -->|no| E["password = sftp_password"]
    D --> F["pysftp.Connection(**params)"]
    E --> F
```

`action_sftp_test_connection()` opens and closes the connection to validate credentials, returning a `display_notification` client action on success and raising `UserError("Connection Test Failed!")` for `pysftp.CredentialException`, `pysftp.ConnectionException` or `pysftp.SSHException`.

```mermaid
sequenceDiagram
    participant Admin as Odoo user (group_system)
    participant Rec as db.backup record
    participant Sftp as pysftp.Connection
    Admin->>Rec: action_sftp_test_connection()
    Rec->>Sftp: sftp_connection() opens tunnel
    alt credentials valid
        Sftp-->>Rec: connection OK
        Rec-->>Admin: client action display_notification "Connection Test Succeeded!"
    else pysftp credential/connection/SSH error
        Sftp-->>Rec: exception raised
        Rec-->>Admin: UserError "Connection Test Failed!"
    end
```

The Python dependency pin `paramiko<4.0.0` in `__manifest__.py` is load-bearing: `pysftp` 0.2.x is not compatible with paramiko 4, so the addon will fail to install on an image where pip resolves paramiko 4.

---

## 5. Scheduling and automation

```mermaid
sequenceDiagram
    participant Cron as ir.cron "Backup Scheduler"
    participant Model as db.backup (all records)
    participant Odoo as odoo.modules.db.dump
    participant FS as Local folder / SFTP server
    participant Chatter as mail.thread chatter
    Cron->>Model: model.action_backup_all()
    Model->>Model: search([]) -> action_backup()
    loop each local record
        Model->>Odoo: _dump_db(dbname, destiny, backup_format)
        Odoo-->>FS: dump written (reused for further local records)
        Model->>Chatter: message_post "Database backup succeeded."
    end
    loop each sftp record
        Model->>Odoo: _dump_db(dbname, None, backup_format)
        Model->>FS: upload via pysftp.open()
    end
    Model->>Model: cleanup() on successful records
```

* The cron record is `noupdate="1"`, created once with `user_id = base.user_root`, `interval_number = 1`, `interval_type = days`, `nextcall = tomorrow 03:00`. Administrators change frequency in *Settings → Technical → Automation → Scheduled Actions* (the form view's inline help documents exactly this path).
* Manual execution surfaces, all calling the same code:
  * Form header button **Execute backup** → `action_backup` on one record (`view/db_backup_view.xml`).
  * *More → Execute backup(s)* → `ir.actions.server` bound to `model_db_backup`, code `records.action_backup()` → selected records.
* Backup runs happen **inside the Odoo worker running the cron**; on large databases the dump competes with the same process budget (timeout/memory limits). This is called out in the upstream `readme/ROADMAP.md`, together with the reminder that running the dump outside the main instance is advisable for big databases.

---

## 6. Notification, logging and observability

Both context managers follow the same shape — log around the work, swallow the exception, notify through the chatter:

| Context manager | Success path | Failure path |
| --- | --- | --- |
| `backup_log()` | `_logger.info` + `message_post(body="Database backup succeeded.")` | `_logger.exception` + `message_post` with HTML-escaped traceback, `subtype_id = auto_backup.mail_message_subtype_failure` |
| `cleanup_log()` | `_logger.info` | `_logger.exception` + `message_post` with HTML-escaped traceback |

Resulting operator workflow: subscribe to the *Backup Failed* subtype on the configuration record (it is `default=True`) and Odoo's mail notification delivers the failure to followers — the mechanism described in the addon's usage notes.

---

## 7. Security model

| Access row (`security/ir.access.csv`) | Model | Group | Operations |
| --- | --- | --- | --- |
| `access_db_backup_read` | `db.backup` | `base.group_erp_manager` | `r` |
| `access_db_backup_write` | `db.backup` | `base.group_system` | `crud` |

Consequences for this deployment:

* Only **Settings administrators** (`base.group_system`) can create, run or edit backup configurations — consistent with the fact that executing a backup files a full database dump to a path of the admin's choosing.
* The `sftp_password` field is a plain stored `Char` (masked in the form view via `password="1"`); the secret is readable at the database level, so database-level access must be restricted and the field treated as sensitive.
* `sftp_private_key` is a **server-side filesystem path**, not an uploaded file — the Odoo user in the container must be able to read it, which requires a mounted secret volume.

---

## 8. Integration with the deployment stack

This addon only works because of how the stack is assembled; the relevant artifacts live outside the module.

```mermaid
flowchart LR
    subgraph Compose["docker-compose.yml"]
        ODOO["odoo service<br/>odoo:20.0"]
        DB["db service<br/>postgres:16"]
        VWEB["volume odoo-web-data<br/>-> /var/lib/odoo"]
        VDB["volume odoo-db-data"]
    end
    subgraph Mounts["Bind mounts"]
        ADDS["./extra-addons<br/>-> /mnt/extra-addons"]
        CONF["./config/odoo.conf<br/>-> /etc/odoo/odoo.conf (ro)"]
        ENTRY["./config/odoo-entrypoint.sh<br/>-> /odoo-entrypoint.sh (ro)"]
    end
    ADDS --> ODOO
    CONF --> ODOO
    ENTRY --> ODOO
    ODOO --> VWEB
    ODOO --> DB
    DB --> VDB
    VWEB --> BK["db.backup folder<br/>{data_dir}/backups/odoo_pos<br/>default local target"]
    BK -->|optional| SFTP["remote SFTP server"]
```

| Interaction point | Artifact | Effect on the addon |
| --- | --- | --- |
| Module discovery | `docker-compose.yml` mounts `./extra-addons:/mnt/extra-addons` for both `odoo` and `odoo-dev` | The addon is installable/upgradable without rebuilding the image |
| Addons path | `setup.sh` writes `addons_path = /mnt/extra-addons,...` into `config/odoo.conf` | `auto_backup` resolves as an OCA addon next to the `la_recaida_*` modules |
| Data directory | Default Odoo `data_dir` (`/var/lib/odoo/.local/share/Odoo`) inside `odoo-web-data` | The default backup folder is **on the container volume**, i.e. not off-host. Only the SFTP mode leaves the machine |
| Filestore guard | `_check_folder` compares against `tools.config.filestore(dbname)` | Prevents the classic "backup inside the filestore" recursion |
| Database list flag | `setup.sh` writes `list_db = ${ODOO_LIST_DB:-False}` | `readme/ROADMAP.md` warns that backups do not work with `list_db = False`; verify the manual run on a `list_db=False` instance, and temporarily export `ODOO_LIST_DB=True ./setup.sh` if the dump path refuses to run |
| Master password injection | `config/odoo-entrypoint.sh` copies `odoo.conf` to `/tmp/odoo.conf` (mode 600) and appends `admin_passwd` | The dump code path runs with the same restricted config; `ODOO_RC` points to the temp copy |
| Single database | `dbfilter = ^odoo_pos$` | `_default_folder()` and `self.env.cr.dbname` both resolve to `odoo_pos`, so backups are scoped to that database only |
| Closest relative | `scripts/backup_odoo.sh` | Independent, host-side mechanism (see below) |
| Dev instance | `odoo-dev` service with `--max-cron-threads=0` | Scheduled backups **never** fire in the dev instance; only manual execution through the UI |

### 8.1 Two independent backup paths

| | `auto_backup` (this addon) | `scripts/backup_odoo.sh` |
| --- | --- | --- |
| Runs in | Odoo worker (cron or UI action) | Host shell |
| Trigger | `ir.cron` daily 03:00, or *Execute backup* | Operator invocation / own scheduler |
| Method | `odoo.modules.db.dump` (+ filestore in `zip`) | `docker exec … pg_dump -Fc` + `tar` of the filestore |
| Destination | Container volume `odoo-web-data` (default) or SFTP | Host directory `BACKUP_DIR` (default `/home/recaida/backups`) |
| Retention | `days_to_keep` per record, name-based cutoff | `find -mtime +KEEP_DAYS -delete` (default 14 days) |
| Observability | Chatter message + subtype notification, `_logger` | stdout, plus `ir.config_parameter` `la_recaida.backup.last` |

Neither replaces the other: the addon gives in-app scheduling and off-host shipping, while the script leaves an artifact on the host filesystem that survives the Docker volumes. See [container_deployment_and_bootstrap](container_deployment_and_bootstrap.md) for the script's full behaviour.

---

## 9. Tests

`extra-addons/auto_backup/tests/test_db_backup.py` (`TestDbBackup(common.TransactionCase)`) exercises the model with mocked infrastructure:

* Helpers: `mock_assets()` patches `db`, `os` and `shutil` in the module namespace; `patch_filtered_sftp(record)` forces `filtered()` to return `([], [record])` so only the SFTP branch runs; `new_record(method=…)` creates a configuration.
* Covered: computed SFTP URI, filestore-folder rejection, SFTP test-connection success (`display_notification`) and failure, real local backup, local backup + retention cleanup (3-day-old file deleted with `days_to_keep = 1`), SFTP remote `open()` arguments, `action_backup_all()` search/return contract, both authentication modes of `sftp_connection()`, and `filename()` for `zip`/`dump`/default extensions.
* Test hygiene: `setUp` removes the default backup directory so runs do not pollute each other.
* Note that the tests below are **disabled by their leading underscore** and never execute in CI: `_test_action_sftp_test_connection_fail`, `_test_action_backup_sftp_mkdirs`, `_test_action_backup_sftp_mkdirs_conn_exception`.

---

## 10. Known limitations and maintenance notes

| # | Observation | Impact / action |
| --- | --- | --- |
| 1 | `cleanup_log()` references `self.env.ref("auto_backup.failure")`, but the XML id created by `data/mail_message_subtype.xml` is `auto_backup.mail_message_subtype_failure` | A cleanup failure raises inside the notification itself. Fix the xml id (or drop `subtype_id`) when maintaining the file |
| 2 | `readme/ROADMAP.md`: *"Backups won't work if `list_db=False` is configured"* | `setup.sh` defaults `list_db` to `False`. Validate the first manual backup and set `ODOO_LIST_DB=True` if the dump is refused |
| 3 | `readme/ROADMAP.md`: large databases may die on server settings | For a large `odoo_pos` database prefer `scripts/backup_odoo.sh` (out-of-process `pg_dump`) or raise the cron worker limits |
| 4 | Default target folder is inside the `odoo-web-data` volume | A lost volume loses the backups too. Configure an SFTP destination or keep the host-side script in the rotation |
| 5 | `action_backup_all()` searches `[]` (all records) | There is no "enabled" flag; delete obsolete configurations instead of deactivating them |
| 6 | `paramiko<4.0.0` pin plus `pysftp` | Installing the addon on an image with paramiko 4 breaks module load; keep the pin or migrate to paramiko directly |
| 7 | SFTP password stored as a plain `Char` | Restrict `db.backup` writes to `base.group_system` (already the case) and treat DB backups as confidential |
| 8 | `_dump_db` is a local shim for an internal Odoo API (`odoo.modules.db.dump`) | Re-validate it on every Odoo minor upgrade |
| 9 | Python dependencies are declared but not installed by the stack | The `odoo:20.0` image must already provide `paramiko`, `pysftp` and `cryptography`, otherwise `auto_backup` refuses to install |

---

## 11. Related documentation

* [Engineering, deployment, recovery, and data lifecycle](../Engineering,_deployment,_recovery,_and_data_lifecycle.md) — parent module page.
* [Container deployment and bootstrap](container_deployment_and_bootstrap.md) — `docker-compose.yml`, `setup.sh`, `odoo-entrypoint.sh`, `nginx.conf` and the complementary `scripts/backup_odoo.sh`.
* [Odoo operations and data scripts](odoo_operations_and_data_scripts.md) — operational scripts that manipulate the same `odoo_pos` database (sessions, inventory, product fixes) and are the kind of change that makes a fresh backup valuable.
* [Repository tooling and config](repository_tooling_and_config.md) — `ruff.toml`, `ty.toml`, `.omp/config.yml` and other tooling that lints/adds context for the addon's Python sources.
* [Audit capture, reporting, and compliance](../Audit_capture,_reporting,_and_compliance.md) — the `auditlog` and `la_recaida_audit` addons whose tables are part of what a `zip`/`dump` backup protects.
