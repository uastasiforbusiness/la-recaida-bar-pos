# Addon Bootstrap and Registration (`la_recaida_employees`)

> Module: `la_recaida_employees` · Version `20.0.3.11.0` · Category *Point of Sale* · License LGPL-3
> Path: `extra-addons/la_recaida_employees/`
> Parent: [La Recaida Empleados addon](../la_recaida_employees_addon.md) · Hub: [Workforce and inventory resource controls](../../Workforce_and_inventory_resource_controls.md)

This page documents the **installation boundary** of the `la_recaida_employees` addon: how Odoo
registers the module, which dependency graph it locks into, what runs *once* at install time
(`post_init_hook`), how that bootstrap is repeated manually after an upgrade, and the two small
"bridge" models (`res.company`, `res.users`) plus the server-only security sentinel that this
boundary owns.

Everything that the boundary *enables* — POS cash drawers, capability guards, the employee
screen — is documented in the sibling pages:

| Concern | Page |
|---|---|
| Cash drawers, POS session/order guards | [pos_employee_operations.md](pos_employee_operations.md) |
| `hr.employee` master data, turnos, overtime table | [employee_master_data_and_scheduling.md](employee_master_data_and_scheduling.md) |
| Personal screen (OWL) and PIN approval dialog | [employee_pos_frontend.md](employee_pos_frontend.md) |

---

## 1. Purpose of the bootstrap layer

The bootstrap layer answers four questions every time the module is installed or upgraded:

1. **Does the module load at all?** — the dependency chain `hr → hr_attendance → pos_hr →
   point_of_sale → la_recaida_branding` must be present, and the manifest must register XML data,
   security records, and POS asset bundles in the right order.
2. **Are the security groups wired into the POS privilege tree?** — the addon creates
   `group_employee_viewer` / `group_employee_manager` and *injects* them as implied groups of
   `point_of_sale.group_pos_user` / `group_pos_manager`, so every POS user automatically becomes
   an employee-directory reader.
3. **Do employees that already have a POS role get their capability flags?** — the role→capability
   preset matrix is applied once by `post_init_hook` (install only) and afterwards by the manual
   ORM backfill script.
4. **Are server-side trust boundaries and company defaults in place?** — the `_LR_SKIP_CAPACITY`
   sentinel object, the LFT overtime limits on `res.company`, and the cash-movement permission
   bridge on `res.users`.

---

## 2. Component inventory

| File | Component | Role in the bootstrap |
|---|---|---|
| `la_recaida_employees/__init__.py` | module root | Imports `hooks` and `models`, re-exports `post_init_hook` so the manifest string resolves. |
| `la_recaida_employees/__manifest__.py` | manifest | Declares dependencies, `data` load order, `assets`, and `"post_init_hook": "post_init_hook"`. |
| `la_recaida_employees/hooks.py` | `post_init_hook(env)` | Install-time idempotent backfill of role presets; never blocks the install. |
| `la_recaida_employees/models/__init__.py` | registry | Import order of the 15 model modules (roles → actor → overtime → approval → pos → public → masters → POS extensions → security helpers). |
| `la_recaida_employees/models/_security.py` | `_LR_SKIP_CAPACITY` | Opaque `object()` used as an unforgeable "skip the capability guard" context marker. |
| `la_recaida_employees/models/res_company.py` | `ResCompany` | Company-level overtime defaults: double limit (12 h), triple limit (4 h), tolerance (0 h). |
| `la_recaida_employees/models/res_users.py` | `ResUsers._has_cash_move_permission` | Extends the core cash-movement permission to an employee logged into an open session with `lr_can_cash_in_out`, or to a manager-approved PIN (R15). |
| `security/la_recaida_employees_security.xml` | `res.groups` records | Creates the two employee groups and chains them into the POS privilege. |
| `security/ir.access.csv` | access rules | Model ACLs for `lr.overtime.threshold`, `lr.pos.cash.drawer`, `lr.turno.asignado` (+ per-company record rules). |
| `data/lr_overtime_thresholds.xml` | `lr.overtime.threshold` | Seeds the LFT schedule 2026→2030 (48/46/44/42/40 h) with `noupdate="1"`. |
| `scripts/backfill_employee_caps.py` | CLI script | Manual, guarded re-run of the same backfill after `-u`. |

---

## 3. Dependency graph and registration

