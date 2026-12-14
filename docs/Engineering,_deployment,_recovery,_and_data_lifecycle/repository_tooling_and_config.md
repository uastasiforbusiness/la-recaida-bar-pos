# Repository Tooling and Config

Developer-facing configuration layer of the **UASTASI / La Recaída Bar Odoo 20 POS** repository: the files that configure how the code is *linted*, *type-checked*, *inspected by AI agents*, and how structured *audit findings* are tracked in the tree. Nothing here is loaded by Odoo at runtime — these files govern the developer workflow and the automated assistant toolchain that surrounds the addons.

> Parent module: [Engineering, deployment, recovery, and data lifecycle](../Engineering,_deployment,_recovery,_and_data_lifecycle.md)
> Sibling modules: [Container deployment and bootstrap](container_deployment_and_bootstrap.md) · [Auto backup addon](auto_backup_addon.md) · [Odoo operations and data scripts](odoo_operations_and_data_scripts.md)

---

## 1. Purpose and Scope

The repository is an Odoo 20 deployment containing nine custom addons plus operational scripts and QA specs. That mix of Python (Odoo models), JavaScript (OWL/point-of-sale patches), CSS, Bash and YAML needs a small, opinionated tooling baseline so that:

| Concern | Enforcement mechanism | File |
| --- | --- | --- |
| Python correctness (syntax, unused imports, real bugs) | `ruff` lint | `ruff.toml` |
| Python type checking without false positives from container-only imports | `ty` | `ty.toml` |
| Agent / MCP server surface (context budget) | Agent runtime config | `.omp/config.yml` |
| Read-only SQL inspection of the POS database | DBHub MCP server | `.omp/dbhub.toml` |
| Consumption of code-audit results | Structured findings backlog | `audit_findings.json` |

Deliberately **out of scope** of this module (documented elsewhere):

* Container topology, entrypoint, nginx TLS, backups, DB fetch → [Container deployment and bootstrap](container_deployment_and_bootstrap.md)
* Addon-level build manifests (`extra-addons/*/pyproject.toml`) → each addon page, e.g. [auto_backup addon](auto_backup_addon.md)
* Playwright QA harness (`qa/package.json`) → [web dark mode addon](../User_experience,_branding,_and_administrative_interfaces/web_dark_mode_addon.md)
* CSS token guard (`scripts/ui_check.sh`) → [Odoo operations and data scripts](odoo_operations_and_data_scripts.md)

---

## 2. Architecture Overview

```mermaid
flowchart TB
    subgraph dev["Developer / CI host"]
        DEV["Developer"]
        RUFF["ruff (lint)"]
        TY["ty (type check)"]
        UICHK["scripts/ui_check.sh (CSS guard)"]
    end

    subgraph agent["AI agent runtime (.omp)"]
        CFG[".omp/config.yml<br/>allowedServers + memory backend"]
        MCPC["MCP client"]
    end

    subgraph mcpservers["Allowed MCP servers"]
        CG["codegraph<br/>code navigation"]
        DBH["dbhub (odoo-db)<br/>read-only SQL"]
        PW["playwright<br/>browser automation"]
    end

    subgraph target["Repository under analysis"]
        ADDONS["extra-addons/*"]
        SCRIPTS["scripts/*"]
        FIND["audit_findings.json"]
    end

    PG[("PostgreSQL odoo_pos")]

    DEV --> RUFF
    DEV --> TY
    DEV --> UICHK
    RUFF --> ADDONS
    TY --> ADDONS
    UICHK --> ADDONS

    DEV --> CFG
    CFG --> MCPC
    MCPC --> CG
    MCPC --> DBH
    MCPC --> PW
    CG --> ADDONS
    CG --> SCRIPTS
    DBH -->|"DSN env var, execute_sql readonly"| PG
    PW -->|"E2E specs"| ADDONS
    CG --> FIND
```

The agent runtime is intentionally narrow. `.omp/config.yml` allowlists exactly three MCP servers so that unrelated servers shipped by other agent installations (for example `context7`, `deepwiki`, `rea`) are **not** loaded, keeping the agent's tool/context surface small and predictable.

---

## 3. Configuration File Catalog

