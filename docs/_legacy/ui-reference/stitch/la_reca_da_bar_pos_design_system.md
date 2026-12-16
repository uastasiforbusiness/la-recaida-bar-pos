---
name: "La Recaída Bar POS"
description: "Ultra-clean, modern minimalist dark POS design system for La Recaída Bar (Cantaritos • Cervezas), built for effortless single-tap bar speed."
---

## Overview

**La Recaída Bar POS** is an ultra-clean, modern minimalist dark bar Point of Sale interface inspired by Linear, Stripe Terminal, and Toast POS. Designed for high-tempo evening and late-night bar service on 16:9 landscape tablets and desktops (`1440×900`), it eliminates visual clutter, heavy card borders, and noisy chrome in favor of generous negative space, whisper-quiet hairline dividers, crisp typographic hierarchy, and large (`52px+`) touch targets.

An architectural, low-opacity (`5%–7%`) monochrome emblem watermark of **La Recaída Bar** sits centered behind semi-translucent product surfaces (`85%` opacity), anchoring brand presence without competing with legibility. All visible UI copy, labels, and menu items are written in Spanish.

## Colors

The palette is derived directly from the **La Recaída Bar** emblem on a pure obsidian dark canvas. **Warm Amber (`#E59A24`)** is reserved strictly for the primary checkout CTA (`Cobrar`), the active sidebar module indicator, and the active category underline. **Warm Sand (`#DFC498`)** is used sparingly for logo accents and product prices. Hairline dividers (`rgba(255, 255, 255, 0.07)`) separate regions without heavy boxes.

- **Background & Surfaces:** Pure Obsidian (`#0A0A0A`) canvas with Soft Charcoal (`#121212`, `#161616`, `#181818`) elevated panels and `#111111` order summary dock.
- **Primary (`#E59A24`):** Warm Amber for `Cobrar`, active module pill, and active category underline, paired with deep dark text (`#120A00`) for crisp contrast.
- **Secondary (`#DFC498`):** Warm Sand for product pricing and subtle brand highlights.
- **Text:** Crisp White (`#FAFAFA`) primary text and Neutral Gray (`#8E8E93`) secondary metadata.
- **Status:** Emerald Green (`#22C55E`) strictly for the live status dot; Crimson (`#FF5449`) for destructive or void states.

```yaml
colors:
  background: "#0A0A0A"
  surface: "#121212"
  surface-panel: "#111111"
  surface-tile: "#161616"
  surface-elevated: "#181818"
  surface-interactive: "#1E1E1E"
  on-surface: "#FAFAFA"
  on-surface-muted: "#8E8E93"
  primary: "#E59A24"
  on-primary: "#120A00"
  secondary: "#DFC498"
  on-secondary: "#1A140A"
  outline: "#2A2A2A"
  outline-subtle: "#1C1C1C"
  success: "#22C55E"
  on-success: "#052E16"
  error: "#FF5449"
  on-error: "#410002"
```

## Typography

A three-role geometric and technical font system balances warmth with instant bar-speed scannability. **Plus Jakarta Sans** anchors headings and section titles, **Geist** handles UI labels and navigation with crisp legibility, and **Geist Mono** with `tabular-nums` ensures every price (`$180`, `$399`, `$869.00`) aligns cleanly in columns and totals.

