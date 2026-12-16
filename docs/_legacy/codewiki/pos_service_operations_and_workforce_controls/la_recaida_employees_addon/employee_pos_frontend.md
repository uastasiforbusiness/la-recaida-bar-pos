# Employee POS Frontend

Browser-side layer of the `la_recaida_employees` addon: the **Personal** screen
(employee directory, attendance, roster/role/capability editing) plus the three
Point‑of‑Sale patches that turn the server‑side capability model into a usable
counter experience — **PIN approval by a manager**, **cashier actor attribution
in core RPCs**, and **blind cash close (arqueo ciego)**.

Everything here is *presentation and request shaping*. Authority lives on the
server: every RPC called from these files re‑validates session, company and
effective capability before mutating anything (see
[employee_master_and_access](employee_master_and_access.md) and
[pos_employee_operations](pos_employee_operations.md)).

---

## 1. Position in the addon and in the POS bundle

All four JS files, their two QWeb templates and the stylesheet are declared in a
single asset bundle entry in
`extra-addons/la_recaida_employees/__manifest__.py`:

| Asset entry | File | Purpose |
|---|---|---|
| `point_of_sale._assets_pos` | `static/src/js/employee_screen.js` | Personal screen component |
| | `static/src/js/pos_approval.js` | Manager PIN approval + guards on discount/price/refund/cash |
| | `static/src/js/pos_actor_patches.js` | Cashier actor injection + cash‑move button + delete order |
| | `static/src/js/pos_blind_close.js` | Blind cash close |
| | `static/src/xml/employee_screen.xml` | Template `la_recaida_employees.LrEmployeeScreen` |
| | `static/src/xml/pos_blind_close.xml` | Template extension `la_recaida_employees.BlindClosePopup` |
| | `static/src/css/employee_screen.css` | Styling (`lr-emp-*` classes) |
| `web.assets_tests` | `static/tests/tours/*` | Browser tours |

Because the bundle is `point_of_sale._assets_pos`, the patches apply to the POS
client only — the Odoo back‑office web client is untouched. The addon depends on
`hr`, `hr_attendance`, `pos_hr`, `point_of_sale` and `la_recaida_branding`;
the last one supplies the shared helpers `errorMessage`, `initial`, `toInt`
(`la_recaida_branding/js/utils`) and the glyph template `LrGlyph`.

> Asset ordering matters: `pos_approval.js` is declared **before**
> `pos_actor_patches.js`, and both extend
> `CashMovePopup.prototype._getCashInOutExtraParams`. The later `patch()` wraps
> the result of the earlier one (each calls `super()` and spreads), so the final
> params object carries *both* the approval payload and `current_cashier_id`.

---

## 2. Component architecture

```mermaid
flowchart TD
    subgraph bundle["point_of_sale._assets_pos"]
        ES["employee_screen.js<br/>LrEmployeeScreen"]
        PA["pos_approval.js<br/>lrAskApproval + patches"]
        AP["pos_actor_patches.js<br/>lrCashierId + patches"]
        BC["pos_blind_close.js<br/>blind-close patches"]
        TX1["employee_screen.xml"]
        TX2["pos_blind_close.xml"]
    end

    ES --> TX1
    BC --> TX2
    AP -->|"imports lrAskApproval"| PA
    ES -->|"errorMessage, initial, toInt"| BR["la_recaida_branding/js/utils"]
    ES -->|"LrGlyph template"| BR

    ES -->|"registry pos_pages route"| ROUTER["POS router<br/>/pos/ui/:config/employees"]
    SB["LrSidebar<br/>(la_recaida_branding)"] -->|"navigate('LrEmployeeScreen')"| ROUTER

    PA --> CORE1["PosStore / OrderSummary / TicketScreen / CashMovePopup"]
    AP --> CORE1
    BC --> CORE2["PosStore.getClosePosInfo / ClosePosPopup"]

    ES -->|"orm.call"| SRV["hr.employee<br/>lr_pos_employee_*"]
    PA -->|"context lr_approver_pin / lr_approval_reason"| SRV
    AP -->|"context current_cashier_id"| SRV
    BC -->|"pos.session.get_closing_control_data<br/>with current_cashier_id"| SRV
```

### 2.1 `LrEmployeeScreen` — the Personal screen

