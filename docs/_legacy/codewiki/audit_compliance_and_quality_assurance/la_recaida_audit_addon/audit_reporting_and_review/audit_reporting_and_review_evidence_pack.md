# Audit Reporting and Review — Evidence Pack

The **evidence pack** sub-module of `audit_reporting_and_review` turns the immutable audit
event log into a single, portable, self-verifying artefact: a ZIP bundle
(`eventos.csv` + `manifiesto.json` + `LEEME.txt`) that an external auditor or an authority can
read without an Odoo login, and that can be re-verified inside Odoo at any time.

It is the *delivery* end of the audit chain: `lr.audit.event` seals every event into a per-company
SHA-256 hash chain, and `lr.audit.pack` freezes a date/POS slice of that chain into a file with its
own SHA-256 fingerprint and a recorded verification result.

| Property | Value |
| --- | --- |
| Addon | `la_recaida_audit` (`extra-addons/la_recaida_audit`) |
| Python component | `extra-addons/la_recaida_audit/models/lr_audit_pack.py` → `LrAuditPack` |
| Model | `lr.audit.pack` (`models.Model`, persisted, `_order = "create_date desc, id desc"`) |
| Sequence | `lr.audit.pack` → `EVI/%(year)s/0001` (`data/ir_sequence_data.xml`, `noupdate="1"`, `company_id = False`) |
| Views | `views/lr_audit_pack_views.xml` (list, form, search, `action_lr_audit_pack`) |
| Menu | `menu_lr_audit_pack` — *Paquetes de evidencia*, `views/menu.xml`, sequence 17 |
| Access rows | `security/ir.access.csv` (`group_lr_audit_viewer` read, `group_lr_audit_manager` CRUD, `group_lr_audit_external` read, plus a company record rule) |
| Automations | **None** — packs are generated manually by a manager (no `ir.cron` entry in `data/ir_cron_data.xml` targets `lr.audit.pack`) |

---

## 1. Where this module sits

```mermaid
flowchart TD
    subgraph Parent["audit_reporting_and_review"]
        DASH["Dashboard<br/>lr.audit.dashboard"]
        REP["Reports<br/>lr.audit.report"]
        REV["Daily review<br/>lr.audit.review"]
        PACK["Evidence pack<br/>lr.audit.pack<br/>(this page)"]
    end

    TAX["audit_taxonomy_and_events<br/>lr.audit.event, lr.audit.kind, lr.audit.reason"]
    SET["company_audit_settings<br/>res.company, pos.config"]

    PACK -->|"_lr_verify(domain) + search(domain)"| TAX
    PACK -->|"GENESIS_HASH import"| TAX
    PACK -->|"company_id scoping, currency, retention context"| SET
    REP -->|"reuses _lr_csv_cell()"| PACK
    DASH -.->|"shows reviews and events,<br/>not the pack itself"| TAX
```

* **Taxonomy and events** ([audit_taxonomy_and_events.md](../audit_taxonomy_and_events.md)) is the
  only data source. The pack imports `GENESIS_HASH` from `lr_audit_event.py` and delegates all
  integrity reasoning to `lr.audit.event._lr_verify()`, so the pack can never disagree with the
  event log about whether the chain is intact.
* **Company settings** ([company_audit_settings.md](../company_audit_settings.md)) supplies
  `company_id` (the pack is always company-scoped) and the `occurred_at`/`config_id` universe the
  domain filters over.
* **Reports** ([audit_reporting_and_review_reports.md](audit_reporting_and_review_reports.md)) is
  a *consumer* of this module's code, not a dependency: `lr.audit.report` imports `LrAuditPack`
  solely to reuse the static helper `_lr_csv_cell()` for its own CSV export. There is a hard import
  edge `lr_audit_report.py → lr_audit_pack.py` (never the reverse), so the pack stays the leaf.
* The **daily review** ([audit_reporting_and_review_daily_review.md](audit_reporting_and_review_daily_review.md))
  and the **dashboard** ([audit_reporting_and_review_dashboard.md](audit_reporting_and_review_dashboard.md))
  do not read packs; they read raw events, reviews and POS records.

---

## 2. Data model

`lr.audit.pack` is a small, mostly read-only record: the user only ever chooses the period and
(optionally) a point of sale — everything else is written by `action_generate()` / `action_verify()`.