```mermaid
flowchart TD
    BRAND["la_recaida_branding<br/>lr_is_pos_manager, lr_day_bounds"]
    HR["hr"]
    ATT["hr_attendance"]
    POSHR["pos_hr"]
    POS["point_of_sale"]
    EMP["la_recaida_employees<br/>bootstrap layer"]

    BRAND --> EMP
    HR --> EMP
    ATT --> EMP
    POSHR --> EMP
    POS --> EMP

    EMP --> OPS["la_recaida_pos_ops"]
    EMP --> INV["la_recaida_inventory"]
    EMP --> AUD["la_recaida_audit"]

    EMP --> GRP1["res.groups:<br/>group_employee_viewer"]
    EMP --> GRP2["res.groups:<br/>group_employee_manager"]
    GRP1 -.implies.-> POS
    GRP2 -.implies.-> POSHR
```

**Why the order matters**

- `point_of_sale` provides `pos.config`, the four employee role lists (`supervised_*`,
  `restrictive_*`, `cashier_*`, `manager_*`) and the POS asset bundle `point_of_sale._assets_pos`.
- `pos_hr` provides the `hr.employee.pin` credential and the `module_pos_hr` toggle that the
  capability guards use to decide whether an order/session is employee-scoped.
- `hr` / `hr_attendance` provide `hr.employee`, `hr.attendance`, `hr.job`, `hr.department`.
- `la_recaida_branding` is the **single authority** for "is this user a POS manager"
  (`res.users.lr_is_pos_manager`) and for the local-day boundary helper `lr_day_bounds`, both
  consumed by the registration-level guards. No addon re-implements that check.
  See [la_recaida_branding_addon.md](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md).

Downstream addons (`la_recaida_pos_ops`, `la_recaida_inventory`, `la_recaida_audit`) declare
`la_recaida_employees` as a dependency, which is what guarantees they are upgraded *after* the
capability flags exist.

### 3.1 Python registration order

```mermaid
sequenceDiagram
    participant Odoo as Odoo registry
    participant Init as la_recaida_employees/__init__.py
    participant Hooks as hooks.py
    participant Models as models/__init__.py
    participant Hook as post_init_hook(env)

    Odoo->>Init: import addon package
    Init->>Hooks: from . import hooks
    Init->>Models: from . import models
    Models-->>Odoo: 15 model modules registered
    Init-->>Odoo: post_init_hook symbol exported
    Odoo->>Odoo: load security XML, ACL CSV, data XML, views
    Odoo->>Hook: only when update_operation == install
    Hook->>Hook: hr.employee._lr_backfill_role_presets(dry_run=False)
    Hook-->>Odoo: log "backfill presets OK (N empleados, M ajustados)"
```

`models/__init__.py` deliberately imports `hr_employee_roles` **first**: it defines the module-level
constants (`ROLE_FIELDS`, `CAPABILITY_FIELDS`, `EMPLOYEE_MANAGER_GROUP`, `EMPLOYEE_VIEWER_GROUP`,
`POS_MANAGER_GROUP`, `MAX_IMAGE_BYTES`) that `pos_config.py`, `hr_employee.py` and the POS guards
import at class-definition time. `_security.py` is imported by `pos_order.py`/`pos_order_line.py`.

### 3.2 Manifest data load order

```python
"data": [
    "security/la_recaida_employees_security.xml",   # groups exist before ACLs reference them
    "security/ir.access.csv",                       # ACLs reference the groups above
    "data/lr_overtime_thresholds.xml",              # noupdate=1 seed: 2026..2030 weekly hours
    "views/hr_employee_views.xml",
    "views/lr_employee_menus.xml",
    "views/lr_overtime_views.xml",
    "views/lr_turno_asignado_views.xml",
    "views/cash_drawer_views.xml",
],
```

The two security files must be first; every later record (views, menus, access rules, cash drawer
actions) evaluates `group_employee_viewer` / `group_employee_manager` by XML id.

### 3.3 Asset bundles

| Bundle | Contents | Notes |
|---|---|---|
| `point_of_sale._assets_pos` | `employee_screen.css`, `employee_screen.xml`, `employee_screen.js`, `pos_approval.js`, `pos_actor_patches.js`, `pos_blind_close.xml`, `pos_blind_close.js` | Loaded by every POS device. A stale browser cache silently disables actor attribution and blind close — a hard reload is required after upgrade. |
| `web.assets_tests` | `static/tests/tours/*` | QA tours, opt-in via `?debug=1&tour=…`. |

