# Employee Master & Access — Workforce Calendar and Overtime Rules

## Overview

This sub-module of `la_recaida_employees` owns the **legal/contractual time dimension** of the workforce: the year-by-year legal weekly threshold table (Mexican LFT reform), the company-level overtime banding configuration, and the shift roster ("cuadrante") that employees confirm from the POS.

It answers three operational questions:

| Question | Owner model | Where the answer surfaces |
| --- | --- | --- |
| "What is the legal ordinary weekly workday for this year?" | `lr.overtime.threshold` | `hr.employee.lr_weekly_ordinary_hours`, `lr_overtime_breakdown` |
| "How many hours are paid double / triple / in excess?" | `res.company` (`lr_overtime_*`) | `hr.employee.lr_overtime_breakdown`, Personal screen |
| "Which shift am I assigned and can I confirm it?" | `lr.turno.asignado` | Backend "Cuadrante de turnos" + `lr_pos_turno_confirm` RPC |

The relevant files are:

- `extra-addons/la_recaida_employees/models/lr_overtime.py` — `LrOvertimeThreshold`
- `extra-addons/la_recaida_employees/models/lr_turno_asignado.py` — `LrTurnoAsignado`
- `extra-addons/la_recaida_employees/models/res_company.py` — `ResCompany`
- `extra-addons/la_recaida_employees/data/lr_overtime_thresholds.xml` — seed of the 2026–2030 table
- `extra-addons/la_recaida_employees/views/lr_overtime_views.xml`, `views/lr_turno_asignado_views.xml`
- `extra-addons/la_recaida_employees/security/ir.access.csv`, `security/la_recaida_employees_security.xml`

> **Design rule (R13/R14):** ordinary workday and overtime limits are **never hard-coded constants**. They are read from the per-year table and the company record at runtime. Code that needs a threshold must call the helper methods on `hr.employee` instead of re-deriving them.

The addon manifest declares dependencies on `hr`, `hr_attendance`, `pos_hr`, `point_of_sale` and `la_recaida_branding` (`extra-addons/la_recaida_employees/__manifest__.py`, version `20.0.3.11.0`).

---

## Component Architecture

```mermaid
flowchart TB
    subgraph addon["la_recaida_employees addon"]
        RC["res.company<br/>lr_overtime_double_limit<br/>lr_overtime_triple_limit<br/>lr_overtime_tolerance_hours"]
        OT["lr.overtime.threshold<br/>LrOvertimeThreshold<br/>year · weekly_hours · company"]
        TA["lr.turno.asignado<br/>LrTurnoAsignado<br/>planned shift + confirmation"]
        EMP["hr.employee<br/>overtime and roster helpers"]
    end

    SEED["data/lr_overtime_thresholds.xml<br/>noupdate seed 2026-2030"]
    CFG["pos.config<br/>module_pos_hr and role lists"]
    CLI["LrEmployeeScreen<br/>POS Personal screen"]
    BRAND["res.users.lr_is_pos_manager<br/>la_recaida_branding"]
    AUDIT["lr.pos.operation<br/>la_recaida_pos_ops"]

    SEED --> OT
    OT --> EMP
    RC --> EMP
    TA --> EMP
    CFG --> TA
    CFG --> EMP
    EMP --> CLI
    TA --> CLI
    EMP --> BRAND
    EMP --> AUDIT
```

### Dependency summary

| Component | Depends on | Consumed by |
| --- | --- | --- |
| `LrOvertimeThreshold` | `res.company` | `HrEmployee._lr_weekly_threshold` |
| `ResCompany` (overtime fields) | — | `HrEmployee.lr_overtime_breakdown` |
| `LrTurnoAsignado` | `hr.employee`, `pos.config`, `res.company` | `HrEmployee._lr_actor_employee` (identity), POS RPC |
| `HrEmployee` helpers | all three above | Personal screen directory, approval flows |

The employee identity/authority primitives used by the roster RPC (`_lr_actor_employee`, `_lr_is_manager`, capability guards) are documented in
[Employee Capabilities and Identity](employee_master_and_access_capabilities_and_identity.md) and are **not** repeated here.

---

## Legal Workday Table — `lr.overtime.threshold`

`LrOvertimeThreshold` stores the legal ordinary weekly hours keyed by **year** and, optionally, by **company**. It exists because the Mexican LFT reform reduces the workweek progressively, so a single constant would silently drift out of compliance.

### Fields

