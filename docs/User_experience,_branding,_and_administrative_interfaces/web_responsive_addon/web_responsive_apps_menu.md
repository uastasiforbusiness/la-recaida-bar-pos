# Web Responsive — Apps Menu & Backend Chrome

## Introduction

This page documents the **UI-shell layer** of the `web_responsive` Odoo addon
(`extra-addons/web_responsive`): everything that replaces or reshapes the standard Odoo
**web client chrome** — the full-screen grid apps menu, the navbar / burger-menu patches
that host it, the helper functions that normalise menu records for rendering, the sticky
control panel, the responsive file viewer, the iOS viewport-height fix and the
`web_tour` "click everywhere" compatibility shim.

All of this is **client-side only** (OWL components, templates, SCSS and monkey patches
loaded through `web.assets_backend` / `web.assets_clickbot`). It lives in the standard
backend bundle and therefore applies to the **web client**, not to the POS frontend.

Sibling slices of the same addon:

| Concern | Page |
| --- | --- |
| `res.users` preferences, `session_info()` contract, preferences dialog | [web_responsive_user_preferences.md](web_responsive_user_preferences.md) |
| The four search bars, the Fuse matcher, the command-palette patch | [web_responsive_menu_search.md](web_responsive_menu_search.md) |
| Addon-level overview and asset bundle map | [../web_responsive_addon.md](../web_responsive_addon.md) |

---

## Component Inventory

| Component | File | Kind | Responsibility |
| --- | --- | --- | --- |
| `AppsMenu` | `static/src/components/apps_menu/apps_menu.esm.js` | OWL component + `WebClient`/`NavBar`/`BurgerMenu` patches | Renders and toggles the full-screen apps grid; opens it instead of the default app when "redirect to home" is on |
| `AppMenuItem` | `static/src/components/apps_menu_item/apps_menu_item.esm.js` | OWL component | One app tile: icon, name, `active` marker, `data-menu-xmlid` anchor |
| `AppsMenuPreferences` | `static/src/components/apps_menu/apps_menu_preferences.esm.js` | OWL component (systray) | Palette button that opens the per-user preferences dialog |
| `collectRootMenuItems` | `static/src/components/apps_menu_tools.esm.js` | Pure JS helpers | Icon normalisation, name trimming, root-menu predicate, recursive sub-menu flattening |
| `max` / `minMaxCollector` | `static/src/components/control_panel/control_panel.esm.js` | Helper + `ControlPanel` patch | Auto-hiding sticky control panel on scroll |
| `updateActualFormChatterSize` | `static/src/components/file_viewer/file_viewer.esm.js` | Helper + `FileViewer` patch | Size the file viewer to the chatter/aside column and allow minimise |
| *(no export)* | `static/src/components/file_viewer/file_viewer_hook_patch.esm.js` | `AttachmentList` patch | Re-entrancy guard against opening two viewers in the same tick |
| `handleResize` | `static/src/legacy/js/web_responsive.esm.js` | DOM side effect | Publishes `--vh100` for iOS Safari viewport height |
| *(no export)* | `static/src/views/form/form_renderer.esm.js` | `FormRenderer` patch | `hasFile() → false`, disabling Odoo's inline file preview |
| `checkCalledFromClickEverywhere` | `static/src/clickbot/clickbot.esm.js` | `document.querySelector*` monkey patch | Lets `web_tour`'s click-everywhere find the responsive apps menu |

Companion **templates and styles** (not listed as core components but required to
understand the behaviour): `apps_menu/apps_menu.xml`, `apps_menu/apps_menu.scss`,
`apps_menu/apps_menu.dark.scss`, `apps_menu_item/apps_menu_item.xml`,
`file_viewer/file_viewer.xml`, `legacy/scss/list_sticky_header.scss`.

---

## Architecture

Everything in this slice is a **patch over an Odoo core class** plus a handful of pure
helpers. There is no new model, no controller and no XML data record. The only server-side
contract it needs is the `session.apps_menu` payload and the `is_redirect_home` flag
(both owned by [web_responsive_user_preferences.md](web_responsive_user_preferences.md)).

