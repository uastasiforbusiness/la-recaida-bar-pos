# Overtime Thresholds and Shift Roster (`employee_master_data_and_scheduling_overtime_and_shifts`)

This page documents the **time-and-shift half** of the `employee_master_data_and_scheduling`
module of the `la_recaida_employees` addon:

| Core component | Model | Role |
| --- | --- | --- |
| `LrOvertimeThreshold` — `extra-addons/la_recaida_employees/models/lr_overtime.py` | new model `lr.overtime.threshold` | Statutory **weekly ordinary hours table**, one row per year (optionally per company). |
| `LrTurnoAsignado` — `extra-addons/la_recaida_employees/models/lr_turno_asignado.py` | new model `lr.turno.asignado` | **Shift roster** (cuadrante): planned check-in/check-out per employee, publish + employee confirmation. |

Everything else on this page describes how those two models are *consumed*: the overtime
breakdown helpers on `hr.employee` (`_lr_weekly_threshold`, `lr_overtime_breakdown`,
`lr_week_summary`), the company-level overtime caps on `res.company`, and the way the roster
and the weekly breakdown surface inside the POS **Personal** screen.

> Capabilities, the employee directory (`lr_pos_employee_directory`) and role presets are
> documented in the sibling page
> [capabilities and directory](employee_master_data_and_scheduling_capabilities_and_directory.md).
> This page only refers to them where overtime/shift data crosses into them.

---

## 1. Purpose and business context

The addon encodes the Mexican **Ley Federal del Trabajo (LFT)** weekly-hours reform as data
instead of code:

* the ordinary working week shrinks by two hours per year (48 h in 2026 → 40 h in 2030);
* hours worked beyond the ordinary week are split into **double** and **triple** overtime
  bands, with a per-company cap, plus an optional tolerance and an overflow band above the
  legal maximum.

Because the limit is *time-dependent*, it lives in a table (`lr.overtime.threshold`) keyed by
year, and every computation resolves the applicable row **for the date being evaluated**, never
from a constant. Any change in the statutory calendar is therefore a data edit, not a code
change.

The second half of the module is the operational side: the **cuadrante de turnos**
(`lr.turno.asignado`) lets a manager plan shifts for each employee at a point of sale, publish
them, and lets the employee confirm their own shift from the POS.

### Position inside the system

```mermaid
flowchart TB
    subgraph addon["la_recaida_employees addon"]
        OT["lr.overtime.threshold<br/>weekly ordinary hours per year"]
        TUR["lr.turno.asignado<br/>shift roster"]
        EMP["hr.employee<br/>overtime helpers + capability guards"]
        COMP["res.company<br/>double/triple/tolerance caps"]
        POSCFG["pos.config<br/>role lists + drawer policy"]
        DIR["lr_pos_employee_directory<br/>(POS directory RPC)"]
    end

    subgraph ext["Dependencies"]
        HR["hr / hr.attendance"]
        POSHR["pos_hr / point_of_sale"]
        BRAND["la_recaida_branding<br/>lr_is_pos_manager, lr_day_bounds"]
    end

    OT -->|"_lr_weekly_threshold()"| EMP
    COMP -->|"lr_overtime_double_limit<br/>lr_overtime_triple_limit<br/>lr_overtime_tolerance_hours"| EMP
    EMP -->|"lr_week_summary()"| DIR
    TUR -->|"lr_pos_turno_confirm()"| EMP
    EMP -->|"actor identity"| POSCFG
    DIR --> POSCFG
    EMP --> HR
    EMP --> BRAND
    POSCFG --> POSHR
```

---

## 2. `lr.overtime.threshold` — weekly ordinary hours per year

Defined in `extra-addons/la_recaida_employees/models/lr_overtime.py`.

### 2.1 Fields

| Field | Type | Notes |
| --- | --- | --- |
| `year` | `Integer`, required, indexed | Year the rule applies from. |
| `weekly_hours` | `Float` (`digits=(10, 2)`), required | Weekly hours **from which** overtime starts. |
| `company_id` | `Many2one(res.company)`, `ondelete="cascade"`, indexed | Empty ⇒ global fallback rule for any company without its own row. |
| `active` | `Boolean`, default `True` | Inactive rows are ignored by every lookup. |
| `name` | `Char`, computed + stored | `"<year> · <weekly_hours> h · <company or 'Todas'>"`. |

