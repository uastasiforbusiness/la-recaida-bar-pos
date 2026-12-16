# La Recaida POS Config — Control Center

The **Control Center** is the administrative heart of the `la_recaida_pos_config` addon. It turns the
generic Odoo **Settings** form into a single, bar-specific console ("Centro de control La Recaida")
that configures one POS terminal (`pos.config`) from top to bottom, and it protects that console
with two server-side safeguards:

1. **A write guard on `pos.config`** — administrative La Recaida fields can only be changed by a
   *encargado* (`point_of_sale.group_pos_manager` or `base.group_system`).
2. **A manager-only configuration backup/restore** — a deterministic JSON export and a strictly
   validated JSON import of the terminal configuration.

Its two code components are:

| Component | File | Role |
|---|---|---|
| `PosConfig` | `extra-addons/la_recaida_pos_config/models/pos_config.py` | Owns the three *control-center-native* terminal fields, the pickup-screen action, and the `write()` ACL gap closer |
| `ResConfigSettings` | `extra-addons/la_recaida_pos_config/models/res_config_settings.py` | The Settings façade: `related` bridges to `pos.config`, the persisted opening checklist, the read-only cash-printer summary, and the export/import entry points |

The rest of the addon lives in sibling pages:
[backup & restore](la_recaida_pos_config_backup_restore.md) (the `lr.config.export` /
`lr.config.import` wizards that consume the payload this page produces),
[menu schedule](la_recaida_pos_config_menu_schedule.md) (`lr.pos.menu` and its validity window), and
[modifier limits](la_recaida_pos_config_modifier_limits.md). The addon-level overview is in
[la_recaida_pos_config_addon.md](../la_recaida_pos_config_addon.md).

---

## 1. Position in the system

`la_recaida_pos_config` declares six dependencies in its manifest
(`extra-addons/la_recaida_pos_config/__manifest__.py`): `point_of_sale`, `pos_restaurant`, `pos_hr`,
`l10n_mx`, `la_recaida_kds` and `la_recaida_branding`. The Control Center is the layer that stitches
all of them into one screen.

```mermaid
flowchart TD
    subgraph CORE["Odoo 20 core"]
        POS["point_of_sale<br/>pos.config, res.config.settings"]
        REST["pos_restaurant<br/>restaurant.floor"]
        HR["pos_hr<br/>manager_employee_ids"]
    end

    subgraph LR["La Recaida addons"]
        BRAND["la_recaida_branding<br/>res.users.lr_is_pos_manager()"]
        KDS["la_recaida_kds<br/>kds.printer, kds_station"]
        EMP["la_recaida_employees<br/>lr_cash_float_amount, lr_drawer_*"]
        ADM["la_recaida_pos_admin<br/>lr_auto_86, in-POS console"]
        CFG["la_recaida_pos_config<br/>(this addon)"]
    end

    subgraph CC["Control Center (this module)"]
        PC["PosConfig<br/>pos_config.py"]
        RCS["ResConfigSettings<br/>res_config_settings.py"]
    end

    POS --> PC
    POS --> RCS
    REST --> RCS
    HR --> RCS
    KDS --> RCS
    KDS --> PC
    BRAND --> PC
    BRAND --> RCS
    EMP --> CC
    ADM --> CC
    PC --> RCS
    CFG --> CC
```

### 1.1 Field ownership map

The Control Center *displays and edits* many more fields than it *defines*. Understanding who owns
each field is essential, because the write guard and the export field list both reference fields
declared elsewhere.

| Field | Declared in | Surfaced in Settings via | Admin-guarded? |
|---|---|---|---|
| `lr_theme`, `lr_floor_view`, `lr_menu_filter` | **this module** (`PosConfig`) | `related="pos_config_id.*"` | Yes |
| `lr_cash_float_amount`, `lr_drawer_require_note`, `lr_drawer_deposit_required`, `lr_drawer_block_clocked_in`, `lr_require_open_drawer` | [la_recaida_employees](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon.md) | `related="pos_config_id.*"` | Yes |
| `lr_auto_86` | [la_recaida_pos_admin](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon.md) | in-POS console only | Yes |
| `receipt_header`, `session_closing_mode`, `iface_*`, `use_pricelist`, … | Odoo core `pos.config` | core `pos_*` bridge fields | No (core ACLs) |
| `kds_station` on categories | [la_recaida_kds](../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md) | `pos.category` action button | n/a |
| `lr_audit_*` policies | [la_recaida_audit](../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon.md) | audit tab of the in-POS console | No |

