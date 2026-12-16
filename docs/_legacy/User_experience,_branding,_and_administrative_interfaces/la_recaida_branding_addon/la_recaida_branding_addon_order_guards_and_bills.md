# Order Guards and Bills (`la_recaida_branding`)

This page documents the slice of the **La Recaída Branding** addon that protects *who may
move money on a POS order* and *how a bill (pre-cuenta / receipt) is produced*, together with
the client-side "comanda" (station ticket) state helper used to decide **what still has to be
sent to bar/kitchen**.

Everything here lives in `extra-addons/la_recaida_branding/`:

| Concern | Artefact | Type |
| --- | --- | --- |
| Model registration | `models/__init__.py` | Python package |
| Server-side payment guard, bill renderer, reprint permission | `models/pos_order.py` | `pos.order`, `lr.pos.receipt.print` |
| Pending-work / delta computation for comandas | `static/src/js/comanda.js` | Odoo module (ESM) |
| Consumer of the comanda helpers, bill printing flows | `static/src/js/pos_sidebar.js` | OWL components (`LrOrderHeader`, `LrSalonCart`) |
| Backend "Imprimir cuenta" server action | `views/pos_receipt_views.xml` | XML data |
| Asset bundling | `__manifest__.py` (`point_of_sale._assets_pos`) | Manifest |

> The rest of the addon (catalog console helpers, notification/text sanitising, POS shell,
> dark-mode and branding CSS) is documented in the sibling pages
> [catalog console](la_recaida_branding_addon_catalog_console.md),
> [readable feedback](la_recaida_branding_addon_readable_feedback.md) and
> [POS navigation shell](la_recaida_branding_addon_pos_navigation_shell.md).

---

## 1. Where this module sits

`la_recaida_branding` is the "identity + guard rails" layer of the La Recaída POS. It depends on
`point_of_sale`, `pos_restaurant`, `pos_hr`, `l10n_mx`, `stock` and `hr`
(`extra-addons/la_recaida_branding/__manifest__.py`), so `pos_hr` role lists
(`manager_employee_ids`, `cashier_employee_ids`, `restricted/supervised` lists on `pos.config`)
and the KDS line fields (`kds_sent_at`, `kds_station`) are available to it at runtime.

```mermaid
flowchart LR
    subgraph Branding["la_recaida_branding"]
        PO["models/pos_order.py<br/>pos.order guards + lr_receipt"]
        RP["lr.pos.receipt.print<br/>lr_can_print_receipt"]
        COM["static/src/js/comanda.js<br/>pending/delta helpers"]
        SB["static/src/js/pos_sidebar.js<br/>LrOrderHeader / LrSalonCart"]
    end

    EMP["la_recaida_employees<br/>_lr_check_pay_capability<br/>hr.employee capacities"]
    KDS["la_recaida_kds<br/>kds_sent_at / kds_station<br/>kds.print + board"]
    ADM["la_recaida_pos_admin<br/>dashboard, reports, Z cut"]
    RU["models/res_users.py<br/>lr_is_pos_manager"]

    PO -->|"role guard (write)"| SB
    SB -->|"RPC pos.order/lr_receipt"| PO
    SB --> COM
    COM -->|"reads kds_sent_at, kds_station"| KDS
    SB -->|"sendOrderInPreparation -> line create/write"| KDS
    PO -.->|"same write() chain, own method name"| EMP
    PO --> RU
    KDS -.->|"kds_sent_at feeds metrics"| ADM
```

Two independent layers cooperate on the same `pos.order.write()`:

* **Branding (this module)** decides by **POS role** whether the actor may touch `payment_ids`,
  and renders/reprints bills.
* **Employees (`la_recaida_employees`)** decides by **effective capability**
  (`lr_can_pay`, `lr_can_take_orders`, `lr_can_delete_order`) and cash-drawer ownership.
  See [POS employee operations](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon/pos_employee_operations.md).

---

## 2. Payment-role guard (`pos.order`)

### 2.1 Roles that may move money

`PosOrder.LR_PAY_ROLES = ("cashier", "manager", "restrictive")`. The *comandero*
(`supervised` role) may take orders and fire comandas but **must not collect payment**: charging
belongs to the Point-of-Sale workstation. Any other value — including `"none"` — is denied
(fail-closed).

### 2.2 Actor resolution — `_lr_actor_employee(config=None)`

Identity is resolved from the **authenticated user**, never from the payload:

