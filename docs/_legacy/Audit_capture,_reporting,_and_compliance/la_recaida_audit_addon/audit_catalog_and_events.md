# Audit Catalog and Events

**Module:** `Audit_capture,_reporting,_and_compliance / la_recaida_audit_addon / audit_catalog_and_events`

**Add-on:** `extra-addons/la_recaida_audit` (Odoo 20, `version 20.0.1.0.0`)

**Core components:**

| File | Component |
|---|---|
| `extra-addons/la_recaida_audit/models/lr_audit_event.py` | `LrAuditEvent` |
| `extra-addons/la_recaida_audit/models/lr_audit_kind.py` | `LrAuditKind` |
| `extra-addons/la_recaida_audit/models/lr_audit_reason.py` | `LrAuditReason` |
| `extra-addons/la_recaida_audit/models/lr_audit_pack.py` | `LrAuditPack` |

---

## 1. Purpose

This module is the **foundation layer** of the La Recaída audit add-on. It owns three things and
nothing else:

1. **The catalog** — the closed dictionary of *what can happen* (`lr.audit.kind`) and *why it was
   allowed* (`lr.audit.reason`), seeded per company by `data/lr_audit_kind_data.xml` and
   `data/lr_audit_reason_data.xml`.
2. **The ledger** — `lr.audit.event`, an append-only, hash-chained table of business facts. Every
   void, comp, drawer difference, PIN failure or table transfer recorded anywhere in the POS stack
   ends up as exactly one row here.
3. **The evidence pack** — `lr.audit.pack`, a self-contained ZIP (CSV + manifest + readme) that can
   be handed to an external auditor and re-verified inside Odoo.

Everything else in the add-on (dashboard, per-employee report, daily review, POS console) is a
**read-only consumer** of these tables. Those consumers are documented in
[audit_review_reporting_and_dashboard.md](audit_review_reporting_and_dashboard.md),
[audit_review_reporting_and_dashboard/audit_review_reporting_and_dashboard_dashboard.md](audit_review_reporting_and_dashboard/audit_review_reporting_and_dashboard_dashboard.md)
and
[pos_audit_integration/pos_audit_integration_console_and_exports.md](pos_audit_integration/pos_audit_integration_console_and_exports.md).

### Design contract

Five rules explain almost every line of this module and must be preserved by any change:

1. **Evidence is immutable.** `write()` and `unlink()` on `lr.audit.event` raise `AccessError`
   unconditionally — even for `SUPERUSER`. A correction is a *new* event, never an edit.
2. **The ledger is tamper-evident.** Each event stores `hash_prev` and `hash_self`; the chain head
   lives on the company. Deleting a row from the middle breaks verification of everything after it.
3. **Logging never blocks the business.** `_lr_log()` returns an empty recordset when the catalog
   lacks the requested kind. A missing catalog entry may not take down a payment or a cash close.
4. **Compliance is declarative.** `is_compliant` / `missing_approver` are computed from catalog
   flags (`requires_reason`, `requires_approver`), not from hard-coded kind lists.
5. **No raw SQL.** Chain serialisation uses an ORM row-lock trick (see §4.2), deliberately avoiding
   custom SQL, per the repository invariant referenced as *I20*.

---

## 2. Architecture

