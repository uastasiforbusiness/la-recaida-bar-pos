# Apps Menu (`web_responsive` – Application Grid Launcher)

## Introduction

The **Apps Menu** sub-module of the [`web_responsive`](../web_responsive_addon.md) addon replaces the standard Odoo web-client
"apps dropdown" with a **full-screen application grid launcher** ("home menu"). Instead of a narrow vertical list of
application names, the user gets an icon grid that fills the viewport, is fully keyboard navigable, and can be themed and
searched.

It is composed of four core front-end components:

| Component | File | Responsibility |
| --- | --- | --- |
| `AppsMenu` | `static/src/components/apps_menu/apps_menu.esm.js` | Renders the toggle button + full-screen panel, owns open/close state, keyboard navigation and the redirect-to-home logic; patches `WebClient`, `NavBar` and `BurgerMenu`. |
| `AppMenuItem` | `static/src/components/apps_menu_item/apps_menu_item.esm.js` | Single application tile (icon, name, active marker), rendered from the `menus` / `menu` service payload. |
| `AppsMenuPreferences` | `static/src/components/apps_menu/apps_menu_preferences.esm.js` | Systray button that opens the per-user preferences form (search type + theme). |
| `collectRootMenuItems` (+ helpers) | `static/src/components/apps_menu_tools.esm.js` | Pure functions that normalise icon data, display names and filter root menus out of the menu tree. |

> **Scope note** — the *search bars* rendered inside the apps menu (canonical / fuse / Odoo / command palette) are
> documented separately in [Menu Search](web_responsive_addon_menu_search.md). The remaining `web_responsive`
> patches (control panel, file viewer, form renderer, clickbot, viewport height) live in
> [UI Patches](web_responsive_addon_ui_patches.md). The backend fields and session payload that drive
> `AppsMenu` are documented in [Backend Preferences](web_responsive_addon_backend_preferences.md).

---

## Position in the module tree

```mermaid
flowchart TD
    WR["web_responsive (addon)"]
    WR --> APP["Apps Menu (this page)"]
    WR --> SRCH["Menu Search"]
    WR --> UI["UI Patches"]
    WR --> PREF["Backend Preferences"]
    WR --> DARK["web_dark_mode"]

    APP --> AM["AppsMenu component"]
    APP --> AMI["AppMenuItem component"]
    APP --> AMP["AppsMenuPreferences (systray)"]
    APP --> TOOLS["apps_menu_tools helpers"]

    AM -->|"renders"| AMI
    AM -->|"calls via menu service"| TOOLS
    AMP -->|"opens action on res.users"| PREF
    SRCH -->|"uses collectRootMenuItems / collectSubMenuItems"| TOOLS
    AM -->|"search_bar slot"| SRCH
```

---

## Architecture

`AppsMenu` is mounted by patching the core `NavBar` component (its `components` map is extended with `AppsMenu`,
`AppMenuItem` and `AppsMenuSearchBar`), and by *extending* the core template `web.NavBar.AppsMenu`, which is the
container Odoo uses for the app-switcher dropdown.

```mermaid
flowchart LR
    subgraph OdooCore["Odoo core web client"]
        WC["WebClient"]
        NB["NavBar"]
        BM["BurgerMenu"]
        MENU["menu service"]
        ACTION["action service"]
        ROUTER["router"]
        BUS["env.bus"]
    end

    subgraph WebResponsive["web_responsive apps menu"]
        PWC["patch: WebClient.setup / _loadDefaultApp"]
        PNB["patch: NavBar.setup / openAppMenu"]
        PBM["patch: BurgerMenu._openAppMenuSidebarMobile"]
        AM["AppsMenu"]
        AMI["AppMenuItem"]
        TOOLS["apps_menu_tools"]
        PREFS["AppsMenuPreferences (systray)"]
    end

    WC --- PWC
    NB --- PNB
    BM --- PBM

    NB -->|"components: AppsMenu, AppMenuItem, AppsMenuSearchBar"| AM
    AM -->|"t-foreach app"| AMI
    AM -->|"useService('menu')"| MENU
    AMI -->|"getWebIconData()"| TOOLS
    AM -->|"router.current.menu_id"| ROUTER
    PWC -->|"useBus APPS_MENU:STATE_CHANGED"| BUS
    PWC -->|"orm.searchRead res.users.is_redirect_home"| WC

    PREFS -->|"loadAction + doAction"| ACTION
```

