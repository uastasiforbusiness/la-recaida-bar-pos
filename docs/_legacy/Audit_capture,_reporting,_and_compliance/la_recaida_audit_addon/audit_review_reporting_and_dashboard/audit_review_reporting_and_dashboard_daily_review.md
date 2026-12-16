# Daily Exception Review (`lr.audit.review` / `lr.audit.review.line`)

The **daily review** module turns the immutable audit events produced during a service day into a
short, human-checked checklist that the *encargado* (shift manager) or the owner signs off the next
morning. It is the "management desk" half of the audit addon: the events are written automatically
by the POS ([Pos audit integration](../pos_audit_integration.md)), the numbers are aggregated by
the [audit report](audit_review_reporting_and_dashboard_audit_report.md) and the
[dashboard](audit_review_reporting_and_dashboard_dashboard.md), and this module is where a person
explicitly declares *"yes, I saw that exception; here is why it is acceptable"*.

The single most important behavioural rule of this module is that **it never blocks the till**: no
field, button, cron or constraint here writes to a `pos.session`, prevents a payment or delays a
cash close. It is a post-hoc control artefact (an accountability trail), not a gate on operations.

---

## 1. Where it sits

```mermaid
flowchart TD
    subgraph capture["Capture layer"]
        EV["lr.audit.event<br/>(immutable, hash-chained)"]
        CFG["pos.config<br/>lr_audit_review_required"]
    end

    subgraph review["Daily review layer (this module)"]
        REV["lr.audit.review<br/>day + POS header"]
        LINE["lr.audit.review.line<br/>one row per exception"]
    end

    subgraph consume["Consumption layer"]
        DASH["lr.audit.dashboard<br/>reviews_pending / reviews_done KPI"]
        RPT["lr.audit.report<br/>PDF / CSV / e-mailed summary"]
        USER["Encargado / dueño<br/>form view checklist"]
    end

    CRON["ir.cron<br/>cron_lr_audit_review"]
    SEQ["ir.sequence<br/>lr.audit.review (REV/YYYY/NNNN)"]

    EV --> LINE
    CFG --> CRON
    CRON --> REV
    REV --> LINE
    SEQ --> REV
    REV --> USER
    LINE --> USER
    REV --> DASH
    REV --> RPT
```

| Concern | Owner | Link |
| --- | --- | --- |
| Source of the exceptions | `lr.audit.event` | [Audit catalog and events](../audit_catalog_and_events.md) |
| Who writes the exceptions | POS patches, cash drawer, orders | [Pos audit integration](../pos_audit_integration.md) |
| Per-POS policy flags (`lr_audit_review_required`, retention) | `pos.config` | [Pos audit integration](../pos_audit_integration.md) |
| Aggregated figures for the same period | `lr.audit.report` | [Audit report](audit_review_reporting_and_dashboard_audit_report.md) |
| Pending/closed review counters | `lr.audit.dashboard` | [Dashboard](audit_review_reporting_and_dashboard_dashboard.md) |
| Groups, record rules, menu entries | `security/`, `views/` | [Audit company configuration](../audit_company_configuration.md) |

---

## 2. Data model

Two models, both in `extra-addons/la_recaida_audit/models/lr_audit_review.py`:

```mermaid
erDiagram
    LR_AUDIT_REVIEW ||--o{ LR_AUDIT_REVIEW_LINE : "line_ids"
    LR_AUDIT_EVENT ||--o| LR_AUDIT_REVIEW_LINE : "event_id (restrict)"
    POS_CONFIG ||--o{ LR_AUDIT_REVIEW : "config_id (cascade)"
    RES_COMPANY ||--o{ LR_AUDIT_REVIEW : "company_id (stored related)"

    LR_AUDIT_REVIEW {
        char name "REV/YYYY/NNNN, sequence"
        date date "indexed, required"
        m2o config_id "required, cascade"
        m2o company_id "related stored from config"
        selection state "draft | done"
        m2o user_id "readonly, default env.user"
        m2o reviewer_id "hr.employee of the reviewer"
        datetime reviewed_at "readonly"
        text note "conclusion"
    }

    LR_AUDIT_REVIEW_LINE {
        m2o review_id "required, cascade"
        m2o event_id "required, restrict"
        datetime occurred_at "related stored from event"
        m2o kind_id "related"
        m2o employee_id "related"
        m2o approver_id "related"
        selection severity "related"
        monetary amount "related + currency_id"
        text reason "related reason_note"
        boolean handled "reviewed checkbox"
        text note "justification"
    }
```

