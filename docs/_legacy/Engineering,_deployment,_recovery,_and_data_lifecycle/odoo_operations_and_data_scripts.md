# Odoo Operations and Data Scripts

Operational tooling for the **La Recaída Bar** Odoo 20 deployment: a set of
one-shot, idempotent scripts that run **inside `odoo shell`** against the
production/staging databases, plus a handful of host-level diagnostics.

These scripts are not part of the runtime request path. They are the "hands" of
the deployment: they seed the initial restaurant configuration, repair data
drift after module upgrades, backfill fields that migrations cannot fill, and
run pre-flight hardware/UI checks on the host. They exist because Odoo addons
alone cannot cover these cases:

* `post_init_hook` runs **only on install** in Odoo 20 (never on `-u`), so
  post-upgrade data state must be repaired by an external script.
* Some POS objects (floors, presets, sessions) can only be safely mutated while
  the point of sale is closed, a constraint that a script must enforce itself.
* Catalog and cost data is owned by the business owner (a CSV), not by code.

## Module layout

| Script | Kind | Scope |
| --- | --- | --- |
| `scripts/la_recaida_setup.py` | bootstrap | company, branding, menu, POS config, floor, tables |
| `scripts/la_recaida_setup_floors.py` | bootstrap | floor/table geometry, order presets, entry screen |
| `scripts/la_recaida_inventory_pilot.py` | bootstrap | bar/kitchen locations, ingredients, pilot recipes |
| `scripts/close_pos_session.py` | recovery | close an open POS session with a cash count |
| `scripts/cleanup_pos_session.py` | recovery | cancel draft orders and close one session by id |
| `scripts/backfill_employee_caps.py` | backfill | re-apply role capability presets to employees |
| `scripts/fix_auditlog_rules.py` | backfill | re-link POS auditlog rules to their xmlids |
| `scripts/fix_tip_product.py` | data fix | point `pos.config.tip_product_id` at the Tips variant |
| `scripts/load_product_costs.py` | data fix | load `standard_price` from CSV / published recipe |
| `scripts/tip_product_utils.py` | library | pure helpers to resolve the Tips template |
| `scripts/test_tip_product_utils.py` | tests | unit tests for the helpers (no Odoo needed) |
| `scripts/pos80_fase1.py` | host diagnostic | raw ESC/POS probe for the POS80 USB printer |
| `scripts/mcp_dsn.py` | host diagnostic | build the read-only PostgreSQL DSN for DBHub MCP |
| `scripts/ui_check.sh` | host diagnostic | CSS token/colour lint for the shared UI layer |

## Architecture overview

```mermaid
flowchart TD
    subgraph host["Host machine (repo checkout)"]
        OPS["odoo shell &lt; script.py"]:::cmd
        PY["python3 script.py"]:::cmd
        SH["bash scripts/ui_check.sh"]:::cmd
    end

    subgraph docker["docker-compose stack"]
        ODOO["odoo:20.0&#10;uastasi-odoo20"]:::svc
        DEV["odoo-dev&#10;odoo_pos_staging"]:::svc
        DB["postgres:16&#10;uastasi-odoo20-db"]:::svc
        VP["virtual-printers&#10;:9100-:9103"]:::svc
    end

    subgraph data["Odoo data model touched"]
        POSCFG["pos.config"]:::mdl
        POSSES["pos.session"]:::mdl
        PROD["product.template /&#10;product.product"]:::mdl
        RECIPE["lr.recipe / lr.recipe.version"]:::mdl
        EMP["hr.employee"]:::mdl
        AUD["auditlog.rule"]:::mdl
        FLOOR["restaurant.floor /&#10;restaurant.table / pos.preset"]:::mdl
    end

    OPS -->|"stdin redirect"| ODOO
    OPS -->|"staging target"| DEV
    ODOO --> DB
    DEV --> DB
    PY -->|"maintenance window"| DB
    MCP["DBHub MCP client"]:::ext -->|"DSN from scripts/mcp_dsn.py"| DB
    SH -->|"greps"| CSS["extra-addons/*/static/src/css/*.css"]:::mdl

    ODOO --> POSCFG
    ODOO --> POSSES
    ODOO --> PROD
    ODOO --> RECIPE
    ODOO --> EMP
    ODOO --> AUD
    ODOO --> FLOOR
    VP -.->|"print targets replaced by real HW"| HW["POS80 / ePOS printers"]:::ext

    classDef cmd fill:#1f6feb,stroke:#fff,color:#fff
    classDef svc fill:#0d9488,stroke:#fff,color:#fff
    classDef mdl fill:#6b7280,stroke:#fff,color:#fff
    classDef ext fill:#b45309,stroke:#fff,color:#fff
```

