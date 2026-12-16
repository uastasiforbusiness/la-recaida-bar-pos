# La Recaida POS Config (`la_recaida_pos_config`)

Odoo 20 addon (`version 20.0.1.4.0`, author *La Recaida Bar*, LGPL-3) that turns the
scattered terminal configuration of the bar into a single **control center**: one
`res.config.settings` screen built from core `pos.config` fields, plus a small set of
La Recaída–specific capabilities that the POS itself consumes at runtime:

- a **single configuration screen** (`Configuración La Recaída`) that re-exposes core
  terminal options grouped in nine blocks (`extra-addons/la_recaida_pos_config/views/res_config_settings_views.xml`);
- an **opening checklist** persisted as `ir.config_parameter` rows, one set per POS;
- **scheduled catalogue menus** (`lr.pos.menu`) that can filter the POS catalogue by
  date, weekday and hour range — including ranges that cross midnight;
- **modifier min/max limits** on product attribute lines, enforced when a POS order line
  is created or changed;
- **administrative write protection** on the La Recaída settings fields of `pos.config`;
- a **JSON backup / restore** (`format: la_recaida_pos_config.v1`) of one terminal:
  its `pos.config` values, KDS printers, category stations and checklist parameters.

The addon declares its dependency on the modules that own the data it edits or reads:
`point_of_sale`, `pos_restaurant`, `pos_hr`, `l10n_mx`, `la_recaida_kds` (KDS printers
and category stations) and `la_recaida_branding` (the unique *encargado* authority
`res.users.lr_is_pos_manager()` and the salon UI it patches).

## Positioning inside the system

```mermaid
flowchart TB
    subgraph POSC["la_recaida_pos_config"]
        CC["Control center<br/>res.config.settings"]
        BR["Backup / restore<br/>lr.config.export / lr.config.import"]
        MS["Scheduled menus<br/>lr.pos.menu + POS patches"]
        ML["Modifier limits<br/>product.template.attribute.line"]
    end

    CORE["point_of_sale / pos_restaurant / pos_hr"]
    BRAND["la_recaida_branding<br/>lr_is_pos_manager, LrSalonMenu"]
    KDS["la_recaida_kds<br/>kds.printer, pos.category.kds_station"]
    EMP["la_recaida_employees<br/>drawer fields on pos.config"]
    OPS["la_recaida_pos_ops<br/>table / order operations"]

    CC -->|"reads and writes pos.config"| CORE
    CC -->|"permission checks"| BRAND
    CC -->|"KDS printer summary links, checklist"| KDS
    CC -->|"drawer block fields"| EMP
    BR -->|"snapshot of pos.config"| CORE
    BR -->|"kds.printer, pos.category"| KDS
    MS -->|"pos.load.mixin / _load_pos_data_models"| CORE
    MS -->|"patches LrSalonMenu"| BRAND
    ML -->|"pos.order.line checks"| OPS
```

## Bootstrap and wiring

| File | Responsibility |
| --- | --- |
| `extra-addons/la_recaida_pos_config/__init__.py` | Imports the `models` package; no controllers, no `post_init_hook`. |
| `extra-addons/la_recaida_pos_config/__manifest__.py` | Metadata, dependency list, ordered `data` records, and the `point_of_sale._assets_pos` bundle. |
| `extra-addons/la_recaida_pos_config/models/__init__.py` | Registers the seven model modules in load order (`pos_config`, `pos_session`, `lr_pos_menu`, `product_template_attribute_line`, `res_config_settings`, `lr_config_export`, `lr_config_import`). |

Two manifest details are worth remembering:

1. `views/lr_pos_menu_views.xml` is loaded **before** `views/res_config_settings_views.xml`
   because the settings screen links to the `la_recaida_pos_config.action_lr_pos_menu`
   action ("Editar menús" button).
2. The POS asset bundle (`point_of_sale._assets_pos`) carries only
   `static/src/js/menu_model.js`, `static/src/js/menu_filter.js` and
   `static/src/xml/menu_filter.xml`; the addon ships no OWL component of its own and
   instead patches existing POS components.

The addon lives in `extra-addons/` and is mounted into the Odoo container described in
[container_deployment_and_bootstrap](../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md).

## Sub-modules