```mermaid
flowchart TB
    subgraph Odoo["Odoo core (module @web)"]
        WC["WebClient"]
        NB["NavBar"]
        BM["BurgerMenu"]
        CP["ControlPanel"]
        FV["FileViewer"]
        AL["mail AttachmentList"]
        FR["FormRenderer"]
        DOC["document.querySelector / querySelectorAll"]
    end

    subgraph WRadon["web_responsive patches"]
        PWC["apps_menu.esm.js<br/>WebClient patch"]
        PNB["apps_menu.esm.js<br/>NavBar patch + components"]
        PBM["apps_menu.esm.js<br/>BurgerMenu patch"]
        PCP["control_panel.esm.js"]
        PFV["file_viewer.esm.js"]
        PAL["file_viewer_hook_patch.esm.js"]
        PFR["form_renderer.esm.js"]
        PCK["clickbot.esm.js"]
    end

    subgraph UI["Rendered UI"]
        AM["AppsMenu"]
        AMI["AppMenuItem"]
        SB["AppsMenuSearchBar<br/>(menu_searchbar)"]
        PREF["AppsMenuPreferences"]
        TOOLS["apps_menu_tools.esm.js"]
    end

    PWC --> WC
    PNB --> NB
    PBM --> BM
    PCP --> CP
    PFV --> FV
    PAL --> AL
    PFR --> FR
    PCK --> DOC

    PNB --> AM
    AM --> AMI
    PNB --> SB
    AMI --> TOOLS
    PREF -->|"loadAction"| AXV["res.users preferences action"]
```

### Patch map

| Target (Odoo core) | File | Hooked members | Effect |
| --- | --- | --- | --- |
| `WebClient.prototype` | `apps_menu.esm.js` | `setup`, `_loadDefaultApp` | Reads `res.users.is_redirect_home` into `user.context.is_redirect_to_home`; toggles `body.o_apps_menu_opened`; skips the default-app redirect when the user wants the home screen |
| `NavBar.prototype` + `NavBar.components` | `apps_menu.esm.js` | `setup`, `openAppMenu`, `components` | Registers `AppsMenu`, `AppMenuItem`, `AppsMenuSearchBar`; bridges the sidebar bus events |
| `BurgerMenu.prototype` | `apps_menu.esm.js` | `setup`, `_openAppMenuSidebarMobile` | Mobile hamburger opens the app-menu sidebar |
| `ControlPanel.prototype` | `control_panel.esm.js` | `setup`, `onScrollThrottled` | Sticky auto-hide header (`o_mobile_sticky`) |
| `FileViewer.prototype` | `file_viewer.esm.js` | `setup`, `rootClass`, `setDefaultMaximizeState`, `setMaximized` | Self-sizing viewer aligned to the form sheet/chatter |
| `AttachmentList.prototype` | `file_viewer_hook_patch.esm.js` | `setup`, `onClickAttachment` | Single-open guard |
| `FormRenderer.prototype` | `form_renderer.esm.js` | `hasFile` | Never renders the inline file preview |
| `document.querySelector*` | `clickbot.esm.js` | global functions | Rewrites legacy Odoo selectors while `clickEverywhere` is on the stack |

---

## AppsMenu component

`AppsMenu` (`static/src/components/apps_menu/apps_menu.esm.js`) replaces Odoo's dropdown
of apps with a **full-screen grid overlay** (`t-name="web_responsive.AppsMenu"` in
`apps_menu.xml`).

### Props and state

| Member | Source | Notes |
| --- | --- | --- |
| `props.slots` | `useProps` | Typed template slots: `search_bar` (the search widget) and the default slot (the app tiles) |
| `state.open` | `proxy({open: false})` | Boolean; re-created as a new proxy when the redirect-to-home branch runs |
| `theme` | `session.apps_menu.theme \|\| "milk"` | Emitted as `data-theme` on the root element, drives the CSS variables |
| `menuService` | `useService("menu")` | Kept for menu lookups; the tiles themselves come from the navbar's `apps` list |
| `router` | `@web/core/browser/router` | Only assigned in the redirect-to-home branch |

### Lifecycle

1. `setup()` clears the stale `localStorage.redirect_menuId` marker.
2. If `user.context.is_redirect_to_home` is truthy, the state proxy is rebuilt as
   `{open: menuId === 0}` — i.e. the grid is open when the URL carries no `menu_id`.
3. A bus listener on `ACTION_MANAGER:UI-UPDATED` closes the menu whenever the action
   manager swaps the UI (clicking a tile, `Escape`, a breadcrumb…).
4. `_setupKeyNavigation()` registers `useHotkey` handlers.

### Keyboard navigation

| Key | Handler | Effect |
| --- | --- | --- |
| `ArrowRight` / `ArrowDown` | `_onWindowKeydown("next")` | Focus the next `.o-app-menu-item` (wraps around) |
| `ArrowLeft` / `ArrowUp` | `_onWindowKeydown("prev")` | Focus the previous item (wraps around) |
| `Escape` | `ACTION_MANAGER:UI-UPDATED` trigger | Closes the menu through the bus listener |

