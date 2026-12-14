# La Recaída Audit Addon

`la_recaida_audit_addon` is the audit, compliance and quality-assurance layer for the La Recaída Odoo POS stack, located at `extra-addons/la_recaida_audit`. It owns the audit taxonomy, immutable event log, POS operational capture hooks, reporting and review workflows, evidence-pack generation, configuration surface, and the manager-facing dashboards/console. The addon records and reports evidence without reimplementing permission checks or blocking business operations.

Its key dependencies include `point_of_sale`, `pos_hr`, `auditlog`, and the La Recaída addons `la_recaida_branding`, `la_recaida_pos_ops`, `la_recaida_pos_admin`, `la_recaida_employees`, `la_recaida_kds`, and `la_recaida_inventory`.

## Purpose

The module provides a complete audit trail for POS operations and related business signals:

- **Taxonomy and immutable evidence** — defines event types (`lr.audit.kind`), justified reasons (`lr.audit.reason`), and append-only, SHA-256 hash-chained events (`lr.audit.event`).
- **Operational capture** — converts POS activity such as voids, overrides, cash-drawer differences, tip edits, offline/sync anomalies and failed supervisor PINs into immutable audit events.
- **Reporting and accountability** — exposes a canonical report engine, daily exception reviews, ZIP evidence packs, role-scoped dashboards and CSV/PDF exports.
- **Configuration** — manages per-POS thresholds, retention policy (minimum 5 years), and per-company scheduled delivery settings.

## Architecture

```mermaid
flowchart TB
    subgraph PRODUCERS["Event producers and capture hooks"]
        POPS["lr.pos.operation<br/>voids, overrides, transfers"]
        PDRAWER["lr.pos.cash.drawer"]
        PORDER["pos.order / pos.order.line / pos.session"]
        PEMP["hr.employee and supervisor PIN flows"]
        PCRON["Offline scan cron"]
        PINREP["POS frontend PIN-failure reporter"]
    end

    subgraph CORE["Audit core"]
        KIND["lr.audit.kind<br/>event types, severity, compliance flags"]
        REASON["lr.audit.reason<br/>tipified justifications"]
        EVENT["lr.audit.event<br/>append-only SHA-256 hash chain"]
        KIND --> EVENT
        REASON --> EVENT
    end

    subgraph CONSUMERS["Reporting, review and audit visibility"]
        REPORT["lr.audit.report<br/>canonical calculations and CSV/PDF"]
        REVIEW["lr.audit.review<br/>daily exception checklist"]
        PACK["lr.audit.pack<br/>ZIP evidence bundle"]
        DASH["lr.audit.dashboard<br/>role-scoped KPIs"]
        PANEL["POS manager console<br/>Auditoría tab and exports"]
        UIASSETS["Back-office dashboard and POS UI assets"]
    end

    subgraph CONFIG["Configuration"]
        SETTINGS["Company audit settings<br/>thresholds, retention, delivery"]
    end

    POPS --> EVENT
    PDRAWER --> EVENT
    PORDER --> EVENT
    PEMP --> EVENT
    PCRON --> EVENT
    PINREP --> EVENT

    SETTINGS --> EVENT
    SETTINGS --> REPORT
    SETTINGS --> REVIEW
    SETTINGS --> PANEL

    EVENT --> REPORT
    EVENT --> REVIEW
    EVENT --> PACK
    EVENT --> DASH
    EVENT --> PANEL
    REPORT --> DASH
    REPORT --> PANEL
    DASH --> UIASSETS
    PANEL --> UIASSETS
```

### Event lifecycle

```mermaid
sequenceDiagram
    participant P as POS operation and model hook
    participant E as lr.audit.event
    participant C as res.company chain head
    participant R as Reports, reviews, packs, and panels

    P->>E: _lr_log(kind_code, ...)
    E->>E: resolve kind and build event values
    E->>C: increment lr_audit_seq (row lock)
    C-->>E: previous hash or GENESIS_HASH
    E->>E: compute SHA-256 digest and seal event
    E->>C: update lr_audit_head_hash
    E-->>P: event recordset, or empty if kind is missing
    E->>R: immutable evidence for reports, reviews, packs, and panels
```

## Core components

| Component | Documentation | Main responsibility |
|---|---|---|
| Audit taxonomy and events | [Audit Taxonomy and Events](la_recaida_audit_addon/audit_taxonomy_and_events.md) | `lr.audit.kind`, `lr.audit.reason`, `lr.audit.event`; event catalog, compliance evaluation, immutability, hash chain, retention and security. |
| POS audit operational capture | [POS Audit Operational Capture](la_recaida_audit_addon/pos_audit_operational_capture.md) | Capture hooks from POS operations, orders/lines/sessions, cash drawers, employees, PIN failures and offline scans; POS panel/export endpoints. |
| Audit reporting and review | [Audit Reporting and Review](la_recaida_audit_addon/audit_reporting_and_review.md) | Canonical report calculations, exports, dashboards, daily review checklists and evidence packs. |
| Company audit settings | [Company Audit Settings](la_recaida_audit_addon/company_audit_settings.md) | Company chain/delivery fields, POS policy thresholds and retention, settings UI, and “send now” delivery action. |
| Audit POS UI assets | [Audit POS UI Assets](la_recaida_audit_addon/audit_pos_ui_assets.md) | OWL dashboard client action, POS Auditoría tab/sidebar entry, PIN-failure reporter, and the RPC contracts they consume. |

## Key design principles

- **Evidence, not enforcement.** Capture code does not re-validate permissions and never breaks a sale, void or cash close; a missing event kind returns an empty recordset.
- **Immutable, verifiable trail.** Events cannot be modified or deleted through the ORM, and each event is sealed into a per-company SHA-256 chain with a minimum 5-year retention floor.
- **Single source of truth.** Business calculations live in `lr.audit.report` and are reused by the dashboard, POS console, review and exports.
- **Fail-soft POS/UI behaviour.** Audit UI calls are read-only or fire-and-forget; PIN values are never stored or transmitted, and UI errors do not block POS operations.
- **Safe reporting configuration.** Thresholds and retention settings alert and constrain reporting; they do not block business flow.