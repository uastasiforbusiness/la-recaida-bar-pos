# la_recaida_pos_standard_addon

**Technical name:** `la_recaida_pos_standard` — *La Recaída POS Standard* (`20.0.1.0.0`)
**Owner module page:** [pos_administration_and_configuration](../pos_administration_and_configuration.md)

`la_recaida_pos_standard` is the **activation core** of the La Recaída POS: it introduces a
single configuration record (`lr.pos.standard`) that groups the six operation toggles of the
bar and **propagates them into every `pos.config` that is assigned to that standard**. It is a
pure backend module: no controllers, no OWL/JS assets and no frontend widgets of its own. Its
job is to be the *single source of truth* for "what this POS is allowed to do" so that the other
La Recaída addons (`la_recaida_kds`, `la_recaida_pos_ops`, `la_recaida_pos_admin`,
`la_recaida_pos_config`) can read one flag instead of duplicating configuration.

Two complementary mechanisms are used:

1. **Propagation (write-through):** the standard mirrors its toggles into real `pos.config`
   fields (`lr_split_enabled`, `lr_auto_86`, `lr_theme`, `iface_tipproduct` / `tip_product_id`).
2. **Live gates (read-through):** for behaviour that has no backing field, the feature gate is
   evaluated at request time through `PosConfig._lr_standard_flag()` (KDS and reservations).

---

## 1. Module anatomy

| File | Role |
| --- | --- |
| `extra-addons/la_recaida_pos_standard/__manifest__.py` | Manifest: depends on 8 modules, declares data files and `post_init_hook` |
| `extra-addons/la_recaida_pos_standard/__init__.py` | Imports `models` and `hooks.post_init_hook` |
| `extra-addons/la_recaida_pos_standard/hooks.py` | `post_init_hook(env)` — assigns the default standard to configs with no standard |
| `extra-addons/la_recaida_pos_standard/models/lr_pos_standard.py` | `LrPosStandard` model + `STANDARD_TOGGLE_FIELDS` constant |
| `extra-addons/la_recaida_pos_standard/models/pos_config.py` | `lr_standard_id`, `_lr_standard_flag()`, `_lr_resolve_tip_product()`, `_lr_apply_standard()`, `create`/`write` overrides, `lr_reservation_create` gate |
| `extra-addons/la_recaida_pos_standard/models/pos_order_line.py` | `_kds_prep_ready()` gate (KDS kill-switch) |
| `extra-addons/la_recaida_pos_standard/data/lr_pos_standard_data.xml` | Default record `lr_pos_standard_default` (all toggles on, `theme = dark`) |
| `extra-addons/la_recaida_pos_standard/security/la_recaida_pos_standard_security.xml` | Multi-company `ir.access` record `rule_lr_pos_standard_company` |
| `extra-addons/la_recaida_pos_standard/security/ir.access.csv` | Model access for viewer / config manager / POS manager groups |
| `extra-addons/la_recaida_pos_standard/views/lr_pos_standard_views.xml` | Form / list / search views, action and menu entry under the config center |

---

## 2. Architecture

```mermaid
flowchart TD
    subgraph Standard["la_recaida_pos_standard"]
        S["LrPosStandard (lr.pos.standard)"]
        TOG["STANDARD_TOGGLE_FIELDS"]
        CFG["PosConfig extension"]
        FLAG["_lr_standard_flag(flag, default=True)"]
        APPLY["_lr_apply_standard()"]
        TIP["_lr_resolve_tip_product()"]
        LINE["PosOrderLine._kds_prep_ready()"]
        HOOK["hooks.post_init_hook(env)"]
    end

    subgraph Deps["Dependency addons"]
        OPS["la_recaida_pos_ops: lr_split_enabled, lr_reservation_create"]
        KDS["la_recaida_kds: _kds_prep_ready, kds_* fields"]
        ADMIN["la_recaida_pos_admin: lr_auto_86, lr_inventory_save"]
        POSCFG["la_recaida_pos_config: lr_theme, group_lr_config_*"]
        BRAND["la_recaida_branding: lr_is_pos_manager()"]
        EMP["la_recaida_employees: employee / capacity guards"]
    end

    subgraph Core["Odoo core"]
        PCFG["pos.config (iface_tipproduct, tip_product_id)"]
        PT["product.template default_code = TIPS"]
    end

    HOOK --> S
    S --> TOG
    S -->|write toggles| APPLY
    CFG --> FLAG
    CFG --> APPLY
    APPLY --> TIP --> PT
    APPLY -->|"lr_split_enabled"| OPS
    APPLY -->|"lr_auto_86"| ADMIN
    APPLY -->|"lr_theme"| POSCFG
    APPLY -->|"iface_tipproduct, tip_product_id"| PCFG
    LINE --> FLAG
    FLAG --> S
    OPS -->|"lr_reservation_create gate"| FLAG
    KDS --> LINE
    BRAND --> S
```