| File | Kind | Owner section | Key effect |
| --- | --- | --- | --- |
| `.omp/config.yml` | Agent runtime config | Agent tooling | Restricts MCP server allowlist; sets local memory backend |
| `.omp/dbhub.toml` | MCP server config | Agent tooling | Single read-only SQL source, 200-row cap |
| `ruff.toml` | Linter config | Python quality | Lints `py312` + repo scripts, excludes third-party addons |
| `ty.toml` | Type-checker config | Python quality | Silences `import-not-found` (Odoo lives in the container) |
| `audit_findings.json` | Data artifact | Audit backlog | 18 prioritized, machine-readable findings for KDS / split-check code |

---

## 4. Python Quality Tooling

### 4.1 `ruff.toml` — lint configuration

```toml
target-version = "py312"
line-length = 120

exclude = [
  "extra-addons/auditlog",
  "extra-addons/auto_backup",
  "extra-addons/web_dark_mode",
  "extra-addons/web_responsive",
]

[lint]
select = ["E4", "E7", "E9", "F", "B"]
ignore = ["B904", "E741"]

[lint.per-file-ignores]
"**/__init__.py" = ["F401"]
"**/__manifest__.py" = ["B018"]
```

**Design decisions**

* **Rule selection is bug-focused, not stylistic.** Only `E4` (imports), `E7`, `E9` (syntax), `F` (pyflakes) and `B` (flake8-bugbear) are enabled — no `E1`/`E2`/`E3`/`E5` whitespace line-length pedantry. `line-length = 120` is therefore effectively informational.
* **Third-party addons are excluded.** `auditlog`, `auto_backup`, `web_dark_mode` and `web_responsive` are vendored OCA/community modules; they carry their own `pyproject.toml` (build backend `whool`, see e.g. `extra-addons/auditlog/pyproject.toml`) and their upstream style is not ours to reformat. Only the nine `la_recaida_*` addons and `scripts/` are linted.
* **Two Odoo-specific ignores.**
  * `B904` — Odoo input errors are translated with `UserError` without the `from err` chaining that bugbear prefers.
  * `E741` — `l` is the conventional name for a line/record in Odoo domains and lambdas (`lambda l: ...`).
* **Two per-file ignores.**
  * `F401` in `**/__init__.py` — Odoo addons re-export models from `__init__.py` by design.
  * `B018` in `**/__manifest__.py` — manifests are module-level dict literals (a "useless expression" for bugbear, the actual artifact for Odoo).

### 4.2 `ty.toml` — type-checker configuration

```toml
[rules]
import-not-found = "ignore"
```

Odoo itself is **not** importable from the host Python interpreter (it lives in the `odoo:20.0` container at `/usr/lib/python3/dist-packages/odoo`). Without this rule every model file (`from odoo import models, fields, api`) would report an unresolved import and drown the real findings. A single rule keeps the checker useful while the code is analysed outside the container.

### 4.3 Quality Gate Flow

```mermaid
flowchart LR
    A["git working tree"] --> B{"Path under exclude?"}
    B -->|"yes: auditlog, auto_backup,<br/>web_dark_mode, web_responsive"| SKIP["ruff skips file"]
    B -->|"no: la_recaida_* addons, scripts/"| C["ruff select E4,E7,E9,F,B"]
    C --> D{"__init__.py or<br/>__manifest__.py?"}
    D -->|"yes"| E["apply per-file-ignores<br/>F401 / B018"]
    D -->|"no"| F["all selected rules apply"]
    E --> G["findings"]
    F --> G

    H["git working tree"] --> I["ty type check"]
    I --> J["import-not-found ignored<br/>(odoo/container imports)"]
    J --> G
    G --> K{"blocks merge?"}
    K -->|"real errors: syntax, F, B"| L["fix required"]
    K -->|"style only"| M["not reported at all"]
```

**Extension guidance**

* Add a new *vendored* addon directory to `exclude` rather than nitpicking upstream code.
* Add a new `la_recaida_*` addon: nothing to do — it is linted automatically.
* Prefer widening `select` with a B/F/E9 rule over adding a formatter; the repo intentionally has no auto-format step.

---

## 5. Agent and MCP Tooling

### 5.1 `.omp/config.yml`

```yaml
mcp:
  allowedServers:
    - codegraph
    - odoo-db
    - playwright

memory:
  backend: local
```