> **Rule of thumb:** every field listed in `_LR_CONFIG_ADMIN_FIELDS` must also be editable from the
> Control Center UI. If a new administrative field is added to `pos.config` by any `la_recaida_*`
> module, it must be appended to `_LR_CONFIG_ADMIN_FIELDS` and, when it should survive a backup,
> to `EXPORT_CONFIG_FIELDS`.

---

## 2. The `pos.config` extension

### 2.1 The three control-center fields

`PosConfig` adds three fields to `pos.config`, all with safe defaults so a fresh terminal behaves
like a standard Odoo POS:

- **`lr_theme`** — `Selection([("dark","Oscuro"),("light","Claro")])`, default `dark`. Applied to the
  branded POS shell (see [la_recaida_branding_addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md)).
- **`lr_floor_view`** — `Selection([("kanban","Tarjetas (Kanban)"),("grid","Cuadricula")])`, default
  `kanban`. Chooses how tables are laid out on the floor screen.
- **`lr_menu_filter`** — `Boolean`, default `False`. When enabled, the POS catalog is restricted to
  the categories of currently valid `lr.pos.menu` records; if **no** menu is valid, the full catalog
  remains available (fail-open). The runtime behaviour is documented in
  [menu schedule](la_recaida_pos_config_menu_schedule.md).

### 2.2 The ACL gap that the `write()` guard closes

In Odoo 20, `la_recaida_pos_config.group_lr_config_viewer` *implies* `point_of_sale.group_pos_user`
(`security/la_recaida_pos_config_security.xml`). `group_pos_user` carries read **and write** on
`pos.config`, so a viewer — a cashier-level profile that should be read-only in the console — would
otherwise be able to `write()` any terminal setting through the ORM or RPC.

`PosConfig.write()` closes that gap by intersecting the incoming `vals` with
`_LR_CONFIG_ADMIN_FIELDS` and rejecting the whole write with `AccessError` when the user is not a
POS manager:

```python
_LR_CONFIG_ADMIN_FIELDS = (
    "lr_theme", "lr_floor_view", "lr_menu_filter",
    "lr_auto_86", "lr_cash_float_amount", "lr_drawer_require_note",
    "lr_drawer_deposit_required", "lr_drawer_block_clocked_in",
    "lr_require_open_drawer",
)

def write(self, vals):
    admin_fields = set(vals) & set(_LR_CONFIG_ADMIN_FIELDS)
    if admin_fields and not self.env.user.lr_is_pos_manager():
        raise AccessError(self.env._(
            "Solo un encargado puede modificar la configuracion del POS."
        ))
    return super().write(vals)
```

Design notes:

- The check is **all-or-nothing on the call**: a batch write that mixes an admin field with
  harmless fields is rejected entirely.
- Authority is **not** defined locally. `lr_is_pos_manager()` lives in
  [la_recaida_branding_addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md)
  (`res.users.lr_is_pos_manager`) and returns `True` for `point_of_sale.group_pos_manager` or
  `base.group_system` ("break glass"). Every `la_recaida_*` module delegates to it.
- Because the guard lives on `write()`, it protects **every** path into `pos.config` — the Settings
  form, the in-POS console, direct RPC/XML-RPC, and the JSON import wizard.

```mermaid
flowchart LR
    A["write(vals) on pos.config"] --> B{"vals ∩ _LR_CONFIG_ADMIN_FIELDS<br/>non-empty?"}
    B -- "no" --> F["super().write(vals)"]
    B -- "yes" --> C{"env.user.lr_is_pos_manager()?"}
    C -- "yes" --> F
    C -- "no" --> D["raise AccessError"]
    F --> E["Write committed"]
```

