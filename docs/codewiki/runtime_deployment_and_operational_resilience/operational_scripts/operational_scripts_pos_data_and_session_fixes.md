# POS Data and Session Fixes (operational_scripts_pos_data_and_session_fixes)

## Introduction

This module groups the **one-shot repair and cleanup scripts that operate on POS
*data***: closing or unwedging a `pos.session`, cancelling leftover draft
orders, repairing `auditlog.rule` records that lost their XML ids, and fixing
the `pos.config.tip_product_id` pointer so the "Tips" product is a real
`product.product` variant instead of a template id.

All scripts run **inside the Odoo container through `odoo shell`** (see
`docker-compose.yml`, service `odoo`), consume the ORM objects injected by the
shell (`env`), and are **gated by explicit environment variables**
(`CONFIRM_DESTRUCTIVE=1`, `DRY_RUN=1`, …) so that an accidental copy/paste can
never mutate production data. Nothing here is imported by the addons at
runtime; the only reusable piece is a pure-Python helper library
(`scripts/tip_product_utils.py`) that has its own Odoo-free unit tests.

Sibling script families live in:

* [recaida bootstrap and backfill](operational_scripts_recaida_bootstrap_and_backfill.md) — company/module bootstrap, inventory pilot, product costs, DSN helper.
* [virtual printers](operational_scripts_virtual_printers.md) — TCP/HTTP receipt emulators and their configure script.
* [ePOS USB bridge](operational_scripts_epos_usb_bridge.md) — USB/HTTP bridge for ePOS printers.
* Parent index: [operational scripts](../operational_scripts.md).

---

## Component inventory

| File | Kind | Entry contract | Mutates data |
| --- | --- | --- | --- |
| `scripts/cleanup_pos_session.py` | ORM script | `POS_SESSION_ID` + `CONFIRM_DESTRUCTIVE=1` | Yes (cancels drafts, closes session) |
| `scripts/close_pos_session.py` | ORM script | `SESSION_ID` / `CASH_COUNTED` + `CONFIRM_DESTRUCTIVE=1` | Yes (cancels drafts, closes session with a cash count) |
| `scripts/fix_auditlog_rules.py` | ORM script | `CONFIRM_DESTRUCTIVE=1` | Yes (creates/links `auditlog.rule` + XML ids) |
| `scripts/fix_tip_product.py` | ORM script | `DRY_RUN=1` **or** `CONFIRM_DESTRUCTIVE=1` | Yes (creates Tips template, clears taxes, rewrites `tip_product_id`) |
| `scripts/tip_product_utils.py` | Pure library | imported by the script and by tests | No |
| `scripts/test_tip_product_utils.py` | Unit tests | `python3 -m unittest` (no Odoo) | No |

Naming convention of the component ids in the module tree: each ORM script is
keyed by `__file__` because it is a *top-level script* (module scope), while the
helper library and its tests expose real functions/classes
(`jsonb_names_match`, `pick_template`, `JsonbNamesMatch`, `PickTemplate`).

---

## Architecture and dependencies

```mermaid
flowchart TB
    subgraph runner["Execution surface"]
        SHELL["odoo shell -d odoo_pos --no-http"]
        COMPOSE["docker compose exec odoo (service odoo)"]
        PY["python3 -m unittest (no Odoo)"]
    end

    subgraph scripts["Pos data & session fix scripts"]
        CLEAN["cleanup_pos_session.py"]
        CLOSE["close_pos_session.py"]
        RULES["fix_auditlog_rules.py"]
        TIP["fix_tip_product.py"]
        UTILS["tip_product_utils.py"]
        TESTS["test_tip_product_utils.py"]
    end

    subgraph orm["Odoo 20 ORM models"]
        SESSION["pos.session"]
        ORDER["pos.order"]
        CONFIG["pos.config"]
        TEMPLATE["product.template / product.product"]
        RULE["auditlog.rule + ir.model.data"]
    end

    COMPOSE --> SHELL
    SHELL --> CLEAN
    SHELL --> CLOSE
    SHELL --> RULES
    SHELL --> TIP
    TIP --> UTILS
    TESTS --> UTILS
    PY --> TESTS

    CLEAN --> SESSION
    CLEAN --> ORDER
    CLOSE --> SESSION
    CLOSE --> ORDER
    CLOSE --> CONFIG
    RULES --> RULE
    TIP --> TEMPLATE
    TIP --> CONFIG
    TIP --> SESSION
```

