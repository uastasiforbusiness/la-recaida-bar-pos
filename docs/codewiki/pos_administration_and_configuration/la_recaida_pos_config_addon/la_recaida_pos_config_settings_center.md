# Settings Center (checklist, JSON backup and restore)

`la_recaida_pos_config_settings_center` is the configuration-backbone slice of the
`la_recaida_pos_config` add-on. It exposes three small, tightly coupled models that turn
the standard Odoo settings screen into the *Centro de control La Recaida* for a POS
terminal:

| Component | Kind | Responsibility |
|---|---|---|
| `ResConfigSettings` (`res.config.settings`) | TransientModel extension | Adds La Recaida fields/blocks to *Settings*, persists the opening **checklist** in `ir.config_parameter`, and triggers export/import. |
| `LrConfigExport` (`lr.config.export`) | TransientModel | Holds the generated JSON backup as a downloadable attachment-like record. |
| `LrConfigImport` (`lr.config.import`) | TransientModel | Validates and applies an uploaded JSON backup to `pos.config`, `kds.printer`, `pos.category` and the checklist parameters. |

Everything else in the add-on (menu scheduling, `pos.config` write guard) is documented in
the sibling pages [Menu scheduling](la_recaida_pos_config_menu_scheduling.md) and
[Access guard](la_recaida_pos_config_access_guard.md), and the add-on overview lives in
[la_recaida_pos_config_addon](../la_recaida_pos_config_addon.md).

---

## 1. Where this slice sits in the system

The module depends on `point_of_sale`, `pos_restaurant`, `pos_hr`, `l10n_mx`,
`la_recaida_kds` and `la_recaida_branding` (see
`extra-addons/la_recaida_pos_config/__manifest__.py`). The three models in this page depend
on those add-ons in very specific, asymmetric ways:

* **branding** owns the single authority for "is this user a POS manager"
  (`res.users.lr_is_pos_manager()`), see
  [la_recaida_branding_addon](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md).
  This slice only *calls* it, through the local wrapper `lr_is_manager()`.
* **kds** owns `kds.printer` (Ethernet ESC/POS printers) and the `kds_station` selection on
  `pos.category`; the backup payload reads and writes those records, see
  [la_recaida_kds_addon](../../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md).
* **pos_admin** is a *consumer* of this slice: the in-POS console exports and imports the
  same v1 payload by calling `res.config.settings.lr_build_config_payload()` and by creating
  an `lr.config.import` wizard, see
  [POS console API](../la_recaida_pos_admin_addon/pos_admin_core_models/pos_admin_core_models_console_api.md).

```mermaid
flowchart TD
    subgraph UI["Settings screen (backend)"]
        RSV["res_config_settings_views.xml<br/>blocks 9.1 and 9.2"]
    end

    subgraph SLICE["la_recaida_pos_config_settings_center"]
        RCS["ResConfigSettings<br/>res.config.settings"]
        EXP["LrConfigExport<br/>lr.config.export"]
        IMP["LrConfigImport<br/>lr.config.import"]
    end

    subgraph CTRL["Constants shared with other slices"]
        CP["CHECK_PARAMS"]
        ECF["EXPORT_CONFIG_FIELDS"]
        PF["PRINTER_FIELDS"]
        CF["CATEGORY_FIELDS"]
        LIM["lr_is_manager()"]
    end

    subgraph EXT["External models"]
        ICP["ir.config_parameter"]
        PC["pos.config"]
        KP["kds.printer"]
        CAT["pos.category"]
        RS["res.users.lr_is_pos_manager()"]
    end

    CONSOLE["POS console (la_recaida_pos_admin)<br/>lr_config_export / lr_config_import"]

    RSV --> RCS
    RCS --> CP
    RCS --> EXP
    RCS --> IMP
    RCS --> LIM
    LIM --> RS

    RCS -->|"set_bool / search"| ICP
    RCS -->|"read fields"| PC
    RCS -->|"pos_receipt_printer_ids summary"| PC

    EXP -->|"binary download"| RSV
    IMP --> ECF
    IMP --> PF
    IMP --> CAT
    IMP -->|"write validated values"| PC
    IMP -->|"write validated values"| KP
    IMP -->|"write kds_station"| CAT
    IMP -->|"set_str (sudo)"| ICP
    IMP --> LIM

    CONSOLE -->|"lr_build_config_payload()"| RCS
    CONSOLE -->|"creates wizard"| IMP
```

