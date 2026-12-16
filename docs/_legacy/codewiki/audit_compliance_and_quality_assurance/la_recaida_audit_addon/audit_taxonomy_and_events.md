# Audit Taxonomy and Events

The **audit taxonomy and events** module is the evidentiary core of `la_recaida_audit`. It answers two
questions for the bar: *what kinds of business exceptions exist* (`lr.audit.kind`), *why* they happened
(`lr.audit.reason`), and *proves that the record was not touched afterwards* (`lr.audit.event`).

Three models provide the whole foundation:

| Model | Table | Role |
|-------|-------|------|
| `lr.audit.kind` | `lr_audit_kind` | Catalogue of event types: severity, whether it carries money, whether it demands a reason and a second approver. |
| `lr.audit.reason` | `lr_audit_reason` | Catalogue of típified justifications; can be restricted to specific kinds and can itself demand an approver or a free-text note. |
| `lr.audit.event` | `lr_audit_event` | Append-only, SHA-256 hash-chained log of what actually happened, with a 5-year minimum retention floor. |

Everything else in the addon — daily review checklists, per-employee reports, the evidence pack, the
POS console panel and the management dashboard — only **reads** these events. See
[audit_reporting_and_review.md](audit_reporting_and_review.md) for the reporting side and
[pos_audit_operational_capture.md](pos_audit_operational_capture.md) for the producers.

---

## 1. Position in the system

```mermaid
graph TD
    subgraph producers["Event producers (other addons)"]
        OPS["lr.pos.operation.log<br/>pos_ops addon"]
        DRAWER["lr.pos.cash.drawer write<br/>employees addon"]
        SESSION["pos.session.close_session_from_ui"]
        ORDER["pos.order write / unlink"]
        LINE["pos.order.line write / unlink"]
        EMP["hr.employee._lr_approver_from_pin"]
        POSUI["POS JS: pos_pin_failure.js"]
        CRON["cron: pos.order._lr_audit_scan_offline"]
    end

    subgraph taxonomy["Taxonomy (this module)"]
        KIND["lr.audit.kind<br/>catálogo de tipos"]
        REASON["lr.audit.reason<br/>catálogo de motivos"]
        EVENT["lr.audit.event<br/>bitácora inmutable"]
    end

    subgraph consumers["Consumers (read only)"]
        REVIEW["lr.audit.review<br/>checklist diario"]
        REPORT["lr.audit.report<br/>resumen por empleado"]
        PACK["lr.audit.pack<br/>paquete de evidencia"]
        PANEL["pos.config.lr_audit_panel<br/>consola del encargado"]
        DASH["lr.audit.dashboard"]
    end

    COMPANY["res.company<br/>lr_audit_head_hash / lr_audit_seq"]

    OPS --> EVENT
    DRAWER --> EVENT
    SESSION --> EVENT
    ORDER --> EVENT
    LINE --> EVENT
    EMP --> EVENT
    POSUI --> EVENT
    CRON --> EVENT

    KIND --> EVENT
    REASON --> EVENT
    EVENT --> COMPANY
    EVENT --> REVIEW
    EVENT --> REPORT
    EVENT --> PACK
    EVENT --> PANEL
    EVENT --> DASH
```

The addon declares its dependencies in `extra-addons/la_recaida_audit/__manifest__.py`: it sits on top of
`point_of_sale`, `pos_hr`, `la_recaida_branding`, `la_recaida_pos_ops`, `la_recaida_pos_admin`,
`la_recaida_employees`, `la_recaida_kds` and `la_recaida_inventory`. The taxonomy data itself is loaded
from `data/lr_audit_kind_data.xml` and `data/lr_audit_reason_data.xml` (both `noupdate="1"`, so an upgrade
never overwrites a customised catalogue).

---

## 2. `lr.audit.kind` — event type catalogue

Defined in `extra-addons/la_recaida_audit/models/lr_audit_kind.py`.