---

## 4. `post_init_hook` — the install-time backfill

`hooks.py::post_init_hook(env)` is a three-step wrapper around
`hr.employee._lr_backfill_role_presets(dry_run=False)`:

1. **Call the ORM backfill.** For every `pos.config` with `module_pos_hr = True`, compute the
   effective role of every employee listed in any of the four role lists, derive the capability
   preset for that role, and write only the fields that differ.
2. **Never block the install.** Any exception is caught and logged
   (`_logger.exception("...backfill de presets fallo; ejecutar scripts/backfill_employee_caps.py
   en su lugar.")`); the install continues.
3. **Report.** `_logger.info("la_recaida_employees: backfill presets OK (%d empleados, %d
   ajustados)", ...)`.

### 4.1 Install vs upgrade — the critical distinction

```mermaid
flowchart TD
    A["Module operation"] --> B{"update_operation"}
    B -->|install| C["post_init_hook(env) runs"]
    C --> D["Presets applied to employees<br/>already carrying a POS role"]
    B -->|"upgrade -u"| E["post_init_hook is NOT called<br/>(Odoo 20 loading.py)"]
    E --> F["Flags lr_can_* stay at default False"]
    F --> G["Operator runs<br/>scripts/backfill_employee_caps.py"]
    G --> H["Same ORM path, same presets"]
    D --> I["Idempotent: unchanged fields are not written"]
    H --> I
```

Odoo 20 only calls `post_init_hook` when `update_operation == 'install'`; a `-u` is an `upgrade`
and skips it. Consequence of forgetting the script: roles remain assigned on `pos.config` but the
`lr_can_*` flags stay `False`, which in the till means the cash button is hidden,
`try_cash_in_out` is denied, cancellation is denied and discounts are denied. It is a **missing
deployment step, not a data corruption**.

### 4.2 Backfill semantics

- **Scope:** only employees with an effective role other than `none` in at least one POS with
  `module_pos_hr`.
- **Role precedence** (`HrEmployee._lr_role_for`, same as `pos_hr`):
  POS-manager group on the linked user → `supervised` → `cashier` → `restrictive` → listed
  `manager`. A `pos.config` constraint keeps the four lists disjoint, so the last tiers are only
  reachable for malformed data.
- **Idempotence:** the hook compares preset values against current values and writes only the
  diff; a second run reports `0 ajustados`.
- **Return shape:** a list of `{config_id, employee_id, role, changed[]}` dicts — used for
  dry-run reporting and audit trails.
- **Pure ORM, no SQL:** this satisfies the repository invariant *I20* (scripts mutate only through
  the ORM).

### 4.3 The manual re-run: `scripts/backfill_employee_caps.py`

```mermaid
flowchart TD
    S["odoo shell -d DB --no-http < backfill_employee_caps.py"] --> E1{"DRY_RUN=1 or<br/>CONFIRM_DESTRUCTIVE=1?"}
    E1 -- no --> X1["SystemExit: only-read mode requires a flag"]
    E1 -- yes --> E2{"Open POS sessions on<br/>module_pos_hr configs?"}
    E2 -- "yes and no ALLOW_OPEN_SESSION=1" --> X2["SystemExit: cancelled, list sessions"]
    E2 -- "no / allowed" --> R["_lr_backfill_role_presets(dry_run=DRY_RUN or not CONFIRMED)"]
    R --> P["Print AJUSTAR/OK per employee + totals"]
    P --> E3{"CONFIRMED and not DRY_RUN?"}
    E3 -- yes --> C["env.cr.commit()"]
    E3 -- no --> N["print DRY_RUN: nothing written"]
```

| Environment variable | Effect |
|---|---|
| *(none)* | Script refuses to run (read-only safety). |
| `DRY_RUN=1` | Audits and prints `AJUSTAR`/`OK` per employee; writes nothing. |
| `CONFIRM_DESTRUCTIVE=1` | Applies the presets and commits. |
| `ALLOW_OPEN_SESSION=1` | Overrides the open-session abort (explicit risk acceptance). |

