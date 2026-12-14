# web_responsive_addon_ui_patches

Client-side patching layer of the OCA `web_responsive` addon. These seven ESM files do not
define new components: they **monkey-patch existing Odoo core components** (`ControlPanel`,
`FileViewer`, `AttachmentList`, `CommandPalette`, `FormRenderer`) and perform a couple of
global `document`/`window` side effects so their templates and SCSS behave acceptably on
small screens.

This page covers:

| File | Exported symbol | Patched target / side effect |
|---|---|---|
| `static/src/components/command_palette/main.esm.js` | `unpatchCommandPalette` | `@web/core/commands/command_palette::CommandPalette` |
| `static/src/components/control_panel/control_panel.esm.js` | `minMaxCollector`, `STICKY_CLASS`, `unpatchControlPanel` | `@web/search/control_panel/control_panel::ControlPanel` |
| `static/src/components/file_viewer/file_viewer.esm.js` | `useFileViewerContainerSize`, `unpatchFileViewer` | `@web/core/file_viewer/file_viewer::FileViewer` |
| `static/src/components/file_viewer/file_viewer_hook_patch.esm.js` | *(none — module side effect)* | `@mail/core/common/attachment_list::AttachmentList` |
| `static/src/views/form/form_renderer.esm.js` | `unpatchDisableFilePreview` | `@web/views/form/form_renderer::FormRenderer` |
| `static/src/legacy/js/web_responsive.esm.js` | `setViewportProperty` | `window.resize` listener → CSS var `--vh100` |
| `static/src/clickbot/clickbot.esm.js` | `checkCalledFromClickEverywhere` | global `document.querySelector` / `querySelectorAll` |

Everything else in the addon lives in the sibling pages:

* [backend preferences](web_responsive_addon_backend_preferences.md) — `res.users` fields,
  `ir.http.session_info()`, XML views and the asset bundles that load the files above.
* [apps menu](web_responsive_addon_apps_menu.md) — `AppsMenu`, `AppMenuItem`, the
  `.o-app-menu-list` / `.o_grid_apps_menu__button` markup that the clickbot patch rewrites
  selectors to.
* [menu search](web_responsive_addon_menu_search.md) — the search-bar implementations,
  including the Fuse/command-palette variants.

---

## 1. Where the patched code comes from

The files are shipped to the browser by the manifest asset declarations
(`extra-addons/web_responsive/__manifest__.py`), see the asset table in
[backend preferences](web_responsive_addon_backend_preferences.md):

| Bundle | Files from this page |
|---|---|
| `web.assets_backend` | `legacy/js/web_responsive.esm.js`, `components/control_panel/*`, `components/command_palette/*`, `components/file_viewer/*`, `views/form/*` |
| `web.assets_clickbot` | `clickbot/clickbot.esm.js` (**only** loaded in "click everywhere" tour mode) |

Because every patch is applied at module evaluation time, the patched behaviour exists for
the whole lifetime of the web-client bundle — there is no runtime toggle except for the
clickbot rewrite, which is gated by a **call-stack check** (see §7).

```mermaid
flowchart TD
    subgraph BACKEND["web.assets_backend"]
        CP["control_panel.esm.js"]
        FV["file_viewer.esm.js"]
        FVH["file_viewer_hook_patch.esm.js"]
        CMD["command_palette/main.esm.js"]
        FR["views/form/form_renderer.esm.js"]
        LEG["legacy/js/web_responsive.esm.js"]
    end
    subgraph CLICKBOT["web.assets_clickbot"]
        CB["clickbot/clickbot.esm.js"]
    end
    subgraph CORE["Odoo core web client"]
        C_CP["ControlPanel"]
        C_FV["FileViewer"]
        C_AL["AttachmentList"]
        C_CMD["CommandPalette"]
        C_FR["FormRenderer"]
        C_UI["ui service (size)"]
        C_DOM["document.querySelector / querySelectorAll"]
    end
    CP -->|"patch(prototype)"| C_CP
    FV -->|"patch(prototype)"| C_FV
    FVH -->|"patch(prototype)"| C_AL
    CMD -->|"patch(prototype)"| C_CMD
    CMD -->|"useService('ui')"| C_UI
    FR -->|"patch(prototype)"| C_FR
    CB -->|"wrap"| C_DOM
    LEG -->|"window.resize -> CSS var --vh100"| C_DOM
```

