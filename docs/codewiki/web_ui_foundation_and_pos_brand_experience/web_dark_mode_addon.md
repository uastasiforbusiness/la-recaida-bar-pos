# Web Dark Mode Addon

`web_dark_mode` (technical name `extra-addons/web_dark_mode`, Odoo version `20.0.1.0.0`) is the
OCA *Dark Mode* module vendored into this repository. It enables a **dark color scheme for the
Odoo backend (web client)** by:

1. declaring per-user dark-mode preferences on `res.users.settings` (and mirroring them on `res.users`),
2. resolving the effective color scheme **server-side** in `ir.http` and persisting it in the
   `color_scheme` cookie,
3. exposing a **CSS/SCSS override layer** (variables, bootstrap helpers and per-component partials)
   that is only compiled into the *dark* asset bundle,
4. shipping a **client-side service + user-menu switch** so each user can flip the scheme at runtime.

It is one of the three UI addons of this platform; see
[Web Responsive Addon](web_responsive_addon.md) (responsive shell / apps menu, which contributes its
own `*.dark.scss` files to the very same dark bundle) and
[La Recaída Branding Addon](la_recaida_branding_addon.md) (POS visual identity, which is *not*
driven by this cookie).

---

## 1. Quick facts

| Item | Value |
| --- | --- |
| Name / summary | `Dark Mode` — "Enabled Dark Mode for the Odoo Backend" |
| Version | `20.0.1.0.0` |
| License | AGPL-3 (upstream: `https://github.com/OCA/web`) |
| Authors | initOS GmbH, OCA — later patched here (`© 2026 Liam Noonan - Pyxiris` in `ir_http.py`, `res_users.py`, `res_users_settings.py`) |
| Depends | `web` (core only) |
| Excludes | `web_enterprise` (Enterprise already implements dark mode; installing both would double-patch `ir.http` and the dark bundles) |
| Python entry point | `extra-addons/web_dark_mode/__init__.py` → `models` |
| Views | `views/res_users_views.xml` |
| JS assets | `static/src/js/switch_item.esm.js` (backend bundle) |
| SCSS assets | `static/src/**/*.dark.scss`, `static/src/scss/*.dark.scss` (dark bundles only) |
| Packaging | `pyproject.toml` (`whool` build backend, OCA packaging convention) — no runtime dependency beyond Odoo |

Because the addon is third-party OCA code, it is intentionally excluded from the repository linter
(`ruff.toml` → `exclude = [..., "extra-addons/web_dark_mode", ...]`, see [ruff.toml](../../ruff.toml)).

---

## 2. Module inventory

| File | Role |
| --- | --- |
| `__init__.py` | Imports `models` package. |
| `__manifest__.py` | Metadata, `depends`/`excludes`, asset bundle declarations, `data` views. |
| `models/__init__.py` | Imports `ir_http`, `res_users`, `res_users_settings`. |
| `models/ir_http.py` | `IrHttp` — scheme resolution from user settings + browser hints, cookie write, `Vary`/`Accept-CH` headers. |
| `models/res_users.py` | `ResUsers` — `dark_mode` / `dark_mode_device_dependent` as `related` user-writeable fields. |
| `models/res_users_settings.py` | `ResUsersSettings` — the two persisted `Boolean` fields (source of truth). |
| `views/res_users_views.xml` | Adds `dark_mode_device_dependent` to the "Preferences" popup (`base.view_users_form_simple_modif`) and the full user form (`base.view_users_form`). |
| `static/src/js/switch_item.esm.js` | `colorSchemeService` (registry `services`, key `color_scheme`) and `darkModeSwitchItem` (registry `user_menuitems`). |
| `static/src/scss/primary_variables.dark.scss` | Dark overrides of core `primary_variables.scss` (`$o-gray-*`, brand/action colors, button maps). |
| `static/src/scss/bootstrap_overridden.dark.scss` | Dark overrides of core `bootstrap_overridden.scss`. |
| `static/src/scss/bs_functions_overrides.dark.scss` | Dark overrides of Bootstrap `_functions.scss` helpers. |
| `static/src/core/**`, `webclient/navbar/**`, `search/**`, `views/**` (`*.dark.scss`) | Per-component dark partials (signature, avatar, notebook, bottom sheet, navbar, search bar, control panel, kanban controller, fields…). |
| `pyproject.toml` | OCA/whool build metadata. |

