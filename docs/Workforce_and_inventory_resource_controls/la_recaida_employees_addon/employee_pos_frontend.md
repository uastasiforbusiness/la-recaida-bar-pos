# Employee POS Frontend

POS-side JavaScript layer of the `la_recaida_employees` addon. It ships four browser assets that, together, answer four questions for the point of sale:

1. **Who can be managed from the POS?** → the *Personal* screen (`LrEmployeeScreen`): directory, KPIs, attendance, role + capability editor, archive/reactivate.
2. **Who is the acting employee behind an RPC?** → `pos_actor_patches.js`: injects `current_cashier_id` into core RPCs that do not carry it (cash moves, order cancellation) and gates the cash-move button by capability.
3. **How does a cashier get supervised actions authorised without logging out?** → `pos_approval.js`: the manager-PIN approval dialog and the context that carries `lr_approver_pin` / `lr_approval_reason` to the server.
4. **How is a blind cash close rendered?** → `pos_blind_close.js`: asks the server for closing data *as the acting cashier*, and prevents the expected cash from leaking into the counting dialog.

> **Trust boundary.** Every file in this module only *shapes* the request so the server can decide. Authorisation, tenancy and capability checks live in Python (`hr.employee`, `pos.session`, `pos.order`, `lr.pos.cash.drawer`). See the parent page [la_recaida_employees_addon](../la_recaida_employees_addon.md), [Pos employee operations](pos_employee_operations.md) and [Employee master data and scheduling](employee_master_data_and_scheduling.md) for the server side.

---

## 1. Asset bundling and loading

All four files are registered in the `point_of_sale._assets_pos` bundle of `extra-addons/la_recaida_employees/__manifest__.py` (`version 20.0.3.11.0`):

```python
"assets": {
    "point_of_sale._assets_pos": [
        "la_recaida_employees/static/src/css/employee_screen.css",
        "la_recaida_employees/static/src/xml/employee_screen.xml",
        "la_recaida_employees/static/src/js/employee_screen.js",
        "la_recaida_employees/static/src/js/pos_approval.js",
        "la_recaida_employees/static/src/js/pos_actor_patches.js",
        "la_recaida_employees/static/src/xml/pos_blind_close.xml",
        "la_recaida_employees/static/src/js/pos_blind_close.js",
    ],
    "web.assets_tests": ["la_recaida_employees/static/tests/tours/*"],
}
```

Load order matters: `pos_approval.js` is applied to the prototypes **before** `pos_actor_patches.js`, so `CashMovePopup._getCashInOutExtraParams` ends up chaining *approval params → cashier id* (see §4.3).

```mermaid
flowchart LR
    subgraph Bundle["point_of_sale._assets_pos"]
        ES["employee_screen.js (LrEmployeeScreen + XML + CSS)"]
        AP["pos_approval.js (lrAskApproval + patches)"]
        AC["pos_actor_patches.js (lrCashierId + patches)"]
        BC["pos_blind_close.js (ClosePosPopup patch)"]
    end
    ES --> REG["registry.category('pos_pages')"]
    REG --> ROUTER["POS router /pos/ui/{config_id}/employees"]
    SIDEBAR["la_recaida_branding LrSidebar (module 'personal')"] --> ROUTER
    AP --> CORE["Core prototypes: PosStore, OrderSummary, TicketScreen, CashMovePopup"]
    AC --> CORE
    BC --> CORE
    ES --> ORM["pos.data.orm.call(...)"]
    CORE --> ORM
    ORM --> SRV["Python: hr.employee / pos.session / pos.order"]
```

---

## 2. Component map