### 2.3 The pickup-screen action

`_lr_pickup_action()` is a small helper that returns an `ir.actions.act_url` pointing at
`/lr/pickup/<config_id>/<access_token>`. It resolves the config from `context['active_id']`, falls
back to the first config of the current company that has an `access_token`, and raises a `UserError`
when no token exists at all. It is the seam the branding/add-on UI uses to open the customer pickup
display for a given terminal.

---

## 3. The Settings façade — `ResConfigSettings`

`ResConfigSettings` inherits `res.config.settings` and is reachable in the backend from the
**Configuracion La Recaida** menu item (`views/menu.xml`, action `lr_pos_config_action`, path
`lr-configuracion`) or from a dedicated `La Recaida` app block inside the standard Settings form
(`views/res_config_settings_views.xml`, priority 100, inherited into
`base.res_config_settings_view_form`).

### 3.1 Anatomy of the form

The inherited arch adds nine numbered blocks, each mapping onto a configuration concern:

| Block | Content | Notes |
|---|---|---|
| 1. General y terminal | session closing mode/hour, tax & price options | tax block restricted to `base.group_system` |
| 2. Salón y mesas | floors, `lr_floor_view`, courses | `pos_module_pos_restaurant` readonly while a session is open |
| 3. Carta y precios | categories, presets, **`lr_menu_filter`** + "Editar menús" button, pricelists | links to `lr.pos.menu` |
| 4. Comandas e impresión | receipt/preparation printers, KDS printer button, **read-only cash-printer summary** | KDS/printer buttons gated by `point_of_sale.group_pos_manager` |
| 5. Formato de ticket | header/footer, custom business info + logo, `iface_printbill`, `basic_receipt` | reuses core fields, no new storage |
| 6. Cobros y facturación | payment methods, journals, tips, **drawer policy fields** | drawer fields come from `la_recaida_employees` |
| 7. Usuarios y turnos | `pos_hr` role lists, unique ticket code | role lists are written through `hr.employee`, not directly |
| 8. Apariencia | **`lr_theme`**, customer display background | |
| 9. Operación y seguridad | **opening checklist** + **export/import buttons** | backup buttons gated by `group_lr_config_manager` / `base.group_system` |

A warning banner appears whenever `pos_has_active_session` is set:

> *Hay una sesion abierta en este POS. Algunos cambios solo se aplican al cerrarla.*

Data scoping is driven by `pos_config_id` (picked in the form header with `no_open`/`no_create`).
Every `lr_*` field on the wizard is a `related` on `pos_config_id`, so the wizard is a thin,
stateless bridge.

### 3.2 The `company_currency_id` helper

`lr_cash_float_amount` is a `Monetary` field owned by `la_recaida_employees` (currency field
`currency_id` on `pos.config`). To render it in Settings without duplicating the currency logic,
`ResConfigSettings` declares `company_currency_id`
(`related="company_id.currency_id"`, read-only) and points the wizard-side field at it via
`currency_field="company_currency_id"`.

### 3.3 The persisted opening checklist

The four checklist booleans are **not** stored on the wizard. They are surfaced as computed fields
with inverses, backed by `ir.config_parameter` rows namespaced per terminal:

```mermaid
flowchart LR
    subgraph PARAMS["ir.config_parameter (sudo)"]
        P1["la_recaida.pos_config.check.printers.&lt;config_id&gt;"]
        P2["la_recaida.pos_config.check.test_sale.&lt;config_id&gt;"]
        P3["la_recaida.pos_config.check.pins.&lt;config_id&gt;"]
        P4["la_recaida.pos_config.check.reports.&lt;config_id&gt;"]
    end

    F1["lr_check_printers"] --> P1
    F2["lr_check_test_sale"] --> P2
    F3["lr_check_pins"] --> P3
    F4["lr_check_reports"] --> P4
```