### Component interaction diagram

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant NB as NavBar (patched)
    participant AM as AppsMenu
    participant BUS as env.bus
    participant WC as WebClient (patched)
    participant MS as menu service
    participant R as router

    U->>NB: click apps toggle / press hotkey
    NB->>NB: openAppMenu()
    NB->>BUS: trigger APP_MENU:OPEN_APP_MENU
    NB->>NB: _closeAppMenuSidebar()
    AM->>BUS: useBus APP_MENU:OPEN_APP_MENU (from core template)
    AM->>AM: setOpenState(true)
    AM->>BUS: trigger APPS_MENU:STATE_CHANGED, true
    BUS->>WC: toggle document.body class o_apps_menu_opened
    AM->>MS: getApps() -- resolved through the navbar template
    MS-->>AM: apps list
    AM->>AM: render one AppMenuItem per app
    U->>AM: click a tile
    AM->>AM: onNavBarDropdownItemSelection(app)
    AM->>BUS: ACTION_MANAGER:UI-UPDATED
    BUS->>AM: listener -> setOpenState(false)
```

---

## `AppsMenu` component

### State and lifecycle

- **Props**: `slots` — a typed object slot declaration (`useProps({slots: t.object().optional()})`). The panel receives
  the `search_bar` slot (from the navbar template) and the default slot (the `AppMenuItem` list).
- **Internal reactive state**: `proxy({open: false})`, optionally re-initialised in `setup()` when the
  *redirect-to-home* feature is active.
- **Theme**: `this.theme = session.apps_menu.theme || "milk"`, taken from the session payload produced by
  [`IrHttp.session_info`](web_responsive_addon_backend_preferences.md). It is written onto the root node as
  `data-theme` and switches the CSS custom property `--app-menu-background`
  (`apps_menu.scss` → `.o_grid_apps_menu[data-theme="milk" | "community"]`).
- **Local storage reset**: `browser.localStorage.setItem("redirect_menuId", "")` runs on every `setup()`, so the
  "last visited menu" marker starts clean for each client boot.
- **Bus subscription**: `useBus(env.bus, "ACTION_MANAGER:UI-UPDATED", ...)` closes the panel whenever the UI is
  refreshed (route change, action executed, `Escape` handled by the search bar).
- **Keyboard navigation**: `this._setupKeyNavigation()` registers `useHotkey` handlers.

### Public API

| Member | Type | Description |
| --- | --- | --- |
| `state.open` | `boolean` | Whether the full-screen apps panel is expanded. |
| `theme` | `string` | `"milk"` or `"community"`; bound to `data-theme`. |
| `setOpenState(open_state)` | method | Sets `state.open` **and** broadcasts `APPS_MENU:STATE_CHANGED` on the bus. |
| `onMenuClick()` | method | Toggle handler bound to the grid button; see the redirect flow below. |
| `_setupKeyNavigation()` | method | Registers arrow keys + `Escape`. |
| `_onWindowKeydown(direction)` | method | Moves DOM focus across `.o-app-menu-item` elements. |

### Keyboard navigation flow

```mermaid
flowchart TD
    K["keydown on window"] --> HK{"registered hotkey?"}
    HK -->|"ArrowRight / ArrowDown"| NEXT["_onWindowKeydown('next')"]
    HK -->|"ArrowLeft / ArrowUp"| PREV["_onWindowKeydown('prev')"]
    HK -->|"Escape"| ESC["trigger ACTION_MANAGER:UI-UPDATED"]
    NEXT --> Q["querySelectorAll('.o-app-menu-item')"]
    PREV --> Q
    Q --> EMPTY{"any items?"}
    EMPTY -->|"no"| STOP["no-op"]
    EMPTY -->|"yes"| IDX["index = items.indexOf(document.activeElement)"]
    IDX --> CALC["next = index +/- 1 (wrap around)"]
    CALC --> FOCUS["items[next].focus()"]
    ESC --> CLOSE["useBus listener -> setOpenState(false)"]
