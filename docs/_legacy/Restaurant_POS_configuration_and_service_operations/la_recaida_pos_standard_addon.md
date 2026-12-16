# La Recaída POS Standard (`la_recaida_pos_standard`)

## Introduction

`la_recaida_pos_standard` is the **activation nucleus** of the La Recaída point of sale. It
provides a single reusable configuration document, `lr.pos.standard`, that bundles the
*bar-level* operational decisions (is the KDS on? are reservations allowed? can the check be
split? is a tip asked for? is automatic 86 active? which POS theme?) and applies them
**authoritatively** onto every `pos.config` that declares it as its standard.

Before this addon, each POS had to be hand-tuned field by field (`lr_split_enabled`,
`lr_auto_86`, `lr_theme`, `iface_tipproduct`, …). With this addon those fields are derived
from one record per company/brand, so switching a mode for the whole venue is a single
checkbox change with a deterministic propagation and no need to re-enter POS forms.

The addon is intentionally small: **one new model, one extension of `pos.config`, one
extension of `pos.order.line`, and an install hook**. It owns no views beyond a maintenance
form/list, no controllers and no frontend assets; every behavioural detail lives in the
specialised addons it depends on.

| Aspect | Detail |
| --- | --- |
| Technical name | `la_recaida_pos_standard` |
| Version | `20.0.1.0.0` |
| Category / License | Point of Sale / LGPL-3 |
| New model | `lr.pos.standard` |
| Extended models | `pos.config`, `pos.order.line` |
| Entry points | `post_init_hook` (manifest) |
| Menu location | *Configuración La Recaída → Estandar POS* |

---

## 1. Where the module sits in the system

`la_recaida_pos_standard` is a **leaf/orchestrator** addon: it depends on the whole POS
specialisation stack and is depended upon by none of the business addons. It reads and writes
fields that other addons define, which is why its `depends` list is broad even though its code
surface is small.

```mermaid
flowchart TB
    STD["la_recaida_pos_standard"] --> CORE["point_of_sale / pos_restaurant"]
    STD --> BRAND["la_recaida_branding"]
    STD --> KDS["la_recaida_kds"]
    STD --> CFG["la_recaida_pos_config"]
    STD --> EMP["la_recaida_employees"]
    STD --> OPS["la_recaida_pos_ops"]
    STD --> ADM["la_recaida_pos_admin"]

    CFG --> BRAND
    CFG --> KDS
    KDS --> CORE
    OPS --> KDS
    ADM --> KDS
    EMP --> CORE

    STD -.->|"writes lr_split_enabled"| OPS
    STD -.->|"writes lr_auto_86"| ADM
    STD -.->|"writes lr_theme"| CFG
    STD -.->|"gates kds_sent_at"| KDS
    STD -.->|"groups + menu parent"| CFG
```

Field ownership map — the addon writes into fields it does not own, so the dependency list in
`__manifest__.py` must contain the owner of every mapped field:

| Field written by the standard | Owner module |
| --- | --- |
| `iface_tipproduct`, `tip_product_id` | `point_of_sale` (core) |
| `lr_theme` | `la_recaida_pos_config` — see [la_recaida_pos_config_addon](la_recaida_pos_config_addon.md) |
| `lr_split_enabled` | `la_recaida_pos_ops` — see [la_recaida_pos_ops_addon](la_recaida_pos_ops_addon.md) |
| `lr_auto_86` | `la_recaida_pos_admin` — see [la_recaida_pos_admin_addon](../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon.md) |
| `kds_sent_at` (consumed, not written) | `la_recaida_kds` — see [la_recaida_kds_addon](../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md) |
| `lr.table.reservation` flow (gated) | `la_recaida_pos_ops` |

For the wider picture of how the POS addons layer on top of Odoo, see
[Restaurant_POS_configuration_and_service_operations](../Restaurant_POS_configuration_and_service_operations.md).

---

