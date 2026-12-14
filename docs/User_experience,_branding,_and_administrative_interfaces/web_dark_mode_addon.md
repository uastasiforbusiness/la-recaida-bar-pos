# web_dark_mode addon

`extra-addons/web_dark_mode` is the Odoo **backend dark theme** addon used by the La Recaída
instance. It is the community (OCA `web` repository) module `web_dark_mode`
*"Dark Mode — Enabled Dark Mode for the Odoo Backend"*, version `20.0.1.0.0`, lightly adapted
in-house (the `ir.http`, `res.users` and `res.users.settings` models carry the extra
`© 2026 Liam Noonan - Pyxiris` copyright line for the *device-dependent* colour-scheme logic and
the client-side `color_scheme` service).

The addon does three things:

1. **Stores a per-user colour-scheme preference** (`dark_mode`) and an optional
   *follow the operating system* flag (`dark_mode_device_dependent`) on `res.users.settings`,
   exposed on `res.users` so that it is readable from Python and JS.
2. **Resolves the effective colour scheme server-side** on every HTTP request through a
   `ir.http` inheritance, and pins it into the `color_scheme` cookie so the very first HTML
   response already loads the dark asset bundles (no flash of light UI for Chromium-based
   browsers that support `Sec-CH-Prefers-Color-Scheme`).
3. **Ships a complete dark SCSS layer** (`*.dark.scss`) that overrides Odoo's `web` SCSS
   variables and component styles, plus a small JS service that adds a *Dark Mode* switch to
   the user menu and toggles the cookie/setting.

It depends on `web` only, is `installable: True`, licensed `AGPL-3`, and declares
`"excludes": ["web_enterprise"]` — the dark theme is for the **Community** web client; on an
Enterprise database the module is automatically greyed out/removed.

> Related pages: parent overview
> [User experience, branding, and administrative interfaces](../User_experience,_branding,_and_administrative_interfaces.md),
> sibling [web_responsive addon](web_responsive_addon.md) (shares the dark asset bundles),
> [la_recaida_branding addon](la_recaida_branding_addon.md) (independent POS-only dark tokens),
> and [container deployment and bootstrap](../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md)
> for how `extra-addons/` is mounted into the Odoo container.

---

## 1. Module layout

| Path | Role |
| --- | --- |
| `__init__.py` | Imports `models`. |
| `__manifest__.py` | Name, version, dependency (`web`), asset bundles, XML data file. |
| `models/__init__.py` | Imports `ir_http`, `res_users`, `res_users_settings`. |
| `models/ir_http.py` | `IrHttp`: colour-scheme resolution, cookie write, `Vary`/`Accept-CH` headers. |
| `models/res_users.py` | `ResUsers`: `dark_mode`, `dark_mode_device_dependent` related fields. |
| `models/res_users_settings.py` | `ResUsersSettings`: the two stored boolean fields. |
| `views/res_users_views.xml` | Adds `dark_mode_device_dependent` to the *Preferences* / user form (`other_preferences` group). |
| `static/src/js/switch_item.esm.js` | `darkModeSwitchItem` + the `color_scheme` service. |
| `static/src/scss/*.dark.scss` | Global variable overrides (`primary_variables`, `bootstrap_overridden`, `bs_functions_overrides`). |
| `static/src/{core,search,views,webclient}/**/*.dark.scss` | Per-component dark patches (`avatar`, `notebook`, `bottom_sheet`, `signature`, `search_bar`, `navbar`, `kanban`, `fields`, …). |
| `pyproject.toml` | OCA packaging metadata: `requires = ["whool"]`, `build-backend = "whool.buildapi"`. |

The manifest also points at `web.assets_backend_lazy_dark` and `web.dark_mode_assets_backend`,
bundles that are **provided by Odoo core `web`**; this addon only *extends* them.

---

## 2. Architecture