```mermaid
flowchart TD
    subgraph writers["Event producers (other pages)"]
        OPS["lr.pos.operation.log()"]
        DRAWER["lr.pos.cash.drawer.write()"]
        SESS["pos.session.close_session_from_ui()"]
        PIN["hr.employee._lr_approver_from_pin()"]
        OFFLINE["pos.order._lr_audit_scan_offline()"]
        POSJS["pos_pin_failure.js to lr_audit_report_pin_failure()"]
    end

    subgraph core["audit_catalog_and_events"]
        KIND["lr.audit.kind - catalog of kinds"]
        REASON["lr.audit.reason - catalog of reasons"]
        LOG["lr.audit.event._lr_log(kind_code, **vals)"]
        EVENT["lr.audit.event - immutable ledger"]
        SEAL["_lr_seal() - hash chain"]
        VERIFY["_lr_verify(domain)"]
        PACK["lr.audit.pack - evidence ZIP"]
    end

    subgraph consumers["Read-only consumers"]
        DASH["lr.audit.dashboard"]
        REPORT["lr.audit.report"]
        REVIEW["lr.audit.review"]
        CONSOLE["pos.config.lr_audit_panel()"]
    end

    COMPANY["res.company - lr_audit_head_hash / lr_audit_seq"]

    OPS --> LOG
    DRAWER --> LOG
    SESS --> LOG
    PIN --> LOG
    OFFLINE --> LOG
    POSJS --> LOG
    LOG --> KIND
    KIND --> REASON
    LOG --> EVENT
    EVENT --> SEAL
    SEAL --> COMPANY
    COMPANY --> SEAL
    VERIFY --> EVENT
    PACK --> VERIFY
    PACK --> EVENT
    EVENT --> DASH
    EVENT --> REPORT
    EVENT --> REVIEW
    EVENT --> CONSOLE
```

### 2.1 Entity model

```mermaid
erDiagram
    RES_COMPANY ||--o{ LR_AUDIT_KIND : "scopes"
    RES_COMPANY ||--o{ LR_AUDIT_REASON : "scopes"
    RES_COMPANY ||--o{ LR_AUDIT_EVENT : "scopes"
    RES_COMPANY ||--o{ LR_AUDIT_PACK : "scopes"
    LR_AUDIT_KIND ||--o{ LR_AUDIT_EVENT : "classifies"
    LR_AUDIT_REASON ||--o{ LR_AUDIT_EVENT : "justifies"
    LR_AUDIT_REASON }o--o{ LR_AUDIT_KIND : "accepted by"
    POS_CONFIG ||--o{ LR_AUDIT_EVENT : "originates"
    POS_SESSION ||--o{ LR_AUDIT_EVENT : "originates"
    POS_ORDER ||--o{ LR_AUDIT_EVENT : "originates"
    HR_EMPLOYEE ||--o{ LR_AUDIT_EVENT : "actor / approver"

    LR_AUDIT_KIND {
        char code
        char name
        selection severity
        boolean needs_money
        boolean requires_reason
        boolean requires_approver
        int sequence
    }
    LR_AUDIT_REASON {
        char code
        char name
        boolean requires_approver
        boolean requires_note
    }
    LR_AUDIT_EVENT {
        char name
        datetime occurred_at
        money amount
        char hash_prev
        char hash_self
        date retention_until
        text prev_value
        text new_value
    }
    LR_AUDIT_PACK {
        date date_from
        date date_to
        selection state
        int event_count
        char head_hash
        binary zip_file
        char sha256
    }
```

---

## 3. The catalog

### 3.1 `lr.audit.kind` — what can happen

`LrAuditKind` (`extra-addons/la_recaida_audit/models/lr_audit_kind.py`) is a small policy table. Its
flags drive the compliance computation on every event, so a catalog change retroactively changes how
historical events are judged.

| Field | Meaning |
|---|---|
| `code` | Stable machine code used by every producer (`void`, `comp`, `pin_failed`, …). Unique per company. |
| `name` | Translated human label. |
| `severity` | `info` / `warn` / `critical`. Copied onto the event as a *stored related* field and indexed, because reports and dashboards aggregate on it. `critical` = "the owner must look at this before closing the day". |
| `needs_money` | The kind can carry an amount (void, discount, tip, drawer difference). Drives the *Tasa por mesero* pivot domain. |
| `requires_reason` | Default `True`. An event with no reason (and no `reason_note`) is flagged non-compliant. |
| `requires_approver` | A second, different employee must authorise. Enforces separation of duties. |
| `sequence`, `active` | Ordering and soft-retirement. |
| `company_id` | Required. The catalog is per-company. |

**Constraints**

* `models.Constraint("UNIQUE (code, company_id)", "El código del tipo de evento ya existe en esta compañía.")`
  — no duplicate codes inside a company.
* ACL: `group_lr_audit_viewer` reads, `group_lr_audit_manager` gets full CRUD
  (`security/ir.access.csv`).

