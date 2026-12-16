# web_responsive_addon_backend_preferences

Backend (Python + XML) preference layer of the OCA `web_responsive` addon: it stores the
per-user preferences of the responsive web client (apps-menu search algorithm, apps-menu
theme, redirect-to-home) and publishes them to the browser through `ir.http.session_info()`.

This page covers everything in `extra-addons/web_responsive` that runs **server-side**
(or ships with the module): `__init__.py`, `__manifest__.py`, `models/res_users.py`,
`models/ir_http.py`, `views/res_users_views.xml` and `pyproject.toml`.
The OWL/SCSS side of the addon is documented in the sibling pages
[apps menu](web_responsive_addon_apps_menu.md),
[menu search](web_responsive_addon_menu_search.md) and
[UI patches](web_responsive_addon_ui_patches.md).

---

## 1. Purpose and scope

| Concern | Where it lives | Result |
|---|---|---|
| Persist user preferences | `models/res_users.py` (`ResUsers`) | 3 new fields on `res.users` |
| Expose preferences to the JS client | `models/ir_http.py` (`IrHttp.session_info`) | `session.apps_menu = {search_type, theme}` |
| Settings UI (dialog + user form) | `views/res_users_views.xml` | Form view, window action, inherited `res.users` form |
| Ship code + assets to the browser | `__manifest__.py` | `web.assets_backend`, `web.assets_web_dark`, `web.assets_primary_variables`, `web.assets_clickbot`, `web.assets_unit_tests` |
| Packaging | `pyproject.toml` | OCA `whool` build backend (`build-backend = "whool.buildapi"`) |
| Module loading | `__init__.py`, `models/__init__.py` | `from . import models` → `res_users`, `ir_http` |

The module is **inheritance only**: it defines no new models, no controllers and no
security rules. Every preference is a plain stored field on `res.users`, so access
control is inherited from the standard user form rights.

---

## 2. Module metadata and install constraints

`extra-addons/web_responsive/__manifest__.py`:

| Key | Value | Effect |
|---|---|---|
| `version` | `20.0.1.0.1` | Targets Odoo 20.0 |
| `depends` | `web`, `web_tour`, `mail` | Requires the core web client, tours and mail chatter (the addon patches chatter/file-viewer UI) |
| `excludes` | `web_enterprise` | **Cannot be installed together with Odoo Enterprise** — the responsive layout replaces the enterprise web client |
| `data` | `views/res_users_views.xml` | Loads the preference form, the window action and the `res.users` form inheritance |
| `sequence` | `1` | Loaded early so its SCSS variables win over later addons |
| `license` | `LGPL-3` | Upstream OCA module, `development_status = Production/Stable` |

Asset bundles declared in the manifest determine *when* the JS that consumes the
preferences is loaded:

```mermaid
flowchart LR
    M["__manifest__.py assets"]
    M --> PV["web._assets_primary_variables<br/>form_variable.scss<br/>primary_variable.scss"]
    M --> AB["web.assets_backend<br/>fuse.basic.min.js, scss, xml,<br/>apps_menu*, searchbars, hotkey,<br/>file_viewer, chatter, control_panel,<br/>command_palette, views/form<br/>+ remove **/*.dark.scss"]
    M --> AD["web.assets_web_dark<br/>**/*.dark.scss"]
    M --> AC["web.assets_clickbot<br/>clickbot.esm.js"]
    M --> AU["web.assets_unit_tests<br/>static/tests/**/*.test.js"]
```

---

## 3. Data model — `res.users` extensions

`extra-addons/web_responsive/models/res_users.py` defines `ResUsers(models.Model)` with
`_inherit = "res.users"`:

| Field | Type | Default | Required | Notes |
|---|---|---|---|---|
| `apps_menu_search_type` | `Selection(canonical, fuse, command_palette)` | `canonical` | yes | Which search bar implementation the app menu renders: canonical fuzzy lookup, Fuse.js, or the core Odoo command palette. |
| `apps_menu_theme` | `Selection(milk, community)` | `milk` | yes | Visual density/theme of the apps menu launcher. |
| `is_redirect_home` | `Boolean` (`string="Redirect to Home"`) | — | no | `compute="_compute_redirect_home"`, `store=True`, `readonly=False`; help text *"Redirect to dashboard after signing in"*. |

### `_compute_redirect_home`

```python
@api.depends("action_id")
def _compute_redirect_home(self):
    self.filtered("action_id").is_redirect_home = False
```

* Triggered whenever a user's **home action** (`action_id`, standard `res.users` field) changes.
* Users that already have an `action_id` are forced to `is_redirect_home = False` — the
  redirect-to-dashboard behaviour only makes sense for users with no specific landing action.
