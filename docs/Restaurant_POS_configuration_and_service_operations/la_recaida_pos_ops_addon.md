# La Recaída POS Ops (`la_recaida_pos_ops`)

`la_recaida_pos_ops` is the **service-operations layer** of the La Recaída restaurant POS.
Where [la_recaida_pos_config_addon](la_recaida_pos_config_addon.md) configures the POS and
[la_recaida_pos_standard_addon](la_recaida_pos_standard_addon.md) governs standards/behaviour,
this addon owns what happens **during service**: table reservations, floor/table state,
split checks, the audited operation log, the POS notice log, the per-order service clock and
the guarded deletion of lines already sent to the kitchen/bar.

It is the module that turns a generic Odoo `pos.order` into a **restaurant check** and that
records *who did what, when and why* during a shift.

---

## 1. Purpose and scope

| Capability | Model / entry point | Why it exists |
|---|---|---|
| Simple table reservations | `lr.table.reservation`, `pos.config.lr_reservation_create/cancel/no_show` | Book a table with a time window, prevent double-booking, and auto-seat the reservation when the check is opened |
| Floor/table state machine | `restaurant.table.lr_floor_state`, `pos.config.lr_table_set_state` | "Cuenta pedida", "Por limpiar", "Bloqueada", "Se fue sin pagar" with audit trail and dead-man behaviour |
| Server-first split check | `pos.config.lr_split_apply`, `lr_checks_combine`, `lr_checks_undo`, `lr_split_snapshot` | Split/merge checks on the **server**, so the POS never invents lines or amounts locally |
| Audited POS operation log | `lr.pos.operation` | One row per structural/privileged operation, with requester, approver, reason and payload |
| POS notice/error log | `lr.pos.notice` + `lr_log` RPC + purge cron | Persist what the cashier saw on screen so the shop can fix systemic errors |
| Service clock on the order | `pos.order.lr_opened_at`, `lr_closed_at`, `lr_service_minutes` | Measure table times (and "se fue sin pagar" abandonment) |
| Order type | `pos.order.lr_order_type` (`dine_in`/`takeout`/`delivery`) | A table can hold a take-away check |
| Sent-line deletion with approval | `pos.order.line.lr_delete_sent_line` | Deleting a line already sent to a station requires a reason and, if the cashier lacks the capability, a manager PIN |
| Preset override after send | `lr.pos.operation.lr_log_preset_override` | Retagging an already-sent check (Bar / Take away / Dine in) is manager-only and audited |

### Manifest facts

| Key | Value |
|---|---|
| Name / version | `La Recaída POS Ops` / `20.0.2.0.2` |
| Category | Point of Sale |
| Depends | `point_of_sale`, `pos_restaurant`, `la_recaida_branding`, `la_recaida_kds`, `la_recaida_pos_config`, `la_recaida_employees` |
| Data | `security/la_recaida_pos_ops_security.xml`, `security/ir.access.csv`, `data/notice_data.xml`, `views/notice_views.xml`, `views/report_views.xml` |
| Assets | `point_of_sale._assets_pos` (JS + OWL templates + CSS), `web.assets_tests` (tours) |
| License | LGPL-3 |

The manifest (`extra-addons/la_recaida_pos_ops/__manifest__.py`) is the authoritative list of
data files and bundles; `__init__.py` only loads `models`.

---

## 2. Architecture overview

```mermaid
flowchart TB
    subgraph Frontend["POS frontend (point_of_sale._assets_pos)"]
        FR["floor_reservation.js<br/>table tile status"]
        GC["guest_count.js<br/>stay in FloorScreen"]
        OT["order_type.js<br/>LrSalonCart type buttons"]
        NL["notice_log.js<br/>localStorage queue"]
        DSL["delete_sent_line.js<br/>reason + PIN"]
        SL["split_lineage.js<br/>block native split"]
        SS["split_screen.js<br/>LrSplitScreen"]
    end

    subgraph Backend["Odoo models"]
        RSV["lr.table.reservation<br/>reservation.py"]
        TBL["restaurant.table<br/>table_state.py + reservation.py"]
        CFG["pos.config<br/>reservation / table / split RPCs"]
        ORD["pos.order<br/>pos_order.py"]
        LIN["pos.order.line<br/>pos_order_line.py"]
        OPS["lr.pos.operation<br/>operation.py"]
        NOT["lr.pos.notice<br/>notice.py"]
    end

    subgraph Platform["Platform dependencies"]
        EMP["la_recaida_employees<br/>capabilities + PIN approval"]
        KDS["la_recaida_kds<br/>kds_sent_at / kds_state"]
        BRD["la_recaida_branding<br/>lr_is_pos_manager, notify"]
    end

    FR --> CFG
    FR --> TBL
    GC --> CFG
    OT --> ORD
    NL --> NOT
    DSL --> LIN
    SL --> SS
    SS --> CFG

    CFG --> RSV
    CFG --> TBL
    CFG --> ORD
    CFG --> OPS
    RSV --> TBL
    ORD --> OPS
    ORD --> TBL
    LIN --> OPS
    LIN --> EMP
    CFG --> BRD
    LIN --> KDS
```

