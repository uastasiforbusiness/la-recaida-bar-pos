# La Recaída Bootstrap & Backfill Scripts

This module groups the **one-shot, in-database bootstrap and backfill scripts** that turn a fresh or
partially configured Odoo 20 database into the *La Recaída Bar* restaurant‑bar POS tenant, and then
keep that configuration converged after module upgrades.

All six scripts in this module share the same operating contract:

- They are **not** standalone programs. They are plain Python files executed inside
  `odoo shell`, which injects the `env` global (`env = cast(Any, globals().get("env"))`) before
  running the file.
- They are **ORM-only** (invariant *I20*): no raw SQL, so field-level constraints, guards, computed
  fields, i18n and access rules all behave exactly as they do in the application.
- They are **idempotent**: re-running them converges the database to the same desired state instead
  of duplicating products, tables, recipes or locations.
- They are **fail-closed on destructive operations**: without an explicit `DRY_RUN=1` or
  `CONFIRM_DESTRUCTIVE=1` environment variable the script raises `SystemExit` and mutates nothing.

For the broader operational-script inventory see
[operational_scripts.md](../operational_scripts.md); for the surrounding deployment topology see
[runtime_deployment_configuration.md](../runtime_deployment_configuration.md).

---

## 1. Module composition

| Script | Role | Gate | Writes |
|---|---|---|---|
| `scripts/la_recaida_setup.py` | Full tenant bootstrap: company identity, language, currency, logo, menu catalogue, POS categories, payment methods, journals, POS config, main floor + 6 tables | `CONFIRM_DESTRUCTIVE=1` / `DRY_RUN=1` | Yes (`env.cr.commit()`) |
| `scripts/la_recaida_setup_floors.py` | Converges floor/table topology and the Odoo 20 service presets (`Salón`, `Barra`, `Para llevar`) | `CONFIRM_DESTRUCTIVE=1` / `DRY_RUN=1` | Yes; `DRY_RUN` writes then `rollback()` |
| `scripts/la_recaida_inventory_pilot.py` | Loads the recipe-based inventory pilot: locations, ingredients, published recipes, POS inventory flags | `CONFIRM_DESTRUCTIVE=1` | Yes |
| `scripts/load_product_costs.py` | Backfills `standard_price` of menu products from CSV → declared table → published recipe | `CONFIRM_DESTRUCTIVE=1` / `DRY_RUN=1` | Yes (optional `OVERWRITE=1`) |
| `scripts/backfill_employee_caps.py` | Re-applies POS role capability presets after an `-u` upgrade | `CONFIRM_DESTRUCTIVE=1` / `DRY_RUN=1` | Yes (optional `ALLOW_OPEN_SESSION=1`) |
| `scripts/mcp_dsn.py` | Builds the read-only PostgreSQL DSN consumed by the DBHub MCP server | — (host-side CLI, not `odoo shell`) | No (prints one line) |

---

## 2. Architecture and component relationships

```mermaid
flowchart TB
    subgraph host["Operator workstation"]
        ENVFILE[".env (POSTGRES_USER / POSTGRES_PASSWORD)"]
        CSV["scripts/costos_carta.csv (optional)"]
        MCP["mcp_dsn.py"]
    end

    subgraph container["odoo:20.0 container (uastasi-odoo20)"]
        SHELL["odoo shell -d odoo_pos --no-http"]
        S1["la_recaida_setup.py"]
        S2["la_recaida_setup_floors.py"]
        S3["la_recaida_inventory_pilot.py"]
        S4["load_product_costs.py"]
        S5["backfill_employee_caps.py"]
    end

    subgraph models["Odoo models touched (ORM only)"]
        RES["res.company / res.partner / res.lang / res.currency"]
        PROD["product.template / product.product"]
        POSS["pos.config / pos.payment.method / pos.preset / pos.category"]
        REST["restaurant.floor / restaurant.table"]
        ACC["account.journal"]
        INV["stock.location / stock.warehouse / lr.recipe / lr.recipe.version"]
        HR["hr.employee (role capability presets)"]
    end

    DBHUB["DBHub MCP (readonly=true, max_rows=200)"]
    PG[("PostgreSQL 16: odoo_pos")]

    ENVFILE --> MCP
    MCP -->|"postgresql://...@db:5432/odoo_pos"| DBHUB
    DBHUB -->|execute_sql readonly| PG

    SHELL --> S1 --> RES
    S1 --> PROD
    S1 --> POSS
    S1 --> ACC
    S1 --> REST

    SHELL --> S2 --> REST
    S2 --> POSS
    S2 --> PROD

    CSV --> S4
    SHELL --> S3 --> INV
    S3 --> PROD
    S3 --> POSS

    SHELL --> S4 --> PROD
    S4 --> INV

    SHELL --> S5 --> HR
    S5 --> POSS

    RES --> PG
    PROD --> PG
    POSS --> PG
    REST --> PG
    ACC --> PG
    INV --> PG
    HR --> PG
```