```mermaid
flowchart TB
    subgraph Server["Server side (Python models)"]
        HTTP["ir.http (IrHttp)"]
        USERS["res.users (ResUsers)"]
        SETTINGS["res.users.settings (ResUsersSettings)"]
        VIEW["views/res_users_views.xml"]
        USERS -->|"related, readonly=False"| SETTINGS
        VIEW -->|"adds dark_mode_device_dependent to other_preferences"| USERS
        HTTP -->|"reads user.dark_mode / dark_mode_device_dependent"| USERS
    end

    subgraph Client["Client side (JS)"]
        SVC["color_scheme service (switch_item.esm.js)"]
        MENUITEM["user_menuitems[darkmode] switch item"]
        SVC --> MENUITEM
        SVC -->|"user.setUserSettings dark_mode"| SETTINGS
        SVC -->|"cookie.set color_scheme + reload"| HTTP
    end

    subgraph Assets["Asset pipeline (manifest)"]
        DMV["web.dark_mode_variables"]
        HELP["web.assets_backend_helpers_dark"]
        LAZY["web.assets_backend_lazy_dark"]
        WEBDARK["web.assets_web_dark"]
        LIGHT["web.assets_backend"]
        DMV --> LAZY
        HELP --> LAZY
        DMV --> WEBDARK
        HELP --> WEBDARK
        LIGHT -->|"switch_item.esm.js"| SVC
    end

    HTTP -->|"cookie color_scheme = dark or light"| Assets
```

### 2.1 Data model

```mermaid
classDiagram
    class ResUsersSettings {
        +Boolean dark_mode
        +Boolean dark_mode_device_dependent
    }
    class ResUsers {
        +Boolean dark_mode (related, user_writeable)
        +Boolean dark_mode_device_dependent (related, user_writeable)
    }
    class IrHttp {
        +color_scheme()
        +_get_color_scheme()
        +_set_color_scheme(response)
        +_post_dispatch(response)
    }
    ResUsersSettings <|-- ResUsers : related fields
    IrHttp ..> ResUsers : reads preference
```

| Field | Model | Type | Notes |
| --- | --- | --- | --- |
| `dark_mode` | `res.users.settings` | `Boolean` | Actual stored preference; deliberately declared on `res.users.settings` so JS can read it as `user.settings.dark_mode`. Toggled by the user-menu switch. |
| `dark_mode_device_dependent` | `res.users.settings` | `Boolean` | When true, the OS/browser `prefers-color-scheme` wins over `dark_mode`. |
| `dark_mode` | `res.users` | `Boolean` related | `related="res_users_settings_id.dark_mode"`, `readonly=False`, `user_writeable=True` — allows each user to change it from *Preferences*. |
| `dark_mode_device_dependent` | `res.users` | `Boolean` related | Same delegation, `string="Device Dependent Dark Mode"`; exposed in the *Preferences* form with the help text *"Requires page reload to take effect"* (`views/res_users_views.xml`). |

### 2.2 Asset bundling

The manifest does **not** re-declare Odoo's dark bundle; it injects files into the existing
bundle graph, using Odoo's `("before", target, replacement)` / `("after", …)` semantics so the
dark SCSS is loaded *before* the core variables it overrides (all dark variables use `!default`
so that a third addon — e.g. `la_recaida_branding` — can override them again).

```mermaid
flowchart LR
    CORE1["web/static/src/scss/primary_variables.scss"] -->|"before"| DMV["web.dark_mode_variables"]
    CORE2["web/static/src/**/*.variables.scss"] -->|"before"| DMV["web.dark_mode_variables"]
    CORE3["web/static/src/scss/bootstrap_overridden.scss"] -->|"before"| HELP["web.assets_backend_helpers_dark"]
    CORE4["web/static/lib/bootstrap/scss/_functions.scss"] -->|"after"| HELP
    DMV --> LAZY["web.assets_backend_lazy_dark"]
    HELP --> LAZY
    DMV --> WEBDARK["web.assets_web_dark"]
    HELP --> WEBDARK
    CORE5["web.dark_mode_assets_backend (core)"] --> WEBDARK
    SCSS["web_dark_mode/static/src/**/*.dark.scss"] --> WEBDARK
    WRESP["web_responsive/static/src/**/*.dark.scss"] -->|"added to"| WEBDARK
    WRESP -->|"remove from"| LIGHT["web.assets_backend (light)"]
    JS["web_dark_mode/static/src/js/switch_item.esm.js"] --> LIGHT
```