```

All four arrows use `{allowRepeat: true}`, so holding a key keeps moving. Wrapping is circular in both directions.
`Escape` does not close the panel directly; it republishes the core `ACTION_MANAGER:UI-UPDATED` event so the whole
web client (menus, dropdowns, and the apps panel) reacts consistently.

---

## Redirect-to-home behaviour

This feature lets a user **land on the apps grid dashboard at sign-in** instead of the last used action. It is
controlled by `res.users.is_redirect_home` (see [Backend Preferences](web_responsive_addon_backend_preferences.md)),
which is exposed to the browser through `user.context.is_redirect_to_home`.

```mermaid
flowchart TD
    START["WebClient.setup()"] --> SR["orm.searchRead res.users: ['is_redirect_home']"]
    SR --> CTX["user.updateContext({is_redirect_to_home})"]
    CTX --> LOAD{"_loadDefaultApp()"}
    LOAD -->|"context is true"| BUS["trigger APPS_MENU:STATE_CHANGED, true"]
    BUS --> BODY["document.body gets .o_apps_menu_opened"]
    LOAD -->|"context is false"| SUPER["super._loadDefaultApp() (stock Odoo)"]

    BODY --> MENUSETUP["AppsMenu.setup()"]
    MENUSETUP --> MID{"router.current.menu_id == 0 ?"}
    MID -->|"yes"| OPEN["state = {open: true}"]
    MID -->|"no"| CLOSED["state = {open: false}"]
```

### Toggle logic when redirect-to-home is enabled

When `is_redirect_to_home` is `false`, `onMenuClick()` is a plain boolean toggle. When it is `true`, the component
remembers the last non-zero `menu_id` in `localStorage.redirect_menuId` so that re-opening the panel does not fire
twice:

```mermaid
flowchart LR
    C["onMenuClick()"] --> A{"is_redirect_to_home?"}
    A -->|"no"| T1["setOpenState(!state.open)"]
    A -->|"yes"| B{"redirect_menuId stored?"}
    B -->|"empty"| T2["setOpenState(true)"]
    B -->|"present"| T3["setOpenState(!state.open)"]
    T3 --> SAVE["if menu_id && menu_id !== redirect_menuId -> persist it"]
    SAVE --> HASH["if href.includes(hash) -> history.replaceState() strips the hash"]
```

---

## `AppMenuItem` component

A slim, presentational component that renders one tile of the grid.

**Props** (`useProps` runtime-validated, which improves descriptive errors when the navbar passes unexpected data):

| Prop | Type | Notes |
| --- | --- | --- |
| `app` | `object` | A menu definition from the `menu` service (`id`, `name`, `xmlid`, `webIcon`, `webIconData`, `actionID`, `appID`, …). |
| `href` | `string` | Pre-computed link, produced by `NavBar.getMenuItemHref(app)` in the navbar template. |
| `currentApp` | `object \| null` (optional) | The navbar's currently selected app; `null` is allowed because `NavBar` passes `null` when no app is selected. |
| `onClick` | `function` | Forwarded from `NavBar.onNavBarDropdownItemSelection`. |

**Derived values**

- `webIconData` — an OWL `computed()` calling `getWebIconData(this.props.app)`, so icon normalisation only runs when
  the app object changes.
- `isActive` — `currentApp && currentApp.id === app.id`, used to add the `active` CSS class and to render the
  `check_circle` marker icon.
- `className` — `"o-app-menu-item"` plus `"active"` when the tile matches the current app. `.o-app-menu-item` is also
  the selector used by the keyboard navigation loop, so **renaming the class breaks arrow-key focus traversal**.

The template `web_responsive.AppMenuItem` (see `apps_menu_item.xml`) renders an `<a role="button">` with
`data-menu-xmlid` on both the anchor and the inner `.o_app` div — a stable hook for tours and UI tests — plus the
icon image (`.o-app-menu-item__icon`), the active marker and the name span, `draggable="false"` to avoid accidental
drag of the tiles.

---

## Menu normalisation helpers (`apps_menu_tools.esm.js`)

These are pure functions, deliberately separated from the components so both the apps menu and the
[menu search bars](web_responsive_addon_menu_search.md) share one definition of "what is a root menu" and "what does
the icon data look like".

```mermaid
flowchart TD
    M["menu object from menu service"] --> ROOT{"isRootMenu(menu)?"}
    ROOT -->|"actionID && appID === id"| CP["Object.assign copy"]
    CP --> ICON["updateMenuWebIconData(copy)"]
    CP --> NAME["updateMenuDisplayName(copy)"]
    ICON --> MEMO["memo.push(copy)"]
    NAME --> MEMO
    ROOT -->|"no"| SKIP["ignored at root level"]