**Invocation note (deployment-specific):** the CLI must go through the container entrypoint so
database credentials are assembled — `docker compose exec odoo /entrypoint.sh odoo shell …`
(`config/odoo-entrypoint.sh` copies `odoo.conf` to `/tmp` with `600` and injects
`admin_passwd`). See
[container_deployment_and_bootstrap.md](../../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md)
and [odoo_operations_and_data_scripts.md](../../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts.md).

### 4.4 Role → capability preset matrix

Applied by both the hook and the manual script (`HrEmployee._lr_role_preset`); the same matrix is
what the Personal screen shows as `role_preset`.

| Capability | `supervised` | `restrictive` | `cashier` | `manager` | *(no role)* |
|---|:--:|:--:|:--:|:--:|:--:|
| `lr_can_take_orders` | ✅ | ✅ | ✅ | ✅ | ❌ |
| `lr_can_pay` | ❌ | ✅ | ✅ | ✅ | ❌ |
| `lr_can_discount` | ❌ | ❌ | ✅ | ✅ | ❌ |
| `lr_discount_limit_pct` | 0 | 0 | **5.0** | 0 (no cap) | 0 |
| `lr_can_change_price` | ❌ | ❌ | ❌ | ✅ | ❌ |
| `lr_can_refund` | ❌ | ❌ | ❌ | ✅ | ❌ |
| `lr_can_cash_in_out` | ❌ | ❌ | ✅ | ✅ | ❌ |
| `lr_can_close_session` | ❌ | ❌ | ✅ | ✅ | ❌ |
| `lr_blind_cash_close` | ❌ | ❌ | ❌ | ✅ | ❌ |
| `lr_can_delete_unsent_line` | ✅ | ✅ | ✅ | ✅ | ❌ |
| `lr_can_delete_sent_line` | ❌ | ❌ | ❌ | ✅ | ❌ |
| `lr_can_delete_order` | ❌ | ❌ | ❌ | ✅ | ❌ |
| `lr_can_delete_line` *(obsolete)* | ❌ | ❌ | ❌ | ✅ | ❌ |

The *(no role)* column is the "no residual capabilities" rule (**B4**): assigning `none` applies an
all-false preset server-side, and archiving an employee revokes the roles plus every capability in
every POS (`HrEmployee.write` → `_lr_revoke_pos_access`).

---

## 5. Security bootstrap

### 5.1 Group wiring (`security/la_recaida_employees_security.xml`)

```mermaid
flowchart LR
    VIEW["la_recaida_employees.<br/>group_employee_viewer"] --> POSU["point_of_sale.group_pos_user"]
    MGR["la_recaida_employees.<br/>group_employee_manager"] --> VIEW
    POSM["point_of_sale.group_pos_manager"] --> MGR
    POSU -.implied.-> VIEW
    POSM -.implied.-> MGR
    PRIV["privilege:<br/>point_of_sale.res_groups_privilege_point_of_sale"] --- VIEW
    PRIV --- MGR
```

- Both new groups are attached to the POS **privilege**, so they render inside the standard POS
  permissions widget rather than as orphan groups.
- The XML also patches the *core* groups (`point_of_sale.group_pos_user` and
  `point_of_sale.group_pos_manager`) to imply the new ones — this is what makes the Personal screen
  reachable for every POS user without touching core code.
- Authority checks used by the registration helpers:
  `HrEmployee._lr_is_manager()` → `res.users.lr_is_pos_manager()`
  (`point_of_sale.group_pos_manager` **or** `base.group_system`, the break-glass path) and
  `_lr_check_viewer()` (`manager` or `group_employee_viewer` or system).

### 5.2 Model ACLs (`security/ir.access.csv`)

| Model | Group | Ops |
|---|---|---|
| `lr.overtime.threshold` | `base.group_user` / `group_employee_manager` / `hr.group_hr_manager` | read / crud / crud |
| `lr.pos.cash.drawer` | `point_of_sale.group_pos_user` / `group_pos_manager` / `hr.group_hr_manager` | cru / crud / crud |
| `lr.turno.asignado` | `group_employee_viewer` / `group_employee_manager` / `hr.group_hr_user` / `hr.group_hr_manager` | r / crud / r / crud |

Two extra rows per model apply the multi-company record rule
(`[('company_id', 'in', company_ids)]`) and are the reason `POS user` never gets `delete` on a cash
drawer while `manager` does. Cash drawer behaviour is covered in
[pos_employee_operations.md](pos_employee_operations.md).