### Dependency on other modules

```mermaid
flowchart LR
    BOOT["operational_scripts_recaida_bootstrap_and_backfill"]
    BRAND["la_recaida_branding_addon"]
    EMP["la_recaida_employees_addon"]
    INVADDON["la_recaida_inventory_addon"]
    POSCFG["la_recaida_pos_config_addon"]
    CFG["runtime_deployment_configuration"]

    BOOT -->|"logo.png fallback, receipt/floor conventions"| BRAND
    BOOT -->|"hr.employee._lr_backfill_role_presets"| EMP
    BOOT -->|"lr.recipe publish + cost_estimated, lr_inventory_* config fields"| INVADDON
    BOOT -->|"pos.config presets, default_screen"| POSCFG
    BOOT -->|"docker compose mounts, .env, odoo shell access"| CFG
```

- The employee backfill delegates the entire role/ preset matrix to
  `hr.employee._lr_backfill_role_presets()` — see
  [employee_master_and_access.md](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon/employee_master_and_access.md)
  and [pos_employee_operations.md](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon/pos_employee_operations.md).
- The inventory pilot relies on `lr.recipe` / `lr.recipe.version.action_publish()` semantics — see
  [recipe_consumption_and_stock_integration.md](../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/recipe_consumption_and_stock_integration.md)
  and [inventory_control_and_availability.md](../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/inventory_control_and_availability.md).
- Floor/preset convergence targets `pos.preset`, `default_screen` and `use_presets`, owned by the
  POS configuration add‑on — see
  [la_recaida_pos_config_addon.md](../../pos_administration_and_configuration/la_recaida_pos_config_addon.md).

---

## 3. Execution model

### 3.1 How the scripts are invoked

The scripts are piped into `odoo shell`. Inside the `odoo` service of `docker-compose.yml`
(`uastasi-odoo20`, image `odoo:20.0`, database `odoo_pos`, `dbfilter = ^odoo_pos$` per `setup.sh`):

```bash
# run INSIDE the odoo container, from the repo root
DRY_RUN=1 odoo shell -d odoo_pos --no-http < scripts/la_recaida_setup_floors.py
CONFIRM_DESTRUCTIVE=1 odoo shell -d odoo_pos --no-http < scripts/la_recaida_setup_floors.py
```

`--no-http` keeps the shell from starting an HTTP server; the `<` redirect makes `odoo shell`
execute the file with `env` already in `globals()`.

> **Mount note.** `docker-compose.yml` mounts `./extra-addons` into `/mnt/extra-addons` and only the
> single file `./scripts/virtual_printers.py` under `/scripts`. `scripts/` itself is **not** mounted,
> which is why `load_product_costs.py` documents copying its CSV with
> `docker compose cp scripts/costos_carta.csv odoo:/tmp/costos_carta.csv` (default `COSTOS_CSV`
> is `/tmp/costos_carta.csv`).

### 3.2 Common gating contract

