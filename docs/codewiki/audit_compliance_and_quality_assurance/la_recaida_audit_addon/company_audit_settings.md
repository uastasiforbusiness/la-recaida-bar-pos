# Company Audit Settings

## Introduction

The **company audit settings** page of the `la_recaida_audit` addon covers the
configuration surface of the audit subsystem: two thin Odoo models that store
*company-wide* audit state and *per-POS* audit policy, and expose both through
the standard Odoo Settings screen.

Despite its small size (two files, ~60 lines of model code), this module is the
configuration entry point for nearly every other part of the audit addon:

| Concern | Stored on | Model file |
| --- | --- | --- |
| Immutable event hash-chain head + sequence counter | `res.company` | `models/res_company.py` |
| Scheduled summary delivery (recipients, frequency, last run / last error) | `res.company` | `models/res_company.py` |
| Void / comp alert thresholds, daily review flag, retention years | `pos.config` | `models/pos_config.py` (see [POS operational capture](pos_audit_operational_capture/pos_audit_operational_capture_pos_config_panel.md)) |
| The Settings UI that edits all of the above + "send now" button | `res.config.settings` | `models/res_config_settings.py` |

The design principle is that this module **never changes business flow**: every
setting here is either an alerting threshold, a retention constraint, or a
reporting preference. Nothing in these two models blocks a sale, a void, or a
cash close.

### Files that form this module

| File | Role |
| --- | --- |
| `extra-addons/la_recaida_audit/models/res_company.py` | `ResCompany` — audit chain head and delivery configuration |
| `extra-addons/la_recaida_audit/models/res_config_settings.py` | `ResConfigSettings` — settings proxy fields + `action_lr_audit_send_now()` |
| `extra-addons/la_recaida_audit/views/res_config_settings_views.xml` | Settings form block "9. Auditoría y reportes" |
| `extra-addons/la_recaida_audit/models/__init__.py` | Registers both models |
| `extra-addons/la_recaida_audit/__manifest__.py` | Declares `res_config_settings_views.xml` in `data` |

---

## Architecture

### Position inside the addon

The configuration layer is a leaf of `la_recaida_audit`: it declares no
dependencies on other models of the addon, but *is depended upon* by the event
store and the reporting layer.

```mermaid
flowchart TD
    subgraph addon["la_recaida_audit addon"]
        RC["ResCompany (res.company)"]
        RCS["ResConfigSettings (res.config.settings)"]
        PC["PosConfig (pos.config)"]
        EV["LrAuditEvent (lr.audit.event)"]
        RP["LrAuditReport (lr.audit.report)"]
        RV["LrAuditReview (lr.audit.review)"]
    end
    RC -->|"lr_audit_head_hash, lr_audit_seq"| EV
    RC -->|"delivery_* fields"| RP
    PC -->|"void/comp thresholds, retention"| EV
    PC -->|"void/comp thresholds"| RP
    PC -->|"review_required"| RV
    RCS -->|"related writable"| PC
    RCS -->|"related writable"| RC
    RCS -->|"action_lr_audit_send_now"| RP
```

### Why `res.company` and not `pos.config`

Two distinct kinds of settings are deliberately separated:

* **Per company** (`res.company`) — data that must be *globally unique per
  company* for correctness, plus delivery preferences owned by the owner:
  * `lr_audit_head_hash` / `lr_audit_seq` form the single head of the hash
    chain. A per-POS head would break the chain's linearity.
  * Delivery emails/period are a business-owner concern, not a terminal concern.
* **Per POS** (`pos.config`) — policy that can legitimately differ between
  terminals (thresholds, retention override) lives on `pos.config` and is only
  *surfaced* here through related fields. See
  [POS config panel](pos_audit_operational_capture/pos_audit_operational_capture_pos_config_panel.md).

### Component interaction

```mermaid
sequenceDiagram
    participant U as "Admin user"
    participant S as "res.config.settings"
    participant C as "res.company"
    participant P as "pos.config"
    participant R as "lr.audit.report"

    U->>S: open Settings "Auditoría y reportes"
    S->>P: read lr_audit_void_max_pct / comp / review / retention
    S->>C: read lr_audit_delivery_*
    U->>S: edit threshold + email
    S->>P: write related fields
    S->>C: write related fields
    U->>S: click "Enviar ahora"
    S->>R: _lr_send_delivery(company)
    R->>C: write last_sent / last_error
    R-->>S: report state
    S-->>U: display_notification (success or warning)
```

---

## `ResCompany` — company-level audit state

```python
class ResCompany(models.Model):
    _inherit = "res.company"
```

### Hash-chain head (security-critical)

