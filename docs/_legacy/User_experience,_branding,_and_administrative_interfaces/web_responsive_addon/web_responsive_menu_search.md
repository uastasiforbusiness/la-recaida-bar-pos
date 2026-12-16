# Web Responsive — Apps Menu Search

## Introduction

This page documents the **app-menu search subsystem** of the `web_responsive` Odoo addon
(`extra-addons/web_responsive`): the search box that appears inside the full-screen apps
menu, its three alternative search implementations, the bundled **Fuse.js** fuzzy matcher,
and the small patch that makes Odoo's own **command palette** usable on phones.

The subsystem is *pluggable*: every user picks one of three search strategies in his
preferences (`canonical`, `fuse`, `command_palette`), the choice travels to the browser in
the `session_info()` payload, and a thin dispatcher component (`AppsMenuSearchBar`) renders
exactly one of three concrete search bars.

Everything here is **client-side only** (OWL components, XML templates, SCSS, plus one
vendored library). It is loaded by the `web.assets_backend` bundle declared in
`extra-addons/web_responsive/__manifest__.py`; there is no model, controller, cron or
security rule involved.

Related pages:

| Concern | Page |
| --- | --- |
| The apps grid, navbar patches and menu normalisation helpers that host the search bar | [web_responsive_apps_menu.md](web_responsive_apps_menu.md) |
| `res.users.apps_menu_search_type` field, preferences form, `session_info()` contract | [web_responsive_user_preferences.md](web_responsive_user_preferences.md) |
| Addon-level overview and asset bundle map | [../web_responsive_addon.md](../web_responsive_addon.md) |
| Module map of the whole UX/branding domain | [../../User_experience,_branding,_and_administrative_interfaces.md](../../User_experience,_branding,_and_administrative_interfaces.md) |
| Dark-mode asset bundle that re-styles the search results | [../web_dark_mode_addon.md](../web_dark_mode_addon.md) |

---

## Component Inventory

| Component / export | File | Kind | Responsibility |
| --- | --- | --- | --- |
| `AppsMenuSearchBar` | `static/src/components/menu_searchbar/searchbar.esm.js` | OWL component (dispatcher) | Reads `session.apps_menu.search_type` and instantiates the matching search bar |
| `AppsMenuCanonicalSearchBar` | `static/src/components/menu_canonical_searchbar/searchbar.esm.js` | OWL component | Default search: Odoo `fuzzyLookup` over app names + flattened sub-menus, with full keyboard navigation |
| `AppsMenuFuseSearchBar` | `static/src/components/menu_fuse_searchbar/searchbar.esm.js` | OWL component (subclass) | Same UI, but matching is delegated to the bundled Fuse.js index |
| `AppsMenuOdooSearchBar` | `static/src/components/menu_odoo_searchbar/searchbar.esm.js` | OWL component | Delegates everything to Odoo's command palette, pre-filled with `/` + the typed text |
| `BitapSearch` / global `Fuse` | `static/src/lib/fuse/fuse.basic.js` (`fuse.basic.min.js` is the bundled twin) | Vendored library | Fuse.js 7.0.0 "basic" build (Bitap fuzzy search, Apache-2.0) |
| *(patch, no template)* | `static/src/components/command_palette/main.esm.js` | `CommandPalette` patch | Makes the command palette full-screen on small viewports |

Companion assets required to understand the behaviour (not core components):
`menu_searchbar/searchbar.xml`, `menu_canonical_searchbar/searchbar.xml` + `searchbar.scss`,
`menu_fuse_searchbar/searchbar.xml`, `menu_odoo_searchbar/searchbar.xml`,
`command_palette/main.xml` + `main.scss`, and the SCSS variables in
`static/src/legacy/scss/primary_variable.scss` (`$app-menu-*`).

---

## Architecture