| Key | Value | Rationale |
| --- | --- | --- |
| `mcp.allowedServers` | `codegraph`, `odoo-db`, `playwright` | Hard allowlist. Blocks servers auto-registered by other agent profiles on the same machine, capping prompt/context consumption. |
| `memory.backend` | `local` | Agent memory stays on the workstation; no remote store, no secrets leaving the host. |

### 5.2 `.omp/dbhub.toml`

```toml
[[sources]]
id = "odoo_pos"
dsn = "${DSN}"

[[tools]]
name = "execute_sql"
source = "odoo_pos"
readonly = true
max_rows = 200
```

Three safety properties are encoded directly in this file:

1. **No credential in version control.** The DSN comes from the `DSN` environment variable (injected by `.omp/mcp.json`, which is intentionally *not* committed). Substituting a literal DSN here would leak database credentials into git.
2. **Strictly read-only.** `readonly = true` on the only exposed tool prevents an agent from mutating production data while investigating, which matters because the source id `odoo_pos` is the **production** database (the staging database `odoo_pos_staging` is served by the `odoo-dev` container, see [container deployment and bootstrap](container_deployment_and_bootstrap.md)).
3. **Bounded result size.** `max_rows = 200` keeps query output from flooding the agent context window.

The DSN for an exploratory session can be produced with the helper [`scripts/mcp_dsn.py`](odoo_operations_and_data_scripts.md) (its `main` builds a PostgreSQL DSN), so the connection string never has to be typed or pasted by hand.

### 5.3 Agent Data Flow

```mermaid
sequenceDiagram
    participant Dev as Developer
    participant Agent as Agent runtime
    participant Cfg as .omp/config.yml
    participant Cg as codegraph MCP
    participant Db as odoo-db (dbhub) MCP
    participant Pg as PostgreSQL odoo_pos
    participant Pw as playwright MCP

    Dev->>Agent: open repository task
    Agent->>Cfg: load allowedServers
    Cfg-->>Agent: codegraph, odoo-db, playwright
    Note over Agent: other servers (context7, deepwiki, rea) not loaded
    Agent->>Cg: navigate addon structure, find symbols
    Cg-->>Agent: file/line references
    Agent->>Db: execute_sql (readonly, max_rows 200)
    Db->>Pg: SELECT ... via DSN from env
    Pg-->>Db: rows (<= 200)
    Db-->>Agent: result set
    Agent->>Pw: drive the POS UI in a browser
    Pw-->>Agent: screenshots, DOM state
    Agent-->>Dev: grounded answer + file citations
```

---

## 6. `audit_findings.json` — Audit Backlog Artifact

`audit_findings.json` is a **machine-readable findings backlog** produced by a code audit of the kitchen-display and split-check subsystems. It is a flat JSON array; every entry follows the same schema:

| Field | Type | Meaning |
| --- | --- | --- |
| `title` | string | One-line defect summary |
| `body` | string | Analysis: symptom, root cause, code excerpt references, and the invariant or test involved |
| `priority` | int (1–3) | 1 = correctness/data loss, 2 = security/consistency, 3 = hygiene/observability |
| `confidence` | float (0–1) | Auditor's confidence in the finding |
| `file_path` | string | Repository-relative path of the offending file |
| `line_start`, `line_end` | int | Line span of the offending code |

### 6.1 Distribution

```mermaid
pie showData
    title Findings by priority (18 total)
    "P1 correctness / data loss" : 5
    "P2 security / consistency" : 8
    "P3 hygiene / observability" : 5
```

| Target area | File referenced | Findings |
| --- | --- | --- |
| KDS ticket/cuenta HTTP controller | `extra-addons/la_recaida_kds/controllers/kds.py` | 3 |
| Kitchen printing | `extra-addons/la_recaida_kds/models/kds_printer.py` | 3 |
| KDS line/order models | `pos_order_line.py`, `pos_order.py`, `restaurant_order_course.py` | 6 |
| Split / combine check | `extra-addons/la_recaida_pos_ops/models/split_check.py` | 4 |
| KDS test coverage | `extra-addons/la_recaida_kds/tests/test_kds.py` | 1 |
| **Total** | | **18** |

