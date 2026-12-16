# POS Configuration Access Guard (`la_recaida_pos_config_access_guard`)

The access guard is the **server-side defence layer** of the `la_recaida_pos_config`
addon. It exists to close a concrete permission hole of Odoo 20: the group
`la_recaida_pos_config.group_lr_config_viewer` (the "read-only configuration"
group) implies `point_of_sale.group_pos_user`, and that core group already has
**read *and* write** access on `pos.config`. Without extra enforcement, a viewer
could rewrite the POS configuration simply by calling `write()` on the record.

The module therefore layers three guarantees on top of the core ACLs:

1. **Field-level write guard** on `pos.config` (`PosConfig.write`) for a curated
   list of La Recaída administrative fields.
2. **Modifier-group limits** (`lr_min_select` / `lr_max_select`) enforced at
   both configuration and sale time.
3. The **module wiring** (manifest, dependencies, asset bundle) that makes the
   guard load before any consumer relies on it.

> Functionality of the same addon that is *not* about permissions (menus with
> validity windows, settings centre, JSON export/import, checklists) is documented
> in the sibling pages [settings centre](la_recaida_pos_config_settings_center.md)
> and [menu scheduling](la_recaida_pos_config_menu_scheduling.md).

---

## 1. Module position in the system

```mermaid
flowchart TD
    subgraph Addon["la_recaida_pos_config (addon)"]
        Manifest["__manifest__.py<br/>depends + data + assets"]
        Guard["models/pos_config.py<br/>PosConfig.write guard"]
        ModLim["models/product_template_attribute_line.py<br/>modifier limits"]
        Menu["models/lr_pos_menu.py<br/>+ menu_filter assets"]
        Settings["models/res_config_settings.py<br/>settings centre"]
    end

    Core["point_of_sale / pos_restaurant / pos_hr"]
    Branding["la_recaida_branding<br/>res.users.lr_is_pos_manager"]
    KDS["la_recaida_kds<br/>kds.printer, kds_station"]
    L10n["l10n_mx"]
    OtherOwners["la_recaida_pos_admin (lr_auto_86)<br/>la_recaida_employees (drawer fields)"]

    Manifest --> Core
    Manifest --> Branding
    Manifest --> KDS
    Manifest --> L10n
    Guard --> Branding
    Guard --> OtherOwners
    Settings --> Guard
    Menu --> Settings
```

`PosConfig.write` calls `self.env.user.lr_is_pos_manager()`, the **single
authority** for "POS manager" in this codebase. It is defined once, in
`la_recaida_branding/models/res_users.py::ResUsers`, as
`point_of_sale.group_pos_manager` **or** `base.group_system` (the
break-glass administrator). No `la_recaida_*` module redefines the check — see
[branding catalog/backoffice](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_catalog_backoffice.md).

### Manifest facts (`__manifest__.py`)

| Key | Value / effect |
| --- | --- |
| `version` | `20.0.1.4.0` |
| `depends` | `point_of_sale`, `pos_restaurant`, `pos_hr`, `l10n_mx`, `la_recaida_kds`, `la_recaida_branding` |
| `data` | security XML + `ir.access.csv`, export/import views, modifier-line view, `lr_pos_menu_views.xml`, `res_config_settings_views.xml`, `menu.xml` |
| `assets` | `point_of_sale._assets_pos`: `menu_model.js`, `menu_filter.js`, `menu_filter.xml` |

Two ordering constraints are encoded in the data list and are easy to break:

* `security/la_recaida_pos_config_security.xml` and `security/ir.access.csv`
  must load **before** any view, because the settings view is wrapped in
  `groups="base.group_system,la_recaida_pos_config.group_lr_config_viewer"`.
* `views/lr_pos_menu_views.xml` must load **before** `res_config_settings_views.xml`,
  because the settings page references the `action_lr_pos_menu` action.

### Groups declared by the addon

`security/la_recaida_pos_config_security.xml` defines two groups, both attached
to `point_of_sale.res_groups_privilege_point_of_sale`:

```mermaid
flowchart LR
    Mgr["group_lr_config_manager<br/>La Recaida / Configuracion POS (edicion)"]
    Viewer["group_lr_config_viewer<br/>La Recaida / Configuracion POS (lectura)"]
    PosMgr["point_of_sale.group_pos_manager"]
    PosUser["point_of_sale.group_pos_user"]

    Mgr -->|implies| Viewer
    Mgr -->|implies| PosMgr
    Viewer -->|implies| PosUser
```

The `viewer -> group_pos_user` implication is precisely the hole the write guard
closes: `group_pos_user` grants `write` on `pos.config` in Odoo 20, so the ORM
ACL alone cannot distinguish a viewer from a manager.

---

## 2. The `pos.config` write guard

### Protected field list

`_LR_CONFIG_ADMIN_FIELDS` is a module-level tuple in
`models/pos_config.py` that acts as an **allowlist of protected keys**:

| Field | Declared in | Meaning |
| --- | --- | --- |
| `lr_theme` | this addon (`PosConfig`) | POS shell theme (`dark` / `light`) |
| `lr_floor_view` | this addon (`PosConfig`) | Floor view format (`kanban` / `grid`) |
| `lr_menu_filter` | this addon (`PosConfig`) | Filter catalogue by current menu |
| `lr_auto_86` | [la_recaida_pos_admin](../la_recaida_pos_admin_addon/pos_admin_core_models/pos_admin_core_models_console_api.md) | Auto-86 when stock hits minimum |
| `lr_cash_float_amount` | [la_recaida_employees](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon/pos_employee_operations.md) | Fixed cash float per drawer |
| `lr_drawer_require_note` | `la_recaida_employees` | Require a note on drawer difference |
| `lr_drawer_deposit_required` | `la_recaida_employees` | Require bank deposit at day close |
| `lr_drawer_block_clocked_in` | `la_recaida_employees` | Block close with employees without checkout |
| `lr_require_open_drawer` | `la_recaida_employees` | Cash payment requires an open drawer |

Because the fields are owned by several addons, the tuple is the only place where
the "administrative surface" of the POS is enumerated. Adding a new
administrative field in *any* `la_recaida_*` module requires extending this tuple
in the same change, otherwise the field silently falls back to the core
`group_pos_user` write permission.

### Guard flow

```mermaid
flowchart TD
    A["write(vals) on pos.config"] --> B{"set(vals) AND<br/>_LR_CONFIG_ADMIN_FIELDS empty?"}
    B -->|yes, no protected key| Super["super().write(vals)"]
    B -->|no, protected keys present| C{"env.user.lr_is_pos_manager()?"}
    C -->|True| Super
    C -->|False| Err["raise AccessError<br/>Solo un encargado puede modificar la configuracion del POS"]
```

Key properties of the implementation:

* The check is **key-based, not value-based**: any `vals` dict that *contains* a
  protected key is rejected for non-managers, even if the value is unchanged.
  This is deliberate (fail-closed) and is the reason the JSON importer in
  [settings centre](la_recaida_pos_config_settings_center.md) diffs the payload
  against current values before calling `config.write()` — otherwise a viewer
  could not even pass through a no-op key.
* Writes that touch *only* unprotected fields (e.g. `session_closing_mode`,
  receipt header/footer, `iface_print_auto`) still go through the core ACL, which
  is unchanged.
* The guard runs **before** `super().write(vals)`, so no partial write can be
  persisted.
* `AccessError` (not `UserError`) is raised so the RPC layer classifies it as a
  permission failure rather than a business validation error.

### Fallback for elevated writes

The guard checks `self.env.user`, i.e. the *effective* user. Code that must write
protected fields on behalf of the system (migrations, hooks, the JSON importer
running as a manager) either runs as a manager user or performs its own
`lr_is_pos_manager()` check first. Related server-side guards that follow the
same pattern:

* `PosConfig._lr_admin_require_manager` / `_lr_admin_require_viewer` in
  [pos_admin console API](../la_recaida_pos_admin_addon/pos_admin_core_models/pos_admin_core_models_console_api.md).
* `PosConfig._lr_inventory_require_recipe_manager` in
  [inventory integration](../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/pos_inventory_integration.md)
  and `PosConfig._lr_catalog_require_manager` in
  [branding catalog](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_catalog_backoffice.md).