| Field | Type | Role |
| --- | --- | --- |
| `name` | `Char`, required, readonly | Sequence `lr.audit.pack` (`EVI/<year>/0001`); falls back to `/` if the sequence is missing so pack creation never crashes. |
| `date_from`, `date_to` | `Date`, required | Inclusive calendar-day period. Defaults to today for both. |
| `config_id` | `Many2one pos.config` | `False` = **all points of sale of the company** (documented in the field help). |
| `state` | `Selection` readonly | `draft` / `generated` / `verified` / `failed`. |
| `event_count` | `Integer` readonly | Number of events in the range at generation time (refreshed by verification). |
| `head_hash` | `Char(64)` readonly | Chain head at the end of the range — the anchor a third party can compare against. |
| `zip_file` | `Binary(attachment=True)` readonly | The generated bundle, stored as an `ir.attachment`. |
| `sha256` | `Char(64)` readonly | SHA-256 of the ZIP bytes (`hashlib.sha256(content).hexdigest()`). |
| `generated_by_id`, `generated_at` | `Many2one res.users` / `Datetime` readonly | Who generated it and when. |
| `verified_at` | `Datetime` readonly | Last successful verification; cleared (`False`) when the pack is regenerated. |
| `note` | `Text` | Free-form annotation for the auditor. |
| `company_id` | `Many2one res.company` required, indexed | Company scope of the pack and of the underlying query domain. |

### State machine

```mermaid
stateDiagram-v2
    [*] --> draft: create (user picks dates and POS)
    draft --> generated: action_generate()
    generated --> verified: action_verify() and chain_ok
    generated --> failed: action_verify() and not chain_ok
    verified --> verified: action_verify() again
    verified --> failed: chain broke since last check
    failed --> generated: action_generate() (rebuild from current data)
    generated --> generated: action_generate() (rebuild, verified_at cleared)
```

`action_generate()` always starts from `draft`-like behaviour: it rewrites `state = "generated"`,
`verified_at = False` and all evidence fields, so regenerating a pack is always a conscious act
that invalidates the previous seal. `action_verify()` never mutates the ZIP — it only re-runs the
chain check and stamps the result.

---

## 3. Architecture and request flow

```mermaid
flowchart LR
    subgraph UI["Odoo web client (form view)"]
        BTN1["Generar paquete<br/>action_generate"]
        BTN2["Verificar cadena<br/>action_verify"]
        BTN3["Descargar ZIP<br/>action_download"]
    end

    subgraph Server["lr.audit.pack"]
        DOM["_lr_domain()"]
        GEN["action_generate()"]
        VER["action_verify()"]
        DL["action_download()"]
        CELL["_lr_csv_cell() static"]
    end

    subgraph Deps["Dependencies"]
        EV["lr.audit.event"]
        VFY["_lr_verify(domain)"]
        SEQ["ir.sequence lr.audit.pack"]
        ATT["ir.attachment (zip_file)"]
        BIN["odoo.tools.binary.BinaryBytes"]
    end

    BTN1 --> GEN
    BTN2 --> VER
    BTN3 --> DL
    GEN --> DOM
    VER --> DOM
    GEN --> CELL
    GEN --> EV
    GEN --> VFY
    GEN --> SEQ
    GEN --> ATT
    GEN --> BIN
    VER --> VFY
    DL --> ATT
```

### 3.1 The period domain: `_lr_domain()`

The domain is the contract shared by generation **and** verification:

```
[("company_id", "=", pack.company_id.id),
 ("occurred_at", ">=", date_from 00:00:00),
 ("occurred_at", "<",  date_to + 1 day 00:00:00)]
+ [("config_id", "=", pack.config_id.id)]   # only when a POS is selected
```

Two deliberate details:

* **Half-open interval** (`>= date_from`, `< date_to + 1 day`). The upper bound is exclusive, so an
  event stamped exactly at midnight of the following day is not double counted across two adjacent
  packs, and no sub-second truncation is needed.
* **Deterministic ordering.** Every consumer orders by `id asc`, matching the order in which
  `lr.audit.event._lr_seal()` chained the events. Anything else would make the chain check fail by
  construction.

### 3.2 Generation: `action_generate()`

```mermaid
sequenceDiagram
    participant U as Manager
    participant P as lr.audit.pack
    participant E as lr.audit.event
    participant Z as zipfile / io.BytesIO

    U->>P: click "Generar paquete"
    P->>P: date_to < date_from? → UserError
    P->>E: sudo().search(_lr_domain(), order="id asc")
    E-->>P: events
    P->>E: _lr_verify(_lr_domain())
    E-->>P: {ok, count, head_hash, first_bad_id}
    P->>Z: write "eventos.csv" (UTF-8 with BOM, semicolon delimiter)
    P->>Z: write "manifiesto.json" (format la_recaida.audit.pack.v1)
    P->>Z: write "LEEME.txt" (how to verify by hand)
    Z-->>P: content bytes
    P->>P: sha256(content) → sha256
    P->>P: write state=generated, event_count, head_hash,<br/>zip_file, sha256, generated_by_id, generated_at, verified_at=False
    P-->>U: True (form reloads, statusbar shows "Generado")
```

