# Menu Schedule (`lr.pos.menu`) — Time-Windowed Menus for the POS

`la_recaida_pos_config_menu_schedule` is the sub-module of the
[La Recaida POS Config addon](../la_recaida_pos_config_addon.md) that introduces
**time-windowed menus** into the Point of Sale: a menu (`lr.pos.menu`) is a named
bundle of POS categories that is valid only during a given date range, weekday
set and hour range. When a POS terminal has the *filter the catalog by current
menu* flag enabled, the POS shows only the categories (and therefore the
products) of the menus that are **valid right now** — e.g. "Comida" 11:00–17:00
and "Cena" 18:00–02:00.

The module is deliberately **fail-open**: if no menu is valid at the current
instant, the full catalog stays available so the sale is never blocked.

---

## 1. Purpose and scope

| Concern | Owner |
| --- | --- |
| Menu validity data model, constraints, computation in memory | `extra-addons/la_recaida_pos_config/models/lr_pos_menu.py` → `LrPosMenu` |
| Exposing `lr.pos.menu` to the POS data loader | `models/pos_session.py` → `PosSession._load_pos_data_models` |
| Exposing `lr.pos.menu` as a POS client model (`pos.models`) | `static/src/js/menu_model.js` → `LrPosMenu` |
| Client-side validity evaluation + catalog filtering + UI banner | `static/src/js/menu_filter.js` → `lrMenuIsCurrent`, `PosStore`/`CategorySelector`/`LrSalonMenu` patches |
| Banner markup | `static/src/xml/menu_filter.xml` |
| List/form/search views and menu entries | `views/lr_pos_menu_views.xml` |
| On/off switch per terminal | `pos.config.lr_menu_filter` (see [control center](la_recaida_pos_config_control_center.md)) |
| Access rights | `security/ir.access.csv` |

Bounded contexts it touches:

* [la_recaida_pos_config_addon](../la_recaida_pos_config_addon.md) — parent addon; loads the assets and holds the `lr_menu_filter` flag.
* [la_recaida_branding_addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md) — supplies `LrSalonMenu`, whose `categories()` / `products()` are patched here.
* [Kitchen fulfillment and peripheral printing](../../Kitchen_fulfillment_and_peripheral_printing.md) — KDS station routing keys off `pos.category`, i.e. the same categories the menu groups.
* [pos_audit_integration](../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon/pos_audit_integration.md) — `pos.config` reads audited for administrative fields.

---

## 2. Architecture

```mermaid
flowchart TB
    subgraph Backend["Backend (Odoo, Python)"]
        MenuModel["LrPosMenu<br/>model lr.pos.menu<br/>pos.load.mixin"]
        Session["PosSession<br/>_load_pos_data_models"]
        Session -.registers.-> MenuModel
        MenuModel --> Derived["is_current<br/>_compute_is_current / _search_is_current"]
        MenuModel --> Constraints["_check_hours<br/>_check_dates<br/>_check_weekdays"]
        MenuModel --> Loader["_load_pos_data_domain<br/>_load_pos_data_fields"]
        CFG["pos.config.lr_menu_filter"] --> Loader
    end

    subgraph Frontend["POS Frontend (OWL / JS)"]
        ModelReg["LrPosMenu (menu_model.js)<br/>registry: pos_available_models"]
        Eval["lrMenuIsCurrent(menu, now)"]
        Store["PosStore patch<br/>_lrActiveMenus / _lrAllowedCategoryIds<br/>filterExcludedProducts"]
        CatSel["CategorySelector patch<br/>getCategoriesAndSub / lrActiveMenuNames"]
        Salon["LrSalonMenu patch<br/>categories / products"]
        Banner["menu_filter.xml<br/>Menú vigente: ..."]
    end

    Loader -->|"pos.load.mixin payload"| ModelReg
    ModelReg --> Eval
    Eval --> Store
    Store --> CatSel
    Store --> Salon
    CatSel --> Banner
    Salon --> Banner
    CFG --> Store
```