*Default ordering:* `year desc, company_id, id`.

### 2.2 Uniqueness constraint

`_check_year_company` enforces **one row per (year, company)** — a `ValidationError` is raised
for a duplicate, and the company-less (`company_id = False`) global rows are also checked as
their own group. The constraint is written explicitly (rather than as a SQL constraint) so the
error message is translatable through `self.env._`.

```python
domain = [("year", "=", rule.year), ("id", "!=", rule.id)]
domain.append(("company_id", "=", rule.company_id.id) if rule.company_id
              else ("company_id", "=", False))
```

### 2.3 Seeded statutory calendar

`data/lr_overtime_thresholds.xml` ships the reform schedule inside a `<data noupdate="1">`
block, which means **existing databases are never overwritten by a module upgrade**:

| Year | Weekly ordinary hours |
| --- | --- |
| 2026 | 48 |
| 2027 | 46 |
| 2028 | 44 |
| 2029 | 42 |
| 2030 | 40 |

Because `noupdate="1"` also prevents Odoo from refreshing the records, a correction to a seeded
row must be made by hand in *Jornadas por año* (menu created in
`views/lr_overtime_views.xml`, sequence 30, `hr.group_hr_user`).

### 2.4 Resolution algorithm (`hr.employee._lr_weekly_threshold`)

The rule for a given day is resolved with a **four-step fallback ladder**, always restricted to
`active = True` rows and always queried in `sudo` (the table is config, not user data):

```mermaid
flowchart TD
    S(["day = date being evaluated"]) --> A{"active rule for<br/>employee company,<br/>year <= day.year?"}
    A -->|"yes, latest year"| R1["use it"]
    A -->|"no"| B{"active GLOBAL rule<br/>(company empty),<br/>year <= day.year?"}
    B -->|"yes, latest year"| R2["use it"]
    B -->|"no"| C{"any active rule for<br/>the employee company,<br/>any year?"}
    C -->|"yes, OLDEST year"| R3["use it"]
    C -->|"no"| D{"any active global rule,<br/>any year?"}
    D -->|"yes, OLDEST year"| R4["use it"]
    D -->|"no"| R5["empty recordset"]
```

Design intent (documented in the method docstring): the reform keeps the **last configured**
week when the current year has no row yet, so the "latest year ≤ target" lookup is the primary
path, and the "oldest available" branch is a last-resort fallback rather than a silent failure.
Callers must still handle an empty recordset (see §3.3).

### 2.5 Company-level overtime bands

`res.company` (`models/res_company.py`) carries the three knobs that the breakdown consumes:

| Field | Default | Meaning |
| --- | --- | --- |
| `lr_overtime_double_limit` | `12.0` | Max weekly overtime hours paid at double rate (LFT: 12). |
| `lr_overtime_triple_limit` | `4.0` | Max weekly overtime hours paid at triple rate (LFT: 4). |
| `lr_overtime_tolerance_hours` | `0.0` | Hours subtracted from time worked *before* overtime is computed. |

These three values are also mirrored read-only on `hr.employee`
(`lr_overtime_double_limit`, `lr_overtime_triple_limit` are `related` to
`company_id.*`) so the HR form can show them next to the computed weekly hours.

---

## 3. Overtime computation on `hr.employee`

All helpers live in `models/hr_employee.py`.

### 3.1 `lr_weekly_ordinary_hours` (computed field)

`@api.depends("resource_calendar_id", "company_id")`

```mermaid
flowchart LR
    CAL["resource_calendar_id.hours_per_week"] --> MIN{"calendar hours > 0?"}
    RULE["_lr_weekly_threshold(today)"] --> MIN
    MIN -->|"yes"| M1["min(calendar, rule.weekly_hours)"]
    MIN -->|"no"| M2["rule.weekly_hours"]
    MIN -->|"no rule at all"| M3["0.0"]
```

