# POS Configuration Backup & Restore (`lr.config.export` / `lr.config.import`)

## Introduction

The **backup/restore** slice of the `la_recaida_pos_config` addon provides a **portable JSON snapshot of one POS terminal's configuration** and a **validated importer** that re-applies it. It answers the operational question *"the bar's POS configuration was changed by mistake (or we are cloning a second till) — how do we get back / replicate it?"* without touching the database dump workflow.

Two transient models implement it:

| Model | File | Role |
|---|---|---|
| `lr.config.export` (`LrConfigExport`) | `extra-addons/la_recaida_pos_config/models/lr_config_export.py` | Carrier for the generated JSON blob so the browser can download it via `/web/content` |
| `lr.config.import` (`LrConfigImport`) | `extra-addons/la_recaida_pos_config/models/lr_config_import.py` | Modal wizard that validates and applies an uploaded JSON payload |

Both are **thin**: the payload is *built* by `res.config.settings.lr_build_config_payload()` and the *field allowlists* live in `extra-addons/la_recaida_pos_config/models/res_config_settings.py`. Entry-point buttons live in the control-center settings form (see [la_recaida_pos_config_control_center.md](la_recaida_pos_config_control_center.md)).

> **Not a substitute for a database backup.** This is a *configuration* backup (a few dozen scalar fields plus printer/category rows). For full disaster recovery (orders, sessions, audit trail, filestore) use `scripts/backup_odoo.sh` and the `auto_backup` addon — see [container_deployment_and_bootstrap.md](../../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md) and [auto_backup_addon.md](../../Engineering,_deployment,_recovery,_and_data_lifecycle/auto_backup_addon.md). The DB script records its timestamp in `ir.config_parameter` `la_recaida.backup.last`, which the POS admin console surfaces next to this feature.

---

## Architecture

```mermaid
flowchart TD
    subgraph UI["Entry points"]
        BTN["Settings form buttons<br/>Exportar / Importar configuracion (JSON)"]
        CONSOLE["In-POS admin console<br/>LrAdminScreen (ajustes / impresion tab)"]
    end

    subgraph CORE["la_recaida_pos_config"]
        SETTINGS["res.config.settings<br/>action_lr_export / action_lr_import<br/>lr_build_config_payload()"]
        EXPORT["lr.config.export<br/>(TransientModel carrier)"]
        IMPORT["lr.config.import<br/>action_import() -> _lr_apply()"]
        ALLOW["Allowlists<br/>EXPORT_CONFIG_FIELDS<br/>PRINTER_FIELDS<br/>CATEGORY_FIELDS<br/>CHECK_PARAMS"]
        GUARD["lr_is_manager(user)<br/>-> res.users.lr_is_pos_manager()"]
    end

    subgraph DATA["Touched records"]
        POSCFG["pos.config (by id)"]
        KDS["kds.printer (by id)"]
        CAT["pos.category (by id)"]
        PARAM["ir.config_parameter<br/>la_recaida.pos_config.check.&lt;kind&gt;.&lt;config_id&gt;"]
    end

    BTN --> SETTINGS
    CONSOLE -->|"pos.config.lr_config_export(id)"| SETTINGS
    CONSOLE -->|"pos.config.lr_config_import(id, json)"| IMPORT
    SETTINGS --> EXPORT
    SETTINGS --> ALLOW
    IMPORT --> ALLOW
    SETTINGS --> GUARD
    IMPORT --> GUARD
    SETTINGS --> POSCFG
    SETTINGS --> KDS
    SETTINGS --> CAT
    SETTINGS --> PARAM
    IMPORT --> POSCFG
    IMPORT --> KDS
    IMPORT --> CAT
    IMPORT --> PARAM
```

### Dependency view

```mermaid
flowchart LR
    subgraph lrpc["la_recaida_pos_config"]
        RS["res_config_settings.py<br/>LrConfigExport / Import payload logic"]
        CE["lr_config_export.py"]
        CI["lr_config_import.py"]
        PC["pos_config.py"]
    end
    KDS["la_recaida_kds<br/>kds.printer, pos.category.kds_station"]
    BRD["la_recaida_branding<br/>res.users.lr_is_pos_manager()"]
    ADM["la_recaida_pos_admin<br/>pos.config.lr_config_export / _import"]
    CORE["Odoo core<br/>pos.config, ir.config_parameter, BinaryBytes"]

    RS --> CE
    RS --> CI
    RS --> KDS
    RS --> BRD
    RS --> CORE
    ADM --> RS
    ADM --> CI
    PC --> BRD
```

Manifest facts (from `extra-addons/la_recaida_pos_config/__manifest__.py`): depends on `point_of_sale`, `pos_restaurant`, `pos_hr`, `l10n_mx`, `la_recaida_kds`, `la_recaida_branding`; ships `views/lr_config_export_views.xml` and `views/lr_config_import_views.xml`.