`useHotkey` is called with `{allowRepeat: true}`, so holding the arrow keys keeps moving
focus. The hotkeys are registered per `AppsMenu` instance; since the patched navbar always
mounts one, they are globally active while the backend is loaded.

```mermaid
flowchart LR
    K["window keydown<br/>Arrow* / Escape"] --> H["useHotkey handlers"]
    H -->|"next / prev"| F["_onWindowKeydown()"]
    F --> Q["querySelectorAll('.o-app-menu-item')"]
    Q --> FO["focusable[nextIndex].focus()"]
    H -->|"Escape"| B["bus.trigger('ACTION_MANAGER:UI-UPDATED')"]
    B --> L["AppsMenu bus listener"]
    L --> S["setOpenState(false)"]
```

### Opening and closing the menu

`setOpenState(open_state)` is the single mutation point:

```js
setOpenState(open_state) {
    this.state.open = open_state;
    this.env.bus.trigger("APPS_MENU:STATE_CHANGED", open_state);
}
```

The `APPS_MENU:STATE_CHANGED` event is consumed by the patched `WebClient`, which toggles
the `o_apps_menu_opened` class on `<body>`. That class hides the navbar brand and section
menu (`apps_menu.scss`) so the grid reads as a true home screen.

`onMenuClick()` (bound to the `o_grid_apps_menu__button` button) has two modes:

| Mode | Condition | Behaviour |
| --- | --- | --- |
| Normal | `!user.context.is_redirect_to_home` | Plain toggle of `state.open` |
| Redirect-home | `user.context.is_redirect_to_home` | Uses `localStorage.redirect_menuId`: opens the grid if no app has been visited yet, toggles otherwise. Remembers the current `router.current.menu_id` and strips a duplicated hash from `location.href` |

The redirect-home mode exists so a user parked on the home screen can still reach the
last opened app rather than being trapped in the grid.

### WebClient patch

```mermaid
sequenceDiagram
    participant WC as WebClient (patched)
    participant ORM as orm service
    participant U as user.context
    participant AM as AppsMenu
    participant B as env.bus
    WC->>ORM: searchRead res.users [is_redirect_home]
    ORM-->>WC: [{is_redirect_home: true|false}]
    WC->>U: updateContext({is_redirect_to_home})
    WC->>WC: _loadDefaultApp()
    alt is_redirect_to_home is true
        WC->>B: trigger APPS_MENU:STATE_CHANGED, true
        B->>WC: body.classList.toggle('o_apps_menu_opened', true)
    else otherwise
        WC->>WC: super._loadDefaultApp()
    end
    AM->>U: read is_redirect_to_home during setup()
```

Notes for maintainers:

* The **ORM read happens in `onWillStart`**, which resolves before the navbar renders, so
  `user.context.is_redirect_to_home` is already populated when `AppsMenu.setup()` reads
  it. In unit tests that mount `NavBar` directly, the key is `undefined` and the component
  degrades to the normal toggle mode.
* The JS key is `is_redirect_to_home` while the model field is `is_redirect_home`
  (see [web_responsive_user_preferences.md](web_responsive_user_preferences.md) for the
  field definition and the same caveat).
* `this.redirect = false` is set but never read in this addon — a legacy leftover.

### NavBar and BurgerMenu patches

```mermaid
flowchart LR
    subgraph Navbar
        N1["NavBar.openAppMenu()"]
        N2["NavBar bus listener<br/>APP_MENU:TOGGLE_SIDEBAR"]
    end
    subgraph Burger
        B1["BurgerMenu<br/>_openAppMenuSidebarMobile()"]
        B2["template button<br/>data-icon='dock_to_right'"]
    end
    B2 -->|"t-on-click.prevent"| B1
    B1 -->|"trigger APP_MENU:TOGGLE_SIDEBAR"| N2
    N2 --> N3["NavBar._openAppMenuSidebar()"]
    N1 -->|"trigger APP_MENU:OPEN_APP_MENU"| N4["(event, legacy extension point)"]
    N1 --> N5["NavBar._closeAppMenuSidebar()"]
```

