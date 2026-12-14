# POS Session Recovery and Post-Upgrade Backfill Scripts

This module groups the four **`odoo shell` scripts** used to (a) get the point of sale out of a stuck state — an open `pos.session` with draft orders that cannot be closed from the UI — and (b) repair server-side state after an upgrade or a database restore: capability presets on employees and the `xmlid` linkage of the POS audit rules.

All four scripts share the same execution model and the same safety doctrine:

| Script | Purpose | Mutates data |
|---|---|---|
| [`scripts/cleanup_pos_session.py`](../../../../scripts/cleanup_pos_session.py) | Cancel draft orders of one session and close it with a balanced count | Yes (needs `CONFIRM_DESTRUCTIVE=1`) |
| [`scripts/close_pos_session.py`](../../../../scripts/close_pos_session.py) | Interactive, read-only-by-default variant: prints the state, then cancels + closes | Only with `CONFIRM_DESTRUCTIVE=1` |
| [`scripts/backfill_employee_caps.py`](../../../../scripts/backfill_employee_caps.py) | Apply the role capability preset to employees already assigned to a POS role | Only with `CONFIRM_DESTRUCTIVE=1` |
| [`scripts/fix_auditlog_rules.py`](../../../../scripts/fix_auditlog_rules.py) | Link POS `auditlog.rule` records to their `ir.model.data` xmlid without duplicating | Yes (needs `CONFIRM_DESTRUCTIVE=1`) |

> These scripts are **operational tooling**, not addon code: they live outside `extra-addons/`, are never imported by Odoo, and are pushed into a running container through `odoo shell ... < script.py`. They contain no business logic of their own — every effect is delegated to an ORM model method.
>
> See the parent page [ODDO operations and data scripts](../odoo_operations_and_data_scripts.md) for the full catalogue of operational scripts, and [container deployment and bootstrap](../container_deployment_and_bootstrap.md) for how to enter the container (`docker compose exec ... odoo shell`).

---

## 1. Why these scripts exist

```mermaid
flowchart TD
    A["Upgrade module: odoo -u la_recaida_employees"] --> B["post_init_hook NOT executed"]
    B --> C["Employees keep capability flags at default"]
    C --> D["scripts/backfill_employee_caps.py"]

    E["DB restore or hand-made rule"] --> F["auditlog.rule exists without xmlid"]
    F --> G["-u la_recaida_pos_admin fails on auditlog_rule_model_uniq"]
    G --> H["scripts/fix_auditlog_rules.py"]

    I["Session stuck opened with draft orders"] --> J["UI close blocked / cash mismatch"]
    J --> K["scripts/close_pos_session.py or cleanup_pos_session.py"]
```

Three concrete failure modes drive the module:

1. **Hooks do not run on upgrade.** Odoo 20 executes `post_init_hook` only when a module is *installed* (`update_operation == 'install'`). After a plain `-u la_recaida_employees`, assignment-time presets are not reapplied, so every employee already assigned to a role keeps whatever the field defaults are. `backfill_employee_caps.py` is the documented, idempotent remedy. The hook itself lives in [employee addon bootstrap](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon/addon_bootstrap_and_registration.md) and logs a pointer to this script when it cannot finish.
2. **Unique constraint on `auditlog.rule`.** The POS audit rules are declared as data records with a fixed xmlid. On a restored database where the rule exists *without* the xmlid, a normal `<record>` re-creation violates `auditlog_rule_model_uniq` and the upgrade aborts. `fix_auditlog_rules.py` links the orphan rule instead of creating a second one.
3. **A session that cannot be closed.** An interrupted service, an offline sync that left draft orders, or an employee left clocked in makes `close_session_from_ui` either refuse or produce a nonsense cash difference. The two session scripts cancel only `draft` orders (hard rule 4: paid orders are never touched) and close with a count derived from the real payments (hard rule 5: a real difference is recorded as-is, never "balanced away").

---

## 2. Architecture and component relationships

The scripts are thin shells. The real behaviour is in the models they call:

```mermaid
flowchart LR
    subgraph shell["odoo shell process (--no-http)"]
        S1["cleanup_pos_session.py"]
        S2["close_pos_session.py"]
        S3["backfill_employee_caps.py"]
        S4["fix_auditlog_rules.py"]
    end

    subgraph orm["ORM in-process"]
        PS["pos.session
get_session_orders
close_session_from_ui"]
        PO["pos.order
guards: cancel / pay / take orders"]
        PC["pos.config
module_pos_hr
_get_cash_payment_method"]
        HE["hr.employee
_lr_backfill_role_presets
_lr_role_map"]
        AR["auditlog.rule
lr_ensure_pos_audit_rules"]
        IMD["ir.model.data
xmlid linkage"]
        CR["cursor env.cr.commit()"]
    end

    S1 --> PS
    S1 --> PO
    S2 --> PS
    S2 --> PC
    S3 --> HE
    S3 --> PC
    S4 --> AR
    AR --> IMD
    S1 --> CR
    S2 --> CR
    S3 --> CR
    S4 --> CR
```

### Dependency map

| Depends on | Where it is used | Documented in |
|---|---|---|
| `hr.employee._lr_backfill_role_presets`, `_lr_role_preset`, `_lr_role_map` | `backfill_employee_caps.py` | [employee master data and scheduling](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon/employee_master_data_and_scheduling.md) |
| `pos.order` write/create guards (`lr_can_delete_order`, `lr_can_pay`, `lr_can_take_orders`), `lr_skip_capacity_check` context | `close_pos_session.py`, `cleanup_pos_session.py` | [POS employee operations](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon/pos_employee_operations.md) |
| `pos.session.close_session_from_ui` override (blocks close while employees are clocked in) | both session scripts | [POS employee operations](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon/pos_employee_operations.md) |
| `auditlog.rule.lr_ensure_pos_audit_rules`, `AUDIT_RULES` tuple | `fix_auditlog_rules.py` | [POS admin backend models](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_backend_models.md) |
| `auditlog` addon (rule model, unique constraint, change log) | all session/cancel operations are audited | [auditlog addon](../../Audit_capture,_reporting,_and_compliance/auditlog_addon.md) |
| `lr.pos.operation` (approval trace table) | written indirectly when a manager PIN authorises a cancel | [POS ops addon](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon.md) |
| `docker-compose.yml` services `odoo` / `db` | how the scripts are invoked | [container deployment and bootstrap](../container_deployment_and_bootstrap.md) |
| `scripts/backup_odoo.sh` | take a backup before running any destructive script | [container deployment and bootstrap](../container_deployment_and_bootstrap.md) |

---

## 3. Common execution model and conventions

```mermaid
sequenceDiagram
    participant Op as Operator
    participant DC as docker compose exec
    participant Sh as odoo shell
    participant Env as env (ORM)
    participant DB as PostgreSQL

    Op->>DC: CONFIRM_DESTRUCTIVE=1 odoo shell -d odoo_pos --no-http < script.py
    DC->>Sh: stdin script, env vars
    Sh->>Env: env = globals()["env"]
    Env->>Env: guard checks (env vars, open sessions, record state)
    alt guard fails
        Sh-->>Op: SystemExit with explanation, no write
    else guard passes
        Env->>DB: ORM writes
        Env->>DB: env.cr.commit()
        Sh-->>Op: printed summary
    end
```

Shared conventions across the four scripts:

- **`env` comes from the shell globals.** Every script does `env = cast(Any, globals().get("env"))`; there is no bootstrap, no `odoo.tools.config.parse_config`, no import of `odoo` at all. They must be *fed to an already running shell* (`odoo shell -d <db> --no-http < script.py`), never executed with plain `python`.
- **ORM only (invariant I20).** No raw SQL (`env.cr.execute`) anywhere: all reads/writes go through models so that ACLs, constraints and `auditlog` are honoured.
- **Explicit confirmation gate.** A destructive action requires `CONFIRM_DESTRUCTIVE=1`. `backfill_employee_caps.py` additionally accepts `DRY_RUN=1` as an audit mode; without either variable it exits.
- **Idempotency.** Re-running any of the scripts produces no duplicate records and no renumbering: the cancel passes are filtered by `state == "draft"`, the backfill compares current values before writing, and the audit-rule fixer searches by model + xmlid before creating.
- **Single explicit commit.** Mutations are followed by a single `env.cr.commit()` at the end of the happy path, so a mid-way exception leaves the transaction rolled back rather than half-applied (the exception is that `cleanup_pos_session.py` commits the order-cancellation batch *before* closing the session, on purpose, so a failed close does not undo the cancellations or vice-versa).
- **Print-heavy, exit-code driven.** Output is Spanish/English plain text (`OK` / `AJUSTAR`, `Sesión ... estado=...`); fatal conditions raise `SystemExit` with an actionable message so a CI/deploy wrapper can branch on the exit status.
- **No secrets, no PINs.** No script reads or logs a PIN; the approval mechanism that can appear as a side effect (manager PIN in context) is resolved server-side by `hr.employee._lr_approver_from_context`.