---

## The v1 payload

`res.config.settings.lr_build_config_payload()` (`@api.private`) returns the dict below. The same helper backs both the server-side **Exportar** button and the in-POS console export.

```json
{
  "format": "la_recaida_pos_config.v1",
  "pos.config": { "id": 1, "name": "...", "lr_theme": "dark", "...": "..." },
  "kds.printer": [ { "id": 4, "name": "Barra", "station": "bar", "ip": "192.168.1.50", "port": 9100, "auto_print": true, "active": true } ],
  "pos.category": [ { "id": 9, "name": "Cervezas", "kds_station": "bar" } ],
  "ir.config_parameter": {
    "la_recaida.pos_config.check.printers.1": "True",
    "la_recaida.pos_config.check.test_sale.1": "True",
    "la_recaida.pos_config.check.pins.1": "False",
    "la_recaida.pos_config.check.reports.1": "True"
  }
}
```

### `pos.config` section — allowlisted scalar fields

Only keys in `EXPORT_CONFIG_FIELDS` are ever exported **and** only those keys are read back on import:

`name`, `iface_tax_included`, `receipt_header`, `receipt_footer`, `basic_receipt`, `session_closing_mode`, `session_closing_daily_hour`, `iface_print_auto`, `iface_printbill`, `use_download_invoice`, `show_product_images`, `iface_big_scrollbars`, `iface_group_by_categ`, `cash_control`, `set_maximum_difference`, `limit_categories`, `restrict_price_control`, `tax_regime_selection`, `use_pricelist`, `use_presets`, `lr_theme`, `lr_floor_view`, `lr_menu_filter`.

Notes:
* `id` is exported and is the **identity key** on import — the importer never creates a `pos.config`.
* Many-to-many settings (payment methods, floors, presets, pricelists, employee roles, tip product, `custom_logo`) are **intentionally excluded**: they are cross-referenced records whose ids differ between databases and are managed by the control center / admin console instead.
* `lr_theme`, `lr_floor_view`, `lr_menu_filter` are La Recaida additions defined in `pos_config.py`.

### `kds.printer` section

Exported: every `kds.printer` of the terminal's company (plus company-less ones) — see [la_recaida_kds_addon.md](../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md) for the model. Imported fields are restricted to `PRINTER_FIELDS = ["name", "station", "ip", "port", "auto_print", "active"]`.

Deliberate omissions on import: `company_id` and the `lr_floor_ids` / `lr_table_ids` routing scope. A restored printer therefore keeps its **existing** floor/table scope; only the transport settings (name, station, IP, port, auto-print, active) are rebound.

### `pos.category` section

Exported: `name` and `kds_station` for all categories. On import **only `kds_station`** is written (it is the routing authority for KDS tickets); category names are matched by id, not renamed.

### `ir.config_parameter` section

The four opening-checklist flags stored per terminal as
`la_recaida.pos_config.check.<kind>.<pos_config.id>` where `<kind>` ∈ `{printers, test_sale, pins, reports}` (keys of `CHECK_PARAMS`). The importer matches them with the compiled regex

```
CHECK_KEY_RE = ^la_recaida\.pos_config\.check\.(?:pins|printers|reports|test_sale)\.(\d+)$
```

and **discards any key whose trailing id differs from the target `pos.config`**, so importing a backup into another terminal never leaks checklist state.

---

## Export flow

```mermaid
sequenceDiagram
    autonumber
    participant U as Manager (web client)
    participant RCS as res.config.settings
    participant CFG as pos.config
    participant KDS as kds.printer / pos.category
    participant ICP as ir.config_parameter (sudo)
    participant EXP as lr.config.export

    U->>RCS: action_lr_export()
    RCS->>RCS: _lr_check_manager() -> lr_is_manager(user)
    alt not a POS manager
        RCS-->>U: AccessError ("Necesitas permisos de encargado...")
    end
    RCS->>RCS: lr_build_config_payload()
    RCS->>CFG: read(EXPORT_CONFIG_FIELDS, load=False)
    RCS->>KDS: search + read(PRINTER_FIELDS / CATEGORY_FIELDS)
    RCS->>ICP: search keys starting la_recaida.pos_config.check. and ending .<config_id>
    RCS->>EXP: create({name, data: BinaryBytes(json)})
    RCS-->>U: ir.actions.act_url -> /web/content/lr.config.export/<id>/data/<filename>?download=true
```

Filename convention: `la_recaida_pos_config_<config_id>.json`. The wizard record (`lr.config.export`) has `name` + `data` (binary) and a read-only form view with only a **Cerrar** button (`views/lr_config_export_views.xml`) — it exists purely as a download carrier.

