# Session Deposit Controls (`pos.session`)

## Overview

This module (`extra-addons/la_recaida_pos_admin/models/pos_session.py`) adds the **bank deposit bookkeeping** for already-closed POS sessions. It is the write-protection layer that guarantees two invariants required by the cash-handling audit rules of La Recaída Bar:

1. **Role authority** — only a POS *encargado* (manager) may set or change the deposit of a session.
2. **Closure immutability** — once a session is `closed`, its deposit data can no longer be edited through ordinary ORM writes; the only sanctioned path is `PosSession.lr_register_deposit()`.

The component also exposes the derived flag `lr_day_complete`, which the console, the reports and the Z-cut printout use to answer the operational question *"was this business day closed **and** banked?"*.

It contains a single overridden model — `pos.session` — and **no models, views or assets of its own**. Everything is consumed by the console API in [pos_admin_backend_models_console_api.md](pos_admin_backend_models_console_api.md) and rendered by [pos_admin_frontend_screens.md](../pos_admin_frontend_screens.md).

| Aspect | Detail |
| --- | --- |
| Addon | `la_recaida_pos_admin` (v20.0.1.7.0, depends on `point_of_sale`, `la_recaida_branding`, `la_recaida_employees`, `auditlog`) |
| Model | `pos.session` (inherited) |
| New fields | `lr_deposit_amount`, `lr_deposit_registered`, `lr_deposit_date`, `lr_deposit_by_id`, `lr_deposit_note`, `lr_day_complete` |
| Public method | `lr_register_deposit(amount, note=False)` |
| Registered in | `models/__init__.py` of the addon |

## Data model

All deposit fields are declared with `copy=False`: duplicating a session must never inherit a previous deposit record.

| Field | Type | Notes |
| --- | --- | --- |
| `lr_deposit_amount` | `fields.Monetary` (`currency_field="currency_id"`) | Amount actually taken to the bank. Rounded with `currency_id.round()` before storage. |
| `lr_deposit_registered` | `fields.Boolean` (default `False`) | Set to `True` by `lr_register_deposit`; drives the close checklist and `lr_day_complete`. |
| `lr_deposit_date` | `fields.Datetime` (`readonly=True`) | Timestamp stamped by the server (`fields.Datetime.now()`), never typed by the user. |
| `lr_deposit_by_id` | `Many2one("res.users")`, `ondelete="set null"` | Manager who registered the deposit; nullable so deleting a user does not delete cash history. |
| `lr_deposit_note` | `fields.Text` | Free-form note (empty text stored as `False`). |
| `lr_day_complete` | `fields.Boolean`, computed **stored** | `state == "closed" and lr_deposit_registered`; depends on `("state", "lr_deposit_registered")`. |

```mermaid
classDiagram
    class PosSession {
        +Monetary lr_deposit_amount
        +Boolean lr_deposit_registered
        +Datetime lr_deposit_date
        +Many2one lr_deposit_by_id
        +Text lr_deposit_note
        +Boolean lr_day_complete
        +write(vals)
        +lr_register_deposit(amount, note)
        -_compute_lr_day_complete()
    }
    class ResUsers {
        +lr_is_pos_manager(user)
    }
    class PosConfig {
        +lr_drawer_deposit_required
        +lr_register_deposit(config_id, session_id, amount, note)
        +_lr_close_checklist(config, session)
        +lr_reports_data(config_id, period)
        +lr_session_z(config_id, session_id)
    }
    PosSession --> ResUsers : lr_deposit_by_id / manager check
    PosConfig ..> PosSession : reads and writes deposit data
```

`lr_day_complete` is stored, so dashboards and `search`/`read` consumers (reports, Z-cut, console snapshot) pay no compute cost, and Odoo automatically recomputes it whenever `state` or `lr_deposit_registered` changes.

## Component architecture

```mermaid
flowchart TD
    Screen["LrAdminScreen<br/>admin_screen.js"]
    ConsoleApi["pos.config console API<br/>lr_register_deposit / _lr_close_checklist / lr_reports_data / lr_session_z"]
    Session["pos.session<br/>deposit controls"]
    Manager["res.users.lr_is_pos_manager<br/>la_recaida_branding"]
    ConfigCfg["pos.config.lr_drawer_deposit_required<br/>la_recaida_employees"]
    Audit["lr.audit.event / auditlog<br/>la_recaida_audit, auditlog"]

    Screen -->|"orm.call pos.config.lr_register_deposit"| ConsoleApi
    ConsoleApi -->|"session.lr_register_deposit(amount, note)"| Session
    Session -->|"permission check"| Manager
    Screen -->|"displays checklist item deposit"| ConsoleApi
    ConsoleApi -->|"deposit required flag"| ConfigCfg
    Session -.->|"closed-session writes audited"| Audit
```

### Why the guards live here and not in the console