### Cross-module contracts

The scripts are thin adapters over behaviour owned by other modules; the table
below is the map of who owns the actual rule.

| Script expectation | Owner | Where |
| --- | --- | --- |
| `auditlog.rule.lr_ensure_pos_audit_rules()` exists and is idempotent | `la_recaida_pos_admin` | [audit rule configuration](../../pos_administration_and_configuration/la_recaida_pos_admin_addon/audit_rule_configuration.md) |
| The Tips template is resolved by `default_code = 'TIPS'` | `la_recaida_pos_standard` | [POS standard addon](../../pos_administration_and_configuration/la_recaida_pos_standard_addon.md) (`PosConfig._lr_resolve_tip_product`) |
| `pos.order.write({'state': 'cancel'})` passes capability guards (`lr_can_delete_order`, approval PIN) | `la_recaida_employees` | [POS employee operations](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon/pos_employee_operations.md) |
| `pos.session.close_session_from_ui()` may refuse when employees are still clocked in | `la_recaida_employees` | [POS employee operations](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon/pos_employee_operations.md) |
| Closed sessions need a bank deposit before the day is "complete" (`lr_deposit_*`, `lr_day_complete`) | `la_recaida_pos_admin` | [POS admin core models](../../pos_administration_and_configuration/la_recaida_pos_admin_addon/pos_admin_core_models.md) |
| `pos.order` writes are recorded by auditlog | `auditlog` addon | [auditlog addon](../../audit_compliance_and_quality_assurance/auditlog_addon.md) |

---

## The execution model: `odoo shell` scripts

Every script in this module follows the same contract:

1. `env` is injected by `odoo shell` before the file is executed; scripts obtain
   it with `cast(Any, globals().get("env"))` (keeps `ruff`/`ty` happy, see
   `ruff.toml` and `ty.toml` at the repository root, which lint `scripts/`).
2. Configuration arrives **only through environment variables** — scripts never
   parse argv, so they can be piped in through stdin.
3. Each script ends with an explicit `env.cr.commit()`. This is mandatory: the
   shell runs inside a single transaction that is rolled back on exit unless it
   is committed.
4. Destructive paths require `CONFIRM_DESTRUCTIVE=1`; read-only paths raise
   `SystemExit` (non-zero status) instead of silently doing nothing.

```mermaid
flowchart LR
    A["ENV vars set?"] -->|"no"| B["SystemExit: read-only / refused"]
    A -->|"yes"| C["Resolve records via ORM"]
    C -->|"missing"| D["SystemExit: not found / no session"]
    C -->|"found"| E["Apply writes"]
    E --> F["env.cr.commit()"]
    F --> G["Print state + result"]
```

### Environment variables

| Variable | Scripts | Meaning |
| --- | --- | --- |
| `CONFIRM_DESTRUCTIVE=1` | all four | Master "I really mean it" switch; any other value means read-only/refuse. |
| `DRY_RUN=1` | `fix_tip_product.py` | Inspect and print without writing (satisfies the gate without mutating). |
| `POS_SESSION_ID` | `cleanup_pos_session.py` | Target session id; **required** (no default). |
| `SESSION_ID` | `close_pos_session.py` | Target session id; when absent, the **first `opened` session** is used. |
| `CASH_COUNTED` | `close_pos_session.py` | Cash actually counted; empty = expected cash (difference 0). |
| `ALLOW_OPEN_SESSION=1` | `fix_tip_product.py` | Overrides the "abort if a POS session is open" safety check. |

---

## `cleanup_pos_session.py` — deterministic session closure

**Purpose.** Cancel the draft orders of one specific session and close it,
deriving the closing amounts from the session's **real payments** so the session
closes with a **zero cash difference**.

**Flow**

```mermaid
sequenceDiagram
    participant Op as Operator
    participant Sh as odoo shell
    participant S as pos.session
    participant O as pos.order

    Op->>Sh: POS_SESSION_ID=10 CONFIRM_DESTRUCTIVE=1 odoo shell < cleanup_pos_session.py
    Sh->>S: browse(id).exists()
    Note over Sh: missing id or missing CONFIRM -> SystemExit
    Sh->>S: get_session_orders().filtered(state == draft)
    Sh->>O: with_context(active_ids=...).action_pos_order_cancel()
    Sh->>Sh: env.cr.commit() then re-browse session
    alt session already closed
        Sh-->>Op: print name and exit 0
    else still open
        Sh->>O: draft orders remaining? -> SystemExit
        Sh->>S: map payment_ids per payment_method_ids
        Sh->>S: close_session_from_ui(closing)
        alt result.status falsy
            Sh-->>Op: SystemExit "Session close failed"
        else ok
            Sh->>Sh: env.cr.commit()
            Sh-->>Op: print final state
        end
    end
```