Consequences worth remembering:

* `web.assets_backend` (the normal light bundle) only gains the tiny JS file.
* `web.assets_web_dark` is what the browser actually downloads when `color_scheme=dark`;
  it aggregates `web.dark_mode_variables`, core `web.dark_mode_assets_backend`,
  `web.assets_backend_helpers_dark` and **every** `*.dark.scss` file shipped by installed addons.
* Because `web_responsive` mirrors this pattern (see
  [web_responsive addon](web_responsive_addon.md)), installing both addons yields a single,
  merged dark bundle; `web_responsive` explicitly `("remove", "web_responsive/static/src/**/*.dark.scss")`
  from the light bundle so light mode stays unaffected.

---

## 3. Request flow: how the first paint is already dark

`IrHttp.color_scheme()` decides which stylesheet bundle Odoo's `web` layout loads.
`_post_dispatch()` then persists the decision in a cookie and advertises the client hint.

```mermaid
sequenceDiagram
    participant B as Browser
    participant H as ir.http
    participant P as res.users + settings
    participant G as Asset bundles
    B->>H: GET /odoo/action-... with Sec-CH-Prefers-Color-Scheme header
    H->>P: read user.dark_mode, user.dark_mode_device_dependent
    H->>H: _get_color_scheme() compares cookie, header and preference
    H->>G: color_scheme() returns dark or light
    G-->>B: web.assets_web_dark or light backend bundle
    H->>B: _post_dispatch sets color_scheme cookie, Vary + Accept-CH headers
```

Resolution rules (`IrHttp._get_color_scheme`, classmethod):

```mermaid
flowchart TD
    A["_get_color_scheme()"] --> B{"request.env.user exists and _is_internal()?"}
    B -- no --> N["return (None, existing cookie)"]
    B -- yes --> C["cookie = request cookies color_scheme"]
    C --> C2["header = Sec-CH-Prefers-Color-Scheme, only dark or light"]
    C2 --> D["user_scheme = dark if user.dark_mode else light"]
    D --> E{"user.dark_mode_device_dependent?"}
    E -- yes --> F{"browser scheme known and cookie != browser scheme?"}
    F -- yes --> G["target = browser scheme"]
    F -- no --> N2["no target -> keep existing cookie"]
    E -- no --> H{"cookie != user_scheme?"}
    H -- yes --> I["target = user_scheme"]
    H -- no --> N2
```

`color_scheme()` precedence (see `models/ir_http.py`): the freshly computed `target_scheme`
wins, then the already existing cookie, and only otherwise `super().color_scheme()` (Odoo's
default, OS-preference-based behaviour).

`_post_dispatch(response)`:

* writes `color_scheme=<dark|light>` in the response cookies when a target is computed;
* appends `Vary: Sec-CH-Prefers-Color-Scheme` and `Accept-CH: Sec-CH-Prefers-Color-Scheme`
  so caches (including the nginx TLS proxy — see
  [container deployment and bootstrap](../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md))
  do not serve a dark page to a light client and the browser starts sending the client hint.

### 3.1 Methods reference

| Member | Kind | Purpose |
| --- | --- | --- |
| `IrHttp.color_scheme(self)` | model method, overrides `web` | Returns the scheme used to select assets: target → existing cookie → `super()`. |
| `IrHttp._get_color_scheme()` | `@classmethod` | Pure resolution: returns `(target_scheme, existing_cookie_value)`; anonymous/portal users (not `_is_internal()`) are never forced. |
| `IrHttp._set_color_scheme(response)` | `@classmethod` | Calls `_get_color_scheme()` and sets the cookie if needed. |
| `IrHttp._post_dispatch(response)` | `@classmethod`, overrides `web` | Sets the cookie and the `Vary` / `Accept-CH` headers, then `super()`. |

---

## 4. Client side: `switch_item.esm.js`

The file is loaded in `web.assets_backend` and registers one service and one user-menu item.

