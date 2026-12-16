# POS Admin Frontend Screens

The **POS Admin Frontend Screens** are the two OWL client components that the
`la_recaida_pos_admin` addon injects into the Point of Sale single-page application:

| Screen | Component | Route | Audience |
| --- | --- | --- | --- |
| Manager console | `LrAdminScreen` | `/pos/ui/<config_id>/admin/{string:tab}` | Managers and viewers |
| Inventory | `LrInventoryScreen` | `/pos/ui/<config_id>/inventory` | Any POS user (read), managers (write) |

Together they are the *operator-facing* half of the addon. The *server-facing*
half — the `pos.config.lr_*` RPC surface that gives these screens their data — is
documented separately under
[POS Admin console API](pos_admin_backend_models/pos_admin_backend_models_console_api.md).

The guiding principle of both screens, stated in their file headers, is that
**the browser never writes business state directly**. Every button resolves to an
`@api.model` RPC on `pos.config` which re-validates the caller's permission tier,
the payload shape and the record's company, and then delegates to the model layer
(`pos.session`, `lr.pos.cash.drawer`, `product.template`, `stock.quant`, `kds.printer`,
…). The screens are therefore *rendering and orchestration only*: they collect
input, call one RPC, and either refresh or show a toast.

---

## 1. Where the screens live

Both screens are single-file OWL components registered in the POS page registry
and added to the POS asset bundle by the addon manifest
(`extra-addons/la_recaida_pos_admin/__manifest__.py`, version `20.0.1.7.0`):

```python
"assets": {
    "point_of_sale._assets_pos": [
        "la_recaida_pos_admin/static/src/xml/admin_screen.xml",
        "la_recaida_pos_admin/static/src/xml/inventory_screen.xml",
        "la_recaida_pos_admin/static/src/js/admin_screen.js",
        "la_recaida_pos_admin/static/src/js/inventory_screen.js",
        "la_recaida_pos_admin/static/src/css/admin_screen.css",
        "la_recaida_pos_admin/static/src/css/inventory_screen.css",
    ],
}
```

Each JS module ends with its own registry entry, which is what makes the screen
reachable from the sidebar and from `pos.navigate`:

```js
registry.category("pos_pages").add("LrAdminScreen", {
    name: "LrAdminScreen",
    component: LrAdminScreen,
    route: `/pos/ui/${odoo.pos_config_id}/admin/{string:tab}`,
    params: {},
});
```

The `{string:tab}` path segment is what allows the console to be deep-linked to a
specific tab; `LrAdminScreen` declares `props = useProps({ tab: t.string() })` and
re-synchronises `state.tab` from the props in `onWillUpdateProps`, so navigating to
`/admin/reportes` and then clicking another tab keeps the URL and the visible tab
in step.

Both components set `static storeOnOrder = false`, which tells the POS shell not to
persist the screen on the order being edited — an admin or inventory view must
never leak into a ticket or into a reopened order.

---

## 2. Architecture

```mermaid
flowchart TD
    subgraph Bundle["point_of_sale._assets_pos"]
        Reg["pos_pages registry"]
        Admin["LrAdminScreen<br/>admin_screen.js"]
        Inv["LrInventoryScreen<br/>inventory_screen.js"]
        Tpl["admin_screen.xml / inventory_screen.xml"]
        Css["admin_screen.css / inventory_screen.css"]
        Util["branding utils<br/>errorMessage, toInt"]
    end

    subgraph PosCore["Odoo POS core services"]
        ORM["pos.data.orm.call"]
        Nav["pos.navigate"]
        Notif["pos.notification.add"]
        Dlg["pos.dialog.add + ConfirmationDialog"]
        Cashier["pos.accessRight.loggedCashier"]
    end

    subgraph Server["la_recaida_pos_admin models"]
        API["pos.config console API<br/>lr_admin_* / lr_inventory_* / lr_reports_*"]
        Guard["permission tiers<br/>manager / viewer / pos user"]
        Data["pos.session, pos.order, product.template,<br/>stock.quant, kds.printer, pos.printer,<br/>pos.category, lr.pos.cash.drawer, auditlog.log"]
    end

    Reg --> Admin
    Reg --> Inv
    Admin --> Tpl
    Inv --> Tpl
    Admin --> Css
    Inv --> Css
    Admin --> Util
    Admin --> ORM
    Inv --> ORM
    Admin --> Nav
    Admin --> Notif
    Admin --> Dlg
    Inv --> Notif
    Inv --> Dlg
    Inv --> Cashier
    ORM --> API
    API --> Guard
    Guard --> Data
```