| Field | Type | Notes |
| --- | --- | --- |
| `lr_audit_head_hash` | `Char(64)` | Last digest written by the chain. `copy=False`. |
| `lr_audit_seq` | `Integer` | Monotonic counter, `default=0`, `copy=False`. |

These two fields exist for one specific reason, documented inline in the code:
`LrAuditEvent._lr_seal()` must serialize concurrent seals **without raw SQL**
(design rule *I20*). It achieves this by writing `lr_audit_seq` first — that
write takes a row lock on the company row — and only then reading
`lr_audit_head_hash` and computing the digest.

```mermaid
flowchart LR
    A["Event created"] --> B["company.write(lr_audit_seq + 1)<br/>takes row lock"]
    B --> C["read lr_audit_head_hash<br/>or GENESIS_HASH"]
    C --> D["sha256(prev_hash | canonical payload)"]
    D --> E["write event.hash_prev, hash_self<br/>via models.Model.write (bypasses AccessError)"]
    E --> F["company.write(lr_audit_head_hash = digest)"]
```

Consequences worth remembering when maintaining this page:

* The company row is a **hot row**. Heavy concurrent POS activity serializes on
  it. This is an accepted trade-off for chain integrity.
* `copy=False` on both fields means duplicating a company does **not** carry the
  chain head — the new company starts from genesis, which is correct.
* Because `write()` on `lr.audit.event` raises `AccessError`, the seal itself
  must go through the ORM's base write (`models.Model.write(event, {...})`). Do
  not "simplify" that call.

Full chain semantics (`_lr_payload`, `_lr_verify`, immutability) are documented
in [audit reporting and review](audit_reporting_and_review.md).

### Scheduled delivery configuration

| Field | Type | Default | Purpose |
| --- | --- | --- | --- |
| `lr_audit_delivery_enabled` | `Boolean` | — | Master switch read by the cron. |
| `lr_audit_delivery_emails` | `Char` | — | Comma-separated recipients. |
| `lr_audit_delivery_period` | `Selection` | `daily` | `daily` → yesterday; `weekly` → last 7 days, sent Mondays only. |
| `lr_audit_delivery_last_sent` | `Datetime` (readonly) | — | Set by `_lr_send_delivery` on success. |
| `lr_audit_delivery_last_error` | `Text` (readonly) | — | Last failure reason, truncated to 500 chars. |

These fields are the *contract* between the Settings screen and the cron. The
cron is `cron_lr_audit_delivery` in `data/ir_cron_data.xml`, scheduled daily at
07:30, calling `lr.audit.report._cron_send_delivery()`, which searches
`res.company` for `lr_audit_delivery_enabled = True`.

```mermaid
flowchart TD
    CRON["ir.cron cron_lr_audit_delivery<br/>(daily 07:30)"] --> SEARCH["res.company.search(<br/>lr_audit_delivery_enabled = True)"]
    SEARCH --> CHECK{"period == weekly<br/>and weekday != Monday?"}
    CHECK -->|yes| SKIP["skip company"]
    CHECK -->|no| SEND["_lr_send_delivery(company)"]
    SEND --> MAIL{"emails configured?"}
    MAIL -->|no| ERR1["last_error = 'Sin correos configurados.'"]
    MAIL -->|yes| GEN["generate CSV + PDF report"]
    GEN --> SMTP{"mail.send() ok?"}
    SMTP -->|raise| ERR2["last_error = str(exc)[:500]"]
    SMTP -->|exception state| ERR3["last_error = failure_reason[:500]"]
    SMTP -->|ok| OK["last_sent = now, last_error = False"]
```

### Deliberate non-behaviours

* Delivery failures are **captured, not raised**. Both the exception branch and
  the `mail.state == 'exception'` branch write `lr_audit_delivery_last_error`
  and return `False` so the cron never crashes.
* Note the extra `mail.state == 'exception'` check: `mail.send()` does not raise
  when no mail server is configured, so the state is inspected explicitly.

---

## `ResConfigSettings` — the settings surface

`ResConfigSettings` is a `TransientModel` extending `res.config.settings`. Every
field is a **related field with `readonly=False`**, i.e. pure pass-throughs. No
new storage is created here.

### Per-POS policy fields

| Settings field | Related to | Default (on `pos.config`) |
| --- | --- | --- |
| `lr_audit_void_max_pct` | `pos_config_id.lr_audit_void_max_pct` | `5.0` |
| `lr_audit_comp_max_pct` | `pos_config_id.lr_audit_comp_max_pct` | `4.0` |
| `lr_audit_review_required` | `pos_config_id.lr_audit_review_required` | `True` |
| `lr_audit_retention_years` | `pos_config_id.lr_audit_retention_years` | `MIN_RETENTION_YEARS` (5) |

