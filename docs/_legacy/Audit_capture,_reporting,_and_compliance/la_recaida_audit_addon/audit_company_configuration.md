# Audit Company Configuration

Company- and POS-level configuration surface of the `la_recaida_audit` addon: the
manifest/bootstrap wiring of the addon, the `res.company` extension that holds the
per-company audit hash-chain anchors and the scheduled-delivery policy, and the
`res.config.settings` proxy that exposes the whole audit policy in the *La Recaída*
settings screen.

This layer owns **no business event logic**. It only declares *where the policy lives*
(company vs. POS), *who can edit it*, and *which consumers read it*. The consumers
themselves are documented in the sibling pages:

- [POS audit integration](pos_audit_integration.md) — `pos.config` policy fields and the in-POS panel.
- [Audit review, reporting and dashboard](audit_review_reporting_and_dashboard.md) — `lr.audit.report`, the delivery cron and the export actions.
- [Audit catalog and events](audit_catalog_and_events.md) — `lr.audit.event` sealing and retention.
- [Audit frontend assets](audit_frontend_assets.md) — the dashboard and POS panel JS/CSS bundles declared in the manifest.

---

## 1. Addon bootstrap

`extra-addons/la_recaida_audit/__init__.py` re-exports the `models` package, and
`extra-addons/la_recaida_audit/models/__init__.py` imports every model module in a fixed
order (including `res_company` and `res_config_settings`, the two files owned by this
module page). This is the standard Odoo load path: importing the module registers the
`_inherit` extensions on `res.company` and `res.config.settings`.

### Manifest contract

`extra-addons/la_recaida_audit/__manifest__.py` declares the addon as an **application**
(version `20.0.1.0.0`, category *Point of Sale*, licence LGPL-3) and encodes the module
boundaries that this configuration layer depends on:

| Manifest key | Relevant content | Why it matters here |
|---|---|---|
| `depends` | `point_of_sale`, `pos_hr`, `auditlog`, `la_recaida_branding`, `la_recaida_pos_ops`, `la_recaida_pos_admin`, `la_recaida_employees`, `la_recaida_kds`, `la_recaida_inventory` | `pos.config` comes from `point_of_sale`; the settings form inherits a view contributed by `la_recaida_pos_config`; `auditlog` provides the raw audit trail this addon complements. |
| `data` | `security/la_recaida_audit_security.xml`, `data/ir_cron_data.xml`, `views/res_config_settings_views.xml`, … | The settings screen and the three audit crons are loaded from XML declared here. |
| `assets` | `web.assets_backend`, `point_of_sale._assets_pos` | Backend dashboard + in-POS panel bundles, documented in [audit frontend assets](audit_frontend_assets.md). |

```mermaid
flowchart LR
    PSC["la_recaida_pos_config"] -->|"res.config.settings form view (inherit_id)"| AUDIT["la_recaida_audit"]
    AUDIT -->|"depends"| POS["point_of_sale / pos_hr"]
    AUDIT -->|"depends"| LOG["auditlog"]
    AUDIT -->|"depends"| BRAND["la_recaida_branding"]
    AUDIT -->|"depends"| OPS["la_recaida_pos_ops"]
    AUDIT -->|"depends"| ADM["la_recaida_pos_admin"]
    AUDIT -->|"depends"| EMP["la_recaida_employees"]
    AUDIT -->|"depends"| KDS["la_recaida_kds"]
    AUDIT -->|"depends"| INV["la_recaida_inventory"]
```

> The manifest does not list `la_recaida_pos_config` in `depends`, yet
> `views/res_config_settings_views.xml` inherits
> `la_recaida_pos_config.res_config_settings_view_form`. The inheritance therefore only
> resolves when the POS-configuration addon is installed in the same database; that
> coupling is implicit and worth remembering when re-ordering installs — see
> [La Recaída POS config addon](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_config_addon.md).

---

## 2. Where the audit policy lives

The policy is deliberately split in two levels, matching who owns each decision:

| Level | Model | Fields | Rationale |
|---|---|---|---|
| **Company** | `res.company` | hash-chain anchors (`lr_audit_head_hash`, `lr_audit_seq`) and the scheduled-delivery settings (`lr_audit_delivery_*`) | One audit chain and one mailbox owner per legal entity. |
| **POS terminal** | `pos.config` | `lr_audit_void_max_pct`, `lr_audit_comp_max_pct`, `lr_audit_review_required`, `lr_audit_retention_years` | Thresholds and daily-review cadence are per-service-point operational decisions. |
| **Settings proxy (transient)** | `res.config.settings` | `lr_audit_*` related fields | Single UI screen; nothing is stored on the transient model. |