```mermaid
flowchart TB
    subgraph Frontend["static/src/js (this module)"]
        SCR["<b>LrEmployeeScreen</b><br/>employee_screen.js"]
        ACT["<b>lrCashierId</b><br/>pos_actor_patches.js"]
        APR["<b>lrAskApproval</b><br/>pos_approval.js"]
        BLD["<b>blind-close patches</b><br/>pos_blind_close.js"]
    end
    subgraph Backend["la_recaida_employees (Python)"]
        DIR["hr.employee.lr_pos_employee_directory"]
        SAVE["hr.employee.lr_pos_employee_save"]
        ARCH["hr.employee.lr_pos_employee_archive"]
        ATT["hr.employee.lr_pos_employee_attendance"]
        CLOSE["pos.session.get_closing_control_data"]
        CANCEL["pos.order.cancel_order_from_pos"]
        CASHMOVE["pos.session.try_cash_in_out"]
    end
    BRAND["la_recaida_branding/js/utils<br/>errorMessage · initial · toInt"]
    SIDEB["la_recaida_branding LrSidebar"]

    SIDEB --> SCR
    SCR --> BRAND
    SCR --> DIR
    SCR --> SAVE
    SCR --> ARCH
    SCR --> ATT
    ACT --> APR
    ACT --> CANCEL
    ACT --> CASHMOVE
    APR --> CASHMOVE
    BLD --> CLOSE
    DIR -.-> APRPY["hr.employee._lr_approver_from_pin<br/>(PIN throttle, capability check)"]
    APR -.-> APRPY
```

| File | Public symbol | Kind | Primary server counterpart |
|---|---|---|---|
| `employee_screen.js` | `LrEmployeeScreen` | OWL component + `pos_pages` entry | `hr.employee.lr_pos_employee_*` |
| `pos_actor_patches.js` | `lrCashierId` | prototype patches | `pos.order.cancel_order_from_pos`, `pos.session.try_cash_in_out` |
| `pos_approval.js` | `lrAskApproval` | dialog helper + prototype patches | `hr.employee._lr_approver_from_context` |
| `pos_blind_close.js` | (no export) | prototype patches | `pos.session.get_closing_control_data` |

---

## 3. `LrEmployeeScreen` — the *Personal* screen

### 3.1 Registration and navigation

```js
registry.category("pos_pages").add("LrEmployeeScreen", {
    name: "LrEmployeeScreen",
    component: LrEmployeeScreen,
    route: `/pos/ui/${odoo.pos_config_id}/employees`,
    params: {},
});
```

The screen is reachable from the branding rail: `LrSidebar.go("personal")` checks `pos.router.registeredScreens().has("LrEmployeeScreen")` and navigates there, falling back to the generic `LrToolsScreen` when the addon is not installed (see [pos navigation shell](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon/la_recaida_branding_addon_pos_navigation_shell.md)). `LrSidebar.activeModule()` maps the screen back to the `personal` rail entry.

`LrEmployeeScreen.back()` returns to `FloorScreen`. `static storeOnOrder = false` keeps the screen out of the order persistence path.

### 3.2 Reactive state

`setup()` builds a single `proxy` state object, so the template re-renders from a flat shape:

```mermaid
stateDiagram-v2
    [*] --> loading: onMounted -> load()
    loading --> ready: orm.call returns directory payload
    loading --> error: RPC throws (state.error = errorMessage(...))
    ready --> ready: query / roleFilter (client-side, no RPC)
    ready --> saving: save() (drawer)
    saving --> ready: server returns fresh directory + toast
    saving --> ready: error -> toast, drawer stays open
    ready --> loading: refresh() / setArchived(value) / attendanceAction() / archiveEmployee()
```

Fields: `data`, `loading`, `error`, `query`, `roleFilter`, `attendanceBusyId`, `archived`, `drawerOpen`, `employeeId`, `draft`, `saving`, `toast`. The toast timer is cleared in `onWillUnmount` (`clearTimeout(this._toastTimer)`).

### 3.3 RPC surface

Every RPC returns the **whole directory payload**, and the component assigns it straight back to `this.state.data`. There is no separate "reload after mutation" round-trip.

```mermaid
sequenceDiagram
    participant U as Cashier/Manager
    participant S as LrEmployeeScreen
    participant O as pos.data.orm
    participant E as hr.employee (server)

    U->>S: open screen
    S->>O: call hr.employee.lr_pos_employee_directory(config_id, archived=false)
    O->>E: _lr_check_viewer + _lr_pos_config (company check)
    E-->>S: {employees, options, can_edit, tips_today_total, currency, company, archived}
    U->>S: toggle attendance
    S->>O: call hr.employee.lr_pos_employee_attendance(config_id, employee_id, check_in|check_out, archived)
    E-->>S: full directory payload
    U->>S: save draft (requires can_edit)
    S->>O: call hr.employee.lr_pos_employee_save(config_id, employee_id|false, vals, archived)
    E-->>S: full directory payload
    U->>S: archive / reactivate (confirmation dialog first)
    S->>O: call hr.employee.lr_pos_employee_archive(config_id, employee_id, archive, archived)
    E-->>S: full directory payload
```