---

## 3. Architecture

```mermaid
flowchart TB
    subgraph Manifest["__manifest__.py"]
        DEP["depends: web / excludes: web_enterprise"]
        B1["web.assets_backend += switch_item.esm.js"]
        B2["web.dark_mode_variables"]
        B3["web.assets_backend_helpers_dark"]
        B4["web.assets_backend_lazy_dark"]
        B5["web.assets_web_dark"]
        D1["data: views/res_users_views.xml"]
    end

    subgraph Server["Python models"]
        IR["IrHttp (ir.http)"]
        RU["ResUsers (res.users)"]
        RUS["ResUsersSettings (res.users.settings)"]
    end

    subgraph Client["Browser (OWL web client)"]
        SVC["colorSchemeService (services.color_scheme)"]
        ITEM["darkModeSwitchItem (user_menuitems.darkmode)"]
        COOKIE["cookie: color_scheme"]
    end

    subgraph Style["SCSS layer"]
        VARS["scss/*.dark.scss variables + helpers"]
        PARTS["static/src/**/*.dark.scss component partials"]
    end

    RU -->|"related res_users_settings_id"| RUS
    IR -->|"reads dark_mode / dark_mode_device_dependent"| RU
    IR -->|"reads color_scheme cookie + Sec-CH-Prefers-Color-Scheme"| COOKIE
    IR -->|"set_cookie color_scheme + Vary/Accept-CH"| COOKIE
    SVC --> COOKIE
    SVC -->|"user.setUserSettings('dark_mode')"| RUS
    ITEM --> SVC
    B1 --> SVC
    B1 --> ITEM
    B2 --> VARS
    B3 --> VARS
    B2 --> B5
    B3 --> B5
    B4 --> B2
    B4 --> B3
    B5 --> PARTS
    B5 -->|"include web.dark_mode_assets_backend"| IR
    D1 --> RU
```

The design is a **round-trip between cookie and user preference**:

* the database (`res.users.settings`) holds the *intent* (dark on/off, or "follow the device"),
* the `color_scheme` cookie holds the *effective* scheme for the current browser,
* `ir.http` reconciles the two on every backend request,
* SCSS bundles are pre-compiled per scheme, so the scheme must be known **before** the hero
  assets are requested — hence the cookie (and the `Sec-CH-Prefers-Color-Scheme` client hint).

---

## 4. Data model

```mermaid
classDiagram
    class ResUsersSettings {
      +Boolean dark_mode
      +Boolean dark_mode_device_dependent
    }
    class ResUsers {
      +Boolean dark_mode
      +Boolean dark_mode_device_dependent
    }
    ResUsers --> ResUsersSettings : related res_users_settings_id
```

| Model | Field | Type | Notes |
| --- | --- | --- | --- |
| `res.users.settings` | `dark_mode` | `Boolean` | Persisted column; comment in code: fields must live here so JS can read `user.settings.dark_mode`. |
| `res.users.settings` | `dark_mode_device_dependent` | `Boolean` | When true, follow the OS/browser preference instead of the user's stored choice. |
| `res.users` | `dark_mode` | `Boolean` | `related="res_users_settings_id.dark_mode"`, `readonly=False`, `user_writeable=True`. |
| `res.users` | `dark_mode_device_dependent` | `Boolean` | `related="res_users_settings_id.dark_mode_device_dependent"`, `readonly=False`, `user_writeable=True`, string "Device Dependent Dark Mode". |

Notes:

* `user_writeable=True` is what lets a non-administrator change its own value through the web client
  (the server-side `_get_color_scheme()` reads the values through `request.env.user`).
* Because the fields are `related` with `readonly=False`, writes from the Preferences form or from
  `user.setUserSettings()` are delegated to `res.users.settings`; this mirrors the pattern used by
  core `web` for `color_scheme`-like settings and keeps a single source of truth.
* No new model, ACL or record rule is defined: the columns are added to the existing core table
  `res_users_settings` when the module is installed/upgraded.
* `views/res_users_views.xml` only surfaces `dark_mode_device_dependent` (not `dark_mode`) in the
  `other_preferences` group of `base.view_users_form` (with `help="Requires page reload to take
  effect"`) and `base.view_users_form_simple_modif` (the Preferences dialog). The plain on/off switch
  lives in the user menu instead (see §6).

