# Order Pay Role and Receipts

Server-side layer of the `la_recaida_branding` addon that governs **who may move money**
on a POS order and **how the "cuenta" (bill) is produced**. It contains three cooperating
pieces:

| Piece | Component | Responsibility |
|---|---|---|
| Payment role guard | `pos.order` (`PosOrder`) | Rejects payment writes coming from POS roles that cannot charge (e.g. `supervised` / comandero). |
| Receipt / pre-cuenta | `pos.order` (`PosOrder`) | Builds a printable HTML *pre-cuenta* for draft orders and gates reprinting of paid orders to managers. |
| Receipt permission probe | `lr.pos.receipt.print` (`PosOrderReceiptPrint`) | Boolean RPC consulted by the POS frontend to know if the logged user may reprint, without exposing the user/group list. |
| Day boundary helper | `lr_dates.lr_day_bounds` | Converts a local `[start_date, end_date)` window into Odoo's UTC-naive `Datetime` convention. |

> This page is the *backend* half of the La Recaída order lifecycle. The POS shell that
> triggers these methods lives in
> [POS shell](la_recaida_branding_addon_pos_shell.md); the catalog/back-office
> permissions live in
> [Catalog backoffice](la_recaida_branding_addon_catalog_backoffice.md).

---

## 1. Where the module sits

`la_recaida_branding` is the **base** addon of the La Recaída stack: every other
`la_recaida_*` addon depends on it (directly or transitively). This sub-module therefore
deliberately re-implements the small helpers it needs (`_lr_actor_employee`) instead of
importing them from
[la_recaida_employees](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md),
which would create a circular dependency.

Addon manifest: `extra-addons/la_recaida_branding/__manifest__.py`

```text
depends = ["point_of_sale", "pos_restaurant", "pos_hr", "l10n_mx", "stock", "hr"]
data    = ["views/lr_actions.xml", "views/pos_title_views.xml", "views/pos_receipt_views.xml"]
```

The dependencies explain the fields used here: `config.module_pos_hr`,
`pos.session.logged_employee_ids` (`pos_hr`), `table_id.table_number` and
`floating_order_name` (`pos_restaurant`).

```mermaid
flowchart TB
    subgraph BRANDING["la_recaida_branding (this module)"]
        direction TB
        PO["pos.order<br/>PosOrder"]
        PR["lr.pos.receipt.print<br/>PosOrderReceiptPrint"]
        DATES["lr_dates.lr_day_bounds"]
        RUSERS["res.users<br/>lr_is_pos_manager"]
    end

    subgraph CORE["Odoo core / community"]
        POS["point_of_sale<br/>pos.order / pos.session"]
        POSHR["pos_hr<br/>module_pos_hr, logged_employee_ids"]
        POSR["pos_restaurant<br/>table_id, floating_order_name"]
        GROUP["point_of_sale.group_pos_manager"]
    end

    subgraph SIBLINGS["Sibling La Recaída addons"]
        EMP["la_recaida_employees<br/>_lr_check_pay_capability, lr_can_pay"]
        OPS["la_recaida_pos_ops<br/>lr.pos.operation"]
        ADMIN["la_recaida_pos_admin<br/>pos.order extensions"]
    end

    PO --> RUSERS
    PO --> POS
    PO --> POSHR
    PO --> POSR
    PR --> GROUP
    RUSERS --> GROUP
    EMP --> RUSERS
    PO -.->|"same model, distinct guard name"| EMP
    DATES -.->|"used for today bounds"| EMP
    OPS -.->|"audit trail of overrides"| PO
```

---

## 2. Component inventory

| File | Symbol | Kind |
|---|---|---|
| `models/__init__.py` | — | Import order: `lr_dates`, `pos_config`, `pos_order`, `product_template`, `res_users` |
| `models/lr_dates.py` | `lr_day_bounds(tz_name, start_date, end_date)` | Module-level function |
| `models/pos_order.py` | `PosOrder` (`_inherit = "pos.order"`) | Model extension |
| `models/pos_order.py` | `PosOrderReceiptPrint` (`_name = "lr.pos.receipt.print"`) | `models.AbstractModel` |

---

## 3. Payment role guard

### 3.1 Role vocabulary

```python
LR_PAY_ROLES = ("cashier", "manager", "restrictive")
_LR_PAY_WRITE_COMMANDS = (0, 1, 4, 5, 6)
```

* **Roles that may move money**: `cashier`, `manager`, `restrictive`.
* **`supervised`** (the *comandero*) takes orders and fires comandas but **cannot charge**.
* The role vocabulary mirrors the role lists on `pos.config`
  (`cashier_employee_ids`, `manager_employee_ids`, `restrictive_employee_ids`,
  `supervised_employee_ids`); the canonical role semantics and capability presets are
  documented in
  [la_recaida_employees](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md).