| Field | Type | Notes |
| --- | --- | --- |
| `year` | `Integer`, required, indexed | Calendar year the rule applies to |
| `weekly_hours` | `Float` (10, 2), required | Weekly hours after which overtime begins |
| `company_id` | `Many2one res.company`, `ondelete="cascade"`, indexed | Empty = global fallback for companies without their own rule |
| `active` | `Boolean` | Default `True`; inactive rules are ignored by resolution |
| `name` | `Char`, computed stored | `"2026 · 48 h · Todas"` / company name, used in the list view |

Default ordering: `year desc, company_id, id`.

### Uniqueness constraint

`_check_year_company` raises `ValidationError` ("Ya existe una jornada configurada para … en esa compañía") when a second rule exists for the same `(year, company_id)` pair — where "no company" is treated as its own bucket (`company_id = False`). This makes the resolution algorithm deterministic: at most one candidate per year per scope.

### Seeded data

`data/lr_overtime_thresholds.xml` loads five **global** rules inside a `<data noupdate="1">` block, so upgrades never overwrite user edits:

| Year | `weekly_hours` |
| --- | --- |
| 2026 | 48 |
| 2027 | 46 |
| 2028 | 44 |
| 2029 | 42 |
| 2030 | 40 |

Because the block is `noupdate`, adding a new year must be done either through the backend UI ("Jornadas por año") or via a dedicated migration — editing the XML after installation has no effect.

### Resolution algorithm

`HrEmployee._lr_weekly_threshold(day)` in `models/hr_employee.py` performs a four-step fallback search in `sudo`:

```mermaid
flowchart TD
    A["_lr_weekly_threshold(day)"] --> B{"Rule for employee company<br/>with year <= day.year ?"}
    B -->|yes| R1["Take newest such company rule"]
    B -->|no| C{"Rule for company_id = False<br/>with year <= day.year ?"}
    C -->|yes| R2["Take newest global rule"]
    C -->|no| D{"Any active rule for the company ?"}
    D -->|yes| R3["Take oldest company rule"]
    D -->|no| E{"Any active global rule ?"}
    E -->|yes| R4["Take oldest global rule"]
    E -->|no| N["Empty recordset"]
```

The two "year <= day.year" steps implement the reform's stability clause: if the current year has no row yet, the **most recent past** workday keeps applying. The "oldest rule" steps are a last-resort fallback for dates earlier than the first configured year.

Callers must handle the empty case:

- `_compute_lr_weekly_ordinary_hours` → `0.0` (field `lr_weekly_ordinary_hours` is `groups="hr.group_hr_user"`).
- `lr_overtime_breakdown` → raises `UserError` telling the user to add a row in "Jornadas por año".

### Effective ordinary hours

`HrEmployee._compute_lr_weekly_ordinary_hours` (depends on `resource_calendar_id`, `company_id`) computes:

```
ordinary = min(calendar.hours_per_week, rule.weekly_hours)   # if the calendar defines hours
ordinary = rule.weekly_hours                                 # otherwise
```

So a part-time contract keeps its shorter calendar, and a contract longer than the legal maximum is **capped** at the legal threshold — the excess becomes overtime.

---

## Overtime Banding — `res.company`

`extra-addons/la_recaida_employees/models/res_company.py` adds three company-level knobs. They are the only place the double/triple ratios are configured.

| Field | Default | Meaning |
| --- | --- | --- |
| `lr_overtime_double_limit` | `12.0` | Weekly overtime hours paid at double time (LFT: 12) |
| `lr_overtime_triple_limit` | `4.0` | Weekly overtime hours paid at triple time (LFT: 4) |
| `lr_overtime_tolerance_hours` | `0.0` | Hours subtracted from worked time **before** overtime is computed |

`hr.employee` mirrors the two limits as read-only related fields `lr_overtime_double_limit` / `lr_overtime_triple_limit` (`groups="hr.group_hr_user"`) so HR forms can show them without exposing `res.company`.

### Breakdown computation

`HrEmployee.lr_overtime_breakdown(week_start, hours_worked)` returns a rounded dictionary and never raises on negative input:

```mermaid
flowchart TD
    A["lr_overtime_breakdown(week_start, hours_worked)"] --> B["Resolve rule for week_start.year"]
    B --> C{"Rule found ?"}
    C -->|no| X["UserError: no workday configured for the year"]
    C -->|yes| D["ordinary = min(calendar hours, rule.weekly_hours)"]
    D --> E["worked = max(0, hours_worked - tolerance)"]
    E --> F["overtime = max(0, worked - ordinary)"]
    F --> G["double = min(overtime, double_limit)"]
    G --> H["triple = min(overtime - double_limit, triple_limit)"]
    H --> I["excess = overtime - double_limit - triple_limit"]
```