### 2.1 `lr.audit.review` — the day/POS header

| Field | Notes |
| --- | --- |
| `name` | Autofilled from `ir.sequence` code `lr.audit.review` (`REV/%(year)s/` + 4-digit padding, defined in `data/ir_sequence_data.xml`, `noupdate=1`). Falls back to `/` if the sequence is missing. `copy=False`. |
| `date` | Required and **indexed**. Defaults to `fields.Date.context_today`, i.e. the date in the reviewer's timezone, not UTC. |
| `config_id` | Required `pos.config`, `ondelete="cascade"` — deleting a POS deletes its review history header (the events themselves are protected by `restrict`/`unlink` in `lr.audit.event`). |
| `company_id` | `related="config_id.company_id"`, **stored + indexed** so the multi-company record rule (`[('company_id', 'in', company_ids)]` in `security/ir.access.csv`) works without a join. |
| `state` | `draft` (*Pendiente*) or `done` (*Revisada*), indexed. |
| `user_id` | System user who first created the sheet; readonly, default `env.user`. |
| `reviewer_id` | `hr.employee` of whoever clicked **Confirmar** (`env.user.employee_id`). |
| `reviewed_at` | Timestamp written on confirm, cleared on reopen. |
| `note` | Free-text conclusion for the day. When the day has no exceptions it is auto-filled with *"Día sin excepciones."* |
| `line_count` / `pending_count` | Computed from `line_ids` / `line_ids.handled`. |

Constraints:

* `_date_config_unique` — `UNIQUE(date, config_id)`: **one review per POS per day**.
* `_order = "date desc, id desc"` — newest day first.

### 2.2 `lr.audit.review.line` — the checklist row

The line is a **projection of an audit event**, not a copy: `occurred_at` is a *stored* related field
(so it can be used for ordering and searching), while `kind_id`, `employee_id`, `approver_id`,
`severity`, `amount`, `currency_id` and `reason` are display-only related fields. The only two
editable columns are the ones a human fills in:

* `handled` — *Revisada* (toggle in the list).
* `note` — free-text observation justifying the exception.

Constraint `_event_review_unique` — `UNIQUE(review_id, event_id)`.

`event_id` uses `ondelete="restrict"`, which combined with the immutability of `lr.audit.event`
(`write` and `unlink` both raise `AccessError`) makes the review history a permanent derivative of
the sealed event chain.

---

## 3. Lifecycle

```mermaid
stateDiagram-v2
    [*] --> draft: cron creates sheet
    draft --> draft: action_load_exceptions
    draft --> done: action_confirm (all lines handled or justified)
    done --> draft: action_reopen
    done --> done: action_confirm (no-op)
```

### 3.1 Nightly generation (`_cron_generate_reviews`)

Registered in `data/ir_cron_data.xml` as `cron_lr_audit_review` on model `lr.audit.review`,
running **once a day**, first call scheduled at 11:00 the next day.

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
    loop each POS with the flag on
        Rev->>Rev: search(date=yesterday, config_id=config, limit 1)
        alt no sheet yet
            Rev->>Rev: create(name from sequence, date=yesterday, config_id=config)
        end
        alt sheet has no lines
            Rev->>Ev: _lr_pending_events()
            Ev-->>Rev: warn/critical events of that day, unclaimed
            Rev->>Line: create(review_id, event_id) for each
        end
    end
    Rev-->>Cron: recordset of touched reviews
