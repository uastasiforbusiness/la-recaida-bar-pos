# Catalog Data Maintenance Scripts (Tip Product and Product Costs)

This module groups the **catalog-facing** operational scripts: the ones that repair or complete *master data of the product catalog* rather than session or upgrade state. Two `odoo shell` scripts plus a pure helper module and its unit test:

| File | Purpose | Mutates data |
|---|---|---|
| [`scripts/fix_tip_product.py`](../../../../scripts/fix_tip_product.py) | Point every `pos.config.tip_product_id` at the **variant** of the active `TIPS` template and strip sale taxes from it | Yes (needs `CONFIRM_DESTRUCTIVE=1`) |
| [`scripts/load_product_costs.py`](../../../../scripts/load_product_costs.py) | Fill `standard_price` on every POS catalog product from CSV → declared table → published recipe | Yes (needs `CONFIRM_DESTRUCTIVE=1`) |
| [`scripts/tip_product_utils.py`](../../../../scripts/tip_product_utils.py) | Pure helpers (`jsonb_names_match`, `pick_template`) that resolve the "Tips" template | No (never touches Odoo) |
| [`scripts/test_tip_product_utils.py`](../../../../scripts/test_tip_product_utils.py) | `unittest` suite for the helpers above — runs with plain `python3`, no Odoo | No |

> These files are **operational tooling**, not addon code: they live outside `extra-addons/`, are never imported by Odoo, and are pushed into a running container through `odoo shell ... < script.py`. They carry no business logic of their own — every effect is delegated to ORM models (`product.template`, `product.product`, `pos.config`, `pos.session`, `lr.recipe`).
>
> See the parent page [Odoo operations and data scripts](../odoo_operations_and_data_scripts.md) for the full script catalogue and the shared execution doctrine, and [container deployment and bootstrap](../container_deployment_and_bootstrap.md) for how to enter the container (`docker compose exec odoo odoo shell -d odoo_pos --no-http`).

---

## 1. Why these scripts exist

```mermaid
flowchart TD
    A["pos.config.tip_product_id points at a product.template id (or a stale variant)"] --> B["Tip line cannot be built at checkout: payment is blocked or the tip is silently lost"]
    C["Tips product carries a sale tax"] --> D["Ticket total differs from the tip the customer agreed to"]
    E["No active product with default_code TIPS"] --> F["la_recaida_pos_standard turns tips off and logs a warning"]
    G["Catalog products with standard_price = 0"] --> H["Margin shows 0 and lr_cost_source = none on the Carta"]
    B --> I["scripts/fix_tip_product.py"]
    D --> I
    F --> I
    H --> J["scripts/load_product_costs.py"]
```

Two concrete failure modes drive the module:

1. **The tip product is a config-level knot.** The POS `iface_tipproduct` flow needs a *variant* (`product.product`) in `tip_product_id`, with **no sale taxes**. `la_recaida_pos_standard` is the authoritative writer of that field: `pos.config._lr_resolve_tip_product()` searches `product.template` by `default_code = 'TIPS'` and writes the variant id, and when the product is missing it disables tips with a warning instead of breaking the load (see [POS standard addon](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_standard_addon.md)). Anything that bypasses that path — a template id typed into the field, a template recreated with a different id, a tax added to the product — leaves the POS in a state where **the standard no longer repairs itself** (it only reapplies when `lr_standard_id` changes). `fix_tip_product.py` is the documented, idempotent repair.
2. **Costs are needed for margin, and they are not guessable.** `product.product.lr_cost_estimated` / `lr_cost_source` / `lr_margin` in `la_recaida_inventory` read the published recipe first and fall back to `standard_price`; when both are empty the margin widgets are deliberately blank (`lr_cost_source = "none"`). The owner fills a CSV, `load_product_costs.py` applies it — without ever inventing a number.

---

## 2. Architecture and component relationships

```mermaid
flowchart LR
    subgraph host["operator workstation"]
        OP["Operator / deploy wrapper"]
        CSV[("scripts/costos_carta.csv")]
    end

    subgraph shell["odoo shell process (--no-http)"]
        FT["fix_tip_product.py"]
        LC["load_product_costs.py"]
        TU["tip_product_utils.py"]
        TT["test_tip_product_utils.py (plain python3)"]
    end

    subgraph orm["ORM, in-process"]
        PT["product.template / product.product"]
        PC["pos.config"]
        PS["pos.session"]
        RC["lr.recipe / lr.recipe.version"]
        CR["env.cr.commit()"]
    end

    OP --> FT
    OP --> LC
    CSV --> LC
    FT --> TU
    TT --> TU
    FT --> PT
    FT --> PC
    FT --> PS
    LC --> RC
    LC --> PT
    FT --> CR
    LC --> CR
```