* The field is `store=True` **and** `readonly=False`, so it can still be toggled manually
  from the user form (the compute only ever *clears* it, it never sets it to `True`).

```mermaid
flowchart TD
    A["res.users.action_id written"] --> B{"_compute_redirect_home"}
    B -->|"action_id set"| C["is_redirect_home = False"]
    B -->|"no action_id"| D["value untouched<br/>(manual / default)"]
    C --> E["stored in res_users"]
    D --> E
```

---

## 4. Session payload — `ir.http.session_info()`

`extra-addons/web_responsive/models/ir_http.py` patches the abstract model `ir.http`:

```python
def session_info(self):
    session = super().session_info()
    user = self.env.user
    return {**session, "apps_menu": {"search_type": ..., "theme": ...}}
```

The returned dictionary is serialised by Odoo into the `/web/session/get_session_info`
response, which the web client loads into its global `session` object. Adding one nested
key keeps the patch non-intrusive: existing session keys are preserved verbatim by the
`{**session, ...}` spread.

Resulting payload fragment:

```json
{
  "apps_menu": {
    "search_type": "canonical",
    "theme": "milk"
  }
}
```

```mermaid
sequenceDiagram
    participant B as Browser (web client)
    participant H as ir.http.session_info()
    participant U as res.users
    B->>H: GET /web/session/get_session_info
    H->>U: read apps_menu_search_type, apps_menu_theme
    U-->>H: values
    H-->>B: session_info + apps_menu{search_type, theme}
    B->>B: session.apps_menu = {search_type, theme}
```

### How the client consumes it

| Consumer | Reads | Behaviour |
|---|---|---|
| `AppsMenu` (`apps_menu.esm.js`) | `session.apps_menu.theme` | `this.theme = session.apps_menu.theme \|\| "milk"` selects the launcher styling |
| `AppsMenuSearchBar` (`menu_searchbar/searchbar.esm.js`) | `session.apps_menu.search_type` | `this.searchType = session.apps_menu.search_type \|\| "canonical"` chooses which search bar component is rendered |
| `AppsMenu` | `user.context.is_redirect_to_home` | Auto-opens the app menu when the current route has `menu_id === 0`; this context flag is supplied by the core web client session, the addon only persists the stored `is_redirect_home` preference on the user |

The search-bar implementations themselves (canonical / Fuse / Odoo command palette) are
described in [menu search](web_responsive_addon_menu_search.md) and
[apps menu](web_responsive_addon_apps_menu.md).

---

## 5. Settings UI — `views/res_users_views.xml`

The XML data file (declared in `__manifest__.py` `data`, present at
`extra-addons/web_responsive/views/res_users_views.xml`) contains three records:

| XML id | Model | Role |
|---|---|---|
| `res_users_view_form_apps_menu_preferences` | `ir.ui.view` | Standalone simplified form showing only `apps_menu_search_type` and `apps_menu_theme`, plus a static **"Search Type Help"** table describing the three algorithms (`Canonical` = standard algorithm, `Fuse` = new Fuse.js algorithm, `Command Palette` = standard Odoo search tool) |
| `res_users_view_form_apps_menu_preferences_action` | `ir.actions.act_window` | Window action on `res.users`, `view_mode=form`, `target=new` (modal), forced to the simplified form via `view_ids` + `Command.create` |
| `view_users_form_web_responsive` | `ir.ui.view` | Inherits `base.view_users_form`; inserts `is_redirect_home` into `//group[@name='other_preferences']` with `invisible="action_id"` |

```mermaid
flowchart LR
    BTN["AppsMenuPreferences button<br/>(apps_menu.esm.js)"] -->|"loadAction + doAction<br/>res_id = user.userId"| ACT["act_window<br/>web_responsive.res_users_view_form_apps_menu_preferences_action"]
    ACT -->|"target = new (modal)"| VIEW["form<br/>res_users_view_form_apps_menu_preferences"]
    VIEW -->|"Save"| RU["res.users<br/>apps_menu_search_type / apps_menu_theme"]
    VIEW -->|"onClose"| REL["action reload_context"]
    REL --> SI["ir.http.session_info() re-fetched"]
    SI --> JS["session.apps_menu updated"]
    FV["base.view_users_form<br/>group other_preferences"] -->|"inherit"| RH["is_redirect_home field<br/>invisible='action_id'"]
```

Note the `invisible="action_id"` guard: the redirect-to-home checkbox only appears for
users without a dedicated home action — consistent with `_compute_redirect_home`.

The dialog is opened from the frontend by `AppsMenuPreferences._onClick()`:

```js
const action = await this.action.loadAction(
    "web_responsive.res_users_view_form_apps_menu_preferences_action"
);
this.action.doAction({...action, res_id: this.user.userId}, {onClose})
```