```yaml
typography:
  display-lg:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 36px
    fontWeight: 700
    lineHeight: 42px
    letterSpacing: -0.75px
  display-lg-mobile:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 28px
    fontWeight: 700
    lineHeight: 34px
    letterSpacing: -0.5px
  headline-lg:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 24px
    fontWeight: 600
    lineHeight: 30px
    letterSpacing: -0.4px
  headline-md:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 18px
    fontWeight: 600
    lineHeight: 24px
    letterSpacing: -0.2px
  title-lg:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 16px
    fontWeight: 600
    lineHeight: 22px
    letterSpacing: -0.1px
  title-md:
    fontFamily: "Geist"
    fontSize: 15px
    fontWeight: 500
    lineHeight: 20px
    letterSpacing: 0px
  body-lg:
    fontFamily: "Geist"
    fontSize: 15px
    fontWeight: 400
    lineHeight: 22px
    letterSpacing: 0px
  body-md:
    fontFamily: "Geist"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 20px
    letterSpacing: 0px
  body-sm:
    fontFamily: "Geist"
    fontSize: 12px
    fontWeight: 400
    lineHeight: 16px
    letterSpacing: 0.1px
  label-lg:
    fontFamily: "Geist"
    fontSize: 14px
    fontWeight: 600
    lineHeight: 18px
    letterSpacing: 0px
  label-md:
    fontFamily: "Geist"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0.2px
  label-sm:
    fontFamily: "Geist"
    fontSize: 11px
    fontWeight: 500
    lineHeight: 14px
    letterSpacing: 0.3px
  mono-lg:
    fontFamily: "Geist Mono"
    fontSize: 28px
    fontWeight: 600
    lineHeight: 32px
    letterSpacing: -0.5px
  mono-md:
    fontFamily: "Geist Mono"
    fontSize: 16px
    fontWeight: 600
    lineHeight: 20px
    letterSpacing: -0.2px
  mono-sm:
    fontFamily: "Geist Mono"
    fontSize: 13px
    fontWeight: 500
    lineHeight: 18px
    letterSpacing: 0px
```

## Layout & Spacing

Designed for a **16:9 landscape POS viewport (`1440×900`)** with a persistent `76px` left icon rail (expandable to `210px`), a `52px` minimal top bar, a `64%` width airy 3-column product grid, and a `36%` width right order summary dock. Spacing follows a strict `4px` / `8px` base rhythm with generous gutters (`16px`–`24px`) and minimum `52px`–`54px` touch targets for primary controls.

```yaml
spacing:
  gutter-xs: 4px
  gutter-sm: 8px
  gutter-md: 16px
  gutter-lg: 24px
  gutter-xl: 32px
  section: 40px
  page-margin: 24px
```

## Elevation & Depth

Depth is achieved purely through **tonal layering** and **whisper-quiet hairline dividers** (`1px solid rgba(255, 255, 255, 0.07)`), never heavy drop shadows or thick borders. Product tiles sit at `#161616` with `85%` opacity so the centered monochrome **La Recaída Bar** watermark subtly breathes through from the `#0A0A0A` canvas.

## Shapes

Clean, architectural radii keep the interface tactile yet razor-sharp. Tiles and primary buttons use `12px` (`md`), compact pills and steppers use `8px` (`DEFAULT`), and status dots or segmented pills use `9999px` (`full`).

```yaml
rounded:
  sm: 4px
  DEFAULT: 8px
  md: 12px
  lg: 16px
  xl: 20px
  full: 9999px
```

## Motion & Micro-interaction

Interactions are immediate and tactile, built for rapid bar tapping. Tap and hover transitions settle in `100ms` (`ease-out`), while panel or sidebar expansions decelerate smoothly over `200ms`. Only `transform`, `opacity`, and `color` / `background-color` are animated.

```yaml
motion:
  tap-feedback:
    duration: 100ms
    delay: 0ms
    timingFunction: ease-out
  panel-slide:
    duration: 200ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
```

## Voice & Content Strategy

All visible UI text, navigation labels, actions, and menu items are in **concise, natural Mexican Spanish**.

- **Tone of voice:** Direct, operational, zero fluff. Action buttons name the exact outcome (`Enviar a Barra`, `Cobrar $869`).
- **Capitalisation:** Sentence case for search placeholders and modifiers (`Escarchado Tajín`); concise title case for menu items and modules (`Cantarito 1L`, `Cubeta 12 medias`, `Comandas`).
- **Numbers & Currency:** Mexican Peso format with `$` prefix and `tabular-nums` (`$180`, `$399`, `$869.00`).

## Components

Component implementations live as individual HTML sticker sheet files in
`components/`. Each file contains the canonical, styled HTML components with
`<!-- COMPONENT: name -->` comment markers. Read each file before use.

- **Button** → `@components/button.html` — `button-primary`, `button-icon`, `button-with-icon`
- **Card** → `@components/card.html` — `card-elevated`, `card-action`, `card-interactive`, `card-interactive-2`
- **Tabs** → `@components/tabs.html` — `tabs-horizontal`, `tabs-with-icon`
- **Typography** → `@components/typography.html` — `typography-display`, `typography-body`, `typography-label`