### 3.2 Actor resolution — `_lr_actor_employee(config=None)`

Identity is **never** taken from client-supplied context as proof. The resolution ladder is:

```mermaid
flowchart TD
    A["Request arrives"] --> B{"env.user.employee_id set?"}
    B -->|"yes"| R1["return that employee"]
    B -->|"no"| C{"context current_cashier_id?"}
    C -->|"no"| NONE["return empty recordset"]
    C -->|"yes"| D{"employee exists?"}
    D -->|"no"| NONE
    D -->|"yes"| E{"user is POS manager?"}
    E -->|"yes"| R2["return the hint employee"]
    E -->|"no"| F{"employee has a res.users?"}
    F -->|"yes"| G{"employee.user_id == env.uid?"}
    G -->|"yes"| R3["return the employee"]
    G -->|"no"| NONE
    F -->|"no"| H["search an opened pos.session<br/>with logged_employee_ids = employee<br/>(+ config_id when config given)"]
    H -->|"found"| R4["return the employee"]
    H -->|"not found"| NONE
```

Key consequences:

* `current_cashier_id` from the context is a **hint only**, usable when the authenticated
  user has no linked employee, and only if the employee is actually logged into an open
  session (of the given POS when `config` is provided) — or the caller is a manager.
* The same algorithm exists in `hr.employee._lr_actor_employee` of `la_recaida_employees`;
  keeping a local copy avoids a branding → employees dependency.

### 3.3 Role lookup — `_lr_sync_pay_role()`

| Situation | Result |
|---|---|
| `config.module_pos_hr` is off | `"manager"` (guard disabled — no per-employee identity) |
| No resolvable actor | `"none"` (fail-closed, never "manager by default") |
| Actor in `cashier_employee_ids` | `"cashier"` |
| Actor in `manager_employee_ids` | `"manager"` |
| Actor in `restrictive_employee_ids` | `"restrictive"` |
| Actor in none of the lists | `"supervised"` |

### 3.4 Guard — `_lr_check_pay_role(payments)`

```mermaid
sequenceDiagram
    autonumber
    participant FE as POS frontend
    participant PO as pos.order
    participant ACT as _lr_actor_employee
    participant ROLE as _lr_sync_pay_role

    FE->>PO: create/write with payment_ids
    PO->>PO: _lr_has_pay_write_commands(payment_ids)
    alt only read/link commands (2, 3) or empty
        PO-->>FE: continue (no payment change)
    else any of 0, 1, 4, 5, 6
        PO->>PO: config_id.module_pos_hr?
        PO->>ACT: resolve actor
        alt no actor
            PO-->>FE: continue (no role information)
        else actor found
            PO->>ROLE: role in LR_PAY_ROLES?
            alt role is cashier / manager / restrictive
                PO-->>FE: continue
            else supervised / none
                PO-->>FE: AccessError "El cobro se hace en Punto de venta con un cajero."
            end
        end
    end
```

* Hooked from both `create()` (validates `vals_list[].payment_ids`) and `write()`
  (`vals.get("payment_ids")`).
* Only x2many commands that **mutate** the payment list are considered: `0` (create),
  `1` (update), `4` (link), `5` (clear), `6` (set). Commands `2`/`3` (delete/unlink) or a
  missing `payment_ids` key let the call pass untouched — this is what keeps plain
  `write({"state": ...})` calls working.

### 3.5 Why the guard has its own name (MRO note)

`la_recaida_employees` defines `_lr_check_pay_capability(vals)` on the *same model*.
That guard evaluates the **effective capability** (`lr_can_pay`, receives the full `vals`
dict). Reusing the same method name from this module would shadow one guard in the MRO
**and change the argument contract** (list of commands vs. dict), breaking every `write`
that does not carry `payment_ids`.

The two guards therefore **coexist by design**:

| Layer | Method | Question it answers |
|---|---|---|
| `la_recaida_branding` (here) | `_lr_check_pay_role(payments)` | Does the actor's **POS role** allow charging? |
| `la_recaida_employees` | `_lr_check_pay_capability(vals)` | Does the actor hold the **effective capability** `lr_can_pay` (active + role + flag + open drawer rules)? |

Both run on `write()` regardless of module load order, because both call `super()`. The
employee-side guard also adds drawer/ownership checks (`lr_require_open_drawer`,
`lr.pos.cash.drawer`) — see
[la_recaida_employees](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md).

---

## 4. Receipts: pre-cuenta and reprint

### 4.1 `PosOrder.lr_receipt()`

Called from the POS frontend and from a server action. Behaviour depends on `state`:

