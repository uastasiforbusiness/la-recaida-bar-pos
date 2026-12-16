# Operation Bridge — `pos_audit_operational_capture_operation_bridge`

The **Operation Bridge** is the thin, non-intrusive layer of the `la_recaida_audit` addon that
translates **already-existing POS facts** into **immutable audit events** (`lr.audit.event`).

It does not validate permissions, does not block the sale, and never stores secrets. Its single
responsibility is *evidence capture*: whenever a sensitive POS action happens elsewhere in the
system (an operation is logged, a cash drawer is closed with a difference, an authorization PIN is
rejected), this bridge writes one audit event describing **who did it, who authorized it, why, and
for how much**.

| Aspect | Value |
| --- | --- |
| Addon | `la_recaida_audit` (`extra-addons/la_recaida_audit`) |
| Files in this module | `models/lr_pos_operation.py`, `models/lr_pos_cash_drawer.py`, `models/hr_employee.py` |
| Pattern | `_inherit` mixin overrides + `super()` chaining (no new models, no new tables) |
| Output | `lr.audit.event` records only |
| Failure policy | **Fail-open** — a missing catalog entry, a broken mapping or a bad amount must never break the POS flow |
| Parent page | [POS Audit Operational Capture](../pos_audit_operational_capture.md) |

---

## 1. Where this module sits

```mermaid
flowchart TB
    subgraph upstream["Upstream addons (produce the facts)"]
        OPS["la_recaida_pos_ops<br/>lr.pos.operation.log()"]
        EMP["la_recaida_employees<br/>_lr_approver_from_pin()<br/>lr.pos.cash.drawer.lr_close()"]
    end

    subgraph bridge["Operation Bridge (this module)"]
        OPB["LrPosOperation<br/>_lr_audit_from_operation()"]
        DRB["LrPosCashDrawer<br/>write() hook"]
        PINB["HrEmployee<br/>_lr_approver_from_pin() hook"]
    end

    subgraph core["Audit core (sink)"]
        EVT["lr.audit.event._lr_log()"]
        KIND["lr.audit.kind catalog"]
        CHAIN["hash chain + retention seal"]
    end

    OPS -->|"super().log() returns record"| OPB
    EMP -->|"super() returns approver"| PINB
    EMP -->|"super().write() then state=closed"| DRB

    OPB --> EVT
    DRB --> EVT
    PINB --> EVT

    KIND -->|"code lookup"| EVT
    EVT --> CHAIN
```

The bridge only ever **reads** from upstream modules; it never mutates their records. The related
`la_recaida_audit` sub-modules that consume the resulting events are:

- [POS Config & Audit Panel](pos_audit_operational_capture_pos_config_panel.md) — the read-only manager console in the POS and the CSV/PDF exports.
- [Order & Session Signals](pos_audit_operational_capture_order_session_signals.md) — the order/session-level events (`tip_edited`, `drawer_difference` at session close, offline anomalies).
- [Audit Taxonomy & Events](../audit_taxonomy_and_events.md) — the `lr.audit.kind` / `lr.audit.reason` catalog and the `lr.audit.event` model itself.
- [Audit Reporting & Review](../audit_reporting_and_review.md) — dashboards, reports, evidence packs.

---

## 2. Architecture and responsibilities

```mermaid
flowchart LR
    subgraph file1["models/lr_pos_operation.py"]
        A1["KIND_BY_OPERATION<br/>operation_type -> kind code"]
        A2["log(operation_type, **vals)<br/>@api.private"]
        A3["_lr_audit_from_operation(operation)"]
        A4["PAID_STATES<br/>paid / done / invoiced"]
    end

    subgraph file2["models/lr_pos_cash_drawer.py"]
        B1["write(vals)<br/>snapshot before/after"]
        B2["open -> closed with difference"]
    end

    subgraph file3["models/hr_employee.py"]
        C1["_lr_approver_from_pin(pin, capability, config)"]
        C2["empty approver + non-empty pin"]
    end

    A2 --> A3 --> A1
    A4 --> A3
    B1 --> B2
    C1 --> C2
```