| Field | Type | Meaning |
|-------|------|---------|
| `code` | `Char`, required, indexed | Stable machine key used by producers (`_lr_log("void", ...)`) and by report aggregations. |
| `name` | `Char`, required, translatable | Label shown in the UI and in exports. |
| `severity` | `Selection` `info` / `warn` / `critical` | Drives inclusion in the daily review checklist (`warn`/`critical`) and the "critical before closing the day" KPI. |
| `needs_money` | `Boolean` | Documentation flag: the kind may carry an `amount`. |
| `requires_reason` | `Boolean`, **default `True`** | When true, an event without `reason_id`/`reason_note` is flagged as non-compliant. |
| `requires_approver` | `Boolean`, default `False` | When true, the event needs an approver distinct from the executor (separation of duties). |
| `sequence`, `active`, `company_id` | — | Ordering, archiving and per-company scoping. |

A database constraint `_code_company_uniq` enforces `UNIQUE (code, company_id)` — the same code may exist
once per company, and `company_id` is required, so the catalogue is always company-scoped even though
`search_kind()` also accepts records with `company_id = False` as a shared fallback.

### 2.1 Seeded catalogue

Loaded from `data/lr_audit_kind_data.xml`. `R` = requires reason (default true), `A` = requires approver,
`$` = carries money.

| Code | Name | Severity | Flags | Seq |
|------|------|----------|-------|-----|
| `void` | Anulación previa al cobro | info | $ | 10 |
| `void_after_payment` | Anulación después del cobro | critical | $ A | 20 |
| `line_deleted_sent` | Línea enviada borrada | critical | $ A | 30 |
| `discount_override` | Descuento autorizado | warn | $ A | 40 |
| `price_override` | Precio autorizado | warn | $ A | 50 |
| `refund_override` | Reembolso autorizado | critical | $ A | 60 |
| `comp` | Cortesía | critical | $ A | 70 |
| `cancel_order` | Cancelación de cuenta autorizada | critical | $ A | 80 |
| `abandoned_order` | Cuenta abandonada | warn | $ | 90 |
| `preset_override` | Cambio de tipo tras el envío | warn | A | 100 |
| `table_transfer` | Transferencia de mesa | info | — | 110 |
| `transfer_server` | Transferencia de mesero | info | — | 120 |
| `check_split` | División de cuenta | info | — | 130 |
| `check_merge` | Unión de cuentas | info | — | 140 |
| `undo_split` | División deshecha | info | — | 150 |
| `move_item` | Ítem movido entre cuentas | info | — | 160 |
| `split_item` | Ítem dividido | info | — | 170 |
| `cash_in` | Entrada de efectivo | info | $ | 180 |
| `cash_out` | Salida de efectivo autorizada | warn | $ A | 190 |
| `no_sale` | Apertura de cajón sin venta | warn | — | 200 |
| `drawer_difference` | Sobrante o faltante de caja | critical | $ A | 210 |
| `drawer_override` | Gaveta operada por encargado | warn | $ | 220 |
| `deposit_registered` | Depósito registrado | info | $ | 230 |
| `tip_edited` | Propina editada | warn | $ | 240 |
| `tip_removed` | Propina eliminada | critical | $ A | 250 |
| `pin_failed` | PIN fallido | warn | — | 260 |
| `permission_change` | Cambio de permiso de empleado | critical | — | 270 |
| `offline_sync_late` | Cuenta sincronizada tarde | warn | $ | 280 |
| `offline_clock_skew` | Reloj del dispositivo desviado | warn | — | 281 |
| `offline_duplicate` | Cuenta duplicada al sincronizar | critical | $ A | 282 |

> Kinds whose `requires_reason` is false (`table_transfer`, `transfer_server`, `check_split`,
> `check_merge`, `undo_split`, `move_item`, `split_item`, `deposit_registered`, `pin_failed`) are pure
> operational traces: they are recorded but never count as non-compliant for missing a reason.