### 5.3 Company defaults (`models/res_company.py`)

`res.company` receives three fields that seed the overtime computation and are consumed by
`hr.employee.lr_overtime_breakdown`:

| Field | Default | Meaning |
|---|---|---|
| `lr_overtime_double_limit` | `12.0` | Weekly overtime hours paid at double (LFT cap). |
| `lr_overtime_triple_limit` | `4.0` | Weekly overtime hours paid at triple (LFT cap). |
| `lr_overtime_tolerance_hours` | `0.0` | Hours subtracted from worked time before counting overtime. |

Together with `data/lr_overtime_thresholds.xml` (`noupdate="1"`, 48 h in 2026 falling 2 h/year to
40 h in 2030), these are the only inputs of the weekly breakdown — no hour constant is hard-coded
in Python. Details in
[employee_master_data_and_scheduling.md](employee_master_data_and_scheduling.md).

---

## 6. Trust boundaries owned by this layer

### 6.1 `_LR_SKIP_CAPACITY` — a server-only sentinel

```python
# models/_security.py
_LR_SKIP_CAPACITY = object()
```

The POS client fully controls the JSON-RPC `context` dict, so a plain boolean flag such as
`lr_skip_capacity_check: True` would be forgeable and could not act as a trust boundary. The
guards in `pos_order.py` / `pos_order_line.py` therefore compare **object identity**:

```python
if self.env.context.get("lr_skip_capacity_check") is _LR_SKIP_CAPACITY:
    return
```

```mermaid
flowchart LR
    CLIENT["Client RPC context<br/>(untrusted dict)"] --> GUARD["Capability guard"]
    SERVER["Python code<br/>(split check, internal writes)"] -- "with_context(...)" --> GUARD
    GUARD --> ID{"context value is<br/>_LR_SKIP_CAPACITY object?"}
    ID -- yes --> SKIP["Guard skipped"]
    ID -- "no (e.g. True/1/'yes')" --> CHECK["Capability evaluated normally"]
    CHECK --> DENY["AccessError or PIN approval path"]
```

Because a bool is not the sentinel instance, a crafted payload can never disable a guard. Only
in-process Python (split-check flows in `la_recaida_pos_ops`, internal writes) can pass it.

### 6.2 `res.users._has_cash_move_permission` — permission bridge

```mermaid
flowchart TD
    A["res.users._has_cash_move_permission()"] --> B{"super() allowed?<br/>(core POS manager / billing groups)"}
    B -- yes --> OK["Allow"]
    B -- no --> C["hr.employee._lr_actor_employee()"]
    C --> D{"Actor resolved?"}
    D -- no --> DENY["False"]
    D -- yes --> E["hr.employee._lr_actor_open_session(actor)"]
    E --> F{"Actor logged in an<br/>open session?"}
    F -- no --> DENY
    F -- yes --> G{"actor._lr_has_capability('lr_can_cash_in_out',<br/>config=session.config_id)"}
    G -- yes --> OK
    G -- no --> H["_lr_approver_from_context('lr_can_cash_in_out', session.config_id)"]
    H --> I{"Active manager, PIN +<br/>reason >= 3 chars?"}
    I -- yes --> OK
    I -- no --> DENY
```

Three properties keep this bridge safe:

- **Actor identity never comes from the context alone.** `_lr_actor_employee()` prefers
  `env.user.employee_id`; a `current_cashier_id` hint is only honoured when the authenticated user
  is a POS manager, or when the hint matches the user's own employee, or when a `sudo` lookup
  proves the employee is logged into an open POS session.
- **Effective capability, not the raw flag.** `_lr_has_capability` requires: record active, an
  effective role other than `none` in the relevant POS config, *and* the boolean flag being true.
- **R15 manager approval.** A manager may authorize the move with their PIN from the cashier's
  screen without opening their own session; the pin comparison uses `consteq`, failures are
  throttled through `ir.config_parameter` (5 failures → 5-minute lock, 10-minute window), and the
  authorization is logged by `_lr_log_approval` (never the PIN itself).

The mirror class `hr.employee.public` is part of the same registration concern: without the
`compute_sudo=True` related capability fields, the POS data load of `hr.employee` fails with
`AccessError` for a `pos_user` and **the POS does not open**.

---

## 7. Deployment and upgrade runbook (bootstrap-relevant excerpt)