### Per-company delivery fields

| Settings field | Related to | Writable from settings |
| --- | --- | --- |
| `lr_audit_delivery_enabled` | `company_id.lr_audit_delivery_enabled` | yes |
| `lr_audit_delivery_emails` | `company_id.lr_audit_delivery_emails` | yes |
| `lr_audit_delivery_period` | `company_id.lr_audit_delivery_period` | yes |
| `lr_audit_delivery_last_sent` | `company_id.lr_audit_delivery_last_sent` | **no** (`readonly=True`) |
| `lr_audit_delivery_last_error` | `company_id.lr_audit_delivery_last_error` | **no** (`readonly=True`) |

The last two are read-only in the settings model *and* in the view, so the
diagnostics cannot be forged by the user — they only ever reflect what the
delivery code observed.

### `action_lr_audit_send_now()`

```python
def action_lr_audit_send_now(self):
    self.ensure_one()
    self.env["lr.audit.report"]._lr_send_delivery(self.company_id)
    error = self.company_id.lr_audit_delivery_last_error
    return {"type": "ir.actions.client", "tag": "display_notification", ...}
```

The button reuses the *exact same* delivery routine as the cron (see
[reports](audit_reporting_and_review/audit_reporting_and_review_reports.md)),
so a manual send and a scheduled send can never diverge in content. It then
reads back `lr_audit_delivery_last_error` and surfaces it as a
`display_notification` action: `warning` when an error is present, `success`
otherwise, both non-sticky.

Important detail: because `_lr_send_delivery` handles its own errors, this
action **always returns an action** — it never 500s the settings form.

---

## Settings UI wiring

`extra-addons/la_recaida_audit/views/res_config_settings_views.xml` inherits
`la_recaida_pos_config.res_config_settings_view_form` and injects a block inside
the existing app div:

```xml
<xpath expr="//app[@name='la_recaida_pos_config']/div" position="inside">
    <block title="9. Auditoría y reportes" id="lr_audit_block">
```

The block renders four `setting` elements:

1. **Umbrales de excepción** — void and comp percentage thresholds.
2. **Revisión y retención** — daily review flag + retention years.
3. **Reportes** — two action buttons: `action_lr_audit_report` (audit summary)
   and `action_lr_audit_pack` (evidence packs).
4. **Entrega programada del resumen** — enabled switch, then period and emails
   (`invisible="not lr_audit_delivery_enabled"`), the "Enviar ahora" button, and
   the two read-only diagnostics shown only when populated
   (`invisible="not lr_audit_delivery_last_sent"` /
   `invisible="not lr_audit_delivery_last_error"`).

```mermaid
flowchart TD
    BASE["la_recaida_pos_config<br/>res.config.settings view"] --> BLOCK["Block 9. Auditoría y reportes"]
    BLOCK --> S1["Setting: Umbrales de excepción"]
    BLOCK --> S2["Setting: Revisión y retención"]
    BLOCK --> S3["Setting: Reportes"]
    BLOCK --> S4["Setting: Entrega programada"]
    S1 --> F1["lr_audit_void_max_pct<br/>lr_audit_comp_max_pct"]
    S2 --> F2["lr_audit_review_required<br/>lr_audit_retention_years"]
    S3 --> F3["action_lr_audit_report<br/>action_lr_audit_pack"]
    S4 --> F4["lr_audit_delivery_enabled<br/>lr_audit_delivery_period<br/>lr_audit_delivery_emails<br/>action_lr_audit_send_now<br/>last_sent / last_error"]
```

Because the view inherits from `la_recaida_pos_config`, the audit block is only
rendered when that addon is installed — it is listed in `depends`, so this is
guaranteed. The base settings screen itself is documented in
[la_recaida_pos_config_addon](../../pos_administration_and_configuration/la_recaida_pos_config_addon.md).

---

## Validation constraints owned elsewhere

The validation on these settings is intentionally **not** in
`res_config_settings.py`; it lives beside the stored field so it applies to any
writer (settings screen, POS console, import script):

| Rule | Where | Behaviour |
| --- | --- | --- |
| `lr_audit_retention_years >= MIN_RETENTION_YEARS` (5) | `PosConfig._lr_check_audit_policy` (`@api.constrains`) | `ValidationError` |
| `lr_audit_void_max_pct >= 0`, `lr_audit_comp_max_pct >= 0` | same | `ValidationError` |
| `CHECK(lr_audit_retention_years >= 5)` | `PosConfig._retention_min` (`models.Constraint`) | DB-level backstop |

