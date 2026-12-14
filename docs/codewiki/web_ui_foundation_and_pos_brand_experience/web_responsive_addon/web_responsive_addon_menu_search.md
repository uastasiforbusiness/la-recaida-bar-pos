# Menu Search (`web_responsive` – Pluggable Apps-Menu Search Box)

## Introduction

The **Menu Search** sub-module is the search box rendered at the top of the full-screen
[Apps Menu](web_responsive_addon_apps_menu.md) grid of the
[`web_responsive`](../web_responsive_addon.md) addon. It lets a user type a menu name and jump straight to any
application or sub-menu entry, without expanding the grid and clicking through tiles.

Its distinguishing trait is that the **matching strategy is pluggable and per-user selectable**. Three
implementations ship with the addon, and a fourth "virtual" strategy delegates the whole interaction to Odoo's
command palette:

| Strategy id (`res.users.apps_menu_search_type`) | OWL component | Matching engine |
| --- | --- | --- |
| `canonical` *(default)* | `AppsMenuCanonicalSearchBar` | Odoo core `fuzzyLookup` (`@web/core/utils/search`) |
| `fuse` | `AppsMenuFuseSearchBar` | Bundled **Fuse.js v7.0.0** (Bitap fuzzy search), loaded as the global `Fuse` |
| `command_palette` | `AppsMenuOdooSearchBar` | Odoo core `command` service (main command palette) |

A thin dispatcher component, `AppsMenuSearchBar`, reads the user's choice from the session and renders exactly one
of those three components.

> **Scope note** — this page documents only the *search* pieces. The grid itself (`AppsMenu`, `AppMenuItem`,
> `AppsMenuPreferences`) is documented in [Apps Menu](web_responsive_addon_apps_menu.md); the `res.users` fields and
> the `ir.http` session payload are documented in
> [Backend Preferences](web_responsive_addon_backend_preferences.md); all other `web_responsive` front-end patches
> are documented in [UI Patches](web_responsive_addon_ui_patches.md).

---

## Position in the module tree

```mermaid
flowchart TD
    WEBUI["web_ui_foundation_and_pos_brand_experience"]
    WR["web_responsive addon"]
    WEBUI --> WR
    WR --> PREF["Backend Preferences"]
    WR --> MENU["Apps Menu"]
    WR --> SRCH["Menu Search (this page)"]
    WR --> UIP["UI Patches"]
    WR --> DARK["web_dark_mode addon"]

    SRCH --> DISP["menu_searchbar: AppsMenuSearchBar"]
    SRCH --> CANON["menu_canonical_searchbar: AppsMenuCanonicalSearchBar"]
    SRCH --> FUSE["menu_fuse_searchbar: AppsMenuFuseSearchBar"]
    SRCH --> ODOO["menu_odoo_searchbar: AppsMenuOdooSearchBar"]
    SRCH --> LIB["lib/fuse: fuse.basic.js (BitapSearch)"]

    DISP -->|"search_type === 'canonical'"| CANON
    DISP -->|"search_type === 'fuse'"| FUSE
    DISP -->|"search_type === 'command_palette'"| ODOO
    FUSE -->|"extends"| CANON
    FUSE -->|"new Fuse(array, options)"| LIB
    CANON -->|"imports helpers"| TOOLS["apps_menu_tools.esm.js"]
    MENU -->|"search_bar slot"| DISP
    MENU -->|"shares apps_menu_tools helpers"| TOOLS
    PREF -->|"apps_menu_search_type field -> session.apps_menu"| DISP
    ODOO -->|"command.openMainPalette()"| UIP
```

---

## Architecture

### Component graph

```mermaid
flowchart LR
    subgraph OEM["Odoo core"]
        SESSION["@web/session (session.apps_menu)"]
        MENUSVC["menu service (getApps, getMenuAsTree)"]
        FUZZY["fuzzyLookup (@web/core/utils/search)"]
        CMDSVC["command service"]
        TIMING["debounce (@web/core/utils/timing)"]
        SCROLL["scrollTo (@web/core/utils/scrolling)"]
        BUS["env.bus"]
    end

    subgraph WR["web_responsive menu search"]
        BAR["AppsMenuSearchBar"]
        CAN["AppsMenuCanonicalSearchBar"]
        FUS["AppsMenuFuseSearchBar"]
        ODO["AppsMenuOdooSearchBar"]
        TOOLS["apps_menu_tools"]
        FUSEJS["Fuse (global, fuse.basic.min.js)"]
    end

    SESSION -->|"search_type"| BAR
    BAR -->|"renders one"| CAN
    BAR -->|"renders one"| FUS
    BAR -->|"renders one"| ODO
    CAN --> MENUSVC
    CAN --> FUZZY
    CAN --> TIMING
    CAN --> SCROLL
    CAN --> TOOLS
    CAN -->|"Escape with empty input"| BUS
    FUS -->|"prototype chain"| CAN
    FUS --> FUSEJS
    ODO --> CMDSVC
```

