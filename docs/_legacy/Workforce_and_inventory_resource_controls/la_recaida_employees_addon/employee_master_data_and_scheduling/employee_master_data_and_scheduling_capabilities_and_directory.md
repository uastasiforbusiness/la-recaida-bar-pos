# Employee Capabilities and POS Directory

> Module: `la_recaida_employees` → `employee_master_data_and_scheduling` → **capabilities_and_directory**
> Core components: `extra-addons/la_recaida_employees/models/hr_employee.py::HrEmployee`,
> `extra-addons/la_recaida_employees/models/hr_employee_public.py::HrEmployeePublic`

## 1. Purpose

This sub-module owns the **per-employee capability model** and the **POS "Personal" directory
RPC surface** of the `la_recaida_employees` addon:

1. It defines the `lr_can_*` **capability flags** on `hr.employee` — the boolean/float switches that
   decide what a POS operator may do (charge, discount, refund, delete lines, close a cash drawer,
   etc.), plus the emergency-contact master data fields.
2. It **mirrors those flags onto `hr.employee.public`** so the POS (which runs as a non-HR user)
   can boot without an `AccessError`.
3. It exposes the **waiter/manager directory** used by the POS *Personal* screen: list, search,
   create/update, PIN/barcode validation, attendance toggle and archive/reactivate.
4. It enforces the **role → preset** matrix and the **fail-closed capability evaluation** that all
   POS guards, the cash-drawer flow and the approval flow rely on.

Overtime thresholds and the shift roster (`lr.overtime.threshold`, `lr.turno.asignado`) live on the
sibling page — see [Overtime and shifts](employee_master_data_and_scheduling_overtime_and_shifts.md).
What a capability *does* at the moment of an action (order guards, cash drawer, session close, blind
close, PIN approval) is described in
[POS employee operations](../pos_employee_operations.md) and the front-end consumer in
[Employee POS frontend](../employee_pos_frontend.md).

---

## 2. Where it fits in the system

```mermaid
flowchart TB
    subgraph addon["la_recaida_employees"]
        ROLES["hr_employee_roles.py<br/>capability fields, role map, presets"]
        PUB["hr_employee_public.py<br/>POS read mirror"]
        POSAPI["hr_employee_pos.py<br/>directory, save, attendance, archive"]
        OVR["hr_employee_overtime.py<br/>week summary and overtime"]
        ACT["hr_employee_actor.py<br/>request actor resolution"]
        APP["hr_employee_approval.py<br/>PIN approver and throttle"]
        CFGC["pos_config.py<br/>role list exclusivity constraint"]
        COMP["res_company.py<br/>overtime limits and tolerance"]
        ICONST["_security.py<br/>server-only sentinel"]
    end

    ROLES --> PUB
    ROLES --> POSAPI
    ROLES --> OVR
    ROLES --> ACT
    ROLES --> APP
    CFGC --> ROLES
    OVR --> COMP

    POSAPI --> UI["POS Personal screen<br/>employee_screen.js"]
    UI -->|"orm.call hr.employee"| POSAPI

    ROLES --> GUARDS["POS guards and cash drawer<br/>pos_order, pos_order_line, pos_session, cash_drawer"]
    APP --> GUARDS
    ACT --> GUARDS

    BRAND["la_recaida_branding<br/>res.users.lr_is_pos_manager"] --> ROLES
    DATES["la_recaida_branding<br/>lr_dates.lr_day_bounds"] --> POSAPI

    CORE["point_of_sale (pos_hr)<br/>supervised / restrictive / cashier / manager lists"] --> ROLES
```

Dependency summary:

| Dependency | Why it is needed here |
| --- | --- |
| `hr`, `hr_attendance`, `point_of_sale`, `pos_hr` | Source models (`hr.employee`, `hr.attendance`, `hr.job`, `hr.department`) and the four POS role lists this module writes to. |
| `la_recaida_branding` | Provides the single authority for "is this user a POS manager" (`res.users.lr_is_pos_manager`) and the timezone-aware day bounds (`lr_dates.lr_day_bounds`). See [Branding addon](../../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md). |
| `la_recaida_pos_ops` | Optional, not a hard dependency: `lr.pos.operation` is used, when installed, as the audit sink for PIN-approved actions. See [POS ops addon](../../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon.md). |