### In-POS console export

`LrAdminScreen.exportConfig()` in `extra-addons/la_recaida_pos_admin/static/src/js/admin_screen.js` calls the RPC `pos.config.lr_config_export(config_id)` (implemented in `extra-addons/la_recaida_pos_admin/models/pos_config.py`), which instantiates a virtual `res.config.settings` with `pos_config_id` and returns `json.dumps(payload)` as a string; the browser then builds a `Blob` and downloads `la_recaida_pos_config_<id>.json`. See [la_recaida_pos_admin_addon.md](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon.md).

---

## Import flow

```mermaid
sequenceDiagram
    autonumber
    participant U as Manager
    participant W as lr.config.import
    participant CFG as pos.config
    participant PR as kds.printer
    participant CAT as pos.category
    participant ICP as ir.config_parameter (sudo)

    U->>W: upload JSON, click "Importar" (action_import)
    W->>W: lr_is_manager(user) check
    W->>W: raw size <= 8 MB, utf-8 decode, json.loads
    W->>W: payload["format"] == "la_recaida_pos_config.v1"
    W->>W: _lr_apply(payload)
    W->>CFG: browse(pos.config.id).exists() + company in env.companies
    W->>W: _lr_validate_config_values() per field type
    W->>PR: browse(id).exists() + company sanity
    W->>W: _lr_validate_printer_values()
    W->>CAT: browse(id).exists() + kds_station in selection
    W->>ICP: set_str() only keys matching CHECK_KEY_RE for this config id
    W->>CFG: write(changed only)
    W->>PR: write(values)
    W->>CAT: write({kds_station})
    W-->>U: act_window_close + success effect with counts
```

The success notification reports the applied volumes:
*Configuracion importada: 1 POS, N impresoras, M categorias y K parametros.*

### Validation rules

| Aspect | Rule | Failure mode |
|---|---|---|
| Permission | `lr_is_manager(env.user)` (POS manager or `base.group_system`) | `AccessError` |
| File size | `len(raw) <= 8_000_000` bytes | `UserError` "El archivo es demasiado grande." |
| Encoding / JSON | UTF-8 + `json.loads` | `UserError` "El archivo no es un JSON valido: …" |
| Format tag | `payload["format"] == "la_recaida_pos_config.v1"` | `UserError` "Formato de archivo no reconocido." |
| `pos.config` section | dict with integer `id`, record must exist | `UserError` "falta la seccion pos.config con un id valido" / "la configuracion POS <id> del archivo no existe en esta base" |
| Company scope | `config.company_id in env.companies` | `AccessError` |
| Field types | boolean → `type(v) is bool`; char/text → `False` or `str`; selection → `False` or member of options; integer → `False` or exact `int`; float → `False` or `int/float` (bool rejected); **any other field type is rejected** | `UserError` "El archivo no es valido para importar: valor no valido para <field>." |
| Printer rows | list of dicts, integer `id`, record must exist | `UserError` "impresora sin id valido…" / "la impresora <id> … no existe en esta base" |
| Printer company | printer company must be in `env.companies` and (when set) equal to `config.company_id` | `AccessError` |
| Printer values | `name`/`ip` non-empty `str`; `station` ∈ `{bar, kitchen}`; `port` int in `1..65535`; `auto_print`/`active` strict bool | `UserError` "valor no valido para <field> en una impresora" |
| Category rows | list of dicts with integer `id`, `kds_station` in the field's selection (`bar`/`kitchen`/`none`), record must exist | `UserError` |
| Params | must be a dict; values must be `str`; keys filtered by `CHECK_KEY_RE` **and** the id suffix must equal the target config id | `UserError` "valor no valido para el parametro <key>" |
| Unknown keys | Silently ignored (forward compatible: newer exports import into older databases) | — |

All validation happens **before** any write, so a rejected file leaves the terminal untouched.

### The "changed only" write optimisation

The importer never blind-writes `pos.config`:

```python
current = config.read(list(config_values), load=False)[0]
config_values = {k: v for k, v in config_values.items() if current.get(k) != value}
if config_values:
    config.write(config_values)
```

Reason documented in the code: *"the core rejects non-admin writes that merely contain `receipt_header`/`footer` keys, even when unchanged."* Filtering no-op keys keeps a POS manager (not `base.group_system`) able to import their own backup.

A second guard layer is `PosConfig.write()` in `extra-addons/la_recaida_pos_config/models/pos_config.py`, which raises `AccessError` for non-managers writing `_LR_CONFIG_ADMIN_FIELDS`. Because `lr_is_manager()` resolves to `res.users.lr_is_pos_manager()`, an importing manager always passes both checks.