| Sub-module | Contents | What it does |
| --- | --- | --- |
| [la_recaida_pos_config_control_center](la_recaida_pos_config_addon/la_recaida_pos_config_control_center.md) | `models/res_config_settings.py` (`ResConfigSettings`), `models/pos_config.py` (`PosConfig`) | The control-center screen: related-field mapping, per-POS checklist params, read-only cash-printer summary, manager gating, the new `pos.config` fields, the write guard on administrative fields and the pickup-screen action. |
| [la_recaida_pos_config_backup_restore](la_recaida_pos_config_addon/la_recaida_pos_config_backup_restore.md) | `models/lr_config_export.py` (`LrConfigExport`), `models/lr_config_import.py` (`LrConfigImport`) | Build and download a v1 JSON payload for a terminal, and validate + apply an uploaded payload back onto the same database. |
| [la_recaida_pos_config_menu_schedule](la_recaida_pos_config_addon/la_recaida_pos_config_menu_schedule.md) | `models/lr_pos_menu.py` (`LrPosMenu`), `models/pos_session.py` (`PosSession`), `static/src/js/menu_model.js` (`LrPosMenu`), `static/src/js/menu_filter.js` (`lrMenuIsCurrent`) | Time-boxed menus: validity computation (server and browser), POS data loading of `lr.pos.menu`, and the runtime filtering of categories/products when `lr_menu_filter` is enabled. |
| [la_recaida_pos_config_modifier_limits](la_recaida_pos_config_addon/la_recaida_pos_config_modifier_limits.md) | `models/product_template_attribute_line.py` (`ProductTemplateAttributeLine`, `PosOrderLine`) | Configurable minimum/maximum number of options per attribute group, validated at the group level and enforced on every POS order line write. |

Supporting, non-core artefacts of the addon (views, security, assets):

| Path | Content |
| --- | --- |
| `views/res_config_settings_views.xml` | The nine-block `app string="La Recaída"` settings screen plus the two `pos.printer` window actions (`receipt` / `preparation`). |
| `views/lr_pos_menu_views.xml` | List/form/search views and the `Menús del POS` and `Pantalla de recogida (TV)` menu entries. |
| `views/menu.xml` | Root action `lr_pos_config_action` (`res.config.settings`, path `lr-configuracion`) and its menuitem. |
| `views/product_attribute_line_views.xml` | Adds `lr_min_select` / `lr_max_select` columns to the attribute-line list on the product form. |
| `views/lr_config_export_views.xml`, `views/lr_config_import_views.xml` | Download / upload forms for the backup wizards. |
| `security/la_recaida_pos_config_security.xml` | `group_lr_config_viewer` and `group_lr_config_manager`. |
| `security/ir.access.csv` | Model ACLs for `res.config.settings`, `ir.asset`, `lr.config.export`, `lr.config.import`, `lr.pos.menu`. |
| `static/src/js/menu_filter.js`, `static/src/xml/menu_filter.xml` | POS runtime patches and the template that shows the active menu names. |

## Security model

The addon adds two groups on the standard `point_of_sale` privilege:

```mermaid
flowchart LR
    V["group_lr_config_viewer<br/>lectura"] -->|implies| U["point_of_sale.group_pos_user"]
    M["group_lr_config_manager<br/>edicion"] -->|implies| V
    M -->|implies| PM["point_of_sale.group_pos_manager"]
```

Because `group_lr_config_viewer` implies `point_of_sale.group_pos_user` (which in Odoo 20
has read **and** write on `pos.config`), the model layer re-checks authority explicitly
instead of relying on ACLs alone:

- `pos.config.write` raises `AccessError` when a non-manager writes any field in
  `_LR_CONFIG_ADMIN_FIELDS` (`lr_theme`, `lr_floor_view`, `lr_menu_filter`, `lr_auto_86`
  and the drawer fields owned by `la_recaida_employees`);
- every checklist inverse (`_inverse_lr_check_*`), export, import and the import wizard's
  `action_import` call `lr_is_manager()` from `res.config.settings`, which simply delegates
  to `res.users.lr_is_pos_manager()` defined in `la_recaida_branding`
  (`point_of_sale.group_pos_manager` or `base.group_system`).

The checklist boxes are rendered `readonly="not lr_can_manage"` in the settings view, and
the backup buttons are restricted to
`base.group_system,la_recaida_pos_config.group_lr_config_manager`.

## Runtime flows

### Menu filtering inside the POS

```mermaid
sequenceDiagram
    participant Admin as Encargado
    participant Back as Odoo (lr.pos.menu)
    participant POS as POS client
    participant UI as CategorySelector / LrSalonMenu

    Admin->>Back: creates a menu with dates, weekdays and hours
    POS->>Back: _load_pos_data_models includes lr.pos.menu
    Back-->>POS: active menus of this pos.config
    POS->>POS: LrPosMenu model registered in pos_available_models
    POS->>UI: filterExcludedProducts / getCategoriesAndSub / categories
    UI->>UI: _lrAllowedCategoryIds uses lrMenuIsCurrent(now)
    UI-->>Admin: only categories of current menus (fallback: full catalogue)
```