Module metadata: `extra-addons/la_recaida_employees/__manifest__.py` (version `20.0.3.11.0`,
`post_init_hook`, POS assets bundle). The `HrEmployee` model is split across
`hr_employee_roles.py`, `hr_employee_actor.py`, `hr_employee_overtime.py`,
`hr_employee_approval.py` and `hr_employee_pos.py`, all registered from
`extra-addons/la_recaida_employees/models/__init__.py`.

---

## 3. Data model

### 3.1 Capability fields on `hr.employee`

All fields carry `groups="hr.group_hr_user,point_of_sale.group_pos_user"`. Both groups are required:
the HR group is the natural owner, the POS group prevents the POS data loader from dropping the
whole model with `AccessError`.

| Field | Type | Meaning | Consumed by |
| --- | --- | --- | --- |
| `lr_can_take_orders` | Boolean | May open/take orders at all. | Order guards |
| `lr_can_pay` | Boolean | May close a payment. | Payment flow |
| `lr_can_discount` | Boolean | May apply a discount. | Discount guard |
| `lr_discount_limit_pct` | Float | Maximum discount percentage (`0` = no limit). | Discount guard |
| `lr_can_change_price` | Boolean | May edit unit price. | Line guard |
| `lr_can_refund` | Boolean | May issue a refund. | Refund guard |
| `lr_can_cash_in_out` | Boolean | May perform cash in/out moves. | `res.users._has_cash_move_permission` |
| `lr_can_close_session` | Boolean | May close **own** cash drawer. | Session / drawer close |
| `lr_blind_cash_close` | Boolean | Sees the expected cash when closing (i.e. **not** a blind count). | Blind-close flow |
| `lr_can_delete_unsent_line` | Boolean | May delete a line not yet sent to the kitchen. | Line delete guard |
| `lr_can_delete_sent_line` | Boolean | May delete a line already sent to a station. | Line delete guard |
| `lr_can_delete_order` | Boolean | May cancel/delete a whole order. | Order guard |
| `lr_can_delete_line` | Boolean | **Obsolete since R12.** Kept (hidden in the view) so existing data is not broken; line deletion is governed by the two flags above. | Legacy data only |

HR-only fields (explicitly **not** mirrored on `hr.employee.public`, so the POS fallback never
tries to prefetch them):

| Field | Type | Meaning |
| --- | --- | --- |
| `lr_emergency_contact_name` | Char | Emergency contact — name |
| `lr_emergency_contact_phone` | Char | Emergency contact — phone |

Additional derived fields (documented on the sibling page): `lr_weekly_ordinary_hours`
(computed), `lr_overtime_double_limit` / `lr_overtime_triple_limit` (related to `res.company`).

### 3.2 Why `hr.employee.public` mirrors exist

Odoo 20 reads `hr.employee` through `hr.employee.public` when the user has no HR access. A POS
cashier is such a user. Without the mirrors, the POS data load raises `AccessError` on `hr.employee`
and **the POS does not open at all**. `HrEmployeePublic` therefore declares `related` fields with
`compute_sudo=True`:

```mermaid
flowchart LR
    POS["POS session as point_of_sale.group_pos_user"]
    EHP["hr.employee.public<br/>related fields with compute_sudo"]
    EMP["hr.employee<br/>capability flags"]

    POS -->|"reads"| EHP
    EHP -->|"sudo related read"| EMP
    EMP -.->|"write guarded by<br/>group_hr_user / group_pos_user"| EHP
```

Security note recorded in the source: only capability booleans/floats are exposed — no financial
PII or secrets — so the privilege elevation reveals nothing sensitive, and writes are still
restricted by the `groups` attribute on the origin model. The mirror list is
`lr_can_pay`, `lr_can_discount`, `lr_discount_limit_pct`, `lr_can_change_price`, `lr_can_refund`,
`lr_can_cash_in_out`, `lr_can_delete_line`, `lr_can_delete_unsent_line`, `lr_can_delete_sent_line`,
`lr_can_delete_order`, `lr_blind_cash_close`, `lr_can_close_session`, `lr_can_take_orders`.