`Object.assign(NavBar.components, {AppsMenu, AppMenuItem, AppsMenuSearchBar})` makes the
responsive components available to the extended `web.NavBar.AppsMenu` template. The
comment in the source ("Add this patch after the WebClient patch") is a
**load-order expectation**: `apps_menu.esm.js` imports `AppMenuItem`, `AppsMenuSearchBar`
and `WebClient` at the top, so the ES module graph already guarantees the dependency order
inside the bundle — do not split these patches into separate files without keeping the
import.

### Template inheritance (apps_menu.xml)

| Inherited template | XPath / change | Why |
| --- | --- | --- |
| `web.NavBar.AppsMenu` | `//t[@t-if='this.ui.isSmall']` attributes → `t-if="false"` | Disables the Odoo 18 left sidebar so the responsive toggle button and user dropdown keep their place |
| `web.NavBar.AppsMenu` | `//Dropdown` replaced with `web.NavBar.AppsMenu.Sidebar` (mobile) + `<AppsMenu>` with `search_bar` slot and one `AppMenuItem` per app | Replaces Odoo's dropdown with the grid overlay |
| `web.NavBar.AppsMenu.Sidebar` | burger `oi` icon removed; sidebar classes rewritten to `position-fixed top-0 bottom-0 start-100 d-flex flex-column flex-nowrap` | Turns the sidebar into a right-hand off-canvas panel (`.o_app_menu_sidebar { transform: translateX(-100%) }` in SCSS) |
| `web.SectionMenu` | `//li[@t-on-click]` gets `class="cursor-pointer"` | Pointer cursor on section entries |
| `web.BurgerMenu` | new button after `.o_mobile_menu_toggle` (`d-md-none`, `data-icon="dock_to_right"`) calling `this._openAppMenuSidebarMobile` | Mobile entry point to the apps sidebar |

### Markup and class contract

```xml
<div class="o_grid_apps_menu" t-att-data-theme="this.theme">
    <button class="o_grid_apps_menu__button" title="Home Menu" data-hotkey="h"
            t-on-click.stop="this.onMenuClick">
    <div t-if="this.state.open" class="app-menu-container">
        <t t-call-slot="search_bar" />
        <div class="o-app-menu-list"><t t-call-slot="default" /></div>
    </div>
</div>
```

| Selector | Produced by | Consumed by |
| --- | --- | --- |
| `.o_grid_apps_menu[data-theme]` | `apps_menu.xml` | `apps_menu.scss`, `apps_menu.dark.scss` |
| `.o_grid_apps_menu__button` | `apps_menu.xml` (`data-hotkey="h"`) | HOOT tests, `clickbot.esm.js` |
| `.app-menu-container` | `apps_menu.xml` | `apps_menu.scss` (`full-screen-dropdown` mixin) |
| `.o-app-menu-list` | `apps_menu.xml` | Grid layout SCSS, tests, `clickbot.esm.js`, searchbar `has-results` rule |
| `.o-app-menu-item` (+ `.active`) | `AppMenuItem` | Keyboard navigation, tests |
| `.o_app[data-menu-xmlid]` | `AppMenuItem` | `web_tour` click-everywhere compat |
| `body.o_apps_menu_opened` | `WebClient` patch | `apps_menu.scss` (hide brand/sections) |
| `.has-results ~ .o-app-menu-list` | produced by the search bars | `apps_menu.scss` (hide the grid while searching) |
| `.o_mobile_sticky` | `ControlPanel` patch | `legacy/scss/list_sticky_header.scss` |
| `.o-FileViewerContainer__maximized/__minimized` | `FileViewer` patch | `file_viewer.scss` |

---

## AppMenuItem

`AppMenuItem` (`apps_menu_item/apps_menu_item.esm.js`) renders a single tile.

| Member | Implementation |
| --- | --- |
| `props.app` | Menu descriptor (`{id, name, xmlid, webIcon, webIconData, actionID, appID, …}`) |
| `props.href` | Pre-computed href from the navbar (`this.getMenuItemHref(app)`) |
| `props.currentApp` | Navbar passes `null` when no app is selected — typed `t.or([t.object(), t.literal(null)]).optional()` |
| `props.onClick` | `onNavBarDropdownItemSelection` from the navbar |
| `webIconData` | `computed(() => getWebIconData(this.props.app))` |
| `isActive` | `currentApp && currentApp.id === app.id` |
| `className` | `"o-app-menu-item"` plus `"active"` |
| `onClick()` | Invokes `props.onClick(app)` when it is a function |