---

## 3. Data model: `lr.pos.standard`

`LrPosStandard` (`extra-addons/la_recaida_pos_standard/models/lr_pos_standard.py`) is an
`_order = "sequence, id"` configuration model scoped by company.

| Field | Type | Default | Purpose |
| --- | --- | --- | --- |
| `name` | Char (required) | `"Estandar La Recaida"` | Label of the standard |
| `sequence` | Integer | `10` | Ordering in list view (drag handle) |
| `active` | Boolean | `True` | Archiving **disables** the standard: inactive standards are ignored by every consumer |
| `company_id` | Many2one `res.company` (required, indexed) | `env.company` | Multi-company scoping (enforced by `rule_lr_pos_standard_company`) |
| `config_ids` | One2many `pos.config.lr_standard_id` | — | POS configurations governed by this standard (read-only in the form) |
| `kds_enabled` | Boolean | `True` | Kitchen Display System on/off |
| `reservations` | Boolean | `True` | Table reservations allowed/disallowed |
| `split_bill` | Boolean | `True` | Maps to `pos.config.lr_split_enabled` |
| `tips` | Boolean | `True` | Maps to `pos.config.iface_tipproduct` + `tip_product_id` |
| `inventory_86` | Boolean | `True` | Maps to `pos.config.lr_auto_86` |
| `theme` | Selection `dark` / `light` | `dark` | Maps to `pos.config.lr_theme` |

The set of toggle fields is exported as a module-level constant so the re-application check
never drifts from the field list:

```python
STANDARD_TOGGLE_FIELDS = {
    "kds_enabled", "reservations", "split_bill", "tips", "inventory_86", "theme",
}
```

`LrPosStandard.write()` re-applies the standard to its POS whenever any field of that set
changes:

```python
def write(self, vals):
    res = super().write(vals)
    if STANDARD_TOGGLE_FIELDS & set(vals):
        self.config_ids._lr_apply_standard()
    return res
```

> **Authoritative semantics.** Editing a toggle overwrites the mapped values that were set by
> hand on each `pos.config`. The `post_init_hook` docstring states this explicitly: *review the
> toggles before installing in production*.

---

## 4. Propagation: toggle → `pos.config` mapping

`PosConfig._lr_apply_standard()` (`models/pos_config.py`) is the only writer of the mapping:

| Standard toggle | `pos.config` field written | Owner of the field | Notes |
| --- | --- | --- | --- |
| `split_bill` | `lr_split_enabled` | [la_recaida_pos_ops_addon](../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md) | Read by every `lr_checks_*` / `lr_split_*` RPC |
| `inventory_86` | `lr_auto_86` | [la_recaida_pos_admin_addon](la_recaida_pos_admin_addon.md) | Also drives the `_cron_lr_auto_86` cron |
| `theme` | `lr_theme` | [la_recaida_pos_config_addon](la_recaida_pos_config_addon.md) | Consumed by the POS shell in `la_recaida_branding` |
| `tips` | `iface_tipproduct` + `tip_product_id` | `point_of_sale` | Product resolved by `default_code = "TIPS"` |
| `kds_enabled` | *(no field)* | [la_recaida_kds_addon](../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md) | Live gate, see §5 |
| `reservations` | *(no field)* | [la_recaida_pos_ops_addon](../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md) | Live gate, see §5 |