`HrEmployee._load_pos_data_fields()` extends the POS payload with the same twelve live capability
fields (the obsolete `lr_can_delete_line` is deliberately **not** shipped to the client).

### 3.3 Role membership lives on `pos.config`

`ROLE_FIELDS` in `hr_employee_roles.py` maps the four roles to the core `pos_hr` many2many fields:

| Role key | `pos.config` field |
| --- | --- |
| `supervised` | `supervised_employee_ids` |
| `restrictive` | `restrictive_employee_ids` |
| `cashier` | `cashier_employee_ids` |
| `manager` | `manager_employee_ids` |

`PosConfig._lr_check_role_lists_disjoint()` (in `models/pos_config.py`) enforces that a config
never holds the same employee in two role lists; the POS *Personal* screen is the only writer and
it always removes the employee from the other three lists in the same write
(`_lr_apply_pos_role` uses `Command.set`).

---

## 4. Role resolution

`_lr_role_for()` replicates the `pos_hr` precedence so the *Personal* screen and the server guards
agree:

```mermaid
flowchart TD
    S{"employee.user_id has<br/>point_of_sale.group_pos_manager?"}
    A{"id in supervised list?"}
    B{"id in cashier list?"}
    C{"id in restrictive list?"}
    D{"id in manager list?"}
    M1["manager (group-based, locked)"]
    M2["supervised"]
    M3["cashier"]
    M4["restrictive"]
    M5["manager (list-based)"]
    N["none"]

    S -->|yes| M1
    S -->|no| A
    A -->|yes| M2
    A -->|no| B
    B -->|yes| M3
    B -->|no| C
    C -->|yes| M4
    C -->|no| D
    D -->|yes| M5
    D -->|no| N
```

Two consequences are enforced on write (`_lr_apply_pos_role`):

* An employee whose Odoo user is a POS manager **cannot** be given any role other than `manager`
  (raises `UserError`).
* An archived employee cannot receive a role — reactivate first.

---

## 5. Capability presets

`_lr_role_preset(role)` returns the default capability matrix (§3.1 of the internal design). `0`
for `lr_discount_limit_pct` means "no ceiling".

| Capability | supervised | restrictive | cashier | manager | none |
| --- | --- | --- | --- | --- | --- |
| `lr_can_take_orders` | ✅ | ✅ | ✅ | ✅ | ❌ |
| `lr_can_pay` | ❌ | ✅ | ✅ | ✅ | ❌ |
| `lr_can_discount` | ❌ | ❌ | ✅ | ✅ | ❌ |
| `lr_discount_limit_pct` | 0 | 0 | **5.0** | 0 | 0 |
| `lr_can_change_price` | ❌ | ❌ | ❌ | ✅ | ❌ |
| `lr_can_refund` | ❌ | ❌ | ❌ | ✅ | ❌ |
| `lr_can_cash_in_out` | ❌ | ❌ | ✅ | ✅ | ❌ |
| `lr_can_close_session` | ❌ | ❌ | ✅ | ✅ | ❌ |
| `lr_blind_cash_close` | ❌ | ❌ | ❌ | ✅ | ❌ |
| `lr_can_delete_line` (obsolete) | ❌ | ❌ | ❌ | ✅ | ❌ |
| `lr_can_delete_unsent_line` | ✅ | ✅ | ✅ | ✅ | ❌ |
| `lr_can_delete_sent_line` | ❌ | ❌ | ❌ | ✅ | ❌ |
| `lr_can_delete_order` | ❌ | ❌ | ❌ | ✅ | ❌ |

`none` explicitly writes **all flags false** (invariant "no residual capabilities"): revoking a role
or archiving an employee must not leave a stale `True` flag behind on the server.

**Applying presets**

* `_lr_apply_pos_role(config, employee, role)` — writes the four role lists, then calls
  `_lr_apply_role_preset`. This is called from the POS save RPC.
* `_lr_backfill_role_presets(dry_run=False)` — idempotent ORM-only sweep over every
  `pos.config` with `module_pos_hr = True`; returns a per-employee detail list
  (`config_id`, `employee_id`, `role`, `changed`) for audit or dry-run output.