* OWL component (`@odoo/owl`) using `usePos()` and `pos.data.orm` for RPC.
* Registered as a POS page: `registry.category("pos_pages").add("LrEmployeeScreen", { route: "/pos/ui/${odoo.pos_config_id}/employees" })`.
* `static storeOnOrder = false` — it is a standalone page, not embedded in the
  order flow.
* Reached from the shell rail: `LrSidebar.go("personal")` checks
  `pos.router.registeredScreens().has("LrEmployeeScreen")` and falls back to
  `LrToolsScreen` when the addon is not installed (see
  [la_recaida_branding_addon_pos_shell](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_pos_shell.md)).
* `back()` navigates to `FloorScreen`.

#### Reactive state

`this.state` is an OWL `proxy` holding all screen state:

| Key | Meaning |
|---|---|
| `data` | Last `lr_pos_employee_directory` payload (employees, options, `can_edit`, currency, company, `tips_today_total`) |
| `loading` / `error` | Request lifecycle and user‑visible message |
| `query`, `roleFilter` | **Client‑side** search and role filter |
| `archived` | `false` = active employees, `true` = archived list |
| `attendanceBusyId` | Employee currently being clocked in/out (disables the button) |
| `drawerOpen`, `employeeId`, `draft` | Edit drawer and its working copy |
| `saving` | Save in flight (blocks drawer close and double submit) |
| `toast` | Transient message (3 s timer, cleared in `onWillUnmount`) |

The drawer works on a **`draft` copy** produced by `blankDraft()` (new employee)
or `openEmployee(employee)` (edit). Field names in the draft are the *UI* names
(`phone`, `email`, `emergency_contact_name`, `newImage`); `save()` translates
them into the server field names (`work_phone`, `work_email`,
`lr_emergency_contact_name`, `image_1920`).

#### Role and capability editing

`ROLE_OPTIONS` / `ROLE_FILTERS` mirror the server role keys
(`none`, `cashier`, `supervised`, `restrictive`, `manager`). Selecting a role in
the drawer:

1. Looks up any employee in `state.data.employees` that already has that role to
   obtain its `role_preset`;
2. Copies the preset into `draft.capabilities`;
3. If the current capabilities already deviate from the preset
   (`capabilityDeviates()`), asks for confirmation through a
   `ConfirmationDialog` before discarding the customisation.

`capabilityGroups()` splits the eleven flags into *Pagos* and *Órdenes*;
`resetPreset()` restores the role defaults. Every checkbox, the discount‑limit
input and the role `<select>` are `disabled` unless `data.can_edit` is true
(manager), and the role `<select>` is additionally `disabled` when
`draft.role_locked` — the case of an employee who is a POS manager through
their Odoo user.

#### Attendance rules on the client

`canAttendance(employee)` is a *UI gate only*:

```mermaid
flowchart LR
    A["canAttendance(employee)"] --> B{"employee.id and not archived?"}
    B -- no --> X["false"]
    B -- yes --> C{"data.can_edit (manager)?"}
    C -- yes --> Y["true"]
    C -- no --> D{"loggedCashier.id == employee.id?"}
    D -- yes --> Y
    D -- no --> X
```

So a non‑manager may only clock *their own* card. The server enforces the same
rule independently in `lr_pos_employee_attendance` (only a manager can clock a
different employee) and requires that the employee is active and belongs to the
config's company.

#### Server contract used by the screen

| Method | Args | Returns |
|---|---|---|
| `hr.employee.lr_pos_employee_directory` | `config_id, archived` | Full payload; re‑used as the *new state* after every mutation |
| `hr.employee.lr_pos_employee_attendance` | `config_id, employee_id, action` (`check_in`/`check_out`), `archived` | Same payload |
| `hr.employee.lr_pos_employee_save` | `config_id, employee_id or false, vals, archived` | Same payload |
| `hr.employee.lr_pos_employee_archive` | `config_id, employee_id, archive, archived` | Same payload |

Every mutation returns the whole directory payload, so the component never
needs a second round trip: `this.state.data = await this.orm.call(...)`.

`save()` deliberately omits fields the caller may not write: `capabilities` is
only sent when `data.can_edit`, and `pin` only when the field is non‑empty
("leave blank to keep"). `image_1920` is sent only when a new file was picked,
and `onImage()` rejects files over 2 MB client‑side (the server applies the same
2 MB limit again).