The three concrete search bars all live inside the `search_bar` OWL slot of the apps-menu panel, so they are
mounted/destroyed whenever the grid opens or closes. `useAutofocus` puts the caret in the input as soon as the
panel appears, which is what makes "open apps menu, type, press Enter" a keyboard-only workflow.

### Search data flow

```mermaid
flowchart TD
    APPS["menuService.getApps()"] --> ROOT["collectRootMenuItems reducer"]
    ROOT --> ROOTCOPY["copies with displayName + webIconData"]
    APPS --> TREE["menuService.getMenuAsTree(app.id)"]
    TREE --> SUB["collectSubMenuItems (recursive childrenTree)"]
    SUB --> SUBCOPY["non-root menus with actionID, displayName = Parent / Child"]

    ROOTCOPY --> SEARCH
    SUBCOPY --> SEARCH
    SEARCH["search strategy: fuzzyLookup or Fuse.search"] --> STATE["OWL proxy state: rootItems, subItems, offset, hasResults"]
    STATE --> TPL["template renders ul.search-list"]
    TPL --> LINK["a.search-item__link href = menu.path"]
    LINK --> NAV["browser navigation to /odoo/... action URL"]
```

Both strategies read the *same* normalised menu collections, so a menu that is displayed as a tile in the grid is
searchable with the same label. The helper functions (`collectRootMenuItems`, `collectSubMenuItems`,
`updateMenuDisplayName`, `isRootMenu`, `updateMenuWebIconData`) are documented in detail on the
[Apps Menu](web_responsive_addon_apps_menu.md) page — this module only *consumes* them.

### Item shape consumed by the search bars