Returned keys: `year`, `threshold_hours`, `calendar_hours`, `ordinary_hours`, `worked_hours`, `tolerance_hours`, `overtime_hours`, `double_hours`, `triple_hours`, `excess_hours` (all `float_round(..., precision_digits=2)`).

`excess_hours` deliberately reports overtime beyond the legal weekly maximum instead of silently folding it into the triple band, so payroll can flag it.

### Weekly aggregation for the POS

`HrEmployee.lr_week_summary(day=None)`:

1. Takes `day` (or context today) and computes `week_start = today - timedelta(days=today.weekday())` (Monday).
2. Sums `worked_hours` of `hr.attendance` records for the employee with `check_in` inside `[week_start, week_start + 7 days)`, read in `sudo`.
3. Feeds the total into `lr_overtime_breakdown` and adds `week_start` (ISO) and `employee_id`.

This summary is what fills the `week_*` columns of the POS Personal directory (`lr_pos_employee_directory` → `weekly_ordinary_hours`, `week_worked_hours`, `week_overtime_hours`, `week_double_hours`, `week_triple_hours`), rendered by `LrEmployeeScreen` (`weekly/ordinary/worked/overtime/double/triple` in `state.draft.week`). See [Employee POS Frontend](../employee_pos_frontend.md) for the screen internals.

```mermaid
sequenceDiagram
    participant UI as LrEmployeeScreen
    participant EMP as hr.employee
    participant ATT as hr.attendance
    participant OT as lr.overtime.threshold
    participant CO as res.company
    UI->>EMP: lr_pos_employee_directory(config_id)
    EMP->>ATT: search check_in in [week_start, week_start + 7d)
    ATT-->>EMP: worked_hours per attendance
    EMP->>EMP: lr_week_summary() to lr_overtime_breakdown()
    EMP->>OT: _lr_weekly_threshold(week_start)
    OT-->>EMP: weekly_hours
    EMP->>CO: double_limit, triple_limit, tolerance_hours
    CO-->>EMP: company banding
    EMP-->>UI: ordinary, worked, overtime, double, triple hours
```

---

## Shift Roster — `lr.turno.asignado`

`LrTurnoAsignado` models a planned shift assigned to an employee, optionally scoped to one POS, that must be **published** and then **confirmed** by the employee before it counts as accepted.

### Fields

| Field | Type | Notes |
| --- | --- | --- |
| `employee_id` | `Many2one hr.employee`, required, `ondelete="cascade"`, indexed | Owner of the shift |
| `config_id` | `Many2one pos.config`, `ondelete="set null"`, indexed | POS the shift belongs to; also the authorization scope of the RPC |
| `company_id` | `Many2one res.company`, required, indexed, defaults to `self.env.company` | Multi-company isolation |
| `date` | `Date`, computed stored from `check_in_planned`, indexed | Day bucket used by the date filter |
| `check_in_planned` | `Datetime`, required | Start of the planned shift |
| `check_out_planned` | `Datetime`, required | End of the planned shift |
| `planned_hours` | `Float`, computed stored | `(check_out - check_in)` in hours, `0.0` when incomplete |
| `state` | `Selection(draft, published)`, required, indexed, default `draft` | Publication workflow |
| `employee_confirmed` | `Boolean`, `copy=False` | Set once by the employee |
| `confirmed_at` | `Datetime`, readonly, `copy=False` | Server timestamp of the confirmation |
| `note` | `Text` | Free-form note visible on the form |
| `active` | `Boolean` | Archiving removes the row from overlap checks and default searches |

Default ordering: `check_in_planned desc, id desc` (most recent planned shift first).

### Validation rules

| Constraint | Rule | Error |
| --- | --- | --- |
| `_check_planned_times` | `check_out_planned > check_in_planned` | "La salida planificada debe ser posterior a la entrada." |
| `_check_company` | employee's company (when set) must equal `company_id` | "El empleado … pertenece a otra compania." |
| `_check_overlap` | no other **active** shift of the same employee overlaps | "El empleado … ya tiene un turno que se cruza con este horario." |

Overlap is a half-open interval test, so back-to-back shifts are allowed and identical boundaries are rejected:

```python
("check_in_planned", "<", turno.check_out_planned) and
("check_out_planned", ">", turno.check_in_planned)
```

The constraint fires on `employee_id`, `check_in_planned`, `check_out_planned` and `active`, so re-activating an archived shift re-runs the check.

### Lifecycle