`archiveEmployee()` uses the draft's `active` flag to decide between *Archivar*
and *Reactivar*, then confirms. On the server, archiving is refused while the
employee has an open attendance record or is logged into an open POS session.

#### Data rendering helpers

Pure presentation helpers keep the template dumb: `visibleEmployees()`
(name/job/department/phone/role/label substring match), `checkedInCount()`,
`totalSales()`, `totalTips()`, `formatMoney()` (uses `data.currency`),
`formatHours()`, `imageSrc()` (accepts either a ready `data:` URI from
`_lr_image_payload` or a bare base64 string), `roleLabel()`,
`attendanceLabel()`.

The directory payload is already redacted per viewer on the server (phone,
email, barcode, emergency contacts and raw capabilities only reach managers or
the employee themselves), so the frontend holds no filtering logic of its own
for sensitive fields.

### 2.2 `pos_approval.js` — manager PIN approval without switching session

```mermaid
sequenceDiagram
    participant C as Cashier (browser)
    participant UI as Patched component
    participant AP as lrAskApproval
    participant S as PosStore
    participant O as Server (hr.employee / pos.order)

    C->>UI: discount over limit / change price / refund / cash move
    UI->>AP: lrAskApproval(pos, dialog)
    AP->>C: TextInputPopup "Motivo de la autorización"
    AP->>C: NumberPopup "PIN del encargado" (masked)
    AP-->>UI: {reason, pin} or null
    alt approval cancelled
        UI-->>C: abort (no request sent)
    else approval captured
        UI->>S: store lrApproval = {pin, reason}
        S->>O: RPC with context.lr_approver_pin + lr_approval_reason
        O->>O: _lr_approver_from_context(capability, config)
        O-->>S: accept or AccessError
        S->>S: finally -> lrApproval = null
    end
```

* The reason is validated client‑side (≥ 3 characters) before asking for the
  PIN, matching the server minimum.
* The PIN is typed into a `NumberPopup` whose display value is masked with `•`;
  it travels over TLS and is compared server‑side with `consteq`. It is **never
  stored** and **never included in audit payloads**.
* The approval object is a short‑lived attribute (`pos.lrApproval` or
  `this.lrApproval`) that is cleared in a `finally` block, so a failed attempt
  cannot authorise the next action.

Guarded entry points:

| Patched method | Condition that triggers approval |
|---|---|
| `PosStore.setDiscountFromUI` | Cashier has no `lr_can_discount`, **or** the requested % exceeds `lr_discount_limit_pct` |
| `OrderSummary.setLinePrice` | Cashier lacks `lr_can_change_price` |
| `TicketScreen.onDoRefund` | Cashier lacks `lr_can_refund` |
| `CashMovePopup.confirm` | Cashier lacks `lr_can_cash_in_out` |

Transport of the approval to the server:

* `PosStore.getSyncAllOrdersContext` injects `lr_approver_pin` and
  `lr_approval_reason` for order syncs (discount, price, refunds);
* `CashMovePopup._getCashInOutExtraParams` does the same for cash in/out;
* `PosStore.syncAllOrders` clears the approval in `finally`.

### 2.3 `pos_actor_patches.js` — attributing core RPCs to the logged cashier

The core POS omits the actor in two code paths, which would make it impossible
to attribute the operation to the employee who performed it:

| Gap | Where | Fix |
|---|---|---|
| B2 — the cash‑move popup does not send `current_cashier_id` | `CashMovePopup._getCashInOutExtraParams` | Adds `current_cashier_id: lrCashierId(this.pos)` to the context |
| B6 — `PosStore.deleteOrders` calls `cancel_order_from_pos` with a context carrying only `device_identifier` | `PosStore.deleteOrders` | Requires `lr_can_delete_order`, otherwise requests a PIN approval, then temporarily wraps `this.data.call` to inject `current_cashier_id` plus the approval pair **only** for `pos.order.cancel_order_from_pos` |

`lrCashierId(pos)` simply reads `pos.accessRight?.loggedCashier?.id` — the
employee authenticated by PIN through `pos_hr`. It is a *hint*: the server
(`_lr_actor_employee`, `cancel_order_from_pos`) cross‑checks it against
`pos.session.logged_employee_ids`, and only trusts the context when the Odoo
user has no employee of their own or is a POS manager.