### Cross-screen navigation

`LrAdminScreen` is a hub: several tabs delegate to other POS pages rather than
re-implementing them.

```mermaid
flowchart LR
    Admin["LrAdminScreen"]
    Inv["LrInventoryScreen"]
    Floor["FloorScreen<br/>(Punto de venta)"]
    Catalog["LrCatalogScreen<br/>(Carta y precios)"]
    Staff["LrEmployeeScreen<br/>(Personal)"]
    Kds["/kds?station=bar|kitchen<br/>(browser tab)"]

    Admin -->|"back()"| Floor
    Admin -->|"openCarta()"| Catalog
    Admin -->|"openStaff()"| Staff
    Admin -->|"openInventory()"| Inv
    Admin -->|"openKds(station)"| Kds
    Inv -->|"back()"| Floor
```

The "Carta" and "Personal" tabs are therefore *entry points*, not reimplementations;
their functional content belongs to
[the catalog console](../la_recaida_branding_addon/la_recaida_branding_addon_catalog_console.md)
and
[employee POS frontend](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon/employee_pos_frontend.md)
respectively.

---

## 3. Sub-modules

| Sub-module | Component | Responsibility | Detailed documentation |
| --- | --- | --- | --- |
| Manager console | `LrAdminScreen` | Nine-tab manager console: summary, floor and reservations, printing, payments, reports and Z cut, terminal settings, system telemetry, cash drawer and bank deposit | [Manager console](pos_admin_frontend_screens/pos_admin_frontend_screens_admin_console.md) — tab-by-tab map, per-tab RPC calls, state shape, drawer/deposit flows, config read/save/export/import, Z-cut printing |
| Inventory screen | `LrInventoryScreen` | Stock visibility, minimum-stock and 86 toggles, ingredient 86 cascade (both directions), waste logging, physical counts, event retry | [Inventory screen](pos_admin_frontend_screens/pos_admin_frontend_screens_inventory.md) — filter/derivation logic, the 86 cascade and reverse-cascade dialogs, waste and count workflows, event retry loop |

Sections 4 to 9 of this page describe what the two screens have in common
(permission probe, request lifecycle, toast and dialog conventions, browser-side
export/print helpers, QA coverage). Anything specific to one screen — the console's
nine tabs and their RPCs, or the inventory screen's 86 cascade — is documented in
the sub-module pages above rather than here.

```mermaid
flowchart TD
    subgraph Module["pos_admin_frontend_screens"]
        A["LrAdminScreen<br/>9 tabs, read + admin writes"]
        B["LrInventoryScreen<br/>stock, 86, waste, counts"]
    end
    A -->|"openInventory()"| B
    B -->|"back()"| A
```

The two screens share three conventions and nothing else; there is no shared helper
module inside the addon. The duplicated pieces are `errorMessage`-style error
extraction (admin screen reuses `@la_recaida_branding/js/utils`, the inventory
screen keeps a local `errorMessage`), the `ConfirmationDialog` confirmation
pattern, and a three-second toast helper (`showToast` exists only in the inventory
screen; the console uses `pos.notification.add` directly).

---

## 4. End-to-end request lifecycle

```mermaid
sequenceDiagram
    autonumber
    participant U as Operator
    participant S as Screen (OWL)
    participant O as POS ORM service
    participant C as pos.config RPC
    participant M as Model layer

    U->>S: open the page from the sidebar
    S->>O: call pos.config lr_admin_access with config id
    O->>C: lr_admin_access(config_id)
    C-->>S: can_access, can_view, can_manage
    alt can_view is false
        S->>S: stop, render nothing (auditor-only entry)
    else can_view is true
        S->>O: call pos.config lr_admin_snapshot
        O->>C: lr_admin_snapshot(config_id)
        C->>M: today orders, session, floors, printers, checklist
        C-->>S: snapshot payload
        U->>S: click a tab
        S->>O: tab-specific RPC (reports / config / system / reservations)
        O->>C: guarded method
        C->>M: read or validated write
        C-->>S: payload or error message
        S->>S: refresh state and show toast
    end
```

