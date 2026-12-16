# La Recaída Bootstrap Scripts (Store Setup, Floors/Presets, Inventory Pilot)

This module groups the three **`odoo shell` bootstrap scripts** that turn a stock Odoo 20 database into the *La Recaída Bar* operating model. They are one-shot, idempotent provisioning tools: they write company identity, the drink/food catalog, the POS configuration, the floor/table/preset layout, and the inventory pilot (ingredients + published recipes).

| File | Purpose | Gate | Commits | Re-runnable |
|---|---|---|---|---|
| [`scripts/la_recaida_setup.py`](../../../../scripts/la_recaida_setup.py) | Company, language, currency, logo, catalog, taxes, payment methods, journals, POS config, receipts, "Salón Principal" floor | `DRY_RUN=1` (report only) or `CONFIRM_DESTRUCTIVE=1` | Yes (`env.cr.commit()`) | Yes, archives instead of deleting |
| [`scripts/la_recaida_setup_floors.py`](../../../../scripts/la_recaida_setup_floors.py) | Single service floor + 6 tables, stale-floor cleanup, service presets (`Salón` / `Barra` / `Para llevar`), `default_screen = "register"` | `DRY_RUN=1` (rollback) or `CONFIRM_DESTRUCTIVE=1` | Yes, unless `DRY_RUN` | Yes (defers floor changes while a session is open) |
| [`scripts/la_recaida_inventory_pilot.py`](../../../../scripts/la_recaida_inventory_pilot.py) | Bar/kitchen stock locations, 10 ingredients, 5 published recipes, inventory switches on `pos.config` | `CONFIRM_DESTRUCTIVE=1` only (no dry run) | Yes (`env.cr.commit()`) | Yes, never republishes a published recipe |

> These files are **operational tooling, not addon code**: they live outside `extra-addons/`, are never imported by Odoo, and are piped into a running container (`docker compose exec odoo odoo shell -d odoo_pos --no-http < scripts/<file>.py`). Every effect is delegated to the ORM — the scripts carry no business logic of their own.
>
> See the parent page [Odoo operations and data scripts](../odoo_operations_and_data_scripts.md) for the shared execution doctrine and the full script catalogue, and [container deployment and bootstrap](../container_deployment_and_bootstrap.md) for how the container, `odoo.conf` (`dbfilter = ^odoo_pos$`), and the `./extra-addons` mount are set up.

---

## 1. Why these scripts exist

A freshly provisioned or restored database contains the Odoo demo data: a generic company, demo products with combos, several POS configs, default floors (`Dine In` / `Takeout` presets, tables named "Table 1…"), no receipts branding, and no inventory model. The bar cannot open on that state. The scripts encode the desired end state so it can be **reproduced on a new host, on staging (`odoo_pos_staging`), or after a backup restore** — see [auto_backup addon](../auto_backup_addon.md) and [container deployment and bootstrap](../container_deployment_and_bootstrap.md).

```mermaid
flowchart TD
    A["Fresh / restored database: demo company, demo products, demo POS configs, no floors, no recipes"] --> B["la_recaida_setup.py"]
    B --> C["Company = 'La Recaída Bar', es_MX, MXN, logo, catalog of 23 menu items, tips product, cash/card methods, journals POSS/POSC, one POS config"]
    C --> D["la_recaida_setup_floors.py"]
    D --> E["One floor 'Salón Principal' with 6 tables, presets Salón / Barra / Para llevar, default screen = register"]
    E --> F["la_recaida_inventory_pilot.py"]
    F --> G["Barra + Cocina locations, 10 ingredients, 5 published recipes, lr_inventory_enabled = True"]
    G --> H["Operable bar: menu, tables, floating orders, recipe-driven stock"]
```

Design constraints that shaped all three files:

- **Archive, don't delete.** `la_recaida_setup.py` archives demo products and POS configs (`active = False`) and closes demo sessions through `close_session_from_ui({})` instead of forcing `state = "closed"`, explicitly to preserve order history and the closing journal entry / invoicing chain.
- **Never guess a journal.** Journals are identified by code (`POSS`, `POSC`) or created fresh; the script deliberately does **not** rename "the only bank journal" it finds.
- **One commit per run.** Each script performs a single `env.cr.commit()` at the very end, so a mid-run `SystemExit` leaves the database untouched (except `setup_floors.py`'s explicit rollback on `DRY_RUN`).

---

## 2. Architecture and component relationships

```mermaid
flowchart LR
    subgraph host["Operator workstation"]
        OP["Operator"]
        ENV[".env / docker compose"]
    end

    subgraph shell["odoo shell process (--no-http)"]
        S1["la_recaida_setup.py"]
        S2["la_recaida_setup_floors.py"]
        S3["la_recaida_inventory_pilot.py"]
        G1{"CONFIRM_DESTRUCTIVE=1 / DRY_RUN=1"}
    end

    subgraph orm["ORM, in-process"]
        CO["res.company / res.partner / res.lang / res.currency"]
        PT["product.template / product.product"]
        CA["pos.category / pos.config / pos.payment.method"]
        AC["account.journal / ir.sequence"]
        RF["restaurant.floor / restaurant.table / pos.preset"]
        PS["pos.session / pos.order"]
        INV["stock.location / stock.warehouse"]
        RC["lr.recipe / lr.recipe.version / lr.recipe.line"]
        CR["env.cr.commit()"]
    end

    OP --> ENV --> S1
    OP --> S2
    OP --> S3
    S1 --> G1
    S2 --> G1
    S3 --> G1
    S1 --> CO
    S1 --> PT
    S1 --> CA
    S1 --> AC
    S1 --> RF
    S1 --> PS
    S2 --> RF
    S2 --> PS
    S2 --> CA
    S3 --> INV
    S3 --> RC
    S3 --> PT
    S3 --> CA
    S1 --> CR
    S2 --> CR
    S3 --> CR
```

```mermaid
sequenceDiagram
    participant Op as Operator
    participant Sh as odoo shell
    participant ORM as env (ORM)
    participant DB as PostgreSQL
    participant POS as POS config

    Op->>Sh: DRY_RUN=1 odoo shell -d odoo_pos --no-http < scripts/la_recaida_setup.py
    Sh->>ORM: env = cast(Any, globals().get("env"))
    ORM->>DB: read company, open sessions, POS configs, product counts
    Sh-->>Op: DRY RUN report + SystemExit(0), nothing written
    Op->>Sh: CONFIRM_DESTRUCTIVE=1 odoo shell -d odoo_pos --no-http < scripts/la_recaida_setup.py
    ORM->>DB: guard: is there an open session on the target config then abort if so
    ORM->>DB: company, lang, currency, logo
    ORM->>DB: close demo sessions via close_session_from_ui({})
    ORM->>DB: archive demo products, POS configs and POS categories
    ORM->>DB: create/refresh menu products, taxes, payment methods, journals
    ORM->>POS: write POS config, floor_ids, tip_product_id, receipts
    ORM->>DB: env.cr.commit()
    Sh-->>Op: RESULT SUMMARY (config id, counts, language, currency)
```

### Dependency map

| Depends on | Where it is used | Documented in |
|---|---|---|
| `product.template.is_storable` semantics | `setup.py` creates menu items **storable**; `inventory_pilot.py` flips pilot items to non-storable (rule D1) | [inventory recipes, catalog and units](../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/inventory_recipes_catalog_and_units.md) |
| `lr.recipe`, `lr.recipe.version.action_publish()`, `lr.recipe.line` | `inventory_pilot.py` builds and publishes the 5 pilot recipes | [inventory recipes, catalog and units](../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/inventory_recipes_catalog_and_units.md) |
| `pos.config.lr_inventory_enabled`, `lr_bar_location_id`, `lr_kitchen_location_id`, `lr_shortage_policy` | `inventory_pilot.py` enables recipe inventory | [POS inventory integration](../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/pos_inventory_integration.md) |
| `product.template.lr_min_stock`, `lr_86_manual`, `available_in_pos`, `pos.config.lr_auto_86` | automatic 86 flow the pilot products must stay compatible with | [POS admin backend models](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_backend_models.md) |
| `pos.config.iface_tipproduct`, `tip_product_id` and the `TIPS` product convention | `setup.py` writes a `Tips` product and wires the tip flow | [POS standard addon](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_standard_addon.md), [catalog data maintenance](odoo_operations_and_data_scripts_catalog_data_maintenance.md) |
| `pos.preset`, `use_presets`, `available_preset_ids`, `default_screen` (Odoo 20 restaurant concepts) | `setup_floors.py` models Barra / Para llevar as table-less floating orders | [POS Ops addon](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon.md) |
| `restaurant.floor.floor_plan_layout`, `restaurant.table.floor_plan_layout` (JSON layout) | table placement by `setup.py` and `table_layout()` in `setup_floors.py` | [POS Ops addon](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon.md) |
| POS branding asset `/mnt/extra-addons/la_recaida_branding/static/src/img/logo.png` | fallback logo source in `setup.py` | [branding addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md) |
| `pos.session` state machine and closing (`close_session_from_ui`) | open-session guards in all three scripts | [POS session recovery](odoo_operations_and_data_scripts_pos_session_recovery.md) |
| `auditlog` rules on `product.template`, `pos.config`, `lr.recipe` | every write here is ORM, therefore audited | [auditlog addon](../../Audit_capture,_reporting,_and_compliance/auditlog_addon.md) |
| `docker-compose.yml` (`odoo` service, `./extra-addons` mount, `odoo-dev` for `odoo_pos_staging`) | how the scripts reach the database | [container deployment and bootstrap](../container_deployment_and_bootstrap.md) |
| `ruff.toml` / `ty.toml` (`py312`, `line-length = 120`) | lint and type rules applied to `scripts/` | [repository tooling and config](../repository_tooling_and_config.md) |

---

## 3. Execution model and gates

All three scripts share one entry pattern — `env` is injected by `odoo shell`, so each file starts with `env = cast(Any, globals().get("env"))` and then evaluates an environment-variable gate *before any write*:

```mermaid
flowchart TD
    A["script starts"] --> B{"which gate?"}
    B -->|la_recaida_setup.py| C{"DRY_RUN=1?"}
    C -- yes --> C1["print company, open sessions, POS configs, product counts"] --> C2["SystemExit(0) - no write at all"]
    C -- no --> D{"CONFIRM_DESTRUCTIVE=1?"}
    B -->|la_recaida_setup_floors.py| E{"DRY_RUN=1 or CONFIRM_DESTRUCTIVE=1?"}
    E -- neither --> X["SystemExit: solo lectura"]
    E -- yes --> F["run the full script"]
    B -->|la_recaida_inventory_pilot.py| G{"CONFIRM_DESTRUCTIVE=1?"}
    G -- no --> Y["SystemExit: define CONFIRM_DESTRUCTIVE=1"]
    D -- no --> X
    D -- yes --> F
    G -- yes --> F
    F --> H{"DRY_RUN run?"}
    H -- "yes, floors only" --> I["env.cr.rollback() + summary"]
    H -- no --> J["env.cr.commit() + summary"]
```

Key differences worth remembering:

| Aspect | `la_recaida_setup.py` | `la_recaida_setup_floors.py` | `la_recaida_inventory_pilot.py` |
|---|---|---|---|
| Dry run | Early return before any write | Full run, then `env.cr.rollback()` | **Not available** |
| Open-session behaviour | Refuses if the target config already has an open session; closes *other* configs' sessions | Applies presets hot, defers floor changes to `PENDIENTE` | No check — assumes the catalog exists |
| Output on success | `RESUMEN` block (config id, active POS categories, POS products, floor/tables, logo, language, currency) | `RESUMEN` block plus `PENDIENTE (...)` list | Per-recipe `+` / `=` lines plus a closing marker |

---

## 4. Script reference

### 4.1 `scripts/la_recaida_setup.py` — store provisioning

Runs top to bottom, in this order:

1. **Guards.** `DRY_RUN` report or `CONFIRM_DESTRUCTIVE=1`; if the `La Recaída Bar` config already has a non-closed session, the script aborts with instructions to close the POS first.
2. **Identity.** Company and partner renamed to `La Recaída Bar`, country `MX`, partner language `es_MX` (activated if needed) and every user of the company switched to `es_MX`, currency `MXN` (activated if needed).
3. **Logo.** Reads `/tmp/la-recaida-logo.jpg`, falling back to the module asset `/mnt/extra-addons/la_recaida_branding/static/src/img/logo.png`; the bytes are base64-encoded (Odoo 20 expects base64 text) and written to `res.company.logo` and the partner image. Missing files only produce an `AVISO`.
4. **Demo session cleanup.** Every non-closed session of every other POS config: draft orders are cancelled, then `close_session_from_ui({})`. If closing raises, the script **aborts** rather than forcing `state = "closed"` (that would leave the session without its closing move and invoicing).
5. **Demo configs and categories.** All `pos.config` records other than the target are archived; the four POS categories `Cervezas`, `Medios Litros`, `Litros`, `Alimentos` are created/reactivated with sequences 1–4 and every other category is archived.
6. **Catalog.** One `Tips` product (type `service`, `sale_ok = False`, `available_in_pos = False`, no taxes) is kept active; **every other `product.template` of the company is archived**. The `MENU` dictionary is then written as active products (`type = consu`, `is_storable = True`, `available_in_pos = True`, sale tax attached, `pos_sequence` in steps of 10). The sale tax is forced to `price_include_override = "tax_included"` so the menu price is the final price.
7. **Payments, journals, POS config.** Cash + card payment methods are renamed `Efectivo` / `Tarjeta` (others archived), journals `POSS` / `POSC` are found by code or created, `sale` journals are preferred for `journal_id` / `closing_journal_id` (Odoo 20 requires a sale journal there), `pos.device` sequence is ensured, and the config is written with `limit_categories`, `iface_tax_included = "total"`, `iface_group_by_categ`, `iface_tipproduct`, `tip_product_id = Tips.product_variant_id`, receipt header/footer, and optional `custom_logo`.
8. **Floor.** `Salón Principal` (sequence 1, `texture-wood-v` background) with tables 1–6, 4 seats each, laid out on a 3 × 2 grid (`left`/`top` in 180-unit steps from 100). `floor_ids` is set to **all active floors plus the Salón** — the script deliberately does not archive other floors, because doing so once left the bar without tables (a production bug noted in the source).

> **Tips note.** The `Tips` product created here carries no `default_code`, while `la_recaida_pos_standard._lr_resolve_tip_product()` resolves the tip product by `default_code = 'TIPS'`. If a POS standard (`lr_standard_id`) is applied after this script, re-run [fix_tip_product.py](odoo_operations_and_data_scripts_catalog_data_maintenance.md) to re-point `tip_product_id` at the correct variant.

### 4.2 `scripts/la_recaida_setup_floors.py` — floor, presets and entry screen

The script encodes a **service model**, not just data:

- **Salón** — the only floor with tables (6 × 4 seats); it is what `pos_restaurant` draws on the table screen.
- **Barra / Para llevar** — no floor and no table. They are table-less floating orders identified by name, selected through native Odoo 20 presets, so several checks can be open simultaneously and stay distinguishable in orders and reports.
- **Carta primero** — `default_screen = "register"`, so the till opens on the product screen and the Salón is a contextual module.

```mermaid
flowchart TD
    A["open POS config 'La Recaída Bar'?"] -->|missing| X["SystemExit: config not found"]
    A -->|found| B{"open sessions on that config?"}
    B -->|yes| C["AVISO: presets apply hot, floor changes deferred"]
    B -->|no| D["proceed normally"]
    C --> E["ensure floor 'Salón Principal' + 6 tables"]
    D --> E
    E --> F{"stale floor has orders?"}
    F -->|yes| G["archive floor + its tables"]
    F -->|no| H["delete floor and its tables"]
    C --> I["floor actions only recorded in PENDIENTE"]
    G --> J["ensure presets: Salón (default), Barra, Para llevar"]
    H --> J
    I --> J
    J --> K["rename legacy presets 'Dine In' / 'Takeout' and pin the name in every active language"]
    K --> L["pos.config: use_presets, default_preset_id, available_preset_ids, default_screen=register"]
    L --> M{"DRY_RUN?"}
    M -- yes --> N["env.cr.rollback()"]
    M -- no --> O["env.cr.commit()"]
```

Notable behaviours:

- **`table_layout(left, top)`** builds the JSON layout (`uuid` = 16 hex chars, `color = green`, `shape = square`, 90 × 90) and is only applied to tables that have no layout yet, so an operator's manual arrangement survives re-runs.
- **Preset names are pinned across languages.** The preset label is business nomenclature, not a translatable term: after writing the preset, the script writes the same name in every active language so a Spanish till never shows stale translations ("Comer en el local").
- **Sessions block floor work, not preset work.** Odoo refuses to activate/deactivate, link or delete floors while a session is open; those steps are collected in `pending` and printed as `PENDIENTE (cerrar la caja y repetir)`. Presets apply live and appear on till reload.
- Deleting a floor unlinks its tables first ("unlink invalidates the recordset"), and the script pre-captures id/name/table-count before deleting.

### 4.3 `scripts/la_recaida_inventory_pilot.py` — inventory pilot

Runs only with `CONFIRM_DESTRUCTIVE=1` and has **no dry run** (it writes locations, products, recipes and POS switches).

```mermaid
flowchart TD
    A["resolve pos.config: browse(2) else first config of env.company"] --> B["resolve warehouse and lot_stock_id"]
    B --> C["ensure_location('Barra') / ensure_location('Cocina') under lot_stock_id"]
    C --> D["ensure_ingredient(...) x10 keyed by default_code LR-PILOT-*"]
    D --> E["for each pilot product: pilot_sale_product(name)"]
    E --> F{"product.is_storable?"}
    F -->|yes| G["write is_storable = False (rule D1)"]
    F -->|no| H["keep"]
    G --> I["ensure_recipe(product, lines)"]
    H --> I
    I --> J{"published version exists?"}
    J -->|yes| K["print '=' and skip (idempotent)"]
    J -->|no| L["reuse draft version or create one, write lr.recipe.line rows"]
    L --> M["version.action_publish()"]
    M --> N["pos.config: lr_inventory_enabled, lr_bar_location_id, lr_kitchen_location_id, lr_shortage_policy=allow_warn"]
    N --> O["env.cr.commit()"]
```

Data written:

| Element | Keys / values |
|---|---|
| Locations | `Barra`, `Cocina` — `usage = internal`, company-scoped, children of the warehouse's `lot_stock_id` |
| Ingredients (10) | `Cerveza de barril` (ml, 0.04), `Limón` (g, 0.03), `Sal` (g, 0.005), `Carne molida` (g, 0.18), `Pan de hamburguesa` (unit, 6.0), `Queso` (g, 0.25), `Lechuga` (g, 0.02), `Tortilla` (unit, 3.0), `Salmón` (g, 0.45), `Mantequilla` (g, 0.2) — `default_code = LR-PILOT-*`, `type = consu`, `is_storable = True`, `purchase_ok`, not sold in POS |
| Pilot recipes (5) | `Chelada Litro` (900 ml beer, 25 g lime, 2 g salt), `Chelada Medio` (450/15/1), `Hamburguesa` (150 g beef + 5 % waste, 1 bun, 30 g cheese, 15 g lettuce), `Quesadilla` (1 tortilla, 50 g cheese), `Salmón` (180 g salmon, 15 g lime, 15 g butter) |
| POS switches | `lr_inventory_enabled = True`, `lr_bar_location_id`, `lr_kitchen_location_id`, `lr_shortage_policy = "allow_warn"` |

Two invariants make the pilot safe to re-run:

- **`ensure_ingredient` is keyed by `default_code`** — an existing product with the same code is reused untouched, so operator edits to cost or UoM are not overwritten.
- **Publishing is one-way.** `lr.recipe.version.action_publish()` refuses to publish a recipe whose sold product is storable, which is exactly why `pilot_sale_product()` forces `is_storable = False` first (rule **D1**: the sold dish is not tracked, its ingredients are). The pilot then never re-publishes a recipe that already has a published version; a draft version is rebuilt line by line instead.

> **Hazard:** the target POS config is resolved with a hard-coded `env["pos.config"].browse(2)` and only falls back to "the company's first config" when id 2 does not exist or belongs to another company. On a database where the intended config is not id 2 and other configs exist, the inventory switches can land on the wrong POS. Verify `POS <name>: inventario activo` in the output.

---

## 5. Runbook and ordering

The three scripts must run in this order: `setup.py` creates the menu products that `inventory_pilot.py` resolves **by exact name** (`Chelada Litro`, `Chelada Medio`, `Hamburguesa`, `Quesadilla`, `Salmón`, all with `available_in_pos = True`), and `setup_floors.py` requires the POS config named `La Recaída Bar` that `setup.py` creates.

```mermaid
flowchart TD
    A["docker compose up -d  (db, odoo, proxy)"] --> B["install addons: la_recaida_* + auditlog"]
    B --> C["DRY_RUN=1, piped into odoo shell: la_recaida_setup.py"]
    C --> D["CONFIRM_DESTRUCTIVE=1, piped into odoo shell: la_recaida_setup.py"]
    D --> E["CONFIRM_DESTRUCTIVE=1: la_recaida_setup_floors.py"]
    E --> F{"PENDIENTE printed?"}
    F -- yes --> G["close the POS session and re-run setup_floors.py"]
    F -- no --> H["CONFIRM_DESTRUCTIVE=1: la_recaida_inventory_pilot.py"]
    G --> H
    H --> I["verify: pos.config flags, published lr.recipe versions, Barra/Cocina quants"]
```

```bash
# Inside the container (production DB odoo_pos)
docker compose exec -T odoo odoo shell -d odoo_pos --no-http < scripts/la_recaida_setup.py            # needs DRY_RUN=1 or CONFIRM_DESTRUCTIVE=1
docker compose exec -T odoo odoo shell -d odoo_pos --no-http < scripts/la_recaida_setup_floors.py
docker compose exec -T odoo odoo shell -d odoo_pos --no-http < scripts/la_recaida_inventory_pilot.py

# Staging, against the dev container (see container deployment and bootstrap)
docker compose --profile dev exec -T odoo-dev odoo shell -d odoo_pos_staging --no-http --dev=all < scripts/la_recaida_setup.py
```

The environment gate must be exported **inside** the container invocation (e.g. `docker compose exec -T -e CONFIRM_DESTRUCTIVE=1 odoo ...`); the scripts read it from `os.environ`, not from the Odoo configuration.

---

## 6. Failure modes and recovery

| Symptom (script output) | Cause | Recovery |
|---|---|---|
| `Define CONFIRM_DESTRUCTIVE=1 ...` / `Solo lectura: pasa CONFIRM_DESTRUCTIVE=1` | Gate variable missing | Export `CONFIRM_DESTRUCTIVE=1` (or `DRY_RUN=1` to inspect) |
| `Hay una sesion POS abierta en la configuracion ...` | Target config has a non-closed session | Close the session from the POS, then re-run |
| `No se pudo cerrar la sesion POS N (...)` | `close_session_from_ui({})` raised (draft lines, accounting precondition) | Close the session manually in the POS; nothing was committed, so the run had no effect |
| `No hay un POS configurado para la compañía` / `El almacén no tiene ubicación de existencias` | Inventory pilot on a DB without a POS config or warehouse stock location | Install/configure the POS and stock first, or fix `warehouse_id` |
| `No existe el producto vendible «X»` | Pilot ran before `la_recaida_setup.py`, or the product was renamed/archived | Run `setup.py` first (or restore the product name / `available_in_pos`) |
| `No existe la configuración POS 'La Recaída Bar'` | `setup_floors.py` before `setup.py`, or the config was renamed | Run `setup.py` first |
| `PENDIENTE (cerrar la caja y repetir): ...` | Floors must not change while a session is open | Close the session and re-run `setup_floors.py` |
| `AVISO: no se encontró el idioma es_MX / la moneda MXN / logo` | Language, currency or image file unavailable on the host | Install the language/currency, or place the logo at `/tmp/la-recaida-logo.jpg`; re-run |
| Recipe publish error `... tiene seguimiento de inventario` | A pilot product was left storable (D1 not applied) | Set `is_storable = False` on the sold product's template and re-run the pilot |

Because every script commits once at the end, **an aborted run is a no-op**: fix the cause and re-run instead of repairing half-written state. The only partial-state risk is a manual interruption *after* the commit, which the idempotent lookups (`default_code`, `name`, published-version check) absorb on the next run.

---

## 7. Related modules

- [Odoo operations and data scripts](../odoo_operations_and_data_scripts.md) — shared execution doctrine and the complete script catalogue.
- [POS session recovery](odoo_operations_and_data_scripts_pos_session_recovery.md) — the session-closing scripts to run **before** this module when a stuck session blocks it.
- [Catalog data maintenance](odoo_operations_and_data_scripts_catalog_data_maintenance.md) — `fix_tip_product.py` and `load_product_costs.py`, the follow-ups after a bootstrap (tips pointer, `standard_price` for margins).
- [Host diagnostics](odoo_operations_and_data_scripts_host_diagnostics.md) — `mcp_dsn.py`, `pos80_fase1.py`, `ui_check.sh` for sanity checks after a bootstrap.
- [Container deployment and bootstrap](../container_deployment_and_bootstrap.md) — compose services, entrypoint secrets, `dbfilter`, addon mount.
- [Inventory recipes, catalog and units](../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/inventory_recipes_catalog_and_units.md) and [POS inventory integration](../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/pos_inventory_integration.md) — the models the pilot writes into.