```mermaid
flowchart TB
    subgraph Server["Odoo server (Python)"]
        RU["res.users<br/>apps_menu_search_type"]
        IHTTP["ir.http.session_info()"]
    end

    subgraph Assets["web.assets_backend bundle"]
        FUSE["lib/fuse/fuse.basic.min.js<br/>global Fuse (UMD)"]
        SB["menu_searchbar<br/>AppsMenuSearchBar"]
        CAN["menu_canonical_searchbar<br/>AppsMenuCanonicalSearchBar"]
        FSB["menu_fuse_searchbar<br/>AppsMenuFuseSearchBar"]
        ODOO["menu_odoo_searchbar<br/>AppsMenuOdooSearchBar"]
        CPT["command_palette/main.esm.js<br/>CommandPalette patch"]
    end

    subgraph Core["Odoo core services (@web)"]
        MENU["menu service<br/>getApps / getMenuAsTree"]
        CMD["command service<br/>openMainPalette"]
        FZL["fuzzyLookup, debounce,<br/>scrollTo, escapeRegExp"]
        CPP["CommandPalette (core) / UI service"]
    end

    AM["AppsMenu (t-call-slot search_bar)"]

    RU --> IHTTP
    IHTTP -->|"session.apps_menu.search_type"| SB
    AM --> SB
    SB -->|"canonical"| CAN
    SB -->|"fuse"| FSB
    SB -->|"command_palette"| ODOO
    FSB -->|"extends"| CAN
    FSB --> FUSE
    CAN --> MENU
    CAN --> FZL
    ODOO --> CMD
    CPT --> CPP
```

### Why a dispatcher?

`AppsMenuSearchBar` is intentionally tiny — it only resolves the user preference and lets
the template (`menu_searchbar/searchbar.xml`) branch:

```xml
<AppsMenuCanonicalSearchBar t-if="this.searchType==='canonical'" />
<AppsMenuOdooSearchBar      t-if="this.searchType==='command_palette'" />
<AppsMenuFuseSearchBar      t-if="this.searchType==='fuse'" />
```

Because the branch happens at *render* time, an unknown/absent value falls back to
`canonical` (`session.apps_menu.search_type || "canonical"`), so the apps menu never
renders without a search input.

### Configuration path

```mermaid
sequenceDiagram
    participant U as "User"
    participant P as "AppsMenuPreferences (systray)"
    participant A as "ir.actions.act_window"
    participant DB as "res.users"
    participant S as "ir.http.session_info()"
    participant W as "Web client session"

    U->>P: click palette button
    P->>A: loadAction(res_users_view_form_apps_menu_preferences_action)
    A-->>P: res.users form (res_id = current user)
    U->>DB: set apps_menu_search_type
    P->>P: onClose -> doAction("reload_context")
    DB->>S: read apps_menu_search_type / apps_menu_theme
    S-->>W: {"apps_menu": {"search_type": ..., "theme": ...}}
    W->>W: AppsMenuSearchBar picks the component
```

The field, the preferences form, the action record
(`web_responsive.res_users_view_form_apps_menu_preferences_action`) and the systray
registration (`registry.category("systray").add("AppMenuTheme", ..., {sequence: 100})`)
are documented in [web_responsive_user_preferences.md](web_responsive_user_preferences.md).
The preference UI advertises the three modes with a help table:

| Mode | Documented meaning in `views/res_users_views.xml` |
| --- | --- |
| `canonical` | "uses a standard algorithm" |
| `fuse` | "a new search algorithm is used" |
| `command_palette` | "the standard odoo search tool" |

---

## The canonical search bar

`AppsMenuCanonicalSearchBar` is the reference implementation; the Fuse variant subclasses
it, so its lifecycle, state shape, keyboard handling and highlighting are shared.

### State and lifecycle

| Member | Type | Purpose |
| --- | --- | --- |
| `state` | `proxy({rootItems, subItems, offset, hasResults})` | Rendered results, keyboard cursor, and the "search is active" flag |
| `searchBarInputRef` / `searchBarInput` | `signal.ref()` + `useAutofocus({ref})` | Focus the input when the apps menu opens |
| `searchItemsRef` | `signal.ref()` | Root element of the result list, used for scrolling and Enter activation |
| `_searchMenus` | `debounce(fn, 200)` | Debounces input events by 200 ms |
| `menuService` | `useService("menu")` | Source of the app list and the menu tree |
| `rootMenuItems` / `subMenuItems` | arrays | **Snapshots** built once in `setup()` |
| `onWillPatch` / `onPatched` | hooks | `_computeResultOffset` before render, `_scrollToHighlight` after render |

Because the input is only mounted while `AppsMenu.state.open` is true, the menu snapshot is
rebuilt every time the apps grid is opened.