---

## 2. `ResConfigSettings`: the control panel model

File: `extra-addons/la_recaida_pos_config/models/res_config_settings.py`.

### 2.1 Delegated configuration fields

Most visible fields are plain `related` fields onto the selected `pos_config_id`, so no
duplicate storage exists — the settings screen becomes a front end for the terminal
configuration:

| Field | Target | Writable |
|---|---|---|
| `lr_theme` | `pos_config_id.lr_theme` (`dark` / `light`) | yes |
| `lr_floor_view` | `pos_config_id.lr_floor_view` (`kanban` / `grid`) | yes |
| `lr_menu_filter` | `pos_config_id.lr_menu_filter` | yes |
| `lr_cash_float_amount` | `pos_config_id.lr_cash_float_amount` (Monetary) | yes |
| `lr_drawer_require_note` | `pos_config_id.lr_drawer_require_note` | yes |
| `lr_drawer_deposit_required` | `pos_config_id.lr_drawer_deposit_required` | yes |
| `lr_drawer_block_clocked_in` | `pos_config_id.lr_drawer_block_clocked_in` | yes |
| `lr_require_open_drawer` | `pos_config_id.lr_require_open_drawer` | yes |
| `company_currency_id` | `company_id.currency_id` | read-only (currency carrier) |

The monetary field uses `company_currency_id` as `currency_field` because
`res.config.settings` has no native currency of its own.

### 2.2 Opening checklist (`lr_check_*`)

Four booleans model the "checklist de apertura" of a terminal:

| Field | `ir.config_parameter` key (suffixed with `.<pos_config id>`) |
|---|---|
| `lr_check_printers` | `la_recaida.pos_config.check.printers.N` |
| `lr_check_test_sale` | `la_recaida.pos_config.check.test_sale.N` |
| `lr_check_pins` | `la_recaida.pos_config.check.pins.N` |
| `lr_check_reports` | `la_recaida.pos_config.check.reports.N` |

The mapping lives in the module-level dictionary `CHECK_PARAMS`, which is also imported by
the POS console (`la_recaida_pos_admin`) to render the same checklist in the POS UI.

```mermaid
sequenceDiagram
    participant V as Settings form
    participant S as ResConfigSettings
    participant P as ir.config_parameter (sudo)

    V->>S: open form (depends on pos_config_id)
    S->>P: search key in computed keys
    P-->>S: rows key/value
    S->>S: _compute_lr_checks evaluates values in True/true/1
    V->>S: user ticks lr_check_pins
    S->>S: _inverse_lr_check_pins -> _lr_write_check
    S->>S: _lr_is_manager() via res.users.lr_is_pos_manager()
    alt not manager
        S-->>V: AccessError "Necesitas permisos de encargado..."
    else manager
        S->>P: set_bool("la_recaida.pos_config.check.pins.<id>", value)
    end
```

Design notes:

* The fields are **computed + inverse**, so `res.config.settings` never stores them; the
  parameters are the single source of truth across terminals and companies.
* `_compute_lr_checks` batches the lookup: it collects every needed key for the recordset in
  one `search`, avoiding a query per field per record.
* The values are stored as *booleans* (`set_bool`), while the compute accepts the
  `True/true/1` spellings to stay tolerant of values written by other tools.
* Writing requires manager rights (`_lr_is_manager()`); the view complements this by setting
  `readonly="not lr_can_manage"` on the four fields.