```mermaid
flowchart TD
    A["script file piped into odoo shell"] --> B{"DRY_RUN=1 ?"}
    B -->|yes| C["audit mode: print plan, no persistent writes"]
    B -->|no| D{"CONFIRM_DESTRUCTIVE=1 ?"}
    D -->|no| E["SystemExit: read-only, pass DRY_RUN=1 or CONFIRM_DESTRUCTIVE=1"]
    D -->|yes| F{"open POS session blocks this operation?"}
    F -->|"setup.py: yes"| G["SystemExit: close the session first"]
    F -->|"floors: partial"| H["apply presets, mark floor steps PENDIENTE"]
    F -->|"caps: yes, unless ALLOW_OPEN_SESSION=1"| I["SystemExit: open sessions listed"]
    F -->|no| J["apply changes by ORM"]
    C --> K["print detail / resumen"]
    H --> K
    J --> L["env.cr.commit() then print RESÚMEN"]
    L --> K
```

| Variable | Meaning | Scripts |
|---|---|---|
| `DRY_RUN=1` | Audit only. In `la_recaida_setup.py` it aborts before any write; in `la_recaida_setup_floors.py` it writes and then `env.cr.rollback()` | setup, setup_floors, load_product_costs, backfill_employee_caps |
| `CONFIRM_DESTRUCTIVE=1` | Authorises writes | all except `mcp_dsn.py` |
| `OVERWRITE=1` | Allow replacing an existing `standard_price` that differs from the computed one | `load_product_costs.py` |
| `ALLOW_OPEN_SESSION=1` | Accept the risk of applying capability presets while a POS session is open | `backfill_employee_caps.py` |
| `COSTOS_CSV` | Path of the cost CSV inside the container (default `/tmp/costos_carta.csv`) | `load_product_costs.py` |

A gated script exits through `SystemExit`, which bubbles out of `odoo shell` and stops the pipeline —
this is the intended "abort loudly" behaviour, not a crash.

---

## 4. Bootstrap runbook

The scripts are designed to be run **in this order** after the add‑ons are installed. Each step is
safe to repeat.

```mermaid
flowchart LR
    S0["docker compose up -d<br/>install -i modules"] --> S1
    S1["1) la_recaida_setup.py"] --> S2["2) la_recaida_setup_floors.py"]
    S2 --> S3["3) la_recaida_inventory_pilot.py"]
    S3 --> S4["4) load_product_costs.py"]
    S4 --> S5["5) backfill_employee_caps.py"]
    S5 --> S6["6) mcp_dsn.py (per workstation)"]
```

**Why this order matters**

1. `la_recaida_setup.py` renames the company, archives the demo catalogue and creates the menu
   products and the `La Recaída Bar` POS config. It also sets `floor_ids` to *every active floor*
   (`active_floors | floor`) — the pruning to a single floor happens in step 2.
2. `la_recaida_setup_floors.py` deletes/archives every floor that is not `Salón Principal`, creates
   the three presets and forces `default_screen = "register"` (menu-first entry).
3. `la_recaida_inventory_pilot.py` requires the menu products to exist (it looks them up by
   `name` + `available_in_pos = True`) and flips the five pilot products to non-storable so a recipe
   can be published (rule *D1*).
4. `load_product_costs.py` reads the **published** recipe cost (`lr.recipe.version.cost_estimated`),
   so it must run after the pilot has published recipes.
5. `backfill_employee_caps.py` is only meaningful once employees have been assigned a POS role.

---

## 5. `la_recaida_setup.py` — tenant bootstrap

**Purpose.** Configure Odoo as the *La Recaída Bar* restaurant‑bar POS. Idempotent: never duplicates
products or tables; **archives, never deletes**, demo data so order history is preserved.

**What it converges**

