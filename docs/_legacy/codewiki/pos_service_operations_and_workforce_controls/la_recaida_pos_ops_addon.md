# La Recaída POS Ops Addon (`la_recaida_pos_ops`)

Backend + POS-frontend Odoo 20 add-on that implements the **service operations** layer of the
La Recaída bar POS: simple table reservations, floor/table operational state, order-type and
service-time tracking, server-first "split check" (dividir cuenta), a governed deletion of
already-sent lines, and the persistent log of POS notices/errors plus the audited operation log.

It is the parent of `pos_service_operations_and_workforce_controls` and the sibling of
[la_recaida_employees_addon.md](la_recaida_employees_addon.md), which owns employee capabilities
and PIN-based approvals used by this module.

| | |
|---|---|
| **Manifest** | `extra-addons/la_recaida_pos_ops/__manifest__.py` |
| **Version** | `20.0.2.0.2` |
| **Category** | Point of Sale |
| **Odoo depends** | `point_of_sale`, `pos_restaurant`, `la_recaida_branding`, `la_recaida_kds`, `la_recaida_pos_config`, `la_recaida_employees` |
| **Python models** | `lr.pos.notice`, `lr.pos.operation`, `lr.table.reservation`, `pos.order` (ext.), `pos.order.line` (ext.), `pos.config` (ext.), `restaurant.table` (ext.) |
| **POS assets bundle** | `point_of_sale._assets_pos` (7 JS files, 2 XML templates, 2 CSS files) |
| **Test assets** | `web.assets_tests` → `static/tests/tours/*` |

The module ships no new QWeb reports nor base-menu entries of its own: `data/notice_data.xml`
(sequence + retention cron), the two notice views (`views/notice_views.xml`,
`views/report_views.xml`) and the ACL files (`security/la_recaida_pos_ops_security.xml`,
`security/ir.access.csv`) are declared in the manifest but are not part of the extracted
component set — everything else lives in `models/`, `migrations/` and `static/src/js/`.

---

## 1. Purpose and scope

`la_recaida_pos_ops` answers five operational questions in a busy bar:

1. **Who has this table?** — `lr.table.reservation` plus the computed reservation fields on
   `restaurant.table`, so the floor plan paints a table as *Reservada* only while the reservation
   is actually in course (window of one hour before `start_at` until `end_at`).
2. **What is happening to this table right now?** — the `lr_floor_state` machine
   (*Cuenta pedida / Por limpiar / Bloqueada / Se fue sin pagar*), with its own timers and its
   own operations log, driving the colour dot and the elapsed-time counter in the floor plan.
3. **How long has the guest been waiting?** — `lr_opened_at` / `lr_closed_at` /
   `lr_service_minutes` on `pos.order`, evaluated against `restaurant.table.lr_attention_min`.
4. **How do I split a check without client-side magic?** — a **server-first** split: the native
   `SplitBillScreen` is neutralised and only the new `LrSplitScreen` → `pos.config.lr_split_apply`
   path can create child orders, with row-level locking and idempotency by `operation_uuid`.
5. **What happened, and why?** — `lr.pos.operation` (audit trail of every structural action,
   including requester/approver) and `lr.pos.notice` (operator-facing errors persisted for later
   review, fed by a non-blocking localStorage queue).

---

## 2. Architecture

### 2.1 Position in the system

```mermaid
flowchart TB
    subgraph core["Odoo Core"]
        POS["point_of_sale<br/>pos.order / pos.config"]
        REST["pos_restaurant<br/>restaurant.table / floor"]
    end

    subgraph lr["La Recaída add-ons"]
        OPS["la_recaida_pos_ops<br/>(this module)"]
        BRAND["la_recaida_branding<br/>lr_is_pos_manager, notify, LrSalonCart"]
        EMP["la_recaida_employees<br/>capabilities, PIN approval"]
        KDS["la_recaida_kds<br/>kds_sent_at, kds_state"]
        CFG["la_recaida_pos_config<br/>menu scheduling, access guard"]
    end

    subgraph out["Consumers"]
        AUDIT["la_recaida_audit<br/>lr.pos.operation mirror"]
        INV["la_recaida_inventory<br/>lr.pos.operation"]
    end

    POS --> OPS
    REST --> OPS
    BRAND --> OPS
    EMP --> OPS
    KDS --> OPS
    CFG --> OPS
    OPS --> AUDIT
    OPS --> INV
```

Notes on the dependency direction (all declared in the manifest):