### `_lr_pickup_action()`

The same file exposes `_lr_pickup_action()`, a `pos.config` method that builds
the `ir.actions.act_url` opening the customer pickup screen
(`/lr/pickup/<config_id>/<access_token>`). It resolves the record from
`context.active_id`, and when that record has no `access_token` it falls back to
the first POS of `env.company` that does have one. If no POS has a token it
raises `UserError` telling the user to open the POS configuration to generate
one. The action is read-only: it never mutates `pos.config`, so it is not covered
by the write guard.

---

## 3. Modifier-group limits (`lr_min_select` / `lr_max_select`)

The second half of the file set guards **card configuration** rather than
permissions: attribute groups can declare how many options a cashier must /
may pick.

```mermaid
flowchart LR
    subgraph Config["Configuration time"]
        ATL["product.template.attribute.line<br/>lr_min_select, lr_max_select"]
        Chk["_check_lr_select_limits<br/>@api.constrains"]
        ATL --> Chk
    end
    subgraph Sale["Sale time"]
        POL["pos.order.line<br/>attribute_value_ids"]
        Crt["create() / write()"]
        Lim["_lr_check_modifier_limits"]
        Crt --> Lim
        Lim --> POL
    end
    Config -.->|"limits read from<br/>product_tmpl_id.attribute_line_ids"| Sale
```

### Configuration side

`ProductTemplateAttributeLine` adds two integers, both defaulting to `0`
(`0` = no limit / no minimum), so the existing catalogue keeps selling unchanged.

`_check_lr_select_limits` (`@api.constrains`) rejects:

* negative values for either field;
* `lr_min_select > lr_max_select` when a maximum is set — the error message
  names the attribute via `line.attribute_id.display_name`.

### Sale side

`PosOrderLine._lr_check_modifier_limits()` iterates the product template's
attribute lines, keeps only those with a non-zero limit, counts how many
`attribute_value_ids` on the line belong to each attribute, and raises
`UserError` when the count is below the minimum or above the maximum (only when a
maximum is configured). `UserError` — not `AccessError` — is used, because this is
a business rule shown to the cashier, not a permission failure.

The validation is wired into the ORM in two places:

| Entry point | Trigger |
| --- | --- |
| `@api.model_create_multi create(vals_list)` | every creation, delegated through `super()` first so ids exist |
| `write(vals)` | only when `attribute_value_ids` or `product_id` is in `vals` |

The `write()` filter is important for performance: unrelated writes (notes,
quantities, KDS state) never pay the cost of re-reading the template limits.

```mermaid
sequenceDiagram
    participant POS as "POS client"
    participant OrderLine as "pos.order.line"
    participant Template as "product.template.attribute.line"

    POS->>OrderLine: create / write attribute_value_ids
    OrderLine->>OrderLine: super().create or super().write
    OrderLine->>Template: read attribute_line_ids with limits
    alt count below lr_min_select
        OrderLine-->>POS: UserError (requires at least N options)
    else count above lr_max_select
        OrderLine-->>POS: UserError (accepts at most N options)
    else within limits
        OrderLine-->>POS: success
    end
```

Because validation runs inside the same transaction as the create/write, a
violating line rolls back the whole operation.

---

## 4. Component & file responsibilities

| File / component | Responsibility |
| --- | --- |
| `__init__.py` | Imports `models` so all inheritances register at load time. |
| `__manifest__.py` | Dependencies, data file ordering, POS asset bundle, version `20.0.1.4.0`. |
| `models/__init__.py` | Import order: `pos_config`, `pos_session`, `lr_pos_menu`, `product_template_attribute_line`, `res_config_settings`, `lr_config_export`, `lr_config_import`. |
| `models/pos_config.py::PosConfig` | `lr_theme` / `lr_floor_view` / `lr_menu_filter` fields, `_LR_CONFIG_ADMIN_FIELDS`, `write()` guard, `_lr_pickup_action()`. |
| `models/product_template_attribute_line.py::ProductTemplateAttributeLine` | `lr_min_select` / `lr_max_select` + constraint. |
| `models/product_template_attribute_line.py::PosOrderLine` | `_lr_check_modifier_limits`, hooked into `create` / `write`. |
| `security/la_recaida_pos_config_security.xml` | `group_lr_config_viewer`, `group_lr_config_manager`. |
| `security/ir.access.csv` | ACL rows: viewer = `cr` on `res.config.settings`, manager/system/POS manager = write on `lr.config.export` / `lr.config.import`, `lr.pos.menu` read for `group_pos_user`, company-scoped rule for `lr.pos.menu`. |