### Environment variables

| Variable | Script | Meaning |
|---|---|---|
| `CONFIRM_DESTRUCTIVE=1` | all four | Required to perform any write |
| `DRY_RUN=1` | `backfill_employee_caps.py` | Report only; takes precedence over `CONFIRM_DESTRUCTIVE` |
| `ALLOW_OPEN_SESSION=1` | `backfill_employee_caps.py` | Allow the backfill while a POS session of an affected config is `opened` |
| `POS_SESSION_ID` | `cleanup_pos_session.py` | Target session id (**required**) |
| `SESSION_ID` | `close_pos_session.py` | Target session id (default: first `opened` session found) |
| `CASH_COUNTED` | `close_pos_session.py` | Cash actually counted; empty means "expected cash", i.e. zero difference |

---

## 4. Session recovery scripts

### 4.1 `close_pos_session.py` — operator-facing, inspect-then-execute

```mermaid
flowchart TD
    A["Start"] --> B["Resolve session:
SESSION_ID or first state=opened"]
    B --> C{"Session found?"}
    C -- no --> X1["SystemExit: no open session"]
    C -- yes --> D["Collect draft orders, paid orders,
cash payment method, expected cash"]
    D --> E["Print session name, state,
draft ids, paid count, expected vs counted"]
    E --> F{"CONFIRM_DESTRUCTIVE == 1?"}
    F -- no --> X2["SystemExit 0: read-only report"]
    F -- yes --> G["For each draft order:
write state=cancel + internal_note"]
    G --> H["close_session_from_ui with cash count"]
    H --> I["env.cr.commit()"]
    I --> J["Print final state"]
```

Behaviour details:

- **Target resolution.** `SESSION_ID` if given, otherwise the first session with `state == "opened"`. A missing session aborts before any write.
- **Draft-only cancels.** `drafts = session.order_ids.filtered(state == "draft")`; `paid`/`done` orders are counted and reported but never touched (hard rule 4). The cancel is a direct `write({"state": "cancel", "internal_note": ...})` rather than a core action, so the note records who/why and the `auditlog` rule on `pos.order` captures the transition.
- **Cash count.** Expected cash is the sum of `payment_ids` whose method equals `session.config_id._get_cash_payment_method()`. `CASH_COUNTED` overrides it; the printed `diferencia=±x.xx` is shown *before* the confirmation gate so the operator sees the real discrepancy. The counted value is passed to `close_session_from_ui({str(cash_pm.id): counted})` — difference zero by default, and a real shortage/overage is never silently corrected (hard rule 5).
- **Capacity guards bypass attempt.** The script builds `ctx = dict(env.context, lr_skip_capacity_check=True)` and applies it to both the cancel writes and the close call. Note for maintainers: the guards in `la_recaida_employees` compare with `is _LR_SKIP_CAPACITY`, where `_LR_SKIP_CAPACITY` is a private sentinel object (`extra-addons/la_recaida_employees/models/_security.py`). A plain `True` in the context therefore **does not** short-circuit them. In practice the shell runs as an administrator/POS manager, so `_lr_has_capability` and `_lr_approver_from_context` are satisfied or the guard degrades gracefully; but a non-manager shell user will be stopped by `AccessError` on cancelling. Treat the context key as an annotation, not as a working bypass.

### 4.2 `cleanup_pos_session.py` — non-interactive, for automation