The critical property is that the *first* server call is a permission probe, not a
data load. `LrAdminScreen._init()` deliberately asks
`pos.config.lr_admin_access` instead of using `user.hasGroup`, because — as the
comment in the code states — the POS bundle does not ship the complete
`session_info.groups`, and `hasGroup` returns wrong answers for managers. The
three returned flags drive all client-side gating:

| Flag | Client effect |
| --- | --- |
| `can_access` | `false` → the screen renders nothing further (no error, no spinner) |
| `can_view` | `false` while `can_access` is `true` → the user entered through a *section* permission (auditor), so the console stops at the probe |
| `can_manage` | mirrored into `state.canManage` and into the snapshot's `can_manage`; used to hide or disable write controls |

Client-side gating is a convenience only. Every write RPC re-checks the tier on the
server (`_lr_admin_require_manager`, `_lr_admin_require_viewer`,
`_lr_inventory_require_user`), so a tampered browser cannot escalate. See
[the permission model](pos_admin_backend_models/pos_admin_backend_models_console_api.md)
for the tiers and their backing groups.

---

## 5. Shared UX conventions

* **State container** — both screens use a single `proxy({...})` object created in
  `setup()`, plus `onMounted` to kick off the first load. In the inventory screen
  `onWillUnmount` clears the toast timer; the console has no teardown.
* **Lazy tab loading** — the console loads only the snapshot up front. `salon`,
  `reportes`, `ajustes`/`impresion` and `sistema` each fetch their own payload the
  first time the tab is opened, both from `_init()` and from `setTab()`.
* **Reload-after-write** — every successful mutation calls `load()` (or the
  tab-specific loader) before toasting, so the visible state always comes from the
  server rather than from optimistic local edits. `refresh()` re-runs the current
  tab's loader.
* **Toasts** — success messages use `{ type: "success" }`, failures
  `{ type: "danger" }`. The inventory screen additionally keeps a `toast` string in
  state rendered inline (`.lr-inv-message`), auto-cleared after 3 s.
* **Destructive confirmation** — deletions (printer delete) and the two 86 cascade
  offers go through `pos.dialog.add(ConfirmationDialog, {...})` with an explicit
  `confirm` / `cancel` callback and `backdrop: true`. Cancelling is always a no-op
  by design: the cascade is never automatic.
* **Error surfacing** — `errorMessage(error, fallback)` from
  `@la_recaida_branding/js/utils` normalises RPC failures (the Odoo `data.message`
  shape) into a single readable Spanish sentence; the inventory screen implements
  its own equivalent.
* **Defensive numeric coercion** — the console re-exports `toInt` from the branding
  utils (`toInt(this.state.drawerEmployeeId, 0)`), and both screens reject
  `NaN` results before calling a write RPC.
* **No free-text HTML** — the only place the screens build HTML (the Z-cut print
  document) runs every interpolated value through `escapeHtml()` before writing it
  into the popup.

---

## 6. Client-side file and print helpers

Two export paths are implemented entirely in the browser once the RPC returns its
payload:

| Helper | Used by | Mechanism |
| --- | --- | --- |
| `downloadBlob(content, filename, type)` | `exportReportsCsv`, `exportReportsPdf` | `Blob` → `URL.createObjectURL` → synthetic `<a download>` click → `URL.revokeObjectURL` |
| inline blob block in `exportConfig()` | terminal config export | same mechanism, written inline rather than through the helper |
| `printZ(session)` | Reports | builds an 80 mm-wide HTML document from `lr_session_z` and calls `window.print()` in a popup (`width=380,height=680`); a blocked popup produces a danger toast |

The PDF export receives a base64 string and decodes it with
`Uint8Array.from(atob(encoded), ...)` before downloading; the CSV is returned as
plain text with `text/csv;charset=utf-8`. The heavy lifting — reportlab for the
PDF, `csv` with `;` delimiters and spreadsheet-formula neutralisation for the CSV —
happens server side; see
[the console API](pos_admin_backend_models/pos_admin_backend_models_console_api.md).