### 2.2 Which codes downstream logic depends on

Some code strings are hard-coded in reports, so renaming them would break the numbers:

- `void`, `void_after_payment`, `line_deleted_sent` → grouped as *voids* in
  `pos.config.lr_audit_panel()` and in `lr.audit.dashboard.lr_dashboard()` (the `VOID_KINDS` bucket of
  `lr.audit.report`).
- `comp` → *cortesías* (`COMP_KINDS`).
- `discount_override` → `DISCOUNT_KINDS`; `drawer_difference` → `DRAWER_KINDS`.
- `tip_edited`, `tip_removed`, `pin_failed`, `drawer_difference`, and the three `offline_*` codes are
  emitted by name from the capture layer (see §5.3).

---

## 3. `lr.audit.reason` — típified justifications

Defined in `extra-addons/la_recaida_audit/models/lr_audit_reason.py`.

| Field | Meaning |
|-------|---------|
| `code`, `name` | Stable key plus translatable label. Unique per company (`_code_company_uniq`). |
| `kind_ids` | `Many2many` (`lr_audit_reason_kind_rel`) with *"tipos que lo aceptan"*. **Empty means the reason applies to any kind.** |
| `requires_approver` | Default `True`: using this reason forces the event to carry an approver different from the executor. |
| `requires_note` | Default `False`: asks for a free-text note in addition to the reason. |
| `active`, `company_id` | Archiving and company scoping. |

Seeded reasons (`data/lr_audit_reason_data.xml`):

| Code | Name | Extra requirement | Accepted kinds |
|------|------|-------------------|----------------|
| `error_captura` | Error de captura | no approver | `void`, `line_deleted_sent`, `price_override` |
| `agotado_86` | Producto agotado (86) | no approver | `void`, `line_deleted_sent` |
| `cortesia_autorizada` | Cortesía autorizada | note | `comp`, `discount_override` |
| `cliente_inconforme` | Cliente inconforme | — | `void`, `comp`, `refund_override`, `discount_override` |
| `producto_danado` | Producto dañado | — | `void`, `line_deleted_sent` |
| `error_cocina` | Error de cocina | — | `void`, `comp`, `line_deleted_sent` |
| `prueba_calidad` | Prueba de calidad | note | `comp` |
| `cancelacion_fiscal` | Cancelación fiscal (CFDI) | note | `cancel_order`, `refund_override` |

### 3.1 Compliance evaluation

`lr.audit.event._compute_is_compliant()` combines both catalogues. It is a pure computation, so the
verdict is always consistent with the current catalogue and never stored stale:

```mermaid
flowchart TD
    START["event"] --> REASON{"reason_id or non-blank reason_note<br/>or kind.requires_reason is false?"}
    REASON -->|no| NOTOK["is_compliant = False"]
    REASON -->|yes| NEEDA{"kind.requires_approver<br/>or reason.requires_approver?"}
    NEEDA -->|no| OK["is_compliant = True"]
    NEEDA -->|yes| HAS{"approver_id set<br/>and employee_id set<br/>and approver_id is not employee_id?"}
    HAS -->|no| MISS["missing_approver = True<br/>is_compliant = False"]
    HAS -->|yes| OK
```

`missing_approver` is a separate boolean because the review checklist, the POS panel and the per-employee
report show it as its own column ("Sin aprobador"), independent of the reason verdict.

---

## 4. `lr.audit.event` — the immutable, hash-chained log

Defined in `extra-addons/la_recaida_audit/models/lr_audit_event.py`.

### 4.1 Field groups

- **Identity / taxonomy**: `name` (sequence `lr.audit.event`, readonly), `kind_id` (required, indexed),
  `severity` (stored related from `kind_id`, indexed so review/report domains can filter in SQL),
  `reason_id`, `reason_note`.
