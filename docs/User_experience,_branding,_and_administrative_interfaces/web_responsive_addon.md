# Web Responsive Addon (`web_responsive`)

## Purpose

`extra-addons/web_responsive` is the **community OCA "Web Responsive"** addon (version `20.0.1.0.1`, LGPL-3,
`development_status: Production/Stable`). It replaces the standard Odoo 20 web client chrome with a
**mobile/tablet-first, full-screen app launcher** and a collection of responsive patches on top of the
core `web` bundle.

It answers four concrete problems:

| Problem | Solution shipped by the addon |
| --- | --- |
| Odoo's app dropdown is unusable on tablets/phones | A grid-style full-screen **Apps Menu** (`o_grid_apps_menu`) with two themes and three search engines |
| Users cannot find applications/sub-menus quickly | **Menu search bars** (canonical fuzzy, Fuse.js, or delegated to the Odoo command palette) |
| Form/list/control-panel layouts break on narrow screens | **SCSS + template overrides** (icon-only buttons, sticky control panel, sticky list header/footer, iOS viewport fix) |
| Large file previews overflow the form | **File viewer repatching** sizing the viewer to the chatter column, plus duplicate-open protection |

The addon is installed from the repository-wide addons path `./extra-addons:/mnt/extra-addons`
(see [container deployment and bootstrap](../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md)
and `docker-compose.yml`), so every Odoo instance of this project – production `odoo_pos` and the
staging `odoo_pos_staging` dev instance – inherits the same responsive web client.

## Documentation map

| Level | Page |
| --- | --- |
| Domain | [User experience, branding and administrative interfaces](../User_experience,_branding,_and_administrative_interfaces.md) |
| **This addon (overview, architecture, asset bundles)** | `web_responsive_addon.md` |
| Apps menu, shell patches & responsive layout | [web_responsive_addon/web_responsive_apps_menu.md](web_responsive_addon/web_responsive_apps_menu.md) |
| Menu search bars & fuzzy search engines | [web_responsive_addon/web_responsive_menu_search.md](web_responsive_addon/web_responsive_menu_search.md) |
| User preferences, session payload & manifest | [web_responsive_addon/web_responsive_user_preferences.md](web_responsive_addon/web_responsive_user_preferences.md) |
| Sibling addons | [web_dark_mode_addon.md](web_dark_mode_addon.md), [la_recaida_branding_addon.md](la_recaida_branding_addon.md), [la_recaida_pos_admin_addon.md](la_recaida_pos_admin_addon.md) |
| Deployment | [container deployment and bootstrap](../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md) |

## Module facts

| Property | Value |
| --- | --- |
| Technical name | `web_responsive` |
| Version | `20.0.1.0.1` |
| License | LGPL-3 |
| Depends | `web`, `web_tour`, `mail` |
| Excludes | `web_enterprise` (cannot be installed alongside) |
| Python packages | none (`whool` build backend, `models/` only) |
| Data files | `views/res_users_views.xml` |
| Sequence | `1` |
| Entry points | `__init__.py` → `models/__init__.py` → `res_users`, `ir_http` |

## Architecture overview

The addon has **two thin backend files** and a large amount of **OWL/ES module front-end code** whose
technique is almost entirely *monkey-patching* existing Odoo components and templates.

```mermaid
flowchart TB
    subgraph backend["Backend (Python)"]
        RU["ResUsers<br/>apps_menu_search_type<br/>apps_menu_theme<br/>is_redirect_home"]
        IH["IrHttp.session_info()<br/>injects apps_menu config"]
        VW["views/res_users_views.xml<br/>preferences form + action"]
        RU --> IH
        VW --> RU
    end

    subgraph session["Web session (@web/session)"]
        S["session.apps_menu<br/>{search_type, theme}"]
    end

    IH --> S

    subgraph assets["Asset bundles"]
        B1["web._assets_primary_variables<br/>scss variables"]
        B2["web.assets_backend<br/>js + xml + scss"]
        B3["web.assets_web_dark<br/>*.dark.scss"]
        B4["web.assets_clickbot<br/>clickbot.esm.js"]
        B5["web.assets_unit_tests<br/>static/tests/**/*.test.js"]
    end

    backend --> assets
    assets --> chrome

    subgraph chrome["Web client shell (patched)"]
        WC["WebClient<br/>_loadDefaultApp"]
        NB["NavBar<br/>AppsMenu slot"]
        BM["BurgerMenu"]
        AM["AppsMenu component"]
        AMI["AppMenuItem"]
        SB["AppsMenuSearchBar<br/>+ 3 engines"]
        AM --> AMI
        AM --> SB
        NB --> AM
        WC --> AM
    end

    S --> AM
    S --> SB
```