```

| Helper | Behaviour |
| --- | --- |
| `isRootMenu(menu)` | A menu is an application root when it has an `actionID` **and** `appID === id`. |
| `updateMenuDisplayName(menu)` | Sets `displayName` to `menu.name.trim()`. |
| `updateMenuWebIconData(menu)` | Replaces `webIconData` with the resolved URL. |
| `collectRootMenuItems(memo, menu)` | Reducer for `menuService.getApps()`; copies and normalises each root app and pushes it into `memo`. |
| `collectSubMenuItems(memo, parentMenu, menu)` | Recursive walk of `childrenTree`; prefixes `displayName` with `"Parent / Child"` and only collects entries that have an `actionID` and are *not* root menus. |

### `getWebIconData(menu)` resolution order

Icon resolution is the most subtle part of this sub-module and runs for **every** tile render, so it is worth
documenting precisely:

```mermaid
flowchart TD
    IN["getWebIconData(menu)"] --> DEF["default = /web_responsive/static/img/default_icon_app.png"]
    DEF --> WI{"menu.webIcon with 2 comma-separated parts?"}
    WI -->|"yes"| PATH["replace ',' with '/' and ensure leading '/'"]
    PATH --> RET1["return path"]
    WI -->|"no"| NOWI{"menu.webIcon falsy AND webIconData missing?"}
    NOWI -->|"webIcon falsy"| RET2["return default icon"]
    NOWI -->|"webIcon set but no data"| RET2
    NOWI -->|"webIconData present"| DATA{"webIconData starts with 'data:image'?"}
    DATA -->|"yes"| RET3["return as-is"]
    DATA -->|"no"| PREFIX{"starts with 'P'?"}
    PREFIX -->|"yes (SVG payload)"| SVG["prefix 'data:image/svg+xml;base64,'"]
    PREFIX -->|"no"| PNG["prefix 'data:image/png;base64,'"]
    SVG --> CLEAN["strip whitespace from payload"]
    PNG --> CLEAN
    CLEAN --> RET4["return data URI"]
```

Practical consequences:

- A `webIcon` like `module,static/img/icon.png` produces a real URL rather than an inline data URI, which keeps the
  DOM small for well-known modules.
- Base64 payloads are whitespace-stripped before being embedded, protecting against malformed but otherwise valid
  payloads coming from module definitions.
- Any app without icon metadata falls back to a bundled `default_icon_app.png` in the addon, so tiles never render a
  broken image.

---

## `AppsMenuPreferences` (systray entry point)

`AppsMenuPreferences` is not rendered inside the grid: it registers itself in the **systray** registry category under
the name `AppMenuTheme` with `sequence: 100`, so it appears in the top-right systray next to other tools.

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant P as AppsMenuPreferences
    participant A as action service
    participant V as res.users form view
    U->>P: click palette icon button
    P->>A: loadAction('web_responsive.res_users_view_form_apps_menu_preferences_action')
    A-->>P: action descriptor (target = new)
    P->>A: doAction({...action, res_id: user.userId}, {onClose})
    A->>V: open dialog for the current user
    U->>V: set apps_menu_search_type / apps_menu_theme
    V-->>A: dialog closed
    A->>A: onClose callback invokes doAction('reload_context')
```