The legal cap always **tops** the employee's own working calendar: a 50-hour calendar in 2028 is
clamped to the 44-hour statutory week. Exposed read-only in the *POS La Recaida* page of the HR
form (`views/hr_employee_views.xml`, group `Jornada`).

### 3.2 `lr_overtime_breakdown(week_start, hours_worked)`

Public method used by the weekly summary and available to any other caller. Returns a rounded
(2 decimals) dictionary.

```mermaid
flowchart TD
    IN["week_start + hours_worked"] --> DAY["day = to_date(week_start)"]
    DAY --> RULE["rule = _lr_weekly_threshold(day)"]
    RULE -->|"empty"| ERR["UserError:<br/>no hay jornada configurada para el año"]
    RULE --> ORD["ordinary = min(calendar_hours, rule.weekly_hours)<br/>or rule.weekly_hours when calendar is 0"]
    ORD --> TOL["worked = max(0, hours_worked - tolerance)"]
    TOL --> OT["overtime = max(0, worked - ordinary)"]
    OT --> DBL["double = min(overtime, double_limit)"]
    DBL --> TRP["triple = min(max(0, overtime - double_limit), triple_limit)"]
    TRP --> EXC["excess = max(0, overtime - double_limit - triple_limit)"]
    EXC --> OUT["dict: year, threshold_hours, calendar_hours,<br/>ordinary_hours, worked_hours, tolerance_hours,<br/>overtime_hours, double_hours, triple_hours, excess_hours"]
```

Key semantics:

* **Tolerance** is subtracted from *worked* hours, not from the overtime result, so it can never
  create negative overtime (`max(0, ...)`).
* **Double/triple** are cumulative slices of the overtime: `double` first, then `triple` on the
  remainder, and anything beyond both caps is reported as `excess_hours` — visible, but outside
  the two legal bands.
* A **missing rule for the year is a hard error**, on purpose: silently reporting zero overtime
  would produce payroll-relevant numbers with no legal basis. The message tells the user to add
  a row in *Jornadas por año*.
* Zero/negative caps and negative `hours_worked` inputs are clamped, so the function is safe to
  call with raw UI values.

### 3.3 `lr_week_summary(day=None)`

Convenience wrapper used by the POS directory:

1. `week_start = day - day.weekday()` (Monday of the week containing `day`, default: today);
2. sums `worked_hours` of the employee's `hr.attendance` records whose `check_in` falls inside
   `[week_start, week_start + 7 days)` (queried in `sudo`);
3. calls `lr_overtime_breakdown(week_start, total)`;
4. adds `week_start` (ISO date) and `employee_id` to the returned dict.

```mermaid
sequenceDiagram
    participant UI as "POS Personal screen"
    participant EMP as "hr.employee (RPC)"
    participant DIR as "lr_pos_employee_directory"
    participant ATT as "hr.attendance"
    participant OT as "lr.overtime.threshold"
    participant CO as "res.company"

    UI->>EMP: orm.call lr_pos_employee_directory(config_id, archived)
    EMP->>DIR: build directory rows
    loop per employee in the company (limit 300)
        DIR->>EMP: lr_week_summary()
        EMP->>ATT: search check_in in [week_start, week_start+7)
        ATT-->>EMP: attendances (worked_hours)
        EMP->>OT: _lr_weekly_threshold(week_start)
        OT-->>EMP: rule (year, weekly_hours)
        EMP->>CO: double / triple / tolerance caps
        CO-->>EMP: caps
        EMP-->>DIR: ordinary, worked, overtime, double, triple
    end
    DIR-->>UI: employees[] + tips_today_total + options
```

The directory row surfaces these keys, consumed by
`static/src/js/employee_screen.js` (`LrEmployeeScreen.state.draft.week`):

| Directory key | Screen label |
| --- | --- |
| `weekly_ordinary_hours` | ordinary week |
| `week_worked_hours` | worked |
| `week_overtime_hours` | overtime |
| `week_double_hours` | double band |
| `week_triple_hours` | triple band |