### 6.2 Highest-priority themes

1. **Ticket content loss on split checks** (P1, `confidence` 0.9): child checks carry their own `general_customer_note`, but `_kds_ticket_html` / `kds_data` only surface the *first* order's note, and `_ticket_bytes` never prints an order-level note at all. The pre-cuenta endpoint has the same blind spot for tables with several checks.
2. **Silent ticket loss on printer failure** (P1, `confidence` 1.0): `kds_printer._queue_ticket` dispatches through a `cr.postcommit` hook into a daemon thread with a 3-second timeout, no retry, no dead-letter persistence and no staff alert — an offline printer simply swallows the ticket.
3. **Board/paid state contradiction** (P1/P2, `confidence` 0.95): `_kds_visible` accepts any `order.state != "cancel"`, so `paid`/`done` children linger on the board — a documented conflict with invariant **I13** ("paid/delivered lines leave the board"), and the existing test asserts the contradicting behaviour.
4. **Non-idempotent course fire** (P1/P2, `confidence` 0.8): `restaurant_order_course.write` checks `not course.fired` then writes — a check-then-act race, aggravated by the lack of an idempotency key for client retries.
5. **SSRF via printer configuration** (P2, `confidence` 0.9): `kds.printer` accepts arbitrary `ip`/`port` and `print_test` opens raw TCP sockets, allowing a POS manager to probe internal endpoints (cloud metadata, localhost services).
6. **Missing per-order authorization** (P2, `confidence` 0.85): `/kds/ticket` and `/kds/cuenta` only verify `group_pos_user`, not access to the specific `order_id`.
7. **Split-check state leakage** (P2, `confidence` 0.85–0.9): combine/undo cancel the source order *after* moving lines, so the cancellation cascade stamps `lr_kds_event = "cancel"` on lines that now belong to the target order; and `lr_split_apply` omits `lr_kds_event` when copying a line during a partial split.

### 6.3 Lifecycle

```mermaid
flowchart LR
    AUDIT["code audit run"] --> JSON["audit_findings.json"]
    JSON --> TRIAGE["triage by priority"]
    TRIAGE -->|"P1"| FIX1["fix + add regression test"]
    TRIAGE -->|"P2"| FIX2["fix, validate security impact"]
    TRIAGE -->|"P3"| BACKLOG["backlog / test hardening"]
    FIX1 --> VERIF["verify against module documentation"]
    FIX2 --> VERIF
    BACKLOG --> VERIF
    VERIF --> REMOVE["prune resolved entry from JSON"]
```

The file is a **working artifact, not a delivery record**: an entry should be deleted once the referenced code is fixed, so the file reflects the *open* risk surface of the kitchen-printing path.

---

## 7. Component Interaction and Dependencies

```mermaid
flowchart TB
    subgraph thismod["repository_tooling_and_config (this page)"]
        RUFFTOML["ruff.toml"]
        TYTOML["ty.toml"]
        OMPCFG[".omp/config.yml"]
        DBHUB[".omp/dbhub.toml"]
        FINDINGS["audit_findings.json"]
    end

    subgraph siblings["Sibling pages"]
        DEPLOY["container_deployment_and_bootstrap"]
        BACKUP["auto_backup_addon"]
        SCRIPTSOP["odoo_operations_and_data_scripts"]
    end

    subgraph elsewhere["Other modules referenced by tooling"]
        KDS["Kitchen_fulfillment_and_peripheral_printing<br/>la_recaida_kds_addon"]
        BRIDGE["pos_hardware_printing_bridge"]
        OPS["Restaurant_POS_configuration_and_service_operations<br/>la_recaida_pos_ops_addon"]
        UX["User_experience,_branding,_and_administrative_interfaces"]
    end

    RUFFTOML -->|"excludes vendored addons"| BACKUP
    TYTOML -->|"Odoo imports live in container"| DEPLOY
    DBHUB -->|"read-only DSN to production DB"| DEPLOY
    OMPCFG -->|"playwright server"| UX
    FINDINGS -->|"kds.py, kds_printer.py,<br/>pos_order_line.py, pos_order.py,<br/>restaurant_order_course.py"| KDS
    FINDINGS -->|"split_check.py"| OPS
    FINDINGS -->|"ticket printing, printer health"| BRIDGE
    FINDINGS -->|"DSN helper scripts/mcp_dsn.py"| SCRIPTSOP
```