```

Design notes:

* The per-POS opt-in is `pos.config.lr_audit_review_required` (default `True`), documented in the
  field help as *"no impide cerrar la caja ni cobrar"*.
* The cron is **idempotent**: it reuses an existing sheet for the same date/POS and only backfills
  lines if the sheet is still empty, so re-running it does not duplicate rows (and the DB-level
  unique constraints are the second line of defence).
* It only searches inside `self.env.companies`, so it behaves correctly under multi-company
  filtering.

### 3.2 Loading exceptions (`action_load_exceptions`)

`_lr_pending_events()` builds the candidate pool:

```python
used = ReviewLine.search([("event_id", "!=", False)]).event_id.ids
domain = [company_id = ..., config_id = ..., occurred_at within [date 00:00 .. date 23:59:59],
          severity in ("warn", "critical"), id not in used]
```

Key semantics:

* **Severity gate** — `info` events (e.g. informational PIN failures) are never loaded; only `warn`
  and `critical` need a human decision.
* **Global claim pool** — the "already used" list is computed across *all* review lines of the
  system (with `sudo`), not just the current sheet. An event therefore belongs to **exactly one
  review sheet ever**, which prevents double-checking the same exception in two different days'
  checklists and keeps the aggregate "exceptions reviewed" count honest.
* The query uses `sudo()` because the review may be loaded by a user whose ACL would otherwise hide
  other companies' lines; the write itself happens through `lr.audit.review.line.sudo().create`.
* Refuses to run on a `done` sheet: `UserError("Una revisión cerrada no se puede recargar.")`.
* Returns `True` (button-friendly).

### 3.3 Confirming (`action_confirm`)

```mermaid
flowchart TD
    A["action_confirm()"] --> B{"state == done?"}
    B -- yes --> Z["return True (idempotent)"]
    B -- no --> C{"line_ids empty?"}
    C -- yes --> D["state=done, reviewed_at=now,<br/>reviewer_id=user.employee_id,<br/>note default 'Día sin excepciones.'"]
    C -- no --> E["unchecked = lines with<br/>not handled AND no line.note AND no review.note"]
    E --> F{"unchecked non-empty?"}
    F -- yes --> G["raise UserError:<br/>'Faltan N excepciones por marcar o justificar.'"]
    F -- no --> H["state=done, reviewed_at=now,<br/>reviewer_id=user.employee_id"]
```

The gate is intentionally forgiving: a row is accepted if it is **either** ticked as handled **or**
covered by a note — and a *review-level* `note` satisfies every row at once (handy for "all voids
were authorised by the owner in the kitchen"). The count of offending rows is user-translated via
`self.env._("...%(count)s...", count=...)`.

### 3.4 Reopening (`action_reopen`)

`done → draft`, clearing `reviewed_at` and leaving every `handled`/`note` mark intact. Only
`group_lr_audit_manager` (and `base.group_system`) hold `crud` rights on the model, so reopening is a
manager action (see §5).

---

## 4. Consumption of the review

```mermaid
flowchart LR
    REV["lr.audit.review"]
    REV -->|"state == draft"| K1["dashboard KPI<br/>reviews_pending"]
    REV -->|"state == done"| K2["dashboard KPI<br/>reviews_done"]
    REV --> VIEW["form view checklist<br/>editable=list, buttons in header"]
    REV --> MENU["Auditoría La Recaída<br/>/ Revisión diaria (sequence 3)"]