---

## 5. Server-side color-scheme resolution (`ir.http`)

`IrHttp` overrides three hooks of the core `ir.http` abstract model:

| Method | Kind | Purpose |
| --- | --- | --- |
| `color_scheme()` | instance override | Return the scheme used to pick the asset bundle: `target_scheme` → else the cookie value already on the request → else `super().color_scheme()`. |
| `_get_color_scheme()` | `@classmethod` | Compute `(target_scheme, existing_scheme_cookie)` from user settings, cookie and the `Sec-CH-Prefers-Color-Scheme` header. |
| `_set_color_scheme(response)` | `@classmethod` | Write `Set-Cookie: color_scheme=<target>` when a correction is needed. |
| `_post_dispatch(response)` | `@classmethod` override | Calls `_set_color_scheme(response)`, then adds `Vary` and `Accept-CH` for `Sec-CH-Prefers-Color-Scheme` before delegating to `super()`. |

### 5.1 Decision flow

```mermaid
flowchart TD
    START["_get_color_scheme()"] --> INTERNAL{"user exists and user._is_internal()?"}
    INTERNAL -- "no (portal / public / no request)" --> NONE["return (None, None)"]
    INTERNAL -- "yes" --> READ["existing = cookies['color_scheme']<br/>browser = Sec-CH-Prefers-Color-Scheme if in (dark, light)<br/>user_scheme = 'dark' if user.dark_mode else 'light'"]
    READ --> DEV{"user.dark_mode_device_dependent?"}
    DEV -- "true" --> BCELL{"browser is set AND browser != existing?"}
    BCELL -- "yes" --> T1["target = browser"]
    BCELL -- "no" --> T0["target = None"]
    DEV -- "false" --> UCELL{"existing != user_scheme?"}
    UCELL -- "yes" --> T2["target = user_scheme"]
    UCELL -- "no" --> T0
    T1 --> RET["return (target, existing)"]
    T2 --> RET
    T0 --> RET
    NONE --> RET
```

Consequences worth remembering:

* **Device-dependent mode wins over the stored preference.** If `dark_mode_device_dependent` is
  `true`, `dark_mode` is ignored and the scheme tracks the browser hint.
* **Idempotence.** The cookie is only rewritten when it disagrees with the target, so steady-state
  responses never carry a superfluous `Set-Cookie`.
* **`existing_scheme_cookie` fallback.** If the addon decides nothing (`target_scheme` is `None`)
  but a cookie is present, `color_scheme()` still honours the cookie (`elif existing_scheme:` branch)
  before falling back to core.
* **Non-internal users are untouched** — the module returns `(None, None)` and defers to
  `super().color_scheme()`, so public/portal pages keep core behaviour.

### 5.2 Request lifecycle

```mermaid
sequenceDiagram
    participant B as Browser
    participant P as nginx TLS proxy
    participant H as ir.http (IrHttp)
    participant U as res.users / res.users.settings
    participant A as Asset bundle registry

    B->>P: GET /odoo (cookie color_scheme, session_id)
    P->>H: proxy_pass http://odoo:8069 (same headers)
    H->>U: read user.dark_mode and user.dark_mode_device_dependent
    H->>H: _get_color_scheme() computes target
    H->>H: color_scheme() returns target / existing cookie / super()
    H->>A: select light or dark bundle (web.assets_web_dark)
    H->>H: _post_dispatch(response)
    H-->>P: Set-Cookie color_scheme (only if changed) + Vary + Accept-CH
    P-->>B: HTML + asset links
```

The `Vary: Sec-CH-Prefers-Color-Scheme` and `Accept-CH: Sec-CH-Prefers-Color-Scheme` headers are
what make the client hint legal: `Accept-CH` asks the browser to *send* the hint, and `Vary` keeps
intermediate caches from serving a light response to a dark client. In this deployment the requests
go through the nginx reverse proxy in [config/nginx/nginx.conf](../../config/nginx/nginx.conf), which
forwards all headers and does not configure `proxy_cache`, so nothing strips them; **if a caching
layer is ever added in front, it must honour `Vary`.** The proxy terminates TLS on port 8443, which
also means the `Sec-CH-*` hints are sent over a secure, first-party origin as browsers require.

---

## 6. Client-side behaviour (`switch_item.esm.js`)