### Identity semantics (important)

Restore is **id-bound and additive**, never destructive:

```mermaid
flowchart LR
    A["Row in JSON"] --> B{"record with that id exists?"}
    B -->|no| C["Import aborted with UserError<br/>(nothing written)"]
    B -->|yes| D{"company scope ok?"}
    D -->|no| E["AccessError"]
    D -->|yes| F["Write allowlisted fields on that record"]
```

* No `create`, no `unlink`, no de-duplication by name.
* Importing into a **different** database requires the ids to already exist there; the whole file is rejected otherwise. Cloning a till therefore means creating the shell records first, then importing.
* The in-POS console adds a stricter guard: `pos.config.lr_config_import(config_id, payload)` rejects files whose `pos.config.id` differs from the terminal you are standing at ("El archivo pertenece a otro punto de venta.") and then delegates to the same wizard (`lr.config.import.create(...)` + `action_import()`).

---

## Security model

```mermaid
flowchart TD
    USER["Any user"] --> G1{"lr_is_pos_manager?<br/>point_of_sale.group_pos_manager<br/>or base.group_system"}
    G1 -->|no| DNY["AccessError on export/import<br/>ACL blocks wizard access"]
    G1 -->|yes| OK["Export / Import allowed"]
    OK --> G2{"Company of pos.config in env.companies?"}
    G2 -->|no| DN2["AccessError"]
    G2 -->|yes| PROCEED["Apply"]
```

Layers, from outside in:

1. **ACL** (`extra-addons/la_recaida_pos_config/security/ir.access.csv`): `lr.config.export` and `lr.config.import` are `crud` for `la_recaida_pos_config.group_lr_config_manager`, `point_of_sale.group_pos_manager` and `base.group_system`. The settings buttons themselves are only rendered for `base.group_system,la_recaida_pos_config.group_lr_config_manager`.
2. **Manager authority**: `lr_is_manager()` in `res_config_settings.py` is a one-line delegate to `res.users.lr_is_pos_manager()` in `la_recaida_branding` — *the single authority for "POS manager"* across every `la_recaida_*` addon. Do not re-implement group checks locally.
3. **Record-level checks** inside `_lr_apply`: existence, multi-company access, printer↔terminal company match.
4. **`ir.config_parameter` writes are sudoed** (parameters are not writable by POS managers) but restricted by the `CHECK_KEY_RE` + config-id filter, so the escalation is bounded to the four checklist flags of one terminal.

---

## Operational notes & pitfalls

* **Wizard lifetime.** `lr.config.export` records are transient: the payload is deleted on vacuum, so the download URL only works shortly after generation. `lr.config.import` records are also transient and cleaned up automatically.
* **Receipt header/footer.** They travel in `pos.config` because `res.config.settings` exposes them as core fields; they are validated as `char`/`text`.
* **Open sessions.** Restoring configuration while a session is open is allowed by the backend, but the settings form warns *"Hay una sesion abierta en este POS…"* (`pos_has_active_session`) because some POS core fields are only pushed to the client at session start. Prefer restoring between shifts.
* **Logo and custom receipt info are not backed up** (`custom_logo`, `custom_phone`, `custom_email`, `custom_website`, `custom_receipt_address`, `use_header_or_footer`): they are outside `EXPORT_CONFIG_FIELDS`. Re-enter them in the control center / admin console.
* **Printers are matched by `kds.printer.id`**, not by name; after recreating a printer row on a new database, re-import the file only if the ids line up.
* **Categories are never created** — only their `kds_station` is re-routed. See [la_recaida_pos_config_menu_schedule.md](la_recaida_pos_config_menu_schedule.md) for the menu-related configuration handled separately.

---

## Related pages

| Topic | Page |
|---|---|
| Full control-center settings model, checklist flags, cash-printer summary | [la_recaida_pos_config_control_center.md](la_recaida_pos_config_control_center.md) |
| Menu schedule / vigency filtering | [la_recaida_pos_config_menu_schedule.md](la_recaida_pos_config_menu_schedule.md) |
| Addon overview (models, assets, groups) | [la_recaida_pos_config_addon.md](../la_recaida_pos_config_addon.md) |
| KDS printers and category stations | [la_recaida_kds_addon.md](../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md) |
| In-POS admin console (`lr_config_export` / `lr_config_import` RPCs) | [la_recaida_pos_admin_addon.md](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon.md) |
| Database + filestore backup script and `auto_backup` | [container_deployment_and_bootstrap.md](../../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md), [auto_backup_addon.md](../../Engineering,_deployment,_recovery,_and_data_lifecycle/auto_backup_addon.md) |
| `base.group_system` break-glass authority | [la_recaida_branding_addon.md](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md) |