Fields on `pos.config` are documented in
[POS audit integration — console and exports](pos_audit_integration/pos_audit_integration_console_and_exports.md);
this page documents the company half and the settings proxy that surfaces both halves.

---

## 3. `res.company` extension (`models/res_company.py`)

```python
class ResCompany(models.Model):
    _inherit = "res.company"
    lr_audit_head_hash = fields.Char(size=64, copy=False)
    lr_audit_seq = fields.Integer(default=0, copy=False)
    ...
```

### 3.1 Hash-chain anchors

| Field | Type | Notes |
|---|---|---|
| `lr_audit_head_hash` | `Char(64)` | Hex SHA-256 of the **last sealed event** of the company. `copy=False` so duplicating a company never clones the chain head. |
| `lr_audit_seq` | `Integer`, default `0` | Monotonic counter bumped on every seal. `copy=False`. |

`lr_audit_seq` is not a business counter — it exists for **concurrency control**. The
sealing routine in `lr.audit.event._lr_seal()` writes `lr_audit_seq` *before* reading
`lr_audit_head_hash`:

```mermaid
sequenceDiagram
    participant EV as lr.audit.event._lr_seal()
    participant CO as res.company (sudo)
    participant DB as PostgreSQL row lock
    EV->>CO: write lr_audit_seq = seq + 1
    CO->>DB: UPDATE res_company (blocks concurrent sealers)
    EV->>CO: read lr_audit_head_hash, fallback GENESIS_HASH
    EV->>EV: sha256 over prev_hash + separator + payload
    EV->>EV: write hash_prev / hash_self on the event
    EV->>CO: write lr_audit_head_hash = digest
```

The point of the pre-write is to obtain the row lock through the ORM instead of a raw
`SELECT ... FOR UPDATE`. The codebase rule **I20** forbids hand-written SQL, so the
counter write is the supported way to serialise concurrent seals on one company.
Consequences for maintainers:

- Never remove `lr_audit_seq` as "unused": removing it reintroduces a race where two
  events read the same head and both seal against it, breaking the chain.
- `_lr_verify()` (in [audit catalog and events](audit_catalog_and_events.md)) recomputes
  the chain from `hash_prev`/`hash_self`; the company head is what the evidence pack
  manifest reports as `head_hash`.

### 3.2 Scheduled delivery policy

| Field | Type | Default | Meaning |
|---|---|---|---|
| `lr_audit_delivery_enabled` | `Boolean` | — | Turns the daily/weekly e-mail summary on for this company. |
| `lr_audit_delivery_emails` | `Char` | — | One or more recipients, comma-separated. Parsed by `lr.audit.report._lr_send_delivery()`. |
| `lr_audit_delivery_period` | `Selection` | `daily` | `daily` → previous day; `weekly` → last 7 days, sent only on **Monday** (`today.weekday() == 0`). |
| `lr_audit_delivery_last_sent` | `Datetime`, readonly | — | Last successful send; rendered green-ish on the settings screen. |
| `lr_audit_delivery_last_error` | `Text`, readonly | — | Last failure message (truncated to 500 chars), rendered in red. |

Both diagnostic fields are written by the delivery routine and never by the UI, which is
why they are proxied as `readonly=True` in the settings form. The routine **never raises**
to the cron: failures land in `lr_audit_delivery_last_error` so the owner sees a red line
in the settings screen instead of a silently dead cron. See
[audit review, reporting and dashboard](audit_review_reporting_and_dashboard.md) for the
full `_lr_send_delivery()` / `_cron_send_delivery()` implementation.

---

## 4. `res.config.settings` proxy (`models/res_config_settings.py`)

`ResConfigSettings` inherits `res.config.settings` and adds **no stored columns**. Every
field is a `related` alias with `readonly=False` pointing either at the selected POS
configuration (`pos_config_id`) or at the company (`company_id`):

| Settings field | Related target | Editable |
|---|---|---|
| `lr_audit_void_max_pct` | `pos_config_id.lr_audit_void_max_pct` | yes |
| `lr_audit_comp_max_pct` | `pos_config_id.lr_audit_comp_max_pct` | yes |
| `lr_audit_review_required` | `pos_config_id.lr_audit_review_required` | yes |
| `lr_audit_retention_years` | `pos_config_id.lr_audit_retention_years` | yes |
| `lr_audit_delivery_enabled` | `company_id.lr_audit_delivery_enabled` | yes |
| `lr_audit_delivery_emails` | `company_id.lr_audit_delivery_emails` | yes |
| `lr_audit_delivery_period` | `company_id.lr_audit_delivery_period` | yes |
| `lr_audit_delivery_last_sent` | `company_id.lr_audit_delivery_last_sent` | **no** (readonly) |
| `lr_audit_delivery_last_error` | `company_id.lr_audit_delivery_last_error` | **no** (readonly) |