```mermaid
sequenceDiagram
    participant Op as Operator
    participant Sh as odoo shell
    participant ORM as env (ORM)
    participant DB as PostgreSQL

    Op->>Sh: DRY_RUN=1 odoo shell -d odoo_pos --no-http < scripts/fix_tip_product.py
    Sh->>ORM: env = cast(Any, globals().get("env"))
    ORM->>DB: read product_template (single raw SELECT, JSONB name)
    ORM->>ORM: pick_template(...) in pure Python
    alt DRY_RUN or guard failure
        Sh-->>Op: report + SystemExit, no write
    else CONFIRM_DESTRUCTIVE=1
        ORM->>DB: ORM writes
        ORM->>DB: env.cr.commit()
        Sh-->>Op: printed summary
    end
```

### Dependency map

| Depends on | Where it is used | Documented in |
|---|---|---|
| `product.template.default_code = 'TIPS'` convention, `pos.config.tip_product_id`, `iface_tipproduct` | `fix_tip_product.py` resolves the same product the addon resolves | [POS standard addon](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_standard_addon.md) |
| `pos.config._lr_resolve_tip_product()`, `_lr_apply_standard()` | invariant the script restores | [POS standard addon](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_standard_addon.md) |
| `lr.recipe._lr_published_version_for(product, company)` and `lr.recipe.version.cost_estimated` | 3rd cost source in `load_product_costs.py` | [inventory recipes, catalog and units](../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/inventory_recipes_catalog_and_units.md) |
| `product.product.standard_price`, `lr_cost_estimated`, `lr_cost_source`, `lr_margin` | the field written and the analytics that read it | [inventory recipes, catalog and units](../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/inventory_recipes_catalog_and_units.md) |
| `pos.session` (`state = "opened"`) | open-session guard in `fix_tip_product.py` | [POS session recovery](odoo_operations_and_data_scripts_pos_session_recovery.md) |
| `product.template` POS catalog (names, `available_in_pos`) | the product list `load_product_costs.py` iterates | [POS bootstrap scripts](odoo_operations_and_data_scripts_la_recaida_bootstrap.md), [branding addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md) |
| `auditlog` rules on `product.template`, `product.product`, `pos.config` | every write here is ORM, so it is audited | [auditlog addon](../../Audit_capture,_reporting,_and_compliance/auditlog_addon.md) |
| `docker-compose.yml` (`odoo` service, `./extra-addons` mount) | how the scripts reach the database | [container deployment and bootstrap](../container_deployment_and_bootstrap.md) |
| `ruff.toml`, `ty.toml` (`py312`, `line-length = 120`) | lint/type rules applied to `scripts/` | [repository tooling and config](../repository_tooling_and_config.md) |

---

## 3. Execution model and conventions

The shared doctrine (`env` injected by the shell, explicit confirmation gate, single explicit commit, exit-code driven output) is described once on the parent page [Odoo operations and data scripts](../odoo_operations_and_data_scripts.md). What is specific to **this** pair:

```mermaid
flowchart TD
    A["Start"] --> B{"DRY_RUN=1 or CONFIRM_DESTRUCTIVE=1?"}
    B -- neither --> X["SystemExit: solo lectura, explain what to pass"]
    B -- yes --> C["Resolve / validate inputs"]
    C --> D{"guard failed?"}
    D -- yes --> Y["SystemExit with actionable message, transaction rolled back"]
    D -- no --> E["Print full report"]
    E --> F{"CONFIRM_DESTRUCTIVE=1 and not DRY_RUN?"}
    F -- no --> Z["print: DRY_RUN, no write"]
    F -- yes --> G["ORM writes"]
    G --> H["env.cr.commit()"]
```