- **When**: `occurred_at` — *the moment of the fact, not of the record* (explicitly documented in the
  field help, and it is what producers pass when back-dating from `lr.pos.operation.create_date`).
- **Who**: `user_id` (system user), `employee_id` (executor), `approver_id` (authorizer).
- **Where in the business**: `session_id`, `config_id`, `order_id`, `line_id`, `payment_id`, `table_id`,
  `company_id`.
- **What changed**: `prev_value`, `new_value` (JSON text), `amount` + `currency_id` (zero when the kind
  carries no money), `origin` (terminal/IP hint, e.g. `pos`, `session_close`).
- **Integrity**: `hash_prev`, `hash_self` (64-char SHA-256), `retention_until`.
- **Derived**: `is_compliant`, `missing_approver`.

### 4.2 Retention

`MIN_RETENTION_YEARS = 5` is a hard floor. On `create`, when `retention_until` is not supplied, the
module takes `pos.config.lr_audit_retention_years` for the event's POS, applies
`max(config_value, 5)`, and sets `retention_until = (occurred_at + N years).date()`.

The floor is enforced twice: by the `pos.config` constraint `_lr_check_audit_policy` and by the SQL
constraint `_retention_min` (`CHECK(lr_audit_retention_years >= 5)`). The configuration side lives in
[company_audit_settings.md](company_audit_settings.md).

### 4.3 Immutability

- `write()` raises `AccessError` — *"Un evento de auditoría no se modifica ni se corrige."*
- `unlink()` raises `AccessError` — *"Un evento de auditoría no se borra: es evidencia del negocio."*

There is exactly one internal escape hatch: `_lr_seal()` writes the two hash columns through
`models.Model.write(event, {...})`, bypassing the override to stamp the record it has just created.
No other code path can mutate an existing event; a correction must be a **new** event referencing the
same order/line.

### 4.4 Hash chain

The chain is **per company**, with its head stored on `res.company` (`lr_audit_head_hash`) plus a
monotonic counter (`lr_audit_seq`). `GENESIS_HASH = "0" * 64` anchors the first event.

```mermaid
sequenceDiagram
    participant P as Producer
    participant E as lr.audit.event
    participant C as res.company

    P->>E: _lr_log(code, order_id=..., amount=...)
    E->>E: search_kind(code, company)
    alt kind missing
        E-->>P: empty recordset (flow continues)
    else kind found
        E->>E: create(vals) builds retention_until
        E->>C: write lr_audit_seq + 1 (row lock, serialises sealers)
        C-->>E: prev_hash = lr_audit_head_hash or GENESIS_HASH
        E->>E: digest = sha256 over prev_hash, separator, canonical_payload
        E->>E: models.Model.write(hash_prev, hash_self)
        E->>C: write lr_audit_head_hash = digest
    end
```

Two implementation details worth preserving:

1. **Serialisation without raw SQL.** `_lr_seal()` writes `res.company.lr_audit_seq` *before* reading the
   head hash. That write takes the row lock, so concurrent sealers queue up and can never fork the
   chain. (Recorded in the code as design rule *I20*: no hand-written SQL.)
2. **Canonical payload.** `_lr_payload()` joins a fixed list of business fields with `|` — `name`,
   `kind_id.code`, `occurred_at`, `user_id.id`, `employee_id.id`, `approver_id.id`, `session_id.id`,
   `order_id.id`, `reason_id.id`, rounded `amount`, and `reason_note` with newlines collapsed. Volatile
   or purely cosmetic fields are deliberately excluded so the digest is stable.

### 4.5 Verification

`lr.audit.event._lr_verify(domain)` recomputes the chain for any domain, in `id asc` order:

- The **first** event of the domain contributes its own `hash_prev` as the expected prefix, so a monthly
  report or an evidence pack does not fail merely for not starting at the genesis.
- Every following event must chain exactly; a deleted event breaks the link and the verification fails,
  reporting `first_bad_id`.