### Item collection

```mermaid
flowchart LR
    A["menu.getApps()"] --> B["collectRootMenuItems<br/>(isRootMenu: actionID && appID === id)"]
    B --> C["rootMenuItems<br/>webIconData + displayName normalised"]
    A --> D["menu.getMenuAsTree(app.id)"]
    D --> E["collectSubMenuItems (recursive)<br/>displayName = 'Parent / Child'"]
    E --> F["subMenuItems"]
    C --> G["paths built inside _searchMenus"]
    F --> G
```

* `collectRootMenuItems` / `collectSubMenuItems` live in
  `static/src/components/apps_menu_tools.esm.js` and are shared with the apps grid — see
  [web_responsive_apps_menu.md](web_responsive_apps_menu.md) for their full contract.
* Sub-menu entries are flattened with a `"Parent / Child"` display name so that a query on
  the parent app also matches its children.
* Cloning (`Object.assign({}, menu)`) guarantees the menu service cache is never mutated
  when `path`, `displayName` or `webIconData` are written.

### Path resolution

`_searchMenus()` builds the URL of every candidate before matching:

| Menu shape | Resulting `path` |
| --- | --- |
| Root with `actionPath` (concrete action) | `/odoo/<actionPath>` |
| Root that is a module | `/odoo/action-<actionID>` |
| Sub-menu whose root has `actionPath` | `/odoo/<root.actionPath>/action-<actionID>` |
| Sub-menu whose root has no `actionPath` | `/odoo/action-<actionID>` |

Sub-menu → root association is done by comparing `appID`s, so the loop is
`O(subItems × rootItems)`. It runs on **every** search request (after debouncing), which is
the main cost centre of this component for tenants with very large menu trees.

### Input pipeline

```mermaid
sequenceDiagram
    participant K as "keyboard / IME"
    participant I as "searchBarInput"
    participant C as "AppsMenuCanonicalSearchBar"
    participant F as "fuzzyLookup (@web)"
    participant L as "result list (.search-list)"

    K->>I: input event
    I->>C: _searchMenus (debounced 200 ms)
    C->>C: read inputValue, set hasResults = query !== ""
    alt query empty
        C-->>C: clear rootItems / subItems
    else query present
        C->>C: (re)build path on roots and sub-menus
        C->>F: fuzzyLookup(query, rootMenuItems, displayName)
        C->>F: fuzzyLookup(query, subMenuItems, displayName)
        F-->>C: rootItems, subItems
    end
    C->>L: re-render (onWillPatch: wrap offset, onPatched: scrollTo highlight)
```

### Keyboard model

`_onKeyDown` implements the navigation contract:

| Key | Behaviour |
| --- | --- |
| `Tab` / `Shift+Tab` | Move the cursor down / up (same as arrows) |
| `ArrowDown` / `ArrowUp` | Move the cursor down / up |
| `Home` / `End` | Jump to first / last result |
| `Enter` | Click `.highlight > .search-item__link` (navigates to the menu) |
| `Escape` | If the input has text → clear query and results; otherwise emit `ACTION_MANAGER:UI-UPDATED` (closes the apps menu) |

Details worth knowing:

* Navigation is **wrapping**: `_computeResultOffset` runs in `onWillPatch`, turning
  `offset < 0` into `total + offset` and `offset >= total` into `offset - total`.
* The cursor is a single integer (`state.offset`) over the *concatenated* list: root items
  first, then sub-items shifted by `rootItems.length` (see `highlighted(index, isSubMenu)`).
* `_scrollToHighlight` keeps the active row visible inside the scrollable result list
  (`scrollTo(activeElement, {scrollable: element})`).
* When no result exists, the template renders `Nothing to show` and `Enter` is a no-op
  (`hasItemsToDisplay` is false).

### Match highlighting

`_splitName(name)` splits the display name with
`new RegExp("(" + escapeRegExp(inputValue) + ")", "ig")`; the template then renders
`<b>` for the odd indexes, producing the classic in-place match bolding. Empty names and
empty queries short-circuit to `[name]`.

---

## The Fuse (fuzzy) search bar

`AppsMenuFuseSearchBar extends AppsMenuCanonicalSearchBar` and changes exactly two things:

1. **Index construction** (in `setup`, after `super.setup()`):

   ```js
   this.fuseOptions = {keys: ["displayName"], threshold: 0.43};
   this.rootMenuItems = new Fuse(this.getRootMenuItems(), this.fuseOptions);
   this.subMenuItems = new Fuse(this.getSubMenuItems(), this.fuseOptions);
   ```

2. **Search execution** — `_searchMenus()` is replaced by a call to
   `Fuse#search(query)`, which returns result **wrappers** (`{item, refIndex, score}`)
   instead of raw menus.

Because the class fields `rootMenuItems` / `subMenuItems` are overwritten with Fuse
instances, the canonical path-building loop is bypassed.

### Template inheritance

`menu_fuse_searchbar/searchbar.xml` inherits
`web_responsive.AppsMenuCanonicalSearchBar` with `t-inherit-mode="primary"` and rewrites
only the two `t-foreach` blocks:

| XPath | Change |
| --- | --- |
| `//t[@t-foreach='this.state.rootItems']` | `t-as="result"`, `t-key="result.item.xmlid"` |
| `.../li` (before) | `<t t-set="menu" t-value="result.item" />` |
| `.../li` (`t-attf-class`) | `search-item {{this.highlighted(result_index)}}` |
| `//t[@t-foreach='this.state.subItems']` | same trio, with `highlighted(result_index, true)` |

This is why Fuse results still render icons, names, match bolding and keyboard highlighting
identically to the canonical bar.

### Caveats

* `t-key="result.item.xmlid"` assumes every menu record carries an `xmlid`. Menus created
  without one (or synthetic menus injected by tests/third-party addons) collapse onto the
  same key.
* The subclass does **not** rebuild `menu.path` before rendering, so the
  `t-att-href="menu.path"` inherited from the canonical template only resolves if the menu
  object already exposes a `path`. If you rely on `fuse` mode in production, verify that
  clicking a result navigates; otherwise either select `canonical`, or build the paths in a
  local override of `_searchMenus`.
* The Fuse index is a **snapshot**; menus created while the apps grid is open are not
  searchable until it is reopened.

### Bundled library

`static/src/lib/fuse/fuse.basic.js` (and the minified twin `fuse.basic.min.js`, which is
the file actually registered in the manifest) is **Fuse.js v7.0.0** — "Lightweight
fuzzy-search", Apache-2.0, © Kiro Risk. The *basic* build:

* ships the **Bitap** searcher only (`BitapSearch`), i.e. no extended (`$and`, `$or`, `!`, `^`)
  and no logical query syntax — `_searchLogical` and `useExtendedSearch` throw in this build;
* exposes a UMD global `Fuse` (the manifest loads it before every component file), which is
  why `menu_fuse_searchbar/searchbar.esm.js` references the bare global;
* chunks patterns longer than `MAX_BITS = 32` characters, scoring the average of the chunks;
* supports `keys`, `threshold`, `distance`, `location`, `ignoreLocation`,
  `includeScore`, `includeMatches`, `minMatchCharLength`, `shouldSort`, `limit`.

Only `keys: ["displayName"]` and `threshold: 0.43` are configured by `web_responsive`; the
rest of the defaults (`location: 0`, `distance: 100`, `shouldSort: true`) apply.

---

## The Odoo command-palette search bar

`AppsMenuOdooSearchBar` (mode `command_palette`) renders the same `.search-container`
chrome but **never searches locally**. Typing or clicking immediately hands over to Odoo's
command palette:

```js
_onSearchInput() { if (this.inputValue) { this._openSearchMenu(this.inputValue); this.inputValue = ""; } }
_openSearchMenu(value) { this.command.openMainPalette({searchValue: value ? `/${value}` : "/"}, null); }
```

* The leading `/` is Odoo's "menus" command prefix, so the palette opens pre-filtered on
  menu entries.
* The input is cleared after hand-off, so returning to the apps menu shows an empty box.
* The `inputValue` **setter** writes directly to the DOM element
  (`el.value = value`) because the input is uncontrolled.

### Command palette patch

`static/src/components/command_palette/main.esm.js` patches the core `CommandPalette`
prototype:

| Member | Effect |
| --- | --- |
| `setup()` | Adds `this.ui = proxy(useService("ui"))` |
| `get small()` | `this.ui.size < 2` — true on phone-sized viewports |
| `get contentClass()` | `o_command_palette` plus `mt-5` only when **not** small |