The template (`web_responsive.AppMenuItem`) renders an `<a>` with
`t-att-data-menu-xmlid`, `draggable="false"`, an inner `div.o_app` (also carrying the
xmlid) with the `img.o-app-menu-item__icon`, an optional
`i.oi.o-app-menu-item__active[data-icon=check_circle]` when active, and the name in
`span.o-app-menu-item__name`. Both the anchor and the inner `div.o_app` carry the xmlid —
`web_tour` and the clickbot resolve on either.

---

## Menu normalisation helpers (`apps_menu_tools.esm.js`)

```mermaid
flowchart TB
    M["menu record<br/>webIcon / webIconData / name / childrenTree"] --> I{"webIcon looks like<br/>'module,path'?"}
    I -->|yes| P1["'/module/path' (leading slash added)"]
    I -->|no| W{"webIcon truthy?"}
    W -->|no| DEF["/web_responsive/static/img/default_icon_app.png"]
    W -->|"yes"| D{"webIconData starts with 'data:image'?"}
    D -->|yes| RAW["use as-is"]
    D -->|"no, starts with 'P'"| SVG["data:image/svg+xml#59;base64,..."]
    D -->|"no, other"| PNG["data:image/png#59;base64,..."]
```

| Function | Signature | Behaviour |
| --- | --- | --- |
| `getWebIconData(menu)` | `menu → string` | Resolves the icon source. `webIcon` in the `"module,path"` form wins (the comma is replaced by `/`, a leading slash is forced). Otherwise `webIconData` is prefixed with the right `data:` URL. Falls back to the bundled `default_icon_app.png` |
| `updateMenuWebIconData(menu)` | `menu → void` | Sets `menu.webIconData = menu.webIconData ? getWebIconData(menu) : ""` (in-place normalisation on a copy) |
| `updateMenuDisplayName(menu)` | `menu → void` | `menu.displayName = menu.name.trim()` |
| `isRootMenu(menu)` | `menu → boolean` | `menu.actionID && menu.appID === menu.id` — an actionable top-level app |
| `collectSubMenuItems(memo, parentMenu, menu)` | recursive reduce | Copies the menu, prefixes `displayName` with `"Parent / Child"` breadcrumbs, pushes actionable **non-root** entries, and recurses over `childrenTree` |
| `collectRootMenuItems(memo, menu)` | `Array.reduce` callback | Keeps only root menus, copying them and normalising icon + display name |

**Quirk worth knowing:** `getWebIconData` returns the bundled default as soon as
`menu.webIcon` is falsy, *before* looking at `webIconData`. A menu that only provides
`webIconData` (binary base64, no `ir.attachment` path) therefore renders the default icon.
Change the early return if that ever needs to support attachment-less icons.

`collectRootMenuItems` and `collectSubMenuItems` are the shared normalisers used by the
four search bars — see [web_responsive_menu_search.md](web_responsive_menu_search.md) for
how the resulting flat list is matched against the query.

---

## AppsMenuPreferences (systray entry)

`apps_menu_preferences.esm.js` registers a systray item named `AppMenuTheme` at
`sequence: 100` with a `palette` icon and the title "App Menu Preferences". Clicking it
loads `web_responsive.res_users_view_form_apps_menu_preferences_action`, forces
`res_id` to `user.userId`, and reloads the context on close so the new
`session.apps_menu` values are picked up.

The view/action definition, the `session_info()` contract and the theme dispatch are
documented in
[web_responsive_user_preferences.md](web_responsive_user_preferences.md).

---

## Apps-menu theming (SCSS)

`apps_menu.scss` and `apps_menu.dark.scss` (the latter is stripped from
`web.assets_backend` by the manifest `("remove", …)` entry and shipped in
`web.assets_web_dark`) define:

| Rule | Purpose |
| --- | --- |
| `.o_grid_apps_menu[data-theme="milk"]` | Background gradient from `$app-menu-background-color` (from `web._assets_primary_variables`) over `home-menu-bg-overlay.svg` |
| `.o_grid_apps_menu[data-theme="community"]` | Same gradient built from the brand primary `$o-brand-primary` |
| `@mixin full-screen-dropdown` | `position: fixed`, `width: 100vw`, `max-height: calc(var(--vh100, 100vh) - navbar)` with a `100dvh` override |
| `.o_apps_menu_opened .o_main_navbar .o_menu_brand/.o_menu_sections` | Hidden while the grid is open |
| `.o_navbar_apps_menu.hide .dropdown-toggle` | Keeps the original Odoo dropdown in the DOM but off-screen so stock QUnit/tour selectors still resolve |
| `.o-app-menu-list` | CSS grid `repeat(auto-fill, minmax(96px → 110px, 1fr))` |
| `.app-menu-container .has-results ~ .o-app-menu-list` | Hides the tiles while a search is showing results |
| `.o_grid_apps_menu__button` | Navbar-height square button aligned to the navbar padding |