1. `self.env.user.employee_id` — the normal, trusted path.
2. Otherwise the context key `current_cashier_id` is treated only as a *hint*
   (it is client-supplied and could be injected over RPC):
   * a POS manager (`lr_is_pos_manager()`) may impersonate the hinted employee;
   * an employee bound to a user is accepted only if `employee.user_id == env.uid`;
   * an employee without a user is accepted only if they are in `logged_employee_ids` of an
     **open** `pos.session` — and, when a `config` is given, of *that* POS.
3. Otherwise an empty recordset is returned and the guard denies.

### 2.3 Role resolution — `_lr_sync_pay_role()`

* If the POS has `module_pos_hr` disabled → `"manager"` (guard becomes a no-op).
* No identifiable actor → `"none"` (deny, never default to manager).
* Otherwise the actor is looked up in `config.cashier_employee_ids`,
  `manager_employee_ids`, `restrictive_employee_ids`; falling through means `"supervised"`.

### 2.4 Detecting payment mutations — `_lr_has_pay_write_commands(payments)`

Only x2many commands that change the payment list count: `_LR_PAY_WRITE_COMMANDS = (0, 1, 4, 5, 6)`
(create / update / link / unlink / set). Commands are read defensively — malformed entries are
skipped instead of raising.

### 2.5 Enforcement — `_lr_check_pay_role(payments)` on `create()` and `write()`

```mermaid
sequenceDiagram
    participant POS as "POS client"
    participant W as "pos.order.write()"
    participant G as "la_recaida_branding guard"
    participant E as "la_recaida_employees guard"

    POS->>W: write(payment_ids=[Command.create(...)])
    W->>G: _lr_check_pay_role(vals.get(payment_ids))
    alt module_pos_hr off or no payment write commands
        G-->>W: return (allowed)
    else no actor identified
        G-->>W: return (allowed here, denied by other layers)
    else actor role = supervised or none
        G-->>POS: AccessError("El cobro se hace en Punto de venta con un cajero.")
    else role in cashier/manager/restrictive
        G-->>W: continue
    end
    W->>E: _lr_check_pay_capability(vals)
    E->>E: lr_can_pay capability + open cash drawer checks
    E-->>W: continue or AccessError
    W-->>POS: super().write(vals)
```

**Method-name contract.** The guard is deliberately named `_lr_check_pay_role`, *not*
`_lr_check_pay_capability`. `la_recaida_employees` defines `_lr_check_pay_capability(vals)` on
the same model (it receives the whole `vals` dict); reusing that name would shadow the guard in
the MRO and invert the argument contract (list of commands vs dict), breaking every `write()`
that does not carry `payment_ids`. Both guards coexist: **role here, effective capability there.**

**Behavioural caveat (verified in code).** In `create()`, `_lr_check_pay_role` is invoked on the
*empty* recordset (`self` of `@api.model_create_multi`), so `self.config_id.module_pos_hr`
evaluates falsy and the check short-circuits before any `AccessError`. Creation-time
enforcement therefore comes from `la_recaida_employees`' `create()`, which reads `config_id`
from `vals`. `write()` is where the branding role guard is effective.

### 2.6 Manager authority

Re-print permissions rely on `res.users.lr_is_pos_manager()`
(`models/res_users.py`), the single authority used by every `la_recaida_*` module: it returns
true for `point_of_sale.group_pos_manager` **or** `base.group_system` (break-glass). See
[catalog console](la_recaida_branding_addon_catalog_console.md) for the other helpers built on
top of it.

---

## 3. Bills: pre-cuenta and receipt (`lr_receipt`)

### 3.1 Decision table

| Order state | Behaviour | Failure mode |
| --- | --- | --- |
| `cancel` | Refuses | `UserError("La cuenta esta cancelada: no hay nada que imprimir.")` |
| `draft` | Builds an HTML **pre-cuenta** (not a fiscal document) | — |
| `paid` / `done` | Delegates to `action_pos_order_receipt()` | non-manager → `AccessError("Solo un encargado puede reimprimir una cuenta cobrada.")` |

```mermaid
flowchart TD
    A["pos.order.lr_receipt()"] --> B{"state == cancel"}
    B -->|yes| B1["UserError: nothing to print"]
    B -->|no| C{"state == draft"}
    C -->|no| D{"user.lr_is_pos_manager()"}
    D -->|false| D1["AccessError: manager only"]
    D -->|true| D2["action_pos_order_receipt()"]
    C -->|yes| E["_lr_receipt_name()"]
    E --> F["HTML table of lines"]
    F --> G["return {label: Pre-cuenta, html}"]
```

### 3.2 Pre-cuenta content

* Title `_lr_receipt_name()`: `Mesa <table_number>` / `floating_order_name` / `pos_reference`,
  joined with ` / ` and skipping empty parts.