* The module `post_init_hook` (`hooks.py`) runs the backfill at **install** time only. Odoo 20 does
  not invoke `post_init_hook` on `-u`, so after an upgrade the backfill must be run with
  `scripts/backfill_employee_caps.py` (`DRY_RUN=1` or `CONFIRM_DESTRUCTIVE=1`; refuses to run while
  a POS session is open unless `ALLOW_OPEN_SESSION=1`). See
  [Odoo operations and data scripts](../../../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts.md)
  and [Addon bootstrap and registration](../addon_bootstrap_and_registration.md).

---

## 6. Capability evaluation (fail-closed)

`HrEmployee._lr_has_capability(capability, config=None)` is the only legitimate way to ask "may this
employee do X?":

```mermaid
flowchart TD
    ONE["ensure_one: employee record"]
    ACT{"record exists and active?"}
    CFG{"config given?"}
    FIND["find a pos.config with module_pos_hr<br/>where employee has a role by list<br/>fallback: first pos.config with module_pos_hr"]
    NOF{"config found?"}
    ROLE{"effective role on that config<br/>is not none?"}
    FLAG{"flag value truthy?"}
    DENY["False"]
    ALLOW["True"]

    ONE --> ACT
    ACT -->|no| DENY
    ACT -->|yes| CFG
    CFG -->|no| FIND
    CFG -->|yes| NOF
    FIND --> NOF
    NOF -->|no| DENY
    NOF -->|yes| ROLE
    ROLE -->|no| DENY
    ROLE -->|yes| FLAG
    FLAG -->|no| DENY
    FLAG -->|yes| ALLOW
```

Three conditions must all hold: **active employee** ∧ **role other than `none` on the evaluated
POS** ∧ **flag set**. This is why *deleting the role* or *archiving* revokes every capability
server-side, regardless of the boolean values.

When `config` is omitted the lookup intentionally prefers a config where the employee actually holds
a role; taking "the first POS config" at random could belong to another branch and wrongly yield
`none`.

`_lr_sensitive_check(capability, employee=None)` wraps the same test as a hard guard: no valid actor
→ `AccessError` ("sign in with your PIN"); capability missing → `AccessError`. The actor itself is
resolved by `_lr_actor_employee()` (source: `hr_employee_actor.py`), which trusts
`env.user.employee_id` first and only uses the `current_cashier_id` context value as a hint —
never as proof of identity. Details are on the
[POS employee operations](../pos_employee_operations.md) page.

---

## 7. RPC surface of the directory

All four entry points are `@api.model` methods on `hr.employee`, invoked by
`static/src/js/employee_screen.js` through `orm.call`. Each returns the refreshed directory payload
so the screen needs a single round trip.

| Method | Authority check | Purpose |
| --- | --- | --- |
| `lr_pos_employee_directory(config_id, archived=False)` | `_lr_check_viewer()` | Build and return the *Personal* directory. |
| `lr_pos_employee_save(config_id, employee_id, vals, archived=False)` | `_lr_check_manager()` | Create or update an employee, assign its role and (optionally) capability overrides. |
| `lr_pos_employee_attendance(config_id, employee_id, action, archived=False)` | `_lr_check_viewer()`, plus: non-managers may only clock themselves | `check_in` / `check_out` on `hr.attendance`. |
| `lr_pos_employee_archive(config_id, employee_id, archive=True, archived=False)` | `_lr_check_manager()` | Archive (with pre-flight checks) or reactivate. |

### 7.1 Authority checks

| Helper | Rule |
| --- | --- |
| `_lr_is_manager()` | Delegates to `env.user.lr_is_pos_manager()` — `point_of_sale.group_pos_manager` **or** `base.group_system`. Single authority, defined in `la_recaida_branding`. |
| `_lr_check_manager()` | Manager required, else `AccessError`. |
| `_lr_check_viewer()` | Manager, **or** `la_recaida_employees.group_employee_viewer`, **or** `base.group_system`. |
| `_lr_pos_config(config_id)` | Config must exist and belong to a company in `env.companies`. |
| archived listing | `archived=True` is manager-only. |