All patches use `patch()` from `@web/core/utils/patch`, which returns the *unpatch* handle.
Four modules export that handle (`unpatchCommandPalette`, `unpatchControlPanel`,
`unpatchFileViewer`, `unpatchDisableFilePreview`) so unit tests can revert the behaviour.

---

## 2. Command palette — mobile-friendly dialog

`static/src/components/command_palette/main.esm.js`

```js
export const unpatchCommandPalette = patch(CommandPalette.prototype, {
    setup() {
        super.setup();
        this.ui = proxy(useService("ui"));
    },
    get small() {
        return this.ui.size < 2;
    },
    get contentClass() {
        return `o_command_palette ${this.small ? "" : "mt-5"}`;
    },
});
```

| Member | Effect |
|---|---|
| `setup()` | Injects the reactive `ui` service through OWL's `proxy()` so size changes re-render the component. |
| `small` (getter) | `true` whenever the viewport is **not** the largest breakpoint (`ui.size < 2`). |
| `contentClass` (getter) | Emits `o_command_palette`, plus the `mt-5` top margin **only on large screens**. |

The getter is consumed by the extension template
`static/src/components/command_palette/main.xml`, which injects
`t-att-contentClass="this.contentClass"` into the `Dialog` and adds a mobile-only **Exit**
button inside `.o_command_palette_exit` (bound to `this.props.close`) plus the
`o_command_palette_root` class. `static/src/components/command_palette/main.scss` then, under
`media-breakpoint-down(sm)`, turns the palette into a full-height
(`100vh`/`100dvh`) flex column, shows the exit button and removes the listbox max-height.

```mermaid
flowchart LR
    UI["ui service (this.ui.size)"] --> SMALL{"size < 2 ?"}
    SMALL -->|"true (phone/tablet)"| CLS1["contentClass = 'o_command_palette'"]
    SMALL -->|"false (desktop)"| CLS2["contentClass = 'o_command_palette mt-5'"]
    CLS1 --> DLG["Dialog contentClass"]
    CLS2 --> DLG
    DLG --> SCSS["main.scss: sm and below = full height, Exit button visible"]
```

---

## 3. Control panel — auto-hiding sticky header

`static/src/components/control_panel/control_panel.esm.js`

The patch adds a "hide on scroll down, reveal on scroll up" behaviour to the control panel,
which on Odoo 20 is rendered outside the scrolling element.

### 3.1 `minMaxCollector(delay = 100)`

A tiny batching helper used to avoid jitter: deltas collected inside the `delay` window are
reduced to their `min` and `max`, then handed to a callback.

```js
export function minMaxCollector(delay = 100) { /* returns {collect(value, callback)} */ }
```

* `state.items` accumulates raw deltas, `state.id` holds the pending `setTimeout` handle.
* Each `collect()` call **resets** the timer (classic debounce) and pushes the value.
* When the timer finally fires, `callback(min(), max())` is invoked and the buffer is
  cleared — so a continuous scroll produces one callback per 100 ms of *quiet time*, not
  one per event.

### 3.2 `onScrollThrottled()` override

| Step | Code | Meaning |
|---|---|---|
| 1 | `if (this.isScrolling) return;` + `requestAnimationFrame(...)` | rAF throttle: at most one execution per animation frame. |
| 2 | `const rootEl = this.root()` | The control panel root DOM node. |
| 3 | `const scrollTop = this.getScrollingElement().scrollTop` | Reads the *actual* scrolling container (not `window`). |
| 4 | `const activeAnimation = scrollTop > this.initialScrollTop` | "Scrolled away from the top" flag. |
| 5 | `rootEl.classList.toggle(STICKY_CLASS, activeAnimation)` | Adds/removes `o_mobile_sticky`. |
| 6 | `this.scrollValueCollector.collect(scrollTop - this.oldScrollTop, ...)` | Feeds the delta into the collector. |
| 7 | `rootEl.style.top = delta < 0 ? -rootEl.clientHeight : 0 px` | Slides the bar out when the net delta exceeds `scrollHeaderGap`. |
| 8 | `this.oldScrollTop = scrollTop` | Stores the position for the next delta. |