* One row per line: `full_product_name or product_id.display_name`, quantity (integer rendering
  when `qty.is_integer()`), `price_subtotal_incl` formatted with the order currency.
* Footer with the order total and the explicit disclaimer
  *"Cuenta abierta: este documento no es una factura."*
* **All interpolated values pass through `html_escape`** — the string is injected into a
  separate browser window by the client, so escaping is the XSS boundary.

### 3.3 Client flow

`LrOrderHeader.printBill()` and `LrSalonCart.printBill()` (`static/src/js/pos_sidebar.js`)
share the same contract:

1. `pos.syncAllOrders({orders:[order], force:true, throw:true})` — the order must exist
   server-side before the bill is rendered.
2. `pos.data.call("pos.order", "lr_receipt", [order.id])`.
3. `lrOpenBillWindow(pos, label, html)` — writes a self-contained HTML document into a
   `window.open("", "_blank", "width=480,height=760")` popup that triggers `window.print()` on
   load. If the browser blocks popups, a `ConfirmationDialog` explains how to allow them.
4. Errors are surfaced through `lrNotifyError` (see
   [readable feedback](la_recaida_branding_addon_readable_feedback.md)).

For non-draft orders the header component does **not** call the RPC: it opens the standard core
receipt page `/pos/receipt/<order.id>?company_id=...` in a new tab, which re-validates the
manager permission server-side in `lr_receipt` when the action is invoked.

### 3.4 Other entry points

* `PosOrderReceiptPrint` (`_name = "lr.pos.receipt.print"`), an `AbstractModel` with
  `lr_can_print_receipt()`, lets the POS ask *"may the current user reprint bills?"* without
  exposing the list of manager users or requiring `session_info` groups on the client. It checks
  `point_of_sale.group_pos_manager` directly (not `lr_is_pos_manager`), so system admins are
  **not** granted reprint via this helper.
* `views/pos_receipt_views.xml` registers the server action **"Imprimir cuenta"**
  (`ir.actions.server`, `action = records[:1].lr_receipt()`), bound to `pos.order` list/form
  views so back-office users can print through the same guarded code path.
* `static/src/js/comanda.js` and the printing assets are shipped inside
  `point_of_sale._assets_pos` (`__manifest__.py`), i.e. they are loaded with every POS bundle.

---

## 4. Comanda state: what still has to be sent to the stations

`static/src/js/comanda.js` is a pure-function helper module (no Odoo services) that answers:
*given an order and a per-line "already sent" legend, what is pending?*

### 4.1 Why a local legend exists

When the POS synchronises, Odoo's `missingRecursive` refresh discards records that already exist
locally, so `kds_sent_at` never appears on a line that was just sent from this device. The
module therefore keeps, per device, a map `line.uuid -> quantity already sent`, persisted in
`sessionStorage` under `LR_SENT_LINES_KEY = "lr_sent_order_lines"`.
`LR_SENT_CAP = 40` caps the number of remembered orders (the current shift, in practice);
`lrSaveLegends` in `pos_sidebar.js` trims the oldest entries.

Lines that come back from the server already sent carry `kds_sent_at`, and `fillLegend`
back-fills the legend with their quantity so the local and server views converge (that is why
the delta printed on sync is never duplicated).

### 4.2 Rules encoded in the helpers

| Rule | Where | Effect |
| --- | --- | --- |
| `qty <= 0` | `needsSend` | never sent |
| `line.kds_station === false` | `needsSend`, `legendFromOrder` | "Sin comanda" product: never pending, never recorded |
| `line.kds_station` undefined (new line) | `needsSend` | counts as pending |
| `line.course_id` exists and `fired` is false | `courseFired` | course not fired yet → its lines are the *next* comanda and are not recorded as sent |

### 4.3 Exported API

| Function | Signature | Purpose |
| --- | --- | --- |
| `fillLegend` | `(order, legend) -> boolean` | Adds legend entries for lines the server already marks `kds_sent_at`; returns `true` when the caller should persist. |
| `pendingLines` | `(order, legend) -> Line[]` | Lines that are new or whose quantity grew since the last send. |
| `pendingQty` | `(order, legend) -> number` | Sum of **deltas** (`qty - sent`), not total quantities. |
| `changedSinceSend` | `(order, legend) -> boolean` | `true` if any pending line **or** any legend entry whose line was deleted or reduced (partial cancellation must reach the station). |
| `legendFromOrder` | `(order) -> Legend` | Snapshot taken right after a send: uuid → qty for lines with a station, positive qty and a fired course. |