### Documentation map

| Sub-module page | Covers |
| --- | --- |
| [POS session recovery and backfills](odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_pos_session_recovery.md) | `close_pos_session.py`, `cleanup_pos_session.py`, `backfill_employee_caps.py`, `fix_auditlog_rules.py` |
| [La Recaída bootstrap](odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_la_recaida_bootstrap.md) | `la_recaida_setup.py`, `la_recaida_setup_floors.py`, `la_recaida_inventory_pilot.py` |
| [Catalog data maintenance](odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_catalog_data_maintenance.md) | `load_product_costs.py`, `fix_tip_product.py`, `tip_product_utils.py`, `test_tip_product_utils.py` |
| [Host diagnostics](odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_host_diagnostics.md) | `pos80_fase1.py`, `mcp_dsn.py`, `ui_check.sh` |

## Functionality by sub-module

### 1. POS session recovery and backfills

See [POS session recovery and backfills](odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_pos_session_recovery.md).

Session-level operations that unblock the point of sale without leaving
half-written accounting behind. Both session scripts go through
`pos.session.close_session_from_ui()` so Odoo still produces the closing
journal entry and the real cash difference — the scripts never force
`state = 'closed'`.

* `close_pos_session.py` — target a session by id (default: the single `opened`
  one), cancel its draft orders with a recorded reason, and close with
  `CASH_COUNTED` (defaults to the expected cash amount, i.e. difference 0).
  Read-only unless `CONFIRM_DESTRUCTIVE=1`.
* `cleanup_pos_session.py` — variant that derives the closing amounts from the
  session payments per payment method, then closes via the same API.
* `backfill_employee_caps.py` — replays
  `hr.employee._lr_backfill_role_presets()` because the addon's
  `post_init_hook` never runs on `-u`. Aborts when an affected
  `pos.session` is open unless `ALLOW_OPEN_SESSION=1`.
* `fix_auditlog_rules.py` — calls
  `auditlog.rule.lr_ensure_pos_audit_rules()` to bind POS audit rules to their
  xmlids, curing databases where the rule exists without an xmlid (which would
  break `-u la_recaida_pos_admin` on `auditlog_rule_model_uniq`).

### 2. La Recaída bootstrap

See [La Recaída bootstrap](odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_la_recaida_bootstrap.md).

The idempotent seed of the whole restaurant configuration, from a fresh
database to a working bar POS.

* `la_recaida_setup.py` — renames the company, forces `es_MX` + `MXN`, loads
  the logo, archives the demo catalog, creates the 4 POS categories and the 22
  menu products (tax-inclusive prices), wires cash/card payment methods,
  journals, the `La Recaída Bar` POS config, and 6 four-seat tables.
* `la_recaida_setup_floors.py` — the floor/preset model in isolation: a single
  `Salón Principal` floor plus three native Odoo 20 order presets
  (`Salón` / `Barra` / `Para llevar`) implemented as *floating orders*, and
  `default_screen = "register"` so the register (not the floor plan) is the
  entry screen. Floor mutations are deferred and reported as `PENDIENTE` while
  a session is open.
* `la_recaida_inventory_pilot.py` — creates the `Barra` / `Cocina` internal
  locations, 10 pilot ingredients with unit costs, converts the pilot sale
  products to non-storable (rule *D1*: the sold product is not tracked, the
  ingredients are), publishes their recipes, and enables
  `lr_inventory_enabled` on the POS config.

### 3. Catalog data maintenance

See [Catalog data maintenance](odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_catalog_data_maintenance.md).

* `load_product_costs.py` — resolves `standard_price` per menu product with a
  strict precedence: CSV (`COSTOS_CSV`, default `/tmp/costos_carta.csv`) →
  in-file `COSTOS` table → published recipe `cost_estimated` → *no data*. It
  never invents a cost and only replaces a differing existing cost when
  `OVERWRITE=1`. Tolerant CSV parsing (header aliases, optional `id` column,
  `$`/thousands separators, decimal comma, `#` comments).
* `fix_tip_product.py` — repairs `pos.config.tip_product_id`, which must point
  at the **variant** (`product.product`) of the active Tips template, never at a
  template id, and requires the tip product to carry no sale taxes. Creates a
  `Propina` service product (`default_code = TIPS`) if none exists. Aborts on
  open sessions unless `ALLOW_OPEN_SESSION=1`.
* `tip_product_utils.py` / `test_tip_product_utils.py` — Odoo-free helpers
  (`jsonb_names_match`, `pick_template`) that match against *any* translated
  value of the JSONB `name` column, and a preference order of
  active → company-specific → `default_code = TIPS` → lowest id, so the
  selection is deterministic and unit-testable outside Odoo.