Because the fields are `related`, saves travel straight to `pos.config` / `res.company`
and the standard validation (`@api.constrains` and the SQL `CHECK` constraint on
`lr_audit_retention_years >= 5`) still fires — see
[POS audit integration](pos_audit_integration.md). The settings model adds no additional
validation of its own.

`company_id` on `res.config.settings` is provided by the core; the delivery fields
therefore follow the company context of the settings screen, while the POS fields follow
the terminal picked in the *La Recaída* POS-configuration block (inherited from
`la_recaida_pos_config`).

### 4.1 `action_lr_audit_send_now()`

Manual "send now" button. It bypasses the cron schedule but reuses the exact same code
path, so the numbers and the diagnostics are identical:

```python
def action_lr_audit_send_now(self):
    self.ensure_one()
    self.env["lr.audit.report"]._lr_send_delivery(self.company_id)
    error = self.company_id.lr_audit_delivery_last_error
    return {"type": "ir.actions.client", "tag": "display_notification", ...}
```

- The user-visible message is the recorded error text when present, otherwise `"Enviado."`.
- The notification is `warning` when `lr_audit_delivery_last_error` is set, `success`
  otherwise, and non-sticky.
- The action returns **without** re-raising: reporting failures stays a diagnostic, never
  an exception.
- No explicit permission check is performed inside the action; access is governed by who
  may open the settings form (`base.group_system` / POS managers), and `_lr_send_delivery()`
  itself escalates with `sudo()`.

---

## 5. Settings screen integration

`views/res_config_settings_views.xml` inherits
`la_recaida_pos_config.res_config_settings_view_form` and injects a block titled
**"9. Auditoría y reportes"** inside the `app[@name='la_recaida_pos_config']` container:

| Setting row | Fields / buttons |
|---|---|
| *Umbrales de excepción* | `lr_audit_void_max_pct`, `lr_audit_comp_max_pct` (help text stresses "Solo alerta") |
| *Revisión y retención* | `lr_audit_review_required`, `lr_audit_retention_years` |
| *Reportes* | buttons to `action_lr_audit_report` and `action_lr_audit_pack` |
| *Entrega programada del resumen* | `lr_audit_delivery_enabled`, period and emails (both `invisible` unless enabled), the **Enviar ahora** button, plus conditional display of `lr_audit_delivery_last_sent` and `lr_audit_delivery_last_error` |

```mermaid
flowchart TD
    FORM["res.config.settings form (La Recaída)"]
    B9["Block 9: Auditoría y reportes"]
    FORM --> B9
    B9 --> B1["Umbrales de excepción"]
    B9 --> B2["Revisión y retención"]
    B9 --> B3["Reportes"]
    B9 --> B4["Entrega programada del resumen"]
    B1 --> PC["pos.config"]
    B2 --> PC
    B4 --> CO["res.company"]
    B3 --> ACT1["action_lr_audit_report"]
    B3 --> ACT2["action_lr_audit_pack"]
    B4 --> BTN["action_lr_audit_send_now()"]
    BTN --> REP["lr.audit.report._lr_send_delivery()"]
    REP --> CO
```

---

## 6. Who reads what

```mermaid
flowchart LR
    CO["res.company<br/>lr_audit_head_hash / lr_audit_seq"] --> SEAL["lr.audit.event._lr_seal()"]
    CO["res.company<br/>lr_audit_delivery_*"] --> CRON["cron: _cron_send_delivery()"]
    CO --> NOW["settings: action_lr_audit_send_now()"]
    PCFG["pos.config<br/>lr_audit_retention_years"] --> CREATE["lr.audit.event.create() → retention_until"]
    PCFG2["pos.config<br/>lr_audit_void_max_pct / comp_max_pct"] --> RPT["lr.audit.report._lr_data() → over_threshold"]
    PCFG2 --> PANEL["pos.config.lr_audit_panel() → thresholds"]
    PCFG3["pos.config<br/>lr_audit_review_required"] --> REVCRON["cron: lr.audit.review._cron_generate_reviews()"]
```

