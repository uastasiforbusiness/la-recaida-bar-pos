# web_responsive_addon

`web_responsive` is the community (OCA) **responsive web client** addon shipped in
`extra-addons/web_responsive`. It replaces the Odoo Community web client's plain
"apps" dropdown with a mobile-friendly, searchable **Applications Menu** (a.k.a.
"grid apps menu"), adds touch/phone ergonomics to the standard views, and exposes a
small set of per-user preferences (`res.users`) that control how the menu is
searched and themed.

The addon is part of the *web UI foundation* layer of this platform: everything it
does happens in the HTTP session / browser asset layer of Odoo, so it applies to the
whole back office (including the POS back end) without touching business models.

| Property | Value |
| --- | --- |
| Technical name | `web_responsive` |
| Version | `20.0.1.0.1` (`extra-addons/web_responsive/__manifest__.py`) |
| Upstream | OCA `web` repository, `Production/Stable` |
| License | LGPL-3 |
| Depends on | `web`, `web_tour`, `mail` |
| Excluded from | `web_enterprise` (Community-only layout) |
| Python package | `extra-addons/web_responsive/pyproject.toml` (build backend `whool`) |

Because `extra-addons` is bind-mounted into the Odoo container
(`./extra-addons:/mnt/extra-addons` in [`docker-compose.yml`](../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md)),
installing/upgrading this addon requires an `-u web_responsive` run in the `odoo`
(or `odoo-dev`) service; the frontend is then served from the merged asset bundles.

---

## Architecture overview

The addon is split into two cooperating halves:

1. **A tiny Python backend** that only *stores and publishes preferences*: two
   `res.users` selection fields plus a boolean, exposed to the browser through
   `ir.http.session_info()`.
2. **A large, purely client-side ESM layer** that patches Odoo's `WebClient`,
   `NavBar`, `BurgerMenu`, `ControlPanel`, `FileViewer`, `CommandPalette`,
   `AttachmentList` and `FormRenderer` prototypes and registers new apps-menu
   components.

```mermaid
flowchart TB
    subgraph Backend["Python backend (models/)"]
        RU["res.users<br/>apps_menu_search_type<br/>apps_menu_theme<br/>is_redirect_home"]
        IH["ir.http.session_info()<br/>injects apps_menu{search_type,theme}"]
        VW["views/res_users_views.xml<br/>preferences form + action"]
        RU --> IH
        RU --> VW
    end

    subgraph Session["Browser session (@web/session)"]
        S["session.apps_menu<br/>session theme / search type"]
    end

    subgraph Frontend["static/src (ESM assets)"]
        WC["WebClient patch<br/>redirect-to-home"]
        NB["NavBar / BurgerMenu patch"]
        AM["AppsMenu + AppMenuItem"]
        SB["AppsMenuSearchBar<br/>canonical | fuse | command_palette"]
        PREF["AppsMenuPreferences<br/>systray entry"]
        CP["ControlPanel sticky patch"]
        FV["FileViewer / AttachmentList / FormRenderer patches"]
        CPAL["CommandPalette patch"]
        LEG["legacy resize (--vh100)"]
        CB["clickbot selector shim"]
    end

    IH --> S
    S --> SB
    VW --> PREF
    PREF -->|"loadAction + doAction"| RU
    S --> AM
    WC --> AM
    NB --> AM
    AM --> SB
    RU -.->|"searchRead is_redirect_home"| WC
```

### Asset bundle wiring

`__manifest__.py` is where the whole client layer is declared. Understanding the
bundle map is the fastest way to understand the addon:

| Bundle | Content | Purpose |
| --- | --- | --- |
| `web._assets_primary_variables` | `legacy/scss/form_variable.scss`, `legacy/scss/primary_variable.scss` | SCSS variables that must exist before Odoo's own primary variables |
| `web.assets_backend` | `lib/fuse/fuse.basic.min.js`, all `legacy/scss/*.scss`, `legacy/js/web_responsive.esm.js`, `legacy/xml/form_buttons.xml`, `legacy/xml/custom_favorite_item.xml`, and the component folders (`apps_menu*`, `menu_*_searchbar`, `hotkey`, `file_viewer`, `chatter`, `control_panel`, `command_palette`, `views/form`) | Main back-office UI |
| `web.assets_backend` (removal) | `("remove", "web_responsive/static/src/**/*.dark.scss")` | Keeps dark-mode stylesheets out of the light bundle |
| `web.assets_web_dark` | `web_responsive/static/src/**/*.dark.scss` | Dark-mode counterparts, loaded only when dark mode is active — the counterpart bundle is described in [web_dark_mode_addon](web_dark_mode_addon.md) |
| `web.assets_clickbot` | `static/src/clickbot/clickbot.esm.js` | Loaded only for the tour `clickEverywhere` feature |
| `web.assets_unit_tests` | `static/tests/**/*.test.js` | Hoot/QUnit tests |

The `("remove", ...)` line is the addon's only coupling with the dark-mode
experience: light and dark styling are split across two bundles so the same SCSS
source cannot leak into the wrong theme.

---

## Sub-modules

The module divides cleanly into four documented sub-modules.

| Sub-module | Responsibility |
| --- | --- |
| [backend_preferences](web_responsive_addon/web_responsive_addon_backend_preferences.md) | Manifest, package metadata, `res.users` preference fields and the `ir.http.session_info()` extension that publishes them to the browser. |
| [apps_menu](web_responsive_addon/web_responsive_addon_apps_menu.md) | The grid Applications Menu component itself: `WebClient`/`NavBar`/`BurgerMenu` patches, open/close state and keyboard navigation, the systray preferences entry, and the menu-tree helper functions. |
| [menu_search](web_responsive_addon/web_responsive_addon_menu_search.md) | The pluggable search bar: the dispatcher component, the three strategies (canonical fuzzy lookup, bundled Fuse.js index, Odoo command palette) and the bundled `fuse.basic` library. |
| [ui_patches](web_responsive_addon/web_responsive_addon_ui_patches.md) | Every other client patch: sticky mobile control panel, FileViewer/Chatter sizing, attachment double-open guard, disabled form file preview, command-palette sizing, iOS viewport variable and the clickbot selector shim. |