```mermaid
flowchart TD
    S["color_scheme service start(env, ui)"] --> T{"user.settings.dark_mode_device_dependent?"}
    T -- true --> U["window.matchMedia prefers-color-scheme: dark"]
    U --> V{"cookie color_scheme != device preference?"}
    V -- yes --> W["cookie.set + browser.location.reload()"]
    V -- no --> X["no menu entry registered"]
    T -- false --> Y["registry.category(user_menuitems).add darkmode"]
    Y --> Z["callback -> env.services.color_scheme.switchColorScheme()"]
    Z --> AA["toggle cookie, user.setUserSettings dark_mode, ui.block(), reload"]
```

| Export | Description |
| --- | --- |
| `darkModeSwitchItem(env)` | Factory for the user-menu entry: `type: "switch"`, `id: "color_scheme.switch"`, `description: "Dark Mode"` (`_t`), `sequence: 40`. `isChecked` is derived from the `color_scheme` cookie (i.e. the scheme actually applied), not from the model field. |
| `colorSchemeService` | Odoo service (`dependencies: ["ui"]`) registered as `color_scheme` in the `services` registry. `start()` performs the Firefox/Safari fallback described below and returns `{ switchColorScheme() }`, which flips the cookie, persists `dark_mode` via `user.setUserSettings("dark_mode", …)`, blocks the UI and reloads the page. |

### 4.1 Browser support split

* **Chromium / Edge (client hints supported):** the server already computed the scheme from
  `Sec-CH-Prefers-Color-Scheme` before the first HTML response, so the correct bundle is
  requested immediately and the service only registers the menu switch.
* **Firefox / Safari (no `Sec-CH-Prefers-Color-Scheme`):** when `dark_mode_device_dependent`
  is enabled the service reads `matchMedia("(prefers-color-scheme: dark)")` client-side, and if
  the cookie disagrees it writes the cookie and forces `browser.location.reload()`. The code
  comment acknowledges this causes *"a bit of flicker as odoo loads the wrong assets before it
  can determine the browser system color scheme"* — an inherent limitation of those browsers.

When `dark_mode_device_dependent` is `true` the **manual switch is not registered**, because the
operating system is authoritative; untick the checkbox in *Preferences* to get the toggle back
(after a reload).

---

## 5. Configuration & usage

**Per user (self-service):** *Avatar ▸ My Profile ▸ Preferences* — the panel now shows
**Device Dependent Dark Mode** (`views/res_users_views.xml`, group `other_preferences`). With the
flag off, the *Dark Mode* toggle appears in the avatar/user menu; with the flag on, the theme
follows the browser/OS and the toggle disappears.

**Administrator:** the same checkbox appears on the full user form for internal users.

**No system parameters, no cron, no data migration** are introduced by this addon — the state
lives entirely in `res.users.settings` plus a browser cookie.

### 5.1 Installation and deployment

* The module is picked up automatically because `addons_path` in `config/odoo.conf` includes
  `/mnt/extra-addons`, which `docker-compose.yml` maps to `./extra-addons`
  (services `odoo` and `odoo-dev`).
* It must be installed in the database (`-i web_dark_mode`) — the repository does not ship a
  script that installs it; it is a standard Odoo app install.
* Because of `"excludes": ["web_enterprise"]`, do not install it on an Enterprise-enabled
  database.
* After editing any `*.dark.scss`, regenerate/refresh the asset bundles (`--dev=all` on
  `odoo-dev`, or *Assets ▸ Regenerate assets* / restart on the `odoo` service). `odoo-dev`
  (profile `dev`, `--dev=all`, port 8070) is the safe place to iterate on the theme without
  touching production.

---

## 6. Interaction with the rest of the system