- **Both scripts refuse to run "bare".** Without `DRY_RUN=1` or `CONFIRM_DESTRUCTIVE=1` they `SystemExit` before reading anything — there is no implicit read-only default, unlike the interactive `close_pos_session.py` in [POS session recovery](odoo_operations_and_data_scripts_pos_session_recovery.md).
- **`DRY_RUN` wins over `CONFIRM_DESTRUCTIVE`.** Every write is guarded with `if CONFIRMED and not DRY_RUN`.
- **`env` from the shell globals.** `env = cast(Any, globals().get("env"))`; there is no `import odoo`, no `parse_config`. The files must be fed to a live shell (`odoo shell -d <db> --no-http < script.py`), never executed with plain `python` — the only file that *is* plain-python runnable is `test_tip_product_utils.py` (by design).
- **One commit at the end of the happy path**, so an exception mid-way leaves the transaction rolled back instead of half-applied.
- **Spanish/English plain-text report + exit status** so a deploy wrapper can branch on the exit code.
- **ORM-first.** Both scripts write only through models. `fix_tip_product.py` uses exactly one raw `SELECT` (multilingual JSONB name matching is impractical in a domain); `load_product_costs.py` uses none.

---

## 4. `fix_tip_product.py` — repair the POS tip product

```mermaid
flowchart TD
    A["Start"] --> B{"DRY_RUN or CONFIRM_DESTRUCTIVE?"}
    B -- neither --> X1["SystemExit: solo lectura"]
    B -- yes --> C["res.company search name = 'La Recaida Bar'"]
    C --> D{"company found?"}
    D -- no --> X2["SystemExit: empresa no encontrada"]
    D -- yes --> E["SELECT active product_template with default_code TIPS or any jsonb name = tips"]
    E --> F["pick_template(candidates)"]
    F --> G{"template id?"}
    G -- none --> H{"CONFIRM and not DRY_RUN?"}
    H -- no --> X3["SystemExit 0: DRY_RUN, not created"]
    H -- yes --> I["ORM create 'Propina' default_code TIPS type service, taxes empty, company = company"]
    I --> J["variant = template.product_variant_id"]
    G -- found --> J
    J --> K{"template.taxes_id non-empty?"}
    K -- yes --> L["print ids; if CONFIRM and not DRY_RUN write taxes_id = clear"]
    K -- no --> M["configs = pos.config where company_id in (company, False)"]
    L --> M
    M --> N["wrong = configs whose tip_product_id id != variant.id"]
    N --> O{"opened pos.session on those configs?"}
    O -- yes and ALLOW_OPEN_SESSION != 1 --> X4["SystemExit: close the sessions first"]
    O -- yes and allowed --> P["print AVISO and continue"]
    O -- no --> Q["print report"]
    P --> Q
    Q --> R{"CONFIRM and not DRY_RUN?"}
    R -- no --> X5["print DRY_RUN: nothing written"]
    R -- yes --> S["write tip_product_id = variant.id on wrong configs"]
    S --> T["env.cr.commit()"]
```

### Environment variables

| Variable | Meaning |
|---|---|
| `CONFIRM_DESTRUCTIVE=1` | Perform the writes (tax cleanup, config re-pointing, template creation) |
| `DRY_RUN=1` | Report only; takes precedence over `CONFIRM_DESTRUCTIVE` |
| `ALLOW_OPEN_SESSION=1` | Allow the repair while a POS session of an affected config is `opened` |

### Target resolution rules (`pick_template`)

The candidate set is pre-filtered in SQL (active templates whose `default_code` is `TIPS` **or** whose JSONB `name` has any translation equal to `tips`, case-insensitive). `pick_template` then re-validates in Python and ranks the survivors:

```mermaid
flowchart TD
    A["candidates: id, active, default_code, names, company_id"] --> B["keep only active ones with default_code TIPS or a translated name equal to 'tips'"]
    B --> C{"any left?"}
    C -- no --> N["return None"]
    C -- yes --> D["sort key: company-specific first, then default_code TIPS, then lowest id"]
    D --> E["return id of the minimum"]
```

| Rule | Rationale |
|---|---|
| `active` required | An archived `TIPS` product must never be chosen; `pick_template` re-checks even though the SQL filters `t.active` |
| `company_id` set wins over `company_id = False` | The generic shared template loses against the company's own |
| `default_code = 'TIPS'` wins over name-only match | The `default_code` is the contract `la_recaida_pos_standard` relies on; a product merely *named* "Tips" is a weaker claim |
| lowest `id` on a tie | Deterministic: re-running never flips between two identical candidates |
| any language of the JSONB name | `{"en_US": "Tips", "es_MX": "Propinas"}` matches, which is what makes the lookup survive the bilingual database |