> **Maintenance notes.** (a) The loop performs one attendance search plus the threshold lookups
> *per employee* on every directory load — an N+1 pattern by design, bounded by the
> `limit=300` of the directory query. (b) `lr_week_summary` filters on naive datetimes anchored
> at the start of the week, whereas the *same-day* figures in the directory
> (`hours_today`, via `_lr_today_bounds` → `lr_day_bounds` from `la_recaida_branding`) are
> localized to the user timezone. Do not compare a "today" figure to a "week" figure without
> accounting for that difference.

---

## 4. `lr.turno.asignado` — shift roster (cuadrante)

Defined in `extra-addons/la_recaida_employees/models/lr_turno_asignado.py`. Views in
`views/lr_turno_asignado_views.xml`; the window action opens in `calendar,list,form` with the
`calendar` view as primary (week mode, coloured by employee) and the action path `/cuadrante`.
Menu: *Cuadrante de turnos*, child of the addon's employee menu, sequence 20, `hr.group_hr_user`.

### 4.1 Fields

| Field | Type | Notes |
| --- | --- | --- |
| `employee_id` | `Many2one(hr.employee)`, required, `ondelete="cascade"`, indexed | Owner of the shift. |
| `config_id` | `Many2one(pos.config)`, `ondelete="set null"`, indexed | Point of sale the shift belongs to; required for POS confirmation. |
| `company_id` | `Many2one(res.company)`, required, indexed | Defaults to `self.env.company`; enforced by company record rules. |
| `date` | `Date`, computed + stored + indexed | `Date.to_date(check_in_planned)`; drives search filters. |
| `check_in_planned` | `Datetime`, required | Planned start. |
| `check_out_planned` | `Datetime`, required | Planned end. |
| `planned_hours` | `Float`, computed + stored | `(check_out - check_in) / 3600`; summed in the list view. |
| `state` | `Selection(draft, published)`, required, default `draft`, indexed | Roster publication state. |
| `employee_confirmed` | `Boolean`, default `False`, `copy=False` | Set when the employee accepts the shift. |
| `confirmed_at` | `Datetime`, readonly, `copy=False` | Timestamp of that acceptance. |
| `note` | `Text` | Free note. |
| `active` | `Boolean`, default `True` | Archive to remove a shift from the roster. |

*Default ordering:* `check_in_planned desc, id desc`.

### 4.2 Lifecycle

```mermaid
stateDiagram-v2
    [*] --> draft: created
    draft --> published: action_publish() / state = published
    published --> published: action_confirm() or lr_pos_turno_confirm()<br/>employee_confirmed = True, confirmed_at = now
    draft --> archived: active = False
    published --> archived: active = False
    archived --> [*]
```

* `action_publish()` sets `state = "published"` for the whole recordset.
* `action_confirm()` (back-office **Confirmar** button) requires `state == "published"`; any
  other state raises `UserError("Solo se confirma un turno publicado.")`. It stamps
  `employee_confirmed` and `confirmed_at = fields.Datetime.now()`.
* Only a **published** shift can be confirmed — by either path. There is no "unpublish" action;
  to withdraw a published shift, edit the shift or archive it (`active = False`).

### 4.3 Validation rules

| Constraint | Rule | Error |
| --- | --- | --- |
| `_check_planned_times` | `check_out_planned > check_in_planned` (rows missing either value are skipped). | `ValidationError` "La salida planificada debe ser posterior a la entrada." |
| `_check_company` | If the employee has a company, it must equal the shift's `company_id`. | `ValidationError` "El empleado … pertenece a otra compania." |
| `_check_overlap` | No **active** shift of the same employee may overlap: `check_in_planned < other.check_out_planned AND check_out_planned > other.check_in_planned`. | `ValidationError` "El empleado … ya tiene un turno que se cruza con este horario." |

Notes for maintainers:

* The overlap test is the classic half-open-interval intersection, so back-to-back shifts
  (one ending exactly when the next starts) are **allowed**.
* The overlap query filters on `active = True`; an archived shift never blocks a new one.
* The overlap test is **not** scoped by `config_id`: an employee cannot be double-booked across
  two points of sale in overlapping hours, which is the intended reading of a single roster.
* The company check tolerates an employee with no company (`employee_company` falsy ⇒ no error),
  matching how the directory treats `company_id = False` employees as company-agnostic.

### 4.4 Confirming a shift from the POS

