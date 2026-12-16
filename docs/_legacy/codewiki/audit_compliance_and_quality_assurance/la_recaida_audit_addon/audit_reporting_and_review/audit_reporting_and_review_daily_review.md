# Audit Reporting and Review — Daily Review

## Introduction

The **daily review** sub-module (`lr.audit.review` + `lr.audit.review.line`) turns the
`warn`/`critical` findings that the audit subsystem captured during a service day into a
**per-POS checklist** that a manager (*encargado*) or the owner works through the following
morning. It is the human follow-up step of the audit loop: the events are already immutable
and hash-chained evidence (see [audit taxonomy and events](../audit_taxonomy_and_events.md)),
and the daily review is where a responsible person confirms, one by one, that each exception
was either handled or is justified with a note.

Core properties:

| Property | Behaviour |
|---|---|
| Scope | One review per (day, `pos.config`) — enforced by `UNIQUE(date, config_id)` |
| Origin | Created automatically by a daily cron for every POS with `lr_audit_review_required` |
| Content | Only events with `severity in ('warn','critical')` not already in another review |
| Effect on operations | **None** — never blocks the POS, the sale, the cash close or the session |
| Evidence | Header records who confirmed it, when, and the free-text conclusion |

Files involved:

- `extra-addons/la_recaida_audit/models/lr_audit_review.py` — `LrAuditReview`, `LrAuditReviewLine`
- `extra-addons/la_recaida_audit/views/review_views.xml` — list / form / search / action
- `extra-addons/la_recaida_audit/data/ir_cron_data.xml` — `cron_lr_audit_review`
- `extra-addons/la_recaida_audit/data/ir_sequence_data.xml` — sequence `lr.audit.review` (`REV/%(year)s/`)
- `extra-addons/la_recaida_audit/security/ir.access.csv` — model access for the three audit groups

---

## Position in the audit add-on

```mermaid
flowchart TD
    subgraph capture["Operational capture (POS)"]
        ORD["pos.order / pos.order.line"]
        SES["pos.session close"]
        OPR["lr.pos.operation"]
        PIN["hr.employee PIN approval"]
    end

    taxonomy["lr.audit.event<br/>+ lr.audit.kind / lr.audit.reason"]

    subgraph review["Daily review (this module)"]
        REV["lr.audit.review<br/>header + state"]
        LINE["lr.audit.review.line<br/>checklist row"]
    end

    subgraph consume["Consumers"]
        RPT["lr.audit.report<br/>CSV / PDF delivery"]
        PACK["lr.audit.pack<br/>evidence ZIP"]
        DASH["lr.audit.dashboard<br/>reviews_pending / reviews_done"]
    end

    CFG["pos.config<br/>lr_audit_review_required"]
    CRON["ir.cron cron_lr_audit_review<br/>daily 11:00"]

    ORD --> taxonomy
    SES --> taxonomy
    OPR --> taxonomy
    PIN --> taxonomy

    taxonomy -->|"severity warn / critical"| REV
    REV --> LINE
    CFG --> CRON
    CRON --> REV
    REV --> DASH
    taxonomy --> RPT
    taxonomy --> PACK
```

The review consumes only `lr.audit.event`, so it is additive: it never writes back into the
event, the order, the session or the operation tables. Related pages:
[operational capture](../pos_audit_operational_capture.md),
[audit reports](audit_reporting_and_review_reports.md),
[evidence pack](audit_reporting_and_review_evidence_pack.md),
[dashboard](audit_reporting_and_review_dashboard.md).

---

## Data model

```mermaid
erDiagram
    LR_AUDIT_REVIEW ||--o{ LR_AUDIT_REVIEW_LINE : "line_ids"
    LR_AUDIT_EVENT ||--o{ LR_AUDIT_REVIEW_LINE : "event_id"
    POS_CONFIG ||--o{ LR_AUDIT_REVIEW : "config_id"
    RES_COMPANY ||--o{ LR_AUDIT_REVIEW : "company_id"
    LR_AUDIT_KIND ||--o{ LR_AUDIT_REVIEW_LINE : "related kind_id"
    HR_EMPLOYEE ||--o{ LR_AUDIT_REVIEW : "reviewer_id"
    RES_USERS ||--o{ LR_AUDIT_REVIEW : "user_id"
```