| Area | Operation |
|---|---|
| Company | `res.company` + `res.partner` renamed to `La Recaída Bar`; country → `MX`; language → `es_MX` (activated if needed, applied to the company partner and every user of the company); currency → `MXN` (activated if needed) |
| Logo | Base64 load from `/tmp/la-recaida-logo.jpg`, falling back to `/mnt/extra-addons/la_recaida_branding/static/src/img/logo.png`; written to `company.logo` and `partner.image_1920` |
| Demo POS | Non-closed sessions of *other* configs are closed via `session.close_session_from_ui({})` after cancelling draft orders; failure aborts instead of forcing `state='closed'` (which would leave a session without its closing move) |
| Demo configs | Every other `pos.config` of the company is archived |
| Catalogue | All demo `product.template`s archived **except** the `Tips` service product; `available_in_pos` is deliberately left untouched to avoid Odoo's combo/`available_in_pos` conflict |
| Menu | 23 products across `Cervezas` (8), `Medios Litros` (5), `Litros` (5), `Alimentos` (5); `is_storable=True` (quants are required by auto‑86 and inventory adjustments), `pos_sequence` in steps of 10, `type="consu"`, sale tax attached |
| Tax | Company `account_sale_tax_id` forced to `price_include_override = "tax_included"` so the menu price is the final price; `Tips` carries no taxes |
| Payments | `Efectivo` (cash) + `Tarjeta` (bank) kept/created, all other methods archived; cash journal renamed `Caja La Recaída` |
| Journals | `POSS` / `POSC` looked up **by code only** (never "the only journal of this type") and created if missing; `journal_id` / `closing_journal_id` of the config must be `type = "sale"` in Odoo 20 |
| POS config | `iface_tax_included="total"`, `module_pos_restaurant=True`, `limit_categories` + `iface_available_categ_ids`, `iface_group_by_categ`, `iface_tipproduct` + `tip_product_id` → **variant** id of `Tips`, receipt header/footer, `custom_logo` |
| Floor/table | Ensures floor `Salón Principal` (`texture-wood-v`) and 6 tables (4 seats, 90×90, laid out in a 3×2 grid) |

**Guards**

- `DRY_RUN=1` prints the scope (open sessions count, POS configs, active company products) and exits
  **before** any write — no rollback needed.
- Without `DRY_RUN`/`CONFIRM_DESTRUCTIVE` the script exits immediately.
- If an open (non-closed) session exists on the target config, the script aborts.
- Closing demo sessions is best-effort but never fakes state: a failure raises `SystemExit` asking the
  operator to close the session from the POS and re-run.

---

## 6. `la_recaida_setup_floors.py` — floor, service preset and entry screen

**Desired operating model**

- **Salón**: the only floor with tables (6 × 4 seats), rendered by `pos_restaurant`.
- **Barra / Para llevar**: never a floor or a table. They are *floating orders* (tableless orders with
  a name) selected through native Odoo 20 **presets** (`identification = "name"`), which allows
  several named open tickets simultaneously and keeps them distinguishable in orders and reports.
- **Menu first**: `default_screen = "register"`, so the register opens on the product grid and the
  Salón becomes a context module.

```mermaid
flowchart TD
    A["start"] --> B{"DRY_RUN or CONFIRM_DESTRUCTIVE?"}
    B -->|no| Z["SystemExit: read-only"]
    B -->|yes| C["resolve pos.config 'La Recaída Bar'"]
    C -->|missing| Z2["SystemExit: config not found"]
    C --> D["detect open sessions -> warn"]
    D --> E["ensure floor 'Salón Principal' + 6 tables"]
    E --> F{"floor changes allowed (no open session)?"}
    F -->|no| G["append to pending"]
    F -->|yes| H["apply"]
    E --> I["stale floors: orders exist?"]
    I -->|yes| J["archive floor + its tables"]
    I -->|no| K["unlink tables then floor"]
    J --> L{"open session?"}
    K --> L
    L -->|yes| G
    L -->|no| H
    H --> M["upsert presets Salón / Barra / Para llevar<br/>rename aliases Dine In / Takeout<br/>force name in every active language"]
    G --> M
    M --> N["pos.config: use_presets, default_preset_id=Salón,<br/>available_preset_ids, default_screen=register"]
    N --> O{"DRY_RUN?"}
    O -->|yes| P["env.cr.rollback()"]
    O -->|no| Q["env.cr.commit()"]
```

**Notable implementation details**

- **Pending list.** Odoo refuses to (de)activate, link or unlink floors while the register has an open
  session. Those steps are appended to `pending`, printed as `PENDIENTE (cerrar la caja y repetir)`,
  and applied on the next run with the session closed. Presets *do* apply hot (visible after a
  register reload).