The module registers two things in the Odoo registries:

| Registry | Key | Export |
| --- | --- | --- |
| `services` | `color_scheme` | `colorSchemeService` |
| `user_menuitems` | `darkmode` | `darkModeSwitchItem` (only when device-dependent is off) |

`colorSchemeService` declares `dependencies: ["ui"]` and returns `{ switchColorScheme() }`.

`darkModeSwitchItem(env)` builds the standard Odoo user-menu entry:

* `type: "switch"`, `id: "color_scheme.switch"`, `description: _t("Dark Mode")`, `sequence: 40`,
* `isChecked: cookie.get("color_scheme") === "dark"` (UI state is read from the cookie, not from the
  settings value, so it always matches what is actually rendered),
* `callback` calls `env.services.color_scheme.switchColorScheme()`.

### 6.1 Startup reconciliation (fallback for browsers without the client hint)

```mermaid
flowchart TD
    S["color_scheme service start()"] --> DEV{"user.settings.dark_mode_device_dependent === true?"}
    DEV -- "yes" --> MQ["device_preference = matchMedia('(prefers-color-scheme: dark)') ? 'dark' : 'light'"]
    MQ --> CMP{"cookie color_scheme !== device_preference?"}
    CMP -- "yes" --> SET["cookie.set('color_scheme', device_preference)"]
    SET --> RELOAD["browser.location.reload()"]
    CMP -- "no" --> DONE["ready (no reload)"]
    DEV -- "no" --> ADD["registry.category('user_menuitems').add('darkmode', darkModeSwitchItem)"]
    ADD --> DONE
```

* Chromium-based browsers already answered the `Sec-CH-Prefers-Color-Scheme` hint **before** the
  first asset request, so the server-side cookie is correct on the very first paint and no reload
  happens.
* Firefox and Safari do not implement that hint, so the client-side `matchMedia` check catches the
  mismatch and reloads once — the code comment acknowledges this **causes a visible flicker** because
  the wrong bundle was already loading.
* When the device-dependent setting is enabled, the user-menu switch is **not registered at all**.
  The only way back to manual control is to uncheck "Device Dependent Dark Mode" in
  *Preferences* (`views/res_users_views.xml`), which takes effect after a reload.

### 6.2 Toggling the scheme from the user menu

```mermaid
sequenceDiagram
    participant U as User
    participant M as User menu (darkModeSwitchItem)
    participant S as color_scheme service
    participant C as color_scheme cookie
    participant R as res.users.settings (RPC)
    participant B as Browser

    U->>M: click "Dark Mode"
    M->>S: switchColorScheme()
    S->>C: scheme = cookie === 'dark' ? 'light' : 'dark'
    S->>C: cookie.set('color_scheme', scheme)
    S->>R: user.setUserSettings('dark_mode', scheme === 'dark')
    S->>S: ui.block()
    S->>B: browser.location.reload()
    B->>B: next request resolves the matching asset bundle
```

The write order matters: the **cookie is set first** so that even if the RPC fails or is slow, the
immediate reload renders the scheme the user asked for; the setting is then persisted so the choice
survives on other devices/browsers (unless device-dependent mode is on, in which case the cookie is
recomputed from the browser on every load). `ui.block()` masks the reload.

---

## 7. Asset bundle pipeline

The manifest does not ship a standalone dark theme; it **extends core's dark-mode bundle
structure** (`web.dark_mode_variables`, `web.assets_backend_helpers_dark`,
`web.assets_backend_lazy_dark`, `web.assets_web_dark`) with `before`/`include` directives.

```mermaid
flowchart TD
    subgraph Vars["web.dark_mode_variables (extended)"]
        PV["before web/static/src/scss/primary_variables.scss<br/>-> web_dark_mode/static/src/scss/primary_variables.dark.scss"]
        VV["before web/static/src/**/*.variables.scss<br/>-> web_dark_mode/static/src/**/*.variables.dark.scss"]
    end

    subgraph Helpers["web.assets_backend_helpers_dark (extended)"]
        BO["before bootstrap_overridden.scss<br/>-> bootstrap_overridden.dark.scss"]
        BF["after bootstrap _functions.scss<br/>-> bs_functions_overrides.dark.scss"]
    end

    LAZY["web.assets_backend_lazy_dark"] -->|"include"| Vars
    LAZY -->|"include"| Helpers
    DARK["web.assets_web_dark (extended)"] -->|"include"| Vars
    DARK -->|"include"| Helpers
    DARK -->|"include"| CORE["web.dark_mode_assets_backend (core)"]
    DARK --> PARTS["web_dark_mode/static/src/**/*.dark.scss"]

    LIGHT["web.assets_backend (light bundle)"] --> JS["switch_item.esm.js"]
```