The DB-level `CHECK` is a second line of defence: even a direct SQL or migration
write cannot lower retention below the fiscal minimum. The matching constraint
logic is documented in
[POS config panel](pos_audit_operational_capture/pos_audit_operational_capture_pos_config_panel.md).

---

## Dependencies and integration points

```mermaid
flowchart TD
    M["la_recaida_audit __manifest__.py"] --> D1["point_of_sale"]
    M --> D2["pos_hr"]
    M --> D3["auditlog"]
    M --> D4["la_recaida_branding"]
    M --> D5["la_recaida_pos_ops"]
    M --> D6["la_recaida_pos_admin"]
    M --> D7["la_recaida_employees"]
    M --> D8["la_recaida_kds"]
    M --> D9["la_recaida_inventory"]
    M --> V["data: views/res_config_settings_views.xml"]
    V --> INH["view inherit_id:<br/>la_recaida_pos_config.res_config_settings_view_form"]
```

* **`point_of_sale`** — provides `pos.config`, the storage target of the policy
  fields and the source of `pos_config_id` in the settings model.
* **`auditlog`** — the upstream OCA-style audit addon; see
  [auditlog_addon](../auditlog_addon.md). `la_recaida_audit` complements it with
  business-level immutable events; some auditlog rules are configured by sibling
  addons (for example
  [audit rule configuration](../../pos_administration_and_configuration/la_recaida_pos_admin_addon/audit_rule_configuration.md)).
* **`la_recaida_pos_config`** — provides the settings view being inherited. It is
  a transitive dependency pulled in through `la_recaida_pos_ops` /
  `la_recaida_pos_admin`.
* **`la_recaida_branding`** — branding/automation; the audit addon depends on it
  for shared helpers.
* **`la_recaida_employees`** — `res.company` is *also* extended there (overtime
  limits), so the company form carries fields from both addons; the two
  extensions do not touch each other's columns.
* **`la_recaida_kds` / `la_recaida_inventory`** — sources for the kitchen and
  inventory sections of the audit reports that are driven by the settings above.

### Cross-references

| To learn about | Read |
| --- | --- |
| Event model, taxonomy, kinds and reasons | [Audit taxonomy and events](audit_taxonomy_and_events.md) |
| Immutability, hash chain implementation and verification | [Audit reporting and review](audit_reporting_and_review.md) |
| The report/summary that the delivery emails attach | [Reports](audit_reporting_and_review/audit_reporting_and_review_reports.md) |
| The daily exception checklist controlled by `lr_audit_review_required` | [Daily review](audit_reporting_and_review/audit_reporting_and_review_daily_review.md) |
| The evidence packs linked from the settings block | [Evidence pack](audit_reporting_and_review/audit_reporting_and_review_evidence_pack.md) |
| The in-POS audit console reading the same thresholds | [POS audit panel](pos_audit_operational_capture/pos_audit_operational_capture_pos_config_panel.md) |
| Addon overview and manifest | [la_recaida_audit_addon](../la_recaida_audit_addon.md) |
| Cron/container deployment context | [Runtime deployment configuration](../../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md) |

---

## Maintenance notes and pitfalls

1. **Never make `lr_audit_head_hash` or `lr_audit_seq` editable from Settings.**
   They are chain state. Editing them silently invalidates
   `LrAuditEvent._lr_verify()`, which would then report a `first_bad_id` and the
   evidence packs would no longer verify.
2. **Adding a new settings field follows a two-step pattern:** add the stored
   field to `res.company` (company-wide) or `pos.config` (per terminal), then add
   a `related=..., readonly=False` field here plus a line in the XML block. Do
   not add stored fields directly on `res.config.settings` — it is a
   `TransientModel` and values would be lost.
3. **The delivery button depends on the company fields existing.** If you add a
   new delivery option, extend `_lr_send_delivery()` in `lr.audit.report`, not
   this action, so the cron and the button stay in sync.
4. **`last_error` is the only failure signal.** There is no mail queue for audit
   summaries — if `lr_audit_delivery_last_error` stays empty and `last_sent`
   stops advancing, the cron itself is not running.
5. **Thresholds never enforce.** `lr_audit_void_max_pct` and
   `lr_audit_comp_max_pct` only gate flags in reports and in the POS panel. If a
   future requirement is to *block* a void above the threshold, that is a
   behavioural change that contradicts the documented design ("solo para
   alertar").
6. **Multi-company.** Delivery logic always runs with `sudo()` and
   `with_company(company)` so a cron in one company context can process all
   companies; keep that pattern when modifying the delivery path.