```mermaid
flowchart TD
    S["lr_receipt() on one order"] --> C{"state == cancel?"}
    C -->|"yes"| E1["UserError:<br/>La cuenta esta cancelada"]
    C -->|"no"| D{"state != draft?<br/>(paid / done / invoiced)"}
    D -->|"yes"| M{"env.user.lr_is_pos_manager()?"}
    M -->|"no"| E2["AccessError:<br/>Solo un encargado puede reimprimir"]
    M -->|"yes"| FISCAL["action_pos_order_receipt()<br/>fiscal receipt (QWeb + printer)"]
    D -->|"no"| H["Build HTML pre-cuenta:<br/>header + lines table + total<br/>+ 'no es factura' notice"]
    H --> RET["return {label: 'Pre-cuenta', html: ...}"]
```

* **Draft order** → an HTML *pre-cuenta* rendered in server-side Python. Every dynamic
  value is escaped with `odoo.tools.html_escape` (product name, quantity, currency
  amounts, order label). The HTML explicitly states *"Cuenta abierta: este documento no es
  una factura."*
* **Non-draft order** → delegates to Odoo's native `action_pos_order_receipt()`, guarded
  by the manager check. Managers only.
* **Cancelled order** → `UserError`.
* Quantities that are whole numbers are printed without a decimal part
  (`str(int(qty))`); amounts go through `currency_id.format()`.

### 4.2 Order label — `_lr_receipt_name()`

Composition of the printable identifier, skipping empty parts, joined with `" / "`:

1. `Mesa <table_number>` when the order is seated (`pos_restaurant.table_id`).
2. `floating_order_name` (Barra / Para llevar tab name).
3. `pos_reference`.

```mermaid
flowchart LR
    T["table_id.table_number"] --> J["' / '.join(non-empty parts)"]
    F["floating_order_name"] --> J
    P["pos_reference"] --> J
    J --> L["'Mesa 4 / Juan / 00012-001-0001'"]
```

### 4.3 `lr.pos.receipt.print` — permission probe

```python
class PosOrderReceiptPrint(models.AbstractModel):
    _name = "lr.pos.receipt.print"

    @api.model
    def lr_can_print_receipt(self):
        return self.env.user.has_group("point_of_sale.group_pos_manager")
```

An `AbstractModel` exists purely to expose a **boolean RPC** to the POS frontend. Why a
separate model:

* The POS bundle cannot call `res.users.has_group` from the client, and shipping the
  manager group's user list to the client would leak information.
* The probe answers one question — *"may the logged user reprint a charged bill?"* — and
  nothing else. The server-side check is still enforced inside `lr_receipt()`, so the UI
  probe is never the security boundary.

### 4.4 Frontend call path (context)

`extra-addons/la_recaida_branding/static/src/js/pos_sidebar.js` (`LrOrderHeader`) drives
the flow; the full shell is documented in
[POS shell](la_recaida_branding_addon_pos_shell.md).

```mermaid
sequenceDiagram
    autonumber
    participant U as Cashier
    participant H as LrOrderHeader (POS)
    participant S as pos.session/pos.order (RPC)
    participant P as pos.order server

    U->>H: tap "Cuenta"
    H->>H: showBill() -> lines exist and state != cancel
    alt order.state == draft
        H->>S: syncAllOrders(force=true) so the order exists server-side
        H->>P: data.call("pos.order", "lr_receipt", [order.id])
        P->>P: _lr_check_pay_role? (no) / build HTML
        P-->>H: {label, html}
        H->>U: lrOpenBillWindow(pos, label, html)
    else order already paid / done
        H->>U: window.open("/pos/receipt/<id>?company_id=...")
        Note over U,P: server action/URL enforces manager group
    end
```

The XML data file `extra-addons/la_recaida_branding/views/pos_receipt_views.xml` binds an
`ir.actions.server` named **"Imprimir cuenta"** on `point_of_sale.model_pos_order`
(list & form views) whose code is `action = records[:1].lr_receipt()` — the same entry
point reachable from the back office.

---

## 5. Day boundary helper — `lr_day_bounds`

`extra-addons/la_recaida_branding/models/lr_dates.py`

```python
def lr_day_bounds(tz_name, start_date, end_date) -> tuple[datetime, datetime]
```

* Converts a **local, half-open** date window `[start_date, end_date)` in the user's
  timezone into **UTC-naive** datetimes (Odoo stores `Datetime` as UTC naive).
* `tz_name` falls back to `"UTC"` when empty; uses `zoneinfo.ZoneInfo`, start of day
  (`time.min`) for both bounds, then `astimezone(UTC).replace(tzinfo=None)`.
* Purpose: convert the day boundary **once, in one place**, so every "today" aggregation
  agrees (attendance hours, per-employee sales/tips, dashboards).