Notable behaviours:

* **Events are read with `sudo()`.** Audit events are company-scoped by record rule, but a viewer
  or an external auditor has read-only access to events while the pack itself is written by a
  manager. The `sudo()` guarantees the bundle is complete for the pack's `company_id` regardless of
  the caller's own event-domain restrictions; the `company_id` filter in `_lr_domain()` is what
  keeps the read scoped.
* **The chain verdict is captured at generation time** in `manifiesto.json` (`"chain_ok": true/false`)
  even though the record state is set to `generated`, not `verified`. The button "Verificar cadena"
  is what promotes the record to `verified` — the manifest documents what the data looked like when
  the file was cut.
* **Generation never raises on a broken chain.** It is verification that judges; generation only
  reports. This keeps the workflow "generate → verify → deliver" separable, and lets an operator
  produce the *evidence of the breakage* for the auditor.
* `date_to < date_from` raises `UserError("La fecha final no puede ser anterior a la inicial.")`
  before any query runs.

### 3.3 Bundle layout

```mermaid
flowchart TD
    ZIP["zip_file<br/>SHA-256 in pack.sha256"] --> CSV["eventos.csv<br/>UTF-8 BOM, ';' delimiter, LF"]
    ZIP --> MAN["manifiesto.json"]
    ZIP --> READ["LEEME.txt"]

    CSV --> C1["Evento, Fecha, Tipo, Severidad, Usuario, Empleado,<br/>Autorizado por, Cuenta, Motivo, Nota, Importe,<br/>Moneda, Cumple, Hash previo, Hash"]

    MAN --> M1["format: la_recaida.audit.pack.v1"]
    MAN --> M2["pack, company, pos, date_from, date_to"]
    MAN --> M3["events, chain_ok, head_hash, genesis"]
    MAN --> M4["generated_at, generated_by"]

    READ --> R1["1. one row per event, ordered by id"]
    READ --> R2["2. 'Hash previo' must equal the previous row's 'Hash'<br/>(first row uses 64 zeros)"]
    READ --> R3["3. manifest declares the total and the chain head"]
    READ --> R4["4. re-verify in Odoo with 'Verificar cadena'"]
```

**`eventos.csv`** — one row per event, in `id asc` order:

| Column | Source |
| --- | --- |
| `Evento` | `event.name` (e.g. `AUD/2025/000123`) |
| `Fecha` | `fields.Datetime.to_string(event.occurred_at)` |
| `Tipo` | `event.kind_id.name` |
| `Severidad` | human label of the selection value (`info` / `warn` / `critical` …) |
| `Usuario` | `event.user_id.name` |
| `Empleado` | `event.employee_id.name` or empty |
| `Autorizado por` | `event.approver_id.name` or empty |
| `Cuenta` | `event.order_id.name` or empty |
| `Motivo` | `event.reason_id.name` or empty |
| `Nota` | `reason_note` with newlines flattened to spaces |
| `Importe` | `f"{amount:.2f}"` |
| `Moneda` | `event.currency_id.name` |
| `Cumple` | `"sí"` / `"no"` from `event.is_compliant` |
| `Hash previo` | `event.hash_prev` |
| `Hash` | `event.hash_self` |

The two hash columns are the whole point: the file is **self-verifying**. Given only the CSV, a
third party can recompute each row's expected digest from the previous row's digest plus the
canonical payload of the event, exactly as `lr.audit.event._lr_verify()` does. The payload
definition and the sealing algorithm live in
[audit_taxonomy_and_events.md](../audit_taxonomy_and_events.md).

**`manifiesto.json`** — machine-readable summary of the slice:

```json
{
  "format": "la_recaida.audit.pack.v1",
  "pack": "EVI/2025/0003",
  "company": "La Recaída Bar",
  "pos": "Todos",
  "date_from": "2025-01-01",
  "date_to": "2025-01-31",
  "events": 412,
  "chain_ok": true,
  "head_hash": "…64 hex chars…",
  "genesis": "0000…0000",
  "generated_at": "…",
  "generated_by": "…"
}
```

`format` is the versioned contract: `la_recaida.audit.pack.v1` tells an external verifier which
row layout to expect. `genesis` is echoed so out-of-band verifiers do not have to hardcode the
64-zero seed.

**`LEEME.txt`** — a plain-text, human-readable verification recipe (same four steps as the diagram
above), written for a reader who has never seen Odoo.