### 4. Host diagnostics

See [Host diagnostics](odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_host_diagnostics.md).

These run on the host, not in Odoo.

* `pos80_fase1.py` — the "Phase 1" feasibility probe of the USB printer plan:
  it validates `/dev/usb/lp0` (or `/dev/lr-pos80`) — char device, `lp` group
  write permission, expected USB identity `0416:5011`, no other process holding
  the node, CUPS not polling it — then writes ESC/POS text, a raster pattern
  and a cash-drawer pulse straight to the kernel node, bypassing Odoo, Docker
  and CUPS. Exit codes `0` ok, `2` prerequisite failure, `3` write failure.
  The replacement path for real printers is documented in
  [POS hardware printing bridge](../Kitchen_fulfillment_and_peripheral_printing/pos_hardware_printing_bridge.md).
* `mcp_dsn.py` — emits a single-line `postgresql://…` DSN for the read-only
  DBHub MCP source declared in `.omp/dbhub.toml`, URL-encoding credentials read
  from `.env`; the DSN itself is never committed. See
  [repository tooling and config](repository_tooling_and_config.md).
* `ui_check.sh` — fails the build if a screen stylesheet reintroduces literal
  hex colours or redeclares `--lr-<screen>-*` variables outside `tokens.css`;
  `!important` usage is reported as an informational budget (target ≤ 150).

## Cross-cutting conventions

Every mutating script follows the same contract, which is what makes them safe
to run against production.

### Environment-variable contract

| Variable | Meaning | Used by |
| --- | --- | --- |
| `DRY_RUN=1` | report only, never write | setup, floors, costs, tip product, employee caps |
| `CONFIRM_DESTRUCTIVE=1` | required to write; scripts refuse otherwise | **all** mutating scripts |
| `ALLOW_OPEN_SESSION=1` | override the "no open POS session" guard | employee caps, tip product |
| `OVERWRITE=1` | allow replacing a differing existing cost | `load_product_costs.py` |
| `POS_SESSION_ID` / `SESSION_ID` | explicit session target | cleanup / close session |
| `CASH_COUNTED` | counted cash at close (default: expected) | `close_pos_session.py` |
| `COSTOS_CSV` | path to the owner-provided cost sheet | `load_product_costs.py` |

### Invocation pattern

```mermaid
sequenceDiagram
    participant Op as Operator
    participant DC as docker compose
    participant SH as odoo shell
    participant ORM as Odoo ORM
    participant DB as PostgreSQL

    Op->>DC: docker compose exec -e CONFIRM_DESTRUCTIVE=1 odoo odoo shell -d odoo_pos --no-http
    DC->>SH: attach stdin
    Op->>SH: redirect script via stdin, e.g. backfill_employee_caps.py
    SH->>SH: inject global env
    SH->>ORM: search guards (open sessions, configs)
    alt guard fails
        ORM-->>SH: open sessions found
        SH-->>Op: SystemExit (no mutation)
    else guard passes
        SH->>ORM: idempotent writes
        ORM->>DB: flush
        SH->>DB: env.cr.commit()
        SH-->>Op: per-row report + totals
    end
```

### Shared safety invariants

```mermaid
flowchart LR
    A["Start"] --> B{"DRY_RUN or&#10;CONFIRM_DESTRUCTIVE?"}
    B -->|"neither"| X["Abort: read-only, nothing written"]
    B -->|"DRY_RUN only"| C["Compute diff, print report"]
    B -->|"confirmed"| D{"Any open pos.session in scope?"}
    D -->|"yes, no ALLOW_OPEN_SESSION"| X2["Abort: close the till first"]
    D -->|"no"| E["Apply idempotent writes"]
    C --> R["Rollback / no commit"]
    E --> F["env.cr.commit()"]
    F --> G["Print summary"]
    R --> G
```

1. **Opt-in mutation** — nothing is written without `CONFIRM_DESTRUCTIVE=1`;
   `DRY_RUN=1` always prints the intended scope and rolls back / skips commit.
2. **ORM-only** — every write goes through the Odoo ORM
   (`env[model]`), so business logic, constraints and `auditlog` rule
   interception still fire. Direct SQL is used only for read-only lookups
   (`fix_tip_product.py` selects the Tips template).
3. **Idempotence** — scripts search before they create; running twice yields the
   same database state and never duplicates records.
4. **Session awareness** — scripts that touch POS configuration refuse to run
   while a `pos.session` in scope is open, because floor/table/preset changes
   are rejected or unsafe mid-service.