- The return value is a plain dict: `{ok, count, head_hash, first_bad_id}` — consumed by
  `lr.audit.pack.action_generate()` / `action_verify()` (see
  [audit_reporting_and_review_evidence_pack.md](audit_reporting_and_review/audit_reporting_and_review_evidence_pack.md)).

---

## 5. Registering events

### 5.1 Internal API

Two `@api.model` entry points on `lr.audit.event` are the public contract of the module:

| Method | Behaviour |
|--------|-----------|
| `search_kind(code, company=None)` | Looks up the kind by code for the company, accepting a shared record with `company_id = False` as fallback. |
| `_lr_log(kind_code, **vals)` | Creates one event with `sudo()`, filling `kind_id`, `company_id`, `occurred_at`, `user_id` and `currency_id` from the environment when missing. |

Design guarantee, taken from the docstring: **`_lr_log` never blocks the business flow that calls it.**
If the catalogue has no matching kind, it returns an empty recordset instead of raising — *"un catálogo
incompleto no puede tumbar el cobro ni el cierre de caja"*. Producers therefore call it without
try/except around the collection of the money.

### 5.2 Producer map

```mermaid
flowchart LR
    subgraph ops["lr.pos.operation (KIND_BY_OPERATION)"]
        A1["void / delete_sent_line /<br/>discount_override / price_override /<br/>refund_override / cancel_override /<br/>cash_override / preset_override"] --> EV
        A2["table_transfer, split_check,<br/>combine_check, undo_split,<br/>move_item, split_item,<br/>transfer_server, table_abandoned"] --> EV
        A3["void on a paid order"] -->|remapped| EV2["void_after_payment"]
    end
    subgraph direct["Direct _lr_log calls"]
        B1["pos.session.close_session_from_ui"] -->|drawer_difference| EV
        B2["lr.pos.cash.drawer.write"] -->|drawer_difference| EV
        B3["pos.order.write (tip_amount)"] -->|tip_edited| EV
        B4["pos.order.line.write / unlink"] -->|tip_edited / tip_removed| EV
        B5["hr.employee._lr_approver_from_pin"] -->|pin_failed| EV
        B6["pos.config.lr_audit_report_pin_failure"] -->|pin_failed| EV
        B7["cron pos.order._lr_audit_scan_offline"] -->|offline_sync_late / offline_clock_skew / offline_duplicate| EV
    end
    EV["lr.audit.event"]
    EV2 --> EV
```

- **Operation bridge** — `extra-addons/la_recaida_audit/models/lr_pos_operation.py` extends
  `lr.pos.operation.log()` so every audited POS operation becomes an immutable event. It does **not**
  re-validate permissions (the operations addon already did); it only preserves the evidence with
  requester, approver, reason and payload, back-dating `occurred_at` to `operation.create_date`. A `void`
  on a paid order is promoted to `void_after_payment`. Details in
  [pos_audit_operational_capture_operation_bridge.md](pos_audit_operational_capture/pos_audit_operational_capture_operation_bridge.md).
- **Order / session signals** — the `drawer_difference` event is emitted both by the cash-drawer close and
  by `pos.session.close_session_from_ui()` (guarded by `origin = "session_close"` to survive POS
  retries). Tip edits/removals are captured by comparing values before and after `write()`, with a
  de-duplication window because the POS writes the line and the order total separately. See
  [pos_audit_operational_capture_order_session_signals.md](pos_audit_operational_capture/pos_audit_operational_capture_order_session_signals.md).
- **PIN failures** — reported from the client (`static/src/js/pos_pin_failure.js::reportPinFailure`)
  because the PIN is compared locally, and from the server-side approval path. The PIN itself is never
  stored.

### 5.3 Idempotency rules used by producers

Producers that can be retried guard themselves instead of relying on the event model:

- `pos.order._lr_audit_scan_offline()` skips an order if an event already exists for
  `(order_id, kind_id.code)` and uses a short window so the hourly cron does not inflate the log.