```mermaid
flowchart LR
    BE["backend_preferences<br/>res.users · ir.http"] -->|"session.apps_menu"| MS["menu_search"]
    BE -->|"session.apps_menu.theme"| AM["apps_menu"]
    AM -->|"renders"| MS
    BE -->|"preferences action"| AM
    AM -->|"WebClient / NavBar patches"| UP["ui_patches"]
    MS -->|"command service"| UP
```

---

## How the pieces fit at runtime

### 1. Login → session payload

`ir.http.session_info()` returns the standard session dictionary plus:

```python
"apps_menu": {"search_type": user.apps_menu_search_type,
              "theme": user.apps_menu_theme}
```

The web client stores this in `@web/session`, so **frontend components never call
the ORM to know which search strategy to use** — they read
`session.apps_menu.search_type`. Changing a user's preference therefore requires a
page reload / `reload_context` (which is exactly what
`AppsMenuPreferences._onClick` triggers as `onClose`).

### 2. Apps menu rendering

`apps_menu.esm.js` patches `WebClient.prototype` and `NavBar.prototype`, then
registers `AppsMenu`, `AppMenuItem` and `AppsMenuSearchBar` into
`NavBar.components`, and extends the Odoo templates
(`static/src/components/apps_menu/apps_menu.xml` inherits `web.NavBar.AppsMenu`,
`web.NavBar.AppsMenu.Sidebar`, `web.SectionMenu`, `web.BurgerMenu`). The Odoo 18+
left sidebar is neutralised with `t-if="false"` so the classic home-menu button
(`data-hotkey="h"`) and the user dropdown keep their original placement.

### 3. Search strategy

`AppsMenuSearchBar` is a thin dispatcher: it reads `session.apps_menu.search_type`
and renders one of

* `canonical` → `AppsMenuCanonicalSearchBar` (`fuzzyLookup` over flattened apps + sub-menus)
* `fuse` → `AppsMenuFuseSearchBar` (same data indexed by the bundled Fuse.js v7)
* `command_palette` → `AppsMenuOdooSearchBar` (delegates to `command.openMainPalette`)

### 4. Redirect-to-home

```mermaid
sequenceDiagram
    participant U as User
    participant WC as WebClient (patched)
    participant ORM as res.users
    participant AM as AppsMenu

    U->>WC: open the web client
    WC->>ORM: searchRead is_redirect_home
    ORM-->>WC: [is_redirect_home]
    WC->>WC: user.updateContext({is_redirect_to_home})
    alt is_redirect_home is true
        WC->>AM: bus APPS_MENU:STATE_CHANGED = true
        AM->>AM: open menu instead of loading default app
    else
        WC->>WC: super._loadDefaultApp()
    end
```

`is_redirect_home` is computed (`@api.depends("action_id")`): as soon as a user has
a default action, the flag is forced back to `False`, so the "landing on the home
menu" behaviour only survives for users without a default action — the change is
also enforced in the backend form
(`view_users_form_web_responsive`: `invisible="action_id"`).

---

## Relationship with the rest of the platform

* **Sibling addons in the same module** — [web_dark_mode_addon](web_dark_mode_addon.md)
  owns the dark theme toggle and the `web.assets_web_dark` bundle that
  `web_responsive` feeds with its `*.dark.scss` files;
  [la_recaida_branding_addon](la_recaida_branding_addon.md) applies La Recaída
  branding to the POS front end, which runs in a different asset bundle and is
  therefore unaffected by these back-office patches.
* **Odoo core contracts** — the addon depends on `web`, `web_tour` and `mail` and
  monkey-patches their public components (`WebClient`, `NavBar`, `BurgerMenu`,
  `ControlPanel`, `FileViewer`, `CommandPalette`, `AttachmentList`, `FormRenderer`).
  Upgrading Odoo can therefore break this addon first; the
  `excludes: ["web_enterprise"]` key signals it targets the Community web client
  layout only.
* **Deployment** — the addon is discovered through the `extra-addons` mount declared
  in [`docker-compose.yml`](../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md);
  the development instance (`odoo-dev`, `--dev=all`) is the convenient place to
  iterate on the SCSS/XML templates, while production uses the `odoo` service behind
  the nginx TLS proxy described in
  [runtime_deployment_configuration](../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md).

---

## Extension points

| Goal | Where to change |
| --- | --- |
| Add a new menu search algorithm | Add a component under `static/src/components/menu_*_searchbar/`, register it in `AppsMenuSearchBar.components` (`menu_searchbar/searchbar.esm.js`) and add the branch in `menu_searchbar/searchbar.xml`; add the option to the `apps_menu_search_type` selection in `models/res_users.py`. |
| Change menu theme palette | Add a value to `apps_menu_theme` in `models/res_users.py` and matching `[data-theme="…"]` SCSS rules; the theme is applied as `data-theme` on `.o_grid_apps_menu`. |
| Add a per-user apps-menu preference | New field on `res.users`, add it to `session_info()` in `models/ir_http.py` and to `views/res_users_views.xml` (`res_users_view_form_apps_menu_preferences`). |
| Support a new Odoo core component | Create a `patch(SomeComponent.prototype, {...})` module under `static/src/components/…` and add its folder to the `web.assets_backend` list in `__manifest__.py`. |
