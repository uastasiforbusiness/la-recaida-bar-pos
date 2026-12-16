# La Recaída Audit Addon (`la_recaida_audit_addon`)

`la_recaida_audit_addon` is the business-level audit layer for La Recaída’s restaurant POS. It captures economically and operationally sensitive POS facts as immutable, hash-chained `lr.audit.event` records, maintains the catalog of event kinds and reasons, produces verifiable evidence packs, and exposes read-only reporting through a back-office dashboard, daily review checklists, CSV/PDF exports, and an in-POS auditor console.

The addon is designed to **observe, not block**: audit emission fails open when a catalog entry is missing, and audit failures must never prevent a sale, payment, void, or cash close. It is an Odoo 20 application that depends on `point_of_sale`, `pos_hr`, `auditlog`, and the La Recaída POS, branding, operations, admin, employee, KDS, and inventory addons.

## Purpose

- Capture POS audit evidence for voids, overrides, PIN failures, cash-drawer differences, session reconciliation, tips, offline/clock anomalies, and related operations.
- Store events in an append-only ledger with hash-chain verification and minimum retention rules.
- Provide an event-kind and reason catalog that drives compliance checks such as required reasons and approver separation.
- Generate portable evidence packs with CSV, manifest, and chain verification.
- Offer read-only reporting: per-employee exception reports, dashboards, daily review checklists, CSV/PDF exports, and scheduled email delivery.
- Expose the same audit data inside the POS through an “Auditoría” tab and a failed-PIN reporter.

## Architecture

```mermaid
flowchart TB
    subgraph Producers["POS and operational producers"]
        OPS["Operations, PIN approval and overrides"]
        CASH["Cash drawer and session close"]
        ORD["Orders, tips, KDS times and offline scan"]
    end

    subgraph Addon["la_recaida_audit addon"]
        POSINT["POS audit integration<br/>capture hooks, console RPC and exports"]
        CAT["Audit catalog and events<br/>lr.audit.kind / reason / event / pack"]
        RPT["Review, reporting and dashboard<br/>lr.audit.report / dashboard / review"]
        CFG["Company and POS configuration<br/>retention, thresholds and delivery policy"]
        FE["Frontend assets<br/>dashboard, POS panel and PIN reporter"]
    end

    subgraph Outputs["Consumers and outputs"]
        UI["Back-office dashboard and POS Auditoria tab"]
        OUT["CSV / PDF reports, evidence packs and scheduled email"]
    end

    OPS --> POSINT
    CASH --> POSINT
    ORD --> POSINT
    POSINT --> CAT
    CAT --> RPT
    CFG --> CAT
    CFG --> RPT
    FE --> POSINT
    FE --> RPT
    RPT --> UI
    RPT --> OUT
```

The main event path is producer → POS audit integration → immutable `lr.audit.event` ledger → read-only reporting and review. Configuration supplies POS thresholds, review policy, retention years, company hash-chain anchors, and delivery settings.

```mermaid
sequenceDiagram
    participant P as POS producer
    participant I as POS audit integration
    participant E as lr.audit.event
    participant C as res.company
    participant R as Reporting and dashboard

    P->>I: POS operation, drawer, tip or offline anomaly
    I->>E: _lr_log(kind_code, ...)
    alt catalog kind exists
        E->>C: seal hash chain using lr_audit_seq
        C-->>E: lr_audit_head_hash
        E-->>I: immutable sealed event
    else catalog kind missing
        E-->>I: empty recordset (audit fails open)
    end
    I-->>P: return without blocking the sale
    E->>R: read-only aggregation for dashboard, report and review
```

## Core component documentation

| Component | Documentation |
| --- | --- |
| Event catalog, immutable ledger, hash chain, compliance and evidence packs | [Audit Catalog and Events](la_recaida_audit_addon/audit_catalog_and_events.md) |
| POS capture hooks for operations, PIN, drawers, sessions, orders, tips and offline anomalies; POS console RPC and exports | [POS Audit Integration](la_recaida_audit_addon/pos_audit_integration.md) |
| Shared reporting helpers, role-aware dashboard, daily review checklist and delivery automation | [Audit Review, Reporting and Dashboard](la_recaida_audit_addon/audit_review_reporting_and_dashboard.md) |
| Manifest/bootstrap wiring, `res.company` chain anchors and delivery policy, `res.config.settings` proxy and POS policy fields | [Audit Company Configuration](la_recaida_audit_addon/audit_company_configuration.md) |
| OWL dashboard, POS audit panel and PIN-failure reporter assets | [Audit Frontend Assets](la_recaida_audit_addon/audit_frontend_assets.md) |