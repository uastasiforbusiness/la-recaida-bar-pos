# La Recaida POS Config Addon (`la_recaida_pos_config`)

## Purpose

`la_recaida_pos_config` (manifest: *"La Recaida POS Config"*, `20.0.1.4.0`, category *Point of Sale*, LGPL-3) is the
**configuration control center** for every La Recaída point of sale. It is a thin, additive Odoo addon — it defines
almost no new business data — and instead concentrates three cross-cutting concerns that the POS core does not solve:

| Concern | What the addon does |
| --- | --- |
| **Back-office settings center** | Re-groups the relevant `res.config.settings` fields into a single nine-block *"La Recaida"* app panel, persists an opening checklist per POS in `ir.config_parameter`, and ships a JSON backup/restore format for terminal configuration. |
| **Time-boxed POS menus** | Introduces `lr.pos.menu`: a named set of `pos.category` records valid on given dates, weekdays and hours. When enabled, the POS catalog is filtered down to the categories of the menus that are current *now* (falling back to the full catalog when no menu is current). |
| **Configuration writes guard** | Closes the Odoo 20 privilege gap where `point_of_sale.group_pos_user` can write `pos.config`: administrative La Recaída fields are only writable by a POS manager, and modifier groups gain enforced min/max selection limits. |

Because the addon never duplicates state, it is completely reversible: removing it leaves the core `pos.config`,
`pos.printer` and `pos.category` records untouched.

## Architecture Overview

```mermaid
flowchart TB
    subgraph Addon["la_recaida_pos_config"]
        SC["Settings center<br/>(res.config.settings, lr.config.export, lr.config.import)"]
        MS["Menu scheduling<br/>(lr.pos.menu + POS asset patches)"]
        AG["Access guard<br/>(pos.config write, modifier limits)"]
    end

    subgraph Deps["Depends (manifest)"]
        CORE["point_of_sale / pos_restaurant / pos_hr / l10n_mx"]
        KDS["la_recaida_kds<br/>kds.printer, pos.category.kds_station"]
        BRAND["la_recaida_branding<br/>res.users.lr_is_pos_manager, LrSalonMenu"]
    end

    subgraph Peers["Sibling addon consuming this API"]
        ADMIN["la_recaida_pos_admin<br/>in-POS admin console"]
        EMP["la_recaida_employees<br/>drawer fields on pos.config"]
    end

    SC -->|"CHECK_PARAMS, EXPORT_CONFIG_FIELDS,<br/>lr_build_config_payload()"| ADMIN
    SC -->|"reads/writes lr_cash_float_amount,<br/>lr_drawer_*"| EMP
    SC -->|"kds.printer / kds_station<br/>export and import"| KDS
    AG -->|"lr_is_pos_manager()"| BRAND
    MS -->|"patch LrSalonMenu"| BRAND
    MS -->|"pos.load.mixin (base)"| CORE
    AG -->|"pos.config, product.template.attribute.line"| CORE
```

### Addon layout

```
extra-addons/la_recaida_pos_config/
├── __init__.py                       # imports .models
├── __manifest__.py                   # deps, data files, POS asset bundle
├── models/
│   ├── res_config_settings.py        # settings panel, checklist, export payload builder
│   ├── lr_config_export.py           # TransientModel holding the JSON download
│   ├── lr_config_import.py           # validated JSON restore
│   ├── lr_pos_menu.py                # lr.pos.menu (validity windows)
│   ├── pos_session.py                # registers lr.pos.menu in POS data loading
│   ├── pos_config.py                 # lr_theme / lr_floor_view / lr_menu_filter + write guard
│   └── product_template_attribute_line.py  # lr_min_select / lr_max_select + order-line check
├── static/src/js/
│   ├── menu_model.js                 # registers the lr.pos.menu POS model
│   └── menu_filter.js                # patches catalog/category filtering
├── security/la_recaida_pos_config_security.xml
└── views/                            # settings form, menu views, export/import, menus
```