`deleteOrders` restores `this.data.call` in a `finally` block — including the
case where the original object had no own `call` property (`delete data.call`) —
and always resets `this.lrApproval`. If the cashier cannot delete orders and
cancels the PIN prompt, the method returns `false` without touching the server.

Finally, the `showCashMoveButton` getter is overridden: when the POS runs with
`module_pos_hr`, the *employee's* `lr_can_cash_in_out` wins over the static
Odoo user groups (which normally only managers hold). That way a cashier with
the capability sees the cash in/out button without being a POS manager.

```mermaid
flowchart TD
    S["deleteOrders(orders)"] --> A{"lrCashierId(pos)?"}
    A -- "no" --> CORE["super.deleteOrders (unpatched path)"]
    A -- "yes" --> B{"cashier.lr_can_delete_order?"}
    B -- "yes" --> W["wrap data.call for cancel_order_from_pos"]
    B -- "no" --> P["lrAskApproval"]
    P -- "null" --> RET["return false"]
    P -- "ok" --> W
    W --> CORE2["super.deleteOrders"]
    CORE2 --> F["finally: restore data.call, clear lrApproval"]
```

### 2.4 `pos_blind_close.js` — blind cash close (R16)

The expected cash figure is removed **on the server**
(`pos.session.get_closing_control_data` pops `amount`, `opening` and
`payment_amount` and sets `blind: true` when the closing actor lacks
`lr_blind_cash_close`). The frontend's job is only to *complete the picture*:

| Patch | Behaviour |
|---|---|
| `PosStore.getClosePosInfo` | Calls `pos.session.get_closing_control_data` directly with `context.current_cashier_id`, so the server knows who is closing. Without a logged cashier it falls back to `super`. |
| `ClosePosPopup.isBlindCashClose()` | Reads `props.default_cash_details.blind` |
| `ClosePosPopup.cashCountEntered()` | True once a counted amount has been typed |
| `ClosePosPopup.showDifference()` | `!blind || countEntered` — the difference stays hidden until the cashier commits to a count |
| `ClosePosPopup.getInitialState()` | Clears the pre‑filled `counted` value for the cash box when blind |

The template extension `la_recaida_employees.BlindClosePopup` (in
`pos_blind_close.xml`) inherits `point_of_sale.ClosePosPopup` with xpath and
hides the expected amount, the *Opening* and *Payments in* breakdowns, and gates
the `cash-difference` block behind `showDifference()`.

```mermaid
flowchart LR
    A["Cashier opens Close popup"] --> B["PosStore.getClosePosInfo<br/>context.current_cashier_id"]
    B --> C["Server: _lr_closing_actor()"]
    C --> D{"actor has lr_blind_cash_close?"}
    D -- yes --> E["full cash details (blind absent)"]
    D -- no --> F["amount/opening/payment_amount removed<br/>blind = true"]
    F --> G["getInitialState(): counted = ''"]
    G --> H{"cashier typed a count?"}
    H -- no --> I["expected + difference hidden"]
    H -- yes --> J["difference shown"]
```

---

## 3. End-to-end flow of the Personal screen

```mermaid
flowchart TD
    N["LrSidebar.go('personal')"] --> R["router -> LrEmployeeScreen"]
    R --> M["onMounted -> load()"]
    M --> D1{"orm available?"}
    D1 -- no --> E1["error: servicio de datos no disponible"]
    D1 -- yes --> D2["orm.call lr_pos_employee_directory"]
    D2 --> D3{"success?"}
    D3 -- no --> E2["state.error = errorMessage(err)"]
    D3 -- yes --> V["render stats + employee grid"]

    V --> A1["Buscar / filtrar rol / Activos-Archivados"]
    A1 --> L2["visibleEmployees() -> client filter"]
    V --> A2["Click card -> openEmployee() -> drawer"]
    V --> A3["Entrar/Salir turno -> attendanceAction()"]
    V --> A4["Nuevo empleado -> openNew()"]

    A2 --> DR["Drawer: ficha + rol + permisos + jornada"]
    A4 --> DR
    DR --> S1["Guardar -> save()"]
    DR --> S2["Archivar/Reactivar -> archiveEmployee()"]
    S1 --> RPC["orm.call ... returns full directory"]
    S2 --> CF["ConfirmationDialog"]
    CF --> RPC
    RPC --> V
```