```mermaid
flowchart LR
    subgraph patches["Front-end patch surface"]
        p1["WebClient / NavBar / BurgerMenu<br/>(apps_menu.esm.js)"]
        p2["ControlPanel<br/>(sticky header)"]
        p3["FileViewer + AttachmentList<br/>(sizing & dedupe)"]
        p4["FormRenderer.hasFile() -> false"]
        p5["CommandPalette<br/>(mobile offsets)"]
        p6["document.querySelector / querySelectorAll<br/>(clickbot bundle only)"]
    end

    core["Odoo core @web / @mail modules"] --> patches
    patches --> ui["Responsive web client"]
```

### Split into sub-modules

| Sub-module | Contents | Documented in |
| --- | --- | --- |
| Apps menu, shell integration and responsive layout patches | `apps_menu.esm.js`, `apps_menu_preferences.esm.js`, `apps_menu_item.esm.js`, `apps_menu_tools.esm.js`, plus the control-panel / file-viewer / form-renderer / viewport / clickbot patches and the `legacy/` SCSS+XML assets | [web_responsive_apps_menu.md](web_responsive_addon/web_responsive_apps_menu.md) |
| Menu search bars and fuzzy-search engines | `menu_searchbar`, `menu_canonical_searchbar`, `menu_fuse_searchbar`, `menu_odoo_searchbar`, vendored `lib/fuse/fuse.basic.js`, `command_palette/main.esm.js` | [web_responsive_menu_search.md](web_responsive_addon/web_responsive_menu_search.md) |
| User preferences, session payload and manifest/assets registry | `models/res_users.py`, `models/ir_http.py`, `__manifest__.py`, `__init__.py`, `pyproject.toml`, `views/res_users_views.xml` | [web_responsive_user_preferences.md](web_responsive_addon/web_responsive_user_preferences.md) |

## High-level functionality of each sub-module

### 1. Apps menu, shell integration and responsive layout
([detailed documentation](web_responsive_addon/web_responsive_apps_menu.md))

* **`patch(WebClient.prototype)`** – reads `res.users.is_redirect_home` through `orm.searchRead`, stores it in
  `user.context.is_redirect_to_home` and overrides `_loadDefaultApp()` so that users with the flag skip the
  default first app and land on the **home dashboard** (apps grid) instead.
* **`AppsMenu` (OWL component)** – renders the hamburger/"Home Menu" button (`data-hotkey="h"`) and, when
  `state.open`, a full-screen container with a `search_bar` slot and the grid of `AppMenuItem`s. Handles
  open/close through the `APPS_MENU:STATE_CHANGED` bus event (which toggles `body.o_apps_menu_opened`),
  closes on `ACTION_MANAGER:UI-UPDATED`, and implements keyboard navigation (arrows / Escape / looping focus
  over `.o-app-menu-item`). It also manages the `localStorage.redirect_menuId` bookkeeping for the
  home-redirect flow.
* **`NavBar` / `BurgerMenu` patches** – swap the native dropdown for the responsive sidebar
  (`web.NavBar.AppsMenu.Sidebar` positioned `start-100 position-fixed`) and add a mobile "dock to right"
  toggle button.
* **`AppsMenuPreferences`** – systray entry registered under the `systray` category
  (`AppMenuTheme`, sequence 100) that opens the `res.users` preferences form in a dialog and reloads context on close.
* **`apps_menu_tools.esm.js`** – pure helpers (`collectRootMenuItems`, `collectSubMenuItems`,
  `getWebIconData`, `isRootMenu`) that normalise `webIcon`/`webIconData` to data-URLs and flatten the menu
  tree; shared by the app grid and the search bars.