| Field | Origin | Used for |
| --- | --- | --- |
| `id` | menu service | `t-key` on canonical results, `data-menu-id` |
| `name` | menu service | `title` attribute (tooltip) |
| `displayName` | `updateMenuDisplayName` / `collectSubMenuItems` | the searched field (`searchField = item => item.displayName`) and the highlighted label |
| `xmlid` | menu service | `t-key` in the Fuse template (`result.item.xmlid`) |
| `appID` | menu service | pairing a sub-menu with its root app when building URLs |
| `actionID` | menu service | URL fragment `action-<id>`, `data-action-id` |
| `actionPath` | menu service | URL fragment when the root app exposes one |
| `webIconData` | `getWebIconData` | `img.search-item__image` for root results only |
| `childrenTree` | menu service | recursive traversal for sub-menus |
| `path` | **computed at search time** | `href` of the result anchor (see [URL construction](#url-construction)) |

---

## `AppsMenuSearchBar` — the dispatcher

`extra-addons/web_responsive/static/src/components/menu_searchbar/searchbar.esm.js`

The component is deliberately minimal: its whole job is to pick a strategy once at `setup()` time from the session.

```javascript
this.searchType = session.apps_menu.search_type || "canonical";
```

* The fallback `|| "canonical"` protects against older/absent session payloads (e.g. a cached JS bundle talking to
  a backend that does not yet send `apps_menu`), degrading gracefully to the dependency-free strategy.
* Because the value is read **once in `setup()`**, changing the preference in the
  [preferences dialog](web_responsive_addon_backend_preferences.md) requires the `reload_context` action performed by
  `AppsMenuPreferences` — that reload repopulates `session.apps_menu` and re-mounts the panel with the new strategy.
* It registers the three strategy components through `Object.assign(AppsMenuSearchBar, {template, components})`
  (the OWL 1-style static assignment still supported by the asset loader) rather than as class fields.

Template `web_responsive.AppsMenuSearchBar` (`menu_searchbar/searchbar.xml`) is a three-branch `t-if`:

| Branch | Rendered component |
| --- | --- |
| `this.searchType === 'canonical'` | `<AppsMenuCanonicalSearchBar />` |
| `this.searchType === 'command_palette'` | `<AppsMenuOdooSearchBar />` |
| `this.searchType === 'fuse'` | `<AppsMenuFuseSearchBar />` |

> Any value outside the three known ids renders **no** search box at all — the branches are mutually exclusive and
> there is no `t-else`. When adding an option to `res.users.apps_menu_search_type`, the template must be extended
> too (see [Extending the module](#extending-adding-a-search-strategy)).

---

## `AppsMenuCanonicalSearchBar` — base implementation

`extra-addons/web_responsive/static/src/components/menu_canonical_searchbar/searchbar.esm.js`

This is the richest component and also the **base class** of the Fuse variant: it owns the state, the keyboard
model, the highlight bookkeeping and the URL construction.

### State and setup

| Member | Type | Purpose |
| --- | --- | --- |
| `props` | `useProps({})` | No props; the box is self-contained inside the apps menu. |
| `state` | `proxy({rootItems, subItems, offset, hasResults})` | Reactive search result sets and the keyboard cursor. |
| `searchBarInputRef` / `searchBarInput` | `signal.ref()` + `useAutofocus` | Focused `<input>`; `this.searchBarInput()` returns the DOM element. |
| `searchItemsRef` | `signal.ref()` | The `<ul class="search-list">` element used for keyboard scrolling. |
| `menuService` | `useService("menu")` | Source of the menu tree. |
| `rootMenuItems` | array | Root apps, computed **once** in `setup()` via `getRootMenuItems()`. |
| `subMenuItems` | array | Flattened sub-menus, computed **once** in `setup()` via `getSubMenuItems()`. |
| `_searchMenus` | `debounce(method, 200)` | Input handler, throttled to 200 ms. |

Two lifecycle hooks are registered:

* `onWillPatch(() => this._computeResultOffset())` — normalises `state.offset` **before** the DOM is patched, so the
  render never sees an out-of-range cursor.
* `onPatched(() => this._scrollToHighlight())` — after the DOM update, scrolls the highlighted row into view inside
  the results list (`scrollTo(activeElement, {scrollable: element})`).

> **Debounce and inheritance** — the debounce wrapper is installed inside the *base* `setup()`, but it captures
> `this._searchMenus` **as resolved on the actual instance**. When `AppsMenuFuseSearchBar.setup()` calls
> `super.setup()`, `this._searchMenus` already resolves to the Fuse override, so the Fuse strategy inherits the same
> 200 ms debounce automatically. Any new subclass that overrides `_searchMenus` gets the debounce for free, but must
> not re-assign the wrapper.

### Computed getters

| Getter | Behaviour |
| --- | --- |
| `inputValue` | Reads the live DOM value of the input (returns `""` if the ref is not yet resolved). The component intentionally keeps the query out of OWL state so typing never triggers a re-render by itself. |
| `totalItemsCount` | `rootItems.length + subItems.length`. |
| `hasItemsToDisplay` | `totalItemsCount > 0`; drives the results `<ul>` vs. the "Nothing to show" placeholder. |
| `highlighted(index, isSubMenu)` | Returns the CSS class `"highlight"` when the item is under the keyboard cursor. For sub-menus it offsets the index by `rootItems.length` so a single `offset` cursor spans both lists. |

### `_searchMenus()` — the canonical matching routine

```mermaid
flowchart TD
    START["_searchMenus() (debounced 200ms)"] --> Q["query = inputValue"]
    Q --> EMPTY{"query === '' ?"}
    EMPTY -->|"yes"| CLEAR["hasResults = false, rootItems = [], subItems = []"]
    EMPTY -->|"no"| HAS["hasResults = true"]
    HAS --> P1["for each root item: path = /odoo/ plus actionPath, else /odoo/action- plus actionID"]
    P1 --> P2["for each sub item: find matching root by appID"]
    P2 --> P3{"root has actionPath?"}
    P3 -->|"yes"| P4["path = /odoo/ plus actionPath plus /action- plus actionID"]
    P3 -->|"no"| P5["path = /odoo/action- plus actionID"]
    P4 --> MATCH
    P5 --> MATCH["fuzzyLookup(query, items, item => item.displayName)"]
    MATCH --> DONE["state.rootItems / state.subItems updated"]
    CLEAR --> DONE
```

Notes:

* The path computation is a **fallback-independent pre-pass** executed on every keystroke; it mutates the cached
  `rootMenuItems`/`subMenuItems` arrays in place. This is cheap (arrays are built once) but means `menu.path` only
  exists *after* a search has run — see [URL construction](#url-construction).
* `hasResults` means "the user typed something", **not** "a match was found". The template therefore shows the
  `.empty-search-item` placeholder whenever `!hasItemsToDisplay && inputValue`.
* `fuzzyLookup` comes from Odoo core and is accent/case-insensitive word-based matching, without any bundled
  dependency — that is why `canonical` is the safe default.

### `getRootMenuItems()` / `getSubMenuItems()` — menu collection

```javascript
getRootMenuItems() {
    return this.menuService.getApps().reduce(collectRootMenuItems, []);
}

getSubMenuItems() {
    const response = [];
    for (const menu of this.menuService.getApps()) {
        const menuTree = this.menuService.getMenuAsTree(menu.id);
        collectSubMenuItems(response, null, menuTree);
    }
    return response;
}
```

* Root items come from the flat `getApps()` list reduced through `collectRootMenuItems` (keeps only entries where
  `actionID && appID === id`).
* Sub-menu items require one `getMenuAsTree(appId)` call **per application**, then a recursive walk of
  `childrenTree`. `collectSubMenuItems` prefixes each label as `"Parent / Child"` and keeps only nodes with an
  `actionID` that are *not* root menus — so the searched text includes the parent app name, which is what makes
  "Sales / Orders" findable by typing "sales".
* Both collections are built once in `setup()`; the menu tree is not re-fetched while the panel stays open.

### Keyboard model

`_onKeyDown(ev)` is bound with `t-on-keydown` on the `<input>` and implements a self-contained "listbox" contract
(`tabindex="-1"` on the links plus `preventDefault()` keep the browser from moving focus):

| Key | Effect |
| --- | --- |
| `ArrowDown` / `Tab` | `state.offset++` |
| `ArrowUp` / `Shift+Tab` | `state.offset--` |
| `Home` | `state.offset = 0` |
| `End` | `state.offset = totalItemsCount - 1` |
| `Enter` | Clicks `.highlight > .search-item__link` (or warns `"Highlighted search item is not found"`) |
| `Escape` (input not empty) | Clears the input, empties both result lists, `hasResults = false` |
| `Escape` (input empty) | `env.bus.trigger("ACTION_MANAGER:UI-UPDATED")` → the apps menu closes (see [Apps Menu](web_responsive_addon_apps_menu.md)) |

Navigation keys are ignored (no `preventDefault`) while `searchItemsRef()` is unresolved, i.e. while the result list
is not rendered.

#### Cursor wrap-around

`_computeResultOffset()` implements circular navigation in `onWillPatch`:

```mermaid
flowchart LR
    A["offset below 0"] --> B["offset = total + offset"]
    C["offset at or above total"] --> D["offset = offset - total"]
    B --> OK["offset within 0..total-1"]
    D --> OK
```

Because the adjustment runs once per patch, a single `offset++`/`offset--` per keystroke wraps correctly, while
holding a key still lands on valid indices.

#### Selection sequence

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant IN as input (t-on-input / t-on-keydown)
    participant C as AppsMenuCanonicalSearchBar
    participant MS as menu service
    participant DOM as results list
    participant NAV as browser location

    U->>IN: type "sale"
    IN->>C: _searchMenus() (debounced 200 ms)
    C->>MS: getApps() / getMenuAsTree() (cached arrays, setup time)
    C->>C: build menu.path for roots and sub-menus
    C->>C: fuzzyLookup("sale", items, displayName)
    C->>DOM: patch ul.search-list (li.search-item + highlight)
    C->>DOM: onPatched -> scrollTo(.highlight)
    U->>IN: ArrowDown
    IN->>C: _onKeyDown -> offset++
    C->>C: onWillPatch -> _computeResultOffset()
    U->>IN: Enter
    IN->>C: _selectHighlightedSearchItem(searchItemsRef())
    C->>DOM: querySelector(".highlight > .search-item__link").click()
    DOM->>NAV: follow href /odoo/<actionPath>/action-<actionID>
```

### Result highlighting (`_splitName`)

The visible label is split with the escaped query and rendered as alternating `<b>` / plain text nodes:

```javascript
const splitName = name.split(new RegExp(`(${escapeRegExp(value)})`, "ig"));
return value.length && splitName.length > 1 ? splitName : [name];
```

* `escapeRegExp` (Odoo core) neutralises regex metacharacters typed by the user — without it, a query like
  `(` would throw a `SyntaxError` on every keystroke.
* When the query does not literally occur in the name (typical for fuzzy/fuse matches) the function returns
  `[name]`, so nothing is bolded rather than producing an odd empty highlight.
* The template uses `name_index % 2` to decide which fragments are bold, which is only correct because
  `String.split` with a capturing group places the captured match at odd indices.

### URL construction

Result anchors use `t-att-href="menu.path"`. The `path` is derived as follows:

```mermaid
flowchart TD
    ITEM["menu item"] --> ROOT{"is root item?"}
    ROOT -->|"yes"| AP{"item.actionPath set?"}
    AP -->|"yes"| U1["/odoo/ plus actionPath"]
    AP -->|"no"| U2["/odoo/action- plus actionID"]
    ROOT -->|"no (sub-menu)"| FIND["find root item where root.appID === item.appID"]
    FIND --> RAP{"that root has actionPath?"}
    RAP -->|"yes"| U3["/odoo/ plus root.actionPath plus /action- plus item.actionID"]
    RAP -->|"no"| U4["/odoo/action- plus item.actionID"]
```

The prefix keeps the *application* context in the URL (so the navbar highlights the right app) while the
`action-<id>` suffix addresses the concrete action.

---

## `AppsMenuFuseSearchBar` — Fuse.js strategy

`extra-addons/web_responsive/static/src/components/menu_fuse_searchbar/searchbar.esm.js`

A small subclass that upgrades matching quality at the cost of a bundled library.

```javascript
export class AppsMenuFuseSearchBar extends AppsMenuCanonicalSearchBar {
    setup() {
        super.setup();
        this.fuseOptions = {keys: ["displayName"], threshold: 0.43};
        this.rootMenuItems = new Fuse(this.getRootMenuItems(), this.fuseOptions);
        this.subMenuItems = new Fuse(this.getSubMenuItems(), this.fuseOptions);
    }
    _searchMenus() { /* assigns state.rootItems = fuse.search(query) */ }
}
```

| Aspect | Detail |
| --- | --- |
| Indexes | Two `Fuse` instances built **once** in `setup()`: one over root apps, one over the flattened sub-menus. |
| Key / threshold | `keys: ["displayName"]`, `threshold: 0.43` — tighter than Fuse's default `0.6`, chosen to avoid noisy matches on short menu labels. |
| Result objects | `fuse.search(query)` returns `{item, refIndex, score, matches}` wrappers, **not** menu items. |
| Template | `web_responsive.AppsMenuFuseSearchBar` *inherits* the canonical template (`t-inherit="web_responsive.AppsMenuCanonicalSearchBar"`, `t-inherit-mode="primary"`) and uses XPath to rename the loop variable to `result`, set `t-key="result.item.xmlid"`, and inject `t-set="menu" t-value="result.item"` before each `<li>`. |
| Inheritance chain | Component class inheritance (`extends`) is mirrored by XML template inheritance — the two must be kept in sync. |

```mermaid
flowchart LR
    CANTPL["template: AppsMenuCanonicalSearchBar"] -->|"t-inherit-mode=primary"| FUSTPL["template: AppsMenuFuseSearchBar"]
    FUSTPL --> X1["xpath t-foreach rootItems: t-as=result, t-key=result.item.xmlid"]
    FUSTPL --> X2["xpath before li: t-set menu = result.item"]
    FUSTPL --> X3["xpath li class: highlighted(result_index)"]
    FUSTPL --> X4["xpath t-foreach subItems: same treatment, highlighted(result_index, true)"]
    CANTPL --> CLS["class AppsMenuCanonicalSearchBar"]
    CLS -->|"extends"| FUSCLS["class AppsMenuFuseSearchBar"]
```

**Behavioural caveats worth knowing before enabling `fuse` for a user:**

1. **`menu.path` is never computed.** The canonical routine is what assigns `path` (see
   [URL construction](#url-construction)); the Fuse override replaces it with a pure `Fuse.search()` call, and the
   Fuse indexes are built in `setup()` from copies that have no `path`. Since the shared template still binds
   `t-att-href="menu.path"`, result anchors may render **without an `href`** in Fuse mode. Fixing this means either
   computing paths in the Fuse `setup()`/`_searchMenus()` or hoisting the path pre-pass into a shared helper.
2. **`t-key="result.item.xmlid"`** requires every searchable item to expose a unique `xmlid`. Menus without one
   would collide on the `undefined` key.
3. **Scoring order wins.** `shouldSort` defaults to `true` in Fuse, so results are ordered by relevance score, while
   the canonical strategy preserves menu-tree order.

---

## `AppsMenuOdooSearchBar` — command-palette strategy

`extra-addons/web_responsive/static/src/components/menu_odoo_searchbar/searchbar.esm.js`

Rather than implementing its own matcher, this variant forwards the query to Odoo's own **command palette**, which
searches menus, actions, records and custom commands through the `command` service.

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant IN as input (t-on-input / t-on-click)
    participant C as AppsMenuOdooSearchBar
    participant CMD as command service
    participant PAL as CommandPalette (patched)

    U->>IN: type "invoices" (input event)
    IN->>C: _onSearchInput()
    C->>C: inputValue is truthy -> _openSearchMenu("invoices")
    C->>CMP: openMainPalette({searchValue: "/invoices"}, null)
    C->>IN: reset input value to ""
    PAL->>PAL: opens prefilled palette (mt-5 spacing on large screens)
    U->>IN: click the empty input instead
    IN->>C: _onSearchClick() -> _openSearchMenu() -> searchValue "/"
```

* The `/` prefix is Odoo's own command-palette convention for "commands only", which is why the component prefixes
  the query (`const searchValue = value ? \`/${value}\` : "/"`).
* The input is cleared immediately after handing off, so re-opening the palette later starts from a clean field.
* The related `CommandPalette` patch (`command_palette/main.esm.js`, documented in
  [UI Patches](web_responsive_addon_ui_patches.md)) only changes layout (`small`, `contentClass`); it does not
  alter palette behaviour.
* There is **no local result list** here — the template is just `<div class="search-container"><div class="search-input">…`.
  Consequently the canonical keyboard model (`offset`, `highlight`, `Enter` navigation) does not apply; the palette
  owns its own keyboard handling.

---

## Bundled Fuse.js (`lib/fuse/fuse.basic.js`)

| Property | Value |
| --- | --- |
| Version | **Fuse.js 7.0.0**, "basic" build (`bitap` searcher only — extended/logical search is stripped out) |
| License | Apache-2.0 (`lib/fuse/LICENSE`) |
| UMD wrapper | On the browser it registers `global.Fuse`; that is why the components use the `/* global Fuse */` comment instead of an `import`. |
| Shipped asset | `extra-addons/web_responsive/__manifest__.py` loads `/web_responsive/static/src/lib/fuse/fuse.basic.min.js` (the minified twin), which is bundled **first** in `web.assets_backend`, guaranteeing `window.Fuse` exists before any component module executes. |
| Documented source | `fuse.basic.js` — readable, unminified, same API. Keep both files in sync when vendoring an upgrade. |

Relevant internals for the menu-search use case:

* **`BitapSearch`** — the Bitap (approximately-matching) algorithm implementation. It splits patterns longer than
  `MAX_BITS = 32` into chunks and scores each chunk, which is the reason long menu names still match.
* **Options used by `AppsMenuFuseSearchBar`** — `keys` (weighted field list, weights normalised to sum to 1) and
  `threshold`. Because `threshold` is the *only* fuzzy parameter overridden, defaults apply for `location: 0`,
  `distance: 100`, `ignoreLocation: false`, `shouldSort: true`, `includeScore: false`, `includeMatches: false`.
  Setting `includeMatches: true` would additionally return character indices usable for inline highlighting — the
  current implementation instead re-uses the canonical `_splitName` literal highlight.
* **Object list search** — `search()` on `Array<Object>` indexes each doc through `KeyStore`/`FuseIndex`, storing a
  field-length norm (`1 / sqrt(tokenCount)`) so shorter labels score better. `format()` maps each result back to
  `docs[idx]`, i.e. the *same* objects the component built — which is exactly why the missing-`path` caveat above
  matters.

---

## Templates and DOM contract

| OWL template | File | Role |
| --- | --- | --- |
| `web_responsive.AppsMenuSearchBar` | `menu_searchbar/searchbar.xml` | Dispatcher: three mutually exclusive `t-if` branches. |
| `web_responsive.AppsMenuCanonicalSearchBar` | `menu_canonical_searchbar/searchbar.xml` | Full search box: input + results list + divider + empty state. |
| `web_responsive.AppsMenuFuseSearchBar` | `menu_fuse_searchbar/searchbar.xml` | Primary *inheritance* of the canonical template (`result.item` unwrapping). |
| `web_responsive.AppsMenuOdooSearchBar` | `menu_odoo_searchbar/searchbar.xml` | Input only; results live in the command palette. |

DOM hooks that other code (styles, tests, tours) may rely on:

| Selector | Meaning |
| --- | --- |
| `.search-container` | Wrapper; gets `has-results` when the user typed something. |
| `.search-input > input.form-control` | The search field (`type="search"`, `autocomplete="off"`, `placeholder="Search menus..."`). |
| `.oi.search-icon` | Decorative icon (`d-none d-sm-flex`, hidden on the smallest screens). |
| `ul.search-list` | Scrollable result list (element referenced by `searchItemsRef`). |
| `li.search-item` / `li.search-item.highlight` | A result row and the keyboard-highlighted row. |
| `a.search-item__link` | The clickable anchor carrying `href`, `data-menu-id`, `data-action-id`, `draggable="false"`, `tabindex="-1"`. |
| `span.search-item__name` | Label with the literal match wrapped in `<b>`. |
| `img.search-item__image` | App icon (root results only). |
| `li.search-item-divider` | Separator rendered only when **both** root and sub-menu results exist. |
| `li.empty-search-item` | "Nothing to show" placeholder when the query yields no result. |

Styling lives in `menu_searchbar/searchbar.scss` and `menu_canonical_searchbar/searchbar.scss` (the latter defines the
`--apps-menu-scrollbar-background` / `--apps-menu-empty-search-color` custom properties per
`data-theme="milk" | "community"`, and the `.highlight` rule). The theme value comes from the session payload
documented in [Backend Preferences](web_responsive_addon_backend_preferences.md).

---

## Configuration: how the strategy reaches the browser

```mermaid
sequenceDiagram
    autonumber
    participant A as Admin / user
    participant V as res.users form (apps menu preferences)
    participant M as res.users (apps_menu_search_type)
    participant H as ir.http.session_info()
    participant S as session.apps_menu
    participant B as AppsMenuSearchBar

    A->>V: choose Canonical / Fuse / Command Palette
    V->>M: write apps_menu_search_type
    A->>V: close dialog
    note over V: AppsMenuPreferences onClose -> doAction('reload_context')
    H->>M: read user.apps_menu_search_type, user.apps_menu_theme
    H-->>S: {apps_menu: {search_type, theme}}
    B->>S: session.apps_menu.search_type || 'canonical'
    B->>B: render the matching strategy component
```

* Server side: `res.users.apps_menu_search_type` (selection `canonical` / `fuse` / `command_palette`, default
  `canonical`, `required=True`) — see
  `extra-addons/web_responsive/models/res_users.py` and
  [Backend Preferences](web_responsive_addon_backend_preferences.md).
* Transport: `extra-addons/web_responsive/models/ir_http.py` → `session_info()` adds
  `apps_menu: {search_type, theme}`.
* Client: `AppsMenuSearchBar.setup()` reads `session.apps_menu.search_type`.
* Because the value is a per-user record field, two users on the same database can get different search engines
  without any configuration change or module upgrade.

---

## Extending: adding a search strategy

Touch these five places (the first three are mandatory):

```mermaid
flowchart TD
    S1["1. static/src/components/menu_XXX_searchbar: searchbar.esm.js + searchbar.xml"] --> S2["2. menu_searchbar/searchbar.esm.js: import + add to components map"]
    S2 --> S3["3. menu_searchbar/searchbar.xml: add a t-if branch for the new searchType"]
    S3 --> S4["4. models/res_users.py: add option to apps_menu_search_type selection"]
    S4 --> S5["5. optional: extend ir_http session_info if extra data is needed"]
```

Guidelines:

1. **Prefer subclassing `AppsMenuCanonicalSearchBar`** when you want the shared state, keyboard model, highlight
   and scroll behaviour but a different matcher (this is exactly what `AppsMenuFuseSearchBar` does). Override only
   `_searchMenus()` and let the inherited debounce wrap it.
2. **Compute `menu.path`** for your results — either by calling a shared helper or by overriding the pre-pass — so
   the anchors get a usable `href` (see the Fuse caveat).
3. **Keep the template names OWL-discoverable**: the asset glob `"/web_responsive/static/src/components/menu_searchbar/*"`
   in `extra-addons/web_responsive/__manifest__.py` only covers the four existing directories — a new directory must
   be added to `web.assets_backend` explicitly.
4. **If your matcher returns wrapper objects** (like Fuse's `{item, score}`), use `t-inherit-mode="primary"` on the
   canonical template and inject `t-set="menu" t-value="…"` as the Fuse template does, rather than copying the
   markup.
5. **Third-party libraries** must be added as a bundled asset *before* the component glob (like
   `fuse.basic.min.js`) and exposed as a global, or imported as a module; `web_responsive` currently has no JS
   module loader configuration beyond native ES module imports.

---

## Testing and diagnostics

| Item | Detail |
| --- | --- |
| Existing QUnit/Hoot suite | `extra-addons/web_responsive/static/tests/apps_menu.test.js` — includes `test("has a search input")`, which mounts the `NavBar`, opens the grid and asserts `.app-menu-container .search-input` exists. The suite patches `session.apps_menu` to `{search_type: "canonical", theme: "milk"}`, so switching the session fixture is the cheapest way to smoke-test the other two branches. |
| Asset bundle for tests | The manifest registers `web_responsive/static/tests/**/*.test.js` under `web.assets_unit_tests`. |
| Manual smoke test | Open the apps menu, type a partial sub-menu name (e.g. the second half of a `Parent / Child` label), confirm the bold highlight, `ArrowDown`/`ArrowUp` wrapping and `Enter` navigation. |
| Debug hooks | `console.warn("Highlighted search item is not found")` in `_selectHighlightedSearchItem` fires when `Enter` is pressed with no `.highlight` node; an empty result list with a non-empty query means `hasItemsToDisplay` is false and `.empty-search-item` is shown instead. |
| Common symptoms | *No search box at all* → `search_type` value has no matching `t-if` branch. *No href on results* → the `path` pre-pass did not run (Fuse mode). *Search feels stale* → the menu tree is snapshot at `setup()`; close and reopen the panel to rebuild `rootMenuItems`/`subMenuItems`. |

---

## Design summary and known limitations

**Strengths**

* Strategy selection is a first-class, per-user server field, not a hardcoded choice.
* Shared base class + shared templates keep the three engines consistent in look and keyboard behaviour.
* No hard dependency on a search library: the default strategy uses Odoo core matching.
* Regex-safe query handling (`escapeRegExp`) and DOM-value-based input reading keep typing cheap.

**Limitations / watch-list**

| Area | Limitation |
| --- | --- |
| Data freshness | Menu collections are built once per panel open (`setup()`); a menu created in another tab is not visible until the panel is reopened. |
| Fuse `href` | `menu.path` is not populated by the Fuse override (see caveats above) — verify anchors before making `fuse` the default. |
| Index size | Sub-menus are collected with one `getMenuAsTree()` call per application, which is O(apps) RPC-free tree walks; on very large menu trees this is a measurable cost per panel open. |
| Command-palette mode | Loses the in-grid result list and the custom keyboard model; matching quality depends entirely on Odoo core. |
| Highlighting | Literal substring highlight only; fuzzy/Fuse matches show the label without any emphasis (would need `includeMatches: true`). |
| Enterprise parity | The parent addon declares `"excludes": ["web_enterprise"]`, so this menu search only applies to Community installations. |

---

## Related documentation

* [web_responsive addon](../web_responsive_addon.md) — addon overview, manifest, asset bundles.
* [Apps Menu](web_responsive_addon_apps_menu.md) — `AppsMenu`, `AppMenuItem`, `AppsMenuPreferences`, and the
  `apps_menu_tools` helpers this module reuses.
* [Backend Preferences](web_responsive_addon_backend_preferences.md) — `res.users.apps_menu_search_type`,
  `apps_menu_theme`, `is_redirect_home`, and the `ir.http.session_info()` payload.
* [UI Patches](web_responsive_addon_ui_patches.md) — the `CommandPalette` patch used by the `command_palette`
  strategy, plus control panel / file viewer / form renderer patches.
* [web_dark_mode addon](../web_dark_mode_addon.md) — dark theme counterparts of the search bar stylesheets.