- **Safe deletion.** Stale floors are snapshotted (`id`, `name`, table count) *before* any `unlink`,
  because unlinking invalidates the recordset. A floor with `pos.order` history is archived instead of
  deleted; a floor without history has its tables unlinked then is unlinked.
- **Layout preservation.** `table_layout()` builds a 16‑char uuid + geometry; existing tables keep
  their layout, only missing ones get a generated plan.
- **Preset names are business labels**, not translatable terms: the name is re‑written in every active
  language (`res.lang` active codes) so a Spanish register does not show stale translations such as
  *"Comer en el local"*.
- **`DRY_RUN` is a real dry run**: writes happen and are then rolled back, so the printed summary
  reflects exactly what a confirmed run would produce.

---

## 7. `la_recaida_inventory_pilot.py` — recipe inventory pilot

Loads the recipe-driven inventory pilot into an existing database. Only
`CONFIRM_DESTRUCTIVE=1` gates it (there is no dry-run mode).

```mermaid
flowchart LR
    A["resolve company + pos.config<br/>(id 2 or first of company)"] --> B["warehouse.lot_stock_id"]
    B --> C["ensure_location Barra / Cocina"]
    C --> D["ensure_ingredient x10<br/>default_code LR-PILOT-*, is_storable=True, sale_ok=False"]
    D --> E["pilot_sale_product(name)<br/>is_storable=False (rule D1)"]
    E --> F["ensure_recipe(product, lines)<br/>draft version: unlink lines, recreate, action_publish()"]
    F --> G["config.write: lr_inventory_enabled=True,<br/>lr_bar_location_id, lr_kitchen_location_id,<br/>lr_shortage_policy='allow_warn'"]
    G --> H["env.cr.commit()"]
```

- **Ingredients** (UoM‑typed, costed): beer (`ml`), lime/salt/beef/cheese/lettuce/salmon/butter (`g`),
  bun/tortilla (`unit`).
- **Recipes** for five menu items: `Chelada Litro` (900 ml beer + 25 g lime + 2 g salt),
  `Chelada Medio` (450/15/1), `Hamburguesa` (150 g beef with 5 % `waste_pc`, bun, cheese, lettuce),
  `Quesadilla` (tortilla + 50 g cheese), `Salmón` (180 g salmon + lime + butter).
- **Idempotency and the recipe state machine.** If a *published* version already exists the script
  prints `= <product>: publicada` and skips it — published versions are immutable
  (`LrRecipeVersion.write/unlink` reject edits; `LrRecipeLine._lr_require_draft` rejects line
  changes), so the recipe is never rewritten in place. Otherwise it reuses the draft version,
  unlinks and recreates its lines, then calls `action_publish()`.
- **Rule D1.** Sold products are converted to non-storable before publishing, because
  `action_publish()` refuses products with inventory tracking (with `pos_stock`, a storable product
  would be counted twice: once by stock and once by the recipe) and because the ingredient-level
  deduction *is* the tracking model for these items. Note this inverts the default from
  `la_recaida_setup.py`, which creates the menu as storable — the pilot deliberately overrides it for
  the five piloted items.
- `lr_shortage_policy = "allow_warn"` keeps negative stock permitted with a warning instead of
  blocking service.

---

## 8. `load_product_costs.py` — cost backfill

Fills `standard_price` on menu products (`available_in_pos = True`, `active`, non-service,
single-variant) from the first available source. **It never invents a cost.**

```mermaid
flowchart TD
    A["product.template<br/>available_in_pos, active, type != service"] --> D{"template.id in CSV by id?"}
    D -->|yes| R1["source = csv"]
    D -->|no| E{"normalised name in CSV?"}
    E -->|yes| R1
    E -->|no| F{"name in COSTOS dict (non-None)?"}
    F -->|yes| R2["source = declarado"]
    F -->|no| G["lr.recipe._lr_published_version_for<br/>-> version.cost_estimated"]
    G -->|found| R3["source = receta"]
    G -->|none| R4["source = sin dato -> report only, no write"]
    R1 --> H{"current == target (0.01 tolerance)?"}
    R2 --> H
    R3 --> H
    H -->|yes| OK["action = OK"]
    H -->|"current set and OVERWRITE!=1"| DIFF["action = DIFIERE (report, use OVERWRITE=1)"]
    H -->|"no current cost"| W["action = ESCRIBIR"]
    OK --> Z["write standard_price via product.product.sudo()<br/>then env.cr.commit()"]
    W --> Z
```