### 2.3 Read-only cash-printer summary

`lr_cash_printer_name`, `lr_cash_printer_ip`, `lr_cash_printer_lna`,
`lr_cash_printer_cashdrawer`, `lr_cash_printer_paper` and `lr_cash_printer_timeout` are
computed from the **first** `pos.printer` in `pos_receipt_printer_ids` (`sudo()`), i.e. the
printer that actually charges at the till. They store nothing and are rendered
`readonly="1"` in the view: the real values live in `pos.printer` (receipt type) and are
edited through the dedicated action buttons declared in
`views/res_config_settings_views.xml`:

* `la_recaida_kds.action_kds_printer` — KDS printers (IP/port)
* `action_lr_pos_printer_receipt` — `pos.printer` filtered by `use_type = 'receipt'`
* `action_lr_pos_printer_preparation` — `pos.printer` filtered by `use_type = 'preparation'`

When the terminal has no receipt printer, the name field falls back to the translated string
*"Sin impresora de recibos"* and all other fields stay `False` instead of producing a
half-built summary. Paper size labels are resolved through
`pos.printer._fields["paper_size"]._description_selection(env)` so the human label matches
whatever the core defines.

### 2.4 Manager capability flag

`lr_can_manage` is computed with `@api.depends_context("uid")` and mirrors
`lr_is_manager(record.env.user)`. The view uses it to grey out the checklist and to hide
manager-only buttons, but it is *informational only*: every server-side action re-checks
permissions.

---

## 3. The v1 backup format

The export format is a JSON document identified by `"format": "la_recaida_pos_config.v1"`.
It is built by one private method shared by the settings screen and the POS console:

```mermaid
flowchart LR
    RCS["res.config.settings.lr_build_config_payload()"] --> DOC["payload dict"]
    DOC --> A["pos.config<br/>EXPORT_CONFIG_FIELDS + id"]
    DOC --> B["kds.printer<br/>PRINTER_FIELDS"]
    DOC --> C["pos.category<br/>CATEGORY_FIELDS"]
    DOC --> D["ir.config_parameter<br/>checklist keys for this config"]
```

| Section | Content | Query used |
|---|---|---|
| `pos.config` | The `EXPORT_CONFIG_FIELDS` values of `pos_config_id` plus its `id` | `config.read(EXPORT_CONFIG_FIELDS, load=False)` |
| `kds.printer` | Every printer of the terminal's company **or** with no company | `search([("company_id", "in", (config.company_id.id, False))])` |
| `pos.category` | All categories with `name` and `kds_station` | `search([])` |
| `ir.config_parameter` | Only checklist keys ending with `.<config id>` | `search([("key", "like", "la_recaida.pos_config.check.%")])` filtered by prefix/suffix |

`EXPORT_CONFIG_FIELDS` is a flat allow-list (name, tax/price options, receipt header/footer,
session closing mode and hour, printing flags, cash control, theme/floor/menu options, …).
Anything not listed is deliberately **not** part of the backup, which keeps the format stable
when new core fields appear.

`PRINTER_FIELDS = ["name", "station", "ip", "port", "auto_print", "active"]` mirrors the
`kds.printer` fields validated at import; `CATEGORY_FIELDS = ["name", "kds_station"]` mirrors
`pos.category`. Note that the printer read uses `load=False`, so values are typed Python
objects (not display strings) — this is what makes the import validation by type meaningful.

### 3.1 Exporting

`action_lr_export()`:

1. `self._lr_check_manager()` — raises `AccessError` for non-managers.
2. Builds the payload with `lr_build_config_payload()`.
3. Creates an `lr.config.export` record whose `data` is a `BinaryBytes` payload carrying the
   filename `la_recaida_pos_config_<id>.json`, and whose `name` holds the same filename.
4. Returns an `ir.actions.act_url` to
   `/web/content/lr.config.export/<wizard id>/data/<filename>?download=true`.

