# Audit Capture, Reporting, and Compliance

This module provides the audit foundation for the La Recaída platform. It is composed of two complementary layers:

- **`auditlog_addon`** — a vendored, model-agnostic OCA audit engine that patches Odoo ORM operations at runtime to record who changed a record, when, what changed, and through which operation. It stores field-level logs, HTTP request/session context, and supports retention automation.
- **`la_recaida_audit_addon`** — the restaurant-specific audit application that captures economically and operationally sensitive POS facts as immutable, hash-chained `lr.audit.event` records. It provides an event-kind/reason catalog, compliance checks, evidence packs, read-only reporting, dashboards, daily review checklists, CSV/PDF exports, scheduled delivery, and an in-POS auditor console.

The design goal is **to observe, not block**: audit emission fails open when catalog entries are missing, so audit problems never prevent a sale, payment, void, or cash close. The generic engine is also extended by other addons to bootstrap audit rules for POS, inventory, and related models.

## Architecture

```mermaid
flowchart TB
    subgraph Odoo["Odoo models and operations"]
        OPS["POS operations, cash drawers, sessions, orders, tips, offline anomalies"]
        INV["Inventory and employee changes"]
    end

    subgraph Engine["Generic audit engine: auditlog"]
        RULE["auditlog.rule<br/>runtime ORM patching and filtering"]
        LOGS["auditlog.log and auditlog.log.line<br/>field-level change records"]
        CTX["HTTP session and request context"]
        VAC["autovacuum retention wizard"]
    end

    subgraph Domain["Restaurant audit layer: la_recaida_audit"]
        INT["POS audit integration<br/>capture hooks"]
        CAT["Audit catalog and immutable events<br/>lr.audit.kind, reason, event, pack"]
        RPT["Review, reporting, and dashboard"]
        CFG["Company and POS audit policy"]
        FE["Frontend assets<br/>dashboard, POS audit panel, PIN reporter"]
    end

    subgraph Output["Delivery and interfaces"]
        UI["Back-office dashboard and POS Auditoria tab"]
        EXP["CSV, PDF, evidence packs, scheduled email"]
    end

    OPS -->|"POS events"| INT
    OPS -->|"ORM operations"| RULE
    INV -->|"ORM operations"| RULE
    RULE --> LOGS
    CTX --> LOGS
    VAC --> LOGS
    INT --> CAT
    CFG --> CAT
    CFG --> RPT
    CAT --> RPT
    FE --> INT
    FE --> RPT
    RPT --> UI
    RPT --> EXP
```

The main domain event path is: POS producer → POS audit integration → immutable `lr.audit.event` ledger → read-only reporting and review. Company and POS configuration supplies thresholds, retention years, hash-chain anchors, and delivery policy.

```mermaid
sequenceDiagram
    participant P as POS producer
    participant I as POS audit integration
    participant E as lr.audit.event
    participant C as res.company
    participant R as Reporting and dashboard

    P->>I: POS operation, drawer, tip, or offline anomaly
    I->>E: _lr_log(kind_code, ...)
    alt Catalog kind exists
        E->>C: Seal hash chain using lr_audit_seq
        C-->>E: lr_audit_head_hash
        E-->>I: Immutable sealed event
    else Catalog kind missing
        E-->>I: Empty recordset, audit fails open
    end
    I-->>P: Sale or operation continues
    E->>R: Read-only aggregation for dashboard, report, review
```

## Core components

| Component | Documentation |
| --- | --- |
| Generic OCA audit engine, rules, log storage, and HTTP context | [auditlog_addon](Audit_capture,_reporting,_and_compliance/auditlog_addon.md) |
| Rule engine and runtime ORM patching | [auditlog_addon_rule_engine](Audit_capture,_reporting,_and_compliance/auditlog_addon/auditlog_addon_rule_engine.md) |
| Log and log-line persistence | [auditlog_addon_log_storage](Audit_capture,_reporting,_and_compliance/auditlog_addon/auditlog_addon_log_storage.md) |
| HTTP request/session context, autovacuum, and maintenance | [auditlog_addon_http_context](Audit_capture,_reporting,_and_compliance/auditlog_addon/auditlog_addon_http_context.md) |
| Restaurant audit application overview | [la_recaida_audit_addon](Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon.md) |
| Event catalog, immutable ledger, hash chain, compliance, and evidence packs | [Audit Catalog and Events](Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon/audit_catalog_and_events.md) |
| POS capture hooks, console RPC, and exports | [POS Audit Integration](Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon/pos_audit_integration.md) |
| Shared reporting helpers, dashboard, daily review, and delivery automation | [Audit Review, Reporting and Dashboard](Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon/audit_review_reporting_and_dashboard.md) |
| Manifest wiring, company chain anchors, and POS audit policy | [Audit Company Configuration](Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon/audit_company_configuration.md) |
| OWL dashboard, POS audit panel, and PIN-failure reporter assets | [Audit Frontend Assets](Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon/audit_frontend_assets.md) |