* **`la_recaida_branding`** supplies the single authority for "is this user a manager?"
  (`res.users.lr_is_pos_manager()`), the `setNoticeRecorder` hook that the notice queue plugs into,
  and the salon UI components (`LrSalonCart`) patched by `order_type.js`.
* **`la_recaida_employees`** supplies the server-only sentinel `_LR_SKIP_CAPACITY`
  (`models/_security.py`), `hr.employee._lr_has_capability()`, `_lr_actor_employee()` and
  `_lr_approver_from_pin()`. `la_recaida_pos_ops` never re-implements capability logic; it only
  *skips* it for already-authorized structural operations (split/combine/undo).
* **`la_recaida_kds`** supplies `kds_sent_at`, `kds_state`, `kds_station` and the private internal
  sentinel `_LR_KDS_INTERNAL`. The KDS guards (`write()` rejecting client writes to `kds_*`) are the
  reason split-copy lines must be copied with `lr_skip_kds_print` plus an explicit `kds_state`
  decision.
* **`lr.pos.operation`** is the shared audit spine: it is defined here and read/rewritten by
  `la_recaida_inventory` (which adds fields to it) and by `la_recaida_audit`
  (`lr.pos.operation` capture).

### 2.2 Internal layering

```mermaid
flowchart LR
    subgraph fe["POS frontend (static/src/js)"]
        NL["notice_log.js<br/>queue + flush"]
        FR["floor_reservation.js<br/>FloorPlan patch"]
        GC["guest_count.js<br/>stay in Salón"]
        OT["order_type.js<br/>dine_in / takeout / delivery"]
        SL["split_lineage.js<br/>blocks native split"]
        SS["split_screen.js<br/>LrSplitScreen"]
        DS["delete_sent_line.js<br/>reason + manager PIN"]
    end

    subgraph be["Server models (models/)"]
        NOTICE["lr.pos.notice<br/>notice.py"]
        OP["lr.pos.operation<br/>operation.py"]
        ORDER["pos.order<br/>pos_order.py"]
        LINE["pos.order.line<br/>pos_order_line.py"]
        RES["lr.table.reservation<br/>reservation.py"]
        TBL["restaurant.table<br/>table_state.py"]
        SPLIT["pos.config split RPCs<br/>split_check.py"]
    end

    NL -->|"lr_log batch RPC"| NOTICE
    FR -->|"lr_table_set_state / lr_table_mark_abandoned"| SPLIT
    FR -->|"lr_reservations_data"| RES
    DS -->|"lr_delete_sent_line"| LINE
    SS -->|"lr_split_snapshot / lr_split_apply"| SPLIT
    SL -->|"navigate LrSplitScreen"| SS
    OT -->|"syncAllOrders"| ORDER
    SPLIT --> ORDER
    SPLIT --> OP
    ORDER --> OP
    LINE --> OP
    RES --> OP
    TBL --> OP
```

Every server entry point is a public `@api.model` method on `pos.config` / `pos.order.line` /
`lr.pos.notice`, i.e. reachable by JSON-RPC from the browser, so **all of them re-validate**
identity, company, configuration ownership and state on the server. The recurring defensive
patterns across the module are:

| Pattern | Where | Why |
|---|---|---|
| Coerce-and-reject scalar parsing (`_lr_split_int`, `_lr_reservation_int`, …) | `split_check.py`, `reservation.py` | Rejects `bool`, `None`, `NaN`, non-integral floats and `<= 0` ids — no truthiness shortcuts on RPC input. |
| Environment-derived authorship | `LrPosOperation.log()` forces `user_id`/`company_id` from `self.env`; `LrPosNotice.lr_log()` does the same | A caller cannot attribute an operation to another user or company. |
| `sudo()` only for writes that were already authorized | Notice creation, reservation state change from `pos.order.create/write`, table state writes | Cashiers have read-only access to those models; the authorisation happened one layer above. |
| Internal sentinels in context | `_LR_SKIP_CAPACITY`, `_LR_KDS_INTERNAL` | The JSON-RPC context is client-controlled, so a boolean flag is not a trust boundary; only Python code can pass an `object()` instance. |
| Re-read after lock / replay check | `lr_split_apply` | Row lock (`SELECT … FOR UPDATE`) serialises concurrent splits; the same `operation_uuid` returned twice yields the existing child. |
| "Server-first" ordering | `lr_split_apply` is the only place that creates `lr_is_split_child` orders | A client-side split cannot invent parentless child orders on sync. |

### 2.3 Data model