`onClose` issues `action.doAction("reload_context")`, which refreshes the user context and
session information — so a changed `search_type` / `theme` takes effect **without a page
reload**.

---

## 6. Component dependency graph

```mermaid
flowchart TD
    subgraph SERVER["Server (this page)"]
        INIT["__init__.py"]
        MINIT["models/__init__.py"]
        RU["models/res_users.py::ResUsers"]
        IH["models/ir_http.py::IrHttp"]
        XML["views/res_users_views.xml"]
        MAN["__manifest__.py"]
    end
    subgraph CLIENT["Client (sibling pages)"]
        AM["apps_menu.esm.js::AppsMenu<br/>apps_menu_preferences.esm.js"]
        SB["menu_searchbar/searchbar.esm.js"]
        MS["menu_canonical / fuse / odoo searchbars"]
        PAT["web_responsive.esm.js + component patches"]
    end
    INIT --> MINIT
    MINIT --> RU
    MINIT --> IH
    MAN --> XML
    MAN --> PAT
    MAN --> AM
    MAN --> SB
    IH -->|"session.apps_menu"| AM
    IH -->|"session.apps_menu"| SB
    SB --> MS
    AM -->|"loadAction"| XML
    XML --> RU
    RU -->|"ir.http session_info reads fields"| IH
    CORE["Odoo core: web, web_tour, mail"] --> RU
    CORE --> IH
    CORE --> PAT
```

---

## 7. Position in the wider system

```mermaid
flowchart LR
    RESP["web_responsive<br/>(this addon)"] --> FOUND["web_ui_foundation_and_pos_brand_experience"]
    DARK["web_dark_mode addon"] --> FOUND
    BRAND["la_recaida_branding addon"] --> FOUND
    FOUND --> RUNTIME["runtime_deployment_configuration"]
    RUNTIME -->|"/mnt/extra-addons mount"| RESP
```

* [web_dark_mode addon](../web_dark_mode_addon.md) applies the *same* design pattern
  (a `res.users` field mirrored from `res.users.settings` + an `ir.http` override that
  injects a preference into the HTTP response) but for dark-mode/colour-scheme instead of
  apps-menu preferences. `web_responsive` keeps its preferences directly on `res.users`
  (no `res.users.settings` indirection, therefore **not device-dependent**).
* [la_recaida_branding addon](../la_recaida_branding_addon.md) layers the POS-specific
  visual shell; it does not touch the apps-menu preference fields.
* Deployment: the whole `extra-addons/` tree (including `web_responsive`) is bind-mounted
  into the container at `/mnt/extra-addons` by
  `docker-compose.yml` (services `odoo` and `odoo-dev`), and is on `addons_path` in
  `config/odoo.conf` (`addons_path = /mnt/extra-addons,/usr/lib/python3/dist-packages/odoo/addons`).
  See [runtime deployment configuration](../../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md).
* Because the manifest declares `excludes: ["web_enterprise"]`, the module installs only on
  the Community `odoo:20.0` image used by this stack — never on an Enterprise image.
* Tooling: `ruff.toml` (repo root) explicitly excludes `extra-addons/web_responsive`
  ("Addons de terceros: se lintean solo los propios y los scripts"), and `ty.toml` ignores
  `import-not-found` because `odoo` is only importable inside the container. Upstream
  packaging/linting for the addon is therefore owned by the OCA toolchain declared in
  `extra-addons/web_responsive/pyproject.toml` (`whool`).

---

## 8. Operational notes and gotchas

1. **Changes to a preference require a session refresh.** The JS reads
   `session.apps_menu` once at boot; the dialog's `onClose` → `reload_context` action is
   what makes the change visible. Any new preference field must be added in *two* places:
   the `ResUsers` field and the `session_info()` dictionary.
2. **No ACL is needed** for the fields: they live on `res.users` and are editable by every
   internal user through the modal action, which reuses the `res.users` form access rules.
   Do not add sensitive data to these fields.
3. **`is_redirect_home` is one-way in the compute.** `_compute_redirect_home` only clears
   the flag for users with an `action_id`; it never sets it to `True`. A user must tick it
   manually (the onchange/store path keeps the manual value because of `readonly=False`).
4. **`excludes: web_enterprise`** is a hard constraint — installing an enterprise module set
   in the same database will block `web_responsive` updates.
5. **Dark-mode SCSS is stripped from the light bundle** via
   `("remove", "web_responsive/static/src/**/*.dark.scss")` in `web.assets_backend`; new
   `.dark.scss` files are picked up automatically by `web.assets_web_dark`.
6. **`fuse.basic.min.js` is vendored** (`static/src/lib/fuse/`) and loaded globally from
   `web.assets_backend`, which is why the Fuse search bar needs no Python-side dependency.