```mermaid
stateDiagram-v2
    [*] --> draft: create
    draft --> published: action_publish
    published --> draft: write state draft
    published --> published: action_confirm / lr_pos_turno_confirm
    published --> archived: active False
    archived --> published: active True re-runs overlap check
```

- `action_publish()` — bulk-writes `state = "published"`. Available from the form header while `state != "published"`.
- `action_confirm()` — backend confirmation; raises `UserError` ("Solo se confirma un turno publicado.") unless the shift is published, then stamps `employee_confirmed = True` and `confirmed_at = now`.
- Un-publishing is not a dedicated button; it is a plain `write` on `state`, which does **not** reset `employee_confirmed`. Re-publishing therefore keeps the stale confirmation — a known behaviour to keep in mind when rescheduling.

### Confirming a shift from the POS

`LrTurnoAsignado.lr_pos_turno_confirm(config_id, turno_id)` is the only RPC entry point. It enforces four gates in order:

```mermaid
sequenceDiagram
    participant POS as POS client
    participant TA as lr.turno.asignado
    participant CFG as pos.config
    participant EMP as hr.employee
    POS->>TA: lr_pos_turno_confirm(config_id, turno_id)
    TA->>TA: coerce both ids to int
    TA->>CFG: browse and exists
    TA->>TA: check turno.config_id == config
    TA->>EMP: _lr_actor_employee(config)
    EMP-->>TA: authenticated actor employee
    TA->>TA: check actor == turno.employee_id
    TA->>TA: check state == published
    TA->>TA: sudo write employee_confirmed and confirmed_at
    TA-->>POS: True
```

| Gate | Failure |
| --- | --- |
| `int()` coercion of both ids | `UserError` "El turno no es valido." |
| both records exist and `turno.config_id == config` | `UserError` "El turno no pertenece a este punto de venta." |
| actor resolved by `_lr_actor_employee(config)` equals `employee_id` | `AccessError` "Solo el empleado asignado puede confirmar su turno." |
| `state == "published"` | `UserError` "El turno todavia no esta publicado." |