### What each step guarantees

- **Idempotent creation.** If no active template exists, the script creates one with `default_code = 'TIPS'`, `type = 'service'`, `available_in_pos`, `sale_ok`, `purchase_ok = False`, `taxes_id` empty and `company_id = company.id` — the exact shape `_lr_resolve_tip_product()` expects. Re-running finds it and does nothing.
- **Variant, never template.** `template.product_variant_id` is written into `tip_product_id`; the printed report shows both ids so the operator can see the mismatch (`wrong = [(config id, name, current tip_product_id)]`).
- **Taxes are stripped at the template.** `taxes_id` lives on `product.template`; clearing it clears it for the variant. Taxes are only removed, never added.
- **Config scope.** Only `pos.config` whose `company_id` is the script's company or unset (`False`) are considered; other companies' POS are untouched.
- **Session safety.** An `opened` session on an affected config aborts the run unless `ALLOW_OPEN_SESSION=1`, because the POS front end caches the config and would keep the stale tip product.
- **No interference with the standard.** Writing `tip_product_id` does **not** re-trigger `pos.config._lr_apply_standard()` (that override only reacts to `lr_standard_id`), so the repair cannot accidentally flip `iface_tipproduct`, theme, split or 86 flags.

### Maintainer notes

- **`COMPANY_NAME = "La Recaída Bar"` is hardcoded.** A renamed company makes the script exit with `Empresa 'La Recaída Bar' no encontrada`. It is the only "hardcoded business data" in the module; adapt the constant (or generalize to `env.company`) before reusing this on another database.
- **`from tip_product_utils import pick_template` needs `scripts/` on `sys.path`.** The script is fed through stdin, so Python does not add the script's directory automatically. Make sure `tip_product_utils.py` is reachable (same `PYTHONPATH`, or copy both files next to each other in the container — remember `docker-compose.yml` only bind-mounts `./extra-addons` into the `odoo` service, so `scripts/` is **not** visible inside the container by default).
- **One raw cursor query.** `rows = env.cr.execute(...) or []` relies on the cursor handing back the result rows. If a future Odoo version returns `None` there, `pick_template([])` returns `None` and the script would fall through to *creating* a new `TIPS` product — which is exactly the kind of mutation this script must never make on its own. Keep the guard, and double-check with `env.cr.fetchall()` when touching this query.
- **Template selection is global, not company-scoped.** The SQL has no `company_id` predicate; a `TIPS` template owned by a *different* company can be chosen (it will outrank a shared one). The report prints `company=<id>` next to the chosen template so the operator can spot it, and the script never rewrites `company_id`.

---

## 5. `load_product_costs.py` — fill `standard_price` on catalog products

```mermaid
flowchart TD
    A["Start"] --> B{"DRY_RUN or CONFIRM_DESTRUCTIVE?"}
    B -- neither --> X1["SystemExit: solo lectura"]
    B -- yes --> C["templates = product.template where available_in_pos, active, type != service"]
    C --> D{"any?"}
    D -- no --> X2["SystemExit: no hay productos de carta"]
    D -- yes --> E["_csv_costs(): parse COSTOS_CSV"]
    E --> F{"any CSV error?"}
    F -- yes --> X3["SystemExit: nothing written, list the bad rows"]
    F -- no --> G["per template: resolve source (csv id, csv name, COSTOS, recipe, none)"]
    G --> H{"more than one variant?"}
    H -- yes --> I["action = OMITIR"]
    H -- no --> J["compute action: SIN DATO / OK / DIFIERE / ESCRIBIR"]
    I --> K["print table + totals"]
    J --> K
    K --> L{"CSV names not in catalog?"}
    L -- yes and CONFIRM --> X4["SystemExit: nothing written"]
    L -- yes and DRY_RUN --> M["print AVISO per name"]
    L -- no --> N{"CONFIRM and not DRY_RUN?"}
    M --> N
    N -- no --> X5["print DRY_RUN: nothing written"]
    N -- yes --> O["product.product.sudo().write standard_price for ESCRIBIR rows"]
    O --> P["env.cr.commit()"]
```

### Cost source precedence