The bootstrap layer imposes this sequence for any `la_recaida_employees` upgrade:

```bash
# 1. Backup + verified restore (scripts/backup_odoo.sh)
./scripts/backup_odoo.sh

# 2. Read-only audit BEFORE the upgrade (aborts on open sessions)
docker compose exec -T -e DRY_RUN=1 odoo \
  /entrypoint.sh odoo shell -d odoo_pos --no-http \
  < scripts/backfill_employee_caps.py

# 3. Upgrade with the service stopped
docker compose stop odoo
docker compose run --rm odoo odoo -d odoo_pos \
  -u la_recaida_employees,la_recaida_pos_ops --stop-after-init

# 4. Apply the presets (post_init_hook did NOT run in the upgrade)
CONFIRM_DESTRUCTIVE=1 docker compose exec -T -e CONFIRM_DESTRUCTIVE=1 odoo \
  /entrypoint.sh odoo shell -d odoo_pos --no-http \
  < scripts/backfill_employee_caps.py

# 5. Idempotence check: third run must report "a ajustar: 0"
DRY_RUN=1 docker compose exec -T -e DRY_RUN=1 odoo \
  /entrypoint.sh odoo shell -d odoo_pos --no-http \
  < scripts/backfill_employee_caps.py

# 6. Start and hard-reload every till (new JS in point_of_sale._assets_pos)
docker compose start odoo
```

Related runbooks and infrastructure:

- Deployment container/proxy/DB: [container_deployment_and_bootstrap.md](../../Engineering,_deployment,_recovery,_and_data_lifecycle/container_deployment_and_bootstrap.md)
- Script catalogue: [odoo_operations_and_data_scripts.md](../../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts.md)
- Backup addon: [auto_backup_addon.md](../../Engineering,_deployment,_recovery,_and_data_lifecycle/auto_backup_addon.md)

---

## 8. Failure modes and troubleshooting

| Symptom | Root cause (bootstrap layer) | Fix |
|---|---|---|
| Cash button missing / `try_cash_in_out` denied right after `-u` | `post_init_hook` is install-only; presets never applied | Run `scripts/backfill_employee_caps.py` |
| POS fails to open with an `AccessError` on `hr.employee` | Missing capability mirrors on `hr.employee.public` (`compute_sudo=True`) | Restore the `hr_employee_public.py` related fields; reload assets |
| Upgraded module but the browser behaves like the old build | Stale POS asset bundle | Hard reload / close the POS session |
| Backfill script exits without output | Neither `DRY_RUN=1` nor `CONFIRM_DESTRUCTIVE=1` | Add one of the flags |
| Backfill script aborts listing sessions | Open `pos.session` on a `module_pos_hr` config | Close the session, or accept risk with `ALLOW_OPEN_SESSION=1` |
| Install log shows `backfill de presets fallo` but the install succeeded | A single config raised during the backfill | Read the traceback, then run the script manually |
| A crafted RPC with `lr_skip_capacity_check: true` still gets denied | Guard compares identity against `_LR_SKIP_CAPACITY` | Expected behaviour — no action |
| Employee archived but still has POS capabilities | Archived via a path bypassing `hr.employee.write` | `write(active=False)` hook `_lr_revoke_pos_access` covers every path; re-save the record |
| Two role lists contain the same employee | Direct edit outside the Personal screen | `pos.config` constraint blocks it; fix the lists |

---

## 9. Invariants

1. **Install ≠ upgrade.** `post_init_hook` runs on install only; every upgrade needs the manual
   backfill. Both call the *same* ORM method, so they cannot diverge.
2. **Fail-open on install, fail-closed on the till.** The hook swallows errors and logs; the
   runtime capability guards (`_lr_has_capability`, `_lr_sensitive_check`) deny when in doubt.
3. **The context is untrusted.** Only Python can pass `_LR_SKIP_CAPACITY`; a `current_cashier_id`
   hint is validated against the authenticated user or an open session.
4. **Single authority for "manager".** `res.users.lr_is_pos_manager` from `la_recaida_branding`
   is used by every addon; no local re-definition.
5. **No hard-coded legal hours.** Weekly ordinary hours come from `lr.overtime.threshold` rows per
   year plus the `res.company` limits seeded here.
6. **ORM-only scripts.** The backfill touches no SQL, preserving invariant I20 of the repository.