Payload fields consumed by the UI (produced by `lr_pos_employee_directory`): per-employee `id`, `name`, `job`, `department`, `phone`, `email`, `barcode`, `image` (data URI), `role`, `role_locked`, `capabilities`, `role_preset`, `active`, `attendance_state`, `check_in`, `hours_today`, `sales_today`, `tips_today`, `weekly_ordinary_hours`, `week_worked_hours`, `week_overtime_hours`, `week_double_hours`, `week_triple_hours`, `emergency_contact_name`, `emergency_contact_phone`; plus `options.jobs` / `options.departments`, `can_edit`, `tips_today_total`, `currency`, `company`, `archived`.

> The server redacts fields by role: `phone`, `email`, `barcode`, emergency contacts and the raw capability flags are only returned to POS managers (or the employee itself for contact data / capabilities). Non-managers receive the **role preset** in place of the real flags. See [capabilities and directory](employee_master_data_and_scheduling/employee_master_data_and_scheduling_capabilities_and_directory.md) for the exact rules.

### 3.4 Directory rendering helpers

| Helper | Behaviour |
|---|---|
| `visibleEmployees()` | Client-side filter. Role filter first, then a case-insensitive substring match across `name`, `job`, `department`, `phone`, `role` and the Spanish role label. |
| `checkedInCount()` | Count of rows with `attendance_state === "checked_in"`. |
| `totalSales()` / `totalTips()` | Sums `sales_today` / `tips_today`, preferring the server-provided `tips_today_total` when present. |
| `formatMoney(v)` / `formatHours(v)` | Uses `data.currency` symbol and `toFixed(2)` / `toFixed(1) h`. |
| `initial(name)`, `toInt(v)`, `errorMessage(...)` | Imported from `@la_recaida_branding/js/utils` (see [readable feedback](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon/la_recaida_branding_addon_readable_feedback.md)). |
| `imageSrc(image)` | Passes `data:` URIs through, otherwise prefixes `data:image/png;base64,`. |
| `attendanceLabel(emp)` | `checked_in` → "En turno"; has `check_in` → "Salió"; otherwise "Fuera". |
| `roleLabel(role)` | Maps `manager/cashier/supervised/restrictive/none` to Encargado/Cajero/Supervisado/Restringido/Sin rol. |
| `roleFilters` / `roleOptions` | Fixed arrays used by the toolbar filter and the drawer selector. |

### 3.5 Viewing archived employees

`setArchived(true)` flips `state.archived` and reloads. The server refuses archived listings for non-managers (`AccessError`), so the UI surfaces the error into `state.error` instead of an empty list.

### 3.6 Attendance

```mermaid
flowchart TD
    A["attendanceAction(employee)"] --> B{"employee.id AND !attendanceBusyId<br/>AND canAttendance(employee)"}
    B -- no --> Z["return (no-op)"]
    B -- yes --> C["action = checked_in ? check_out : check_in"]
    C --> D["state.attendanceBusyId = employee.id (single-flight)"]
    D --> E["orm.call hr.employee.lr_pos_employee_attendance"]
    E -- ok --> F["state.data = payload + toast Entrada/Salida registrada"]
    E -- error --> G["toast errorMessage(...)"]
    F --> H["attendanceBusyId = null"]
    G --> H
```

`canAttendance(employee)` returns `false` for archived views or rows without an id; otherwise it allows the action when `data.can_edit` is true (manager) **or** when the row is the PIN-logged cashier (`pos.accessRight.loggedCashier.id`). This mirrors the server rule in `lr_pos_employee_attendance` (a non-manager may only clock themselves in/out of their own logged session).

### 3.7 Role and capability editor

The drawer edits a `draft` object produced by `blankDraft()` (new employee) or `openEmployee(employee)` (existing).

```mermaid
flowchart LR
    R["onRoleChange(emp)"] --> D{"capabilityDeviates()?"}
    D -- no --> AP["apply(): draft.role = newRole<br/>draft.role_preset = preset of that role<br/>draft.capabilities = {...preset}"]
    D -- yes --> CD["ConfirmationDialog:<br/>'Se restablecerán los permisos personalizados'"]
    CD -- confirm --> AP
    CD -- cancel --> NO["keep draft unchanged"]
    T["toggleCapability(key, ev)"] --> CAP["draft.capabilities[key] = ev.target.checked"]
    RS["resetPreset()"] --> CAP2["draft.capabilities = {...draft.role_preset}"]
```

