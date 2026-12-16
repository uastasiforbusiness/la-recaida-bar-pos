# User Experience, Branding, and Administrative Interfaces

## Purpose

This module groups the addons that define the user-facing experience of the Odoo backend and the La Recaída Point of Sale: the backend dark theme and responsive application shell, the restaurant POS visual identity and interaction shell, and the manager-facing POS administration, inventory, and customer-display interfaces. Together they provide branding, navigation, feedback, theme handling, permission-aware administration, and public display surfaces without replacing Odoo’s core business logic.

## Architecture

The module separates **backend web-client customization** from **POS interface customization**. The web addons patch and extend Odoo’s `web` client bundles, while the La Recaída addons extend the POS shell and the `pos.config` RPC surface.

```mermaid
flowchart TB
    subgraph Backend["Odoo backend web client"]
        CORE["Odoo core web<br/>web.assets_backend / web.assets_web_dark"]
        DARK["web_dark_mode<br/>per-user dark theme, cookie resolution"]
        RESP["web_responsive<br/>app launcher, menu search, responsive layout"]
    end

    subgraph POS["La Recaída POS interface"]
        BRAND["la_recaida_branding<br/>tokens, shell, catalog, order guards, notices"]
        ADMIN["la_recaida_pos_admin<br/>manager console, inventory, customer display"]
    end

    subgraph Support["Supporting POS addons and models"]
        CFG["POS config / employees / KDS / ops / audit / stock"]
    end

    DARK -->|"extends"| CORE
    RESP -->|"patches"| CORE
    RESP -->|"adds dark SCSS to web.assets_web_dark"| DARK
    BRAND -->|"base dependency and permissions"| ADMIN
    ADMIN -->|"guarded RPC"| CFG
    BRAND -->|"interface hooks"| CFG
```

Within the POS layer, `la_recaida_branding` supplies the shared design tokens, navigation shell, catalog console, bill/order guards, readable notifications, and payment/PIN feedback. `la_recaida_pos_admin` builds on that base to add the manager console, inventory screen, and tokenized customer display.

```mermaid
flowchart LR
    BRAND["la_recaida_branding"] --> CATALOG["Catalog console<br/>pos.config RPC"]
    BRAND --> ORDERS["Order guards<br/>bills and comanda tracking"]
    BRAND --> FEED["Readable errors<br/>PIN and payment feedback"]
    BRAND --> SHELL["POS shell<br/>rail, topbar, Salón"]

    ADMIN["la_recaida_pos_admin"] --> CONSOLE["Manager console<br/>LrAdminScreen"]
    ADMIN --> INV["Inventory screen<br/>LrInventoryScreen"]
    ADMIN --> DISPLAY["Customer display<br/>public tokenized endpoints"]

    CONSOLE --> RPC["pos.config RPC surface"]
    INV --> RPC
    RPC --> STOCK["stock / 86 thresholds"]
    RPC --> SESSION["pos.session deposits"]
    RPC --> AUDIT["Audit rule bootstrap"]
```

The backend modules target the Odoo Community web client and declare `web_enterprise` as excluded. The POS branding and administration modules operate on separate POS asset bundles and are not styled by the backend dark-theme bundle.

## Core components

| Component | Documentation | Responsibility |
| --- | --- | --- |
| `web_dark_mode` | [web_dark_mode addon](User_experience,_branding,_and_administrative_interfaces/web_dark_mode_addon.md) | Per-user dark-mode preference, server-side color-scheme resolution, dark asset bundles, and user-menu toggle. |
| `web_responsive` | [web_responsive addon](User_experience,_branding,_and_administrative_interfaces/web_responsive_addon.md) | Mobile-friendly app launcher, menu search engines, responsive layout patches, and user preferences for the web client. |
| `la_recaida_branding` | [la_recaida_branding addon](User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md) | La Recaída POS design system, navigation shell, catalog console, order/payment guards, bill printing, and readable feedback. |
| `la_recaida_pos_admin` | [la_recaida_pos_admin addon](User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon.md) | Manager administration console, inventory screen, session deposit controls, automatic 86 tracking, audit-rule bootstrap, and customer display endpoints. |

The addons are located under `extra-addons/` and are loaded through Odoo’s configured addons path. The POS administration surface validates permissions and ownership server-side through guarded RPC methods, while the browser uses returned permission flags only to control interface visibility.