**CSV contract** (`COSTOS_CSV`, default `/tmp/costos_carta.csv`)

- Required columns: a product column (`producto` and equivalents) and a cost column
  (`costo`/`cost`/`costo_unitario`/`standard_price`/`precio_costo`).
- Optional `id` column (`id`/`product_id`/`template_id`) for when the POS name differs from the
  printed menu name — matched by `product.template` id first.
- Tolerated: UTF‑8 BOM, `#` comment lines, blank lines, `$`, spaces, thousands separators and
  **decimal commas** (`36,76`, which must be quoted in CSV).
- Rejected, with a per-row error message and a global `SystemExit` before any write: unquoted decimal
  commas (detected as extra fields), negative costs, non-numeric ids/costs, missing headers.
- Name matching normalises case, accents and punctuation (`_norm`), so `Salmón` and `salmon` match.
- On a confirmed run, any CSV product that does not exist on the POS menu aborts the whole run
  (typically a typo); in dry-run it is only a warning.
- The in-file `COSTOS` table is intentionally all-`None` for now: the 17 menu costs are expected to
  arrive through the CSV, and the dict exists so a value can be pinned in code if ever needed.

**Why no session guard:** cost is internal data for margin and valuation; it does not change sale
prices nor affect an open session, so the script deliberately runs without checking open sessions.

**Coupling:** the `receta` source is `lr.recipe.version.cost_estimated`, which already applies
`waste_pc` and UoM conversion (`LrRecipeLine._lr_stock_qty` → `cost_estimated`). That is the same
number the margin fields (`margin`, `margin_pc`) on `lr.recipe` display, so the cost backfill and the
inventory margin report always agree.

---

## 9. `backfill_employee_caps.py` — post-upgrade capability presets

**Why it exists.** In Odoo 20 `post_init_hook` runs **only on install**; a `-u` upgrade does not call
it (`odoo/modules/loading.py`, `update_operation == 'install'`). After an upgrade, employees that
already have a POS role would keep the capability flags at their default. This script re-applies the
role presets.

```mermaid
sequenceDiagram
    participant Op as Operator
    participant Sh as odoo shell
    participant Sc as backfill_employee_caps.py
    participant Emp as hr.employee
    participant Sess as pos.session

    Op->>Sh: DRY_RUN=1 odoo shell -d odoo_pos --no-http < script
    Sh->>Sc: execute with env injected
    Sc->>Sc: require DRY_RUN or CONFIRM_DESTRUCTIVE
    Sc->>Sess: search opened sessions of configs with module_pos_hr
    Sess-->>Sc: list (abort unless ALLOW_OPEN_SESSION=1)
    Sc->>Emp: _lr_backfill_role_presets(dry_run=DRY_RUN or not CONFIRMED)
    Emp-->>Sc: detail: config_id, employee_id, role, changed[]
    Sc->>Op: print "AJUSTAR/OK" lines + totals
    alt CONFIRMED and not DRY_RUN
        Sc->>Sh: env.cr.commit()
        Sc->>Op: "Backfill aplicado y confirmado."
    else
        Sc->>Op: "DRY_RUN: no se escribio nada."
    end
```

- **Scope** is delegated: `_lr_backfill_role_presets()` walks every `pos.config` with
  `module_pos_hr = True`, unions the four role lists, resolves the effective role with the same
  precedence as `_lr_role_map` (`manager` by POS-manager group > `supervised` > `cashier` >
  `restrictive` > `manager` by list), skips `role == "none"`, and writes only the fields that differ.
  The preset matrix itself (5 % discount cap for cashiers, blind close only for managers, etc.) lives
  in `hr.employee._lr_role_preset()` and is documented in
  [employee_master_and_access.md](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon/employee_master_and_access.md).
- **Open-session guard.** Applying presets while a session is open does not corrupt data, but the
  operational rule is not to touch production during service; the script aborts and lists the session
  names unless `ALLOW_OPEN_SESSION=1`.