Capability groups rendered by the drawer (`capabilityGroups()`):

* **Pagos** — `lr_can_pay`, `lr_can_discount`, `lr_can_change_price`, `lr_can_refund`, `lr_can_cash_in_out`, `lr_can_close_session`, `lr_blind_cash_close`.
* **Órdenes** — `lr_can_take_orders`, `lr_can_delete_unsent_line`, `lr_can_delete_sent_line`, `lr_can_delete_order`.

`capabilityLabel(key)` supplies the Spanish copy; `capabilityValue(key)` reads the draft flag; `capabilityDeviates()` compares the draft flags with `draft.role_preset` to detect manual overrides.

> **Preset source.** `onRoleChange` resolves the new role's preset from the *already loaded directory rows* (`data.employees.find(e => e.role === newRole)?.role_preset`). If no employee currently holds that role, the preset resolves to `{}` and the draft capabilities are cleared locally. The authoritative preset is still re-applied server-side by `_lr_apply_pos_role` → `_lr_apply_role_preset` on save, so the persisted result is correct even when the client preview is empty.

### 3.8 Saving

`save()` is single-flight (`state.saving`) and builds a normalised `vals` payload:

| Draft field | Payload key | Notes |
|---|---|---|
| `name` (trimmed, required) | `name` | Empty name aborts with a toast, no RPC. |
| `phone` / `email` | `work_phone` / `work_email` | |
| `emergency_contact_name` / `emergency_contact_phone` | `lr_emergency_contact_name` / `lr_emergency_contact_phone` | Manager-only fields on the server. |
| `job_id` / `department_id` | `job_id` / `department_id` | `0` → `false`. |
| `barcode` | `barcode` | Uniqueness validated server-side. |
| `role` | `role` | One of `none`, `cashier`, `supervised`, `restrictive`, `manager`. |
| `pin` | `pin` | **Only sent when non-empty**, so an untouched field never overwrites the stored PIN. Server enforces `\d{4,6}` and uniqueness. |
| `newImage` (base64) | `image_1920` | Only sent when a new image was picked. |
| `capabilities` | `capabilities` | **Only sent when `data.can_edit`**, i.e. a manager. |

On success the drawer closes and the returned directory replaces `state.data`; on failure the toast shows the server message and the drawer stays open.

### 3.9 Image upload

`onImage(ev)` rejects files larger than 2 MB with a toast ("La imagen no puede superar 2 MB.") before reading, then uses `FileReader.readAsDataURL`, splitting on `,` to keep the base64 body in `draft.newImage` and the full data URI in `draft.image` for preview. The server re-validates base64 and the 2 MB limit (`MAX_IMAGE_BYTES`).

### 3.10 Archive / reactivate

`archiveEmployee()` derives the direction from `draft.active` (true → archive, false → reactivate), asks for confirmation with `pos.dialog.add(ConfirmationDialog, …)` and then calls `lr_pos_employee_archive`. The copy explains that archiving hides the employee from the POS without deleting history. Server-side preconditions (no open attendance, no open session where the employee is logged, manager role) raise `UserError`/`AccessError`, surfaced through the toast.

---

## 4. Acting-employee plumbing (`pos_actor_patches.js`)

### 4.1 `lrCashierId(pos)`

```js
function lrCashierId(pos) {
    const cashier = pos.accessRight?.loggedCashier;
    return cashier?.id || null;
}
```

`loggedCashier` is the employee authenticated with a PIN in the current POS session (`pos_hr`), **not** the shared Odoo `res.users` cashier. This distinction is the whole point of the file: the Odoo user is typically a shared manager account, so identity for attribution and capability has to come from the PIN-logged employee.

### 4.2 Cash moves (`CashMovePopup`)

The core popup does not send `current_cashier_id`. The patch appends it to `context` so the server can attribute the in/out to the logged employee (`pos.session.try_cash_in_out` → `_lr_actor_employee` / `_lr_has_capability`, and `res.users._has_cash_move_permission` extension).

### 4.3 Order cancellation (`PosStore.deleteOrders`)