Because identity comes from `_lr_actor_employee` (authenticated user's employee, or a `current_cashier_id` that is provably logged into an open session of **that** POS), a raw RPC cannot confirm somebody else's shift. See
[Employee Capabilities and Identity](employee_master_and_access_capabilities_and_identity.md) for the identity resolution rules.

---

## Access Control and Navigation

Backend views (`views/lr_turno_asignado_views.xml`, `views/lr_overtime_views.xml`) are reachable from the **Empleados** application menu created in `views/lr_employee_menus.xml`:

| Menu | Action | Sequence | Group |
| --- | --- | --- | --- |
| Empleados | `hr.employee` kanban/list/form | 25 | `hr.group_hr_user` |
| Cuadrante de turnos | `lr.turno.asignado` calendar/list/form | 20 | `hr.group_hr_user` |
| Jornadas por año | `lr.overtime.threshold` list/form | 30 | `hr.group_hr_user` |

The roster action uses `path = "cuadrante"`; the default view mode is `calendar,list,form` with `date_start="check_in_planned"`, `date_stop="check_out_planned"` and `color="employee_id"` (week mode), so a planner sees the schedule as a weekly board per employee.

### Model access rights (`security/ir.access.csv`)

| Model | Group | Operations |
| --- | --- | --- |
| `lr.overtime.threshold` | `base.group_user` | read |
| `lr.overtime.threshold` | `la_recaida_employees.group_employee_manager` | CRUD |
| `lr.overtime.threshold` | `hr.group_hr_manager` | CRUD |
| `lr.turno.asignado` | `la_recaida_employees.group_employee_viewer` | read |
| `lr.turno.asignado` | `la_recaida_employees.group_employee_manager` | CRUD |
| `lr.turno.asignado` | `hr.group_hr_user` | read |
| `lr.turno.asignado` | `hr.group_hr_manager` | CRUD |

Both models also carry multi-company record rules restricted by `company_id in company_ids` (`access_lr_overtime_*` / `access_lr_turno_asignado_company*`).

The group hierarchy is declared in `security/la_recaida_employees_security.xml`: `group_pos_user` implies `group_employee_viewer`, and `group_pos_manager` implies `group_employee_manager`. Any POS user can therefore **read** the roster, while only POS managers or HR managers can edit it. The `pos.config` role lists, `_lr_is_pos_manager` authority and capability guards live in
[Employee Capabilities and Identity](employee_master_and_access_capabilities_and_identity.md).

### `pos.config` interplay

`extra-addons/la_recaida_employees/models/pos_config.py` contributes a constraint that is directly relevant to roster assignment quality: `_lr_check_role_lists_disjoint` rejects any employee present in two role lists of the same POS ("Un empleado no puede estar en dos listas de rol del POS a la vez. Asigna un solo rol desde Personal."). Because `lr.turno.asignado.config_id` points at the same POS, a shift can never be attached to a POS where the employee's role is ambiguous.

### Approval trail

When an action involving employees is authorized by a manager PIN, `HrEmployee._lr_log_approval` writes an `lr.pos.operation` record (from `la_recaida_pos_ops`) with `requester_id`, `approver_id`, `reason` and a free-form payload, falling back to the document chatter if that model is unavailable. See
[la_recaida_pos_ops addon](../../la_recaida_pos_ops_addon/la_recaida_pos_ops_operation_audit.md) and the broader audit
[la_recaida_audit addon](../../../audit_compliance_and_quality_assurance/la_recaida_audit_addon.md).

---

## Runtime Behaviour and Failure Modes

| Situation | Behaviour | Recovery |
| --- | --- | --- |
| No rule for the current year, but an earlier one exists | The earlier rule keeps applying (code never raises) | Add the new year in "Jornadas por año" |
| No active rule at all | `lr_weekly_ordinary_hours = 0.0`; `lr_overtime_breakdown` raises `UserError` | Insert rows in "Jornadas por año" |
| Worked hours below ordinary | `overtime_hours = 0.0`, all bands zero | — |
| Overtime above `double + triple` limits | Remainder reported in `excess_hours` | Review with payroll |
| Employee calendar shorter than the legal week | Ordinary hours follow the calendar, not the table | — |
| Employee calendar longer than the legal week | Ordinary hours are capped at the table value | — |
| Overlapping shift attempt | `ValidationError`, nothing written | Archive or move the conflicting shift |
| Confirming an unpublished shift from the POS | `UserError`, `employee_confirmed` untouched | Publish the shift first |
| Threshold seed edited in the XML after installation | No effect (`noupdate="1"`) | Edit through the UI or add a migration |

### Related operational notes

- The `post_init_hook` in `extra-addons/la_recaida_employees/hooks.py` backfills **capability presets** on install only (Odoo does not run it on `-u`); after an upgrade, `scripts/backfill_employee_caps.py` must be run. This concerns capabilities, documented in
  [Employee Capabilities and Identity](employee_master_and_access_capabilities_and_identity.md) and
  [Recaida Bootstrap and Backfill](../../../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_recaida_bootstrap_and_backfill.md).
- The addon ships no dedicated migration for `lr.overtime.threshold` or `lr.turno.asignado`; both tables are created on install and are safe for `noupdate` seeds.
- `_lr_is_pos_manager` (the single authority used by roster/employee guards) is defined in the branding addon — see
  [la_recaida_branding addon](../../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md).

---

## Extension Points

| I need to… | Do this |
| --- | --- |
| Add a future legal workday year | Create an `lr.overtime.threshold` row via UI, or a data file with `noupdate` semantics for a new year |
| Give one branch a longer/shorter legal week | Create a company-scoped row for that year; it takes precedence over the global row |
| Change the double/triple split | Edit `lr_overtime_double_limit` / `lr_overtime_triple_limit` on `res.company` |
| Ignore the first N minutes of a week before counting overtime | Set `lr_overtime_tolerance_hours` on `res.company` |
| Compute overtime for a specific week in code | `employee.lr_overtime_breakdown(week_start, hours_worked)` |
| Show the current week for an employee | `employee.lr_week_summary(day)` |
| Plan shifts | Create `lr.turno.asignado` records, then `action_publish` |
| Let the POS confirm a shift | Call `lr.turno.asignado.lr_pos_turno_confirm(config_id, turno_id)` — never `action_confirm` from the client |

---

## See Also

- [la_recaida_employees addon](../../la_recaida_employees_addon.md) — addon-level overview, manifest and assets
- [Employee Capabilities and Identity](employee_master_and_access_capabilities_and_identity.md) — capability flags, role presets, actor resolution, `_security.py`
- [POS Employee Operations](../pos_employee_operations.md) — cash drawers, session and order hooks
- [Employee POS Frontend](../employee_pos_frontend.md) — `LrEmployeeScreen`, approval dialog, blind close
- [la_recaida_pos_ops addon](../../la_recaida_pos_ops_addon.md) — `lr.pos.operation` audit trail
- [la_recaida_audit addon](../../../audit_compliance_and_quality_assurance/la_recaida_audit_addon.md) — compliance pack and reviews
- [la_recaida_branding addon](../../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md) — `lr_is_pos_manager` authority