```mermaid
flowchart LR
    A["product.template in the POS catalog"] --> B{"id in CSV (id column)?"}
    B -- yes --> R1["source = csv"]
    B -- no --> C{"normalized name in CSV?"}
    C -- yes --> R1
    C -- no --> D{"name present in COSTOS with a value?"}
    D -- yes --> R2["source = declarado"]
    D -- no --> E{"published lr.recipe.version exists?"}
    E -- yes --> R3["source = receta (cost_estimated)"]
    E -- no --> R4["source = sin dato: reported, never written"]
```

Precedence, in the order the script resolves it:

1. **CSV** (`COSTOS_CSV`) — the owner's file, either by `id` (template id) or by normalized name. **By `id` beats by name**, which is the escape hatch when the POS name differs from the Carta name.
2. **`COSTOS` dict** in the file — 17 catalog names, all currently `None` on purpose (the values come from the CSV). It exists only to pin a value in code if ever needed.
3. **Published recipe** — `lr.recipe._lr_published_version_for(variant, company)` then `version.cost_estimated`, which already applies unit conversion and waste (see [inventory recipes, catalog and units](../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/inventory_recipes_catalog_and_units.md)).
4. **Nothing** — reported as `SIN DATO`, never written.

> The script **never invents a cost.** Note the interplay with `product.product.lr_cost_estimated`: when a published recipe exists, the analytics already prefer it (`lr_cost_source = "recipe"`), so the `standard_price` this script writes is the *fallback* used for products without a recipe (`lr_cost_source = "standard"`). Writing `standard_price` does not touch `lst_price` (sale price) nor an open POS session, which is why there is **no session guard** here — the value is internal margin/valuation data.

### CSV contract

```mermaid
flowchart TD
    A["scripts/costos_carta.csv"] --> B["drop blank lines and lines starting with #"]
    B --> C["DictReader with utf-8-sig"]
    C --> D["normalize headers: accents out, non-alnum to space, lowercase"]
    D --> E{"'producto' header present?"}
    E -- no --> X1["SystemExit: no product column, list headers read"]
    E -- yes --> F{"a cost header present?"}
    F -- no --> X2["SystemExit: no cost column, list headers read"]
    F -- yes --> G["per row: extra unquoted fields = error, id parse, amount parse, empty cost = pending"]
```

| Aspect | Behaviour |
|---|---|
| Filename | Default `COSTOS_CSV=/tmp/costos_carta.csv`; override with `COSTOS_CSV=/path` (inside the container, since `./extra-addons` is the only bind mount) |
| Missing file | `SystemExit` printing the `docker compose cp scripts/costos_carta.csv odoo:/tmp/costos_carta.csv` recipe |
| Product column | Normalized header must be `producto` (the guard checks literally `"producto"` *before* consulting the header aliases) |
| Cost column aliases | `costo`, `cost`, `costo_unitario`, `standard_price`, `precio_costo` |
| Product column aliases | documented as `producto`, `nombre`, `name`, `product`, `articulo` |
| Optional id column | `id`, `product_id`, `template_id` — template id, used to bypass a name mismatch |
| Amount syntax | `$`, `\u00a0` and spaces stripped; thousands separators removed; `36,76` (decimal comma) and `$1,234.50` both accepted; negative or empty values rejected |
| Decimal-comma trap | An unquoted `36,76` splits the row into an extra field; the script **rejects the row** with the message *"si el costo lleva coma decimal, entrecomillalo"* instead of guessing a truncated amount |
| Comments | Lines starting with `#` are dropped |
| Empty cost | Kept as a *pending* row (message to the operator), not an error |
| Any row error | Aborts the whole run **before** printing the table and before writing anything |
| CSV name not in the catalog | `SystemExit` in `CONFIRM` mode (nothing written); a warning per name in `DRY_RUN` |

### Action column semantics

| Action | Meaning | Written? |
|---|---|---|
| `OK` | Current `standard_price` equals the target within half a cent (`PRECISION = 0.01`) | No — already correct |
| `ESCRIBIR` | No current cost, or `OVERWRITE=1` allows replacing it | Yes |
| `DIFIERE` | Current cost is non-zero and differs from the target, no `OVERWRITE` | No — the owner may have set it by hand |
| `SIN DATO` | No CSV row, no declared value, no published recipe | No — reported |
| `OMITIR` | Template has more than one variant | No |