`STICKY_CLASS = "o_mobile_sticky"` is defined in
`static/src/legacy/scss/list_sticky_header.scss`, which only adds the CSS transition:

```scss
.o_mobile_sticky { transition: top 0.5s; }
```

`scrollHeaderGap = 2` (px) is the dead-zone: the `top` property is only written when
`min + max` is `< -2` or `> 2`, which filters out rounding noise and micro-scrolls.

`this.root()`, `this.getScrollingElement()`, `this.initialScrollTop` and `this.isScrolling`
belong to the *core* `ControlPanel`; the patch only adds `scrollValueCollector` and
`scrollHeaderGap`.

```mermaid
sequenceDiagram
    participant U as "User scroll"
    participant CP as "ControlPanel (patched)"
    participant COL as "minMaxCollector(100)"
    participant DOM as "control panel root element"
    U->>CP: scroll event
    CP->>CP: onScrollThrottled (skipped if isScrolling)
    CP->>DOM: toggle o_mobile_sticky when scrollTop > initialScrollTop
    CP->>COL: collect(scrollTop - oldScrollTop, callback)
    COL-->>COL: debounce 100 ms, then min(), max()
    COL->>DOM: style.top = -clientHeight px if delta < -2
    COL->>DOM: style.top = 0 px if delta > 2
    CP->>CP: oldScrollTop = scrollTop
```

> **Note:** on the very first scroll event `this.oldScrollTop` may still be `undefined`
> (it is only assigned by this patch), making the first delta `NaN`; the `min`/`max`
> comparisons then evaluate to `false` and no `top` is written — harmless, the next event
> has a valid reference point.

---

## 4. File viewer — minimise/maximise + chatter-aware sizing

### 4.1 `useFileViewerContainerSize(ref)`

`static/src/components/file_viewer/file_viewer.esm.js`

An OWL hook that keeps three CSS custom properties in sync with the form chatter, so a
minimised file viewer docks exactly where the chatter column is:

| Custom property | Source |
|---|---|
| `--o-FileViewerContainer-width` | `chatterElement.clientWidth` (`.o-mail-Form-chatter`) |
| `--o-FileViewerContainer-height` | `chatterElement.clientHeight` |
| `--o-FileViewerContainer-left` | `formSheetElement.clientWidth` (`.o_form_view_container .o_form_sheet_bg`) |

`updateActualFormChatterSize()` bails out silently when any of the two elements or the
`ref()` is missing, then writes the values with `style.setProperty(...)`. It is invoked:

* once on `onMounted` (via `requestAnimationFrame`), and
* on every `window` `resize` event (again wrapped in `requestAnimationFrame` via
  `useListener`).

### 4.2 `FileViewer` prototype patch

| Addition | Purpose |
|---|---|
| `this.root = signal.ref()` | Template ref for the viewer root (added in `file_viewer.xml` via `t-ref="this.root"`). |
| `state.allowMinimize = false`, `state.maximized = true` | New reactive flags consumed by the template/SCSS. |
| `get rootClass` | Returns `modal`, `o-FileViewerContainer__maximized`, `o-FileViewerContainer__minimized`; bound with `t-att-class="this.rootClass"`. |
| `setDefaultMaximizeState()` (`onWillStart`) | `allowMinimize = Boolean(document.querySelector(".o-mail-Form-chatter.o-aside"))` — the minimised mode only exists when the chatter is displayed as an **aside**; otherwise the viewer starts maximised. |
| `setMaximized(value)` | Toggled by the two buttons injected into the header (`data-icon="fullscreen"` / `close_fullscreen"`). |

`static/src/components/file_viewer/file_viewer.scss` provides the layout behind those
classes (`position: fixed; right: 0`, maximised = full bleed, minimised = bottom-right card
sized by the variables above, `.o_apps_menu_opened .o-FileViewerContainer { display: none }`).

