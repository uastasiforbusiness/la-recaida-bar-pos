# Menú Scheduling — `la_recaida_pos_config` (vigencia de menús del POS)

## Purpose

This sub-module of `la_recaida_pos_config` implements **time-boxed POS menus**
(*menús con vigencia*): a named set of `pos.category` records that is only
"current" during a configured date range, weekday set and local hour window.
When the per-terminal flag `pos.config.lr_menu_filter` is enabled, the Point of
Sale front-end restricts the catalog (product list, category selector and the
salon menu sidebar) to the categories of the menus that are valid **right now**.

The feature is deliberately **fail-open**: if the flag is off, or if no menu is
currently valid, the full catalog remains available so a sale is never blocked.

| Concern | Component |
| --- | --- |
| Menu definition + validity rules | `extra-addons/la_recaida_pos_config/models/lr_pos_menu.py::LrPosMenu` |
| Model inclusion in the POS data load | `extra-addons/la_recaida_pos_config/models/pos_session.py::PosSession` |
| Front-end model registration | `extra-addons/la_recaida_pos_config/static/src/js/menu_model.js::LrPosMenu` |
| Front-end validity + catalog filtering | `extra-addons/la_recaida_pos_config/static/src/js/menu_filter.js::lrMenuIsCurrent` |
| Enabling switch | `pos.config.lr_menu_filter` (see [access guard](la_recaida_pos_config_access_guard.md)) |
| Admin screens / banner templates | `views/lr_pos_menu_views.xml`, `static/src/xml/menu_filter.xml` |

---

## Architecture

```mermaid
flowchart TB
    subgraph Backend["Odoo backend (Python)"]
        MENU["lr.pos.menu<br/>LrPosMenu"]
        CFG["pos.config.lr_menu_filter<br/>Boolean toggle"]
        SESSION["pos.session<br/>_load_pos_data_models"]
        SETTINGS["res.config.settings<br/>lr_menu_filter (related)"]
        VIEWS["views/lr_pos_menu_views.xml<br/>list / form / search / action"]
    end

    subgraph Assets["POS asset bundle (point_of_sale._assets_pos)"]
        MODELJS["menu_model.js<br/>LrPosMenu extends Base"]
        FILTERJS["menu_filter.js<br/>lrMenuIsCurrent + patches"]
        XML["menu_filter.xml<br/>banner QWeb inherit"]
    end

    subgraph Client["POS front-end runtime"]
        STORE["PosStore<br/>_lrActiveMenus / _lrAllowedCategoryIds"]
        CATSEL["CategorySelector"]
        SALON["LrSalonMenu (la_recaida_branding)"]
        PRODUCTS["filterExcludedProducts -> catalog"]
    end

    SETTINGS --> CFG
    VIEWS --> MENU
    CFG --> STORE
    MENU -->|"_load_pos_data_domain + _load_pos_data_fields"| SESSION
    SESSION -->|"loads lr.pos.menu payload"| MODELJS
    MODELJS --> STORE
    FILTERJS --> STORE
    FILTERJS --> CATSEL
    FILTERJS --> SALON
    STORE --> PRODUCTS
    XML --> CATSEL
    XML --> SALON
```

### Backend model: `lr.pos.menu`

`LrPosMenu` inherits `pos.load.mixin` so it participates in the standard POS
data-loading pipeline, and it declares `_order = "sequence, name"`.

| Field | Type | Notes |
| --- | --- | --- |
| `name` | Char, required, translatable | e.g. "Comida", "Cena", "Happy hour" |
| `sequence` | Integer (default 10) | Drag handle ordering in the list view |
| `active` | Boolean (default True) | Archived menus are excluded from the POS payload |
| `config_id` | Many2one `pos.config`, required, `ondelete=cascade`, indexed | A menu belongs to exactly one terminal |
| `company_id` | Many2one, related `config_id.company_id`, stored | Multi-company isolation |
| `category_ids` | Many2many `pos.category` | The categories that compose the menu |
| `date_from` / `date_to` | Date | Optional absolute validity window |
| `hour_from` / `hour_to` | Float (defaults `0.0` / `24.0`) | Local POS hours; `hour_to < hour_from` means the window crosses midnight |
| `monday` … `sunday` | Boolean (default True) | Weekday mask |
| `is_current` | Boolean, computed + searchable, not stored | "Vigente ahora", evaluated in memory |
| `note` | Text | Free-form note |

Validation constraints (all raise `ValidationError`):

* `_check_hours` — both hours must be within `0.0 … 24.0`.
* `_check_dates` — `date_to` cannot precede `date_from`.
* `_check_weekdays` — at least one weekday must be selected.

### POS data loading

`PosSession._load_pos_data_models` appends `"lr.pos.menu"` to the list of models
returned by `super()`, which makes Odoo download the records to the browser.
`LrPosMenu` then narrows the payload:

* `_load_pos_data_domain(data)` — `[("config_id", "=", config.id), ("active", "=", True)]`,
  or `[("id", "=", 0)]` when no `pos.config` record is present in `data`
  (defensive guard against an empty payload).
* `_load_pos_data_fields(config)` — id, name, sequence, config_id, category_ids,
  date window, hour window and the seven weekday booleans. `active` and
  `is_current` are intentionally **not** shipped: validity is recomputed in the
  browser so a session open across a boundary flips menus without a reload.

### Front-end registration: `menu_model.js`

`LrPosMenu` is a thin `Base` subclass (`static pythonModel = "lr.pos.menu"`)
registered into the `pos_available_models` registry. Without this class Odoo
downloads the records but never exposes them under `pos.models["lr.pos.menu"]`.

---

## Validity evaluation

The same rules exist twice — Python (`_lr_is_current`) and JavaScript
(`lrMenuIsCurrent`) — because the POS evaluates "now" continuously while the
back-office computes it once per view.

```mermaid
flowchart TD
    A["Start: menu + moment/now"] --> B{"active?"}
    B -- No --> F["false"]
    B -- Yes --> C{"weekday flag for today?"}
    C -- No --> F
    C -- Yes --> D{"date_from set and today < date_from?"}
    D -- Yes --> F
    D -- No --> E{"date_to set and today > date_to?"}
    E -- Yes --> F
    E -- No --> G["minutes = hour*60 + minute<br/>start = round(hour_from*60)<br/>end = round(hour_to*60)"]
    G --> H{"start == end?"}
    H -- Yes --> T["true (all day)"]
    H -- No --> I{"start < end?"}
    I -- Yes --> J{"start <= minutes < end?"}
    J -- Yes --> T
    J -- No --> F
    I -- No --> K["crosses midnight:<br/>minutes >= start OR minutes < end"]
    K -- Yes --> T
    K -- No --> F
```

Notes on semantics:

* Intervals are **half-open** `[start, end)`. `hour_from = 0.0`, `hour_to = 24.0`
  yields `start = 0`, `end = 1440` and therefore matches every minute of the day.
* `hour_to < hour_from` is a midnight-crossing window (e.g. dinner `18:00 → 02:00`).
* `start == end` is interpreted as "unrestricted", avoiding a dead menu.
* The Python side resolves "now" through
  `fields.Datetime.context_timestamp(record, fields.Datetime.now())`, i.e. the
  **user's timezone**. The JavaScript side uses the **POS device's local clock**
  (`new Date()`); both must agree with the store's local time or a menu may
  switch at a different minute in the back-office vs. the terminal.
* Date comparison is string-based in JavaScript on `YYYY-MM-DD` values produced
  by the JSON-ified `Date` fields, which is lexicographically equivalent to a
  chronological comparison.

### Searchable computed field

`is_current` has no database column, so `_search_is_current` implements the
domain manually:

* Returns `NotImplemented` for any operator other than `=` / `!=` (Odoo then
  falls back to a client-side filter).
* Otherwise it searches the whole recordset, filters in memory with
  `_lr_is_current()` and returns `[("id", "in", ids)]`; `!=` inverts the
  expectation.

This is what makes the search view filter **"Vigentes ahora"**
(`[('is_current', '=', True)]`) and the default action context
`{'search_default_current': 1}` work. Because it loads every menu into memory,
it is acceptable only because the table is small (a handful of rows per
terminal) — keep that assumption in mind if menus ever become per-product.

---

## Catalog filtering in the POS

`menu_filter.js` patches three classes.

### `PosStore`

| Method | Behaviour |
| --- | --- |
| `_lrActiveMenus()` | Reads `pos.models["lr.pos.menu"].getAll()` and keeps the entries where `lrMenuIsCurrent(menu, now)` holds. |
| `_lrAllowedCategoryIds()` | Returns `null` when `config.lr_menu_filter` is off **or** no menu is active (fail-open); otherwise a `Set` of allowed `pos.category` ids, expanded with `category.getAllChildren()` so sub-categories of a menu category are included. Resolves both object-shaped and id-shaped `category_ids` entries. |
| `filterExcludedProducts(products)` | Calls `super`, then filters by `product.pos_categ_ids` intersecting the allowed set when one exists. |

### `CategorySelector`

* `getCategoriesAndSub()` filters the category list with the allowed set.
* `lrActiveMenuNames()` joins the active menu names with `" · "` and feeds the
  banner rendered by `static/src/xml/menu_filter.xml`.

### `LrSalonMenu` (from `la_recaida_branding`)

* `categories()` and `products()` apply the same allowed-set restriction, so the
  salon sidebar picker stays consistent with the main catalog.
* `lrActiveMenuNames()` is reused for the sidebar banner.