The server-side `is_current` computation (searchable, evaluated in memory) and the browser
`lrMenuIsCurrent` helper implement the same rules: `active`, weekday flag, `date_from` /
`date_to`, and an hour window where `hour_from > hour_to` means "crosses midnight".
If `lr_menu_filter` is off, or no menu is current, the full catalogue remains available so
service is never blocked.

### Configuration backup and restore

```mermaid
flowchart LR
    S["res.config.settings<br/>action_lr_export"] --> B["lr_build_config_payload()<br/>format la_recaida_pos_config.v1"]
    B --> E["lr.config.export wizard<br/>Binary + name"]
    E --> D["/web/content/.../data?download=true"]
    D --> I["lr.config.import wizard<br/>action_import()"]
    I --> V{"Manager?<br/>size, JSON, format"}
    V -->|ok| A["_lr_apply: validate ids,<br/>field types, company, selection values"]
    A --> W["write diffs to pos.config,<br/>kds.printer, pos.category,<br/>ir.config_parameter"]
    V -->|no| X["AccessError / UserError"]
```

The payload contains the `pos.config` snapshot (`EXPORT_CONFIG_FIELDS`), the KDS printers
of the company (`PRINTER_FIELDS`), all POS categories with their `kds_station`, and the
checklist `ir.config_parameter` rows of that terminal. Import is id-based and per
database: it updates records that already exist, never creates them, and only writes
values that actually differ (the core rejects non-admin writes that merely mention
`receipt_header` / `receipt_footer`).

## Models introduced or extended

| Model | Type | Notes |
| --- | --- | --- |
| `lr.pos.menu` | new (`pos.load.mixin`) | Scheduled menu; see [la_recaida_pos_config_menu_schedule](la_recaida_pos_config_addon/la_recaida_pos_config_menu_schedule.md). |
| `lr.config.export` / `lr.config.import` | new (transient) | Backup artefacts; see [la_recaida_pos_config_backup_restore](la_recaida_pos_config_addon/la_recaida_pos_config_backup_restore.md). |
| `pos.config` | extended | `lr_theme`, `lr_floor_view`, `lr_menu_filter`, write guard, `_lr_pickup_action()`. |
| `pos.session` | extended | Adds `lr.pos.menu` to `_load_pos_data_models`. |
| `res.config.settings` | extended | Control-center fields, checklist, printer summary, export/import actions. |
| `product.template.attribute.line` | extended | `lr_min_select`, `lr_max_select`. |
| `pos.order.line` | extended | `_lr_check_modifier_limits()` on create/write. |

## Relationship to sibling modules

- **`la_recaida_branding`** — provides `res.users.lr_is_pos_manager()` (the single
  *encargado* authority used by this addon) and `LrSalonMenu`, which
  `menu_filter.js` patches to respect the scheduled menus. See
  [la_recaida_branding_addon](../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md).
- **`la_recaida_kds`** — owns `kds.printer`, `pos.category.kds_station` and the
  `action_kds_printer` link used from the settings screen; its printers and stations are
  the objects this addon backs up and restores. See
  [la_recaida_kds_addon](../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md).
- **`la_recaida_employees`** — defines the drawer fields (`lr_cash_float_amount`,
  `lr_drawer_*`, `lr_require_open_drawer`) that the settings screen re-exposes and that the
  `pos.config` write guard protects. See
  [la_recaida_employees_addon](../Workforce_and_inventory_resource_controls/la_recaida_employees_addon.md).
- **`la_recaida_pos_ops`** — consumes the same POS data stream (tables, orders, splits) and
  is where the *Pantalla de recogida* tokens and table operations live alongside the
  settings actions defined here. See
  [la_recaida_pos_ops_addon](la_recaida_pos_ops_addon.md).
- **`la_recaida_pos_standard`** — the standard-mode POS that shares the same
  `point_of_sale._assets_pos` bundle. See
  [la_recaida_pos_standard_addon](la_recaida_pos_standard_addon.md).
- **`la_recaida_pos_admin`** — the in-POS admin/inventory console, which also edits
  `pos.config` and must respect the same manager authority. See
  [la_recaida_pos_admin_addon](../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon.md).
- **`la_recaida_audit`** — audits the `pos.config` and `pos.session` changes produced from
  this screen. See
  [la_recaida_audit_addon](../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon.md).

Parent module page: [Restaurant_POS_configuration_and_service_operations](../Restaurant_POS_configuration_and_service_operations.md).