Key points:

* **`before` ordering is the whole trick for variables.** The `.dark.scss` variable files are compiled
  *before* the core ones, so any `$var: value !default` they define wins while still allowing a
  downstream module to override again (all core variables use `!default` for that reason).
* **`("include", …)` reuses core bundles** instead of duplicating them, so the module inherits any
  dark-mode support added to core `web`.
* **Only `*.dark.scss` partials are dark-scoped.** Everything else (including
  `web_dark_mode/static/src/js/switch_item.esm.js`) is added to the regular
  `web.assets_backend`, i.e. the toggle UI itself is always loaded.
* Because the dark bundle **includes `web.dark_mode_assets_backend`**, whatever other modules append
  to `web.assets_backend` (for example `la_recaida_branding/static/src/css/backend.css`) is also
  loaded in dark mode. Any backend CSS written for this repository should therefore avoid hard-coded
  light colors or provide a `*.dark.scss` counterpart.

### 7.1 SCSS override strategy

`static/src/scss/primary_variables.dark.scss` inverts the palette rather than replacing it:

* `$o-webclient-color-scheme: dark !default`,
* `$o-white: #000000`, `$o-black: #ffffff` (so "white" surfaces become dark and vice-versa),
* a re-derived 9-step gray ramp (`$o-gray-100: #181818` … `$o-gray-900: #c8c8c8`) documented with
  the target lightness percentages,
* glow-oriented `$o-colors-bg-subtle` / `$o-colors-text-emphasis` palettes for badges and tags,
* brand/action colors shifted to the enterprise purple/cyan pair,
* component colors (`$o-view-background-color`, `$o-shadow-color`, `$o-webclient-background-color`,
  `$o-list-group-active-bg`) and the `$o-btns-bs-override` / `$o-btns-bs-outline-override` maps merged
  for the `primary`, `secondary` and `light` button variants.

Per-component adjustments live next to the feature they restyle, under
`static/src/{core,webclient,search,views}/**/*.dark.scss` — avatar, bottom sheet, notebook, signature,
navbar, search bar, control panel, kanban controller and form fields. To restyle another component,
add a file with the `*.dark.scss` suffix in the mirrored path (it is picked up by the
`web_dark_mode/static/src/**/*.dark.scss` glob) and, if it targets a core partial outside the bundle,
add an explicit `("before"|"after", core_path, "web_dark_mode/…dark.scss")` entry to the manifest.

---

## 8. Integration with the rest of the platform

| Interaction | Detail |
| --- | --- |
| Core `web` | Only dependency. Uses core registries (`services`, `user_menuitems`), core `cookie`/`browser`/`user` helpers and core dark bundles. |
| `web_enterprise` | Hard-excluded in the manifest; the module must not be installed next to Enterprise. |
| [Web Responsive Addon](web_responsive_addon.md) | Shares the same mechanism: it adds its `*.dark.scss` to `web.assets_web_dark` and `("remove", "web_responsive/static/src/**/*.dark.scss")` from `web.assets_backend` so its partials never leak into light mode. Both addons read the single `color_scheme` cookie. |
| [La Recaída Branding Addon](la_recaida_branding_addon.md) | The POS (`point_of_sale._assets_pos`) and customer-display bundles use their own `tokens.css`/`components.css` design tokens and are **not** switched by this cookie; only `web.assets_backend`/`web.assets_web_dark` are affected. The branding addon's `backend.css` is loaded in both schemes, so it must stay scheme-neutral. |
| Audit / HTTP tracking | `auditlog` also inherits `ir.http`; this module's override is limited to `color_scheme()`, `_post_dispatch()` and the `Sec-CH-*` headers, and calls `super()` in both, so the two overrides compose. See [auditlog_addon_http_tracking](../audit_compliance_and_quality_assurance/auditlog_addon/auditlog_addon_http_tracking.md). |
| Auth / sessions | Resolution runs only for `user._is_internal()`, i.e. after `request.env.user` is resolved; public/portal and asset-only requests fall through to core. |