Details worth noting:

- The action XML id `web_responsive.res_users_view_form_apps_menu_preferences_action` is declared in
  `extra-addons/web_responsive/views/res_users_views.xml` and targets `res.users` with `target="new"`, so the
  preferences open as a modal dialog rather than navigating away.
- `res_id` is forced to `user.userId`, so a user can only edit **their own** app-menu preferences, regardless of
  their record-rule access.
- The `onClose` callback runs `doAction("reload_context")`; that reload refreshes `session.apps_menu`, which is how
  the new theme / search type reach the browser without a hard page reload.
- The template is an inline `xml` tagged template on the class itself (not a separate file), which keeps the whole
  component in one module.

---

## Template overrides and DOM hooks

`apps_menu.xml` extends several stock templates. The overrides are the reason the panel looks and behaves as a
full-screen grid:

| Stock template | Override | Purpose |
| --- | --- | --- |
| `web.NavBar.AppsMenu` | `//t[@t-if='this.ui.isSmall']` → `t-if="false"` | Disables Odoo's left sidebar so the responsive toggle button and the original user dropdown keep working. |
| `web.NavBar.AppsMenu` | replace the `Dropdown` node with `<AppsMenu>` + `<AppMenuItem t-foreach="apps">` | Substitutes the stock kanban dropdown (which occupied physical DOM space) with the grid launcher; passes `search_bar` slot to `AppsMenuSearchBar`. |
| `web.NavBar.AppsMenu.Sidebar` | remove the burger icon, re-class the sidebar to a fixed off-canvas panel | Mobile-only navigation drawer. |
| `web.SectionMenu` | add `cursor-pointer` to `li[@t-on-click]` | Visual affordance for menu sections. |
| `web.BurgerMenu` | inject an extra `.o_mobile_menu_toggle` button bound to `_openAppMenuSidebarMobile` | Lets mobile users reopen the apps sidebar. |

Key DOM hooks relied on by the CSS, tests or tours:

- `.o_grid_apps_menu` with `data-theme` — theming root.
- `.o_grid_apps_menu__button` — toggle button, carries `data-hotkey="h"` and `title="Home Menu"`.
- `.app-menu-container` — the full-screen panel; hidden while search results are displayed
  (`.has-results ~ .o-app-menu-list { display: none; }`).
- `.o-app-menu-list` — responsive CSS grid (`repeat(auto-fill, minmax(96px, 1fr))`, `110px` from the `sm` breakpoint).
- `.o-app-menu-item` — tile, and the focus target list for keyboard navigation.
- `.o_apps_menu_opened` on `<body>` — hides `.o_menu_brand` and `.o_menu_sections` in the navbar while the grid is open.
- `--vh100` — custom property set by `setViewportProperty()` in
  `static/src/legacy/js/web_responsive.esm.js` (documented in [UI Patches](web_responsive_addon_ui_patches.md)) and
  consumed by the `full-screen-dropdown` mixin as a fallback for `100dvh` on iOS Safari.

---

## Bus event reference

`AppsMenu` coordinates with the rest of the web client exclusively through `this.env.bus`.

| Event | Emitter | Listener | Effect |
| --- | --- | --- | --- |
| `APPS_MENU:STATE_CHANGED` | `AppsMenu.setOpenState()`, `WebClient._loadDefaultApp()` | `WebClient.setup()` patch | Toggles the `o_apps_menu_opened` class on `document.body`. |
| `APPS_MENU:STATE_CHANGED` | as above | core `NavBar` | Keeps the navbar in sync with the panel state. |
| `ACTION_MANAGER:UI-UPDATED` | `AppsMenu` (on `Escape`), search bars | `AppsMenu.setup()` | Closes the panel after any UI refresh. |
| `APP_MENU:OPEN_APP_MENU` | `NavBar.openAppMenu()` patch | `AppsMenu` | Opens the grid when the navbar toggle is clicked. |
| `APP_MENU:TOGGLE_SIDEBAR` | `BurgerMenu._openAppMenuSidebarMobile()` patch | `NavBar.setup()` patch → `_openAppMenuSidebar()` | Opens the mobile sidebar. |