`OVERWRITE=1` is the only way to replace a differing existing cost; the script is deliberately conservative about a value that may have been adjusted manually.

### Maintainer notes

- **`_norm` is the identity of everything.** Product matching, header matching and the CSV-vs-catalog cross-check all go through `unicodedata.normalize("NFKD", …)` + accent stripping + lowercasing + whitespace collapse. "Michelada 1/2 L" and "michelada 1/2 l" are the same product; "Cantarito 1 L" and "Cantarito 1L" are **not** (the `/` becomes a space, but `1L` doesn't split).
- **The `producto` guard is stricter than the documented aliases.** `if "producto" not in fields: raise SystemExit` runs before alias resolution, and the name is later read with `row.get("producto")`, so a CSV headed `nombre` exits instead of working. If you relax the guard, relax the later read too.
- **Dead helper.** `_currency()` is defined but never referenced.
- **`seen_names` union.** The "CSV product not in the catalog" check compares against `COSTOS` names **plus** the POS templates, so the 17 catalog names never count as unmatched even if the template is unavailable in POS today.
- **Cross-check asymmetry.** Unmatched CSV names abort the run only in `CONFIRM` mode; in `DRY_RUN` they are warnings — a dry run is always safe to execute even with a stale CSV.

---

## 6. Pure helpers and tests

`tip_product_utils.py` has **no `odoo` import** and no I/O, so it can be exercised anywhere. `test_tip_product_utils.py` loads it through `importlib.util.spec_from_file_location` (relative to the test file's own directory) rather than by package import — that is what keeps the suite runnable from a plain `python3 scripts/test_tip_product_utils.py`, outside Docker and outside Odoo.

```mermaid
flowchart LR
    T["test_tip_product_utils.py (unittest)"] --> S["importlib.util.spec_from_file_location"]
    S --> U["tip_product_utils.py"]
    U --> J["jsonb_names_match(names, target)"]
    U --> P["pick_template(candidates)"]
    F["fix_tip_product.py (inside odoo shell)"] --> U
```

| Test class | Covers |
|---|---|
| `JsonbNamesMatch` | any language of a JSONB dict matches; plain string field; case/whitespace normalization; `None` and non-string values return `False` |
| `PickTemplate` | empty input; no match; inactive template rejected; company-specific wins; `default_code` beats name-only; multilingual `{"es_MX": "Propinas", "en_US": "Tips"}` matches; deterministic lowest-id tie-break |

Coverage gap worth closing: `load_product_costs.py`'s pure helpers (`_norm`, `_parse_amount`, `_same_amount`) are equally testable without Odoo (including the `"36,76"` decimal-comma case and the thousands-separator case) and are currently covered by no test. Lint and typing for `scripts/` follow `ruff.toml` (`py312`, `line-length = 120`, rules `E4/E7/E9/F/B`) and `ty.toml` — see [repository tooling and config](../repository_tooling_and_config.md).

---

## 7. Operational runbook

```mermaid
flowchart TD
    A["1. Backup: scripts/backup_odoo.sh"] --> B["2. Inspect: DRY_RUN=1 odoo shell ... < fix_tip_product.py"]
    B --> C{"report: wrong configs / TIPS template / open sessions?"}
    C -- open sessions --> D["Close them first (see POS session recovery)"]
    C -- clean or after closing --> E["3. CONFIRM_DESTRUCTIVE=1 odoo shell ... < fix_tip_product.py"]
    D --> E
    E --> F["4. Fill scripts/costos_carta.csv"]
    F --> G["5. docker compose cp scripts/costos_carta.csv odoo:/tmp/costos_carta.csv"]
    G --> H["6. DRY_RUN=1 odoo shell ... < load_product_costs.py"]
    H --> I{"DIFIERE or SIN DATO rows?"}
    I -- yes --> J["Fix CSV / publish a recipe / decide on OVERWRITE=1"]
    J --> H
    I -- no --> K["7. CONFIRM_DESTRUCTIVE=1 odoo shell ... < load_product_costs.py"]
    K --> L["8. Verify margins on the Carta"]
```

Concrete invocations (from the repository root, `odoo` service in `docker-compose.yml`):

```bash
# Read-only inspection of the tip product
docker compose exec -T odoo sh -lc \
  'DRY_RUN=1 odoo shell -d odoo_pos --no-http' < scripts/fix_tip_product.py

# Repair
docker compose exec -T odoo sh -lc \
  'CONFIRM_DESTRUCTIVE=1 odoo shell -d odoo_pos --no-http' < scripts/fix_tip_product.py

# Costs: ship the CSV into the container, audit, then apply
docker compose cp scripts/costos_carta.csv odoo:/tmp/costos_carta.csv
docker compose exec -T odoo sh -lc \
  'DRY_RUN=1 odoo shell -d odoo_pos --no-http' < scripts/load_product_costs.py
docker compose exec -T odoo sh -lc \
  'CONFIRM_DESTRUCTIVE=1 odoo shell -d odoo_pos --no-http' < scripts/load_product_costs.py
```

Ordering notes:

- Take a backup first — `scripts/backup_odoo.sh` is the sanctioned path (see [container deployment and bootstrap](../container_deployment_and_bootstrap.md)).
- `fix_tip_product.py` **wants** no open session on the affected configs; `load_product_costs.py` does not care, so the cost run can be done during service.
- If the catalog itself is missing (no `available_in_pos` products), create it first with the [POS bootstrap scripts](odoo_operations_and_data_scripts_la_recaida_bootstrap.md); `load_product_costs.py` exits with *"No hay productos de carta disponibles en el POS"*.
- `fix_tip_product.py` is idempotent, and so is `load_product_costs.py` (action `OK` on a second pass). Neither renumbers, duplicates nor deletes records.

---

## 8. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `Solo lectura: pasa CONFIRM_DESTRUCTIVE=1 …` | Neither `DRY_RUN` nor `CONFIRM_DESTRUCTIVE` set | Pass one of them explicitly |
| `Empresa 'La Recaída Bar' no encontrada` | Company renamed / different database | Adjust `COMPANY_NAME` in `fix_tip_product.py` |
| `Cancelado: sesiones POS abiertas (…)` | An `opened` session on an affected config | Close it ([POS session recovery](odoo_operations_and_data_scripts_pos_session_recovery.md)) or accept `ALLOW_OPEN_SESSION=1` |
| `ModuleNotFoundError: tip_product_utils` | `scripts/` not on `sys.path` inside the container | Run with the directory on `PYTHONPATH` or place both files together |
| Tips keep switching off after a `-u` | The standard found no `default_code = 'TIPS'` product | Run `fix_tip_product.py` (it creates it) |
| `El CSV … no tiene columna de producto` | Header not named `producto` | Rename the column |
| `fila N: campos de mas [...]` | Unquoted decimal comma | Quote the value: `"36,76"` |
| Rows reported as `DIFIERE` | `standard_price` already set by hand | Review, then re-run with `OVERWRITE=1` |
| Products shown as `SIN DATO` | No CSV row, no declared value, no published recipe | Fill the CSV, or publish the recipe in the inventory app |

---

## 9. Related pages

- [Odoo operations and data scripts](../odoo_operations_and_data_scripts.md) — the catalogue this module belongs to and the shared `odoo shell` doctrine.
- [POS session recovery scripts](odoo_operations_and_data_scripts_pos_session_recovery.md) — closing the session that blocks `fix_tip_product.py`.
- [La Recaída bootstrap scripts](odoo_operations_and_data_scripts_la_recaida_bootstrap.md) — creating the catalog, floors and recipes the cost loader depends on.
- [Host diagnostics scripts](odoo_operations_and_data_scripts_host_diagnostics.md) — DSN resolution and UI smoke checks.
- [POS standard addon](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_standard_addon.md) — owner of `iface_tipproduct` / `tip_product_id` and the `TIPS` convention.
- [Inventory recipes, catalog and units](../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/inventory_recipes_catalog_and_units.md) — `lr.recipe.version.cost_estimated`, `product.product.lr_cost_estimated/lr_cost_source/lr_margin`.
- [Container deployment and bootstrap](../container_deployment_and_bootstrap.md) — `docker compose` services, `odoo shell`, backups.
- [Repository tooling and config](../repository_tooling_and_config.md) — `ruff.toml` / `ty.toml` rules applied to `scripts/`.
- [Auditlog addon](../../Audit_capture,_reporting,_and_compliance/auditlog_addon.md) — the change log that records the ORM writes performed here.