### Field mapping on save

```mermaid
flowchart LR
    subgraph draft["state.draft (UI)"]
        d1["name"]
        d2["phone"]
        d3["email"]
        d4["emergency_contact_name / _phone"]
        d5["job_id / department_id"]
        d6["pin"]
        d7["barcode"]
        d8["role"]
        d9["newImage"]
        d10["capabilities"]
    end
    subgraph vals["vals sent to lr_pos_employee_save"]
        v1["name"]
        v2["work_phone"]
        v3["work_email"]
        v4["lr_emergency_contact_name / _phone"]
        v5["job_id / department_id"]
        v6["pin (only if non-empty)"]
        v7["barcode"]
        v8["role"]
        v9["image_1920 (only if new file)"]
        v10["capabilities (only if can_edit)"]
    end
    d1 --> v1
    d2 --> v2
    d3 --> v3
    d4 --> v4
    d5 --> v5
    d6 --> v6
    d7 --> v7
    d8 --> v8
    d9 --> v9
    d10 --> v10
```

---

## 4. Security boundary

The frontend never decides access; it only decides **what to ask** and **how to
show it**:

* Capability checks in `pos_approval.js`, `pos_actor_patches.js` and
  `canAttendance()` are UX gates; the corresponding server guards
  (`_lr_sensitive_check`, `_lr_check_manager`, `_lr_check_viewer`,
  `_lr_check_line_vals`, `_lr_check_cancel_actor`, `_lr_check_pay_capability`,
  `lr_pos_employee_*`) run on every call and fail closed.
* The approval context `lr_approver_pin` / `lr_approval_reason` is a
  *credential*, resolved and throttled server‑side (5 failed attempts → 5 minute
  lock per config + actor, stored in `ir.config_parameter`).
* `current_cashier_id` is only a hint; the server accepts it when the Odoo user
  has no employee of their own or is a POS manager, and otherwise requires the
  employee to be in `logged_employee_ids` of an open session for that config.
* `_LR_SKIP_CAPACITY` (in `models/_security.py`) is a Python‑only sentinel; the
  client cannot forge it because it travels in the JSON‑RPC context, not as an
  object identity.

Related hardening lives in
[la_recaida_audit_addon](../../audit_compliance_and_quality_assurance/la_recaida_audit_addon.md)
(PIN failure reporting from `pos_pin_failure.js`, operation log) and in the
branding error surfacing (`la_recaida_branding/js/utils.js`).

---

## 5. Operational notes

* **Test tours** live in `extra-addons/la_recaida_employees/static/tests/tours/`
  and are shipped in `web.assets_tests`.
* **E2E QA** for this screen is `npm run test:personal` in `qa/package.json`
  (`playwright test specs/personal.spec.mjs`); see
  [qa_and_audit](../../audit_compliance_and_quality_assurance/qa_and_audit.md).
* **Capability presets** that this screen edits are seeded by the addon's
  `post_init_hook` on install only. After an upgrade (`-u`), run
  `scripts/backfill_employee_caps.py` — see
  [operational_scripts_recaida_bootstrap_and_backfill](../../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_recaida_bootstrap_and_backfill.md).
* The screen is a POS page route, so a hard refresh on
  `/pos/ui/<config_id>/employees` must be served by the POS frontend; the nginx
  proxy configuration is documented in
  [runtime_deployment_configuration](../../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md).

---

## 6. Related documentation

| Topic | Page |
|---|---|
| Addon overview | [la_recaida_employees_addon](../la_recaida_employees_addon.md) |
| Server‑side employee master, roles, capabilities, PII redaction | [employee_master_and_access](employee_master_and_access.md) |
| Session/drawer controls, order & line guards | [pos_employee_operations](pos_employee_operations.md) |
| POS shell, sidebar navigation, error surfacing | [la_recaida_branding_addon](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md) |
| Audit operation log and PIN failure capture | [pos_audit_operational_capture](../../audit_compliance_and_quality_assurance/la_recaida_audit_addon/pos_audit_operational_capture.md) |
| POS configuration flags (`lr_require_open_drawer`, `lr_drawer_block_clocked_in`, …) | [la_recaida_pos_config_addon](../../pos_administration_and_configuration/la_recaida_pos_config_addon.md) |