**Key implementation notes**

* Draft detection uses the core helper `session.get_session_orders()`, so orders
  not yet attached to the session are included.
* Cancellation goes through `action_pos_order_cancel()`, the same bulk path the
  back-office order list uses — it therefore respects whatever guards are
  installed on `pos.order.write(state='cancel')` (see the capability caveat
  below).
* The closing dictionary is built for **every** payment method of the session
  (`session.payment_method_ids`), summing `payment_ids.amount` per method. That
  is the reason the run yields no artificial shortage/overage.
* It is **idempotent**: re-running on a closed session prints "Session already
  closed" and exits cleanly with status 0.
* The close result is validated: `result.get("status")` falsy aborts with the
  payload in the message.

**Example**

```bash
CONFIRM_DESTRUCTIVE=1 POS_SESSION_ID=10 \
  docker compose exec -e CONFIRM_DESTRUCTIVE=1 -e POS_SESSION_ID=10 odoo \
  odoo shell -d odoo_pos --no-http < scripts/cleanup_pos_session.py
```

---

## `close_pos_session.py` — closure with a declared cash count

**Purpose.** Same outcome as the previous script, but oriented to the *cash
audit*: it prints the expected vs. counted cash, records the count **exactly as
typed** (never "squared"), and cancels drafts with a human-readable
`internal_note` so the audit trail explains why the order died.

**Differences from `cleanup_pos_session.py`**

| Aspect | `cleanup_pos_session.py` | `close_pos_session.py` |
| --- | --- | --- |
| Session selection | `POS_SESSION_ID` (required) | `SESSION_ID` or first `opened` session |
| Read-only mode | none (needs confirmation to do anything) | full preview when `CONFIRM_DESTRUCTIVE` is not `1`, exits 0 |
| Draft cancellation | `action_pos_order_cancel()` | `write({'state': 'cancel', 'internal_note': ...})` |
| Closing payload | all payment methods, computed from payments | only the **cash** method, value of `CASH_COUNTED` (or expected) |
| Failure handling | aborts if `result['status']` is falsy | prints the raw result and commits |
| Cash difference | always 0 | whatever the count says (shortage/overage preserved) |

**Behaviour details**

* Paid/done orders are explicitly left untouched (`paid` count is only reported).
  This mirrors the operational rule that a scripted closure must never rewrite
  money already collected.
* `internal_note` carries `"Cancelada al cerrar la sesión (operador)."` — the
  auditlog module watches `pos.order`, so each cancellation leaves a trace.
* `cash_pm = session.config_id._get_cash_payment_method()` resolves the cash
  payment method; if the POS has none, the closing payload degrades to `{}`
  instead of raising.
* The context passed to writes/close is `dict(env.context, lr_skip_capacity_check=True)`
  (see the caveat below).

```bash
# Preview only (default): prints drafts, paid orders, expected vs counted cash
docker compose exec odoo odoo shell -d odoo_pos --no-http < scripts/close_pos_session.py

# Effective closure with an explicit count
CONFIRM_DESTRUCTIVE=1 SESSION_ID=12 CASH_COUNTED=1850.50 \
  docker compose exec -e CONFIRM_DESTRUCTIVE=1 -e SESSION_ID=12 -e CASH_COUNTED=1850.50 \
  odoo odoo shell -d odoo_pos --no-http < scripts/close_pos_session.py
```

### Caveats worth knowing before running either session script

1. **`lr_skip_capacity_check` is not a real bypass.** In
   `la_recaida_employees`, the guard compares the context value with the
   server-only sentinel `_LR_SKIP_CAPACITY = object()`
   (`extra-addons/la_recaida_employees/models/_security.py`), precisely so that a
   JSON-RPC context can never forge it. Passing `lr_skip_capacity_check=True`
   from a script is therefore **inert**: the capability guards still run.
   In practice the scripts work because the shell user (usually `admin`) has no
   linked `hr.employee`, in which case `_lr_actor_employee()` returns an empty
   recordset and the guards short-circuit. If the shell user *does* have an
   employee without `lr_can_delete_order`, cancelling the drafts will raise
   `AccessError`. Close the session from the POS UI, or temporarily run as a
   manager user.