- `CHECK_PARAMS` maps wizard field name → parameter prefix.
- `_compute_lr_checks` performs **one** `search` over all needed keys for the whole recordset
  (batched, not per-record), then coerces the stored strings `"True"`, `"true"`, `"1"` to booleans.
- `_inverse_lr_check_*` all funnel into `_lr_write_check(field_name)`, which raises `AccessError`
  unless `lr_is_manager(env.user)`, then writes `set_bool` per record.

Because the checklist is stored in `ir.config_parameter`, it survives module upgrades and travels
inside the JSON export (see §4) — but only the keys whose suffix matches the target `pos.config` id.

### 3.4 The read-only cash-printer summary

Block 4 shows a *snapshot* of the terminal's cash-drawer printer. It is purely computed
(`_compute_lr_cash_printer_summary`, `@api.depends("pos_receipt_printer_ids")`) and deliberately
non-editable: the authoritative records are `pos.printer` (core) reached via the "Impresoras de
recibos (caja)" button (`action_lr_pos_printer_receipt`, domain `use_type = 'receipt'`).

The summary takes `pos_receipt_printer_ids.sudo()[:1]` — the **first** receipt printer, i.e. the one
that rings up the sale — and translates `use_lna` / `use_cashdrawer` into `Si`/`No`, resolves
`paper_size` through the field's own `_description_selection(env)` so labels never drift from the
model, and formats `timeout` as `<n> ms`. With no printer linked it renders
*"Sin impresora de recibos"* and blanks the remaining columns.

### 3.5 Permission helpers

Three small helpers centralise the manager question inside the wizard:

| Helper | Behaviour |
|---|---|
| `lr_is_manager(user)` (module-level) | Delegates to `user.lr_is_pos_manager()` — *"Autoridad unica en branding"* |
| `lr_can_manage` (computed, `@api.depends_context("uid")`) | Drives `readonly="not lr_can_manage"` on the checklist fields in the view |
| `_lr_is_manager()` / `_lr_check_manager()` | Raise `AccessError` on non-managers; used by the checklist inverse and by export/import |

The comment in the source is explicit about the intent: the local `LR_MANAGER_GROUPS` constant
**must no longer** decide anything — the branding helper is the single authority.

---

## 4. Configuration backup: the v1 payload

`lr_build_config_payload()` is the single producer of the backup document. It is marked
`@api.private` and is reused **outside** the wizard: the in-POS console of
[la_recaida_pos_admin](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon.md)
instantiates `res.config.settings.new({"pos_config_id": config.id})` and calls it to build the same
payload, so backend and POS export byte-identical files.

### 4.1 Shape of the document

```json
{
  "format": "la_recaida_pos_config.v1",
  "pos.config": { "id": 1, "name": "...", "lr_theme": "dark", "...": "..." },
  "kds.printer": [ { "id": 4, "name": "Barra", "station": "bar", "ip": "192.168.1.50", "port": 9100, "auto_print": true, "active": true } ],
  "pos.category": [ { "id": 2, "name": "Cocteles", "kds_station": "bar" } ],
  "ir.config_parameter": { "la_recaida.pos_config.check.printers.1": "True" }
}
```

| Section | Source | Field subset |
|---|---|---|
| `pos.config` | `config.read(EXPORT_CONFIG_FIELDS, load=False)` + `id` | 23 core/La Recaida fields: receipts, closing mode, `iface_*`, cash control, pricelist/presets, and the three `lr_*` control-center fields |
| `kds.printer` | `kds.printer` where `company_id in (config.company, False)` | `PRINTER_FIELDS = ["name","station","ip","port","auto_print","active"]` |
| `pos.category` | all `pos.category` | `CATEGORY_FIELDS = ["name","kds_station"]` |
| `ir.config_parameter` | `la_recaida.pos_config.check.%` rows whose key **ends with** `.<config_id>` | raw string values |

Two details matter for round-tripping:

- `load=False` on both `read()` calls: the export stores *database* values (e.g. `False` instead of
  an empty string), which is exactly what the importer's type validation expects.