### 7.1 Dependency table

| This module's file | Depends on | Direction |
| --- | --- | --- |
| `ruff.toml` | Directory layout of `extra-addons/` (which addons are vendored) | Reads the addon tree documented in [Container deployment and bootstrap](container_deployment_and_bootstrap.md) |
| `ty.toml` | Odoo runtime location inside the `odoo:20.0` image | Runtime fact from the container |
| `.omp/dbhub.toml` | `DSN` environment variable injected by an unversioned `.omp/mcp.json`; PostgreSQL credentials generated by `setup.sh` | Secret provisioned by [Container deployment and bootstrap](container_deployment_and_bootstrap.md) |
| `.omp/config.yml` | The set of MCP servers installed on the developer machine | Local machine state |
| `audit_findings.json` | Concrete code in the KDS and POS-ops addons | Points *into* [la_recaida_kds addon](../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md) and [la_recaida_pos_ops addon](../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon.md) |

No runtime code in any addon reads these files, so editing them can never change POS behaviour — they only affect developer tooling, agent behaviour, and the audit backlog.

---

## 8. Operational Notes

### 8.1 Adding an MCP server

1. Register the server in the unversioned `.omp/mcp.json` (which supplies secrets such as `DSN`).
2. Add its ID to `mcp.allowedServers` in `.omp/config.yml`; without this step the server will not be loaded.
3. Keep the allowlist minimal — every additional server consumes context budget.

### 8.2 Connecting the read-only database tool

```bash
# 1. Produce the DSN (helper builds it from the same env as docker compose)
export DSN="postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@127.0.0.1:5432/odoo_pos"

# 2. Confirm the port mapping exists (db is only published via the odoo service /
#    network in docker-compose.yml — use a tunnel or container exec if needed)
docker compose exec db pg_isready -U "${POSTGRES_USER}"

# 3. Never write the DSN into .omp/dbhub.toml
```

### 8.3 Running the quality gates locally

```bash
ruff check .            # uses ruff.toml at repo root
ty check                # uses ty.toml; import-not-found is ignored
bash scripts/ui_check.sh   # CSS/token guard (see odoo_operations_and_data_scripts)
```

### 8.4 Common pitfalls

* **Adding a vendored addon without extending `ruff.toml`'s `exclude`** produces a wave of `F401`/`B018` noise from upstream code; add it to `exclude` first.
* **Removing `import-not-found = "ignore"` from `ty.toml`** floods every Odoo model with unresolved-import errors.
* **Hard-coding a DSN in `.omp/dbhub.toml`** leaks production credentials into git and, once committed, into history.
* **Dropping `readonly = true`** from the `execute_sql` tool turns an investigative assistant into a write path against the production database.
* **Leaving resolved items in `audit_findings.json`** misleads the next audit pass into re-investigating fixed code.

---

## 9. Cross-references

* [Engineering, deployment, recovery, and data lifecycle](../Engineering,_deployment,_recovery,_and_data_lifecycle.md) — parent module
* [Container deployment and bootstrap](container_deployment_and_bootstrap.md) — `setup.sh` secret generation, `docker-compose.yml` services, the `odoo-dev` staging instance, nginx TLS
* [Auto backup addon](auto_backup_addon.md) — the vendored `auto_backup` module excluded from linting
* [Odoo operations and data scripts](odoo_operations_and_data_scripts.md) — `scripts/ui_check.sh` CSS guard, `scripts/mcp_dsn.py` DSN helper
* [la_recaida_kds addon](../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md) — `kds.py`, `kds_printer.py`, `pos_order_line.py`, `pos_order.py`, `restaurant_order_course.py` (audit targets)
* [pos hardware printing bridge](../Kitchen_fulfillment_and_peripheral_printing/pos_hardware_printing_bridge.md) — virtual printers and ePOS bridge referenced by the printing findings
* [la_recaida_pos_ops addon](../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon.md) — `split_check.py` (audit target)
* [Audit capture, reporting, and compliance](../Audit_capture,_reporting,_and_compliance.md) — runtime audit model, distinct from this static audit backlog