2. **Clock-out blocking.** `pos.session.close_session_from_ui()` is extended by
   `la_recaida_employees` and raises `UserError` when the POS has
   `lr_drawer_block_clocked_in = True` and some logged employee has an open
   `hr.attendance`. Register the check-outs first.
3. **The day is not "complete" after a scripted close.** `lr_day_complete`
   requires `state == 'closed'` **and** `lr_deposit_registered`. A scripted
   session close leaves the bank deposit pending, so the closing checklist in the
   admin console will still flag "Deposito al banco" until a manager registers it
   (`pos.session.lr_register_deposit`). See
   [POS admin core models](../../pos_administration_and_configuration/la_recaida_pos_admin_addon/pos_admin_core_models.md).
4. **Draft orders can be protected.** `la_recaida_pos_ops` refuses to cancel a
   split-bill root that still has draft children. If the console shows a session
   that will not close, cancel or merge the split children first.

---

## `fix_auditlog_rules.py` — re-link POS auditlog rules to their XML ids

**Symptom it fixes.** A restored or hand-built database where the POS
`auditlog.rule` records exist **without** their `ir.model.data` XML ids.
Updating the module then fails with the unique-per-model constraint
(`auditlog_rule_model_uniq`) because the `<record>`/`<function>` data would try to
create a second rule for the same model.

**What it does**

```mermaid
sequenceDiagram
    participant Op as Operator
    participant Sh as odoo shell
    participant R as auditlog.rule
    participant D as ir.model.data

    Op->>Sh: CONFIRM_DESTRUCTIVE=1 odoo shell < fix_auditlog_rules.py
    Sh->>R: lr_ensure_pos_audit_rules()
    loop for each (xmlid, model, label) of the POS rules
        R->>R: search rule by model -> create if missing (state=confirmed, log create/write/unlink)
        R->>D: ensure module=la_recaida_pos_admin, name=xmlid, noupdate=True
    end
    R-->>Sh: (linked, created)
    Sh->>Sh: env.cr.commit()
```

* It is a thin, guarded wrapper around
  `auditlog.rule.lr_ensure_pos_audit_rules()`, implemented in
  `extra-addons/la_recaida_pos_admin/models/auditlog_rule.py`; the rules
  themselves are documented in
  [audit rule configuration](../../pos_administration_and_configuration/la_recaida_pos_admin_addon/audit_rule_configuration.md).
* **Idempotent**: running it twice neither duplicates rules nor renumbers them;
  already-correct XML ids are left alone.
* The same logic is applied automatically on every module upgrade by the
  module's hook and data `<function>`, so this script is the **manual, auditable
  path** — useful on staging/production copies where you cannot afford a module
  upgrade right now.
* Without `CONFIRM_DESTRUCTIVE=1` it refuses (it does *not* offer a dry-run
  mode), because the whole point is to write.

---

## `fix_tip_product.py` + `tip_product_utils.py` — repair the Tips product

**Symptom it fixes.** `pos.config.tip_product_id` must point to the **variant**
(`product.product`) of the active *Tips* template, and that product must carry
**no sales taxes**. Broken databases end up with the *template* id in the field
(or with a taxed tip product), which produces a wrong/no tip line at payment.

### Resolution logic (pure helpers, no Odoo)

`scripts/tip_product_utils.py` contains the entire decision logic so it can be
unit-tested without a database:

```mermaid
flowchart TB
    A["Candidates from SQL<br/>default_code = 'TIPS' OR any translation == 'tips'"] --> B["pick_template(candidates)"]
    B --> C{"valid?<br/>active and (default_code TIPS or name match)"}
    C -->|"none"| D["return None"]
    C -->|"some"| E["sort key:<br/>1) company_id set wins<br/>2) default_code TIPS wins<br/>3) lowest id"]
    E --> F["return id"]
```

* `jsonb_names_match(names, target)` — `names` may be a JSONB dict
  (`{"en_US": "Tips", "es_MX": "Propinas"}`), a plain string, or `None`; the
  comparison is case-insensitive, whitespace-collapsed, and succeeds if **any**
  translation matches. Anything else (ints, `None`) returns `False`.
* `pick_template(candidates)` — candidates are dicts with `id`, `active`,
  `default_code`, `names`, `company_id`. The ranking key is
  `(company_id set ? 0 : 1, default_code == 'TIPS' ? 0 : 1, id)`, which makes the
  result **deterministic** and prefers the company-specific template over a
  global one.