---

## 9. Deployment, upgrade and verification

The addon is served from the bind mount defined in [docker-compose.yml](../../docker-compose.yml):
`./extra-addons:/mnt/extra-addons` (services `odoo` and `odoo-dev`).

* **Install / upgrade.** The two settings fields add columns to `res_users_settings`; installing or
  upgrading the module is required (`odoo -u web_dark_mode -d <db>` or the equivalent UI action). The
  asset bundles (`web.assets_web_dark`, `web.dark_mode_variables`, …) are rebuilt during the same
  upgrade, which is the only way new `*.dark.scss` files are compiled in production
  (`--dev=all` is *not* enabled on the `odoo` service).
* **Iterating on SCSS in development.** The `odoo-dev` service (`--profile dev`,
  `--dev=all --workers=0`) regenerates assets on change, which avoids a full upgrade per tweak; the
  dev instance is bound to `127.0.0.1:8070` and `odoo_pos_staging` only.
* **Proxy.** All traffic in production goes through the nginx container (see
  [config/nginx/nginx.conf](../../config/nginx/nginx.conf)); the `color_scheme` cookie and the
  `Sec-CH-Prefers-Color-Scheme` header pass through unmodified because every request is forwarded with
  the original client headers. Keep `proxy_buffering off` behaviour and, if you introduce caching, make
  it respect `Vary: Sec-CH-Prefers-Color-Scheme`.
* **Runtime entrypoint.** [config/odoo-entrypoint.sh](../../config/odoo-entrypoint.sh) only injects
  `admin_passwd` into a private copy of the config and then execs the stock entrypoint — it does not
  alter addons paths or assets, so nothing there interferes with this module.
* **Lint/type settings.** `web_dark_mode` is excluded from the repository `ruff` run
  ([ruff.toml](../../ruff.toml)); the repository-wide typing/lint configuration (`ty.toml`,
  `ruff.toml`) therefore does not gate changes to these files. The POS-oriented UI checker
  [scripts/ui_check.sh](../../scripts/ui_check.sh) audits POS screen stylesheets only and does not
  check the dark-mode SCSS.
* **Upstream.** The module tracks `https://github.com/OCA/web` (`web_dark_mode`, AGPL-3). Local
  modifications are limited to the Python models (color-scheme resolution via the client hint and
  `user_writeable` related fields), so future upstream refresh should be diffed against
  `models/ir_http.py` and `models/res_users.py`.

---

## 10. Behavioural edge cases

| Situation | Behaviour |
| --- | --- |
| First request from Chromium with device-dependent mode on | Correct dark/light assets immediately (`Sec-CH-Prefers-Color-Scheme` was already available to `_post_dispatch`), no flicker. |
| First request from Firefox/Safari with device-dependent mode on | One forced reload with visible flicker while `matchMedia` aligns the cookie. |
| Device-dependent mode on | `dark_mode` ignored; user-menu switch not registered; only the OS/browser preference (or editing Preferences) changes the scheme. |
| Cookie present but user settings say otherwise | The next backend response rewrites the cookie (`_set_color_scheme`) and the following load renders the corrected bundle — i.e. one extra reload is needed for the assets to switch. |
| Non-internal user (portal/public) | `_get_color_scheme()` returns `(None, None)`; core behaviour is preserved. |
| Multi-tab session | Cookie is shared, so a toggle in one tab changes the scheme for all tabs on the next navigation/reload; settings are persisted server-side as well. |
| Backend caches / proxies | Protected by `Vary: Sec-CH-Prefers-Color-Scheme`; `Accept-CH` is re-advertised on every response. |
| Module installed alongside `web_enterprise` | Blocked by the manifest `excludes`. |

---

## 11. Related documentation

* Parent module: [Web UI Foundation and POS Brand Experience](../web_ui_foundation_and_pos_brand_experience.md)
* Sibling addons: [Web Responsive Addon](web_responsive_addon.md), [La Recaída Branding Addon](la_recaida_branding_addon.md)
* Deployment: [Runtime Deployment Configuration](../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md)
* Audit of HTTP requests sharing the `ir.http` chain: [Auditlog HTTP Tracking](../audit_compliance_and_quality_assurance/auditlog_addon/auditlog_addon_http_tracking.md)