### File map

| File | Role |
| --- | --- |
| `models/lr_pos_menu.py` | The `lr.pos.menu` model: fields, constraints, `is_current`, POS data loader hooks. |
| `models/pos_session.py` | Appends `"lr.pos.menu"` to `_load_pos_data_models(config)` so the record set is shipped with the POS session data. |
| `static/src/js/menu_model.js` | Registers the client-side model so `this.models["lr.pos.menu"]` exists in `pos.models`. Without it Odoo downloads the records but never exposes them. |
| `static/src/js/menu_filter.js` | Pure function `lrMenuIsCurrent()` plus patches to `PosStore`, `CategorySelector` and `LrSalonMenu`. |
| `static/src/xml/menu_filter.xml` | Extends `point_of_sale.CategorySelector` and `la_recaida_branding.LrSalonMenu` to display the active menu names. |
| `views/lr_pos_menu_views.xml` | List/form/search views, `Menús del POS` action and menu entry (group-restricted). |
| `__manifest__.py` | Declares `menu_model.js`, `menu_filter.js` and `menu_filter.xml` in the `point_of_sale._assets_pos` bundle. |

---

## 3. Data model — `lr.pos.menu`

`LrPosMenu` inherits `pos.load.mixin`, so it participates in the POS data-loading
protocol without a custom RPC.

### 3.1 Fields

| Field | Type | Notes |
| --- | --- | --- |
| `name` | Char, required, translated | e.g. *Comida*, *Cena*, *Happy hour*. |
| `sequence` | Integer, default 10 | `_order = "sequence, name"`; drag handle in list view. |
| `active` | Boolean, default True | Archived menus are never valid. |
| `config_id` | Many2one `pos.config`, required, `ondelete="cascade"`, indexed | A menu belongs to exactly one terminal (POS). |
| `company_id` | Many2one, related `config_id.company_id`, stored, indexed | Supports multi-company record rules. |
| `category_ids` | Many2many `pos.category` | The POS categories that compose the menu. |
| `date_from` / `date_to` | Date | Optional validity window (inclusive). |
| `hour_from` / `hour_to` | Float `0.0`–`24.0` | Local POS time; `hour_from` defaults to `0.0`, `hour_to` to `24.0`. |
| `monday` … `sunday` | Boolean, all default True | Weekday mask. |
| `is_current` | Boolean, computed + searchable | "Vigente ahora", evaluated with the *user's* timezone when the view opens. |
| `note` | Text | Free-form internal note. |

### 3.2 Validity algorithm (`_lr_is_current`)

The single source of truth on the backend:

```mermaid
flowchart TD
    A["_lr_is_current(moment=None)"] --> B{"active?"}
    B -- no --> F["False"]
    B -- yes --> C{"weekday flag set?"}
    C -- no --> F
    C -- yes --> D{"date_from / date_to<br/>in range?"}
    D -- no --> F
    D -- yes --> E["minutes = hour*60 + minute<br/>start = hour_from*60, end = hour_to*60"]
    E --> G{"start == end?"}
    G -- yes --> T["True (full day)"]
    G -- no --> H{"start < end?"}
    H -- yes --> I{"start <= minutes < end"}
    H -- no --> J{"minutes >= start OR minutes < end<br/>(crosses midnight)"}
    I --> R["Boolean result"]
    J --> R
    T --> R
```

Implementation notes:

* `moment=None` resolves to `fields.Datetime.context_timestamp(self, fields.Datetime.now())`, i.e. the **current user's timezone** — menus are configured in local POS time, not UTC.
* `start == end` is treated as "all day" rather than "zero-length", which makes the default `0.0 → 24.0` and an explicit `5.0 → 5.0` both mean "always".
* `start > end` implements the **midnight-crossing dinner shift** (e.g. 18:00 → 02:00): the interval is `[start, 24h) ∪ [0, end)`.
* Hour comparisons are done on rounded minute integers, exactly mirroring the JS implementation (§5.1).

### 3.3 Searched computed field