* **Responsive layout patches** – sticky `ControlPanel` (class `o_mobile_sticky` driven by a
  min/max scroll-delta collector), `FileViewer` sizing to the chatter column via CSS custom properties
  (`--o-FileViewerContainer-width/height/left`) plus a re-entrancy guard on `AttachmentList.onClickAttachment`,
  `FormRenderer.hasFile()` forced to `false`, an iOS-Safari `--vh100` viewport fix, and a `clickbot`
  bundle shim that rewrites selectors only when the call stack comes from Odoo's `clickEverywhere`.
* **`legacy/` assets** – `form_buttons.xml` (icon-only create/save/discard on `xs`), `custom_favorite_item.xml`,
  `web_responsive.scss`, `big_boxes.scss`, `list_sticky_header.scss`, `hotkey.xml` (`shift+1..9` section hotkeys)
  and `chatter.xml` (iconized *Send message* / *Log note* with `m` / `shift+m` hotkeys).

### 2. Menu search bars
([detailed documentation](web_responsive_addon/web_responsive_menu_search.md))

`AppsMenuSearchBar` is a thin dispatcher that reads `session.apps_menu.search_type` and renders exactly one
engine:

```mermaid
flowchart LR
    A["session.apps_menu.search_type"] --> B{"selector"}
    B -->|canonical| C["AppsMenuCanonicalSearchBar<br/>fuzzyLookup + debounce(200ms)"]
    B -->|fuse| D["AppsMenuFuseSearchBar<br/>Fuse.js v7, threshold 0.43"]
    B -->|command_palette| E["AppsMenuOdooSearchBar<br/>command.openMainPalette('/...')"]
```

* **Canonical engine** – builds flat `rootItems` (apps) and `subItems` (menus, labelled
  `Parent / Child`), computes `/odoo/...` URLs, renders highlighted name fragments (`_splitName`), and
  supports full keyboard navigation (Tab/Up/Down with wrap-around, Home/End, Enter to follow,
  Escape to clear then close).
* **Fuse engine** – subclass that reuses the canonical data collection but indexes it with the vendored
  `lib/fuse/fuse.basic.js` (Fuse.js 7.0.0, `BitapSearch`, `keys: ["displayName"]`, `threshold: 0.43`).
* **Odoo search engine** – delegates entirely to the core `command` service (`openMainPalette`).
* **`command_palette/main.esm.js`** – patches `CommandPalette` to add responsive spacing (`small` when
  `ui.size < 2`, `mt-5` otherwise) and exports `unpatchCommandPalette` for cleanup.

### 3. User preferences, session payload and manifest
([detailed documentation](web_responsive_addon/web_responsive_user_preferences.md))

* **`ResUsers`** – three fields: `apps_menu_search_type` (`canonical|fuse|command_palette`, required,
  default `canonical`), `apps_menu_theme` (`milk|community`, required, default `milk`) and
  `is_redirect_home` (stored, computed from `action_id`, `readonly=False` so it stays user-editable and is
  forced back to `False` whenever a default action is configured).
* **`IrHttp.session_info()`** – extends the session payload with
  `apps_menu: {search_type, theme}` so the front-end never needs an extra RPC.
* **`views/res_users_views.xml`** – the `res_users_view_form_apps_menu_preferences` form, the
  `..._apps_menu_preferences_action` window action (target `new`) opened from the systray, and an
  inherited `base.view_users_form` entry exposing `is_redirect_home` in *Other Preferences* (hidden when
  `action_id` is set).
* **`__manifest__.py`** – declares the dependency set, the `excludes` guard against `web_enterprise`, the data
  files and the **asset bundle registry** that wires every JS/XLS/SCSS file into the six bundles listed in the
  architecture diagram.

## Session and boot data flow

```mermaid
sequenceDiagram
    participant U as User (browser)
    participant O as Odoo backend
    participant W as WebClient (patched)
    participant M as AppsMenu

    U->>O: GET /odoo (login)
    O->>O: IrHttp.session_info()
    O-->>U: session { ..., apps_menu: {search_type, theme} }
    U->>W: boot web client
    W->>O: orm.searchRead res.users [is_redirect_home]
    O-->>W: is_redirect_home
    W->>W: user.updateContext({is_redirect_to_home})
    alt is_redirect_home == true
        W->>M: skip _loadDefaultApp, open apps menu
        M->>M: state.open = (menu_id == 0)
    else default action configured
        W->>W: super._loadDefaultApp()
    end
    M->>M: theme = session.apps_menu.theme
    M->>M: render AppsMenuSearchBar(search_type)
```