### 2.1 Component inventory

| Component | Type | Trigger | Emits |
| --- | --- | --- | --- |
| `LrPosOperation.log()` | model override (`@api.private`) | Any POS operation created through `lr.pos.operation.log()` | one event per mapped `operation_type` |
| `LrPosOperation._lr_audit_from_operation()` | translation helper | called by `log()` | — |
| `LrPosCashDrawer.write()` | model override | drawer transitions to `state = "closed"` with a non-zero difference | `drawer_difference` |
| `HrEmployee._lr_approver_from_pin()` | model override | PIN authorization attempt that resolved to **no** manager | `pin_failed` |

---

## 3. The operation bridge (`lr.pos.operation` → `lr.audit.event`)

### 3.1 Hook contract

`lr.pos.operation` is defined by `la_recaida_pos_ops`. Its `log()` is the single sanctioned entry
point for recording a sensitive POS action, and it already enforces that the author and the company
come from the current environment (`vals["user_id"] = self.env.user.id`,
`vals["company_id"] = self.env.company.id`) — see
[La Recaida POS Ops Addon](../../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md).

The audit addon extends it with a classic `super()` chain:

```python
@api.private
@api.model
def log(self, operation_type, **vals):
    operation = super().log(operation_type, **vals)
    self._lr_audit_from_operation(operation)
    return operation
```

```mermaid
sequenceDiagram
    participant UI as POS frontend
    participant EMP as hr.employee (la_recaida_employees)
    participant OPS as lr.pos.operation (pos_ops)
    participant AUD as lr.pos.operation (this bridge)
    participant EVT as lr.audit.event
    participant CO as res.company

    UI->>EMP: authorized action with PIN + reason
    EMP->>OPS: log(operation_type, requester_id, approver_id, reason, payload)
    OPS->>OPS: force user_id = env.user, company_id = env.company
    OPS-->>AUD: created record
    AUD->>AUD: _lr_audit_from_operation(record)
    AUD->>EVT: _lr_log(kind_code, occurred_at=create_date, ...)
    EVT->>EVT: search_kind(code) using lr.audit.kind catalog
    alt kind code found
        EVT->>CO: lr_audit_seq += 1 (row lock)
        EVT->>EVT: compute hash_prev / hash_self (sha256)
        CO->>CO: lr_audit_head_hash = digest
    else kind code missing
        EVT-->>AUD: empty recordset, no exception
    end
    AUD-->>UI: operation record (never blocked)
```

Key properties enforced by this design:

1. **Ordering is preserved.** `occurred_at` is set to `operation.create_date`, i.e. *the moment of
   the fact*, not the moment the audit row was inserted. Reports sort on `occurred_at`.
2. **The operation is the source of truth.** No field of the operation is re-derived or re-checked;
   the bridge copies `requester_id → employee_id`, `approver_id → approver_id`,
   `reason → reason_note`, `payload → new_value`.