`lineQty(line)` prefers `line.getQuantity()` and falls back to `line.qty`, so the helpers work
both on Odoo 20 model instances and on plain objects.

### 4.4 Wiring in the POS shell

`pos_sidebar.js` wraps the helpers with persistence and exposes them to `LrOrderHeader` and
`LrSalonCart`:

```mermaid
flowchart LR
    O["Order (local model)"] --> L["lrSentLegend(order)"]
    L -->|"sessionStorage lr_sent_order_lines"| F["fillLegend"]
    L --> C["lrChangedSinceSend -> sendable()"]
    L --> Q["lrPendingQty -> pendingQty()"]
    O --> W["lrOrderWasSent(order)<br/>kds_sent_at / prepLines / local uuid set"]
    C --> S["sendComanda()"]
    S --> P["pos.sendOrderInPreparation(UpdateLastChange)<br/>byPassPrint: true"]
    P --> SY["pos.syncAllOrders(force, throw)"]
    SY --> M["lrMarkSentLocally(order)<br/>legendFromOrder + uuid registry"]
```

* `sendable()` = has lines **and** (refund or has destination) **and** `pendingChanges()`.
* `sentAlready()` = `lrOrderWasSent(order) && !pendingChanges()`, which is what turns the header
  button into a disabled *"Comanda enviada"*.
* After a successful send the component closes the table view (`pos.setOrder(null)`), leaving
  the order open in its table.
* Server side, the send lands on `pos.order.line.create()/write()` in
  [la_recaida_kds](../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md),
  which stamps `kds_sent_at`, chooses `lr_kds_event` (`new` / `modified` /
  `partial_cancel`) and queues the ticket on the station printer — printing only the delta when
  a quantity is increased.

### 4.5 Corresponding server fields

| Field | Owner | Notes |
| --- | --- | --- |
| `kds_station` | `la_recaida_kds` | computed, stored, indexed; `false` = "Sin comanda" |
| `kds_sent_at` | `la_recaida_kds` | written only by the server: `_lr_check_kds_sent_write` raises for any other writer |
| `kds_state`, `lr_kds_event` | `la_recaida_kds` | technical fields, never writable by the client |
| `_load_pos_data_fields` | `pos.order.line` | appends `kds_sent_at` and `kds_station` so the client can run these helpers |

Because `kds_sent_at` is server-owned, the client-side legend can only ever *predict* pending
work; the authoritative state is the stored `kds_sent_at` that `fillLegend` reads back.

---

## 5. Configuration knobs

| Setting | Location | Effect on this module |
| --- | --- | --- |
| `pos.config.module_pos_hr` | `pos_hr` | When off, the payment role guard is skipped (and `_lr_sync_pay_role` reports `"manager"`). |
| `manager_employee_ids` / `cashier_employee_ids` / `restrictive_employee_ids` / `supervised_employee_ids` | `pos.config`, written only via `la_recaida_employees` | Define the role used by `_lr_sync_pay_role`. |
| `lr_require_open_drawer` | `la_recaida_employees` | Adds a cash-drawer precondition to cash payments (checked in the employees guard, not here). |
| `kds_station` per `pos.category` | `la_recaida_kds` | Determines whether a line generates a comanda at all. |

---

## 6. Error semantics

| Exception | Message | Raised by |
| --- | --- | --- |
| `AccessError` | `El cobro se hace en Punto de venta con un cajero.` | `_lr_check_pay_role` when the role is `supervised` / `none` |
| `AccessError` | `Solo un encargado puede reimprimir una cuenta cobrada.` | `lr_receipt` on non-draft, non-manager |
| `UserError` | `La cuenta esta cancelada: no hay nada que imprimir.` | `lr_receipt` on cancelled orders |

The frontend never re-implements these decisions: it calls `lr_receipt` and renders the returned
`{label, html}`, and surfaces `AccessError`/`UserError` through the friendly notification
pipeline.

---

## 7. Verification

* `qa/package.json` defines `npm run test:writes` (Playwright specs `cobro`, `dividir`,
  `reembolso`), the E2E entry point that exercises payment guards and bill printing against a
  staging database; `npm run test:screens` covers the POS shell.
* Backend-only unit verification of the pure comanda helpers is possible without a browser:
  `changedSinceSend`, `pendingQty` and `legendFromOrder` are side-effect free.
* Related pages: [la_recaida_branding_addon](../la_recaida_branding_addon.md),
  [POS navigation shell](la_recaida_branding_addon_pos_navigation_shell.md),
  [POS employee operations](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon/pos_employee_operations.md),
  [KDS printing](../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon/la_recaida_kds_addon_printing.md).