Tighter and fully unattended: it requires both `POS_SESSION_ID` and `CONFIRM_DESTRUCTIVE=1`, and it is designed to be chained after a failed deployment.

```mermaid
flowchart TD
    A["Start"] --> B{"POS_SESSION_ID set?"}
    B -- no --> X1["SystemExit: id required"]
    B -- yes --> C{"CONFIRM_DESTRUCTIVE == 1?"}
    C -- no --> X2["SystemExit"]
    C -- yes --> D["browse(session_id).exists()"]
    D --> E["Cancel draft orders via
action_pos_order_cancel(), then commit"]
    E --> F{"Session already closed?"}
    F -- yes --> X3["SystemExit 0: nothing to do"]
    F -- no --> G["Verify no drafts remain"]
    G --> H["Build closing dict:
per payment method, sum of its payments"]
    H --> I["close_session_from_ui(closing)"]
    I --> J{"result['status'] truthy?"}
    J -- no --> X4["SystemExit with core result"]
    J -- yes --> K["commit and print final state"]
```

Differences from §4.1 that matter operationally:

- The closing dictionary is built **per payment method** (`session.payment_method_ids`), covering cash *and* bank/journal methods, and each amount is the sum of the real payments of that method — so the session closes without an artificial difference on any method, not only cash.
- Draft cancellation uses the core `action_pos_order_cancel()` with `active_ids` in the context; the script then re-checks the session to prove no draft remains before closing, and refuses to close otherwise. Under the hood `pos.order.write` still passes through the employee guards (see the caveat in §4.1, and §7).
- The session is re-read from the database after the commit (`env["pos.session"].browse(session_id)`) so the final printed state is fresh, not the stale in-memory record.
- The close result is inspected: `not result.get("status")` aborts with the core payload.

### 4.3 What the close path exercises in the addons

Both scripts end up in `pos.session.close_session_from_ui`, which is overridden by `la_recaida_employees`:

```mermaid
sequenceDiagram
    participant Script as script
    participant Sess as pos.session
    participant Cfg as pos.config
    participant HR as hr.attendance

    Script->>Sess: close_session_from_ui({method: amount})
    Sess->>Cfg: read lr_drawer_block_clocked_in
    alt flag enabled
        Sess->>HR: attendances with check_out = False for logged_employee_ids
        HR-->>Sess: rows
        Sess-->>Script: UserError "empleados sin registrar salida"
    else flag disabled
        Sess-->>Script: core close result dict
    end
```

So a close from the shell can still be refused for a **business** reason (employees still clocked in) when `lr.drawer.block.clocked.in` is on. That is intentional and must be resolved by clocking the employees out, not by flipping the flag at service time. Related cash-drawer and deposit configuration (`lr_drawer_deposit_required`, `lr_require_open_drawer`, `lr_deposit_registered`) is owned by the [POS admin addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_backend_models.md); the closing dialog that the scripts replace server-side is the one implemented in the same addon (blind-cash close without `lr_blind_cash_close` strips the expected amounts in `get_closing_control_data`, which is why a shell close must pass an explicit count instead of relying on the UI default).

---

## 5. `backfill_employee_caps.py` — capability preset backfill

```mermaid
flowchart TD
    A["Start"] --> B{"DRY_RUN or CONFIRM_DESTRUCTIVE?"}
    B -- neither --> X1["SystemExit: read-only requires DRY_RUN=1"]
    B -- yes --> C["pos.config with module_pos_hr = True"]
    C --> D["pos.session state=opened for those configs"]
    D --> E{"Open sessions and
not ALLOW_OPEN_SESSION?"}
    E -- yes --> X2["SystemExit listing session names"]
    E -- no --> F["hr.employee._lr_backfill_role_presets
(dry_run = DRY_RUN or not CONFIRMED)"]
    F --> G["Print OK/AJUSTAR per config+employee+role"]
    G --> H{"CONFIRMED and not DRY_RUN?"}
    H -- yes --> I["env.cr.commit() and print applied"]
    H -- no --> J["Print DRY_RUN: nothing written"]
```