### Data and asset wiring

The manifest ships three kinds of artifacts:

- **Security groups** (`security/la_recaida_pos_config_security.xml`):
  `group_lr_config_viewer` (implies `point_of_sale.group_pos_user`) and `group_lr_config_manager`
  (implies the viewer group **and** `point_of_sale.group_pos_manager`). These groups gate the settings
  app and the *Menús del POS* menu; runtime authority still resolves through
  [la_recaida_branding](../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md)'s
  `res.users.lr_is_pos_manager()`.
- **Views**: export/import wizards, modifier attribute lines, `lr.pos.menu` list/form/search plus the
  *Pantalla de recogida (TV)* server action, and the `base.res_config_settings_view_form` inheritance
  (`views/res_config_settings_views.xml`) that renders the nine blocks. Ordering matters: the menu action
  is loaded before the settings view because the settings panel links to it.
- **POS assets** (`point_of_sale._assets_pos`): `menu_model.js`, `menu_filter.js` and `menu_filter.xml`,
  loaded into the POS web client on every terminal.

## Sub-modules

| Sub-module | Scope |
| --- | --- |
| [la_recaida_pos_config_settings_center](la_recaida_pos_config_addon/la_recaida_pos_config_settings_center.md) | `res.config.settings` extension (nine-block La Recaida panel, per-POS opening checklist in `ir.config_parameter`, read-only cash-printer summary, export/import actions), the `lr.config.export` download carrier and the hardened `lr.config.import` validator/applier for the `la_recaida_pos_config.v1` JSON format. |
| [la_recaida_pos_config_menu_scheduling](la_recaida_pos_config_addon/la_recaida_pos_config_menu_scheduling.md) | The `lr.pos.menu` model (dates, weekdays, hour ranges that may cross midnight, computed `is_current`), its POS data loading (`pos.load.mixin`, `pos.session._load_pos_data_models`) and the front-end patches that filter the catalog, the category selector and the salon sidebar menu. |
| [la_recaida_pos_config_access_guard](la_recaida_pos_config_addon/la_recaida_pos_config_access_guard.md) | The `pos.config` write override that blocks non-manager writes to administrative fields, the `lr_theme` / `lr_floor_view` / `lr_menu_filter` fields, the pickup-screen URL action, and the modifier min/max limits (`lr_min_select` / `lr_max_select`) enforced on `pos.order.line`. |

## Runtime Flows

### Opening checklist persistence

Each checkbox in block *"9. Operacion y seguridad"* is a non-stored `res.config.settings` field with a
computed value and an inverse. The inverse writes a boolean to `ir.config_parameter` under a key scoped to
the selected terminal:

```mermaid
sequenceDiagram
    participant M as Manager (back office)
    participant S as res.config.settings
    participant P as ir.config_parameter

    M->>S: tick "Impresoras probadas"
    S->>S: _lr_is_manager() (delegates to lr_is_pos_manager)
    alt not a POS manager
        S-->>M: AccessError
    else manager
        S->>P: set_bool("la_recaida.pos_config.check.printers.<config_id>", True)
    end
    P-->>S: stored
    S-->>M: recomputed on next read via _compute_lr_checks
```

The key namespace is shared with the sibling
[la_recaida_pos_admin console](la_recaida_pos_admin_addon.md), which
reads the same `la_recaida.pos_config.check.*.<config_id>` parameters; the key pattern is also reused by the
importer (`CHECK_KEY_RE`) so only parameters belonging to the imported terminal are accepted.

### Configuration backup and restore

```mermaid
flowchart LR
    A["res.config.settings.action_lr_export"] --> B["lr_build_config_payload()"]
    B --> C["payload v1:<br/>pos.config, kds.printer,<br/>pos.category, ir.config_parameter"]
    C --> D["lr.config.export (TransientModel)<br/>Binary JSON + /web/content download"]
    E["res.config.settings.action_lr_import"] --> F["lr.config.import wizard"]
    G["la_recaida_pos_admin<br/>lr_config_export / lr_config_import"] --> F
    F --> H["action_import():<br/>size, JSON, format, ids, companies"]
    H --> I["_lr_apply(): diff-only writes<br/>pos.config, kds.printer,<br/>pos.category.kds_station, params"]
```