`lr_pos_turno_confirm(config_id, turno_id)` is the only POS-facing entry point of this model.
It is `@api.model` and deliberately does its own authorization instead of relying on record
rules, because the POS user is a plain `group_pos_user`.

```mermaid
sequenceDiagram
    participant Employee as "Employee (POS UI)"
    participant Turno as "lr.turno.asignado"
    participant CFG as "pos.config"
    participant EMP as "hr.employee"
    participant SES as "pos.session"

    Employee->>Turno: lr_pos_turno_confirm(config_id, turno_id)
    Turno->>Turno: int() both ids, else UserError
    Turno->>CFG: browse(config_id).exists()
    Turno->>Turno: browse(turno_id).exists()
    alt config or turno missing, or turno.config_id != config
        Turno-->>Employee: UserError "El turno no pertenece a este punto de venta."
    end
    Turno->>EMP: _lr_actor_employee(config)
    EMP->>SES: resolved from user.employee_id,<br/>else current_cashier_id when logged in an opened session
    EMP-->>Turno: actor
    alt no actor or actor != turno.employee_id
        Turno-->>Employee: AccessError "Solo el empleado asignado puede confirmar su turno."
    end
    alt turno.state != published
        Turno-->>Employee: UserError "El turno todavia no esta publicado."
    end
    Turno->>Turno: sudo().write(employee_confirmed = True, confirmed_at = now)
    Turno-->>Employee: True
```

Security properties worth preserving when extending the method:

* **Identity comes from `_lr_actor_employee(config)`**, which trusts the authenticated user's
  employee link and only falls back to the `current_cashier_id` context when the user has no
  employee — and then only if that employee is actually logged into an **opened** session of
  that POS (or the caller is a POS manager). See
  [pos employee operations](../pos_employee_operations.md) for the full identity model.
* **Scope** is the shift's own `config_id`: a token for one point of sale cannot confirm a shift
  belonging to another.
* The final write is elevated (`sudo()`) because a plain POS user has read-only access to the
  roster; the authorization checks above are what make that elevation safe.
* Malformed ids (non-numeric) are rejected before any browse, so no `ValueError` leaks to the
  RPC layer.

---

## 5. Access control

ACLs are declared in `extra-addons/la_recaida_employees/security/ir.access.csv`, and the groups
in `security/la_recaida_employees_security.xml` (see
[addon bootstrap and registration](../addon_bootstrap_and_registration.md) for the group
hierarchy `group_employee_viewer ⊂ group_employee_manager ⊂ point_of_sale.group_pos_manager`).

| Model | Group | Rights |
| --- | --- | --- |
| `lr.overtime.threshold` | `base.group_user` | read |
| `lr.overtime.threshold` | `la_recaida_employees.group_employee_manager` | CRUD |
| `lr.overtime.threshold` | `hr.group_hr_manager` | CRUD |
| `lr.turno.asignado` | `la_recaida_employees.group_employee_viewer` | read |
| `lr.turno.asignado` | `la_recaida_employees.group_employee_manager` | CRUD |
| `lr.turno.asignado` | `hr.group_hr_user` | read |
| `lr.turno.asignado` | `hr.group_hr_manager` | CRUD |

Record rules restrict both models to `company_id in company_ids` (multi-company isolation on
the roster; on the threshold table the same rule applies, which is why global rows
(`company_id = False`) are matched by the fallback ladder in sudo rather than by the user).

Read access to `lr.overtime.threshold` is granted to every internal user because the computed
`hr.employee.lr_weekly_ordinary_hours` resolves the table on read; the lookup is nonetheless
performed with `sudo()` so a POS user's rights can never turn a payroll computation into an
`AccessError`.

---

## 6. Testing and operations

* **Module installation** applies the seeded calendar (`data/lr_overtime_thresholds.xml`) and
  runs `post_init_hook`, which backfills capability presets (`_lr_backfill_role_presets`). That
  hook does **not** touch the roster or the threshold table — see
  [addon bootstrap and registration](../addon_bootstrap_and_registration.md).