`LrConfigExport` itself is intentionally trivial (`name` Char + `data` Binary, both
`readonly`); its job is to give the browser a record to stream. The matching form views are
`views/lr_config_export_views.xml` and `views/lr_config_import_views.xml`
(`extra-addons/la_recaida_pos_config/__manifest__.py`).

### 3.2 Importing: entry points

`action_lr_import()` performs the manager check and opens the `lr.config.import` wizard in
`target: "new"` (a modal), named *"Importar configuracion POS"*. The wizard's form only asks
for a file, then `action_import()` runs the pipeline below.

---

## 4. `LrConfigImport`: validation pipeline

File: `extra-addons/la_recaida_pos_config/models/lr_config_import.py`.

The pipeline is deliberately **validate-everything-then-write**: all sections are parsed and
checked into `*_plan` lists before a single record is modified. The only exception is the
writes themselves, which happen in a fixed order at the end of `_lr_apply()`.

```mermaid
flowchart TD
    A["action_import()"] --> B{"lr_is_manager(user)?"}
    B -- no --> X1["AccessError"]
    B -- yes --> C{"len(raw) <= 8,000,000 bytes?"}
    C -- no --> X2["UserError: archivo demasiado grande"]
    C -- yes --> D["json.loads(utf-8)"]
    D -- error --> X3["UserError: JSON invalido"]
    D --> E{"dict and format == la_recaida_pos_config.v1?"}
    E -- no --> X4["UserError: formato no reconocido"]
    E -- yes --> F["_lr_apply(payload)"]
    F --> G["validate pos.config id, existence, company access"]
    G --> H["validate config values by field type"]
    H --> I["validate kds.printer rows + company match"]
    I --> J["validate pos.category rows + kds_station option"]
    J --> K["collect checklist params matching CHECK_KEY_RE for this config"]
    K --> L["diff-write pos.config (only real changes)"]
    L --> M["write printers, categories, params"]
    M --> N["close wizard + success notification with counts"]
```

### 4.1 Hard limits and shape checks

* Manager-only (`AccessError`).
* Maximum size **8 000 000 bytes**.
* Must decode as UTF-8 JSON, be a `dict`, and carry `format == "la_recaida_pos_config.v1"`.
* `pos.config` section must be a dict with an integer `id`; the record must exist and belong
  to one of the user's allowed companies (`config.company_id not in env.companies` →
  `AccessError`).
* `kds.printer` and `pos.category` must be **lists** of dicts with integer ids;
  `ir.config_parameter` must be a dict.

### 4.2 Type-safe value validation

`_lr_validate_config_values()` walks the incoming keys through `config._fields[key]` and
validates by Odoo field type:

| Field type | Accepted value |
|---|---|
| `boolean` | `type(value) is bool` (strict — `0`/`1` rejected) |
| `char`, `text` | `False` or `str` |
| `selection` | `False` or one of the declared keys |
| `integer` | `False` or exact `int` via `_is_int` (booleans rejected) |
| `float` | `False` or `int`/`float`, booleans rejected |
| anything else | rejected |

The helper `_is_int(value)` uses `type(value) is int` (not `isinstance`) precisely so that
JSON `true`/`false` cannot slip in as `1`/`0`. Because the payload was produced with
`load=False` reads, the types line up with what the ORM returns.

`_lr_validate_printer_values()` applies the same idea to the fixed printer schema: `name`
and `ip` must be non-empty strings, `station` ∈ `{bar, kitchen}`, `port` an `int` in
1…65535, `auto_print`/`active` strict booleans. Categories are validated against the live
`kds_station` selection of `pos.category`, so adding a station in `la_recaida_kds`
automatically widens what can be imported.

### 4.3 Checklist key filtering

Only checklist parameters that belong to the configuration being imported are accepted. The
regular expression is built once at import time from `CHECK_PARAMS`:

```python
_CHECK_SUFFIXES = "|".join(sorted({key.rsplit(".", 1)[-1] for key in CHECK_PARAMS.values()}))
CHECK_KEY_RE = re.compile(r"^la_recaida\.pos_config\.check\.(?:%s)\.(\d+)$" % _CHECK_SUFFIXES)
```

`_lr_apply()` requires `match.group(1) == str(config.id)`, so a backup for terminal *A*
cannot write the checklist of terminal *B*. Non-string values are rejected.

### 4.4 Write phase and the diff-write subtlety

Writes happen in this order, all inside the wizard's transaction:

1. **`pos.config`** — only keys in `EXPORT_CONFIG_FIELDS`. The payload is first re-read from
   the record and **filtered down to values that actually differ**:

   ```python
   current = config.read(list(config_values), load=False)[0]
   config_values = {k: v for k, v in config_values.items() if current.get(k) != v}
   ```

   The comment in the code explains why: the core rejects non-admin writes whose payload
   merely *contains* `receipt_header`/`receipt_footer` keys, even when unchanged. Diffing
   keeps a manager's import working for the rest of the fields.
2. **`kds.printer`** — each planned printer is written with its validated subset.
3. **`pos.category`** — `kds_station` written per category.
4. **`ir.config_parameter`** — written with `sudo()` via `set_str` (string values, matching
   how `CHECK_PARAMS` are stored and how `_compute_lr_checks` reads them).

The returned summary (`config`, `printers`, `categories`, `params`) feeds the success
notification effect attached to the `ir.actions.act_window_close` action, so the user sees
how many records were touched instead of guessing.

### 4.5 Error reporting

Every rejection goes through `_lr_invalid(detail)`, which raises `UserError` with the
translated prefix *"El archivo no es valido para importar: %s."* Details name the offending
field, printer, category or configuration id, which is what makes a failed import
diagnosable without opening the JSON by hand. All messages use the Odoo 20 `env._()`
translation API.

---

## 5. Security model of this slice

Two orthogonal mechanisms are in play and they must not be confused:

```mermaid
flowchart LR
    G1["group_lr_config_viewer<br/>implies point_of_sale.group_pos_user"] --> VIEW["Settings block visibility"]
    G2["group_lr_config_manager<br/>implies viewer + group_pos_manager"] --> VIEW
    VIEW --> UI["app La Recaida<br/>blocks 1..9"]
    UI --> ACT["Export / Import buttons"]
    ACT --> MGR["res.users.lr_is_pos_manager()<br/>(group_pos_manager OR base.group_system)"]
    MGR --> OK["Access granted"]
    MGR --> KO["AccessError"]
```

* **UI visibility** is group-driven: the *La Recaida* app and its nine blocks are rendered
  only for `base.group_system` or `la_recaida_pos_config.group_lr_config_viewer`
  (`extra-addons/la_recaida_pos_config/security/la_recaida_pos_config_security.xml`,
  `views/res_config_settings_views.xml`). The backup buttons live in a setting with
  `groups="base.group_system,la_recaida_pos_config.group_lr_config_manager"`.
* **Runtime authorization** never consults those groups. `lr_is_manager(user)` is a
  one-line delegate to `user.lr_is_pos_manager()`, the single authority defined in
  `la_recaida_branding`. Any module that redefined the check would drift from the POS
  console, which resolves permissions the same way.

Server-side enforcement points in this slice:

| Call | Guard |
|---|---|
| `_lr_write_check()` (checklist inverse) | `_lr_is_manager()` → `AccessError` |
| `action_lr_export()` / `action_lr_import()` | `_lr_check_manager()` → `AccessError` |
| `LrConfigImport.action_import()` | `lr_is_manager(self.env.user)` → `AccessError` |
| Import of a config/company not reachable by the user | `config.company_id not in self.env.companies` → `AccessError` |
| Import of a printer from another company | `printer.company_id not in self.env.companies` → `AccessError` |