- `pos.session.close_session_from_ui()` skips when a `drawer_difference` with `origin = "session_close"`
  already exists for the session.
- Tip capture skips when a `tip_edited` event was created for the same order within
  `TIP_DEDUPE_SECONDS`.
- `pos.config.lr_audit_report_pin_failure()` returns a boolean and the client ignores failures.

---

## 6. Security model

Groups are declared in `security/la_recaida_audit_security.xml`:

```mermaid
graph TD
    POSU["point_of_sale.group_pos_user"] --> VIEWER["group_lr_audit_viewer<br/>Auditoría (lectura)"]
    VIEWER --> MANAGER["group_lr_audit_manager<br/>Auditoría (gestión)"]
    BASE["base.group_user"] --> EXT["group_lr_audit_external<br/>Auditoría externa"]
    POSM["point_of_sale.group_pos_manager"] --> VIEWER
```

`security/ir.access.csv` grants, for the three taxonomy/event models:

| Model | `group_lr_audit_viewer` | `group_lr_audit_manager` | `group_lr_audit_external` | Company rule |
|-------|-------------------------|--------------------------|---------------------------|--------------|
| `lr.audit.kind` | read | CRUD | — | `[('company_id','in',company_ids)]` |
| `lr.audit.reason` | read | CRUD | read | `[('company_id','in',company_ids)]` |
| `lr.audit.event` | read | **read only** | read | `[('company_id','in',company_ids)]` |

Nobody — not even the audit manager — gets `write` or `unlink` on `lr.audit.event`; the Python-level
`AccessError` is a second, independent barrier in case an ACL is ever widened by mistake. External
auditors can read events and reasons (for a sample-based review) but not the kind configuration.

---

## 7. Reading the events

Consumers all query the same table with different lenses; the taxonomy is what makes them consistent:

| Consumer | Filter on the taxonomy | Documented in |
|----------|------------------------|---------------|
| `lr.audit.review` daily checklist | `severity in ('warn','critical')`, one line per event not yet reviewed | [audit_reporting_and_review_daily_review.md](audit_reporting_and_review/audit_reporting_and_review_daily_review.md) |
| `lr.audit.report` per-employee summary | buckets by `kind_id.code` (`VOID_KINDS`, `DISCOUNT_KINDS`, `COMP_KINDS`, `DRAWER_KINDS`) plus `missing_approver` | [audit_reporting_and_review_reports.md](audit_reporting_and_review/audit_reporting_and_review_reports.md) |
| `lr.audit.pack` evidence ZIP | all events of the period plus `hash_prev`/`hash_self` columns and `_lr_verify()` manifest | [audit_reporting_and_review_evidence_pack.md](audit_reporting_and_review/audit_reporting_and_review_evidence_pack.md) |
| `pos.config.lr_audit_panel()` | events of the POS for the selected period, KPIs by `severity` and `missing_approver` | [pos_audit_operational_capture_pos_config_panel.md](pos_audit_operational_capture/pos_audit_operational_capture_pos_config_panel.md) |
| `lr.audit.dashboard` | `top_kinds` grouped by `kind_id`, `employees` by `severity in ('warn','critical')` | [audit_reporting_and_review_dashboard.md](audit_reporting_and_review/audit_reporting_and_review_dashboard.md) |

Because every report reads `severity` (a stored related field) and `kind_id.code` rather than
re-deriving meaning, adding a new severity bucket or money flag is a configuration change, not a code
change.

---

## 8. Extending the taxonomy

**Add a new event type.** Create the `lr.audit.kind` record (form view or `data/` XML with `noupdate="1"`
if it should ship with the module), then call it from the producer:

```python
self.env["lr.audit.event"]._lr_log(
    "my_new_kind",
    order_id=order.id,
    employee_id=actor.id,
    approver_id=approver.id,
    amount=amount,
    reason_note="…",
    company_id=order.company_id.id,
)
```