```mermaid
sequenceDiagram
    participant U as "User opens attachment"
    participant AL as "AttachmentList (patched)"
    participant FV as "FileViewer (patched)"
    participant DOM as "form DOM"
    U->>AL: click
    AL->>AL: guard _wr_isOpeningFileViewer (same tick)
    AL->>FV: super.onClickAttachment(attachment)
    FV->>DOM: querySelector .o-mail-Form-chatter.o-aside
    FV->>FV: allowMinimize + maximized defaults
    FV->>DOM: requestAnimationFrame -> write --o-FileViewerContainer-* vars
    U->>FV: click minimize / maximize button
    FV->>FV: setMaximized(false / true) -> rootClass flips
```

### 4.3 Duplicate-open guard — `file_viewer_hook_patch.esm.js`

`AttachmentList.onClickAttachment()` is wrapped in a re-entrancy guard:

```js
if (this._wr_isOpeningFileViewer) return;
this._wr_isOpeningFileViewer = true;
try { super.onClickAttachment(attachment); }
finally { setTimeout(() => { this._wr_isOpeningFileViewer = false; }, 0); }
```

The flag is per-component-instance (`this._wr_isOpeningFileViewer`, initialised in the
patched `setup()`), so two *different* attachment lists are not blocked from each other,
while a double click / duplicated event inside the same frame only opens **one** viewer.
The release is deferred with `setTimeout(..., 0)` (next macrotask) instead of `finally`
only, so events fired in the same tick are swallowed.

---

## 5. Form renderer — disable the core "has file" preview

`static/src/views/form/form_renderer.esm.js`

```js
export const unpatchDisableFilePreview = patch(FormRenderer.prototype, {
    hasFile() { return false; },
});
```

Core `FormRenderer.hasFile()` is used to decide whether the form should reserve space /
react to an attachment preview. Returning a constant `false` disables that behaviour, since
`web_responsive` re-implements file preview as a floating, minimisable container (§4)
instead of an in-form panel. The exported `unpatchDisableFilePreview` handle allows tests to
restore the original behaviour.

---

## 6. Viewport height fix for mobile browsers

`static/src/legacy/js/web_responsive.esm.js`

```js
export function setViewportProperty(doc) { /* returns handleResize */ }
```

* `handleResize()` schedules `doc.style.setProperty("--vh100", doc.clientHeight + "px")`
  inside `requestAnimationFrame` and returns itself as the reusable handler.
* Calling `setViewportProperty(doc)` performs one immediate measure and returns the handler.
  At module evaluation the addon binds
  `window.addEventListener("resize", debounce(setViewportProperty(document.documentElement), 25))`
  — i.e. on each (debounced) resize, `setViewportProperty` is re-run, which schedules one
  `requestAnimationFrame` update. The returned handle from that call is discarded.
* `debounce` comes from `@web/core/utils/timing`; the target element is
  `document.documentElement`.

This is the Odoo-side companion of the `postcss-viewport-height-correction` snippet
referenced in the file header: it works around iOS Safari's dynamic toolbar, where
`100vh` is larger than the actually visible viewport. Downstream SCSS can then use the
`--vh100` variable instead of `100vh`.

```mermaid
flowchart LR
    R["window resize"] -->|"debounce 25 ms"| HR["handleResize()"]
    BOOT["module evaluation"] --> HR
    HR --> RAF["requestAnimationFrame"]
    RAF --> VAR["documentElement --vh100 = clientHeight px"]
    VAR --> SCSS["SCSS consumers, e.g. file_viewer.scss fallback var(--100vh, calc(100vh - navbar))"]
```

> **Gotcha:** the variable set by JS is `--vh100`, while
> `static/src/components/file_viewer/file_viewer.scss` reads
> `var(--100vh, calc(100vh - #{$o-navbar-height}))` — a different custom-property name
> (`--100vh`), which therefore always falls back to the static `calc()`. This is upstream
> behaviour; do not "fix" it by renaming one side without checking which SCSS actually
> consumes `--vh100`.

---

## 7. Clickbot — selector translation for "click everywhere" tours