---

## 5. How the guard fits the wider architecture

```mermaid
flowchart TD
    Client["POS web client (Odoo 20)"]
    RPC["JSON-RPC / ORM"]
    Guard["pos.config write guard<br/>la_recaida_pos_config"]
    Authority["res.users.lr_is_pos_manager()<br/>la_recaida_branding"]
    Groups["point_of_sale.group_pos_manager<br/>base.group_system"]

    SettingsUI["Settings centre view<br/>groups=group_lr_config_viewer"]
    AdminConsole["POS admin console<br/>lr_admin_access()"]
    EmployeeUI["Personal screen<br/>lr_pos_employee_save()"]

    Client --> RPC
    RPC --> SettingsUI
    RPC --> AdminConsole
    RPC --> EmployeeUI
    SettingsUI --> Guard
    AdminConsole --> Guard
    EmployeeUI --> Guard
    Guard --> Authority
    Authority --> Groups
```

* **UI layer** — `views/res_config_settings_views.xml` wraps the whole
  "La Recaida" settings app in
  `groups="base.group_system,la_recaida_pos_config.group_lr_config_viewer"`,
  and the checklist fields are `readonly="not lr_can_manage"`. This hides the
  surface but is *not* a security boundary; the write guard is.
* **Console layer** — `lr_admin_access()` in
  [pos_admin console API](../la_recaida_pos_admin_addon/pos_admin_core_models/pos_admin_core_models_console_api.md)
  resolves `can_access` / `can_view` / `can_manage` **on the server**, because the
  POS bundle does not ship `session_info.groups`. Its `can_manage` and every
  `_lr_admin_require_manager()` delegate to the same `lr_is_pos_manager()`.
* **Workforce layer** — role lists (`manager_employee_ids`, …) are written only
  through `hr.employee.lr_pos_employee_save()`; `lr_config_save()` delegates
  instead of writing `pos.config` role lists directly, per
  [employee operations](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon/pos_employee_operations.md).
* **Settings-centre verbs** — `action_lr_export` / `action_lr_import` call
  `_lr_check_manager()` before touching the payload; see
  [settings centre](la_recaida_pos_config_settings_center.md).
* **Audit** — permission-sensitive configuration changes remain visible to the
  audit trail configured by `auditlog.rule` records; see
  [auditlog rule engine](../../audit_compliance_and_quality_assurance/auditlog_addon/auditlog_addon_rule_engine.md).

### Deployment / runtime notes

The addon ships inside the `extra-addons` volume mounted by `docker-compose.yml`
(see [runtime deployment configuration](../../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md)).
Because the guard relies on `lr_is_pos_manager()` being importable, the load
order enforced by `depends` (`la_recaida_branding`) is mandatory — installing
`la_recaida_pos_config` without branding would leave the guard unable to resolve
authority. The server-only trust boundary rationale (never trust a JSON-RPC
context flag) is documented in
[employee master and access](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon/employee_master_and_access.md).

---

## 6. Extending the guard — checklist

1. **New administrative field on `pos.config`** → add it to
   `_LR_CONFIG_ADMIN_FIELDS` in `models/pos_config.py`, otherwise a viewer keeps
   the core `group_pos_user` write permission.
2. **New write path** (wizard, import, migration) → either run as a manager user
   or call `user.lr_is_pos_manager()` explicitly; prefer
   `_lr_check_manager()`-style helpers over inline `has_group` calls.
3. **New group** → declare it in `security/la_recaida_pos_config_security.xml`
   under `point_of_sale.res_groups_privilege_point_of_sale` and add the matching
   rows to `security/ir.access.csv`.
4. **New modifier limit** → keep `0` as "no limit" and validate in
   `_check_lr_select_limits` plus `_lr_check_modifier_limits` so both
   configuration and sale time fail closed.