```mermaid
sequenceDiagram
    participant UI as User
    participant PS as PosStore.deleteOrders (patched)
    participant D as this.data.call (temporarily wrapped)
    participant S as pos.order (server)

    UI->>PS: deleteOrders(orders, serverIds)
    PS->>PS: cashierId = lrCashierId(this)
    alt no logged cashier
        PS->>PS: delegate to super (core behaviour)
    else cashier lacks lr_can_delete_order
        PS->>UI: lrAskApproval(...) -> reason + manager PIN
        alt cancelled
            PS-->>UI: return false
        end
    end
    PS->>D: wrap data.call (intercept pos.order.cancel_order_from_pos)
    D->>S: cancel_order_from_pos with context<br/>current_cashier_id + lr_approver_pin + lr_approval_reason
    S-->>D: result
    PS->>PS: finally -> restore original data.call, clear this.lrApproval
```

Implementation notes worth preserving:

* `data.call` is replaced **only for the duration of the super call** and restored in `finally`, including the `Object.hasOwn(data, "call")` case (delete vs. restore), so a later RPC never inherits the injected context.
* `this.lrApproval` is cleared unconditionally so the PIN cannot authorise a subsequent action.
* The approval context is only added when `lrAskApproval` produced one, i.e. the injection is minimal.
* Server side, `cancel_order_from_pos` resolves the actor from context or from a single logged employee, then re-injects it before the `state='cancel'` write (`_lr_check_cancel_actor`). See [order guards](pos_employee_operations/pos_employee_operations_order_guards.md).

### 4.4 `showCashMoveButton` getter

```mermaid
flowchart TD
    A["showCashMoveButton"] --> B{"config.cash_control?"}
    B -- no --> F["false (core rule kept)"]
    B -- yes --> C{"config.module_pos_hr?"}
    C -- no --> SUP["super.showCashMoveButton"]
    C -- yes --> D["employee = models['hr.employee'].get(lrCashierId)"]
    D --> E{"employee.lr_can_cash_in_out is boolean?"}
    E -- yes --> V["return employee.lr_can_cash_in_out"]
    E -- no --> SUP
```

This makes the **capability** of the logged employee authoritative over the static Odoo user flag (which reflects a manager account and would otherwise always be `true`). The `lr_can_*` fields arrive in the POS models because `HrEmployee._load_pos_data_fields` appends them, and they are mirrored on `hr.employee.public` with `compute_sudo=True` so `pos_user` does not trip an `AccessError` on load.

---

## 5. Manager-PIN approval (`pos_approval.js`)

### 5.1 `lrAskApproval(pos, dialog)`

```mermaid
sequenceDiagram
    participant C as Cashier
    participant H as lrAskApproval
    participant DLG as dialog service
    participant PS as PosStore / Popup
    participant S as Server guard

    C->>PS: restricted action (discount / price / refund / cash move / cancel)
    PS->>H: lrAskApproval(pos, dialog)
    H->>DLG: makeAwaitable(TextInputPopup, "Motivo de la autorización")
    DLG-->>H: reason
    alt reason missing or < 3 chars
        H->>C: notification warning "Escribe un motivo de al menos 3 caracteres."
        H-->>PS: null (action aborted)
    end
    H->>DLG: makeAwaitable(NumberPopup, "PIN del encargado", masked with bullets)
    DLG-->>H: pin
    H-->>PS: { reason, pin }
    PS->>S: RPC with context.lr_approver_pin + lr_approval_reason
    S->>S: _lr_approver_from_context -> _lr_approver_from_pin (consteq) + throttle
    S-->>PS: allow or AccessError
    PS->>PS: finally: clear lrApproval (PIN never survives the attempt)
```