### 3.4 Verification: `action_verify()`

```mermaid
flowchart TD
    A["action_verify()"] --> B{"zip_file set?"}
    B -->|"no"| ERR["UserError:<br/>'Genera el paquete antes de verificarlo.'"]
    B -->|"si"| C["_lr_verify(_lr_domain())"]
    C --> D{"verification.ok?"}
    D -->|"yes"| OK["write state=verified,<br/>event_count, head_hash,<br/>verified_at=now"]
    D -->|"no"| BAD["write state=failed,<br/>event_count, head_hash,<br/>verified_at=now"]
    BAD --> NOTIF["display_notification (danger, sticky):<br/>'Falla desde el evento id N.<br/>No entregues este paquete.'"]
    OK --> END["return True"]
    NOTIF --> END2["return notification action<br/>(loop stops at the first failure)"]
```

Semantics worth internalising:

* **Verification re-reads the database, not the ZIP.** It recomputes the chain from the live
  `lr.audit.event` rows in the same domain. A pack whose underlying events were tampered with or
  deleted after generation therefore *changes state to `failed`* the next time it is verified —
  which is exactly the tripwire the audit process needs.
* `_lr_verify()` deliberately does **not** require the range to start at genesis: the first event
  of the domain contributes its own `hash_prev` as the expected anchor. A one-month pack therefore
  verifies even though the campaign began months earlier. Conversely, deleting an event from the
  *middle* of the range breaks the link and fails the check, and `first_bad_id` names the first
  offending event for the operator.
* On failure the method returns an `ir.actions.client` / `display_notification` with
  `type: "danger"` and `sticky: true` — the refusal to deliver is loud and cannot be missed. The
  `return` inside the loop means the loop stops at the first failing pack in a multi-record call.
* `verified_at` is stamped on both outcomes, so the audit trail records *when* the check ran even
  when it failed.

### 3.5 Download: `action_download()`

```python
{"type": "ir.actions.act_url",
 "url": f"/web/content/{self._name}/{self.id}/zip_file?download=true",
 "target": "self"}
```

The ZIP is served through the standard `/web/content` controller, which enforces the caller's
read access on `lr.audit.pack` and the company record rule. A user with no pack access gets
nothing; an external auditor (`group_lr_audit_external`, read-only) can download but cannot
regenerate. Missing file raises `UserError("El paquete no se ha generado.")`.

---

## 4. Security properties

| Property | Mechanism |
| --- | --- |
| Events are immutable | `lr.audit.event.write()` and `.unlink()` raise `AccessError`; the pack never attempts either. |
| Tamper evidence | Per-company SHA-256 chain; `hash_prev` / `hash_self` exported in the CSV and re-checked on `action_verify()`. |
| Integrity of the file itself | `pack.sha256` = SHA-256 of the ZIP bytes, hand-copyable from the form (`CopyClipboardChar` widget on `sha256` and `head_hash`). |
| **CSV / spreadsheet formula injection** | `_lr_csv_cell()` prefixes any text cell starting with `=`, `+`, `-` or `@` with a single quote. Applies to every free-text column: event name, kind, user, employee, approver, order, reason, note. |
| Record-level access | `security/ir.access.csv`: viewer `r`, manager `crud`, external auditor `r`, plus `access_lr_audit_pack_company` (`[('company_id','in',company_ids)]`, `crud`) for multi-company isolation. |
| Company isolation of the query | `_lr_domain()` always begins with `("company_id", "=", pack.company_id.id)`, even though the search runs with `sudo()`. |
| No hidden automation | Nothing generates or verifies packs on a schedule; each bundle is a user action attributed via `generated_by_id` / `generated_at`. |
| Sequence uniqueness | `EVI/%(year)s/` with `padding = 4` and `company_id = False` → globally unique pack numbers, even across companies. |

The **only** code executed with `sudo()` is the event search and the `_lr_verify()` call inside
`action_generate()` / `action_verify()` — both bounded by the `company_id` in `_lr_domain()`.

---

## 5. Wiring: views, menu and access

```mermaid
flowchart LR
    MENU["menu_lr_audit_pack<br/>Paquetes de evidencia<br/>sequence 17<br/>parent: menu_lr_audit_root"] --> ACT["action_lr_audit_pack<br/>res_model lr.audit.pack<br/>view_mode list,form"]
    ACT --> LIST["view_lr_audit_pack_list<br/>decoration-success: verified<br/>decoration-danger: failed"]
    ACT --> FORM["view_lr_audit_pack_form"]
    ACT --> SEARCH["view_lr_audit_pack_search<br/>filters Verificados / No cuadran<br/>group by estado"]
    FORM --> H["header buttons:<br/>Generar paquete · Verificar cadena · Descargar ZIP<br/>(the last two hidden while zip_file is empty)"]
    FORM --> SB["statusbar: state"]
    FORM --> EV["Evidencia group:<br/>event_count, head_hash, sha256,<br/>generated_by_id, generated_at, verified_at"]
```