Dark-mode theming of the same components comes from the separate
[web_dark_mode addon](../web_dark_mode_addon.md) bundle switch, not from a runtime toggle
in this slice.

---

## Viewport-height fix (`legacy/js/web_responsive.esm.js`)

```js
export function setViewportProperty(doc) {
    function handleResize() {
        requestAnimationFrame(() => doc.style.setProperty("--vh100", doc.clientHeight + "px"));
    }
    handleResize();
    return handleResize;
}
window.addEventListener("resize", debounce(setViewportProperty(document.documentElement), 25));
```

The module runs its side effect on import: it publishes `--vh100` on
`<html>` and re-publishes it (debounced 25 ms) on every window resize. This is the classic
iOS Safari `100vh` workaround
(`https://github.com/Faisal-Manzer/postcss-viewport-height-correction`) and is the value
used by the `full-screen-dropdown` mixin so the apps grid never extends under the mobile
browser chrome.

---

## Sticky control panel (`control_panel.esm.js`)

```mermaid
sequenceDiagram
    participant U as User
    participant CP as ControlPanel (patched)
    participant C as minMaxCollector(100)
    participant DOM as root element
    U->>CP: scroll
    CP->>CP: guard with isScrolling + requestAnimationFrame
    CP->>DOM: classList.toggle('o_mobile_sticky', scrolled past initial offset)
    CP->>C: collect(scrollTop - oldScrollTop, callback)
    C-->>CP: callback(min, max) after 100 ms of quiet
    alt net delta below -gap
        CP->>DOM: style.top = -clientHeight px (hide)
    else net delta above gap
        CP->>DOM: style.top = 0 px (show)
    end
```

`minMaxCollector(delay = 100)` accumulates samples and, after `delay` ms of quiet, invokes
the callback with `(Math.min, Math.max)` of the batch and resets. The patch adds
`scrollValueCollector` and `scrollHeaderGap = 2` to every `ControlPanel` instance and
overrides `onScrollThrottled()`:

* a `requestAnimationFrame` boolean guard (`isScrolling`) replaces a timer throttle;
* the `o_mobile_sticky` class is applied while scrolling **down** past the initial offset
  (transition defined in `legacy/scss/list_sticky_header.scss`: `transition: top .5s`);
* the direction decision uses `min + max` of the collected deltas, so a jittery scroll that
  nets out near zero (|delta| ≤ 2 px) leaves the header position untouched.

⚠️ The stock `ControlPanel.onScrollThrottled` is not called (`super` is skipped on purpose),
so any upstream change to that method must be re-evaluated when upgrading Odoo.

---

## Responsive file viewer

`file_viewer.esm.js` patches `FileViewer.prototype` and exports the
`useFileViewerContainerSize(ref)` hook, plus a `patch(...)` return value kept as
`unpatchFileViewer` for test cleanup.

```mermaid
flowchart TB
    A["useFileViewerContainerSize(rootRef)"] --> B["updateActualFormChatterSize()"]
    B --> C["querySelector('.o-mail-Form-chatter')"]
    B --> D["querySelector('.o_form_view_container .o_form_sheet_bg')"]
    C --> E["set CSS vars on viewer root<br/>--o-FileViewerContainer-width<br/>--o-FileViewerContainer-height<br/>--o-FileViewerContainer-left"]
    D --> E
    E --> F["onMounted + window resize (requestAnimationFrame)"]

    G["setDefaultMaximizeState()"] --> H{".o-mail-Form-chatter.o-aside exists?"}
    H -->|yes| I["allowMinimize = true, maximized = false"]
    H -->|no| J["allowMinimize = false, maximized = true"]
```

| Member | Behaviour |
| --- | --- |
| `root` | `signal.ref()` bound to `t-ref="this.root"` in the extended `web.FileViewer` template |
| `state.allowMinimize` | `true` only when the chatter is rendered as an aside panel |
| `state.maximized` | Inverse of `allowMinimize` by default |
| `rootClass` | `{modal, o-FileViewerContainer__maximized, o-FileViewerContainer__minimized}` |
| `setMaximized(value)` | Called by the injected header buttons |