- **Fail-safe hook.** The install hook swallows any exception (logging a line pointing at this
  script), so a broken preset never breaks an installation; this script is the recovery path.

---

## 10. `mcp_dsn.py` — read-only DSN for the DB MCP

A host-side helper, not part of the `odoo shell` family. It reads `POSTGRES_USER` /
`POSTGRES_PASSWORD` from the repo `.env` (falling back to the process environment), URL-encodes both
with `urllib.parse.quote(..., safe="")`, and prints exactly one line:

```
postgresql://<user>:<password>@db:5432/odoo_pos
```

- It never prints user or password separately, so the secret stays out of logs; `raise SystemExit`
  when `POSTGRES_PASSWORD` is absent.
- The DSN feeds `DSN` in `.omp/dbhub.toml`, which wires DBHub to source `odoo_pos` with
  `execute_sql readonly = true` and `max_rows = 200` — the MCP cannot write.
- `.env` itself is generated with random secrets by `setup.sh` (`POSTGRES_PASSWORD`,
  `ODOO_MASTER_PASSWORD`) and `chmod 600`, so the DSN is per-installation.

---

## 11. Safety, idempotency and failure modes

| Risk | Mitigation in the scripts |
|---|---|
| Accidental write to production | `DRY_RUN` / `CONFIRM_DESTRUCTIVE` gates on every script; a missing gate raises `SystemExit` |
| Running during service | `la_recaida_setup.py` aborts on an open session of the target config; `backfill_employee_caps.py` aborts on any open session unless `ALLOW_OPEN_SESSION=1`; `la_recaida_setup_floors.py` defers floor mutations to `pending` |
| Duplicated rows on re-run | `search(... limit=1)` before every `create` (products, categories, locations, ingredients, recipes, tables, presets, payment methods, journals, `pos.device` sequence) |
| Destroying history | Demo data is archived, never deleted; floors with orders are archived; published recipes are never edited; closed POS sessions are never forced to `closed` manually |
| Silent cost overwrite | `DIFIERE` blocking plus `OVERWRITE=1` opt-in; `standard_price` written with `.sudo()` only for `ESCRIBIR` rows |
| Typos in the cost CSV | Any unmatched CSV product aborts a confirmed run before writing |
| Editing an immutable recipe | `LrRecipeVersion` / `LrRecipeLine` constraints; the pilot only touches draft versions and calls `action_publish()` |
| Partial state after an error | `env.cr.commit()` is the last statement of each script; an exception leaves the transaction uncommitted |
| Secrets in output | `mcp_dsn.py` prints a single encoded DSN line; no other script prints credentials |

**Verification after any run**

```bash
# no open sessions on the target config
odoo shell -d odoo_pos --no-http <<'PY'
env["pos.session"].search_count([("state","!=","closed")])
PY
```

Then, from the POS: reload the register (presets and `default_screen` are hot-loaded), confirm the
menu shows 23 products with IVA included, that the Salón floor draws 6 tables, and — if the pilot was
loaded — that the five recipe items deduct ingredients on preparation.

---

## 12. Related documentation

- Parent module: [operational_scripts.md](../operational_scripts.md)
- Sibling modules:
  [operational_scripts_pos_data_and_session_fixes.md](operational_scripts_pos_data_and_session_fixes.md),
  [operational_scripts_virtual_printers.md](operational_scripts_virtual_printers.md),
  [operational_scripts_epos_usb_bridge.md](operational_scripts_epos_usb_bridge.md)
- Deployment topology, mounts and `.env`: [runtime_deployment_configuration.md](../runtime_deployment_configuration.md)
- Backup/restore companion: `scripts/backup_odoo.sh` and the
  [auto_backup_addon.md](../auto_backup_addon.md)
- Backed-up / bootstrapped business logic:
  [la_recaida_employees_addon](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md),
  [la_recaida_inventory_addon](../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon.md),
  [la_recaida_pos_config_addon](../../pos_administration_and_configuration/la_recaida_pos_config_addon.md),
  [la_recaida_branding_addon](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md)