### `lr.audit.review` (header)

| Field | Type | Notes |
|---|---|---|
| `name` | Char, required | From sequence `lr.audit.review`, e.g. `REV/2025/0042` |
| `date` | Date, required, indexed | The **service day reviewed** (default: today) |
| `config_id` | Many2one `pos.config`, required, `ondelete=cascade` | The POS the day belongs to |
| `company_id` | Many2one, related `config_id.company_id`, stored, indexed | Enables multi-company record rules |
| `state` | Selection `draft` ("Pendiente") / `done` ("Revisada"), indexed | Statusbar field in the form |
| `user_id` | Many2one `res.users`, readonly | User who created/will confirm; defaults to `env.user` |
| `reviewer_id` | Many2one `hr.employee` | Written on confirmation from `env.user.employee_id` |
| `reviewed_at` | Datetime, readonly | Set on confirm, cleared on reopen |
| `note` | Text | Free-text conclusion of the day |
| `line_ids` | One2many `lr.audit.review.line` | The checklist |
| `line_count` / `pending_count` | Integer, computed (`_compute_counts`) | Depends on `line_ids.handled` |

Constraint: `_date_config_unique` → `UNIQUE(date, config_id)`
("Ya existe una revisión para ese día y punto de venta.").

### `lr.audit.review.line` (checklist row)

Every business column is a **`related` field over `event_id`**, i.e. the checklist is a
read-only mirror of the evidence; only two fields are editable on the row:

| Field | Type | Notes |
|---|---|---|
| `review_id` | Many2one `lr.audit.review`, required, `ondelete=cascade`, indexed | Parent |
| `event_id` | Many2one `lr.audit.event`, required, `ondelete=restrict`, indexed | The evidence; `restrict` guarantees a reviewed event can never be deleted |
| `occurred_at` | Datetime, related, **stored** | Sorting key (`_order = "occurred_at, id"`) |
| `kind_id`, `employee_id`, `approver_id`, `severity`, `amount`, `currency_id` | related | Read-only evidence columns |
| `reason` | Text, related to `event_id.reason_note` | "Motivo registrado" |
| **`handled`** | Boolean ("Revisada") | Editable — the manager's tick |
| **`note`** | Text ("Observación") | Editable — justification when not handled |

Constraint: `_event_review_unique` → `UNIQUE(review_id, event_id)`.

---

## Lifecycle of a review

```mermaid
stateDiagram-v2
    [*] --> draft: cron creates header
    draft --> draft: action_load_exceptions (pull warn/critical events)
    draft --> done: action_confirm (every line handled or justified)
    done --> draft: action_reopen
    done --> [*]
```

### `_cron_generate_reviews()` — automatic generation

Registered in `extra-addons/la_recaida_audit/data/ir_cron_data.xml` as
`cron_lr_audit_review`, running **once a day** with `nextcall` pinned at 11:00 local
server time, code `model._cron_generate_reviews()`.

```mermaid
sequenceDiagram
    participant Cron as ir.cron (daily)
    participant Rev as lr.audit.review
    participant Cfg as pos.config
    participant Ev as lr.audit.event
    participant Line as lr.audit.review.line

    Cron->>Rev: _cron_generate_reviews()
    Rev->>Rev: yesterday = context_today - 1 day
    Rev->>Cfg: search(lr_audit_review_required = True, company in env.companies)
    loop each POS config
        Rev->>Rev: search(date = yesterday, config_id = config)
        alt review exists
            Rev->>Rev: reuse it
        else no review
            Rev->>Rev: create(name REV/…, date=yesterday, config_id)
        end
        alt review has no lines
            Rev->>Ev: _lr_pending_events()
            Rev->>Line: create(review_id, event_id) bulk
        end
    end
    Rev-->>Cron: recordset of touched reviews
```

Key behaviours:

- **Idempotent.** Re-running the cron on the same day finds the existing `(date, config_id)`
  pair and only refills the checklist if it is still empty. The `UNIQUE(date, config_id)`
  constraint is the last line of defence against a concurrent double creation.
- **Company aware.** Only POS whose `company_id` is in `env.companies` are processed, and the
  date is resolved with `fields.Date.context_today(self)`.
- **Opt-in per POS.** Controlled by `pos.config.lr_audit_review_required` (default `True`).
  See [company audit settings](../company_audit_settings.md) for the other policy fields on
  the same model.
- **No side effects.** The docstring states it explicitly: *"No escribe en el POS ni bloquea
  nada: solo arma el checklist que el encargado o el dueño revisan por la mañana."*

### Event selection — `_lr_pending_events()`

```python
used = ReviewLine.search([("event_id", "!=", False)]).event_id.ids
domain = [
    ("company_id", "=", self.company_id.id),
    ("config_id", "=", self.config_id.id),
    ("occurred_at", ">=", start),
    ("occurred_at", "<=", end),
    ("severity", "in", ("warn", "critical")),
    ("id", "not in", used),
]
```

- `start`/`end` come from `_lr_bounds()`: `datetime.combine(self.date, time.min)` to
  `time.max`, i.e. a full inclusive day.
- Severity is the **stored related** `severity` of `lr.audit.event`, itself derived from
  `kind_id.severity`, so the filter is a plain indexed column comparison.
- `used` is a **global** exclusion: an event that already lives in *any* review line (of any
  day or POS) is skipped. This makes every event belong to at most one checklist and turns
  the operation into a consume-once queue.
- The lookup runs with `sudo()` so a manager who is allowed to manage reviews does not need
  read access on every `lr.audit.event` record through a restrictive rule.

> **Operational note.** Late-arriving evidence (an order that was queued offline and synced
> after the cron ran) will not be pulled automatically if the review already has lines; the
> manager presses **"Cargar excepciones"** in the form to top up the checklist. The offline
> scan cron (`cron_lr_audit_offline_scan`) is what ultimately produces those late events —
> see [audit reports](audit_reporting_and_review_reports.md) for the offline analysis.

### `action_load_exceptions()`