## 2. Component map

```mermaid
flowchart LR
    subgraph STD["la_recaida_pos_standard"]
        MANIFEST["__manifest__.py<br/>depends + data + post_init_hook"]
        INIT["__init__.py<br/>models + hooks"]
        HOOKS["hooks.py<br/>post_init_hook"]
        MODEL["models/lr_pos_standard.py<br/>LrPosStandard"]
        PCFG["models/pos_config.py<br/>PosConfig"]
        POL["models/pos_order_line.py<br/>PosOrderLine"]
        DATA["data/lr_pos_standard_data.xml<br/>lr_pos_standard_default"]
        SEC["security/*.xml + ir.access.csv"]
        VIEW["views/lr_pos_standard_views.xml"]
    end

    MANIFEST --> DATA
    MANIFEST --> SEC
    MANIFEST --> VIEW
    MANIFEST --> HOOKS
    INIT --> MODEL
    INIT --> PCFG
    INIT --> POL
    HOOKS --> MODEL
    HOOKS --> PCFG
    MODEL -- "One2many config_ids" --> PCFG
    MODEL -- "write() re-applies" --> PCFG
    PCFG -- "reads flag" --> MODEL
    POL -- "reads flag" --> PCFG
    VIEW --> MODEL
```

| File | Role |
| --- | --- |
| `extra-addons/la_recaida_pos_standard/__init__.py` | Imports `models` and `hooks.post_init_hook` |
| `extra-addons/la_recaida_pos_standard/__manifest__.py` | Dependencies, four data files, `post_init_hook` declaration |
| `extra-addons/la_recaida_pos_standard/hooks.py` | `post_init_hook(env)`: assigns the shipped standard to POS without one |
| `extra-addons/la_recaida_pos_standard/models/lr_pos_standard.py` | `LrPosStandard` model + `STANDARD_TOGGLE_FIELDS` |
| `extra-addons/la_recaida_pos_standard/models/pos_config.py` | `lr_standard_id`, `_lr_standard_flag`, `_lr_resolve_tip_product`, `_lr_apply_standard`, `create`/`write` hooks, `lr_reservation_create` gate |
| `extra-addons/la_recaida_pos_standard/models/pos_order_line.py` | `_kds_prep_ready()` gate that disables command material |
| `extra-addons/la_recaida_pos_standard/data/lr_pos_standard_data.xml` | `lr_pos_standard_default` record (all toggles on, theme `dark`) |
| `extra-addons/la_recaida_pos_standard/security/la_recaida_pos_standard_security.xml` | Multi-company `ir.access` rule on `lr.pos.standard` |
| `extra-addons/la_recaida_pos_standard/security/ir.access.csv` | Read for config viewers, CRUD for config managers and POS managers |
| `extra-addons/la_recaida_pos_standard/views/lr_pos_standard_views.xml` | Form / list / search views, action and menu item |

---

## 3. The `lr.pos.standard` model

`LrPosStandard` is a flat, human-readable document. Every field is either metadata or a
toggle that maps onto real POS behaviour.

| Field | Type | Default | Effect |
| --- | --- | --- | --- |
| `name` | Char (required) | `Estandar La Recaida` | Label shown in the POS form |
| `sequence` | Integer | `10` | Ordering |
| `active` | Boolean | `True` | Archived standards are ignored by every gate and by `_lr_apply_standard` |
| `company_id` | Many2one `res.company` | `self.env.company` | Multi-company isolation |
| `config_ids` | One2many `pos.config` (`lr_standard_id`) | — | POS governed by this standard |
| `kds_enabled` | Boolean | `True` | Off: no comandas are produced and the KDS board stays empty |
| `reservations` | Boolean | `True` | Off: the POS refuses to create new reservations |
| `split_bill` | Boolean | `True` | Maps to `pos.config.lr_split_enabled` |
| `tips` | Boolean | `True` | Maps to `pos.config.iface_tipproduct` + `tip_product_id` |
| `inventory_86` | Boolean | `True` | Maps to `pos.config.lr_auto_86` |
| `theme` | Selection `dark` / `light` | `dark` | Maps to `pos.config.lr_theme` |