```mermaid
sequenceDiagram
    participant Admin as Back-office
    participant Python as lr.pos.menu / pos.session
    participant Loader as POS data loader
    participant Store as PosStore
    participant UI as CategorySelector + LrSalonMenu

    Admin->>Python: create menu (categories, dates, hours, weekdays)
    Loader->>Python: _load_pos_data_models + _load_pos_data_domain
    Python-->>Loader: active menus of this config with schedule fields
    Loader->>Store: instantiate LrPosMenu records (pos_available_models)
    UI->>Store: _lrAllowedCategoryIds()
    Store->>Store: filter by lrMenuIsCurrent(menu, new Date())
    alt flag off or no active menu
        Store-->>UI: null (full catalog)
    else at least one active menu
        Store-->>UI: Set of allowed category ids (incl. children)
    end
    UI-->>UI: filter categories, products and render "Menú vigente" banner
```

Front-end edge guard: `lrMenuIsCurrent` also checks `menu.active === false`.
Because `active` is not part of `_load_pos_data_fields`, that condition is a
defensive no-op in practice — the server-side domain already restricts the
payload to active records.

---

## Administration and UI surfaces

| Surface | Detail |
| --- | --- |
| Menu entry | **Menús del POS** — `menuitem menu_lr_pos_menu`, parent `point_of_sale.menu_point_root`, sequence 31, groups `la_recaida_pos_config.group_lr_config_viewer` and `base.group_system` |
| Action | `action_lr_pos_menu` — window action `list,form`, default context `search_default_current=1` |
| List view | Success decoration when `is_current`, muted when not; drag handle on `sequence`; `hour_from` / `hour_to` shown with `float_time` |
| Form view | "Archivado" ribbon, `Vigencia` group (dates + hours), `Días de la semana` group, `company_id` restricted to `base.group_multi_company` |
| Search view | `Vigentes ahora` (`is_current = True`), `Archivados`, group-by `config_id` |
| Settings | `res.config.settings.lr_menu_filter` (related, `readonly=False`) — see [settings center](la_recaida_pos_config_settings_center.md) |
| POS banner | `point_of_sale.CategorySelector` and `la_recaida_branding.LrSalonMenu` QWeb extensions showing "Menú vigente: …" only when the flag is on and a menu is active |

Asset wiring (from `extra-addons/la_recaida_pos_config/__manifest__.py`, key
`point_of_sale._assets_pos`): `static/src/js/menu_model.js`,
`static/src/js/menu_filter.js`, `static/src/xml/menu_filter.xml`.
The view file `views/lr_pos_menu_views.xml` is listed in `data` **before**
`views/res_config_settings_views.xml` because the settings screen references the
menu action.

---

## Relationships to other modules

| Module / page | Relationship |
| --- | --- |
| [la_recaida_pos_config_addon](../la_recaida_pos_config_addon.md) | Parent add-on; provides the asset bundle, security groups and views this sub-module depends on. |
| [la_recaida_pos_config_access_guard](la_recaida_pos_config_access_guard.md) | Owns `pos.config.lr_menu_filter` and the manager-only `write()` guard; the flag documented here is defined there. |
| [la_recaida_pos_config_settings_center](la_recaida_pos_config_settings_center.md) | Exposes `lr_menu_filter` in `res.config.settings` and the config export/import payloads. |
| [la_recaida_branding — POS shell](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_pos_shell.md) | Provides `LrSalonMenu`, whose `categories()`/`products()` are patched and whose header hosts the "Menú vigente" banner. |
| POS administration overview | [pos_administration_and_configuration](../../pos_administration_and_configuration.md) — module index for the administration domain. |

Dependency chain declared in the manifest: `point_of_sale`, `pos_restaurant`,
`pos_hr`, `l10n_mx`, `la_recaida_kds`, `la_recaida_branding`. `pos.load.mixin`
and the `pos.models` registry come from `point_of_sale`; `LrSalonMenu` comes
from `la_recaida_branding`.

---

## Operational notes and limits

* **Configuration is per terminal.** A menu with the same categories must be
  created for each `pos.config`; there is no company-wide menu template.
* **No caching of validity.** Both layers recompute on every call; the POS
  re-evaluates on each render of the category selector / sidebar, so a menu
  boundary is picked up without reloading the session.
* **Existing orders are untouched.** Filtering only affects what can be *added*
  (`filterExcludedProducts`, `products()`); lines already in an open order stay
  visible and payable.
* **Timezone assumption.** Because Python uses the user's timezone and JavaScript
  the device clock, keep POS devices and back-office users on the same timezone
  (the project runs under `l10n_mx`) to avoid one-minute-to-hours discrepancies
  around menu boundaries.
* **Performance.** `_search_is_current` performs an in-memory scan of the whole
  `lr.pos.menu` table on each search; this is fine for a per-terminal menu list
  but should be revisited if the table grows substantially.