Behaviour details of `_lr_apply_standard()`:

* **Inactive / missing standard is a no-op.** Configurations without `lr_standard_id`, or whose
  standard is archived (`active = False`), are skipped: their values are left untouched.
* **Tip resolution is defensive.** When `tips = True`, the module searches
  `product.template` with `default_code = "TIPS"` (limit 1) and uses its
  `product_variant_id`. If the product does not exist, tips are **turned off** and a warning is
  logged (`la_recaida_pos_standard: POS <name> no tiene producto con default_code TIPS`) instead
  of breaking the save — enabling tips without a product would break payment.
* **Re-entrancy guard.** The mapping write uses
  `config.with_context(lr_skip_standard_apply=True).write(vals)`. This keeps
  `PosConfig.write()` from re-triggering `_lr_apply_standard()` and prevents an infinite loop.

Triggers of `_lr_apply_standard()`:

| Trigger | Code path |
| --- | --- |
| Standard toggle edited | `LrPosStandard.write()` → `self.config_ids._lr_apply_standard()` |
| Standard assigned to a POS | `PosConfig.write()` when `lr_standard_id` is in `vals` and `lr_skip_standard_apply` is not set |
| POS created with a standard | `PosConfig.create()` → `configs.filtered("lr_standard_id")._lr_apply_standard()` |
| Module install | `post_init_hook` writes `lr_standard_id` on every config, which runs the `write()` path above |

```mermaid
sequenceDiagram
    participant Mgr as Manager (backend)
    participant Std as lr.pos.standard
    participant Cfg as pos.config
    participant Tip as product.template TIPS
    Mgr->>Std: edit toggle (e.g. split_bill = False)
    Std->>Std: write(vals) -- STANDARD_TOGGLE_FIELDS intersect vals
    Std->>Cfg: config_ids._lr_apply_standard()
    loop each config in config_ids
        Cfg->>Cfg: skip if no standard or not standard.active
        Cfg->>Tip: search default_code = TIPS (only if tips)
        Cfg->>Cfg: write(lr_split_enabled, lr_auto_86, lr_theme, iface_tipproduct, tip_product_id) with lr_skip_standard_apply=True
        Cfg-->>Cfg: write() sees skip context -- no recursion
    end
```

---

## 5. Live gates (`_lr_standard_flag`)

```python
def _lr_standard_flag(self, flag, default=True):
    self.ensure_one()
    standard = self.lr_standard_id
    if not standard or not standard.active:
        return default
    return bool(standard[flag])
```

The helper returns the toggle of the standard, and **falls back to `default` (True)** when the
POS has no standard or the standard is archived. That is, "no standard" means "feature
available", never "feature silently disabled".

### 5.1 KDS kill-switch — `pos.order.line._kds_prep_ready()`

`extra-addons/la_recaida_pos_standard/models/pos_order_line.py` overrides the KDS predicate
defined by `la_recaida_kds`:

```python
def _kds_prep_ready(self):
    self.ensure_one()
    config = self.order_id.config_id
    if config and not config._lr_standard_flag("kds_enabled"):
        return False
    return super()._kds_prep_ready()
```

Cutting the predicate at the source means, with `kds_enabled = False`:

* `kds_sent_at` is never stamped (KDS `create()` marks pending lines through
  `_kds_prep_ready()`),
* therefore no ticket is printed (`_kds_print`) and the station board stays empty,
* no line is left "half sent", and payment / tables keep working normally.

### 5.2 Reservations gate — `pos.config.lr_reservation_create()`

```python
@api.model
def lr_reservation_create(self, config_id, table_id, vals):
    config = self._lr_reservation_config(config_id)
    if config and not config._lr_standard_flag("reservations"):
        raise UserError(
            self.env._("Las reservas estan desactivadas en el estandar del POS.")
        )
    return super().lr_reservation_create(config_id, table_id, vals)
```