**Seeded kinds** (`data/lr_audit_kind_data.xml`, `noupdate="1"` so upgrades never overwrite local
tuning). 32 kinds, grouped by severity:

| Severity | Codes |
|---|---|
| `info` | `void`, `table_transfer`, `transfer_server`, `check_split`, `check_merge`, `undo_split`, `move_item`, `split_item`, `cash_in`, `deposit_registered` |
| `warn` | `discount_override`, `price_override`, `abandoned_order`, `preset_override`, `cash_out`, `no_sale`, `drawer_override`, `tip_edited`, `pin_failed`, `offline_sync_late`, `offline_clock_skew` |
| `critical` | `void_after_payment`, `line_deleted_sent`, `refund_override`, `comp`, `cancel_order`, `drawer_difference`, `tip_removed`, `permission_change`, `offline_duplicate` |

The most consequential entries:

* **`void_after_payment`** — the gap most POS systems do not separate from a pre-payment void. The
  producer escalates `void` → `void_after_payment` when the source order is already paid
  (see [pos_audit_integration_operation_events.md](pos_audit_integration/pos_audit_integration_operation_events.md)).
  Requires approver and money.
* **`drawer_difference`** — surplus/shortage at session or drawer close. Critical, requires approver.
* **`offline_duplicate`** — a repeated `pos.order.uuid`, i.e. a probable double charge after a queue
  retry. Critical, requires approver.
* **`pin_failed`** — a supervisor PIN that matched nobody. `requires_reason = False` because the POS
  cannot always supply one; the note is filled by the caller.

### 3.2 `lr.audit.reason` — why it was allowed

`LrAuditReason` (`lr_audit_reason.py`) is the typed reason catalog. It is what makes the ledger
queryable instead of a wall of free text.

| Field | Meaning |
|---|---|
| `code`, `name` | Identifier and translated label. |
| `kind_ids` | Many2many of the kinds that accept this reason (`lr_audit_reason_kind_rel`). **Empty means "applies to any kind".** |
| `requires_approver` | Default `True`; an event with this reason needs a distinct approver even if the kind does not demand one. |
| `requires_note` | Asks for free text in addition to the typed reason. |

Constraint: `UNIQUE (code, company_id)`. ACL: same pattern as kinds, plus read access for
`group_lr_audit_external`.

Seeded reasons (`data/lr_audit_reason_data.xml`): `error_captura`, `agotado_86`,
`cortesia_autorizada` (note required), `cliente_inconforme`, `producto_danado`, `error_cocina`,
`prueba_calidad` (note required), `cancelacion_fiscal` (note required). Each is scoped to the kinds
that make sense for it — e.g. `cortesia_autorizada` links only to `comp` and `discount_override`.

### 3.3 Resolution: `search_kind`

```python
@api.model
def search_kind(self, code, company=None):
    company = company or self.env.company
    return self.env["lr.audit.kind"].sudo().search(
        [("code", "=", code), ("company_id", "in", [company.id, False])], limit=1
    )
```

The `company_id in [company.id, False]` clause lets a kind be either company-specific or global, and
`limit=1` guarantees the producer never raises `Expected singleton`-style failures if the catalog was
duplicated. `sudo()` is used so that a POS user without catalog read rights can still resolve a code.

---

## 4. The ledger: `lr.audit.event`

### 4.1 Field groups

`LrAuditEvent` (`lr_audit_event.py`) is ordered `occurred_at desc, id desc`. Its fields fall into five
families:

**Identity & classification**

| Field | Notes |
|---|---|
| `name` | `AUD/%(year)s/000001` from sequence `lr.audit.event` (`data/ir_sequence_data.xml`). `readonly`, `copy=False`. |
| `kind_id` | Required, indexed. |
| `severity` | `related="kind_id.severity"`, `store=True`, indexed — so list filters and `_read_group` work without a join. |
| `occurred_at` | **When the fact happened, not when it was recorded.** `_lr_log()` callers pass the source operation's timestamp. |
| `company_id`, `currency_id` | Required, from the environment company. |