---

## Component / dependency matrix

```mermaid
flowchart BT
    AM["apps_menu.esm.js"]
    AMI["apps_menu_item.esm.js"]
    AMP["apps_menu_preferences.esm.js"]
    TOOLS["apps_menu_tools.esm.js"]
    SB["menu_searchbar/searchbar.esm.js"]

    OWL["@odoo/owl"]
    HOOKS["@web/core/utils/hooks"]
    PATCH["@web/core/utils/patch"]
    BROWSER["@web/core/browser/browser + router"]
    SESSION["@web/session"]
    USER["@web/core/user"]
    HOTKEY["@web/core/hotkeys/hotkey_hook"]
    NAVBAR["@web/webclient/navbar/navbar"]
    WEBCLIENT["@web/webclient/webclient"]
    BURGER["@web/webclient/burger_menu/burger_menu"]
    REGISTRY["@web/core/registry"]

    AM --> OWL
    AM --> HOOKS
    AM --> PATCH
    AM --> BROWSER
    AM --> SESSION
    AM --> USER
    AM --> HOTKEY
    AM --> NAVBAR
    AM --> WEBCLIENT
    AM --> BURGER
    AM --> AMI
    AM --> SB
    AMI --> OWL
    AMI --> TOOLS
    AMP --> OWL
    AMP --> REGISTRY
    AMP --> USER
```

All files are bundled by the manifest in `extra-addons/web_responsive/__manifest__.py` under
`web.assets_backend` through the wildcard globs `/web_responsive/static/src/components/apps_menu/*` and
`.../apps_menu_item/*`. The matching dark-theme styling is removed from `web.assets_backend`
(`("remove", "web_responsive/static/src/**/*.dark.scss")`) and re-added in `web.assets_web_dark`, which is what lets
`apps_menu.dark.scss` apply only in dark mode — see [`web_dark_mode`](../web_dark_mode_addon.md).

> **Important manifest constraint**: `web_responsive` declares `"excludes": ["web_enterprise"]`. This sub-module
> therefore *replaces* the enterprise app-switcher rather than cooperating with it; the target environment is the
> Community web client only.

---

## Extension points

- **Custom tile rendering** — `AppMenuItem` reads only `app.id`, `app.name`, `app.xmlid` and the icon metadata, so a
  module can influence the rendered tile purely through the menu `webIcon` / `webIconData` values returned by the
  `menu` service.
- **Theme variants** — add a new value to `res.users.apps_menu_theme` and a matching
  `.o_grid_apps_menu[data-theme="…"]` rule in `apps_menu.scss`; no JavaScript change is required.
- **Search strategies** — `AppsMenuSearchBar` (in [Menu Search](web_responsive_addon_menu_search.md)) reads
  `session.apps_menu.search_type` and swaps the search implementation, while the surrounding grid and slot contract
  remain unchanged.
- **Menu filtering** — `collectRootMenuItems` / `collectSubMenuItems` are pure and exported, so additional search
  back-ends can reuse exactly the same "is this a root app?" rule and the same display-name path convention.

---

## Related documentation

- [web_responsive addon](../web_responsive_addon.md) — addon overview, installation and asset bundles.
- [Menu Search](web_responsive_addon_menu_search.md) — the `search_bar` slot contents: canonical, fuse, Odoo and
  command-palette search implementations.
- [UI Patches](web_responsive_addon_ui_patches.md) — control panel, file viewer, form renderer, clickbot and the
  `--vh100` viewport helper used by the full-screen panel.
- [Backend Preferences](web_responsive_addon_backend_preferences.md) — `res.users.apps_menu_theme`,
  `apps_menu_search_type`, `is_redirect_home` and the `ir.http.session_info` payload.
- [web_dark_mode addon](../web_dark_mode_addon.md) — dark-mode asset bundle that swaps `apps_menu.dark.scss` in.
- [Web UI Foundation and POS Brand Experience](../../web_ui_foundation_and_pos_brand_experience.md) — parent module.