`STANDARD_TOGGLE_FIELDS` is the module-level set of the six operational toggles
(`kds_enabled`, `reservations`, `split_bill`, `tips`, `inventory_86`, `theme`). It exists so
that `write()` can decide whether the change requires re-propagation: metadata edits (name,
sequence, company) are cheap, toggle edits are not.

```python
def write(self, vals):
    res = super().write(vals)
    if STANDARD_TOGGLE_FIELDS & set(vals):
        # El estandar es autoritativo: al cambiarlo se reaplica a sus POS.
        self.config_ids._lr_apply_standard()
    return res
```

**Key invariant:** the standard is *authoritative*. A toggle change silently overwrites the
value that was set by hand on each linked `pos.config`. This is deliberate (one source of
truth) but means the standard must be configured *before* installing in production — see
[§7 Operational considerations](#7-operational-considerations).

---

## 4. Propagation: standard → `pos.config`

`PosConfig` gains a single new field, `lr_standard_id` (`Many2one` to `lr.pos.standard`,
indexed, `ondelete="set null"` so deleting a standard never blocks on POS records).

### 4.1 `_lr_apply_standard()`

The single place where a standard is translated into real POS field values:

| Standard toggle | `pos.config` write |
| --- | --- |
| `split_bill` | `lr_split_enabled` |
| `inventory_86` | `lr_auto_86` |
| `theme` | `lr_theme` |
| `tips = True` and a `TIPS` product exists | `iface_tipproduct = True`, `tip_product_id = <variant>` |
| `tips = True` and no `TIPS` product | `iface_tipproduct = False` + `_logger.warning` |
| `tips = False` | `iface_tipproduct = False` |

```mermaid
flowchart TD
    A["_lr_apply_standard() on config_ids"] --> B{"standard exists and active?"}
    B -- "no" --> Z["skip this config"]
    B -- "yes" --> C["build vals: lr_split_enabled, lr_auto_86, lr_theme"]
    C --> D{"standard.tips?"}
    D -- "yes" --> E["_lr_resolve_tip_product()<br/>search product.template default_code = TIPS"]
    E --> F{"variant found?"}
    F -- "yes" --> G["iface_tipproduct = True<br/>tip_product_id = variant id"]
    F -- "no" --> H["iface_tipproduct = False<br/>logger.warning, no exception"]
    D -- "no" --> I["iface_tipproduct = False"]
    G --> J["config.with_context(lr_skip_standard_apply=True).write(vals)"]
    H --> J
    I --> J
    J --> Z
```

The *degraded* tip branch is a deliberate design decision: turning tips on without a product
carrying `default_code = TIPS` would break payment in the POS, so the module prefers to leave
tips off and leave a trace in the log rather than abort a POS load, a hook, or a batch write.

The TIPS product lookup is a plain `search([("default_code", "=", "TIPS")], limit=1)` on
`product.template`; the first product variant becomes `tip_product_id`. Provisioning the TIPS
product itself is an operations task handled by
[`scripts/fix_tip_product.py`](../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_catalog_data_maintenance.md)
and covered in the tip/tax operations documentation.

### 4.2 When propagation runs

Three entry points call `_lr_apply_standard()`:

1. **`LrPosStandard.write()`** — when one of `STANDARD_TOGGLE_FIELDS` changes.
2. **`PosConfig.write()`** — when `lr_standard_id` changes, unless the context flag
   `lr_skip_standard_apply` is set. That flag is set by `_lr_apply_standard()` itself when it
   writes the mapped fields, which breaks any possible re-entry.
3. **`PosConfig.create()`** — `@api.model_create_multi`; newly created configs that already
   carry a standard are normalised immediately.

```mermaid
sequenceDiagram
    participant U as Manager (backend)
    participant S as LrPosStandard
    participant C as PosConfig
    participant P as product.template

    U->>S: write({"tips": False})
    S->>S: super().write(vals)
    S->>S: STANDARD_TOGGLE_FIELDS & set(vals) is non-empty
    S->>C: config_ids._lr_apply_standard()
    C->>P: search default_code = TIPS (only when tips is on)
    P-->>C: variant or empty
    C->>C: write(vals) with context lr_skip_standard_apply=True
    C-->>S: True
    S-->>U: True
```

```mermaid
sequenceDiagram
    participant U as Manager (POS form)
    participant C as PosConfig
    participant S as LrPosStandard

    U->>C: write({"lr_standard_id": 3})
    C->>C: super().write(vals)
    C->>C: context has lr_skip_standard_apply?
    alt not set
        C->>S: read toggles
        S-->>C: kds_enabled, reservations, split_bill, tips, inventory_86, theme
        C->>C: _lr_apply_standard() writes mapped fields
    else set
        C-->>U: no re-application (already inside apply)
    end
    C-->>U: True
```

---

## 5. Runtime gates: the two toggles that are read live

`split_bill`, `inventory_86` and `theme` are *materialised* into `pos.config` fields, so they
are enforced by the owning addons without any code here. The remaining two toggles,
`kds_enabled` and `reservations`, have no equivalent scalar field — they are read **live** at
the moment of the operation through `_lr_standard_flag()`.

### 5.1 `_lr_standard_flag(flag, default=True)`

```python
def _lr_standard_flag(self, flag, default=True):
    """Valor de un toggle del estandar; sin estandar se conserva el POS."""
```

Semantics:

* POS **without** a standard → returns `default` (`True`): the feature stays available.
* Standard **archived** (`active = False`) → returns `default` (`True`): archiving a standard
  disarms its gates rather than freezing the POS.
* Otherwise → the boolean value of the toggle.

This *fail-open* default is what allows the addon to be installed on a POS that has not been
assigned a standard yet without disabling kitchen service or reservations.

### 5.2 `reservations` gate

`PosConfig.lr_reservation_create(config_id, table_id, vals)` is overridden. It first resolves
the config with the helper inherited from `la_recaida_pos_ops`
(`_lr_reservation_config`, which validates the id and company), then raises `UserError` if the
standard has reservations disabled; otherwise it delegates to `super()`. The gate therefore
sits **in front of** the original validation (manager check, table ownership, slot
availability), so a disabled standard rejects the request regardless of the caller's
privileges. Existing reservations are not touched — as the field help states, they are kept.

See [la_recaida_pos_ops_addon](la_recaida_pos_ops_addon.md) for the reservation model and the
rest of the reservation surface.

### 5.3 `kds_enabled` gate

`PosOrderLine._kds_prep_ready()` is overridden in `la_recaida_pos_standard` and returns `False`
when the POS standard has the KDS off. In `la_recaida_kds` this predicate is the *single
source of truth* for "this line is command material": it is consulted by `create()` (to decide
whether to stamp `kds_sent_at`), by `_kds_visible()` (board membership) and by the KDS printer
queue. Cutting it at the origin means:

* `kds_sent_at` is never written,
* no comanda is queued or printed,
* the station board stays empty,
* no half-sent lines are left behind (the failure mode this placement avoids).

Payment, tables, courses and everything else continue working unchanged — the help text on
`kds_enabled` states exactly that: *"Apagado: no se envian comandas a estacion ni se alimenta
el tablero. El cobro y las mesas siguen funcionando."*

```mermaid
flowchart TD
    A["pos.order.line.create / _kds_visible / _kds_print"] --> B["_kds_prep_ready()"]
    B --> C["la_recaida_pos_standard override"]
    C --> D{"config._lr_standard_flag('kds_enabled')"}
    D -- "False" --> E["return False:<br/>no kds_sent_at, no print job, empty board"]
    D -- "True" --> F["super()._kds_prep_ready():<br/>order + station + qty > 0 + not refund + course fired"]
    F --> G["command material"]
```

See [la_recaida_kds_addon](../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md)
and [pos_hardware_printing_bridge](../Kitchen_fulfillment_and_peripheral_printing/pos_hardware_printing_bridge.md)
for the consumer side.

---

## 6. Installation, data and post-init behaviour

### 6.1 Manifest data files

| Load order | File | Purpose |
| --- | --- | --- |
| 1 | `security/la_recaida_pos_standard_security.xml` | `ir.access` multi-company rule |
| 2 | `security/ir.access.csv` | Model access by group |
| 3 | `data/lr_pos_standard_data.xml` | `lr_pos_standard_default` record |
| 4 | `views/lr_pos_standard_views.xml` | Views, action, menu item |

The shipped record `la_recaida_pos_standard.lr_pos_standard_default` enables **everything**
(`kds_enabled`, `reservations`, `split_bill`, `tips`, `inventory_86` = `True`, `theme` =
`dark`). It is referenced by external id from the hook, so renaming it breaks the hook (the
hook logs a warning instead of failing).

### 6.2 `post_init_hook(env)`

```mermaid
sequenceDiagram
    participant M as Module install
    participant H as post_init_hook
    participant S as lr.pos.standard
    participant C as pos.config

    M->>H: post_init_hook(env)
    H->>S: env.ref("la_recaida_pos_standard.lr_pos_standard_default")
    alt default standard missing
        S-->>H: empty
        H->>H: _logger.warning (no exception)
    else found
        S-->>H: record
        H->>C: search([("lr_standard_id", "=", False)])
        alt no unassigned POS
            C-->>H: empty set
        else some POS
            C-->>H: configs
            H->>C: write({"lr_standard_id": standard.id})
            H->>H: _logger.info with count
        end
    end
```

Properties of the hook:

* **Idempotent.** It only touches configurations whose `lr_standard_id` is empty, so
  re-installing or upgrading never duplicates or overrides an existing assignment.
* **Non-fatal.** If the default record cannot be resolved, the hook logs a warning and returns;
  the module still installs.
* **Wide blast radius.** Because the standard is authoritative, assigning it in the hook
  immediately applies all six toggles onto every previously unassigned POS. The hook's
  docstring warns explicitly: *"revisar los toggles antes de instalar en produccion."*

### 6.3 Security

* `lr.pos.standard` is filtered by company through an `ir.access` record
  (`[('company_id', 'in', company_ids + [False])]`), so each company only sees its own
  standards.
* Read access is granted to `la_recaida_pos_config.group_lr_config_viewer`; full CRUD to
  `la_recaida_pos_config.group_lr_config_manager` and `point_of_sale.group_pos_manager`. The
  group hierarchy itself is defined by [la_recaida_pos_config_addon](la_recaida_pos_config_addon.md).
* Because a toggle change re-writes `pos.config` fields, the *effective* permission to change
  venue behaviour is "can edit a standard", not "can edit a POS".

### 6.4 Views and menu

`views/lr_pos_standard_views.xml` contributes:

* a form with the *Operación* group (three toggles per column) plus a **read-only** list of the
  POS using the standard (`config_ids readonly="1"`),
* a reorderable list (`sequence` with `widget="handle"`),
* a search view with *Activos* / *Archivados* filters,
* `lr.pos.standard` action and the menu item `Estandar POS` (sequence 10) parented to
  `la_recaida_pos_config.lr_config_menu`, visible to config viewers.

The menu parent is a cross-module external id, which is one more reason the dependency on
`la_recaida_pos_config` cannot be dropped.

---

## 7. Operational considerations

| Situation | Behaviour |
| --- | --- |
| POS has no standard | Every gate returns `True` (fail-open); nothing is auto-applied |
| Standard archived | Same as no standard: gates open, no propagation |
| Standard deleted | `ondelete="set null"` → linked POS revert to "no standard" |
| `tips` on, no `TIPS` product | Warning in log, `iface_tipproduct = False`; provisioning the TIPS product (see [odoo_operations_and_data_scripts](../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_catalog_data_maintenance.md)) and re-saving the standard fixes it |
| Hand-edited `lr_split_enabled`, `lr_auto_86`, `lr_theme`, `iface_tipproduct` | Overwritten the next time the standard is saved or reassigned |
| KDS switched off mid-session | New lines produce no comanda; lines already sent keep their state and stay on the board per `la_recaida_kds` visibility rules |
| Reservations switched off mid-session | New reservations rejected with `UserError`; existing ones are preserved and remain manageable |

### Recovering from a wrong toggle

1. Open *Configuración La Recaída → Estandar POS*.
2. Fix the toggle (this immediately re-propagates to every linked POS).
3. If a POS should be exempt, clear its `lr_standard_id` — the gates revert to fail-open and
   the fields keep their last applied value, so set them explicitly afterwards.

### Install / upgrade in this repository

The module is picked up automatically because the whole `extra-addons` directory is mounted
into the Odoo service (`./extra-addons:/mnt/extra-addons` in `docker-compose.yml`). Typical
commands:

```bash
docker compose up -d odoo
docker compose exec odoo odoo -d odoo_pos -u la_recaida_pos_standard --stop-after-init
```

The custom entrypoint (`config/odoo-entrypoint.sh`) only injects `admin_passwd` into a
temporary config copy; it does not alter module discovery. See
[container_deployment_and_bootstrap](../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md)
for the full deployment story.

---

## 8. Extending the standard

The pattern is deliberately uniform. To add a new venue-wide switch:

1. Add the Boolean/Selection field to `lr.pos.standard` (with a `help` that states the runtime
   consequence).
2. Add its name to `STANDARD_TOGGLE_FIELDS` so `write()` re-propagates.
3. Choose the enforcement style:
   * **Materialised** — add the mapping inside `PosConfig._lr_apply_standard()`, writing a real
     field owned by the relevant addon (and add that addon to `depends`).
   * **Live gate** — read it with `config._lr_standard_flag("<field>")` at the exact point the
     operation happens (the KDS and reservation gates are the two reference implementations).
4. Add the field to the *Operación* group of `views/lr_pos_standard_views.xml` and to the
   shipped default record if it should ship enabled.
5. If the new toggle maps a field that lives in another addon, verify that addon is in
   `depends` — otherwise the write raises at install/propagation time.

No change is needed in `hooks.py`: the hook only assigns the standard, it does not enumerate
toggles.

---

## 9. Related documentation

* [Restaurant_POS_configuration_and_service_operations](../Restaurant_POS_configuration_and_service_operations.md) — parent module
* [la_recaida_pos_config_addon](la_recaida_pos_config_addon.md) — groups, `lr_theme`, menu parent, config export/import
* [la_recaida_pos_ops_addon](la_recaida_pos_ops_addon.md) — split check (`lr_split_enabled`) and reservations (gated by the standard)
* [la_recaida_pos_admin_addon](../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon.md) — `lr_auto_86` and the admin console
* [la_recaida_kds_addon](../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md) — `_kds_prep_ready` consumer chain
* [la_recaida_branding_addon](../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md) — POS shell and theme tokens
* [la_recaida_employees_addon](../Workforce_and_inventory_resource_controls/la_recaida_employees_addon.md) — employee/capability permissions used by the gated operations
* [odoo_operations_and_data_scripts](../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts.md) — TIPS product provisioning and other maintenance scripts
* [container_deployment_and_bootstrap](../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md) — compose services, entrypoint and backup