### Script flow

```mermaid
sequenceDiagram
    participant Op as Operator
    participant Sh as odoo shell
    participant DB as PostgreSQL (raw SQL)
    participant P as product.template
    participant C as pos.config
    participant S as pos.session

    Op->>Sh: DRY_RUN=1 | CONFIRM_DESTRUCTIVE=1 odoo shell < fix_tip_product.py
    Sh->>Sh: require DRY_RUN or CONFIRM_DESTRUCTIVE
    Sh->>DB: SELECT active templates with default_code TIPS or name 'tips'
    DB-->>Sh: rows
    Sh->>Sh: pick_template(rows)
    alt no template
        Sh->>P: (confirmed only) create 'Propina', default_code TIPS, type service, no taxes
    end
    Sh->>P: read variant and taxes_id
    opt taxes present
        Sh->>P: (confirmed) write taxes_id = [(6, 0, [])]
    end
    Sh->>C: search configs of company (company_id in [company, False])
    Sh->>S: search opened sessions on those configs
    alt open session and not ALLOW_OPEN_SESSION
        Sh-->>Op: SystemExit (abort)
    end
    Sh->>C: (confirmed) write tip_product_id = variant.id on misconfigured configs
    Sh->>Sh: env.cr.commit() (confirmed only)
```

**Implementation notes**

* The company is **hard-coded** (`COMPANY_NAME = "La Recaída Bar"`); if that
  `res.company` does not exist the script aborts. This is a single-tenant repair
  tool by design.
* The candidate query reads `product_template.name` as JSONB with
  `jsonb_each_text`, which is why the helper must tolerate multi-language names.
* If no Tips template exists, the script creates an idempotent one with
  `default_code = 'TIPS'` — the exact contract that
  `la_recaida_pos_standard`'s `PosConfig._lr_resolve_tip_product()` searches for
  when a POS standard turns tips on. Without that template the standard logs a
  warning and leaves tips **off**. See
  [POS standard addon](../../pos_administration_and_configuration/la_recaida_pos_standard_addon.md).
* Taxes are cleaned on the **template**, so the variant inherits the change; this
  matches the tip line being a pure money transfer, not a taxed sale.
* Open sessions abort the run because the client caches `tip_product_id` in
  `pos.session` data (`pos.config` fields are loaded at session start): changing
  it under a live session leaves terminals with a stale id. Override only with
  `ALLOW_OPEN_SESSION=1`, and only for a test database.
* `DRY_RUN=1` prints the same diagnostics and never writes or commits.

**Example**

```bash
# Inspect only
DRY_RUN=1 docker compose exec -e DRY_RUN=1 odoo \
  odoo shell -d odoo_pos --no-http < scripts/fix_tip_product.py

# Apply
CONFIRM_DESTRUCTIVE=1 docker compose exec -e CONFIRM_DESTRUCTIVE=1 odoo \
  odoo shell -d odoo_pos --no-http < scripts/fix_tip_product.py
```

### Verification queries for the tips fix

```sql
-- the template and its variant
SELECT t.id, t.default_code, t.active, t.taxes_id
  FROM product_template t
 WHERE upper(t.default_code) = 'TIPS';

-- every config must point at a product.product id, never a template id
SELECT c.id, c.name, c.tip_product_id, c.iface_tipproduct
  FROM pos_config c
 WHERE c.tip_product_id IS NOT NULL;
```

---

## Tests: `test_tip_product_utils.py`

The test module deliberately avoids Odoo: it loads `tip_product_utils.py` by file
path with `importlib.util.spec_from_file_location` and exercises it with
`unittest`.

| Test case | Pins |
| --- | --- |
| `JsonbNamesMatch` | dict match on any language, plain strings, whitespace/case normalization, `None`/non-string rejection |
| `PickTemplate` | `None` when nothing matches or everything is inactive, inactive candidates rejected, company-specific beats global, `default_code` beats name-only, Spanish `Propinas` matches through `en_US: Tips`, deterministic tie-break by lowest id |

Run from the repository root (no container, no database):

```bash
python3 -m unittest discover -s scripts -p 'test_tip_product_utils.py'
```

The ranking and normalization rules above are the contract: change the helper
and these tests are the guard-rail. Lint/type configuration that applies to the
scripts lives in `ruff.toml` (target `py312`, pyflakes + bugbear, no style rules)
and `ty.toml` at the repository root.