Group wiring (`security/la_recaida_employees_security.xml`): `group_employee_manager` implies
`group_employee_viewer`, `group_employee_viewer` implies `point_of_sale.group_pos_user`, and
`point_of_sale.group_pos_user` implies `group_employee_viewer`. Practical effect: **every POS user
can read the directory**, only managers can mutate it.

### 7.2 Directory payload

```mermaid
sequenceDiagram
    participant UI as POS Personal screen
    participant E as hr.employee
    participant AT as hr.attendance
    participant PO as pos.order
    participant CFG as pos.config

    UI->>E: lr_pos_employee_directory(config_id, archived)
    E->>E: _lr_check_viewer()
    E->>CFG: _lr_pos_config(config_id) - company check
    E->>E: search company_id in (config company, False)<br/>active = not archived, limit 300, order name,id
    E->>CFG: _lr_role_map(config, employees)
    E->>AT: _lr_attendance_data(employees)
    E->>PO: _lr_sales_data(config, employees)
    E->>E: lr_week_summary() per employee
    E->>E: apply per-row visibility rules
    E-->>UI: employees, options, can_edit, tips_today_total, currency, company, archived
```

Per-row data assembled:

* Identity: `id`, `name`, `job` / `job_id`, `department` / `department_id`, `image` (see below),
  `active`.
* Role: `role`, `role_locked` (true when the employee's user is a POS manager, i.e. role cannot be
  changed from the screen).
* Capabilities: `capabilities` and `role_preset` (subject to the visibility rule below).
* Attendance today: `attendance_state` (`checked_in` / `checked_out`), `check_in`, `hours_today`.
* Sales today for **this** POS: `sales_today`, `tips_today`; response-level `tips_today_total`.
* Week summary: `weekly_ordinary_hours`, `week_worked_hours`, `week_overtime_hours`,
  `week_double_hours`, `week_triple_hours`.
* Contact: `phone`, `email`, `emergency_contact_name`, `emergency_contact_phone`,
  `barcode`.

Response envelope: `options` (jobs and departments of the company, `limit=500`, sorted by name) so
the screen can render its selects, plus `can_edit` (manager flag) which the client uses to hide
mutations, `currency` (symbol of the config currency), `company` name and the `archived` echo.

Supporting helpers:

* `_lr_attendance_data()` — all attendances intersecting today's local-day window
  (`_lr_today_bounds()` → `lr_day_bounds(user tz, today, today+1)`), clipping segments to the window
  and accumulating `hours_today`; sets `checked_in` when an open attendance exists.
* `_lr_sales_data()` — a single `_read_group` on `pos.order` over `paid`/`done` orders of this
  config today, aggregating `amount_total:sum` and `tip_amount:sum` by `employee_id`.
* `_lr_image_payload()` — converts the binary returned by `read()` into a `data:` URI, sniffing
  SVG / PNG / JPEG / WEBP from the base64 prefix; returns `False` for missing or empty images.

### 7.3 Data visibility rules

`lr_pos_employee_directory` deliberately runs with `sudo()` to build the rows and then **filters
per row** before returning. The rule set is the security contract of this screen:

| Data | Manager | Own employee | Any other POS user |
| --- | --- | --- | --- |
| `phone`, `email` (contact PII) | ✅ | ✅ | ❌ empty string |
| `barcode` (POS login credential) | ✅ | ❌ | ❌ empty string |
| `emergency_contact_name` / `_phone` | ✅ | ❌ | ❌ empty string |
| `capabilities` (actual stored flags) | ✅ | ✅ | ❌ replaced by the role's **preset** |
| `role_preset` | ✅ | ✅ | ✅ |
| `role`, `role_locked`, attendance, sales, tips, week hours, image | ✅ | ✅ | ✅ |
| Archived employees (`archived=True`) | ✅ | ❌ (`AccessError`) | ❌ (`AccessError`) |

Exposing the *preset* instead of the stored flags to third parties keeps the screen informative
without leaking which manual overrides a manager granted to a colleague.

### 7.4 Save flow (`lr_pos_employee_save`)