The template extension (`file_viewer.xml`) adds the `o-FileViewerContainer` class and
`t-att-class="this.rootClass"` / `t-ref="this.root"` to the viewer root, an extra
`o-FileViewer-viewPdf` class on the PDF iframe, and two conditional header buttons
(maximize `fullscreen` / minimize `close_fullscreen`) rendered only when
`state.allowMinimize` is set.

`file_viewer_hook_patch.esm.js` patches `mail`'s `AttachmentList.prototype`: it sets
`_wr_isOpeningFileViewer` on the first `onClickAttachment` call, forwards to `super`, and
releases the flag in a `setTimeout(…, 0)`. Without the guard a single click on an
attachment could open two viewer instances on touch devices (double tap / duplicated
click events).

`views/form/form_renderer.esm.js` completes the picture by forcing
`FormRenderer.prototype.hasFile()` to return `false`: Odoo's built-in inline preview in the
form view is disabled so the responsive viewer above is the only preview surface.

---

## Clickbot compatibility shim (`clickbot.esm.js`)

`web_tour`'s *click everywhere* helper drives a tour by looking up **Odoo's** default
selectors (`.o-dropdown--menu .o_app`, `.o_navbar_apps_menu .dropdown-toggle`, …). Since
this addon replaces that markup, the shim rewrites the selectors at runtime — but only
while `clickEverywhere` is on the stack, detected by capturing a fake error stack:

```js
const error = new Error();
return (error.stack || "").includes("clickEverywhere");
```

```mermaid
flowchart LR
    S["document.querySelector(sel)"] --> CHK{"stack includes<br/>'clickEverywhere'?"}
    CHK -->|no| ORIG["originalQuerySelector(sel)"]
    CHK -->|yes| MAP["selector remap"]
    MAP --> R1[".o-dropdown--menu .o_app<br/>→ .o-app-menu-list .o_app"]
    MAP --> R2[".o_navbar_apps_menu .dropdown-toggle<br/>→ .o_navbar_apps_menu .o_grid_apps_menu__button"]
    MAP --> R3[".o-dropdown--menu .dropdown-item[data-menu-xmlid=…]<br/>→ .o-app-menu-list .o_app[data-menu-xmlid=…]"]
    R1 --> ORIG
    R2 --> ORIG
    R3 --> ORIG
```

`document.querySelectorAll` gets the narrower remap (`.o-dropdown--menu .o_app` →
`.o-app-menu-list .o_app`) because the tour only enumerates app entries that way.

The file is declared in its own bundle, `web.assets_clickbot`, in `__manifest__.py`, so it
is **only loaded when the "trigger clicks on all elements" option is enabled**; the regular
backend payload is unaffected. The `web_tour` dependency in the manifest exists for this
shim plus the tour-driven navbar tours.

---

## Addon bootstrap relevant to this slice

`extra-addons/web_responsive/__manifest__.py`:

| Key | Value | Relevance here |
| --- | --- | --- |
| `depends` | `["web", "web_tour", "mail"]` | `mail` for `AttachmentList` patch, `web_tour` for the clickbot bundle |
| `excludes` | `["web_enterprise"]` | The navbar templates this slice extends assume the community navbar |
| `assets.web.assets_backend` | `apps_menu_tools.esm.js`, `components/apps_menu/*`, `components/apps_menu_item/*`, `components/control_panel/*`, `components/file_viewer/*`, `legacy/js/web_responsive.esm.js`, `legacy/scss/*`, `views/form/*`, plus the searchbar folders | Everything documented here ships in the backend bundle |
| `assets.web.assets_clickbot` | `clickbot/clickbot.esm.js` | The tour compatibility shim |
| `assets.web.assets_web_dark` | `**/*.dark.scss` | Dark variants of the apps-menu/grid styles |
| `assets.web.assets_unit_tests` | `static/tests/**/*.test.js` | `apps_menu.test.js` |
| `assets.web._assets_primary_variables` | `form_variable.scss`, `primary_variable.scss` | Defines `$app-menu-background-color` used by the `milk` theme |
| `sequence` | `1` | Loaded very early, before other addons that patch the navbar |

---

## Scope boundaries

```mermaid
flowchart LR
    subgraph webclient["Backend web client (web.assets_backend)"]
        WR["web_responsive<br/>apps menu, chrome, viewer"]
    end
    subgraph pos["POS frontend (point_of_sale.assets)"]
        LRB["la_recaida_branding<br/>POS shell, sidebar, catalog"]
    end
    subgraph kds["KDS screens"]
        KDSM["la_recaida_kds<br/>controller + templates"]
    end
    WR -.->|"does NOT patch"| LRB
    WR -.->|"does NOT patch"| KDSM
```