```

* **Dashboard** — `lr.audit.dashboard.lr_dashboard()` searches `lr.audit.review` by company and
  `date >= start_date` and exposes `reviews_pending` / `reviews_done` in its `kpis` block. See
  [Dashboard](audit_review_reporting_and_dashboard_dashboard.md).
* **Report/PDF/CSV** — the review sheet is not part of the exported summary; the report re-derives
  per-employee exception counts straight from `lr.audit.event`. The two views are complementary: the
  review is the *signature*, the report is the *figure*. See
  [Audit report](audit_review_reporting_and_dashboard_audit_report.md).

---

## 5. UI, menu and security

Views live in `extra-addons/la_recaida_audit/views/review_views.xml`:

* **List** — `create="false"` (sheets are machine-generated), decorated `warning` while `draft` and
  `success` while `done`, showing the pending counter.
* **Form** — header buttons `action_load_exceptions` (hidden when done), `action_confirm` (hidden
  when done) and `action_reopen` (hidden while draft), plus a `statusbar`. The checklist notebook is
  `readonly="state == 'done'"` and is an inline editable list with `create="false"` /
  `delete="false"` — rows can only come from the exception loader, and the amount column shows a
  `sum`.
* **Search** — filters by date, *Pendientes*, *Revisadas*; group-by `state`, `config_id`, `date:day`.
* **Action** — `action_lr_audit_review` opens with `search_default_filter_pending`, so the manager
  lands directly on what still needs attention.

Security (`security/la_recaida_audit_security.xml` + `security/ir.access.csv`):

| Group | `lr.audit.review` | `lr.audit.review.line` |
| --- | --- | --- |
| `group_lr_audit_viewer` (implied by `point_of_sale.group_pos_manager`) | read | read |
| `group_lr_audit_manager` | crud | crud |
| `group_lr_audit_external` | read | read |
| Global record rules | `[('company_id', 'in', company_ids)]` | `[('review_id.company_id', 'in', company_ids)]` |

---

## 6. Design invariants and gotchas

1. **Never blocking.** The cron, the loader and the confirm gate raise `UserError` only against the
   reviewer, never against the POS. Nothing in this module is called from a POS transaction path.
2. **One sheet per (date, POS).** Enforced in Python (the cron's `search`) *and* in PostgreSQL
   (`_date_config_unique`). If a POS is created after midnight, its sheet is created on the next
   cron run by the same idempotent path.
3. **One sheet per exception, ever.** The "already used" list in `_lr_pending_events` is global, so
   re-running the cron on a later day will not re-claim yesterday's events. This also means that
   **deleting a sheet releases its events** (cascade delete of lines) and they can be claimed again
   in a later review.
4. **`occurred_at` is stored and ordered.** The line ordering is `occurred_at, id`, and the stored
   related column allows searching/filtering on the event time without opening the event table.
5. **Timezone-aware day bounds.** `_lr_bounds()` uses `datetime.combine(date, time.min/time.max)`
   which yields naive datetimes interpreted in UTC by Odoo's `Datetime` fields, while `date` itself
   defaults to `context_today`. For a bar in a non-UTC timezone the day window is therefore aligned
   to UTC midnight, not local midnight — the same convention used by `pos.config._lr_audit_period_bounds`
   and `lr.audit.report._lr_bounds`, so exhibits, panel and review agree on the boundary.
6. **Reviewer fallback.** `reviewer_id = env.user.employee_id`; a user without a linked employee
   (e.g. a pure system administrator) confirms the sheet but leaves `reviewer_id` empty — `user_id`
   and `reviewed_at` still identify the action.
7. **A closed sheet is frozen from the UI but not from the data.** `action_reopen` is a manager-only
   transition; there is no separate audit event emitted for reopen (the review is a management
   record, not an `lr.audit.event`).

---

## 7. Related pages

* Parent: [Audit review, reporting and dashboard](../audit_review_reporting_and_dashboard.md)
* Siblings: [Dashboard](audit_review_reporting_and_dashboard_dashboard.md) ·
  [Audit report](audit_review_reporting_and_dashboard_audit_report.md)
* Upstream: [Audit catalog and events](../audit_catalog_and_events.md) ·
  [Pos audit integration](../pos_audit_integration.md)
* Addon overview: [la_recaida_audit addon](../../la_recaida_audit_addon.md) ·
  [Audit capture, reporting, and compliance](../../../Audit_capture,_reporting,_and_compliance.md)