```mermaid
erDiagram
    RESTAURANT_TABLE ||--o{ LR_TABLE_RESERVATION : "lr_reservation_ids"
    RESTAURANT_TABLE ||--o{ POS_ORDER : "table_id"
    LR_TABLE_RESERVATION ||--o| POS_ORDER : "order_id (seated)"
    POS_ORDER ||--o{ POS_ORDER : "lr_split_root_id / lr_split_parent_id"
    POS_ORDER ||--o{ POS_ORDER_LINE : "lines"
    LR_POS_OPERATION }o--|| POS_ORDER : "source_order_id / target_order_id"
    LR_POS_OPERATION }o--|| RESTAURANT_TABLE : "table_id"
    LR_POS_OPERATION }o--|| LR_TABLE_RESERVATION : "reservation_id"
    LR_POS_OPERATION }o--o{ POS_ORDER_LINE : "line_ids"
    LR_POS_NOTICE }o--|| POS_CONFIG : "config_id"
    LR_POS_NOTICE }o--|| POS_SESSION : "session_id"
    LR_POS_NOTICE }o--|| POS_ORDER : "order_id"
```

New fields introduced on existing models:

| Model | Field | Type | Purpose |
|---|---|---|---|
| `restaurant.table` | `lr_reservation_state`, `lr_reservation_label`, `lr_reservation_party_size` | computed | Reservation badge in the floor plan; exposed through `_load_pos_data_fields`. |
| `restaurant.table` | `lr_floor_state`, `lr_floor_state_since`, `lr_floor_state_user_id`, `lr_floor_state_note`, `lr_attention_min` (default 45) | stored | Operational floor state + the delay threshold that turns a table "demorada". |
| `pos.config` | `lr_split_enabled` | stored boolean | Per-POS switch for the split-check feature. |
| `pos.config` | `lr_can_manage_tables` | computed | Whether the current user may manage tables (read from the floor plan). |
| `pos.order` | `lr_order_type` (required, default `dine_in`), `lr_opened_at`, `lr_closed_at`, `lr_service_minutes`, `lr_abandoned`, `lr_abandon_reason`, `lr_is_split_child`, `lr_split_root_id`, `lr_split_parent_id`, `lr_check_label` | stored/computed | Order type, service clock, abandonment, split lineage. |
| `pos.order.line` | *(none)* | — | Uses the KDS fields (`kds_sent_at`, `kds_state`, …) owned by `la_recaida_kds`. |

---

## 3. Core code components (module entry points)

| File | Component | Role |
|---|---|---|
| `extra-addons/la_recaida_pos_ops/__init__.py` | `from . import models` | Registers the model package. |
| `extra-addons/la_recaida_pos_ops/__manifest__.py` | manifest | Dependencies, `data` (security, notice data/views), and the ordered `point_of_sale._assets_pos` asset list — order matters: `notice_log.js` → `floor_reservation.js` → `guest_count.js` → `order_type.js` → table_status XML/CSS → split screen XML/JS/CSS → `split_lineage.js` → `delete_sent_line.js`. |
| `extra-addons/la_recaida_pos_ops/models/__init__.py` | — | Imports `notice`, `operation`, `pos_order`, `pos_order_line`, `reservation`, `split_check`, `table_state`. |
| `extra-addons/la_recaida_pos_ops/migrations/20.0.1.5.0/backfill_opened_at.py` | `migrate` | Backfills `lr_opened_at` on open orders from `date_order`/`create_date` (see the order lifecycle sub-module). |
| `extra-addons/la_recaida_pos_ops/migrations/20.0.2.0.2/backfill_approvers.py` | `migrate` | Rebuilds `requester_id`/`approver_id` by regex-parsing legacy `solicitante=<id>` / `aprobador=<id>` payloads (see the operation audit sub-module). |

Both migrations short-circuit on `if not version: return`, so they are no-ops on a fresh install.

---

## 4. Sub-modules

### 4.1 Notice and error logging — [la_recaida_pos_ops_notice_logging.md](la_recaida_pos_ops_addon/la_recaida_pos_ops_notice_logging.md)

`lr.pos.notice` (`models/notice.py`) is the durable store for every warning/error shown in the POS,
and `static/src/js/notice_log.js` is the browser half that feeds it. The frontend keeps a
`localStorage` queue (`lr_pos_notice_queue`, capped at 200 entries), batches at 20 payloads every
1.5 s, retries up to 5 times and **never** blocks the till or re-raises a logging failure. The
server sanitises the batch (unknown keys dropped, text truncated per-field, author/company taken from
the environment), deduplicates on `(user, company, level, title, message, config, order)` inside a
10-minute window (incrementing `count`), enforces a budget of 60 notices per user per hour, and
purges rows older than `la_recaida_pos_ops.notice_retention_days` (default 90) via
`_cron_purge_notices`.