* The apps menu, sticky control panel and file viewer only affect the **backend web
  client**. The POS cashier UI is themed and re-shelled by the
  [la_recaida_branding addon](../la_recaida_branding_addon.md) inside the POS bundle; the
  class names look similar (`.o_*`) but the patches are unrelated.
* KDS screens are served by their own controller in the
  [KDS addon](../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md).
* Dark-mode switching is owned by [web_dark_mode](../web_dark_mode_addon.md); this slice
  only *ships* the `.dark.scss` files it consumes.

---

## Extension Guide

### Add an extra item to the apps grid toolbar

`web_responsive.AppsMenu` exposes two slots: `search_bar` (rendered above the grid) and the
default slot (the tiles). Call `AppsMenu` from an inherited
`web.NavBar.AppsMenu` template and fill the slot — no JS change is needed.

### Add a new navbar entry point

Trigger `APP_MENU:OPEN_APP_MENU` (the `NavBar.openAppMenu()` contract) or
`APP_MENU:TOGGLE_SIDEBAR` (opens the mobile sidebar) on `env.bus`. Do not call
`_openAppMenuSidebar` directly: the mobile button relies on the bus round-trip so that it
also works while the sidebar is closed.

### Add a new app-menu theme

Themes are a `res.users` selection (`apps_menu_theme`) consumed by
`AppsMenu.theme`. Add the value to the field and a
`.o_grid_apps_menu[data-theme="<name>"]` CSS-variable block in `apps_menu.scss`
(+ `.dark.scss` variant). Full steps: see
[web_responsive_user_preferences.md](web_responsive_user_preferences.md).

### Rename DOM hooks safely

If you rename `.o-app-menu-list`, `.o_app` or `.o_grid_apps_menu__button`, update **all**
of: `apps_menu.xml`, `apps_menu.scss`, `apps_menu.dark.scss`, `menu_*_searchbar/*.xml`
(the `has-results` sibling rule), `static/tests/apps_menu.test.js` and
`clickbot/clickbot.esm.js`. A mismatch silently breaks tours and search-result hiding
rather than throwing.

### Upgrading Odoo

Three patches deliberately do **not** call `super`: `WebClient._loadDefaultApp` (only in
the redirect branch), `ControlPanel.onScrollThrottled` and `FormRenderer.hasFile`. Re-read
those methods after each `@web` upgrade.

---

## Testing

* **HOOT unit tests** — `extra-addons/web_responsive/static/tests/apps_menu.test.js`,
  bundled through `web.assets_unit_tests`. The file imports
  `@web_responsive/components/apps_menu/apps_menu.esm` for its side effects, calls
  `defineMailModels()` (because the addon depends on `mail`), patches `session.apps_menu`
  to `{search_type: "canonical", theme: "milk"}` and asserts:
  * exactly one `.o_grid_apps_menu button.o_grid_apps_menu__button`,
  * open/close toggling (`.o-app-menu-list` count 1 → 0),
  * the `active` class following `menu.setCurrentMenu(...)`,
  * the presence of `.app-menu-container .search-input`.
* **Manual / end-to-end** — the QA Playwright suite declared in `qa/package.json`
  (`npm run test:screens`) exercises the real backend UI, including the apps menu and the
  preferences dialog. See
  [the repository tooling page](../../Engineering,_deployment,_recovery,_and_data_lifecycle/repository_tooling_and_config.md).

Every exported patch in this slice returns or exposes an `unpatch*` value
(`unpatchControlPanel`, `unpatchFileViewer`, `unpatchDisableFilePreview`) so tests can
restore the core behaviour.

---

## Related Pages

* [../web_responsive_addon.md](../web_responsive_addon.md) — addon overview, dependency and asset bundle map
* [web_responsive_user_preferences.md](web_responsive_user_preferences.md) — `res.users` preferences, `session.apps_menu`, the preferences dialog
* [web_responsive_menu_search.md](web_responsive_menu_search.md) — the four search bars, `Fuse`, the command-palette patch
* [../web_dark_mode_addon.md](../web_dark_mode_addon.md) — dark-mode user settings and the dark asset bundle
* [../la_recaida_branding_addon.md](../la_recaida_branding_addon.md) — POS branding/shell that complements this backend chrome
* [../../Engineering,_deployment,_recovery,_and_data_lifecycle/repository_tooling_and_config.md](../../Engineering,_deployment,_recovery,_and_data_lifecycle/repository_tooling_and_config.md) — QA tooling and repository configuration