| Counterpart | Relationship |
| --- | --- |
| Odoo core `web` | Dependency. Provides `web.dark_mode_assets_backend`, the `color_scheme` bundle plumbing and the `ir.http.color_scheme()` hook this addon overrides. |
| [web_responsive addon](web_responsive_addon.md) | Co-installed OCA module that adds its own `*.dark.scss` files to `web.assets_web_dark` and removes them from the light bundle. It also patches `ir.http` / `res.users`, so the two addons stack on the same request path. |
| [la_recaida_branding addon](la_recaida_branding_addon.md) | Defines the POS design tokens (`tokens.css`) for the **Point of Sale** bundles (`point_of_sale._assets_pos`), which are separate from `web.assets_web_dark`. The dark theme therefore does **not** apply to the POS touchscreen UI; POS colours come from `la_recaida_branding`. |
| [la_recaida_pos_admin addon](la_recaida_pos_admin_addon.md), [la_recaida_employees addon](../Workforce_and_inventory_resource_controls/la_recaida_employees_addon.md) | Their screens (`admin_screen.js`, `inventory_screen.js`, `employee_screen.js`) run inside the POS shell and rely on the branding tokens; their **backend** menus/forms are rendered by the web client and thus follow the dark theme. |
| [auditlog addon](../Audit_capture,_reporting,_and_compliance/auditlog_addon.md) | The audit log entries record user preference writes; toggling `dark_mode` is an ordinary `res.users.settings` write. |
| [repository tooling and config](../Engineering,_deployment,_recovery,_and_data_lifecycle/repository_tooling_and_config.md) | `ruff.toml` / `ty.toml` lint the Python models; `pyproject.toml` (`whool`) matches the OCA packaging of the other vendored OCA addons (`auditlog`, `auto_backup`, `web_responsive`). |
| [host diagnostics](../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_host_diagnostics.md) | `scripts/ui_check.sh` guards the POS CSS token discipline; it does not cover `web_dark_mode` (its `*.dark.scss` files are intentionally outside the checked list). |

---

## 7. QA harness listed with this module

`qa/package.json` (`lr-pos-qa`) appears in this module's tree because it is the only
JavaScript test tooling in the repository. It is **not** part of the addon: it is a Playwright
E2E suite that drives the La Recaída POS against `odoo_pos_staging`.

| Script | Command |
| --- | --- |
| `npm test` | `playwright test` — full suite |
| `test:screens` / `test:kds` / `test:inventario` / `test:personal` | read-only specs (`screens`, `kds`, `inventario`, `personal`) |
| `test:writes` | `QA_ALLOW_WRITES=1` — `cobro`, `dividir`, `reembolso` specs |
| `test:dividir` / `test:reembolso` | single write spec |
| `report` | `playwright show-report playwright-report` |
| `install:browser` | `playwright install chromium` |

Single dev dependency: `@playwright/test@1.66.0`. The suite targets POS screens and therefore
exercises the `la_recaida_branding` / `la_recaida_pos_*` UI, not the backend dark theme; there
is no automated test for `web_dark_mode`. To verify a dark-mode change manually: toggle the
switch in the user menu, confirm `color_scheme=dark` in the cookies, confirm the page loads
`web.assets_web_dark`, then repeat with *Device Dependent Dark Mode* enabled and the OS in both
schemes.

---

## 8. Troubleshooting

| Symptom | Likely cause / fix |
| --- | --- |
| Toggle stays light after clicking | The `color_scheme` cookie is disabled or the page was not reloaded; the service calls `browser.location.reload()` and blocks the UI while it does. |
| Theme ignores the user setting | `Dark Mode Device Dependent` is enabled — the OS/browser preference wins and the manual switch is hidden. |
| One flicker (light → dark) on load | Firefox/Safari lack `Sec-CH-Prefers-Color-Scheme`; the JS service corrects the cookie and reloads. Expected per the code comment. |
| Dark page served to a light client from a cache | `Vary: Sec-CH-Prefers-Color-Scheme` / `Accept-CH` missing — check `ir.http._post_dispatch` still runs (a module overriding it without `super()` breaks it). |
| No dark assets at all | `web.assets_web_dark` empty: the asset bundle was not regenerated after installing/upgrading, or `web_enterprise` is installed (the addon is excluded). |
| Theme has no effect in the POS screen | Expected — POS bundles are styled by `la_recaida_branding` tokens, not by `web.assets_web_dark`. |