### 4.2 Audited operations and sent-line deletion — [la_recaida_pos_ops_operation_audit.md](la_recaida_pos_ops_addon/la_recaida_pos_ops_operation_audit.md)

`lr.pos.operation` (`models/operation.py`) is the audit spine of the whole add-on: a single
`operation_type` selection of 25 values covering reservations, splits, transfers, voids,
authorized overrides and table events, plus `requester_id` / `approver_id` and a stored
`is_approval` flag ("approved by a manager other than the requester"). `log()` is `@api.private`
and always stamps `user_id`/`company_id` from the environment.

The sub-module also owns the governed deletion of already-sent lines: `pos.order.line`
(`models/pos_order_line.py`) blocks deleting a line with `kds_sent_at` unless the actor holds
`lr_can_delete_sent_line`, and `lr_delete_sent_line()` requires a reason, a single open order and —
when the cashier lacks the capability — a manager PIN resolved server-side by
`hr.employee._lr_approver_from_pin()`. `static/src/js/delete_sent_line.js` drives that flow from
`OrderSummary._setValue("remove")`, deleting nothing optimistically.

### 4.3 Order lifecycle and service clock — [la_recaida_pos_ops_order_lifecycle.md](la_recaida_pos_ops_addon/la_recaida_pos_ops_order_lifecycle.md)

`pos.order` (`models/pos_order.py`) adds the order type, the service clock and the split lineage, and
replaces `_get_open_order` so that the **uuid is authoritative** before the native same-table merge —
otherwise syncing a root check would find the newest split child and overwrite it. It also guards
cancellation of a root that still has open children, stamps `lr_closed_at` on the first exit from
draft (never resetting it), sits/cancels the in-course reservation, and forces `lr_order_type` back to
`dine_in` when the POS serialises an empty field (Odoo 20 sends `false`, not an omitted key).
`order_type.js` and `guest_count.js` are the frontend counterparts: a `Mesa / Para llevar / Domicilio`
selector living in the salon cart, and the rule that opening a table from the floor plan keeps the
user in *Salón* instead of navigating to the payment screen.

### 4.4 Split check (server-first) — [la_recaida_pos_ops_split_check.md](la_recaida_pos_ops_addon/la_recaida_pos_ops_split_check.md)

`pos.config` (`models/split_check.py`) exposes `lr_checks_data`, `lr_split_snapshot`,
`lr_split_apply`, `lr_checks_combine`, `lr_checks_undo` and `lr_split_open_check`. `lr_split_apply`
takes a `SELECT … FOR UPDATE` lock on the source order, replays `operation_uuid` idempotently,
creates the child (`lr_is_split_child`, root/parent lineage, generated label such as `7B`), moves or
copies quantities, and copies KDS metadata so a copy of an already-fired line does not create a
second kitchen ticket. `split_lineage.js` neutralises the native split screen and routes
`openSplitPage()` to `LrSplitScreen`, which reloads IndexedDB on success to keep the local model in
sync with the server.

### 4.5 Floor state and reservations — [la_recaida_pos_ops_floor_reservations.md](la_recaida_pos_ops_addon/la_recaida_pos_ops_floor_reservations.md)

`lr.table.reservation` plus the reservation fields on `restaurant.table` (`models/reservation.py`)
implement simple reservations with overlap validation, a 90-minute default duration, timezone-aware
parsing that preserves explicit offsets (`Z` stays UTC), and manager-only create/cancel/no-show RPCs.
`models/table_state.py` implements the floor-state machine and `lr_table_mark_abandoned`, which
cancels open orders as *Se fue sin pagar* without deleting anything. `static/src/js/floor_reservation.js`
patches `FloorPlan` and `PosStore`: status/label computation, the 30-second shared clock, the delay
semaforo, drag-to-reposition tables, the state menu, and the refusal to open a blocked table.

---

## 5. Request flow: splitting a check

```mermaid
sequenceDiagram
    participant U as Mesero (tablet)
    participant SS as LrSplitScreen
    participant CFG as pos.config (split_check.py)
    participant DB as pos_order
    participant OP as lr.pos.operation

    U->>SS: "Divide cuenta"
    SS->>CFG: lr_split_snapshot(config_id, order_uuid)
    CFG-->>SS: lines + existing checks + next_label
    U->>SS: quantities + label
    SS->>CFG: lr_split_apply(config_id, root_id, label, items, operation_uuid)
    CFG->>CFG: lock source row FOR UPDATE
    CFG->>OP: replay lookup by operation_uuid
    OP-->>CFG: existing child (if any) -> return replayed
    CFG->>DB: create child (lr_is_split_child, lineage, label)
    CFG->>DB: move whole lines / copy partial qty with KDS metadata
    CFG->>OP: log("split_check", source, target, payload, qty)
    CFG-->>SS: child_id, child_uuid
    SS->>SS: resetIndexedDB() + reload
```