```mermaid
sequenceDiagram
    participant UI as POS Personal screen
    participant E as hr.employee
    participant CFG as pos.config

    UI->>E: lr_pos_employee_save(config_id, employee_id, vals, archived)
    E->>E: _lr_check_manager()
    E->>CFG: _lr_pos_config(config_id)
    E->>E: validate role in (none, supervised, restrictive, cashier, manager)
    alt employee_id given
        E->>E: browse employee, must exist and belong to config company
    end
    E->>E: _lr_clean_employee_vals(config, vals, employee)
    alt existing employee
        E->>E: employee.write(clean)
    else new employee
        E->>E: sudo create with company_id = config company
    end
    opt role provided and not empty
        E->>CFG: _lr_apply_pos_role - rewrite the 4 role lists
        E->>E: _lr_apply_role_preset - role defaults
        opt capabilities dict provided
            E->>E: _lr_apply_capability_overrides
        end
    end
    E-->>UI: lr_pos_employee_directory(config, archived)
```

`_lr_clean_employee_vals()` is the sanitisation boundary. It accepts only a whitelist and raises
`ValidationError` / `UserError` otherwise:

| Input | Rule |
| --- | --- |
| `name` | Required, stripped, non-empty. |
| `work_phone`, `work_email`, `lr_emergency_contact_name`, `lr_emergency_contact_phone` | Stripped strings, only when the key is present. |
| `job_id`, `department_id` | Must resolve to a record of the same company as the config (or a company-less record); falsy values clear the link. |
| `pin` | Matches `\d{4,6}`; must be unique among **active** employees of the same company (excluding the employee being edited). |
| `barcode` | If non-empty, must be unique (excluding the employee being edited). |
| `image_1920` | Valid base64 and ≤ 2 MB (`MAX_IMAGE_BYTES`). The client also pre-checks 2 MB in `onImage()`. |

Notes:

* A blank `pin` in the payload is ignored rather than written, so editing an employee without
  retyping the PIN keeps the existing one (the client only sends `pin` when the field is filled).
* `_lr_apply_capability_overrides()` only accepts the twelve live capability keys (the obsolete
  `lr_can_delete_line` cannot be set from the POS), coerces booleans, clamps a negative discount
  percentage to `0.0`, and is only reached after a manager check.

### 7.5 Attendance toggle (`lr_pos_employee_attendance`)

* Viewer-or-better is the baseline; a **non-manager** may only clock the employee that is currently
  logged in the config's open session (otherwise `AccessError`: "only a manager can clock another
  employee").
* The employee must exist, belong to the config company and be active.
* `check_in` creates an `hr.attendance` only if no open attendance exists; `check_out` closes the
  most recent open one. Both operations are idempotent, so a double tap cannot create duplicates.
* Returns the refreshed directory.

### 7.6 Archive / reactivate (`lr_pos_employee_archive`)

```mermaid
flowchart TD
    START["lr_pos_employee_archive(config, employee, archive)"]
    CHK["_lr_check_manager + _lr_pos_config"]
    CLOCK{"archive = True ?"}
    ATT{"open hr.attendance?<br/>check_out is False"}
    SESS{"open pos.session with<br/>employee in logged_employee_ids?"}
    REM["_lr_remove_pos_roles(config, employee)"]
    W["employee.write(active=False)"]
    REV["write() hook: _lr_revoke_pos_access()"]
    DONE["reactivate: employee.write(active=True)"]
    OUT["return fresh directory"]

    START --> CHK --> CLOCK
    CLOCK -->|yes| ATT
    ATT -->|yes| ERR1["UserError: close the shift first"]
    ATT -->|no| SESS
    SESS -->|yes| ERR2["UserError: close the cash session first"]
    SESS -->|no| REM --> W --> REV --> OUT
    CLOCK -->|no| DONE --> OUT
```

**Field revocation invariant (B4).** `HrEmployee.write()` intercepts `active=False` and calls
`_lr_revoke_pos_access()`, which

1. finds **every** `pos.config` with `module_pos_hr = True` where the employee appears in any of
   the four role lists, and removes the employee from all four lists; and
2. writes the "empty" capability preset (all booleans `False`, `lr_discount_limit_pct = 0.0`).