Note `_lr_check_manager()` is the settings-screen wrapper; the wizard re-enters
`lr_is_manager` directly because it is a distinct model with no `pos_config_id`.

---

## 6. Interaction with the rest of the add-on

* **POS console reuse.** `la_recaida_pos_admin` exposes `lr_config_export(config_id)` and
  `lr_config_import(config_id, payload)` on `pos.config`. Both run
  `_lr_admin_require_manager()`, then:
  * export → `res.config.settings.new({"pos_config_id": config.id}).lr_build_config_payload()`
    and `json.dumps(...)`;
  * import → same 8 MB / format checks, an extra check that
    `payload["pos.config"]["id"] == config.id` (*"El archivo pertenece a otro punto de
    venta"*), then creation of an `lr.config.import` wizard with `BinaryBytes` and a call to
    `action_import()`.

  This is why `lr_build_config_payload()` is decorated `@api.private` and documented as the
  backup builder: it is the one place where the v1 format is produced.
* **`pos.config` write guard.** Importing `pos.config` values goes through
  `PosConfig.write()`, where the sibling slice enforces manager-only writes for the
  administrative field set (`_LR_CONFIG_ADMIN_FIELDS`) — see
  [Access guard](la_recaida_pos_config_access_guard.md). A manager import passes; a viewer
  never reaches `_lr_apply()` in the first place.
* **Menu scheduling.** `lr_menu_filter` (delegated to `pos_config_id` here) is the switch
  consumed by [Menu scheduling](la_recaida_pos_config_menu_scheduling.md) and included in
  `EXPORT_CONFIG_FIELDS`, so backups carry the filter state.
* **Branding theme.** `lr_theme` is the terminal theme toggled by the branding POS shell; it
  is delegated through settings and backed up as part of the payload.

---

## 7. Maintenance notes and gotchas

1. **Adding a backed-up field** means editing `EXPORT_CONFIG_FIELDS` only. Validation for
   the new key is automatic for `boolean/char/text/selection/integer/float`; any other field
   type will be rejected by `_lr_validate_config_values()` by design.
2. **Adding a printer field** requires touching `PRINTER_FIELDS` *and*
   `_lr_validate_printer_values()` — the two lists are intentionally parallel but not
   generated from one another.
3. **Adding a category field** currently assumes only `kds_station` is importable;
   `CATEGORY_FIELDS` is only used for export.
4. **Checklist keys are config-scoped.** Anything written outside the
   `la_recaida.pos_config.check.<kind>.<config id>` shape is invisible both to the compute
   and to the importer. Changing the prefix in `CHECK_PARAMS` orphans existing values.
5. **Never bypass `lr_is_manager`.** It is the only sanctioned way to ask "is this a
   manager"; the security groups exist for menu/field visibility, not for authorization.
6. **Format changes require a new version tag.** `"la_recaida_pos_config.v1"` is compared
   literally on import; older backups must keep working or be migrated explicitly.
7. **CSV/Excel safety** is handled elsewhere on purpose: the console's CSV export uses
   `_lr_csv_cell()` to neutralize formula-leading strings, which is not a concern of the JSON
   backup (JSON never reaches a spreadsheet engine directly).

---

## 8. Related pages

* [la_recaida_pos_config_addon](../la_recaida_pos_config_addon.md) — add-on overview
* [Menu scheduling](la_recaida_pos_config_menu_scheduling.md) — `lr.pos.menu` and `lr_menu_filter`
* [Access guard](la_recaida_pos_config_access_guard.md) — `pos.config` write restrictions
* [POS console API](../la_recaida_pos_admin_addon/pos_admin_core_models/pos_admin_core_models_console_api.md) — backend methods that reuse this backup format
* [la_recaida_branding_addon](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md) — owner of `lr_is_pos_manager()`
* [la_recaida_kds_addon](../../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md) — `kds.printer` and `pos.category.kds_station`