5. **Archive, do not delete** — demo data and floors with order history are
   archived (`active = False`) rather than removed, so reporting history is
   preserved.
6. **Never fabricate data** — `load_product_costs.py` reports `SIN DATO`
   instead of guessing; `close_pos_session.py` records the real cash
   difference instead of "balancing" it.

## Integration with the rest of the system

```mermaid
flowchart TD
    subgraph ops["odoo_operations_and_data_scripts"]
        BOOT["bootstrap scripts"]:::m
        FIX["recovery / backfill scripts"]:::m
        DATA["catalog data scripts"]:::m
        DIAG["host diagnostics"]:::m
    end

    DEP["container_deployment_and_bootstrap&#10;(docker-compose, entrypoint, backup)"]:::p
    TOOL["repository_tooling_and_config&#10;(.omp/dbhub.toml, ruff, ty)"]:::p
    EMP["la_recaida_employees_addon&#10;(_lr_backfill_role_presets)"]:::p
    ADM["la_recaida_pos_admin_addon&#10;(lr_ensure_pos_audit_rules)"]:::p
    STD["la_recaida_pos_standard_addon&#10;(TIPS default_code, tip product)"]:::p
    INV["la_recaida_inventory_addon&#10;(lr.recipe, lr_inventory_enabled)"]:::p
    CFG["la_recaida_pos_config_addon&#10;(pos.config / pos.session)"]:::p
    AUD["auditlog_addon&#10;(auditlog.rule)"]:::p
    BRD["la_recaida_branding_addon&#10;(branding.css, pos_shell.css)"]:::p
    HW["pos_hardware_printing_bridge&#10;(epos_usb_bridge, virtual_printers)"]:::p

    BOOT --> CFG
    BOOT --> INV
    BOOT --> BRD
    FIX --> EMP
    FIX --> ADM
    FIX --> AUD
    FIX --> CFG
    DATA --> STD
    DATA --> INV
    DATA --> CFG
    DIAG --> TOOL
    DIAG --> HW
    DIAG --> BRD
    ops -.->|"run via docker compose exec"| DEP

    classDef m fill:#1f6feb,stroke:#fff,color:#fff
    classDef p fill:#6b7280,stroke:#fff,color:#fff
```

* **Deployment** — the scripts are the post-deploy step of the procedure
  described in [container deployment and bootstrap](container_deployment_and_bootstrap.md);
  they are executed through `docker compose exec odoo odoo shell -d odoo_pos
  --no-http`, targeting the database wired up in `docker-compose.yml`.
* **Module hooks** — several scripts are thin, auditable wrappers around a
  model method defined in an addon (`_lr_backfill_role_presets`,
  `lr_ensure_pos_audit_rules`, `_lr_published_version_for`), so the manual route
  and the automated (`post_init_hook` / data `<function>`) route stay
  equivalent.
* **Audit trail** — because writes go through the ORM, the
  [auditlog addon](../Audit_capture,_reporting,_and_compliance/auditlog_addon.md)
  rules patched by `fix_auditlog_rules.py` observe them.
* **Branding** — `ui_check.sh` guards the stylesheets owned by
  [la_recaida_branding_addon](../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md).
* **Tooling** — `.omp/dbhub.toml` expects the DSN produced by `mcp_dsn.py`;
  see [repository tooling and config](repository_tooling_and_config.md).

## Limitations and gotchas

* `post_init_hook` does **not** run on module upgrade in Odoo 20 — after any
  `-u` affecting employees, audit rules or inventory sequences, the matching
  backfill script must be run explicitly.
* `la_recaida_setup.py` rewrites the company record, the whole catalog and the
  POS config; never run it against a database with real sales that should be
  preserved. It refuses to run when the target config has an open session.
* `la_recaida_setup.py` archives every product template except Tips; if a
  future module depends on demo data, that step must be revisited.
* `la_recaida_setup_floors.py` deletes floors without order history — capture a
  backup first ([container deployment and bootstrap](container_deployment_and_bootstrap.md)
  documents `scripts/backup_odoo.sh`).
* `close_pos_session.py` cancels **draft** orders only; paid/done orders are
  left untouched by design.
* `load_product_costs.py` refuses to write anything if the CSV contains a
  product that does not exist as an active POS product, to catch naming typos.
* `pos80_fase1.py` writes to a kernel device node and must run as a user in the
  `lp` group with CUPS stopped; it is a feasibility probe, not the production
  printing path.
* `mcp_dsn.py` prints credentials to stdout — do not log or paste the output.
* `ui_check.sh` only inspects the explicitly listed screen stylesheets plus the
  `--lr-*` variable namespace; new CSS files must be added to the `screens`
  array to be covered.