The PIN is transmitted as typed over TLS and compared server-side with `consteq`; a hash of the PIN is explicitly not accepted. Failed attempts are counted in `ir.config_parameter` per config + actor and lock for 5 minutes after 5 failures (`_lr_pin_throttle`), which the client surfaces as an `AccessError` message through `errorMessage(...)`. Unlike login PIN failures (reported by `la_recaida_audit`'s `reportPinFailure`, see [audit frontend assets](../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon/audit_frontend_assets.md)), approval-PIN failures stay inside this throttle.

### 5.2 Patched entry points

| Prototype | Method | Trigger | Context/plumbing |
|---|---|---|---|
| `PosStore` | `setDiscountFromUI(line, val)` | `lrDiscountNeedsApproval(cashier, val)`: no `lr_can_discount`, **or** `value > lr_discount_limit_pct` when a limit > 0 is configured | stores `this.lrApproval` before `super` |
| `PosStore` | `getSyncAllOrdersContext(orders, options)` | whenever `this.lrApproval` is set | adds `lr_approver_pin`, `lr_approval_reason` |
| `PosStore` | `syncAllOrders(options)` | always | clears `this.lrApproval` in `finally` |
| `OrderSummary` | `setLinePrice(line, price)` | `!cashier.lr_can_change_price` | sets `this.pos.lrApproval` |
| `TicketScreen` | `onDoRefund()` | `!cashier.lr_can_refund` | sets `this.pos.lrApproval` |
| `CashMovePopup` | `confirm()` | `!cashier.lr_can_cash_in_out` | sets `this.lrApproval`, clears in `finally` |
| `CashMovePopup` | `_getCashInOutExtraParams()` | when `this.lrApproval` is set | adds `lr_approver_pin`, `lr_approval_reason` to `context` |

`lrDiscountNeedsApproval` deliberately treats a configured limit as an additional gate even for cashiers who *do* have `lr_can_discount`: the limit only restricts when `limit > 0`.

Order-sync actions (discount, price change) travel to the server on the next `syncAllOrders`, so the PIN rides in the sync context and is cleared immediately after the attempt; the server logs authorised actions through `hr.employee._lr_log_approval` (`lr.pos.operation` when installed, chatter otherwise) and never records the PIN itself.

---

## 6. Blind cash close (`pos_blind_close.js`)

```mermaid
sequenceDiagram
    participant C as Cashier
    participant PS as PosStore.getClosePosInfo (patched)
    participant S as pos.session (server)
    participant P as ClosePosPopup (patched)

    C->>PS: open closing dialog
    PS->>PS: cashier = accessRight.loggedCashier
    alt no logged cashier
        PS->>S: super.getClosePosInfo()
    else has logged cashier
        PS->>S: get_closing_control_data([session.id], context.current_cashier_id)
    end
    S->>S: _lr_closing_actor() (must be logged in THIS session)
    alt actor has lr_blind_cash_close
        S-->>PS: full data (amount, opening, payment_amount)
    else blind close
        S-->>PS: default_cash_details without amount/opening/payment_amount, blind = true
    end
    PS-->>P: props.default_cash_details
    P->>P: getInitialState() -> counted = "" when blind
    C->>P: types counted amount
    P->>C: showDifference() becomes true
```

Client-side responsibilities (the data itself is already stripped server-side):

* `isBlindCashClose()` → `Boolean(props.default_cash_details?.blind)`.
* `cashCountEntered()` → `state.payments[cash.id].counted` is defined, non-null and non-empty.
* `showDifference()` → `!isBlindCashClose() || cashCountEntered()` — difference rows stay hidden until the cashier types a count.
* `getInitialState()` → when blind, blank the counted field so the expected cash cannot be read from a pre-filled value.

The server side (`PosSession.get_closing_control_data`) pops `amount`, `opening` and `payment_amount` when the closing actor lacks `lr_blind_cash_close`; the frontend cannot reveal what the server never sends. Actor resolution is documented in [session controls](pos_employee_operations/pos_employee_operations_session_controls.md).

Note that this popup renders the *session* close and is independent from the per-employee cash drawer (`lr.pos.cash.drawer`), which is driven from server methods and the Console; see [cash drawer](pos_employee_operations/pos_employee_operations_cash_drawer.md).

---

## 7. Security model and failure modes

```mermaid
flowchart LR
    subgraph Client["Browser (this module)"]
        A1["adds current_cashier_id"]
        A2["adds manager PIN + reason"]
        A3["gates buttons by capability"]
        A4["hides difference until counted"]
    end
    subgraph Server["Python guards"]
        B1["_lr_actor_employee (user.employee_id,<br/>logged session, manager override)"]
        B2["_lr_approver_from_context<br/>+ PIN throttle + _lr_log_approval"]
        B3["_lr_has_capability (active + role + flag)"]
        B4["redacted RPC payloads"]
    end
    A1 --> B1
    A2 --> B2
    A3 --> B3
    A4 --> B4
    B1 --> B3
    B2 --> B3
```

* **The JSON-RPC context is client-controlled.** `current_cashier_id` is accepted only as a *hint*: the server trusts `res.users.employee_id` first, then accepts the hinted employee only if it is the manager, matches the authenticated user, or is logged in an open session (`logged_employee_ids`) of the config in question.
* **No PIN replay.** `lrApproval` is cleared in `finally` blocks after every attempt, and `data.call` is restored, so a failed or successful approval cannot silently authorise the next action.
* **Capabilities shown ≠ capabilities granted.** Non-managers receive the role preset in the directory payload; a manager's per-employee overrides are only sent to managers (`can_edit`), and the `capabilities` block of `lr_pos_employee_save` is only sent when `can_edit` is true — and still re-validated server-side (`_lr_apply_capability_overrides`).
* **Internal-only skips.** The server has a Python-only sentinel (`_LR_SKIP_CAPACITY` in `models/_security.py`) used by scripts and tests; no client payload can set it.
* **Empty `loggedCashier`.** All patches fall back to `super` when `lrCashierId` returns `null`, so a POS without PIN login keeps stock core behaviour.
* **Missing ORM.** `load()` short-circuits with "El servicio de datos del POS no está disponible." when `pos.data?.orm` is unavailable, avoiding an unhandled exception instead of a rendered screen.
* **Errors reach the user verbatim.** Server `ValidationError`/`UserError`/`AccessError` messages are shown via `errorMessage(error, fallback)`, which prefers `error.data.message` (the readable payload) over the fallback copy. See [readable feedback](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon/la_recaida_branding_addon_readable_feedback.md).

---

## 8. Dependency summary

```mermaid
flowchart TB
    THIS["la_recaida_employees — POS frontend"]
    THIS --> BRAND["la_recaida_branding<br/>utils.js (errorMessage, initial, toInt)<br/>LrSidebar navigation, ConfirmationDialog styling"]
    THIS --> CORE["Odoo core: @point_of_sale PosStore,<br/>OrderSummary, TicketScreen, CashMovePopup,<br/>ClosePosPopup, pos_pages registry"]
    THIS --> PW["pos_hr<br/>accessRight.loggedCashier"]
    THIS --> PY["la_recaida_employees Python:<br/>hr.employee RPCs, pos.session, pos.order"]
    PY --> AUDIT["lr.pos.operation (la_recaida_audit / pos_ops)<br/>approval trail"]
    PY --> CFG["pos.config: lr_cash_float_amount,<br/>lr_drawer_* flags"]
```

| External reference | Where it is used | Documentation |
|---|---|---|
| `@la_recaida_branding/js/utils` | `errorMessage`, `initial`, `toInt` in `employee_screen.js` | [la_recaida_branding_addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md) |
| `LrSidebar` (`personal` module) | entry point to `LrEmployeeScreen`, screen → rail mapping | [pos navigation shell](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon/la_recaida_branding_addon_pos_navigation_shell.md) |
| `pos_hr` `accessRight.loggedCashier` | all actor resolution here | [pos_employee_operations](pos_employee_operations.md) |
| `hr.employee.lr_pos_employee_*` | directory, save, archive, attendance | [capabilities and directory](employee_master_data_and_scheduling/employee_master_data_and_scheduling_capabilities_and_directory.md) |
| `hr.employee._lr_approver_from_pin` | approval authorisation + throttle | [employee master data and scheduling](employee_master_data_and_scheduling.md) |
| `pos.order` guards | cancellation / price / payment gates enforced after the UI | [order guards](pos_employee_operations/pos_employee_operations_order_guards.md) |
| `pos.session` closing | blind close data stripped server-side | [session controls](pos_employee_operations/pos_employee_operations_session_controls.md) |
| `la_recaida_audit` `reportPinFailure` | login PIN failures (not approval PINs) | [audit frontend assets](../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon/audit_frontend_assets.md) |

## 9. Verification

* `web.assets_tests` picks up `la_recaida_employees/static/tests/tours/*` from the manifest for Odoo QUnit/tour runs.
* Browser end-to-end coverage of this screen lives in the QA workspace: `npm run test:personal` → `playwright test specs/personal.spec.mjs` (`qa/package.json`), which runs against the staging Odoo by default and is read-only unless `QA_ALLOW_WRITES=1` is set for the write specs.