`is_current` is not stored. `_search_is_current` only accepts `=` and `!=`
(otherwise it returns `NotImplemented`, so Odoo raises the standard error). It
evaluates in memory:

```python
ids = self.search([]).filtered(lambda m: m._lr_is_current() == expected).ids
return [("id", "in", ids)]
```

This makes the *"Vigentes ahora"* filter in `view_lr_pos_menu_search` work, and
also drives `decoration-success="is_current"` in the list view. Because the
computation runs on the whole record set, the domain is not SQL-pushable; the
set is small (one menu per shift per terminal), which keeps the cost negligible.

### 3.4 Constraints

| Constraint | Rule | Error (translated) |
| --- | --- | --- |
| `_check_hours` | `0.0 <= hour_from, hour_to <= 24.0` | *"La hora inicial/final debe estar entre 0 y 24."* |
| `_check_dates` | `date_to` must not precede `date_from` | *"La fecha final no puede ser anterior a la inicial."* |
| `_check_weekdays` | At least one weekday flag set | *"Selecciona al menos un día de la semana."* |

### 3.5 POS data-loading hooks

```python
@api.model
def _load_pos_data_domain(self, data):
    config = data.get("pos.config")
    if not config:
        return [("id", "=", 0)]
    return [("config_id", "=", config.id), ("active", "=", True)]

@api.model
def _load_pos_data_fields(self, config):
    return [ "id", "name", "sequence", "config_id", "category_ids",
             "date_from", "date_to", "hour_from", "hour_to",
             "monday" ... "sunday" ]
```

* Only **active** menus of the **current terminal** are shipped.
* `is_current` is intentionally **not** shipped: validity is re-evaluated in the
  browser at every catalog render, so a menu that becomes current while the
  session is open takes effect without a reload.
* `PosSession._load_pos_data_models` in `models/pos_session.py` is what makes the
  loader fetch this model at all:
  `return [*super()._load_pos_data_models(config), "lr.pos.menu"]`.

---

## 4. Configuration

The feature is gated by a per-terminal boolean:

```python
# models/pos_config.py (PosConfig)
lr_menu_filter = fields.Boolean(
    string="Filtrar la carta por menú vigente",
    default=False,
    help="Muestra solo las categorías de los menús vigentes. Si no hay "
         "ningún menú vigente, la carta completa sigue disponible.",
)
```

It is surfaced in `res.config.settings` as a `related` field
(`res_config_settings.py`) — see
[control center](la_recaida_pos_config_control_center.md) for the full settings
UI and the manager-only write guard on `pos.config`.

Back-office UX (`views/lr_pos_menu_views.xml`):

* **List**: `sequence` handle, name, POS, category tags, `float_time` hours, dates, `is_current` and `active` toggles; rows are green when current and muted when not.
* **Form**: grouped *Vigencia* (dates + hours), *Días de la semana*, plus an *Archivado* ribbon.
* **Search**: *Vigentes ahora* (`('is_current','=',True)`), *Archivados*, and group-by POS.
* **Action** `Menús del POS` opens pre-filtered with `search_default_current=1`.
* **Menu entry** is visible to `la_recaida_pos_config.group_lr_config_viewer` and `base.group_system`.

---

## 5. Frontend behaviour

### 5.1 `lrMenuIsCurrent(menu, now = new Date())`