- **Scope.** Only employees with an *effective* role other than `none` in at least one config with `module_pos_hr` enabled. The effective role comes from `_lr_role_map`, whose precedence matches core `pos_hr`: manager by user group → supervised → cashier → restrictive → manager by list.
- **What is compared.** For each employee the script diffs the preset returned by `_lr_role_preset(role)` against the stored capability flags (`lr_can_pay`, `lr_can_discount`, `lr_discount_limit_pct`, `lr_can_change_price`, `lr_can_refund`, `lr_can_cash_in_out`, `lr_can_close_session`, `lr_blind_cash_close`, `lr_can_delete_*`, `lr_can_take_orders`) and writes only the differing keys. Role `none` is skipped here (it is *applied* elsewhere at assignment time, clearing residual capabilities).
- **Operational gate.** Applying presets while a session is open does not corrupt data, but the script refuses to touch a live POS in service unless `ALLOW_OPEN_SESSION=1`; the same reasoning applies to the deployment hook. Close the sessions or accept the risk explicitly.
- **Dry-run semantics.** `DRY_RUN=1` wins even if `CONFIRM_DESTRUCTIVE=1` is also set: the backfill runs in dry mode and the final message is `DRY_RUN: no se escribio nada` (nothing is committed).
- **Output contract.** One line per employee/config pair: `AJUSTAR config=<id> empleado=<id> rol=<role> campos=<field,field>` or `OK ... campos=-`, then a total (`Total empleados con rol: N; a ajustar: M`).

The semantic meaning of each preset (which flags a `cashier`, `restrictive`, `supervised` or `manager` gets) is documented in [employee master data and scheduling](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon/employee_master_data_and_scheduling.md); this page does not duplicate the matrix.

---

## 6. `fix_auditlog_rules.py` — audit rule xmlid repair

```mermaid
flowchart TD
    A["Start"] --> B{"CONFIRM_DESTRUCTIVE == 1?"}
    B -- no --> X1["SystemExit"]
    B -- yes --> C["auditlog.rule.lr_ensure_pos_audit_rules()"]
    C --> D["For each entry of AUDIT_RULES"]
    D --> E{"Rule for model exists?"}
    E -- no --> F["Create rule from ir.model
(state confirmed, log create/write/unlink)"]
    E -- yes --> G["Reuse existing rule"]
    F --> H["ir.model.data search module=la_recaida_pos_admin,name=xmlid"]
    G --> H
    H --> I{"xmlid row exists?"}
    I -- no --> J["Create ir.model.data with noupdate=True"]
    I -- yes --> K["Repair res_id/model/noupdate if stale"]
    J --> L["linked++"]
    K --> L
    L --> M["Return (linked, created), log, commit"]
```

- The catalogue of audited models (`AUDIT_RULES`) is owned by `la_recaida_pos_admin`: `pos.config`, `pos.order`, `pos.session`, `hr.employee`, `kds.printer`, `lr.pos.operation`, `lr.table.reservation`, `lr.pos.cash.drawer`.
- The method is deliberately **non-blocking**: an unknown model is logged as a warning and skipped, never raising, so it is safe to invoke from a data `<function>` during `-u` as well as manually from the shell.
- The script prints `Reglas auditlog POS: enlazadas=<n> creadas=<n>` and commits. Running it twice links the same rows and creates nothing.
- Why it is safe on a repaired database: the lookup is by `model_id.model`, matching the `auditlog_rule_model_uniq` constraint semantics, so it can never attempt to insert a second rule for a model that already has one.

---

## 7. Known caveats and gotchas

