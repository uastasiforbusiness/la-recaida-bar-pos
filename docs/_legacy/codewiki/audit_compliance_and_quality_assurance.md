# Audit, Compliance and Quality Assurance

The `audit_compliance_and_quality_assurance` module is the platform's evidence, compliance and verification layer. It is deliberately split in three: a **generic, model-agnostic audit engine** shipped as an Odoo addon (`extra-addons/auditlog`), a **La Recaída-specific audit domain layer** (`extra-addons/la_recaida_audit`) that turns POS activity into immutable, hash-chained business events and reviewable reports, and a **verification layer outside the Odoo tree** (`qa/` Playwright suite plus `audit_findings.json`) that exercises and critiques the POS, KDS and money flows. Nothing in this module blocks or re-implements business logic — the audit layers observe and record, while the QA layer verifies.

## Repository Structure

| Component | Path | Role |
|---|---|---|
| `auditlog` addon | `extra-addons/auditlog` | Generic OCA audit-trail engine: rule-driven ORM instrumentation, field-level diff logs, HTTP session/request correlation and autovacuum retention. |
| `la_recaida_audit` addon | `extra-addons/la_recaida_audit` | Domain audit: event taxonomy, append-only SHA-256 hash chain, POS capture hooks, reports, daily reviews, evidence packs, settings and manager dashboards. |
| QA and audit artifacts | `qa/`, `audit_findings.json` | Playwright E2E harness (read-only and guarded write specs) and the machine-readable register of 18 review findings. |

## Architecture

```mermaid
flowchart TB
    subgraph VERIFY["Verification layer — outside Odoo"]
        QA["qa/ Playwright E2E harness"]
        AF["audit_findings.json — 18 findings"]
    end

    subgraph DOMAIN["Domain audit layer — extra-addons/la_recaida_audit"]
        TAX["Audit taxonomy and events<br/>lr.audit.kind / reason / event"]
        CAP["POS audit operational capture"]
        REP["Audit reporting and review"]
        SET["Company audit settings"]
        ASSETS["Audit POS UI assets"]
    end

    subgraph ENGINE["Generic audit engine — extra-addons/auditlog"]
        RULE["auditlog.rule"]
        LOG["auditlog.log / log.line"]
        HTTP["auditlog.http.session / request"]
        VAC["auditlog.autovacuum"]
    end

    subgraph BIZ["Business add-ons under audit"]
        POS["POS, KDS, inventory,<br/>employees, pos_admin"]
    end

    POS -->|"patched create / read / write / unlink"| RULE
    RULE --> LOG
    RULE --> HTTP
    VAC -->|"purges logs beyond retention"| LOG
    LOG -->|"low-level technical trail"| TAX
    POS -->|"voids, overrides, cash drawers, PIN failures, offline scans"| CAP
    CAP --> TAX
    TAX --> REP
    TAX --> ASSETS
    REP --> ASSETS
    SET --> TAX
    SET --> REP
    QA -->|"asserts UI and money flows over HTTP"| POS
    AF -->|"reviews defect-prone code paths"| POS
    AF -.->|"coverage gaps in evidence"| TAX
```

### Capture and reporting flow

```mermaid
sequenceDiagram
    participant U as POS user or UI
    participant B as Business add-on model
    participant A as auditlog.rule
    participant L as auditlog.log
    participant E as lr.audit.event
    participant R as Reports, reviews, packs, dashboards

    U->>B: create / write / unlink
    B->>A: patched ORM interceptor
    A->>L: log with field diff, HTTP session and request
    B->>E: _lr_log(kind_code, ...) domain event
    E->>E: seal SHA-256 hash chain per company
    E->>R: immutable evidence
    R-->>U: dashboard, daily review, evidence pack
```

The two layers are complementary, not redundant: `auditlog` answers *who changed which field, when, from which HTTP request* for any model, while `la_recaida_audit` answers *what business event occurred, with what justification, and can we prove it later* — with a minimum five-year retention floor and per-company hash chaining. The QA layer sits outside both: the Playwright harness verifies the POS/KDS against a running staging instance (writes gated behind `QA_ALLOW_WRITES=1`), and `audit_findings.json` records priority-ranked defects against the KDS and split-check code paths.

## Core Components

| Component | Documentation | Main responsibility |
|---|---|---|
| Auditlog addon | [auditlog_addon.md](audit_compliance_and_quality_assurance/auditlog_addon.md) | Model-agnostic audit engine: `auditlog.rule` method patching, `full`/`fast` diff capture, log and HTTP-context models, security groups, autovacuum and retention. |
| La Recaída audit addon | [la_recaida_audit_addon.md](audit_compliance_and_quality_assurance/la_recaida_audit_addon.md) | Audit taxonomy and immutable events, POS operational capture, canonical reporting and review, evidence packs, company settings, dashboards and POS UI assets. |
| QA and audit | [qa_and_audit.md](audit_compliance_and_quality_assurance/qa_and_audit.md) | Playwright E2E harness (screens, KDS, inventory, employees, charge, split, refund) and the triage-oriented findings register. |

## Key Design Principles

- **Evidence, not enforcement.** Capture hooks never re-validate permissions and never break a sale, void or cash close; a missing event kind yields an empty recordset.
- **Immutable, verifiable trail.** `lr.audit.event` rows are append-only and sealed into a per-company SHA-256 hash chain, with a five-year retention floor, while `auditlog.autovacuum` handles generic technical-log retention.
- **Single source of truth for numbers.** Business calculations live in `lr.audit.report` and are reused by the dashboard, POS console, reviews and exports.
- **One audit rule per model.** `auditlog.rule` enforces a unique rule per model; provisioning is idempotent (search-then-create) across `la_recaida_pos_admin`, `la_recaida_inventory` and the repair scripts.
- **Fail-soft verification.** The QA harness defaults to staging, serialises runs with `workers: 1` / `retries: 0`, and refuses to perform writes without explicit opt-in, so verification never contaminates production data.