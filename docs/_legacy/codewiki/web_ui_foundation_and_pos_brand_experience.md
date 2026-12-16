# Web UI Foundation and POS Brand Experience

This module is the UI foundation layer for the platform. It groups three add-ons under `extra-addons`:

- `web_dark_mode` — backend dark-mode preferences, server-side color-scheme resolution, and dark SCSS asset bundles.
- `web_responsive` — Community responsive web client, searchable Applications Menu, per-user menu preferences, and UI patches.
- `la_recaida_branding` — La Recaída POS visual identity, POS shell, catalog editor, receipt/pay-role guard, shared manager authority, and cashier-facing error language.

The module does not own the core POS business logic. It provides the shared web UI foundation and the branded POS shell/contracts that other `la_recaida_*` modules render into and consume.

## Architecture

```mermaid
flowchart TB
    subgraph MOD["web_ui_foundation_and_pos_brand_experience"]
        DM["web_dark_mode<br/>backend dark color scheme and SCSS bundles"]
        WR["web_responsive<br/>responsive web client, apps menu and menu search"]
        BR["la_recaida_branding<br/>POS brand tokens, shell, catalog, receipts and errors"]
    end

    CORE["Odoo core web / point_of_sale / pos_restaurant"]
    POS["Other la_recaida_* POS modules"]

    DM --> CORE
    WR --> CORE
    BR --> CORE

    DM -->|"defines color_scheme cookie used by both"| WR
    WR -->|"adds *.dark.scss to web.assets_web_dark"| DM

    BR -->|"shell, manager authority, notification seam"| POS
    POS -->|"registered pos_pages screens and contracts"| BR
```

```mermaid
flowchart LR
    subgraph BACK["Back-office UI foundation"]
        DM2["web_dark_mode<br/>res.users.settings, ir.http, SCSS"]
        WR2["web_responsive<br/>res.users prefs, session_info, OWL patches"]
    end

    subgraph POSS["POS brand experience"]
        BR2["la_recaida_branding<br/>pos.config, pos.order, POS shell"]
    end

    subgraph SERVER["Server contracts"]
        RUS["res.users.settings / res.users"]
        HTTP["ir.http color scheme and session_info"]
        POSCFG["pos.config.lr_catalog_*"]
        POSORD["pos.order pay-role and lr_receipt"]
        MGR["res.users.lr_is_pos_manager"]
    end

    DM2 --> RUS
    DM2 --> HTTP
    WR2 --> HTTP
    BR2 --> POSCFG
    BR2 --> POSORD
    BR2 --> MGR
```

## Core Component Documentation

| Component | Documentation | Scope |
| --- | --- | --- |
| `web_dark_mode` | [Web Dark Mode Addon](web_ui_foundation_and_pos_brand_experience/web_dark_mode_addon.md) | Dark-mode user settings, `ir.http` color-scheme resolution, `color_scheme` cookie, client switch, and dark SCSS bundles. |
| `web_responsive` | [Web Responsive Addon](web_ui_foundation_and_pos_brand_experience/web_responsive_addon.md) | Responsive backend shell, Applications Menu, menu search strategies, per-user preferences, and client UI patches. |
| `la_recaida_branding` | [La Recaída Branding Addon](web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md) | POS brand tokens and shell, catalog CRUD API, pay-role guard, receipts, readable errors, and shared manager authority. |

Key subcomponent references:

- `web_responsive`: [backend preferences](web_ui_foundation_and_pos_brand_experience/web_responsive_addon/web_responsive_addon_backend_preferences.md), [apps menu](web_ui_foundation_and_pos_brand_experience/web_responsive_addon/web_responsive_addon_apps_menu.md), [menu search](web_ui_foundation_and_pos_brand_experience/web_responsive_addon/web_responsive_addon_menu_search.md), [UI patches](web_ui_foundation_and_pos_brand_experience/web_responsive_addon/web_responsive_addon_ui_patches.md).
- `la_recaida_branding`: [catalog and backoffice](web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_catalog_backoffice.md), [order pay role and receipts](web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_order_pay_role_and_receipts.md), [POS shell](web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_pos_shell.md), [POS screens](web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_pos_screens.md), [readable errors](web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_readable_errors.md).

## Purpose

The module establishes a consistent back-office UI while providing the visual and interaction foundation for La Recaída's POS experience:

- Back-office users can switch dark mode and use a responsive Applications Menu with configurable search behavior.
- POS users operate inside a branded shell with module rail, topbar, order header, Salón panels, catalog management, and legible cashier-facing notifications.
- Other `la_recaida_*` modules depend on shared contracts such as `res.users.lr_is_pos_manager()`, the POS shell, the notification recorder seam, and `pos.order` / `pos.order.line` fields rather than reimplementing them.