`static/src/clickbot/clickbot.esm.js` — shipped **only** in the `web.assets_clickbot`
bundle, i.e. only when the tour runner enables *"trigger clicks on all elements"*.

The responsive app menu replaces Odoo's `.o-dropdown--menu .o_app` markup with its own
`.o-app-menu-list .o_app` (see [apps menu](web_responsive_addon_apps_menu.md)), which breaks
the core `clickEverywhere` helper. The addon solves this by wrapping the two DOM query
methods:

```js
const checkCalledFromClickEverywhere = function () {
    const error = new Error();
    const stack = error.stack || "";
    return stack.includes("clickEverywhere");
};
```

`checkCalledFromClickEverywhere()` fabricates an `Error` in order to inspect `error.stack`
and answers whether any frame came from `clickEverywhere`. Only in that case are the
selectors rewritten:

| Requested selector | Rewritten to |
|---|---|
| `.o-dropdown--menu .o_app` | `.o-app-menu-list .o_app` |
| `.o_navbar_apps_menu .dropdown-toggle` | `.o_navbar_apps_menu .o_grid_apps_menu__button` |
| `.o-dropdown--menu .dropdown-item[data-menu-xmlid="..."]` | `.o-app-menu-list .o_app[data-menu-xmlid="..."]` |

* `document.querySelector` handles all three rewrites.
* `document.querySelectorAll` only handles the `.o-dropdown--menu .o_app` case.
* Both wrappers call the saved originals with `.call(this, selector)`, so the rest of the
  client is unaffected unless a `clickEverywhere` frame is on the stack.

```mermaid
flowchart TD
    A["document.querySelector(sel)"] --> B["checkCalledFromClickEverywhere()"]
    B -->|"stack has no clickEverywhere"| FWD["originalQuerySelector.call(this, sel)"]
    B -->|"stack includes clickEverywhere"| C{"sel matches a legacy app-menu selector?"}
    C -->|".o-dropdown--menu .o_app"| R1["rewrite to .o-app-menu-list .o_app"]
    C -->|".o_navbar_apps_menu .dropdown-toggle"| R2["rewrite to .o_navbar_apps_menu .o_grid_apps_menu__button"]
    C -->|".o-dropdown--menu .dropdown-item[data-menu-xmlid=...]"| R3["rewrite to .o-app-menu-list .o_app[data-menu-xmlid=...]"]
    C -->|"no match"| FWD
    R1 --> FWD2["originalQuerySelector.call(this, rewritten)"]
    R2 --> FWD2
    R3 --> FWD2
```

---

## 8. Component interaction summary

```mermaid
flowchart TD
    subgraph PATCHES["UI patches (this page)"]
        CMD["command_palette/main.esm.js"]
        CP["control_panel.esm.js"]
        FV["file_viewer.esm.js"]
        FVH["file_viewer_hook_patch.esm.js"]
        FR["form_renderer.esm.js"]
        CB["clickbot.esm.js"]
    end
    subgraph MARKUP["Templates / SCSS in the same bundles"]
        CMDX["command_palette/main.xml + main.scss"]
        FVX["file_viewer.xml + file_viewer.scss"]
        STK["legacy/scss/list_sticky_header.scss<br/>o_mobile_sticky"]
        WRS["legacy/scss/web_responsive.scss<br/>form overflow, chatter aside width"]
    end
    subgraph SIBLINGS["Sibling pages"]
        APPS["apps menu: .o-app-menu-list .o_app,<br/>.o_grid_apps_menu__button"]
        SEARCH["menu search: search type from session"]
        PREF["backend preferences: res.users fields + session_info"]
    end
    CMD --> CMDX
    FVH -->|"guarded open"| FV
    FV --> FVX
    FV --> WRS
    CP --> STK
    FR --> WRS
    CB -->|"selector rewrite target"| APPS
    CMD -->|"patched dialog used by the Odoo search bar variant"| SEARCH
    PREF -->|"session.apps_menu"| SEARCH
```

---

## 9. Position in the wider system