### Design rules that shape the code

1. **Server-first structural operations.** Child checks are only created by
   `pos.config.lr_split_apply`; the native `SplitBillScreen` is neutralised in
   `split_lineage.js` and `pos.order._get_open_order` refuses to create split children from a
   client payload. The frontend reloads IndexedDB after a structural change instead of
   recomputing totals locally.
2. **Never trust the RPC context or payload.** `lr.pos.operation.log` overwrites `user_id`
   and `company_id` with the current environment; `lr.pos.notice.lr_log` whitelists keys,
   truncates lengths and resolves `config_id`/`session_id`/`order_id` only if the records
   belong to the current company.
3. **Capability checks live on the server.** Manager-only paths raise `AccessError` even when
   the button is hidden: `lr_is_pos_manager()` (from `la_recaida_branding`) is the single
   authority for "encargado".
4. **Internal writes bypass user-facing guards with unforgeable sentinels.** The
   `_LR_SKIP_CAPACITY` object (`la_recaida_employees`) and `_LR_KDS_INTERNAL`
   (`la_recaida_kds`) are Python-only identity objects, never booleans, so a JSON-RPC client
   cannot pass them in `context`.
5. **Audit everything privileged.** Split, combine, undo, table state changes, reservation
   lifecycle, abandonments, sent-line deletions and approvals all write an
   `lr.pos.operation` row before or alongside the mutation.

---

## 3. Sub-module documentation

Every capability listed above is documented in depth in one of the four sub-module pages
below. They are written to be read independently: this page stays an architecture map and
never duplicates their implementation detail.

| Sub-module | Documentation | Scope |
|---|---|---|
| Reservations and floor/table state | [la_recaida_pos_ops_addon_table_service](la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_table_service.md) | `lr.table.reservation`, the one-hour reservation window, the `restaurant.table` floor state machine, the "se fue sin pagar" abandonment flow, and the floor-plan UI patches |
| Split check (server-first) | [la_recaida_pos_ops_addon_split_check](la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_split_check.md) | `lr_split_apply`/`lr_checks_combine`/`lr_checks_undo`/`lr_split_snapshot`, idempotency by `operation_uuid`, row locking, KDS-aware quantity moves, `LrSplitScreen` and the native-split blocker |
| Audited operations and POS notices | [la_recaida_pos_ops_addon_operation_audit_and_notices](la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_operation_audit_and_notices.md) | `lr.pos.operation` (log API, approvals), `lr.pos.notice` (dedupe, rate limit, purge cron), the browser queue, the sent-line deletion flow and the data migrations |
| Order lifecycle and order type | [la_recaida_pos_ops_addon_order_lifecycle](la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_order_lifecycle.md) | `pos.order` service clock and split lineage, `lr_order_type` normalisation, reservation auto-seating on check open, `pos.order.line` capability guard and the order-type buttons in the Salón cart |

---

## 4. Data model