* **Upgrades (`-u`)** do not run the post-init hook in Odoo 20; the equivalent manual step is
  `scripts/backfill_employee_caps.py` (documented in
  [pos session recovery](../../../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_pos_session_recovery.md)).
  Neither the hook nor the script modifies overtime thresholds or shifts.
* **QA suites** are wired through `qa/package.json` (`test:personal` targets the employee /
  *Personal* flows); the addon also declares `web.assets_tests` tours in the manifest.
* **Audit trail**: the roster is a plain Odoo model — changes are captured by the `auditlog`
  rules if a rule exists for `lr.turno.asignado`. PIN-based approvals recorded around these
  flows (and the failed-PIN evidence) belong to
  [la_recaida_audit_addon](../../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon.md).

---

## 7. Integration map

```mermaid
flowchart LR
    subgraph models["Models (this page)"]
        OT["lr.overtime.threshold"]
        TUR["lr.turno.asignado"]
    end
    subgraph consumer["Consumers"]
        DIR["hr.employee.lr_pos_employee_directory"]
        SCR["LrEmployeeScreen<br/>(POS Personal tab)"]
        FORM["hr.employee form<br/>POS La Recaida page"]
        ADM["PosConfig drawer policy<br/>(session controls)"]
    end
    OT -->|"ordinary hours"| DIR
    DIR -->|"week_* keys"| SCR
    OT -->|"lr_weekly_ordinary_hours"| FORM
    TUR -->|"confirm from POS"| SCR
    SCR -->|"lr_pos_turno_confirm"| TUR
    ADM -.->|"lr_drawer_block_clocked_in<br/>blocks close with open shifts"| TUR
```

* The **POS Personal screen** renders the weekly figures (`week` block of the draft state) and
  the ordinary/worked/overtime columns per employee; it is documented in
  [employee POS frontend](../employee_pos_frontend.md).
* The **session close** guard `lr_drawer_block_clocked_in` on `pos.config` refuses to close a
  session while any logged employee still has an open `hr.attendance` record — the operational
  complement to the roster (see
  [session controls](../pos_employee_operations/pos_employee_operations_session_controls.md)).
* The **employee block on archive** (`lr_pos_employee_archive`) refuses archiving an employee
  who has an open attendance or an open session, which keeps the roster/attendance data
  consistent with the directory.

---

## 8. Extending this module

| If you need to… | Do this |
| --- | --- |
| Change the statutory week for a year | Edit *Jornadas por año* (`lr.overtime.threshold`), **not** the Python code. Seeded rows are `noupdate="1"` so they will not be refreshed by upgrades. |
| Give one company a different week | Add a row with that company; the company-scoped row wins over the global one for its own years. |
| Change the double/triple split or add a tolerance | Set the fields on `res.company` (`lr_overtime_double_limit`, `lr_overtime_triple_limit`, `lr_overtime_tolerance_hours`). |
| Surface the breakdown elsewhere | Call `employee.lr_overtime_breakdown(week_start, hours_worked)` (public); the returned dict is stable and fully rounded. |
| Consume the roster from another module | Use `lr.turno.asignado` filtering on `active`, `state` and `date`; publish with `action_publish()`, confirm with `action_confirm()`. |
| Add a POS action that confirms another employee's shift | Not possible without extending the identity check: `lr_pos_turno_confirm` only accepts the assigned employee. Manager overrides must be added explicitly and audited. |

---

## 9. Related documentation

* Parent module: [employee master data and scheduling](../employee_master_data_and_scheduling.md)
* Sibling: [capabilities and directory](employee_master_data_and_scheduling_capabilities_and_directory.md)
* Addon overview: [la_recaida_employees addon](../../la_recaida_employees_addon.md)
* Bootstrapping and security groups: [addon bootstrap and registration](../addon_bootstrap_and_registration.md)
* POS-side guards that consume the same actor/identity model:
  [pos employee operations](../pos_employee_operations.md)
* Front-end surfaces: [employee POS frontend](../employee_pos_frontend.md)
* Team-level domain: [workforce and inventory resource controls](../../../Workforce_and_inventory_resource_controls.md)
* Operations scripts (backfills, session recovery):
  [odoo operations and data scripts](../../../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_pos_session_recovery.md)