This means an archive performed from the HR back office, from a script, or through RPC produces the
same revoking result. Reactivation brings the employee back into the directory but **does not**
restore role or capabilities — a manager must assign them again.

---

## 8. Security groups and access rights

| Artifact | Content |
| --- | --- |
| `security/la_recaida_employees_security.xml` | Defines `group_employee_viewer` and `group_employee_manager` under the Point of Sale privilege; cross-links them with `point_of_sale.group_pos_user` / `group_pos_manager`. |
| `security/ir.access.csv` | Row-level access for this addon's own models. `lr.turno.asignado` is readable by `group_employee_viewer`, CRUD by `group_employee_manager` and `hr.group_hr_manager`, with company-scoped record rules. `lr.overtime.threshold` is readable by `base.group_user` and CRUD by managers/HR managers. `lr.pos.cash.drawer` is operable by `group_pos_user`. |
| Field-level `groups` | Every `lr_can_*` field on `hr.employee` is restricted to `hr.group_hr_user` **and** `point_of_sale.group_pos_user`. |
| `models/_security.py` | Exposes a server-only sentinel object (`_LR_SKIP_CAPACITY`) used to mark internal calls. The comment is explicit: the client controls the JSON-RPC context, so a boolean in that context is **not** a trust boundary — only Python code can pass the object. |

---

## 9. Maintenance guide

### 9.1 Adding a new capability flag

1. Add the field to `HrEmployee` in `models/hr_employee_roles.py` with
   `groups="hr.group_hr_user,point_of_sale.group_pos_user"`.
2. Append it to `CAPABILITY_FIELDS`.
3. Add the value to **every** branch of `_lr_role_preset()` — including the default "no role"
   branch, which must return it as `False`.
4. Add the field to the `allowed` set of `_lr_apply_capability_overrides()` and to the `cap_fields`
   list in `lr_pos_employee_directory()`.
5. Mirror it on `HrEmployeePublic` with `related=... , compute_sudo=True`.
6. Add it to `_load_pos_data_fields()` so the POS payload carries it.
7. Expose it in `views/hr_employee_views.xml` and in `capabilityGroups()` / `capabilityLabel()` in
   `static/src/js/employee_screen.js`.
8. Run `scripts/backfill_employee_caps.py` with `DRY_RUN=1` then `CONFIRM_DESTRUCTIVE=1` so existing
   employees receive the new default for their role.

### 9.2 Recurring pitfalls

* `post_init_hook` runs on **install only** in Odoo 20 — an `-u` upgrade leaves flags at their ORM
  default until the backfill script runs.
* Never widen `groups` on `hr.employee` to only `hr.group_hr_user`: the POS load would silently
  break (`AccessError` drops the model).
* Never return `hr.employee` fields to the directory without applying the visibility table in §7.3.
* Do not let a capability be evaluated without `_lr_has_capability()` (active ∧ role ∧ flag) — a raw
  boolean read bypasses the revocation invariant.

---

## 10. Related documentation

* Parent: [Employee master data and scheduling](../employee_master_data_and_scheduling.md)
* Sibling: [Overtime and shifts](employee_master_data_and_scheduling_overtime_and_shifts.md) —
  `lr.overtime.threshold`, `lr.turno.asignado`, `lr_week_summary`, `lr_overtime_breakdown`
* [Addon bootstrap and registration](../addon_bootstrap_and_registration.md) —
  manifest, `post_init_hook`, `res.users` / `res.company` extensions
* [POS employee operations](../pos_employee_operations.md) — order guards, cash drawer, session
  controls, PIN approval that consume these capabilities
* [Employee POS frontend](../employee_pos_frontend.md) — `LrEmployeeScreen`, actor patches,
  blind-close and approval UI
* [Addon overview](../../la_recaida_employees_addon.md)
* [Branding addon](../../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md) —
  `lr_is_pos_manager` authority and `lr_day_bounds`
* [POS ops addon](../../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon.md) —
  `lr.pos.operation` audit sink used by PIN-approved actions
* [Odoo operations and data scripts](../../../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts.md) —
  `scripts/backfill_employee_caps.py`