* Consumers: `la_recaida_employees` (`HrEmployee._lr_today_bounds`) and any report that
  needs "today in the bar's local time". See
  [la_recaida_employees](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md).

```mermaid
flowchart LR
    A["start_date / end_date (local)"] --> B["ZoneInfo(user tz or UTC)"]
    B --> C["datetime.combine(date, time.min, tzinfo=tz)"]
    C --> D["astimezone(UTC)"]
    D --> E["replace(tzinfo=None)"]
    E --> F["(utc_start, utc_end) for search domains"]
```

---

## 6. Integration contract with sibling addons

| Counterpart | Contract used here |
|---|---|
| `res.users.lr_is_pos_manager()` (this addon, [Catalog backoffice](la_recaida_branding_addon_catalog_backoffice.md)) | Single authority for "POS manager": `point_of_sale.group_pos_manager` **or** `base.group_system`. Used by `lr_receipt()` and by `_lr_actor_employee()`. |
| `pos.config` role lists (`la_recaida_employees`) | Source of the role used by `_lr_sync_pay_role()`. |
| `hr.employee._lr_check_pay_capability` (`la_recaida_employees`) | Runs alongside `_lr_check_pay_role` on `pos.order.write`; **distinct method name is mandatory** (§3.5). |
| `lr.pos.operation` (`la_recaida_pos_ops`) | Audit trail for approved overrides (manager-PIN authorisations, preset changes). Overrides approved by PIN land there, not here. |
| POS frontend (`pos_sidebar.js`, `payment_feedback.js`) | Calls `lr_receipt`, probes `lr.pos.receipt.print.lr_can_print_receipt`, and renders the return value in a bill window. |

```mermaid
flowchart LR
    subgraph WRITE["pos.order.write(vals)"]
        direction TB
        G1["branding<br/>_lr_check_pay_role(payment_ids)"]
        G2["employees<br/>_lr_check_order_actor(lines)<br/>_lr_check_pay_capability(payment_ids)<br/>_lr_check_cancel_actor(state)"]
        G3["pos_admin / inventory / kds<br/>model extensions"]
        SUP["super().write(vals) -> core"]
    end
    G1 --> G2 --> G3 --> SUP
    G2 -.->|"PIN approval path"| OPS["lr.pos.operation"]
```

---

## 7. Security properties (summary)

1. **No client-side identity trust.** `current_cashier_id` is a hint validated against
   `env.user.employee_id`, the employee's `user_id`, or an open `pos.session`
   (`logged_employee_ids`).
2. **Fail-closed role.** An actor with no recognised role is treated as `supervised`
   (cannot pay) — never as manager.
3. **Manager check is re-verified server-side** even when the frontend already offered the
   button (`lr_can_print_receipt` is advisory).
4. **Escaped output.** The pre-cuenta HTML escapes every dynamic string with
   `html_escape`; amounts are formatted through `currency_id.format`.
5. **No data leakage through the probe model.** `lr.pos.receipt.print` returns a boolean,
   not users or groups.
6. **sudo policy.** Only the role-list read uses `config_id.sudo()`; the actor's session
   lookup uses `sudo()` for the same reason (authority check, not data read).

---

## 8. Extension points

| To change… | Edit |
|---|---|
| Which roles may charge | `PosOrder.LR_PAY_ROLES` |
| Which x2many commands count as a payment mutation | `PosOrder._LR_PAY_WRITE_COMMANDS` |
| Pre-cuenta layout | The HTML template string in `PosOrder.lr_receipt()` |
| Bill header text | `PosOrder._lr_receipt_name()` |
| Who may reprint | `res.users.lr_is_pos_manager()` (single authority — do not redefine elsewhere) |

> Do **not** rename `_lr_check_pay_role` to `_lr_check_pay_capability`; see §3.5.

---

## 9. Related documentation

* Parent: [la_recaida_branding addon](../la_recaida_branding_addon.md)
* [Catalog backoffice](la_recaida_branding_addon_catalog_backoffice.md) — `lr_is_pos_manager`, catalog permissions, `pos.config` helpers.
* [POS shell](la_recaida_branding_addon_pos_shell.md) — `LrOrderHeader` bill/pay/comanda buttons.
* [POS screens](la_recaida_branding_addon_pos_screens.md) — catalog and tools screens.
* [Readable errors](la_recaida_branding_addon_readable_errors.md) — how the `AccessError`/`UserError` messages raised here are surfaced to the cashier.
* [la_recaida_employees addon](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md) — roles, capability presets, drawer rules, `_lr_check_pay_capability`, `lr_day_bounds` consumers.
* [la_recaida_pos_ops addon](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md) — `lr.pos.operation` audit trail.
* [Operational scripts](../../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_pos_data_and_session_fixes.md) — `fix_tip_product.py`, session close/cleanup helpers used around the same POS data.