3. **The bridge is a leaf.** It calls `_lr_log()` and returns; it never raises for missing catalog
   data (see [§6 Failure policy](#6-failure-policy-and-edge-cases)).

### 3.2 Operation-type → event-kind mapping

`KIND_BY_OPERATION` is the single mapping table. A `operation_type` **absent** from the dict produces
**no audit event** (deliberate: high-frequency navigation operations such as
`table_check_requested`, `table_cleaning`, `table_blocked`, `table_state_clear`, `fire_course` and
the `reservation_*` family are not evidence of an exception).

| `lr.pos.operation.operation_type` | emitted `lr.audit.kind.code` | Severity (catalog) | `requires_approver` |
| --- | --- | --- | --- |
| `void` | `void` → **`void_after_payment`** when the order is already paid | `info` / `critical` | only for `void_after_payment` |
| `delete_sent_line` | `line_deleted_sent` | `critical` | yes |
| `discount_override` | `discount_override` | `warn` | yes |
| `price_override` | `price_override` | `warn` | yes |
| `refund_override` | `refund_override` | `critical` | yes |
| `cancel_override` | `cancel_order` | `critical` | yes |
| `cash_override` | `cash_out` | `warn` | yes |
| `preset_override` | `preset_override` | `warn` | yes |
| `table_transfer` | `table_transfer` | `info` | no |
| `split_check` | `check_split` | `info` | no |
| `combine_check` | `check_merge` | `info` | no |
| `undo_split` | `undo_split` | `info` | no |
| `move_item` | `move_item` | `info` | no |
| `split_item` | `split_item` | `info` | no |
| `transfer_server` | `transfer_server` | `info` | no |
| `table_abandoned` | `abandoned_order` | `warn` | no |
| *(all other types)* | — | — | no event emitted |

> Note the naming difference between the two vocabularies: the **operation** is
> `table_transfer`, while the **kind code** is also `table_transfer`; the operation
> `transfer_table` (from the pos_ops selection) is *not* mapped. When adding new operation types
> in `la_recaida_pos_ops`, the mapping table here must be updated **and** a matching
> `lr.audit.kind` record must exist in `data/lr_audit_kind_data.xml`.

#### The `void` → `void_after_payment` promotion

```mermaid
flowchart TD
    S["operation.operation_type = void"] --> K["kind_code = void"]
    K --> Q{"source_order_id.state in<br/>paid / done / invoiced ?"}
    Q -->|yes| V["kind_code = void_after_payment<br/>severity critical, requires approver"]
    Q -->|no| W["kind_code = void<br/>severity info"]
    V --> E["_lr_log(...)"]
    W --> E
```

This promotion is the core business rule of the module: a void **before payment** is ordinary
operation; the same void **after payment** is a critical exception that must be backed by a
separate approver. Because `lr.audit.event.is_compliant` compares `approver_id` against
`employee_id` (and reports `missing_approver`), the promotion automatically starts flagging
unapproved post-payment voids in dashboards, reports and the POS console.

### 3.3 Field projection

| `lr.audit.event` field | Source on `lr.pos.operation` | Notes |
| --- | --- | --- |
| `occurred_at` | `create_date` | time of the fact |
| `user_id` | `user_id` | forced to the authenticated user by pos_ops |
| `employee_id` | `requester_id` | the cashier who asked |
| `approver_id` | `approver_id` | the manager who authorized (separation of duties) |
| `session_id` / `config_id` / `order_id` | via `source_order_id` | empty when the operation has no order |
| `line_id` | first of `line_ids` | first line of the operation |
| `table_id` | `table_id` | |
| `amount` | `sum(line_ids.price_subtotal_incl)` | `0.0` when the operation carries no lines |
| `currency_id` | `operation.company_id.currency_id` | |
| `reason_note` | `operation.reason` | free text; `reason_id` stays empty |
| `new_value` | `operation.payload` | free text/JSON describing the change |
| `company_id` | `operation.company_id` | |

The `reason_id` (typed reason) is **not** filled by this bridge — the POS flow records a free-text
reason. Compliance therefore relies on `reason_note` being non-blank, which
`_compute_is_compliant()` accepts. Event kinds mapped here all have `requires_reason = True` except
the pure-navigation ones, which are shipped with `requires_reason = False` in the catalog so they
are never reported as non-compliant.

---

## 4. The cash drawer bridge (`lr.pos.cash.drawer` → `drawer_difference`)

`lr.pos.cash.drawer` (owned by `la_recaida_employees`, see
[POS Employee Operations](../../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon/pos_employee_operations.md))
is a per-employee cash drawer inside a `pos.session`. `lr_close()` writes the final
`state = "closed"`, `counted_amount`, `expected_amount` and `difference_amount`.

The audit bridge wraps `write()` and snapshots state **before** delegating:

```python
before = {drawer.id: (drawer.state, bool(drawer.difference_amount)) for drawer in self}
result = super().write(vals)
```

An event is emitted only when **all** of the following hold:

1. the drawer was *not* already `closed` before the write;
2. the drawer **is** `closed` after the write;
3. `difference_amount` is truthy (non-zero).

```mermaid
sequenceDiagram
    participant MGR as Manager / drawer owner
    participant DRW as lr.pos.cash.drawer (employees)
    participant AUD as lr.pos.cash.drawer (this bridge)
    participant EVT as lr.audit.event

    MGR->>DRW: lr_close(counted_amount, note)
    DRW->>DRW: _lr_check_owner_or_manager("lr_can_close_session")
    DRW->>DRW: expected = expected_amount or _lr_expected_at(now)
    DRW->>DRW: difference = counted -- expected
    DRW->>AUD: write({state: closed, counted, expected, difference, note})
    AUD->>AUD: snapshot (state, has_difference) per drawer
    AUD->>DRW: super().write(vals)
    DRW-->>AUD: ok (raises later if drawer already closed)
    AUD->>AUD: was_open != closed AND now closed AND difference != 0
    AUD->>EVT: _lr_log("drawer_difference", employee, approver=counted_by, amount=difference)
    AUD-->>MGR: drawer record
```

Projection for this bridge:

| `lr.audit.event` field | Source | Notes |
| --- | --- | --- |
| `kind` | fixed `drawer_difference` | severity `critical`, `requires_approver = True` |
| `employee_id` | `drawer.employee_id` | the drawer owner |
| `approver_id` | `drawer.counted_by_id` | whoever physically counted |
| `session_id` / `config_id` | from the drawer (related to `session_id`) | |
| `amount` | `drawer.difference_amount` | **signed**: positive = surplus, negative = shortage |
| `currency_id` | drawer currency (from session) | |
| `reason_note` | `drawer.note` | required by configuration when a difference exists (`lr_drawer_require_note`) |
| `new_value` | `esperado=<expected> contado=<counted>` | plain text |

**Single-emission guarantee.** The upstream model refuses to write to, or delete, a drawer already in
state `closed` (`"Una gaveta cerrada no se modifica."`). Since the audit hook runs *before* that
delegation, the "was not closed → is closed" transition can happen exactly once, so a
`drawer_difference` event cannot be duplicated by a retry.

**Relation to the session-level event.** A second, independent `drawer_difference` event can be
produced by `pos.session.close_session_from_ui()` (see
[Order & Session Signals](pos_audit_operational_capture_order_session_signals.md)), which tags its
event with `origin = "session_close"` and deduplicates on that origin. The drawer-level event from
this bridge leaves `origin` empty. Reporting code that aggregates cash differences must therefore
be aware of both sources; the POS console KPI `drawer_difference` sums
`lr.pos.cash.drawer.difference_amount` directly over closed drawers, not the events.

---

## 5. The PIN authorization bridge (`hr.employee` → `pin_failed`)

`la_recaida_employees` implements the PIN approval flow:

- `_lr_pin_throttle()` — max 5 failures per 10-minute window per (config, actor), then a 5-minute
  hard lock, stored in `ir.config_parameter`;
- `_lr_approver_from_pin(pin, capability, config)` — compares the submitted PIN against active
  **managers** of the config that hold the required capability, using a constant-time compare
  (`consteq`). Returns the approving employee, or an empty recordset.

The audit bridge extends exactly that method and only acts on the failure branch:

```python
approver = super()._lr_approver_from_pin(pin, capability, config)
pin = str(pin or "")
if not approver and pin and len(pin) <= 20 and config:
    actor = self._lr_actor_employee()
    self.env["lr.audit.event"]._lr_log("pin_failed", ...)
return approver
```

Guards, and why they exist:

| Guard | Reason |
| --- | --- |
| `not approver` | success is already evidenced by the `lr.pos.operation` the caller writes; no duplicate |
| `pin` non-empty | an empty PIN is a cancelled dialog, not a failed attempt |
| `len(pin) <= 20` | bounds the log payload — garbage input is not recorded nor amplified |
| `config` present | the event needs a POS scope; without it the attempt is not attributable |

**The PIN is never persisted** — not in the event, not in `reason_note`, not in `new_value`. Only the
fact, the actor, the POS, and the fixed note `"PIN de autorización incorrecto"` are recorded.

The actor is resolved through `_lr_actor_employee()`, which trusts the authenticated user's employee
first and treats `current_cashier_id` in the context only as a *hint* (managers may act on behalf of
a logged cashier). A wrong PIN therefore attributes the attempt to a verified actor, not to a
context-supplied one.

```mermaid
flowchart TD
    A["POS requests authorization with PIN"] --> B["_lr_approver_from_pin(pin, capability, config)"]
    B --> C["_lr_pin_throttle(config): lock check"]
    C --> D["loop active managers of config"]
    D --> E{"capability effective AND consteq(pin, stored)?"}
    E -->|match| F["approver = employee<br/>throttle reset"]
    E -->|no match| G["approver = empty<br/>throttle failed += 1"]
    G --> H{"pin non-empty AND len <= 20 AND config?"}
    H -->|yes| I["_lr_log('pin_failed', employee=actor, origin='pos')"]
    H -->|no| J["no event"]
    I --> K["return empty, callers raise AccessError"]
    J --> K
    F --> L["return approver, caller logs the authorized operation"]
```

> **Two producers, one kind.** A `pin_failed` event can also come from the POS *login* screen, which
> compares the PIN locally in the browser and reports failures through
> `pos.config.lr_audit_report_pin_failure()` (see
> [POS Config & Audit Panel](pos_audit_operational_capture_pos_config_panel.md) and the
> client-side `reportPinFailure()` in [Audit POS UI Assets](../audit_pos_ui_assets.md)). Both paths
> emit the same kind code, so the exception reports on a given cashier include both wrong-PIN
> logins and rejected manager authorizations; the distinguishing signal is the `origin` and the
> `reason_note` text.

---

## 6. Failure policy and edge cases

The governing rule: **evidence capture is best-effort; the sale is not.** Nothing in this module may
turn a successful business operation into an error.

| Situation | Behaviour |
| --- | --- |
| `lr.audit.kind` missing for the mapped code (incomplete catalog, partial restore) | `_lr_log()` returns an empty recordset; the operation/drawer write still succeeds |
| `operation_type` not in `KIND_BY_OPERATION` | no event, no warning, operation unaffected |
| `lr.pos.operation.log()` called with no order | `session_id`, `config_id`, `order_id` are `False`; the event is still written |
| Operation with no lines | `amount = 0.0`, `line_id = False` |
| Drawer closed with **zero** difference | no event (only discrepancies are evidence) |
| Drawer already closed, written again | upstream raises `UserError`; the snapshot guard prevents a second event |
| `counted_by_id` empty | `approver_id = False` → `is_compliant = False`, `missing_approver = True` for critical kinds |
| `la_recaida_pos_ops` not installed | the `_inherit` on `lr.pos.operation` cannot be resolved; the module declares its dependencies explicitly in the manifest, so this only concerns manual uninstall |

Because `lr.audit.event` is append-only (`write()` and `unlink()` raise `AccessError`) the events
produced here cannot be corrected after the fact — a wrong value must be explained by a subsequent
event or a review line, see [Audit Reporting & Review](../audit_reporting_and_review.md).

---

## 7. Interaction with technical logging (`auditlog`)

The repository ships the third-party `auditlog` addon alongside
([auditlog addon](../../auditlog_addon.md)). The two layers
are complementary and must not be confused:

```mermaid
flowchart LR
    subgraph tech["auditlog (technical, ORM level)"]
        R1["auditlog.rule on pos.order, pos.session,<br/>pos.config, product.template, ..."]
        L1["auditlog.log / auditlog.log.line<br/>field before/after"]
    end

    subgraph biz["lr.audit.event (business, semantic)"]
        R2["Operation Bridge"]
        L2["void_after_payment, discount_override,<br/>drawer_difference, pin_failed, ..."]
    end

    ORM["Odoo ORM"] -->|"create/write/unlink"| R1 --> L1
    ORM -->|"sensitive action logged"| R2 --> L2
```

| | `auditlog` | `lr.audit.event` (this module) |
| --- | --- | --- |
| Granularity | field-level diffs on any tracked model | one row per *business exception* |
| Semantics | "what changed in the database" | "who took the money off the till, and who allowed it" |
| Approver / reason | none | first-class columns |
| Integrity | rows modifiable per rule configuration | append-only + SHA-256 hash chain per company |
| Retention | decided by `auditlog` autovacuum | `retention_until`, minimum 5 years |

The rule set for POS models is provisioned by
[Audit Rule Configuration](../../../pos_administration_and_configuration/la_recaida_pos_admin_addon/audit_rule_configuration.md).

---

## 8. Extension guide — adding a new audited operation

To audit a new sensitive POS action end to end:

1. **Declare the operation** in `lr.pos.operation.operation_type`
   (`extra-addons/la_recaida_pos_ops/models/operation.py`) — see
   [La Recaida POS Ops Addon](../../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md).
2. **Map it** in `KIND_BY_OPERATION` in
   `extra-addons/la_recaida_audit/models/lr_pos_operation.py`.
3. **Create the kind** in `extra-addons/la_recaida_audit/data/lr_audit_kind_data.xml` with its
   `severity`, `needs_money`, `requires_reason` and `requires_approver`. Note the data block is
   `noupdate="1"`: on an existing database a new record is added on module upgrade, but changing an
   existing record requires a migration or a manual fix in *Auditoría → Tipos de evento*.
4. **Call `lr.pos.operation.log()`** from the guard that already enforces the capability, so
   `requester_id`, `approver_id` and `reason` are populated. Do **not** call `_lr_log()` directly
   from a POS flow: it bypasses the operation record and its approval evidence.
5. If the new kind is critical, verify it is picked up by the dashboards/reports
   ([Audit Reporting & Review](../audit_reporting_and_review.md)) and the POS console
   ([POS Config & Audit Panel](pos_audit_operational_capture_pos_config_panel.md)).

For non-`lr.pos.operation` signals, follow the pattern of §4/§5: override the **outermost** method
that already performs the authorization check, snapshot before `super()`, and emit only after
`super()` succeeds. Never re-implement permission checks inside the bridge.

---

## 9. References

| Topic | Page |
| --- | --- |
| Module tree parent | [POS Audit Operational Capture](../pos_audit_operational_capture.md) |
| Addon overview | [La Recaida Audit Addon](../../la_recaida_audit_addon.md) |
| Event model, kind/reason catalog, hash chain | [Audit Taxonomy & Events](../audit_taxonomy_and_events.md) |
| POS console, exports, login-PIN failures | [POS Config & Audit Panel](pos_audit_operational_capture_pos_config_panel.md) |
| Order / session-level audit signals | [Order & Session Signals](pos_audit_operational_capture_order_session_signals.md) |
| Dashboards, reports, evidence packs | [Audit Reporting & Review](../audit_reporting_and_review.md) |
| Retention / policy settings | [Company Audit Settings](../company_audit_settings.md) |
| Client-side audit UI | [Audit POS UI Assets](../audit_pos_ui_assets.md) |
| `lr.pos.operation` producer | [La Recaida POS Ops Addon](../../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md) |
| `hr.employee` PIN / capability model, cash drawers | [La Recaida Employees Addon](../../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md) |
| `auditlog` technical layer | [Auditlog Addon](../../auditlog_addon.md) |