Refuses to run on a closed review (`UserError`: *"Una revisión cerrada no se puede
recargar."*), then bulk-creates one line per pending event. Because the form is also
`create="false"` and the checklist list is `create="false" delete="false"`, the only way
rows appear is through this action.

### `action_confirm()`

```mermaid
flowchart TD
    A["action_confirm()"] --> B{"state == done?"}
    B -- yes --> Z["return True (no-op)"]
    B -- no --> C{"line_ids empty?"}
    C -- yes --> D["write state=done, reviewed_at=now,<br/>reviewer_id = user.employee_id,<br/>note = note or 'Día sin excepciones.'"]
    D --> Z
    C -- no --> E["unchecked = lines where<br/>not handled AND not line.note<br/>AND not review.note"]
    E --> F{"unchecked?"}
    F -- yes --> G["UserError:<br/>'Faltan N excepciones por marcar o justificar.'"]
    F -- no --> H["write state=done,<br/>reviewed_at=now,<br/>reviewer_id = user.employee_id"]
    H --> Z
```

Two acceptance paths are equivalent:

1. tick `handled` on the row, **or**
2. write a justification on the row's `note`, **or**
3. write a day-level conclusion in the review's `note` (justifies every remaining row at once).

An empty day closes immediately and is stamped *"Día sin excepciones."* — the review is never
silently skipped, so the absence of a review later in a report means a real gap.

### `action_reopen()`

Returns `done` reviews to `draft` and clears `reviewed_at`, keeping `user_id`, `reviewer_id`
and `note` so the audit trail of who closed the day survives the reopen. No versioning is
stored: the reopen simply makes the checklist editable again.

---

## UI surface

Defined in `extra-addons/la_recaida_audit/views/review_views.xml`; reachable from the
**Auditoría La Recaída ▸ Revisión diaria** menu (`views/menu.xml`, sequence 3).

- **List** — `create="false"`, warning decoration on `draft`, success decoration on `done`,
  shows `line_count` / `pending_count`, `user_id`, `reviewer_id`, `reviewed_at`.
- **Form** — statusbar `state`; header buttons `action_load_exceptions` (hidden when `done`),
  `action_confirm` (hidden when `done`), `action_reopen` (hidden when `draft`); an embedded
  editable checklist list with `handled` rendered as a boolean toggle and `amount` summed.
- **Search** — date filter, `Pendientes` / `Revisadas` filters and group-by `state`,
  `config_id`, `date:day`.
- **Action** — `action_lr_audit_review` with `context {'search_default_filter_pending': 1}`,
  so the menu opens directly on the pending work queue.

---

## Security model

Access rights are declared in `extra-addons/la_recaida_audit/security/ir.access.csv` and
groups in `extra-addons/la_recaida_audit/security/la_recaida_audit_security.xml`.

| Group | `lr.audit.review` | `lr.audit.review.line` |
|---|---|---|
| `group_lr_audit_viewer` (implied by `point_of_sale.group_pos_manager`) | read | read |
| `group_lr_audit_manager` (implies viewer) | CRUD | CRUD |
| `group_lr_audit_external` | read | read |

Two global record rules tie both models to the allowed companies:

- `access_lr_audit_review_company` → `[('company_id', 'in', company_ids)]`
- `access_lr_audit_review_line_company` → `[('review_id.company_id', 'in', company_ids)]`

Because `company_id` on the review is a **stored related** field of `config_id.company_id`,
the rule is a plain column predicate and can be applied by the database.

---

## Consumers

```mermaid
flowchart LR
    REV["lr.audit.review"] --> DASH["lr.audit.dashboard.lr_dashboard()"]
    DASH --> KPI["kpis.reviews_pending<br/>kpis.reviews_done"]
    REV --> MENU["Menu: Revisión diaria<br/>search_default_filter_pending"]
```

`lr.audit.dashboard.lr_dashboard()` (see
[dashboard](audit_reporting_and_review_dashboard.md)) reads the review table for the
company from `start_date` onwards and exposes two KPIs:

- `reviews_pending` — reviews still in `draft`
- `reviews_done` — reviews already confirmed

That is the only programmatic consumer inside the add-on: the CSV/PDF summary and the
evidence pack work directly from `lr.audit.event` and do **not** read the reviews, so a
report can still be produced for a day whose review was never closed. The QA suite entry
points (`qa/package.json`) live in [qa and audit](../../qa_and_audit.md).

---

## Implementation notes and caveats

1. **Day window is a naive datetime range.** `_lr_bounds()` builds `datetime.combine(date,
   time.min … time.max)` from a *local* `date` but compares it against the naive UTC
   `occurred_at` column. In a non-UTC timezone the checklist can therefore include events
   from the tail of the previous local day and miss the last hours of the reviewed day. The
   bounds are the single place to change if the window must follow the restaurant's local
   midnight.
2. **The `used` scan is table-wide.** `_lr_pending_events()` materialises every event id that
   appears in any review line before filtering. Correct but O(all reviews) per call; if the
   table grows, restrict the scan by company or date first.
3. **Manual top-up is required for late events.** The cron only fills an *empty* checklist,
   and `action_load_exceptions()` raises on `done` reviews — so late evidence must be added
   before confirming, or the review reopened first.
4. **`event_id` is `ondelete="restrict"`.** Since `lr.audit.event` already forbids `unlink`,
   this is a double guarantee that reviewed evidence cannot disappear.
5. **Reviewer identity falls back to `False`.** `reviewer_id` is taken from
   `env.user.employee_id`; a manager user without a linked employee yields an empty
   `reviewer_id` even though `user_id` and `reviewed_at` still record the action.
6. **No writes to the operation.** Consistent with the add-on's "audit never blocks" rule, the
   review is a pure observation record; nothing in `pos.order`, `pos.session` or
   `lr.pos.operation` reads `lr.audit.review` to gate behaviour.