| Caveat | Detail | Mitigation |
|---|---|---|
| `lr_skip_capacity_check=True` does not bypass the employee guards | The guards test `is _LR_SKIP_CAPACITY` against a private module-level sentinel; a boolean coming from a context dict never matches. | Run the shell as a POS manager/administrator, or expect `AccessError` from `_lr_check_cancel_actor` when the actor lacks `lr_can_delete_order`. |
| API surface assumptions | `cleanup_pos_session.py` calls `session.get_session_orders()` and `action_pos_order_cancel()`; `close_pos_session.py` uses `session.order_ids` and a direct `write({"state": "cancel"})`. Verify the helper exists in the running Odoo 20 checkout before relying on the automated variant; the direct-write variant is the fallback. | Prefer `close_pos_session.py` first (it prints state before doing anything). |
| Blind cash close | When the actor lacks `lr_blind_cash_close`, `get_closing_control_data` strips expected cash, so any scripted count must be supplied explicitly. | Pass `CASH_COUNTED` from a physical count; leaving it empty makes the count equal the expected amount (zero difference) and hides a real discrepancy. |
| Clocked-in employees | `close_session_from_ui` raises `UserError` if `lr_drawer_block_clocked_in` is on and an employee of the session has an open `hr.attendance`. | Close the attendance first; this is a business rule, not a bug. |
| Deposit checklist | A session closed from the shell has `lr_deposit_registered = False`, so it shows as an incomplete day until a manager registers the deposit (`lr_register_deposit`). | Register the deposit after the close, from the admin UI. |
| Audit trail | `pos.order` and `pos.session` are under `auditlog` rules; every cancel and close executed by these scripts is attributable in the change log. | Read the audit log to reconcile what an operator did; the scripts add an `internal_note` for context. |
| Backups | All four scripts mutate production data | Take a backup first (`scripts/backup_odoo.sh`, auto backup addon — see [auto_backup addon](../auto_backup_addon.md)). |

---

## 8. Recommended runbooks

### 8.1 After upgrading `la_recaida_employees` (`-u`)

```mermaid
flowchart LR
    A["Backup"] --> B["odoo -u la_recaida_employees"] --> C["Close POS sessions
(service window)"]
    C --> D["DRY_RUN=1 backfill_employee_caps.py"]
    D --> E{"AJUSTAR rows expected?"}
    E -- yes --> F["CONFIRM_DESTRUCTIVE=1 backfill"]
    E -- no --> G["No action"]
    F --> H["fix_auditlog_rules.py if -u pos_admin failed"]
```

1. `scripts/backup_odoo.sh` (see [container deployment](../container_deployment_and_bootstrap.md)).
2. Run the upgrade inside the service window; confirm no `opened` session for the affected configs.
3. `DRY_RUN=1 odoo shell -d odoo_pos --no-http < scripts/backfill_employee_caps.py` and review the `AJUSTAR` lines.
4. Re-run with `CONFIRM_DESTRUCTIVE=1`; the script commits and reports `Backfill aplicado y confirmado.`
5. If `-u la_recaida_pos_admin` reported a rule/xmlid conflict, run `CONFIRM_DESTRUCTIVE=1 odoo shell ... < scripts/fix_auditlog_rules.py`.

### 8.2 Recovering a stuck session

1. `odoo shell ... < scripts/close_pos_session.py` **without** `CONFIRM_DESTRUCTIVE` — read the printed session state, draft ids and expected cash; nothing is written.
2. If a real cash count exists, use it in `CASH_COUNTED`; otherwise accept the zero-difference close and record the reality in the note.
3. Re-run with `CONFIRM_DESTRUCTIVE=1`.
4. For unattended/CI recovery of a known session id, use `POS_SESSION_ID=<id> CONFIRM_DESTRUCTIVE=1 ... < scripts/cleanup_pos_session.py`, which also covers non-cash payment methods and inspects the returned status.
5. Verify `pos.session.browse(id).state == "closed"` and register the bank deposit if required.

---

## 9. Related pages

- Parent: [ODDO operations and data scripts](../odoo_operations_and_data_scripts.md)
- Siblings: [catalog data maintenance](odoo_operations_and_data_scripts_catalog_data_maintenance.md), [la recaida bootstrap](odoo_operations_and_data_scripts_la_recaida_bootstrap.md), [host diagnostics](odoo_operations_and_data_scripts_host_diagnostics.md)
- Infrastructure: [container deployment and bootstrap](../container_deployment_and_bootstrap.md), [auto backup addon](../auto_backup_addon.md), [repository tooling and config](../repository_tooling_and_config.md)
- Models exercised: [POS employee operations](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon/pos_employee_operations.md), [employee master data and scheduling](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon/employee_master_data_and_scheduling.md), [POS admin backend models](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon/pos_admin_backend_models.md), [auditlog addon](../../Audit_capture,_reporting,_and_compliance/auditlog_addon.md), [POS ops addon](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon.md), [branding addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md)