Logo upload in the Ajustes tab is validated *twice*: the client rejects non-image
MIME types and files over 2 MB before reading, and the RPC re-validates the base64
payload, its size and its decodability before writing `pos.config.custom_logo`.
`ticketLogoUrl()` re-wraps the stored base64 into a `data:image/png;base64,` URL
unless it already carries a `data:` prefix.

---

## 7. How the screens are verified

| Layer | Where |
| --- | --- |
| Browser smoke test — every POS screen loads with zero console errors, including `/admin/` and `/inventory/` | `qa/specs/screens.spec.mjs`, run with `npm run test:screens` |
| Inventory screen — heading, search label, error-free load, `Bajo stock` filter toggling to `.lr-active` | `qa/specs/inventario.spec.mjs`, run with `npm run test:inventario` |
| Manual 86-cascade checklist (dialogs, toasts, reverse cascade, provenance) | [checklist-cascada-86.md](../../checklist-cascada-86.md) |
| Backend unit tests for cascade and release | `extra-addons/la_recaida_inventory/tests/test_86_cascade.py`, `test_86_release.py` |
| Static UI audit script | `scripts/ui_check.sh` (see [odoo operations and data scripts](../../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts.md)) |
| Screenshots of the console, inventory, printers, settings and system tabs | `capturas/consola-admin.png`, `capturas/inventario.png`, `capturas/impresoras.png`, `capturas/configuracion.png`, `capturas/sistema.png` |

The QA scripts are declared in `qa/package.json`; write-enabled specs
(`test:writes`, `test:dividir`, `test:reembolso`) are gated behind
`QA_ALLOW_WRITES=1`, and the inventory spec is intentionally read-only — it never
logs waste, counts or 86 changes.

---

## 8. Design notes and boundaries

* **Reports stay in this addon for now.** The report and Z-cut RPCs are served by
  `la_recaida_pos_admin` because `la_recaida_audit → la_recaida_pos_admin` and
  `la_recaida_inventory → la_recaida_pos_admin` already exist; adding the reverse
  edge would create a module cycle. The reasoning and the migration plan are
  recorded in
  [ADR 0001 — los reportes permanecen en `la_recaida_pos_admin`](../../adr/0001-reportes-en-pos-admin-hasta-etapa-4.md).
  Consequence for this module: the Reportes tab must keep working against the
  current RPC names until that ADR is superseded.
* **Audit visibility is narrower than the console.** The Sistema tab's audit table
  is only populated for users in `base.group_system`; for a plain POS manager the
  `audit` array comes back empty and `can_view_audit` is `false`. The client
  renders whatever the server sends and does not filter.
* **The sidebar is the entry point.** Navigation into these screens happens through
  the branding shell's sidebar items (`.lr-nav-item`), which the QA spec clicks. The
  shell itself is documented in
  [POS navigation shell](../la_recaida_branding_addon/la_recaida_branding_addon_pos_navigation_shell.md).
* **Terminal settings edited here are the same `pos.config` fields** the backend
  control-center wizard writes; both views read and write the same
  `ir.config_parameter` keys for the onboarding checklist, so a checkbox ticked in
  the POS shows up in the Odoo form. See
  [control center](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_config_addon/la_recaida_pos_config_control_center.md).

---

## 9. Related documentation

* [POS Admin addon](../la_recaida_pos_admin_addon.md) — module overview
* [POS Admin console API](pos_admin_backend_models/pos_admin_backend_models_console_api.md) — the RPC surface these screens call
* [Session deposit controls](pos_admin_backend_models/pos_admin_backend_models_session_deposit_controls.md) — deposit fields behind the Reportes tab
* [Audit rule bootstrap](pos_admin_backend_models/pos_admin_backend_models_audit_rule_bootstrap.md) — 86 thresholds, recompute trigger, audit rules
* [Customer display controller](customer_display_controller.md) — the second screen opened from the Ajustes tab
* [Manager console sub-module](pos_admin_frontend_screens/pos_admin_frontend_screens_admin_console.md)
* [Inventory screen sub-module](pos_admin_frontend_screens/pos_admin_frontend_screens_inventory.md)