The standard is checked **after** `la_recaida_pos_ops` resolves and validates the configuration,
and **before** any reservation is created: existing reservations are preserved when the toggle is
turned off, only new ones are rejected.

```mermaid
flowchart LR
    A["POS client RPC"] --> B{"lr_reservation_create"}
    B --> C["_lr_reservation_config(config_id)"]
    C --> D{"_lr_standard_flag('reservations')"}
    D -->|False| E["UserError: reservas desactivadas"]
    D -->|True| F["super().lr_reservation_create() in la_recaida_pos_ops"]
    F --> G["lr.table.reservation create + lr.pos.operation log"]
```

---

## 6. Installation and bootstrap

`post_init_hook(env)` (`hooks.py`) runs once, after the module's data files are loaded:

```mermaid
flowchart TD
    A["Module install"] --> B["load data/lr_pos_standard_data.xml"]
    B --> C["lr_pos_standard_default created (all toggles on, theme dark)"]
    C --> D["post_init_hook(env)"]
    D --> E{"env.ref('la_recaida_pos_standard.lr_pos_standard_default')"}
    E -->|not found| F["log warning, return"]
    E -->|found| G["pos.config.search([('lr_standard_id','=',False)])"]
    G --> H{"configs?"}
    H -->|none| I["return, nothing to do"]
    H -->|some| J["configs.write({'lr_standard_id': standard.id})"]
    J --> K["PosConfig.write triggers _lr_apply_standard()"]
    K --> L["log info: estandar asignado a N POS"]
```

Key properties:

* **Idempotent / re-install safe:** the hook only touches configurations whose `lr_standard_id`
  is empty, so a re-install never overwrites an explicit assignment.
* **Fail-soft:** if the default data record is missing (e.g. deleted), the hook logs a warning and
  returns — the module still installs.
* Because the hook goes through `pos.config.write()`, the newly assigned standard is immediately
  applied to each POS in the same transaction.

---

## 7. Security and access

`security/ir.access.csv` grants model access on `lr.pos.standard`:

| Access id | Group | Operation |
| --- | --- | --- |
| `access_lr_pos_standard_viewer` | `la_recaida_pos_config.group_lr_config_viewer` | read |
| `access_lr_pos_standard_manager` | `la_recaida_pos_config.group_lr_config_manager` | crud |
| `access_lr_pos_standard_pos_manager` | `point_of_sale.group_pos_manager` | crud |

`security/la_recaida_pos_standard_security.xml` adds the multi-company record rule
`rule_lr_pos_standard_company` (`ir.access`, `operation = crud`) with domain
`[('company_id', 'in', company_ids + [False])]`, so a standard is only visible inside its own
company (plus company-less records).

Practical consequence: **only a POS manager should edit a standard**. `_lr_apply_standard()`
writes `lr_theme` and `lr_auto_86`, both of which are listed in `_LR_CONFIG_ADMIN_FIELDS` in
`la_recaida_pos_config/models/pos_config.py`; a non-manager write on `pos.config` through that
path raises `AccessError` ("Solo un encargado puede modificar la configuracion del POS"). The
manager authority itself (`env.user.lr_is_pos_manager()`) is defined by
[la_recaida_branding_addon](../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md).

---

## 8. Menus and views

`views/lr_pos_standard_views.xml` publishes the standard as a first-class object of the POS
configuration center:

* Form view `lr_pos_standard_view_form` — general group (`name`, `sequence`, `company_id`,
  `active`), an **Operación** group with the six toggles, and a read-only list of the POS that
  use the standard (`config_ids`).
* List view `lr_pos_standard_view_list` — `sequence` handle, `name`, `theme`, `kds_enabled`,
  `reservations`, `split_bill`, `company_id`.
* Search view `lr_pos_standard_view_search` — `name` plus *Activos* / *Archivados* filters.
* Action `lr_pos_standard_action` (`list,form`) and menu item `lr_pos_standard_menu`
  (**Estandar POS**), placed under `la_recaida_pos_config.lr_config_menu`, sequence 10, visible
  to `la_recaida_pos_config.group_lr_config_viewer`.