```mermaid
flowchart LR
    UI["web_responsive_addon_ui_patches<br/>(this page)"] --> ADDON["web_responsive addon"]
    PREF["backend_preferences"] --> ADDON
    APPS["apps_menu"] --> ADDON
    SEARCH["menu_search"] --> ADDON
    ADDON --> FOUND["web_ui_foundation_and_pos_brand_experience"]
    FROM["la_recaida_branding addon"] --> FOUND
    DARK["web_dark_mode addon"] --> FOUND
    FOUND --> RUNTIME["runtime_deployment_configuration"]
```

* **Brand layering.** The La Recaída POS shell
  ([la_recaida_branding addon](../la_recaida_branding_addon.md)) and the dark-mode helper
  ([web_dark_mode addon](../web_dark_mode_addon.md)) build on the same responsive shell.
  `web_responsive` is installed with `sequence = 1` so its SCSS variables and its
  `o_mobile_sticky` / `o-FileViewerContainer` rules win over later addons; the `.dark.scss`
  files are excluded from the light bundle and re-added by `web.assets_web_dark`.
  None of the patches on this page read La Recaída specific data — they are pure
  Odoo-core behaviour fixes.
* **Deployment.** `extra-addons/` (including `web_responsive`) is bind-mounted at
  `/mnt/extra-addons` by `docker-compose.yml` (services `odoo` / `odoo-dev`) and listed in
  `addons_path`; see
  [runtime deployment configuration](../../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md).
  Assets are rebuilt by Odoo on module upgrade — a JS patch change requires
  `-u web_responsive` (or a fresh asset regeneration) plus a browser hard refresh, because
  the backend bundle is cached.
* **Linting / packaging.** `ruff.toml` at the repo root excludes
  `extra-addons/web_responsive` (third-party addon); JavaScript is not linted locally. The
  addon is packaged with the OCA `whool` backend declared in
  `extra-addons/web_responsive/pyproject.toml`. The repository's own UI guard,
  `scripts/ui_check.sh`, only validates the La Recaída CSS sheets
  (`extra-addons/la_recaida_*/static/src/css/*.css`) and does **not** cover
  `web_responsive` SCSS.

---

## 10. Operational notes and gotchas

1. **Exported unpatch handles for tests.** `unpatchCommandPalette`, `unpatchControlPanel`,
   `unpatchFileViewer` and `unpatchDisableFilePreview` exist so QUnit tests can restore
   core behaviour. The `AttachmentList` patch and the clickbot wrappers have **no** handle —
   once loaded they cannot be undone.
2. **Two global DOM additions.** `clickbot.esm.js` reassigns `document.querySelector` /
   `document.querySelectorAll`, and `web_responsive.esm.js` binds a `window.resize`
   listener. Any new code that relies on stack-trace inspection (e.g. error reporting) or
   on querying `.o-dropdown--menu .o_app` during a `clickEverywhere` tour will see the
   rewritten behaviour.
3. **`checkCalledFromClickEverywhere()` builds an `Error` on every query.** It is cheap but
   not free; it is only active in the clickbot bundle, never in `web.assets_backend`.
4. **Sticky header depends on the form overflow rules.** `web_responsive.scss` sets
   `.o_action_manager .o_form_view { overflow: unset }` and
   `.o_form_view_container { overflow: auto }` so the control panel can be positioned
   `-clientHeight`; changing those overflow rules breaks the auto-hide animation.
5. **`o_mobile_sticky` carries only the transition.** If the class looks inert, the actual
   positioning is written inline (`rootEl.style.top`) by the patch, not by CSS.
6. **File-viewer minimise requires an aside chatter.** `setDefaultMaximizeState()` keys off
   `.o-mail-Form-chatter.o-aside`; with the chatter stacked below the form the minimise
   button is not rendered and the viewer stays full screen.
7. **`FileViewer` sizing variables are recomputed on `window.resize` only.** Resizing the
   chatter itself (e.g. a draggable aside) does not trigger an update; a reopen or a window
   resize is required.
8. **Command palette `contentClass` is template-driven.** The `mt-5` margin only appears
   when `ui.size >= 2` (large screens); on smaller screens the SCSS media query takes over.
9. **`setViewportProperty` writes `--vh100`; `file_viewer.scss` reads `--100vh`.** See the
   gotcha in §6 before touching either name.
