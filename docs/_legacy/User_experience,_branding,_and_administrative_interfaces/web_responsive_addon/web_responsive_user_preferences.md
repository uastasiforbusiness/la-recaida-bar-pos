# Web Responsive — User Preferences

## Introduction

This page documents the **user-preference layer** of the `web_responsive` Odoo addon
(`extra-addons/web_responsive`). It is the part of the addon that is persisted on
`res.users` and shipped to the browser, rather than the part that draws widgets:

* `models/res_users.py` — three per-user fields (`apps_menu_search_type`,
  `apps_menu_theme`, `is_redirect_home`) that drive the apps menu and the login landing
  behaviour.
* `models/ir_http.py` — the `session_info()` override that publishes the two apps-menu
  preferences to the web client as `session.apps_menu`.
* `views/res_users_views.xml` (shipped by the manifest `data` key) — the dedicated
  "Apps Menu Preferences" form view, its window action, and the injection of the
  `is_redirect_home` checkbox into the standard user form.
* `__manifest__.py` / `__init__.py` / `models/__init__.py` / `pyproject.toml` — addon
  bootstrap that registers the models, the XML data and the asset bundles.
* `static/src/components/apps_menu/apps_menu_preferences.esm.js` — the client-side
  launcher that opens the preferences dialog and reloads the web client context on close.

The rendering side (grid apps menu, search bars, command palette, hotkeys, file viewer)
is documented in [web_responsive_apps_menu.md](web_responsive_apps_menu.md) and
[web_responsive_menu_search.md](web_responsive_menu_search.md); the addon-level overview
lives in [../web_responsive_addon.md](../web_responsive_addon.md).

---

## Component Inventory

| Component | File | Kind | Responsibility |
| --- | --- | --- | --- |
| `ResUsers` | `extra-addons/web_responsive/models/res_users.py` | `res.users` extension | Owns the persisted preference fields and the `is_redirect_home` compute |
| `IrHttp` | `extra-addons/web_responsive/models/ir_http.py` | `ir.http` abstract extension | Serialises the preferences into `session_info()` |
| Views / action | `extra-addons/web_responsive/views/res_users_views.xml` | XML data | Preferences dialog + user-form integration |
| `AppsMenuPreferences` | `static/src/components/apps_menu/apps_menu_preferences.esm.js` | OWL component | Opens the preferences action for the current user |
| Manifest | `extra-addons/web_responsive/__manifest__.py` | Python dict | Module metadata, dependencies, XML data, asset bundles |
| `__init__.py` files | `extra-addons/web_responsive/__init__.py`, `models/__init__.py` | Python | Import the `models` package in dependency order (`res_users`, then `ir_http`) |
| Build metadata | `extra-addons/web_responsive/pyproject.toml` | TOML | `whool` build backend used by OCA packaging |

Note that the module tree lists the Python/manifest entry points of this slice, while the
view file and the preferences component are consumed as part of the addon's asset bundles
(see `assets` in `__manifest__.py`).

---

## Architecture

```mermaid
flowchart TB
    subgraph Backend["Odoo backend (Python)"]
        RU["models/res_users.py<br/>ResUsers"]
        IH["models/ir_http.py<br/>IrHttp.session_info()"]
        XML["views/res_users_views.xml<br/>preferences form + action"]
    end

    subgraph DB["Persistence"]
        T["res_users column values<br/>apps_menu_search_type<br/>apps_menu_theme<br/>is_redirect_home"]
    end

    subgraph Frontend["Web client (OWL, web.assets_backend)"]
        SESS["session.apps_menu = {search_type, theme}"]
        SB["AppsMenuSearchBar<br/>(menu_searchbar)"]
        CS["AppsMenuCanonicalSearchBar"]
        FS["AppsMenuFuseSearchBar"]
        OS["AppsMenuOdooSearchBar"]
        AM["AppsMenu<br/>(data-theme on .o_grid_apps_menu)"]
        PREF["AppsMenuPreferences"]
        ACT["Action service<br/>reload_context"]
    end

    RU --> T
    T --> IH
    IH --> SESS
    SESS --> SB
    SB --> CS
    SB --> FS
    SB --> OS
    SESS --> AM
    PREF -->|loadAction| XML
    XML --> RU
    XML --> ACT
    ACT -->|reload UI + wipes session cache| SESS
```