- The parameter filter uses `endswith(suffix)`, where `suffix = ".%s" % config.id` (or `""` when
  there is no config). This is why the parameter namespace **must** end with the terminal id — the
  same convention used by `_lr_admin_checklist` in `la_recaida_pos_admin`.

### 4.2 `action_lr_export()`

```mermaid
sequenceDiagram
    participant U as Encargado (Settings UI)
    participant W as res.config.settings
    participant P as ir.config_parameter
    participant E as lr.config.export
    U->>W: click "Exportar configuracion (JSON)"
    W->>W: _lr_check_manager()
    W->>P: search keys like la_recaida.pos_config.check.%
    P-->>W: rows ending with .config_id
    W->>W: lr_build_config_payload()
    W->>E: create(name, data=BinaryBytes(json))
    W-->>U: ir.actions.act_url /web/content/lr.config.export/ID/data/NAME?download=true
    U->>E: GET download
```

The wizard returns an `act_url` with `target: "self"`, so the browser downloads
`la_recaida_pos_config_<id>.json` without leaving the form. The `BinaryBytes` wrapper (Odoo 20) keeps
the filename attached to the binary attachment.

### 4.3 `action_lr_import()`

This action performs **no work itself**: after the manager check it simply opens the
`lr.config.import` wizard in a dialog. The actual validation and application live in that wizard —
documented in [backup & restore](la_recaida_pos_config_backup_restore.md). In short, it enforces a
8 MB ceiling, a strict `format == "la_recaida_pos_config.v1"` check, per-field type validation, a
company/record-existence check for every referenced id, and a diff-before-write step (so the core's
"receipt header/footer keys require admin" rule is not tripped by unchanged values).

---

## 5. End-to-end flows

### 5.1 Marking an opening-checklist item

```mermaid
sequenceDiagram
    participant U as Viewer (cashier profile)
    participant U2 as Encargado
    participant V as Settings form
    participant W as res.config.settings
    participant P as ir.config_parameter
    Note over U: lr_can_manage = False -> fields readonly in the view
    U2->>V: toggle lr_check_printers
    V->>W: write + inverse
    W->>W: _lr_write_check("lr_check_printers")
    W->>W: _lr_is_manager() -> lr_is_pos_manager()
    W->>P: set_bool("...printers.<id>", value)
    P-->>W: ok
    W-->>V: form refreshes via _compute_lr_checks
```

The form-level `readonly="not lr_can_manage"` is a **convenience**, not the security boundary; the
server-side `_lr_write_check` raises `AccessError` independently.

### 5.2 Guarded write from any other path

```mermaid
sequenceDiagram
    participant POS as POS console / RPC
    participant PC as pos.config
    participant RS as res.users
    POS->>PC: write({"lr_theme": "light", "name": "Caja 1"})
    PC->>RS: user.lr_is_pos_manager()
    RS-->>PC: False (viewer, not manager)
    PC-->>POS: AccessError "Solo un encargado puede modificar la configuracion del POS."
    Note over PC: the whole batch is rejected, including "name"
```

---

## 6. Security model

### 6.1 Groups declared by the addon

| Group | Implies | Effect |
|---|---|---|
| `la_recaida_pos_config.group_lr_config_viewer` | `point_of_sale.group_pos_user` | Can open the Settings console (read) — `cr` on `res.config.settings` |
| `la_recaida_pos_config.group_lr_config_manager` | the viewer group **and** `point_of_sale.group_pos_manager` | Can edit the console, run the checklist, and export/import |

`security/ir.access.csv` grants `lr.config.export` / `lr.config.import` CRUD to
`group_lr_config_manager`, `point_of_sale.group_pos_manager` and `base.group_system`, and gives
`lr.pos.menu` read to `group_pos_user` + the viewer group, CRUD to the manager group and system.

### 6.2 Defence in depth