The console (`pos.config`) already performs its own manager check (`_lr_admin_require_manager`), but it is **not** a security boundary on its own: any RPC client can `write()` on `pos.session` directly. The `write()` override in this file is the authoritative gate, and it protects the record regardless of which entry point is used (POS console, backend form view, integrations, scripts).

Permission resolution is delegated to the single authority defined in [la_recaida_branding](../../la_recaida_branding_addon.md): `res.users.lr_is_pos_manager()`, which accepts `point_of_sale.group_pos_manager` **or** `base.group_system` (the "break glass" administrator). No driver module redefines that check.

## Write protection flow

```mermaid
flowchart TD
    Start["write(vals) on pos.session"] --> Dep{"any key of vals in<br/>_LR_DEPOSIT_FIELDS?"}
    Dep -->|no| Super["super().write(vals)"]
    Dep -->|yes| IsMgr{"env.user.lr_is_pos_manager()?"}
    IsMgr -->|no| ErrRole["AccessError:<br/>Solo un encargado puede registrar<br/>o modificar el deposito de sesion"]
    IsMgr -->|yes| Closed{"any targeted record<br/>currently state == closed?"}
    Closed -->|no| Super
    Closed -->|yes| Token{"context lr_deposit_internal<br/>is the module sentinel?"}
    Token -->|no| ErrClosed["AccessError:<br/>No se puede modificar el deposito<br/>de una sesion ya cerrada"]
    Token -->|yes| Super
```

Implementation notes:

* The guarded field set is the module constant `_LR_DEPOSIT_FIELDS` (`lr_deposit_amount`, `lr_deposit_registered`, `lr_deposit_date`, `lr_deposit_by_id`, `lr_deposit_note`). Adding a new deposit field **must** extend that tuple, otherwise the guard silently ignores it.
* The bypass token is a private sentinel object created once at import time (`_LR_DEPOSIT_INTERNAL = object()`). It is compared **by identity** (`is not`), so the context key cannot be spoofed over RPC with `True`, `"1"` or any JSON-serializable value.
* The `closed` test is evaluated on the records *before* `super().write(vals)`, i.e. against the current stored state. A write that simultaneously closes a session and mutates deposit fields is therefore judged by the pre-write state — this is acceptable because `lr_register_deposit` (the only supported path) refuses to run on a non-closed session, and any other caller still has to pass the manager check.
* Non-deposit fields (including `state`) are never blocked by this override, so standard Odoo closing/reopening flows are unaffected.

## Deposit registration flow

`lr_register_deposit(amount, note=False)` is the single sanctioned writer of deposit data. It is called either by server-side code or by `pos.config.lr_register_deposit` from the console.

```mermaid
sequenceDiagram
    participant UI as LrAdminScreen (Reportes tab)
    participant CFG as pos.config (console API)
    participant SES as pos.session
    participant USR as res.users

    UI->>CFG: orm.call lr_register_deposit(config_id, session_id, amount)
    CFG->>USR: _lr_admin_require_manager()
    CFG->>CFG: _lr_admin_config(config_id) + session.config_id == config
    CFG->>SES: session.lr_register_deposit(amount, note)
    SES->>USR: lr_is_pos_manager()
    SES->>SES: state must be closed, amount >= 0
    SES->>SES: write({...}, lr_deposit_internal=sentinel)
    SES-->>CFG: True
    CFG-->>UI: {id, deposit_amount, deposit_registered, deposit_date, day_complete}
    UI->>UI: reload reports and snapshot
```

Validation ladder inside `lr_register_deposit`:

| Check | Failure |
| --- | --- |
| `self.ensure_one()` | singleton expected (guards against bulk registration) |
| `env.user.lr_is_pos_manager()` | `AccessError` — "Solo un encargado puede registrar el deposito." |
| `self.state != "closed"` | `UserError` — the deposit is registered *after* closing |
| `amount is None or float(amount) < 0` | `UserError` — negative deposits rejected |
| — | `currency_id.round(float(amount))`, `fields.Datetime.now()`, `env.user.id`, `note or False` |

The record write is performed with `with_context(lr_deposit_internal=_LR_DEPOSIT_INTERNAL)`, which is exactly the token the `write()` guard looks for. This is the *only* place in the codebase that sets that context key, so the immutability rule and the sanctioned mutation path stay in lock-step.

Because the guard is not a "write once" guard, calling `lr_register_deposit` again on the same closed session **overwrites** amount, date, user and note. Re-registration is intentionally possible (a wrong amount can be corrected or an additional/partial bank transfer recorded), and every such mutation is a `write` on `pos.session`, which is covered by the `auditlog` rule bootstrapped in [pos_admin_backend_models_audit_rule_bootstrap.md](pos_admin_backend_models_audit_rule_bootstrap.md). For durable forensic events around cash differences see [la_recaida_audit_addon](../../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon.md).

## Consumers inside the console