## Asset bundle map

```mermaid
flowchart TB
    subgraph primary["web._assets_primary_variables"]
        v1["legacy/scss/form_variable.scss"]
        v2["legacy/scss/primary_variable.scss"]
    end
    subgraph backendbundle["web.assets_backend"]
        j1["lib/fuse/fuse.basic.min.js"]
        s1["legacy/scss/web_responsive.scss<br/>big_boxes.scss<br/>list_sticky_header.scss"]
        x1["legacy/xml/form_buttons.xml<br/>custom_favorite_item.xml"]
        l1["legacy/js/web_responsive.esm.js"]
        c1["components/** (apps_menu, searchbars,<br/>control_panel, file_viewer, hotkey,<br/>chatter, command_palette)"]
        f1["views/form/*"]
        rm["remove: static/src/**/*.dark.scss"]
    end
    subgraph dark["web.assets_web_dark"]
        d1["static/src/**/*.dark.scss"]
    end
    subgraph click["web.assets_clickbot"]
        k1["clickbot/clickbot.esm.js"]
    end
    subgraph tests["web.assets_unit_tests"]
        t1["static/tests/**/*.test.js"]
    end
```

The light/dark split (`("*remove*" "*.dark.scss")` in `assets_backend` and the `*.dark.scss` glob in
`assets_web_dark`) is what makes the addon theme-aware: the dark variants of the app menu and grids are only
loaded when the sibling addon documented in [web_dark_mode_addon.md](web_dark_mode_addon.md) activates the
`web.assets_web_dark` bundle.

## Relationship with the rest of this repository

* **Dark mode** – `web_responsive` ships the dark SCSS hooks consumed by
  [web_dark_mode_addon](web_dark_mode_addon.md) (asset bundle `web.assets_web_dark`).
* **La Recaída POS branding** – the POS branding addon
  ([la_recaida_branding_addon](la_recaida_branding_addon.md)) and the POS operations/admin addons replace the
  POS chrome; `web_responsive` only affects the **backend** web client, so the two layers do not conflict.
* **La Recaída branding POS-side login/notification helpers** share the same "patch a core component" style, but
  live in their own module and are documented there.
* **Deployment** – the addon is picked up through the bind mount `./extra-addons:/mnt/extra-addons` declared in
  `docker-compose.yml`; see
  [container deployment and bootstrap](../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md).
* **QA** – the Playwright suite defined in `qa/package.json` (`test:screens`, `test:writes`, ...) drives the same
  web client, so any selector renamed by the `clickbot` shim (`.o-app-menu-list .o_app`,
  `.o_grid_apps_menu__button`) has to be kept in sync with those specs.

## Extension points and configuration

| What | Where | Notes |
| --- | --- | --- |
| Default search engine | `res.users.apps_menu_search_type` or the systray palette button | Values `canonical`, `fuse`, `command_palette` |
| Apps menu background theme | `res.users.apps_menu_theme` | `milk` (light gradient) or `community` (brand-primary gradient); applied as `data-theme` on `.o_grid_apps_menu` |
| Landing on the home dashboard after login | `res.users.is_redirect_home` (visible when no `action_id` is set) | Cleared automatically when a Home Action is configured |
| Menu entries | Standard `ir.ui.menu` records | Root items must satisfy `isRootMenu()` (`actionID` set and `appID === id`) |
| Selector compatibility for automated clicks | `static/src/clickbot/clickbot.esm.js` | Only active inside the `web.assets_clickbot` bundle |

## Known constraints

* `excludes: ["web_enterprise"]` – the addon targets the **community** web client; it will not install with the
  enterprise bundle.
* Several files export their `patch()` handle (`unpatchCommandPalette`, `unpatchControlPanel`, `unpatchFileViewer`,
  `unpatchDisableFilePreview`) which is the supported way to roll back a behaviour in tests or in a downstream
  module.
* `is_redirect_home` is a stored computed field with `readonly=False`: it recomputes (and resets) whenever
  `action_id` changes, which is the intended safety net but also means changing the user's Home Action can flip
  the flag.
* The vendored `lib/fuse/fuse.basic.js` is pinned to Fuse.js 7.0.0 and is shipped both as a global script
  (`fuse.basic.min.js` in `assets_backend`) and as a source reference, so upgrades must keep the two in sync.