The matching stylesheet (`command_palette/main.scss`) then makes the palette full-height
(`100dvh`) with a pinned search box and a visible exit button below the `sm` breakpoint,
which is the piece that makes `command_palette` mode usable on a phone. The patch returns
`unpatchCommandPalette`, so tests or downstream addons can restore the core behaviour.

---

## Styles and theming

`menu_canonical_searchbar/searchbar.scss` owns the layout of all three modes (they share
the `.search-container` markup):

* `.search-list` scrolls internally (`max-height: calc(100dvh - navbar - 5.25rem)`), keeping
  the input pinned above the results;
* `.search-item.highlight` / `:hover` use `$app-menu-item-highlight` and
  `$app-menu-box-shadow-highlight`;
* the empty-state `.empty-search-item` uses `var(--apps-menu-empty-search-color)`, defined
  per apps-menu theme (`milk` / `community`);
* `apps_menu/apps_menu.scss` hides the app grid while searching:
  `.has-results ~ .o-app-menu-list { display: none; }` — the `has-results` class is added by
  the search bar (`t-att-class="{'has-results': this.state.hasResults}"`).

The `milk` / `community` theme switch itself belongs to
[web_responsive_user_preferences.md](web_responsive_user_preferences.md) and
[web_responsive_apps_menu.md](web_responsive_apps_menu.md); the SCSS variables live in
`static/src/legacy/scss/primary_variable.scss`. `*.dark.scss` files are excluded from
`web.assets_backend` and loaded by `web.assets_web_dark` (see
[../web_dark_mode_addon.md](../web_dark_mode_addon.md)).

---

## Testing

* **Unit / component tests**: `static/tests/apps_menu.test.js` runs under Odoo's Hoot
  runner via the `web.assets_unit_tests` bundle declared in the manifest. It patches
  `session.apps_menu` to `{search_type: "canonical", theme: "milk"}`, defines two fake
  menus, mounts `NavBar`, and asserts (among others) `"has a search input"`:
  `.app-menu-container .search-input` has count 1. The `mail` models must be mocked
  (`defineMailModels()`) because the addon depends on `mail`.
* **Manual / interactive QA**: the Playwright suite in `qa/package.json`
  (`npm test` → `playwright test`) targets the La Recaída POS flows
  (`test:kds`, `test:inventario`, `test:personal`, `test:dividir`, `test:reembolso`,
  `test:writes`), not the backend apps-menu search. Backend menu-search regressions should
  therefore be covered by the Hoot tests above or by `scripts/ui_check.sh`.

---

## Configuration matrix

| `res.users.apps_menu_search_type` | Component rendered | Matching engine | Where results come from | Notes |
| --- | --- | --- | --- | --- |
| `canonical` *(default)* | `AppsMenuCanonicalSearchBar` | `fuzzyLookup` on `displayName` | Local snapshot of `menu.getApps()` + `getMenuAsTree()` | Fully keyboard-driven, click-outlet free |
| `fuse` | `AppsMenuFuseSearchBar` | Fuse.js 7.0.0 Bitap, `threshold 0.43` | Local snapshot, indexed once per open | Tolerant of typos; inherits the canonical template |
| `command_palette` | `AppsMenuOdooSearchBar` | Odoo command palette | Odoo core command providers | Opens the palette with `/` + query; full-screen on phones |

---

## Dependencies and cross-module impact

| Direction | Dependency | Notes |
| --- | --- | --- |
| Depends on | `web` | `menu` service, `command` service, `fuzzyLookup`, `debounce`, `scrollTo`, `useAutofocus`, `CommandPalette` prototype |
| Depends on | `mail` | Addon-level dependency; its systray/chatter patches share the same navbar (tests must mock mail models) |
| Depends on | Fuse.js 7.0.0 (vendored, Apache-2.0) | `static/src/lib/fuse/` — no npm/pip dependency |
| Depended on by | `la_recaida_branding`, `la_recaida_pos_admin` (backend screens) | They inherit the responsive chrome but do not touch the menu search |
| Excluded | `web_enterprise` | The manifest declares `"excludes": ["web_enterprise"]`; the whole addon is community-only |