```mermaid
erDiagram
    RESERVATION ||--|| RESTAURANT_TABLE : "books"
    RESERVATION |o--|| POS_ORDER : "seats into"
    POS_ORDER ||--o{ POS_ORDER_LINE : "contains"
    POS_ORDER ||--o{ POS_ORDER : "lr_split_root_id"
    POS_ORDER ||--o{ LR_POS_OPERATION : "source/target"
    RESTAURANT_TABLE ||--o{ LR_POS_OPERATION : "table_id"
    POS_CONFIG ||--o{ LR_POS_NOTICE : "config_id"
    POS_SESSION ||--o{ LR_POS_NOTICE : "session_id"

    LR_TABLE_RESERVATION {
        m2o table_id
        char partner_name
        int party_size
        datetime start_at
        datetime end_at
        selection state
        m2o order_id
        m2o company_id
    }
    RESTAURANT_TABLE {
        selection lr_floor_state
        datetime lr_floor_state_since
        char lr_floor_state_note
        int lr_attention_min
        selection lr_reservation_state
        char lr_reservation_label
    }
    POS_ORDER {
        selection lr_order_type
        datetime lr_opened_at
        datetime lr_closed_at
        float lr_service_minutes
        boolean lr_abandoned
        m2o lr_split_root_id
        m2o lr_split_parent_id
        boolean lr_is_split_child
        char lr_check_label
    }
    LR_POS_OPERATION {
        selection operation_type
        m2o source_order_id
        m2o target_order_id
        m2o requester_id
        m2o approver_id
        boolean is_approval
        char reason
        text payload
    }
    LR_POS_NOTICE {
        selection level
        char title
        text message
        text hint
        text technical
        int count
        datetime last_seen
    }
```

### New / extended models at a glance

| Model | Type | Key additions |
|---|---|---|
| `lr.table.reservation` | **new** | Reservation of a `restaurant.table` with `start_at`/`end_at`, state (`reserved`, `seated`, `cancelled`, `no_show`) and optional `order_id` |
| `lr.pos.operation` | **new** | Audit row: 25 `operation_type` values, source/target order, lines, qty, reservation, table, `requester_id`, `approver_id`, `is_approval`, `reason`, `payload` |
| `lr.pos.notice` | **new** | Persisted POS error/warning with `level`, `title`, `message`, `hint`, `technical`, `count`, `last_seen`, cashier/station/session/order context |
| `restaurant.table` | extended | `lr_floor_state`, `lr_floor_state_since`, `lr_floor_state_user_id`, `lr_floor_state_note`, `lr_attention_min`, reservation compute fields |
| `pos.order` | extended | Order type, service clock, split lineage (`lr_split_root_id`, `lr_split_parent_id`, `lr_is_split_child`, `lr_check_label`) |
| `pos.order.line` | extended | `_lr_check_sent_line_delete`, `lr_delete_sent_line` |
| `pos.config` | extended | `lr_split_enabled`, `lr_can_manage_tables`, plus all reservation/table/split RPC entry points |

---

## 5. Security and access

`extra-addons/la_recaida_pos_ops/security/ir.access.csv`:

| Model | `group_pos_user` | `group_pos_manager` |
|---|---|---|
| `lr.table.reservation` | read | full |
| `lr.pos.operation` | — | full |
| `lr.pos.notice` | create + read | read, update, delete |

`extra-addons/la_recaida_pos_ops/security/la_recaida_pos_ops_security.xml` adds multi-company
`ir.access` domain rules (`company_id in company_ids + [False]`) for all three models.

Because cashiers have no direct write access to these models, the RPCs elevate selectively with
`sudo()` **after** validating ownership, company and role — for example `pos.order.create`
seats a reservation through `reservation.sudo().write(...)` because the cashier syncing the
check only has read access on reservations.

### Manager authority

`self.env.user.lr_is_pos_manager()` (defined in
[la_recaida_branding_addon](../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md))
is the only "is this an encargado" test used here: it accepts
`point_of_sale.group_pos_manager` or `base.group_system` (the break-glass path).

---

## 6. UI surfaces

| Surface | Asset | Notes |
|---|---|---|
| Floor plan tile | `static/src/xml/table_status.xml`, `static/src/css/table_status.css`, `floor_reservation.js` | Extends `pos_restaurant.floor_screen_element`: status label, elapsed timer, delayed flag, "Se fue" action, quick state buttons |
| Salón cart | `order_type.js`, `table_status.xml` | Order-type buttons (Mesa / Para llevar / Domicilio) injected after `.lr-salon-cart-head` |
| Split screen | `split_screen.js`, `static/src/xml/split_screen.xml`, `static/src/css/split_screen.css` | New POS page `LrSplitScreen` registered in `pos_pages` at `/pos/ui/<config>/split/{orderUuid}` |
| Product screen | `delete_sent_line.js`, `split_lineage.js` | Reason + PIN popups when removing a sent line; rerouting the split button to `LrSplitScreen` |
| Notice queue | `notice_log.js` | Registers a recorder via `setNoticeRecorder` from the branding addon; flushes batches to `lr.pos.notice.lr_log` |