### Key design point

The preferences are **per-user, server-side and session-cached**. The browser never
writes to `res.users` directly from the apps-menu UI: it opens the standard form view for
`res.users` in a dialog, and the dialog's `onClose` callback triggers Odoo's
`reload_context` action so the patched `session_info()` re-runs and the client picks up the
new values.

---

## Data Model

`ResUsers` extends `res.users` (`extra-addons/web_responsive/models/res_users.py`).

| Field | Type | Default | Required | Notes |
| --- | --- | --- | --- | --- |
| `apps_menu_search_type` | `Selection` | `canonical` | yes | Values: `canonical`, `fuse`, `command_palette`. Selects which search bar widget the apps menu renders. |
| `apps_menu_theme` | `Selection` | `milk` | yes | Values: `milk`, `community`. Emitted as `data-theme` on `.o_grid_apps_menu` and consumed by the CSS variables in `apps_menu.scss`. |
| `is_redirect_home` | `Boolean` (string "Redirect to Home") | — | no | `compute="_compute_redirect_home"`, `store=True`, `readonly=False`: a stored-but-editable computed field. Help text: "Redirect to dashboard after signing in". |

### `_compute_redirect_home`

```mermaid
flowchart LR
    A["@api.depends('action_id')"] --> B["filtered('action_id')"]
    B --> C["is_redirect_home = False"]
```

The compute only ever *forces the flag off*: any user that has a default action
(`action_id` set) cannot keep the "redirect to home" behaviour. Users without an
`action_id` keep whatever value they last wrote (the field is `readonly=False`, so the
compute never clobbers a user choice when `action_id` is empty). The corresponding UI
checkbox is also hidden client-side with `invisible="action_id"`.

> Caveat for maintainers: the front-end condition in the apps menu reads
> `user.context.is_redirect_to_home` (see
> `static/src/components/apps_menu/apps_menu.esm.js`), while the model field is
> `is_redirect_home`. When changing this preference, verify the user-context key that the
> deployment actually exposes before renaming fields.

---

## Backend → Frontend Contract

`IrHttp.session_info()` (`extra-addons/web_responsive/models/ir_http.py`) is the only
transport used for the apps-menu preferences:

```python
def session_info(self):
    session = super().session_info()
    user = self.env.user
    return {
        **session,
        "apps_menu": {
            "search_type": user.apps_menu_search_type,
            "theme": user.apps_menu_theme,
        },
    }
```

Consumers:

| Consumer | Reads | Fallback when key missing |
| --- | --- | --- |
| `AppsMenuSearchBar` (`menu_searchbar/searchbar.esm.js`) | `session.apps_menu.search_type` | `"canonical"` |
| `AppsMenu` (`apps_menu/apps_menu.esm.js`) | `session.apps_menu.theme` | `"milk"` |

Because the JS falls back to the same defaults as the Python `Selection` fields, a
missing `apps_menu` key (e.g. beacon-less or partial session payload) degrades gracefully
instead of raising.

```mermaid
sequenceDiagram
    participant B as Browser
    participant H as IrHttp.session_info()
    participant U as res.users
    B->>H: GET /web (initial page load)
    H->>U: read apps_menu_search_type, apps_menu_theme
    U-->>H: canonical, milk
    H-->>B: session.apps_menu = {search_type, theme}
    B->>B: AppsMenuSearchBar picks widget, AppsMenu sets data-theme
```

### How the search type is dispatched

`static/src/components/menu_searchbar/searchbar.xml` maps the stored value to a widget:

```xml
<AppsMenuCanonicalSearchBar t-if="this.searchType==='canonical'" />
<AppsMenuOdooSearchBar      t-if="this.searchType==='command_palette'" />
<AppsMenuFuseSearchBar      t-if="this.searchType==='fuse'" />
```

* `canonical` — `AppsMenuCanonicalSearchBar`: fuzzy lookup over root apps and submenus
  with keyboard navigation.
* `fuse` — `AppsMenuFuseSearchBar`: subclass of the canonical bar that swaps the matcher
  for `Fuse` (`keys: ["displayName"]`, `threshold: 0.43`, bundled from
  `static/src/lib/fuse/fuse.basic.min.js`).
* `command_palette` — `AppsMenuOdooSearchBar`: delegates to the standard Odoo command
  palette service (`command.openMainPalette`).

### How the theme is applied

`AppsMenu` renders `t-att-data-theme="this.theme"` on the `.o_grid_apps_menu` container
(`apps_menu.xml`). `apps_menu.scss` defines the two CSS variable sets:

* `[data-theme="milk"]` — desaturated gradient based on `$app-menu-background-color`.
* `[data-theme="community"]` — gradient based on the brand primary `$o-brand-primary`.

---

## Preferences Dialog Flow

The dedicated form view and its action are defined in
`extra-addons/web_responsive/views/res_users_views.xml`:

| Record | Purpose |
| --- | --- |
| `web_responsive.res_users_view_form_apps_menu_preferences` | Minimal form exposing `apps_menu_search_type` ("Search Type") and `apps_menu_theme` ("Theme"), plus a static help table describing the three search types. |
| `web_responsive.res_users_view_form_apps_menu_preferences_action` | `ir.actions.act_window` on `res.users`, `view_mode=form`, `target=new`, bound to the view above. |
| `web_responsive.view_users_form_web_responsive` | Inherits `base.view_users_form` and inserts `is_redirect_home` inside `//group[@name='other_preferences']`, `invisible="action_id"`. |

`AppsMenuPreferences` (`apps_menu_preferences.esm.js`) is the launcher:

```python
# pseudo-code of the OWL handler
action = await this.action.loadAction(
    "web_responsive.res_users_view_form_apps_menu_preferences_action"
)
this.action.doAction({...action, res_id: this.user.userId}, {onClose})
```

`res_id` is forced to the **current user id**, so a non-admin can edit their own
preferences without needing `res.users` write access on other records.

```mermaid
sequenceDiagram
    participant U as User
    participant P as AppsMenuPreferences
    participant S as Action service
    participant V as res.users form dialog
    participant R as reload_context

    U->>P: click preferences entry
    P->>S: loadAction(res_users_view_form_apps_menu_preferences_action)
    S-->>P: action descriptor
    P->>S: doAction({...action, res_id: user.userId}, onClose)
    S->>V: open dialog (target=new)
    U->>V: change search type / theme, save
    U->>V: close
    V-->>P: onClose callback
    P->>R: doAction("reload_context")
    R-->>U: web client reloads session.apps_menu
```

**Why `reload_context` matters:** `session_info()` values are cached in the client
`session` object, which not only refreshes the settings but also discards and re-fetches
other cached context of the web client. Without this step, the change would only be
visible after a manual browser refresh.

---

## Addon Bootstrap and Assets

`__manifest__.py` (`extra-addons/web_responsive/__manifest__.py`) drives everything that
this slice depends on:

| Key | Value / effect |
| --- | --- |
| `version` | `20.0.1.0.1` |
| `depends` | `["web", "web_tour", "mail"]` — `mail` is required for the chatter/systray patches that share the bundle |
| `excludes` | `["web_enterprise"]` — this addon replaces the enterprise navbar, so it must not coexist with it |
| `data` | `["views/res_users_views.xml"]` — the only XML data file, i.e. the preferences dialog |
| `assets.web.assets_backend` | Loads the whole component tree (`components/apps_menu/*`, `components/menu_*_searchbar/*`, `components/command_palette/*`, …) and **removes** `web_responsive/static/src/**/*.dark.scss` from the light bundle |
| `assets.web.assets_web_dark` | Adds `web_responsive/static/src/**/*.dark.scss` in the dark bundle |
| `assets.web.assets_unit_tests` | `web_responsive/static/tests/**/*.test.js` |
| `assets.web.assets_clickbot` | `static/src/clickbot/clickbot.esm.js` |
| `assets.web._assets_primary_variables` | SCSS variables used by the responsive layout and the apps menu themes |

`__init__.py` → `from . import models`; `models/__init__.py` imports `res_users` first and
`ir_http` second, which is required because `IrHttp.session_info()` reads the fields
declared by `ResUsers`.

Dark-mode styling is delegated to the separate
[web_dark_mode addon](../web_dark_mode_addon.md), which also stores a per-user preference
(`res.users.dark_mode` related to `res.users.settings`) but exposes it through
`user.settings` instead of `session.apps_menu`. Keep the two mechanisms distinct:

```mermaid
flowchart LR
    subgraph WR["web_responsive (this module)"]
        WRU["res.users<br/>apps_menu_search_type / apps_menu_theme"]
        WRS["session.apps_menu"]
    end
    subgraph WDM["web_dark_mode"]
        WDS["res.users.settings<br/>dark_mode / dark_mode_device_dependent"]
        WDC["user.settings"]
    end
    WRU --> WRS --> JS["OWL components"]
    WDS --> WDC --> JS
```

---

## Extension Guide

### Add a new apps-menu search strategy

1. Add the value to `apps_menu_search_type` in `models/res_users.py`.
2. Create `static/src/components/menu_<name>_searchbar/searchbar.esm.js` (and `.xml`).
3. Add the `t-if` branch in `static/src/components/menu_searchbar/searchbar.xml`.
4. Add a row to the help table in `views/res_users_views.xml`.
5. Add the folder glob to `assets.web.assets_backend` in `__manifest__.py`.

### Add a new apps-menu theme

1. Add the value to `apps_menu_theme` in `models/res_users.py`.
2. Add a `.o_grid_apps_menu[data-theme="<name>"]` rule with the CSS variables in
   `static/src/components/apps_menu/apps_menu.scss` (and a `.dark.scss` counterpart if the
   theme needs dark-mode overrides).

### Change the default

Change the `default=` argument on the field **and** the `|| "<fallback>"` in the matching
JS component (`AppsMenuSearchBar.searchType`, `AppsMenu.theme`), otherwise a session
payload without `apps_menu` will silently contradict the Python default.

---

## Testing

* Front-end HOOT tests live in `extra-addons/web_responsive/static/tests/apps_menu.test.js`
  and run in the `web.assets_unit_tests` bundle declared by the manifest. They patch
  `session.apps_menu` with `{search_type: "canonical", theme: "milk"}` in `beforeEach`,
  mount the (patched) `NavBar`, and assert on apps-menu rendering, toggling, active app
  highlighting and the search input.
* Because the addon depends on `mail`, the test file calls `defineMailModels()` before
  mounting the navbar.
* End-to-end/manual checks of the preferences dialog are typically covered by the QA
  Playwright suite in `qa/package.json` (`npm run test:screens`) — see
  [the repository tooling page](../../Engineering,_deployment,_recovery,_and_data_lifecycle/repository_tooling_and_config.md).

---

## Related Pages

* [../web_responsive_addon.md](../web_responsive_addon.md) — addon overview and bundle map
* [web_responsive_apps_menu.md](web_responsive_apps_menu.md) — grid apps menu, navbar patches, resize handling
* [web_responsive_menu_search.md](web_responsive_menu_search.md) — search bar implementations, fuse matcher, command palette patch
* [../web_dark_mode_addon.md](../web_dark_mode_addon.md) — dark-mode user settings and the `web.assets_web_dark` bundle