Checklist:

1. Choose `severity` — `warn`/`critical` puts the event in the daily review checklist and in the
   "excepciones" counters; `info` records it silently.
2. Set `requires_approver` when separation of duties is required; the approver must be a different
   `hr.employee` than the executor, otherwise `is_compliant` stays false.
3. Set `requires_reason = False` for trace-only events.
4. If the code belongs to a financial bucket (void / discount / comp / drawer), add it to the matching
   `*_KINDS` constant in `lr.audit.report` — otherwise the amount will not appear in the per-employee
   totals or the CSV/PDF exports.
5. Guard the producer against duplicate emission if it can be retried (§5.3).

**Add a new reason.** Create the `lr.audit.reason`, and link `kind_ids` to restrict which types accept it
(leave empty for "any kind"). Tick `requires_approver` / `requires_note` to tighten what the event must
carry.

> Existing events are never rewritten when the catalogue changes: `is_compliant` / `missing_approver`
> recompute against the new rules, while the hash chain keeps protecting the original payload.

---

## 9. Design invariants (do not break)

| # | Invariant | Where enforced |
|---|-----------|----------------|
| 1 | An event can never be modified or deleted through the ORM. | `LrAuditEvent.write` / `unlink` (single bypass in `_lr_seal`). |
| 2 | Every event is sealed into its company's chain atomically. | `_lr_seal()` writes `res.company.lr_audit_seq` first to lock the row. |
| 3 | Verification of a sub-range is meaningful. | `_lr_verify()` takes the first event's `hash_prev` as the expected prefix. |
| 4 | Logging never breaks the money flow. | `_lr_log()` returns an empty recordset when the kind is missing. |
| 5 | Retention can never fall below 5 years. | `MIN_RETENTION_YEARS` + `pos.config` constraint + SQL `CHECK`. |
| 6 | The reason/approver verdict is always current. | `is_compliant` / `missing_approver` are computed, not stored. |
| 7 | `occurred_at` is the time of the fact. | Field help plus producers passing `operation.create_date`. |
| 8 | No hand-written SQL. | Chain serialisation uses ORM row locking on `res.company`. |

---

## 10. Related pages

- [la_recaida_audit_addon.md](../la_recaida_audit_addon.md) — addon overview and module index.
- [company_audit_settings.md](company_audit_settings.md) — retention, thresholds and delivery settings that
  parametrise this taxonomy.
- [pos_audit_operational_capture.md](pos_audit_operational_capture.md) — every hook that emits events.
- [audit_reporting_and_review.md](audit_reporting_and_review.md) — reviews, reports, evidence packs and the
  dashboard that read them.
- [audit_pos_ui_assets.md](audit_pos_ui_assets.md) — POS console panel and PIN-failure reporter.
- [auditlog_addon.md](../auditlog_addon.md) and its rule engine
  [auditlog_addon_rule_engine.md](../auditlog_addon/auditlog_addon_rule_engine.md) — the generic
  Odoo `auditlog` module (field-level model auditing), complementary to this business-event taxonomy;
  its rules for the POS models are configured by the admin addon, see
  [audit_rule_configuration.md](../../pos_administration_and_configuration/la_recaida_pos_admin_addon/audit_rule_configuration.md).
- [la_recaida_pos_ops_addon.md](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md) —
  source of `lr.pos.operation`, the main event feeder.
- [pos_employee_operations.md](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon/pos_employee_operations.md) —
  cash drawer and PIN approval flows behind the `cash_out`, `drawer_difference` and `pin_failed` events.
- [operational_scripts_pos_data_and_session_fixes.md](../../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_pos_data_and_session_fixes.md) —
  `scripts/fix_auditlog_rules.py`, used when repairing audit-rule data in a running database.
- [qa_and_audit.md](../qa_and_audit.md) — the QA suite and the recorded audit findings.