* `menu_lr_audit_root` is visible to `group_lr_audit_viewer` and `group_lr_audit_external`
  (`views/menu.xml`), so an external auditor reaches the list read-only.
* The list view colour-codes rows: green for `verified`, red for `failed` — the two states that
  matter to an operator deciding whether to hand the bundle over.
* The form carries an `alert-info` banner with the operating instruction: *generate the pack when
  closing the period and verify it before delivering it*.

---

## 6. Operating procedure and troubleshooting

```mermaid
sequenceDiagram
    participant M as Manager
    participant O as Odoo
    participant X as External auditor

    M->>O: new lr.audit.pack (date_from, date_to, optional pos)
    M->>O: "Generar paquete"
    O-->>M: state = generated, event_count, head_hash, sha256
    M->>O: "Verificar cadena"
    alt chain_ok
        O-->>M: state = verified, verified_at
        M->>X: ZIP + sha256 (out of band)
        X->>X: recompute chain from eventos.csv, compare head_hash
        X->>X: compare "genesis" and manifest event count
    else not chain_ok
        O-->>M: danger notification "Falla desde el evento id N"
        M->>M: keep the original, review the database, escalate
    end
```

| Symptom | Meaning | Action |
| --- | --- | --- |
| `UserError: La fecha final no puede ser anterior a la inicial.` | `date_to < date_from` | Fix the range. |
| `UserError: Genera el paquete antes de verificarlo.` | `action_verify()` on a pack with no `zip_file` | Run "Generar paquete" first. |
| `UserError: El paquete no se ha generado.` | `action_download()` with no file | Same. |
| `state = failed`, notification *"Falla desde el evento id N"* | An event in the range was altered or removed | Do **not** deliver. Preserve the original ZIP, inspect the event named in `first_bad_id`, and treat the DB as compromised. |
| `state = failed` immediately after regeneration | The chain is already broken in the underlying data | The pack is faithfully reporting a real integrity failure, not a pack bug. |
| `event_count = 0` and `head_hash = 64 zeros` | No events in the range (e.g. wrong POS or period) | Widen the range or clear `config_id` to cover all POS. |
| Pack created but no `EVI/…` name (shows `/`) | The `lr.audit.pack` sequence record is missing or was deleted | Restore `seq_lr_audit_pack` (`data/ir_sequence_data.xml`, `noupdate="1"` means it is not re-created by a module update). |

Re-verifying an old pack is cheap and safe: it re-queries the range and re-stamps `verified_at`,
without touching `zip_file` or `sha256`. A useful periodic control is to re-verify a handful of
historical packs — any flip to `failed` means the event table was edited out of band.

---

## 7. Relationship to the other audit outputs

| Output | Model | Persistence | Self-verifying |
| --- | --- | --- | --- |
| Evidence pack (this page) | `lr.audit.pack` | Persisted record + ZIP attachment | **Yes** — hash chain in the CSV, SHA-256 of the file, `head_hash` anchor |
| Management summary | `lr.audit.report` ([reports](audit_reporting_and_review_reports.md)) | Transient (CSV/PDF as attachments) | No — aggregate figures |
| Daily review checklist | `lr.audit.review` ([daily review](audit_reporting_and_review_daily_review.md)) | Persisted | No — human sign-off |
| Role dashboard | `lr.audit.dashboard` ([dashboard](audit_reporting_and_review_dashboard.md)) | Transient | No — live KPIs |

The pack is the only artefact designed to leave the system and be validated independently. The
reports, review and dashboard answer *"what happened and who signed for it"*; the pack answers
*"prove it was not edited afterwards"*. See the parent page
[audit_reporting_and_review.md](../audit_reporting_and_review.md) for how the four fit together,
and [la_recaida_audit_addon.md](../../la_recaida_audit_addon.md) for the addon as a whole.

> Technical audit trail on the Odoo side (who changed what in Odoo records, tracked by the
> `auditlog` addon) is covered in [auditlog_addon.md](../../auditlog_addon.md); the business-level
> chain described here is complementary and independent of it.
>
> Deployment of the addon (container, DB, `-u la_recaida_audit` upgrades) is documented in
> [runtime_deployment_configuration.md](../../../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md).