```mermaid
flowchart TD
    subgraph L1["Layer 1 — view"]
        V1["groups= on the app / buttons / settings blocks"]
        V2["readonly='not lr_can_manage'"]
    end
    subgraph L2["Layer 2 — ORM"]
        O1["res.config.settings._lr_check_manager()"]
        O2["res.config.settings._lr_write_check()"]
        O3["pos.config.write() guard"]
    end
    subgraph L3["Layer 3 — import wizard"]
        I1["lr.config.import.action_import()<br/>manager check + schema validation"]
    end
    L1 --> L2 --> L3
```

Any single layer can be bypassed without compromising the terminal: the view-level `groups` are
decorative compared with `_lr_check_manager()`, and `pos.config.write()` catches everything that
does not go through the wizard at all.

---

## 7. Extension points and coupling notes

- **Adding an administrative terminal field.** Declare it on `pos.config` (in the module that owns
  the feature), add it to `_LR_CONFIG_ADMIN_FIELDS` here, add a `related` field plus a `<setting>`
  in `views/res_config_settings_views.xml`, and — if it must survive a backup — append it to
  `EXPORT_CONFIG_FIELDS`.
- **`EXPORT_CONFIG_FIELDS` is a whitelist.** Both the exporter (`lr_build_config_payload`) and the
  importer (`_lr_apply`: `{k: v for k, v in config_data.items() if k in EXPORT_CONFIG_FIELDS}`) use
  the same constant, so a field absent from it is silently dropped in both directions.
- **`lr_build_config_payload()` is shared API.** The in-POS console's `lr_config_export` /
  `lr_config_import` rely on it; keep it `@api.private`, keep it tolerant of a missing
  `pos_config_id`, and do not rename the `format` string without a migration.
- **`lr_is_manager()` is a delegation shim.** The real definition is
  `res.users.lr_is_pos_manager` in
  [la_recaida_branding_addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md).
  Never re-implement the group check locally.
- **Checklist parameter namespace.** Keys must end with `.<config_id>`; anything else is invisible to
  both the compute and the export filter.

---

## 8. Quick reference

| Symbol | Kind | Purpose |
|---|---|---|
| `_LR_CONFIG_ADMIN_FIELDS` | tuple (module constant) | Fields protected by `pos.config.write()` |
| `CHECK_PARAMS` | dict (module constant) | wizard field → `ir.config_parameter` prefix |
| `EXPORT_CONFIG_FIELDS` | list (module constant) | Whitelist of `pos.config` fields in the v1 payload |
| `PRINTER_FIELDS` / `CATEGORY_FIELDS` | list (module constants) | Field subsets exported for `kds.printer` / `pos.category` |
| `lr_is_manager(user)` | function | Delegates to `res.users.lr_is_pos_manager()` |
| `PosConfig.lr_theme` / `.lr_floor_view` / `.lr_menu_filter` | fields | Terminal appearance, floor layout, menu filtering |
| `PosConfig._lr_pickup_action()` | method | Builds the `/lr/pickup/<id>/<token>` URL action |
| `PosConfig.write(vals)` | override | Blocks admin-field writes from non-managers |
| `ResConfigSettings._compute_lr_checks` | compute | Reads the four checklist parameters in one query |
| `ResConfigSettings._lr_write_check` | method | Manager-gated persistence of one checklist flag |
| `ResConfigSettings._compute_lr_can_manage` | compute | Feeds `readonly="not lr_can_manage"` |
| `ResConfigSettings._compute_lr_cash_printer_summary` | compute | Read-only snapshot of the first receipt printer |
| `ResConfigSettings.lr_build_config_payload()` | method | Produces the `la_recaida_pos_config.v1` document |
| `ResConfigSettings.action_lr_export()` | button | Manager-only JSON download (§4.2) |
| `ResConfigSettings.action_lr_import()` | button | Manager-only import dialog (§4.3) |

Related pages: [backup & restore](la_recaida_pos_config_backup_restore.md) ·
[menu schedule](la_recaida_pos_config_menu_schedule.md) ·
[modifier limits](la_recaida_pos_config_modifier_limits.md) ·
[addon overview](../la_recaida_pos_config_addon.md)