The related configuration-center tooling (export/import of a POS configuration, admin console)
lives in [la_recaida_pos_config_addon](la_recaida_pos_config_addon.md) and
[la_recaida_pos_admin_addon](la_recaida_pos_admin_addon.md).

---

## 9. Dependency map

```mermaid
flowchart BT
    STD["la_recaida_pos_standard"]
    POS["point_of_sale"]
    REST["pos_restaurant"]
    BRAND["la_recaida_branding"]
    KDS["la_recaida_kds"]
    CFG["la_recaida_pos_config"]
    EMP["la_recaida_employees"]
    OPS["la_recaida_pos_ops"]
    ADMIN["la_recaida_pos_admin"]

    STD --> POS
    STD --> REST
    STD --> BRAND
    STD --> KDS
    STD --> CFG
    STD --> EMP
    STD --> OPS
    STD --> ADMIN
```

| Dependency | Why it is required |
| --- | --- |
| `point_of_sale` | `pos.config`, `iface_tipproduct` / `tip_product_id`, `point_of_sale.group_pos_manager` |
| `pos_restaurant` | Floor / table support behind the reservations toggle |
| [la_recaida_branding](../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md) | `res.users.lr_is_pos_manager()` authority; theme consumption in the POS shell |
| [la_recaida_kds](../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md) | The `_kds_prep_ready()` predicate that this module cuts when KDS is disabled |
| [la_recaida_pos_config](la_recaida_pos_config_addon.md) | `lr_theme`, `group_lr_config_viewer` / `group_lr_config_manager`, menu root `lr_config_menu` |
| [la_recaida_employees](../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md) | Employee/capacity guards that coexist with the split/ops toggles |
| [la_recaida_pos_ops](../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md) | `lr_split_enabled`, `_lr_reservation_config()`, `lr_reservation_create()` and `lr.table.reservation` |
| [la_recaida_pos_admin](la_recaida_pos_admin_addon.md) | `lr_auto_86` field, inventory console and 86 automation that the toggle drives |

Install order note: this module depends on the six La Recaída addons above, so it is always
loaded **last** within the POS administration group; its `post_init_hook` therefore runs when all
mapped fields already exist on `pos.config`. Runtime deployment (containers, addons path) is
documented in [runtime_deployment_and_operational_resilience](../runtime_deployment_and_operational_resilience.md).

---

## 10. Adding a new toggle (extension recipe)

1. Add the field to `LrPosStandard` and include its name in `STANDARD_TOGGLE_FIELDS`
   (`models/lr_pos_standard.py`).
2. Add it to the **Operación** group in `views/lr_pos_standard_views.xml` (and to the list view if
   it is a headline toggle).
3. Choose the enforcement style:
   * **Mapped field** → extend the `vals` dict built in `PosConfig._lr_apply_standard()` and let
     propagation handle it, or
   * **Live gate** → call `self._lr_standard_flag("<field>")` at the point where the feature is
     invoked (as done for `kds_enabled` and `reservations`).
4. Keep the fail-soft pattern: guard against missing prerequisites (like the `TIPS` product) before
   enabling a feature that would break payment, and never let a gate raise on a config with no
   standard.

---

## 11. Checks before installing / changing a standard

* `lr_standard_default` enables **all** toggles with `theme = dark`; turn off what the venue does
  not use **before** running the install, because the standard is authoritative and overwrites
  hand-set values on every assigned POS.
* `tips = True` requires a `product.template` with `default_code = "TIPS"`; otherwise the module
  logs a warning and forces `iface_tipproduct = False`.
* Archiving a standard (`active = False`) neutralises it: assigned POS fall back to each
  `pos.config`'s own values, and the live gates return their defaults (features ON).
* `ondelete="set null"` on `pos.config.lr_standard_id` means deleting a standard simply detaches
  its POS; nothing else is rewritten.