## 6. Request flow: deleting a line already sent to the kitchen

```mermaid
sequenceDiagram
    participant C as Cajero
    participant OS as OrderSummary (delete_sent_line.js)
    participant LINE as pos.order.line
    participant EMP as hr.employee
    participant OP as lr.pos.operation

    C->>OS: remove line (numpad "Borrar")
    OS->>OS: lrSentLines(line) -> any kds_sent_at?
    OS->>C: TextInputPopup "Motivo del borrado"
    OS->>C: NumberPopup "PIN del encargado" (only if cashier lacks capability)
    OS->>LINE: lr_delete_sent_line(ids, reason, pin)
    LINE->>EMP: _lr_actor_employee()
    LINE->>EMP: _lr_has_capability("lr_can_delete_sent_line")
    LINE->>EMP: _lr_approver_from_pin(pin, capability, config) (when needed)
    LINE->>OP: log("delete_sent_line", requester, approver, reason, payload)
    LINE->>LINE: unlink with lr_skip_capacity_check sentinel
    LINE-->>OS: true
    OS->>OS: removeOrderline(line)
```

---

## 7. Security model

* **Manager authority** is never redefined here: all "encargado" checks go through
  `self.env.user.lr_is_pos_manager()` (defined in `la_recaida_branding`, backed by
  `point_of_sale.group_pos_manager` with `base.group_system` as the break-glass group).
* **Capabilities** come from `hr.employee._lr_has_capability()`, which is fail-closed: an archived
  employee, or one whose POS role resolves to `none`, loses every capability even if the boolean
  flag is still `True`.
* **Structural operations bypass capacity guards intentionally** (split, combine, undo, child
  creation) by passing `lr_skip_capacity_check=_LR_SKIP_CAPACITY` — an `object()` sentinel defined in
  `la_recaida_employees/models/_security.py`, impossible to forge through JSON-RPC.
* **PIN handling**: the PIN travels over TLS, is compared with `consteq` server-side, and is
  rate-limited per (config, actor) through `ir.config_parameter`
  (`la_recaida_employees.approval_failures.*`, 5 failures → 5-minute lock). The PIN is never stored
  in `lr.pos.operation`.
* **Cross-company isolation**: every RPC resolves its `pos.config` via
  `_lr_reservation_config()` / `_lr_split_config()` and checks `company_id in self.env.companies`;
  notices accept `config_id`/`session_id`/`order_id` only when the record belongs to the caller's
  company (`_lr_attributed_record`).

## 8. Upgrade history encoded in `migrations/`

| Version | Migration | Effect |
|---|---|---|
| `20.0.1.5.0` | `backfill_opened_at.py` | Gives every draft order an `lr_opened_at`, so the service clock does not start at zero for pre-existing tables. |
| `20.0.2.0.2` | `backfill_approvers.py` | Rebuilds `requester_id`/`approver_id` on `lr.pos.operation` rows from the legacy text payload so the approval report is not empty right after upgrade. |

## 9. Related documentation

* Parent module: [`pos_service_operations_and_workforce_controls.md`](../pos_service_operations_and_workforce_controls.md)
* Sibling add-on: [`la_recaida_employees_addon.md`](la_recaida_employees_addon.md) — capabilities, PIN approvals, cash drawers.
* Consumers / providers: [`la_recaida_branding_addon.md`](../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md),
  [`la_recaida_kds_addon.md`](../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md),
  [`la_recaida_pos_config_addon.md`](../pos_administration_and_configuration/la_recaida_pos_config_addon.md),
  [`la_recaida_audit_addon.md`](../audit_compliance_and_quality_assurance/la_recaida_audit_addon.md),
  [`la_recaida_inventory_addon.md`](../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon.md).
* Runtime / deployment context (Odoo container, nginx proxy, POS assets): [`runtime_deployment_configuration.md`](../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md).
* End-to-end POS browser tests exercising these flows (`qa/package.json` scripts `test:dividir`,
  `test:reembolso`, `test:kds`): [`qa_and_audit.md`](../audit_compliance_and_quality_assurance/qa_and_audit.md).