| Configuration | Consumer | Effect |
|---|---|---|
| `res.company.lr_audit_head_hash` / `lr_audit_seq` | `lr.audit.event._lr_seal()` | Chain head and row-lock token for every sealed event. |
| `res.company.lr_audit_delivery_*` | `lr.audit.report._cron_send_delivery()` / `_lr_send_delivery()` | Which companies get the e-mail summary, to whom, daily or Monday-weekly. |
| `pos.config.lr_audit_retention_years` | `lr.audit.event.create()` | Sets `retention_until = occurred_at + max(years, MIN_RETENTION_YEARS)`; cannot go below 5 years. |
| `pos.config.lr_audit_void_max_pct` | `lr.audit.report._lr_data()` (`over_threshold`) and `lr_audit_panel()` | Alert-only threshold; the PDF gets an "Por encima del umbral de voids" section. |
| `pos.config.lr_audit_comp_max_pct` | `lr.audit.report._lr_data()` (`comp_threshold`), `lr_audit_panel()` | Alert-only courtesy threshold. |
| `pos.config.lr_audit_review_required` | `lr.audit.review._cron_generate_reviews()` | Whether the nightly checklist is created for that POS. |

### Cron schedule

`data/ir_cron_data.xml` schedules the three jobs that consume this configuration:

| Cron | Model / code | Interval | First call |
|---|---|---|---|
| `cron_lr_audit_delivery` | `lr.audit.report._cron_send_delivery()` | 1 day | 07:30 next day |
| `cron_lr_audit_review` | `lr.audit.review._cron_generate_reviews()` | 1 day | 11:00 next day |
| `cron_lr_audit_offline_scan` | `pos.order._lr_audit_scan_offline()` | 1 hour | +1 hour |

The 07:30 delivery cron is the only consumer of the `lr_audit_delivery_*` policy; the
manual **Enviar ahora** button in the settings screen is its on-demand twin. See
[Engineering, deployment, recovery, and data lifecycle](../../Engineering,_deployment,_recovery,_and_data_lifecycle.md) for how the crons are triggered and supervised by the container stack.

---

## 7. Access model

The audit screens reachable from the settings block are gated by the groups declared in
`security/la_recaida_audit_security.xml`:

| Group | Implies | Effect |
|---|---|---|
| `group_lr_audit_viewer` | `point_of_sale.group_pos_user` | Read-only audit console (also implied by `point_of_sale.group_pos_manager`). |
| `group_lr_audit_manager` | `group_lr_audit_viewer` | Management view of the dashboard. |
| `group_lr_audit_external` | `base.group_user` | External auditor profile. |

`pos.config._lr_audit_scope()` additionally requires `group_lr_audit_viewer` **or**
`base.group_system`, and checks that the POS belongs to one of `env.companies`. Editing
the policy itself stays with whoever can open the settings form.

---

## 8. Design invariants

1. **Advisory, never blocking.** The thresholds and the daily-review flag exist to raise
   attention in reports. They never block a sale, a void, a payment or a cash-closing —
   the help strings on the fields say so explicitly, and no constraint in this layer
   rejects a business transaction.
2. **No raw SQL (I20).** The company anchors are written through the ORM so that the
   row-lock semantics come from a normal `write()`; the counter field is the mechanism,
   not an implementation detail that can be dropped.
3. **Configuration never travels with copies.** `copy=False` on `lr_audit_head_hash`,
   `lr_audit_seq`, `lr_audit_delivery_last_sent` and `lr_audit_delivery_last_error`
   prevents company duplication from cloning chain state or stale diagnostics.
4. **Failures are data.** Delivery errors are stored on the company and surfaced on the
   settings screen; `action_lr_audit_send_now()` and the cron both return normally.
5. **Single source of numbers.** The settings layer only forwards values; the actual
   aggregation lives in `lr.audit.report` so the POS panel, the dashboard and the PDF can
   never disagree (cross-linked in [audit review, reporting and dashboard](audit_review_reporting_and_dashboard.md)).

---

## 9. Related pages

- Parent: [La Recaída audit addon](../la_recaida_audit_addon.md)
- Suite: [Audit capture, reporting, and compliance](../../Audit_capture,_reporting,_and_compliance.md)
- Raw audit trail this addon complements: [auditlog addon](../auditlog_addon.md)
- POS policy fields and in-POS panel: [POS audit integration](pos_audit_integration.md)
- Report, delivery cron and exports: [Audit review, reporting and dashboard](audit_review_reporting_and_dashboard.md)
- Event sealing, retention, packs: [Audit catalog and events](audit_catalog_and_events.md)
- Dashboard / panel bundles declared in the manifest: [Audit frontend assets](audit_frontend_assets.md)
- Settings form this view inherits: [La Recaída POS config addon](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_config_addon.md)
