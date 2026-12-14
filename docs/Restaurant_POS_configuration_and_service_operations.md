# Restaurant POS Configuration and Service Operations

The `Restaurant_POS_configuration_and_service_operations` area groups the Odoo addons that configure La Recaída’s restaurant POS and run service-time operations. It is composed of three addons under `extra-addons/`:

- `la_recaida_pos_config` — the terminal configuration control center, scheduled menus, modifier limits, and configuration backup/restore.
- `la_recaida_pos_standard` — the venue-level standard that authoritatively propagates operational toggles to each `pos.config` and gates reservations and KDS behavior.
- `la_recaida_pos_ops` — the service-operations layer for reservations, floor/table state, server-first split checks, audited POS operations, notices, order lifecycle, and guarded sent-line deletion.

The module sits between core Odoo POS functionality and the surrounding La Recaída platform addons such as branding, KDS printing, employee capabilities/approvals, POS administration, and audit logging.

## Architecture

```mermaid
flowchart TB
    subgraph MOD["Restaurant POS configuration and service operations"]
        CFG["la_recaida_pos_config<br/>Control center, menus, modifier limits, backup/restore"]
        STD["la_recaida_pos_standard<br/>Venue standard and propagation"]
        OPS["la_recaida_pos_ops<br/>Reservations, tables, splits, audit, notices"]
    end

    subgraph EXT["Platform and sibling addons"]
        CORE["point_of_sale / pos_restaurant / pos_hr"]
        BRAND["la_recaida_branding<br/>Manager authority and POS shell"]
        KDS["la_recaida_kds<br/>Printers, stations, sent state"]
        EMP["la_recaida_employees<br/>Capabilities and PIN approvals"]
        ADM["la_recaida_pos_admin<br/>Admin console and auto-86"]
        AUDIT["la_recaida_audit / auditlog<br/>Field-level audit trail"]
    end

    STD -->|"assigns and propagates toggles"| CFG
    STD -->|"gates reservations"| OPS
    STD -->|"gates KDS command material"| KDS
    STD -->|"writes lr_auto_86"| ADM

    CFG -->|"settings, menu schedules, backup"| CORE
    CFG -->|"manager checks and UI patches"| BRAND
    CFG -->|"KDS printers and stations"| KDS

    OPS -->|"uses configuration and split flag"| CFG
    OPS -->|"manager authority and notices"| BRAND
    OPS -->|"capabilities and PIN approvals"| EMP
    OPS -->|"sent-line and split KDS state"| KDS
    OPS -->|"POS operations and notices"| AUDIT
```

`la_recaida_pos_config` owns the configuration surface exposed to administrators. `la_recaida_pos_standard` is the orchestration layer: it maps one `lr.pos.standard` record onto real `pos.config` fields and evaluates live gates for reservations and KDS command generation. `la_recaida_pos_ops` consumes those settings during service and records privileged actions in `lr.pos.operation`, with notice persistence in `lr.pos.notice`.

### Capability map

```mermaid
flowchart LR
    subgraph CFG["la_recaida_pos_config"]
        C1["Control center"]
        C2["Backup / restore"]
        C3["Scheduled menus"]
        C4["Modifier limits"]
    end

    subgraph STD["la_recaida_pos_standard"]
        S1["lr.pos.standard"]
        S2["post_init_hook"]
        S3["_lr_apply_standard"]
        S4["Live gates: KDS and reservations"]
    end

    subgraph OPS["la_recaida_pos_ops"]
        O1["Reservations and floor state"]
        O2["Server-first split check"]
        O3["Audited operations and notices"]
        O4["Order lifecycle and order type"]
    end

    S2 --> S1
    S1 --> S3
    S3 -->|"mapped pos.config fields"| C1
    S4 -->|"reservation gate"| O1
    S4 -->|"KDS gate"| KDS["KDS preparation"]
    O1 -->|"configuration and reservation rules"| C1
    O2 -->|"lr_split_enabled"| C1
    O3 -->|"branding notice recorder"| BR["la_recaida_branding"]
```

## Core components documentation

| Component | Documentation | Main responsibility |
| --- | --- | --- |
| `la_recaida_pos_config` | [la_recaida_pos_config_addon](<Restaurant_POS_configuration_and_service_operations/la_recaida_pos_config_addon.md>) | Control center based on `res.config.settings`, per-terminal checklist parameters, scheduled `lr.pos.menu`, modifier min/max limits, manager write protection, and JSON backup/restore via `lr.config.export` / `lr.config.import`. |
| `la_recaida_pos_standard` | [la_recaida_pos_standard_addon](<Restaurant_POS_configuration_and_service_operations/la_recaida_pos_standard_addon.md>) | Authoritative `lr.pos.standard` record, `post_init_hook` assignment, propagation into `pos.config`, and live gates for reservations and KDS command material. |
| `la_recaida_pos_ops` | [la_recaida_pos_ops_addon](<Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon.md>) | Reservation and table state management, server-first split/combine/undo operations, audited `lr.pos.operation` records, POS notices, service timing, order type normalization, and sent-line deletion approval. |

## Operational notes

- Configuration changes are applied through `la_recaida_pos_config` and then consumed by the POS runtime; backup/restore is scoped to terminal `pos.config` values, KDS printers, POS categories, and checklist parameters.
- The standard is authoritative: changing a toggle on `lr.pos.standard` reapplies mapped values to linked `pos.config` records. Live gates fail open when a POS has no active standard.
- Service operations are server-first and audited. Split checks, table state changes, reservations, sent-line deletions, and approvals create traceable `lr.pos.operation` rows, while cashier-visible errors can be persisted through `lr.pos.notice`.