A dependency-free mirror of `_lr_is_current`, using the **browser clock**
(the POS device's local time):

1. Reject if `menu` is falsy or `menu.active === false`.
2. Weekday lookup over `["sunday", "monday", …, "saturday"]` indexed by `now.getDay()`.
3. Date window comparing `YYYY-MM-DD` strings built with zero padding against the raw `date_from` / `date_to` values (Odoo ships dates as `YYYY-MM-DD`, so lexicographic comparison is safe).
4. Minute comparison with the same three cases as Python: `start === end` → always true; `start < end` → `[start, end)`; `start > end` → midnight-crossing `minutes >= start || minutes < end`.

> **Parity requirement:** any change to the validity rules must be applied to
> *both* `LrPosMenu._lr_is_current` (Python) and `lrMenuIsCurrent` (JS), or the
> back-office *"Vigente ahora"* flag will disagree with what the cashier sees.

### 5.2 Model registration (`menu_model.js`)

```js
export class LrPosMenu extends Base { static pythonModel = "lr.pos.menu"; }
registry.category("pos_available_models").add(LrPosMenu.pythonModel, LrPosMenu);
```

Registering the class is mandatory: without it the loader downloads the records
but `pos.models["lr.pos.menu"]` does not exist and every filter becomes a no-op.

### 5.3 `PosStore` patch

| Method | Behaviour |
| --- | --- |
| `_lrActiveMenus()` | Filters `this.models["lr.pos.menu"].getAll()` through `lrMenuIsCurrent` with the current clock. |
| `_lrAllowedCategoryIds()` | Returns `null` (meaning **no filtering**) when `config.lr_menu_filter` is off *or* when no menu is current. Otherwise builds a `Set` of allowed `pos.category` ids, expanding each configured category with `category.getAllChildren()` so sub-categories are inherited. |
| `filterExcludedProducts(products)` | Calls `super`, then, if a set was returned, keeps only products whose `pos_categ_ids` intersect the set. |

The `null` sentinel is the fail-open contract: `null` → *"show everything"*,
a `Set` (even an empty one) → *"show only these"*. Because
`_lrAllowedCategoryIds` returns `null` when `active.length === 0`, an
empty result can never blank the catalog.

Category references may arrive either as raw ids or as `{id, ...}` objects
depending on the client-model relation shape — both are normalised.

### 5.4 `CategorySelector` patch

* `getCategoriesAndSub()` — filters the horizontal category strip with the same allowed set.
* `lrActiveMenuNames()` — joins the names of the current menus with `" · "`, used by the banner.

### 5.5 `LrSalonMenu` patch (branding sidebar)

* `categories()` — filtered the same way.
* `products()` — filtered on `product.pos_categ_ids`, handling both numeric ids and objects.
* `lrActiveMenuNames()` — same helper, so the banner wording is identical in both UIs.

### 5.6 Banner template

`static/src/xml/menu_filter.xml` extends two templates in *extension* mode:

* `point_of_sale.CategorySelector` — injects an extra `<div class="lr-menu-banner">` inside `//div[contains(@t-attf-class, 'category-list')]`, spanning the full grid (`grid-column: 1 / -1`).
* `la_recaida_branding.LrSalonMenu` — injects a `<span class="lr-menu-banner">` inside the `.lr-salon-menu-head` header.

Both render only when `this.pos.config.lr_menu_filter and this.lrActiveMenuNames()`
is truthy, i.e. **only when filtering is actually in effect** — the operator is
never told "Menú vigente: X" while the full catalog is being shown.

---

## 6. Runtime data flow

```mermaid
sequenceDiagram
    participant Admin as Back-office (encargado)
    participant DB as Odoo / lr.pos.menu
    participant Session as pos.session loader
    participant Store as PosStore (browser)
    participant UI as CategorySelector / LrSalonMenu

    Admin->>DB: create menu (categories, days, hours, dates)
    Note over DB: _check_hours / _check_dates / _check_weekdays
    Admin->>DB: set pos.config.lr_menu_filter = True

    Session->>DB: load_pos_data for model lr.pos.menu
    DB-->>Session: active menus of this config (fields list)
    Session-->>Store: records registered as models["lr.pos.menu"]

    Store->>Store: _lrActiveMenus() -- lrMenuIsCurrent(menu, new Date())
    Store->>Store: _lrAllowedCategoryIds() -- null if flag off or no active menu
    Store->>UI: filterExcludedProducts / getCategoriesAndSub / categories / products
    UI-->>UI: render banner "Menú vigente: <names>"
```

### Clock-driven behaviour

The validity check runs on **each** catalogue query, not once at session start.
Practical consequences:

* A menu whose window ends at 17:00 stops filtering the moment the device clock passes 17:00; the catalog reverts to the next current menu or to the full catalog.
* No cache invalidation, no reload and no server round-trip is needed — but a POS device with a wrong clock will filter by the wrong menu.

---

## 7. Security and access rights

From `security/ir.access.csv`:

| Group | Model `lr.pos.menu` |
| --- | --- |
| `point_of_sale.group_pos_user` | read (POS needs it to load the records) |
| `la_recaida_pos_config.group_lr_config_viewer` | read (back-office list) |
| `la_recaida_pos_config.group_lr_config_manager` | CRUD |
| `base.group_system` | CRUD |
| (no group) | CRUD with multi-company domain `[('company_id','in',company_ids)]` |

Related guardrails inherited from the parent addon: `PosConfig.write` rejects
writes to administrative `pos.config` fields (which include `lr_menu_filter`)
unless `env.user.lr_is_pos_manager()`. See
[control center](la_recaida_pos_config_control_center.md).

---

## 8. Design decisions and edge cases

| Decision | Rationale |
| --- | --- |
| **Fail-open filtering** (`null` allowed-set when no menu is current) | A misconfigured or expired menu must never leave the cashier with an empty catalog and a blocked shift. |
| **Validity evaluated in the browser, per render** | Menus change by the minute (lunch → dinner); evaluating at load time would freeze the wrong menu for the whole shift. |
| **Duplicated logic (Python + JS)** | The back-office needs a searchable `is_current` for planning; the POS needs a zero-latency check. Parity is the contract — see §5.1. |
| **Sub-categories inherited via `getAllChildren()`** | Configuring only the parent category of a menu is enough; child categories follow. |
| **`start == end` means all day** | Makes the defaults `0.0 → 24.0` and any accidental equal pair behave predictably instead of yielding an empty window. |
| **Midnight crossing supported** | A bar's dinner menu legitimately runs past midnight (18:00 → 02:00); a naive `from <= t <= to` check would break it. |
| **Menu is scoped to one `pos.config`** | Terminals can run different schedules (bar vs. kitchen counter); `ondelete="cascade"` keeps them in sync with config deletion. |
| **Only active menus shipped to the POS** | Archived menus are planning artefacts; shipping them wastes payload and can never be current anyway. |

---

## 9. Testing checklist

1. Create a menu valid today 18:00–02:00 and open the POS at 01:00 → catalog filtered.
2. Same menu at 12:00 with no other current menu → **full catalog** (fail-open) and no banner.
3. Enable `lr_menu_filter = False` → catalog unfiltered and no banner, even with a current menu.
4. Archive the current menu → list view greys it, POS ignores it.
5. Sub-category of a selected category shows in `CategorySelector` and in the salon menu.
6. Back-office *Vigentes ahora* filter returns exactly the menus the POS banner names.
7. Constraint checks: hours 25, `date_to < date_from`, all weekdays unchecked → `ValidationError`.
8. Device clock five minutes past `hour_to` → filtering stops without a reload.

---

## 10. Related documentation

* [la_recaida_pos_config_addon](../la_recaida_pos_config_addon.md) — parent addon, asset bundle and manifest.
* [la_recaida_pos_config_control_center](la_recaida_pos_config_control_center.md) — `pos.config` / `res.config.settings` where `lr_menu_filter` lives.
* [la_recaida_pos_config_backup_restore](la_recaida_pos_config_backup_restore.md) — `pos.category` entries are part of the v1 export/import payload, so a restored config can reference menu categories.
* [la_recaida_pos_config_modifier_limits](la_recaida_pos_config_modifier_limits.md) — sibling catalog-side restrictions.
* [la_recaida_branding_addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md) — owner of `LrSalonMenu` (patched here) and of the POS shell.
* [la_recaida_kds_addon](../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md) — station routing per `pos.category`, which menus group and filter.
* [pos_audit_integration](../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon/pos_audit_integration.md) — auditing of `pos.config` and POS operations.