---

## Operational runbook

| Symptom | Script | Gate |
| --- | --- | --- |
| Session stuck open with leftover draft orders; `-u` upgrade blocked by a dangling audit rule | `fix_auditlog_rules.py` | `CONFIRM_DESTRUCTIVE=1` |
| A specific session must be closed with zero cash difference | `cleanup_pos_session.py` | `POS_SESSION_ID` + `CONFIRM_DESTRUCTIVE=1` |
| Closing a shift and recording the cash actually counted (shortage/overage preserved) | `close_pos_session.py` | `CONFIRM_DESTRUCTIVE=1` (+ optional `SESSION_ID`, `CASH_COUNTED`) |
| Tips are broken or land on a template id / carry taxes | `fix_tip_product.py` | `DRY_RUN=1` first, then `CONFIRM_DESTRUCTIVE=1` |

### Recommended sequence for a "stuck session" incident

1. `fix_auditlog_rules.py` — cheap, idempotent, unblocks module upgrades.
2. `close_pos_session.py` **without** `CONFIRM_DESTRUCTIVE` — read-only preview
   (drafts, paid orders, expected cash).
3. Resolve blockers: check out clocked-in employees if
   `lr_drawer_block_clocked_in` is on; cancel or merge split-bill children.
4. `cleanup_pos_session.py` (zero-difference close) **or**
   `close_pos_session.py` with `CASH_COUNTED`.
5. Register the bank deposit from the admin console so `lr_day_complete` flips
   to true, and confirm the audit trail in `auditlog.log`.

```mermaid
flowchart LR
    A["Stuck session reported"] --> B["fix_auditlog_rules.py"]
    B --> C["close_pos_session.py (read-only preview)"]
    C --> D{"Blockers?"}
    D -->|"employees still clocked in"| E["Register check-out"]
    D -->|"split-bill drafts"| F["Cancel/merge children"]
    D -->|"none"| G["Close: cleanup_pos_session.py or close_pos_session.py"]
    E --> G
    F --> G
    G --> H["Register bank deposit in admin console"]
    H --> I["Verify auditlog.log and Z report"]
```

---

## Security and safety model

| Control | How it is enforced |
| --- | --- |
| No mutation without explicit intent | `CONFIRM_DESTRUCTIVE=1` in all four scripts; `DRY_RUN=1` as an explicit inspect-only path in `fix_tip_product.py`; refusal is a non-zero `SystemExit`. |
| No argv parsing | Configuration is env-only, so the scripts can be piped through stdin inside `docker compose exec`. |
| Capability guards are not forgeable | `lr_skip_capacity_check` only honours the server-side sentinel `_LR_SKIP_CAPACITY` (`extra-addons/la_recaida_employees/models/_security.py`); the context flag used by `close_pos_session.py` is inert by design. |
| Money is never rewritten | Only `draft` orders are cancelled; paid/done orders are counted but never touched, and a typed `CASH_COUNTED` is recorded as-is. |
| Traceability | `pos.order` writes are logged by `auditlog`; `close_pos_session.py` stamps an `internal_note` on every cancelled order. |
| Transactional safety | Every mutating script calls `env.cr.commit()` as its **last** step, after the ORM has validated the writes. |
| Secret handling | No credentials are read by these scripts; the database connection is already established by `odoo shell` (deployment configuration in [runtime deployment configuration](../runtime_deployment_configuration.md)). |

---

## Related documentation

* [Operational scripts index](../operational_scripts.md)
* [Runtime deployment and operational resilience](../../runtime_deployment_and_operational_resilience.md)
* [Runtime deployment configuration](../runtime_deployment_configuration.md) — `docker-compose.yml`, entrypoint, nginx, backups.
* [POS administration and configuration](../../pos_administration_and_configuration.md) — `la_recaida_pos_admin`, `la_recaida_pos_standard`, `la_recaida_pos_config`.
* [Audit rule configuration](../../pos_administration_and_configuration/la_recaida_pos_admin_addon/audit_rule_configuration.md) — rules re-linked by `fix_auditlog_rules.py`.
* [POS standard addon](../../pos_administration_and_configuration/la_recaida_pos_standard_addon.md) — the `default_code = 'TIPS'` contract.
* [POS employee operations](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon/pos_employee_operations.md) — capability guards and close-session blocking that the shell scripts run into.
* [Audit compliance and quality assurance](../../audit_compliance_and_quality_assurance.md)