Backend menus (managers only) come from `views/report_views.xml` and `views/notice_views.xml`:
*Punto de venta → Reportes de mesa → Tiempos de mesa / Cuentas abandonadas*,
*Aprobaciones por encargado*, and *Avisos y errores*.

---

## 7. Integration with sibling addons

```mermaid
flowchart LR
    OPS["la_recaida_pos_ops"] --> BRD["la_recaida_branding"]
    OPS --> EMP["la_recaida_employees"]
    OPS --> KDS["la_recaida_kds"]
    OPS --> CFG["la_recaida_pos_config"]
    BRD --> EMP
    KDS --> CFG
    EMP --> CFG
```

| Dependency | What this module consumes |
|---|---|
| [la_recaida_branding_addon](../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md) | `res.users.lr_is_pos_manager()`, `setNoticeRecorder`, `lrNotifyError`, `errorMessage`, `LrSalonCart`, `LrGlyph` |
| [la_recaida_employees_addon](../Workforce_and_inventory_resource_controls/la_recaida_employees_addon.md) | `_LR_SKIP_CAPACITY`, `hr.employee._lr_actor_employee()`, `_lr_has_capability()`, `_lr_approver_from_pin()`, `_lr_log_approval()` — every approval row written to `lr.pos.operation` comes from here |
| [la_recaida_kds_addon](../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md) | `kds_sent_at`, `kds_state`, `lr_kds_event`, `_LR_KDS_INTERNAL` — used by the sent-line deletion guard and by split moves that must not print a second ticket |
| [la_recaida_pos_config_addon](la_recaida_pos_config_addon.md) | POS configuration control centre and menu scheduling (this module adds `lr_split_enabled`) |
| [la_recaida_pos_admin_addon](../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon.md) | Order/session hooks that coexist with the service clock and split lineage |
| [la_recaida_audit_addon](../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon.md) + [auditlog_addon](../Audit_capture,_reporting,_and_compliance/auditlog_addon.md) | Field-level audit trail; `lr.pos.operation` is the POS-specific, human-readable complement |

---

## 8. Data migrations

| Version | Script | Work |
|---|---|---|
| `20.0.1.5.0` | `migrations/20.0.1.5.0/backfill_opened_at.py` | Sets `lr_opened_at` (`date_order` or `create_date`) on draft orders that predate the service clock |
| `20.0.2.0.2` | `migrations/20.0.2.0.2/backfill_approvers.py` | Parses `solicitante=<id>` / `aprobador=<id>` out of old `lr.pos.operation.payload` strings into `requester_id` / `approver_id` so the approvals report is not empty after upgrade |

Both are idempotent (`if not version: return`, searches over falsy fields only).

---

## 9. Operational notes

- **Notice retention** is controlled by the `ir.config_parameter`
  `la_recaida_pos_ops.notice_retention_days` (default **90**); the daily cron
  `cron_lr_pos_notice_purge` (`data/notice_data.xml`) calls `_cron_purge_notices` and deletes
  up to 5000 rows per run.
- **Partial indexes and locking.** `lr_split_apply` takes `SELECT ... FOR UPDATE` on the source
  `pos_order` row so two concurrent split requests cannot both move the same quantities; the
  `operation_uuid` payload key makes retries return the existing child instead of creating a
  duplicate.
- **No optimistic UI on privileged actions.** Deleting a sent line, splitting, combining and
  abandoning a table all wait for the server; on failure the local state is left untouched and
  the user gets `lrNotifyError`.
- **Recovering a stuck split.** `lr_checks_data` lists open checks with `has_children` and
  `can_combine` flags; `lr_checks_undo` refuses if any child already has payments.
- **Tests / QA.** Tours are registered under `web.assets_tests`; the repository QA harness lives
  in `qa/package.json` (see [repository_tooling_and_config](../Engineering,_deployment,_recovery,_and_data_lifecycle/repository_tooling_and_config.md)).