The deposit fields are read by four `pos.config` methods, all defined in [pos_admin_backend_models_console_api.md](pos_admin_backend_models_console_api.md):

| Consumer | Use of the deposit data |
| --- | --- |
| `_lr_close_checklist(config, session)` | Emits a `deposit` checklist row. Severity is `warning` when `config.lr_drawer_deposit_required` is on and `lr_deposit_registered` is still `False`, otherwise `info`; for open sessions it reports "Se registra al cerrar la sesion". |
| `lr_register_deposit(config_id, session_id, amount, note)` | Thin orchestrator: manager check, POS ownership check, coerce `int`/`float`, delegate to `session.lr_register_deposit`, return the payload the POS screen needs. |
| `lr_reports_data(config_id, period)` | Adds `deposit_amount`, `deposit_registered`, `deposit_date`, `day_complete` to every row of the last 10 sessions. |
| `lr_session_z(config_id, session_id)` | Same deposit block in the Z-cut payload printed by `printZ()` in `admin_screen.js` ("Depósito" line, showing "Sin registrar" when not banked). |

The related configuration switch `lr_drawer_deposit_required` is declared by the `la_recaida_employees` addon on `pos.config` — see [la_recaida_employees_addon](../../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon.md). Deposit data itself never touches the cash drawer model (`lr.pos.cash.drawer`) or the accounting statements: the only accounting entry produced at closing is the core Odoo one; this component purely records the *banking* outcome of the closed session.

### Frontend hook (for orientation)

`LrAdminScreen` (see [pos_admin_frontend_screens.md](../pos_admin_frontend_screens.md)) stores per-session typed values in `state.depositDrafts` keyed by session id, and on `registerDeposit(session)` calls `pos.config.lr_register_deposit` with the parsed amount, then reloads the reports and the snapshot. Errors raised by the backend (`AccessError` / `UserError`) bubble up into `state.reportsError` and are surfaced by the generic `errorMessage` helper.

## Relationship to the rest of the session lifecycle

```mermaid
stateDiagram-v2
    [*] --> opened
    opened --> closed: core close_session_from_ui()
    closed --> closed: lr_register_deposit(amount)
    closed --> closed: write(deposit fields) blocked unless sentinel
    closed --> opened: core reopening (state is not a deposit field)
```

* **Before close** — `lr_register_deposit` refuses (`UserError`). The checklist reports the deposit as pending-by-design.
* **At close** — nothing in this module runs; `lr_day_complete` flips to `False` (state changed to `closed`, deposit not yet registered) and the checklist starts flagging the item as `warning` when the POS config demands a deposit.
* **After close** — only a manager can register (or correct) the deposit, and only through `lr_register_deposit`. Once registered, `lr_deposit_registered` becomes `True`, `lr_day_complete` flips to `True`, and the checklist item clears.
* **Reopening** — `state` is not part of `_LR_DEPOSIT_FIELDS`, so a reopening write is not intercepted; the deposit fields keep their values and `lr_day_complete` recomputes back to `False` if the session leaves the `closed` state.

Two sibling overrides on `pos.session` complete the picture of cash controls around closing, but are documented elsewhere: the blind cash count and cash-move capability checks from [la_recaida_employees_addon](../../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon.md), and the `drawer_difference` audit event raised at closing in [la_recaida_audit_addon](../../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon.md).

## Extension checklist

When extending this module's behaviour:

1. **New deposit-related field** → add it to `_LR_DEPOSIT_FIELDS`; otherwise it escapes the manager/immutability guard.
2. **New mutation path** → do not set the `lr_deposit_internal` context key yourself; add a model method that validates and delegates, mirroring `lr_register_deposit`.
3. **New consumer** → read `lr_day_complete` rather than re-deriving `state == "closed" and lr_deposit_registered`, so the day-completion semantics stay in one place.
4. **RPC exposure** → keep validation on the server side and return plain serializable payloads (monetary amounts rounded with `currency_id`, datetimes converted with `fields.Datetime.to_string`), as `pos.config.lr_register_deposit` already does.

## References

* Parent module: [pos_admin_backend_models.md](../pos_admin_backend_models.md)
* Console API that drives this model: [pos_admin_backend_models_console_api.md](pos_admin_backend_models_console_api.md)
* Audit-rule bootstrap covering `pos.session` writes: [pos_admin_backend_models_audit_rule_bootstrap.md](pos_admin_backend_models_audit_rule_bootstrap.md)
* Frontend screens: [pos_admin_frontend_screens.md](../pos_admin_frontend_screens.md)
* Manager authority (`lr_is_pos_manager`): [la_recaida_branding_addon.md](../../la_recaida_branding_addon.md)
* `lr_drawer_deposit_required` and blind-close controls: [la_recaida_employees_addon.md](../../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon.md)
* Session reconciliation and `drawer_difference` events: [la_recaida_audit_addon.md](../../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon.md)