**Actors**

`user_id` (system user, default `env.user`), `employee_id` (the person who did it),
`approver_id` (the person who authorised it, `ondelete="set null"`).

**Context** — `session_id`, `config_id`, `order_id`, `line_id`, `payment_id`, `table_id`, all
`ondelete="set null"` so the evidence survives deletion of the operational row it describes. This is
the whole point: the audit row outlives the order.

**Content** — `amount` (`Monetary`, zero when the kind carries no money), `reason_id`, `reason_note`,
`prev_value` / `new_value` (JSON text snapshots), `origin` (terminal or IP, when the server knows it —
the producers use `"pos"` and `"session_close"`).

**Evidence** — `hash_prev`, `hash_self` (both `size=64`, readonly, not copied), `retention_until`,
and the two computed compliance booleans.

### 4.2 Compliance: `_compute_is_compliant`

```python
@api.depends("kind_id", "reason_id", "reason_note", "approver_id", "employee_id")
def _compute_is_compliant(self):
    ...
```

Per event:

* `has_reason` — true if a typed `reason_id` exists, **or** a non-blank `reason_note` exists, **or**
  the kind does not require a reason.
* `needs_approver` — true if `kind.requires_approver` **or** the chosen reason's
  `requires_approver`.
* `has_approver` — requires `approver_id` **and** `employee_id` **and**
  `approver_id != employee_id`. Self-approval is never compliant.
* `missing_approver = needs_approver and not has_approver`
* `is_compliant = has_reason and not missing_approver`

Because the computation depends on `kind_id`, patching `requires_approver` on a kind immediately
changes the compliance verdict of every historical event of that kind. That is intentional: the
catalog is the policy, the events are the facts.

### 4.3 Immutability and retention

```python
def write(self, vals):
    raise AccessError(self.env._("Un evento de auditoría no se modifica ni se corrige."))

def unlink(self):
    raise AccessError(self.env._("Un evento de auditoría no se borra: es evidencia del negocio."))
```

The guard is at the ORM level, so it applies to `sudo()` callers, RPC, server actions and the XML
data loader alike. The single internal exception is `_lr_seal()`, which calls
`models.Model.write(event, {...})` — the *base* implementation — to stamp the two hash columns while
bypassing the override.

Layout mirrors this: the list and form views are declared with `create="false" edit="false"
delete="false"` (`views/lr_audit_event_views.xml`), and the ACL gives even
`group_lr_audit_manager` only `r` on `lr.audit.event` (a broad company-scoped rule grants `crud`, so
the ORM guard — not the ACL — is the authoritative barrier).

**Retention.** `create()` computes `retention_until = occurred_at + relativedelta(years=N)`, where
`N` comes from `pos.config.lr_audit_retention_years` and is floored at `MIN_RETENTION_YEARS = 5`.
`pos.config` additionally enforces a SQL `CHECK(lr_audit_retention_years >= 5)` and a Python
constraint — see [audit_company_configuration.md](audit_company_configuration.md). An explicit
`retention_until` passed by a caller is honoured as-is.

### 4.4 The hash chain

**Canonical payload.** `_lr_payload()` builds a deterministic `|`-joined string from the stable,
non-volatile fields only:

```
name | kind.code | occurred_at(iso) | user_id | employee_id | approver_id |
session_id | order_id | reason_id | amount(2dp) | reason_note(newlines → spaces)
```

Note what is deliberately **excluded**: `config_id`, `table_id`, `line_id`, `payment_id`, hashes,
timestamps of creation. The payload must be reproducible years later from the stored row, so only
fields with a stable representation are used. `amount` is formatted through
`currency_id.round(...)` with 2 decimals and `reason_note` has newlines replaced, so formatting drift
cannot produce a false mismatch.

**Sealing.** `_lr_seal()` runs once per record right after `super().create()`:

```mermaid
sequenceDiagram
    autonumber
    participant P as Producer (e.g. lr.pos.operation)
    participant E as lr.audit.event
    participant C as res.company
    participant H as hashlib

    P->>E: _lr_log("void_after_payment", ...)
    E->>E: search_kind() resolves lr.audit.kind
    E->>E: create(vals) - defaults, retention_until
    E->>E: _lr_seal()
    E->>C: write lr_audit_seq = seq + 1  (row lock)
    E->>C: read lr_audit_head_hash or GENESIS_HASH
    E->>H: sha256(prev_hash + "|" + _lr_payload())
    H-->>E: digest
    E->>E: models.Model.write(hash_prev, hash_self)  (bypass guard)
    E->>C: write lr_audit_head_hash = digest
    E-->>P: sealed event recordset
```

The ordering is the concurrency control. Writing `lr_audit_seq` **before** reading the head hash
takes a row-level lock on the company row, so two concurrent sealers serialise on that UPDATE rather
than on hand-written `SELECT FOR UPDATE`. This is the ORM-only substitute for explicit SQL
(invariant *I20* in this repository's design notes). `GENESIS_HASH = "0" * 64` anchors the first
event of a company.

**Verification.** `_lr_verify(domain)` recomputes the chain in `id` order:

* The first event in the domain contributes its own `hash_prev` as the anchor, so a monthly report
  does not fail merely for not starting at genesis.
* Every subsequent event must satisfy **both** `event.hash_prev == expected_prev` **and**
  `event.hash_self == sha256(hash_prev + "|" + payload)`. A deleted middle row breaks the first
  condition for its successor.
* Returns `{"ok", "count", "head_hash", "first_bad_id"}`. `ok` is true for an empty set, with the
  genesis hash as head.

### 4.5 Logging API

**`_lr_log(kind_code, **vals)`** — the only supported way to write an event.

```mermaid
flowchart TD
    A["_lr_log(kind_code, **vals)"] --> B{"search_kind(kind_code)"}
    B -- "not found" --> C["return self.browse() - fail open"]
    B -- "found" --> D["vals.kind_id = kind.id"]
    D --> E["defaults: company_id, occurred_at, user_id, currency_id"]
    E --> F["self.sudo().create(vals)"]
    F --> G["_lr_seal() stamps hash chain"]
    G --> H["return event recordset"]
```

Key behaviours:

* **Fail-open.** A missing kind silently yields an empty recordset. `create()` is executed with
  `sudo()` so POS users need no write rights on `lr.audit.event`.
* **`occurred_at` is caller-supplied when available.** Producers pass the timestamp of the underlying
  fact (`operation.create_date`). Falling back to `Datetime.now()` is only for facts that happen at
  the moment of the call.
* **`retention_until` is derived from the POS config**, so the same event kind can be retained longer
  in a branch with a stricter policy.

`_lr_log` never validates permissions and never raises on a bad catalog: those responsibilities live
in the producers and in `la_recaida_pos_ops` / `la_recaida_employees`.

---

## 5. Evidence packs: `lr.audit.pack`

`LrAuditPack` (`lr_audit_pack.py`) turns a date range into a portable, verifiable artefact. Sequence
`lr.audit.pack` produces names like `EVI/2026/0001`.

| State | Meaning |
|---|---|
| `draft` | Created, nothing generated yet. |
| `generated` | ZIP built and stored as an attachment; `sha256` of the ZIP recorded. |
| `verified` | The chain was re-checked and `_lr_verify` returned `ok`. |
| `failed` | The chain did **not** reconcile — the pack must not be delivered. |

Domain: `company_id` + `occurred_at` in `[date_from 00:00, date_to + 1 day)` + optional `config_id`.
The end boundary is exclusive, so the whole `date_to` day is included.

### 5.1 Generate → verify → download

```mermaid
flowchart LR
    G["action_generate()"] --> DOM["_lr_domain()"]
    DOM --> Q["search events by id asc"]
    DOM --> V1["_lr_verify(domain)"]
    Q --> CSV["eventos.csv, semicolon-delimited, utf-8-sig"]
    V1 --> MAN["manifiesto.json"]
    CSV --> ZIP["ZIP_DEFLATED bundle"]
    MAN --> ZIP
    ZIP --> READ["LEEME.txt - integrity instructions"]
    READ --> ST["state=generated, sha256, head_hash, event_count"]
    ST --> V["action_verify() re-runs _lr_verify"]
    V -- "ok" --> OK["state=verified"]
    V -- "mismatch" --> BAD["state=failed + sticky danger notification with first_bad_id"]
    OK --> DL["action_download() -> /web/content/.../zip_file?download=true"]
```

* `action_generate()` validates `date_to >= date_from` (else `UserError`), writes both the CSV rows
  and the verification result of the *same* range into one bundle. The manifest declares
  `"format": "la_recaida.audit.pack.v1"`, the event count, `chain_ok`, `head_hash` and the genesis
  constant.
* `action_verify()` requires an existing ZIP; it re-runs `_lr_verify` and, on failure, returns a
  `display_notification` client action that names the first bad event id and tells the operator
  **not to deliver the pack**.
* `action_download()` returns an `ir.actions.act_url` pointing at the binary attachment.

**CSV injection defence.** `_lr_csv_cell(value)` prefixes `'` to any string starting with `=`, `+`,
`-` or `@`. Free-text fields (`reason_note`, employee names, order references) come from POS input,
so they are neutralised before being written to a file an auditor will open in a spreadsheet. The
same helper is reused by the report CSV in `lr_audit_report.py`
(see [audit_review_reporting_and_dashboard_audit_report.md](audit_review_reporting_and_dashboard/audit_review_reporting_and_dashboard_audit_report.md)).

**Columns of `eventos.csv`:** Evento, Fecha, Tipo, Severidad, Usuario, Empleado, Autorizado por,
Cuenta, Motivo, Nota, Importe, Moneda, Cumple, Hash previo, Hash. The two hash columns are what allow
an external auditor to re-derive the chain by hand.

---

## 6. Consumers of the ledger

| Consumer | Reads | Page |
|---|---|---|
| `lr.audit.dashboard` | `_read_group` over events for sales/void/comp KPIs, top kinds, employees | [audit_review_reporting_and_dashboard_dashboard.md](audit_review_reporting_and_dashboard/audit_review_reporting_and_dashboard_dashboard.md) |
| `lr.audit.report` | Per-employee aggregation by `kind_id.code` (voids, discounts, comps, drawer) + `missing_approver` | [audit_review_reporting_and_dashboard_audit_report.md](audit_review_reporting_and_dashboard/audit_review_reporting_and_dashboard_audit_report.md) |
| `lr.audit.review` | `severity in (warn, critical)` events of the day, one checklist line per event | [audit_review_reporting_and_dashboard_daily_review.md](audit_review_reporting_and_dashboard/audit_review_reporting_and_dashboard_daily_review.md) |
| `pos.config.lr_audit_panel()` | Last 60 events plus grouped KPIs for the shift console | [pos_audit_integration_console_and_exports.md](pos_audit_integration/pos_audit_integration_console_and_exports.md) |
| `lr.audit.pack` | Full event rows + chain verification | this page |

Consumers classify events **by `kind_id.code`**, never by name or id — e.g. the dashboard sums
`void` / `void_after_payment` / `line_deleted_sent` into `voids_amount` and `comp` into
`comps_amount`. Renaming a kind is therefore safe; **changing a `code` is a breaking change** across
the whole add-on.

---

## 7. Security model

Groups are declared in `extra-addons/la_recaida_audit/security/la_recaida_audit_security.xml`:

| Group | Implies | Effect |
|---|---|---|
| `group_lr_audit_viewer` | `point_of_sale.group_pos_user` | Reads the catalog, events, packs, reviews. |
| `group_lr_audit_manager` | `group_lr_audit_viewer` | Full CRUD on catalog, packs, reviews, dashboard. |
| `group_lr_audit_external` | `base.group_user` | Read-only auditor profile. |
| `point_of_sale.group_pos_manager` | gains `group_lr_audit_viewer` | A shift supervisor automatically sees their own shift's audit. |

`security/ir.access.csv` layers group ACLs on top of broad company-scoped rules
(`[('company_id', 'in', company_ids)]`). Because those rules grant `crud` on `lr.audit.event`, the
ORM guard remains the real enforcement point — see §4.3. Field-level secrecy is maintained by
construction: no PIN, PIN hash or credential is ever written to the ledger.

---

## 8. Extension guide

**Adding a new event kind**

1. Append a `<record id="kind_…" model="lr.audit.kind">` to `data/lr_audit_kind_data.xml` with a
   unique `code`, a `severity`, and the correct `needs_money` / `requires_reason` /
   `requires_approver` flags.
2. Emit it from a producer via `self.env["lr.audit.event"]._lr_log("<code>", ...)`.
3. If dashboards or reports must aggregate it, add the code to the relevant code tuples in
   `lr_audit_report.py` / `lr_audit_dashboard.py` / `pos_config.py` — they whitelist codes.

Because `noupdate="1"` is set on the data file, new records are installed but existing ones are not
overwritten on upgrade. Manual edits made by a customer survive upgrades.

**Adding a reason** — append a `lr.audit.reason` record and link the accepting kinds with
`Command.link(ref('kind_…'))`; leave `kind_ids` empty to allow it everywhere.

**Retroactive policy change** — flipping `requires_approver` on an existing kind re-evaluates
`is_compliant` for all its historical events (§4.2). Do this deliberately: the hash payload includes
`kind.code` but **not** the kind's flags, so the chain stays valid while the compliance verdict
changes.

---

## 9. Invariants and failure modes

| Invariant | Where enforced | Failure mode if violated |
|---|---|---|
| Events are never edited or deleted | `LrAuditEvent.write` / `unlink` raise `AccessError` | A correction must be modelled as a new event |
| The chain is continuous per company | `_lr_seal()` + `res.company.lr_audit_head_hash` | `_lr_verify` reports `first_bad_id`; packs move to `failed` |
| Concurrent sealing cannot fork the chain | `lr_audit_seq` write acts as the row lock | Two events would share a `hash_prev` and verification would fail |
| A missing catalog entry never breaks a sale | `_lr_log()` returns `self.browse()` | Producer continues silently |
| Verification of a sub-range is meaningful | First event of the domain anchors its own `hash_prev` | Monthly verification works without genesis |
| `code` is unique per company | `_code_company_uniq` SQL constraint on kinds and reasons | `search_kind(limit=1)` would resolve non-deterministically |
| Retention is at least 5 years | `MIN_RETENTION_YEARS` in `create()`, `pos.config` constraint + SQL `CHECK` | Fails at config write time, not at event write time |
| Approver is always a different person | `_compute_is_compliant` compares `approver_id` to `employee_id` | Event is flagged `missing_approver` |
| CSV cells cannot execute as formulas | `_lr_csv_cell()` prefix guard | Spreadsheet formula injection from POS free text |

---

## 10. Related documentation

* Parent page — [la_recaida_audit_addon.md](../la_recaida_audit_addon.md)
* Producers — [pos_audit_integration.md](pos_audit_integration.md) and its children
  ([operation events](pos_audit_integration/pos_audit_integration_operation_events.md),
  [console and exports](pos_audit_integration/pos_audit_integration_console_and_exports.md),
  [order and tip forensics](pos_audit_integration/pos_audit_integration_order_and_tip_forensics.md))
* Consumers — [audit_review_reporting_and_dashboard.md](audit_review_reporting_and_dashboard.md)
* Configuration, groups and sequences — [audit_company_configuration.md](audit_company_configuration.md)
* Frontend surfaces — [audit_frontend_assets.md](audit_frontend_assets.md)
* Generic Odoo-level change tracking (the `auditlog` add-on, a separate mechanism that records
  field-level diffs on ordinary models) — [auditlog_addon.md](../auditlog_addon.md)
* Operational context for the recurring jobs that scan the ledger
  (`cron_lr_audit_review`, `cron_lr_audit_offline_scan`, `cron_lr_audit_delivery` in
  `extra-addons/la_recaida_audit/data/ir_cron_data.xml`) —
  [odoo_operations_and_data_scripts.md](../../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts.md)