Only real changes are written to `pos.config`: the importer performs a diff before `write()` because the
Odoo core rejects non-admin writes whose values merely *contain* `receipt_header` / `receipt_footer` keys,
even when unchanged.

### Menu validity and catalog filtering

```mermaid
flowchart TB
    R["lr.pos.menu record<br/>(config_id, category_ids, dates, weekdays, hours)"] --> L["pos.session._load_pos_data_models<br/>adds 'lr.pos.menu' to the payload"]
    L --> M["menu_model.js registers LrPosMenu<br/>as a POS model"]
    M --> N["menu_filter.js: lrMenuIsCurrent(menu, now)"]
    N --> O{"Any menu current?"}
    O -->|"no"| P["Full catalog is shown<br/>(never blocks the sale)"]
    O -->|"yes"| Q["_lrAllowedCategoryIds(): categories + descendants"]
    Q --> R2["PosStore.filterExcludedProducts<br/>CategorySelector.getCategoriesAndSub<br/>LrSalonMenu.categories / products"]
```

The server-side `_lr_is_current()` and the client-side `lrMenuIsCurrent()` implement the same rules
(inclusive `date_from`, inclusive `date_to`, weekday flags, half-open hour window, and ranges where
`hour_to < hour_from` crossing midnight, e.g. dinner from 18:00 to 02:00).

## Cross-Module Relationships

| Related page | Interaction |
| --- | --- |
| [la_recaida_pos_admin_addon](la_recaida_pos_admin_addon.md) | The in-POS admin console calls `pos.config.lr_config_export` / `lr_config_import`, which build the payload through `res.config.settings.lr_build_config_payload()` and reuse the `lr.config.import` wizard. It also validates the same settings field lists (`EXPORT_CONFIG_FIELDS`, `CHECK_PARAMS`) when saving configuration. |
| [la_recaida_branding_addon](../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md) | Single source of truth for POS-manager authority (`res.users.lr_is_pos_manager`). The menu filter patches `LrSalonMenu` from `@la_recaida_branding/js/pos_sidebar`. |
| [la_recaida_kds_addon](../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md) | `kds.printer` (name, station, ip, port, auto_print, active) and `pos.category.kds_station` are the units exchanged by the JSON backup format. |
| [la_recaida_employees_addon](../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md) | Defines the drawer fields (`lr_cash_float_amount`, `lr_drawer_require_note`, `lr_drawer_deposit_required`, `lr_drawer_block_clocked_in`, `lr_require_open_drawer`) that the settings panel exposes and the `write()` guard protects. |
| [runtime_deployment_and_operational_resilience](../runtime_deployment_and_operational_resilience.md) | The JSON backups produced here complement the database-level backups handled by the operational scripts. |

## Extending the Addon

- **Add a setting to the panel**: extend `res.config.settings` with a `related="pos_config_id.<field>"`,
  add it to the relevant `<block>` in `views/res_config_settings_views.xml`, and — if it should travel in
  backups — append the name to `EXPORT_CONFIG_FIELDS`. The importer validates each exported field against
  its `pos.config` field type, so unsupported types are rejected for free.
- **Add a new checklist item**: add an entry to `CHECK_PARAMS`, a computed+inverse boolean pair
  (both named in `CHECK_PARAMS`) and a field in the *Checklist de apertura* setting. The key regex used by
  the importer is derived automatically from `CHECK_PARAMS`.
- **Add a new guard on `pos.config`**: append the field name to `_LR_CONFIG_ADMIN_FIELDS` in
  `models/pos_config.py`; the existing `write()` override then requires POS-manager authority.
