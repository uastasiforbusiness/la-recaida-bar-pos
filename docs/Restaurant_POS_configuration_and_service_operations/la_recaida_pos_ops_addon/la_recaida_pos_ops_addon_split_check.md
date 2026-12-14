# Split Check (`la_recaida_pos_ops_addon_split_check`)

The **Split Check** slice of the `la_recaida_pos_ops` add-on implements *dividir la cuenta* for the
La Recaída restaurant POS: a table may hold **one root check plus any number of child checks**, and a
waiter answers the "la cuenta va separada" moment by **moving quantities** — never by re-keying
products — from the root check into a labelled child check.

The design is explicitly **server-first**:

* the *only* way a child check can be born is the server method `pos.config.lr_split_apply`;
* the native Odoo `SplitBillScreen` is neutralised (its three order-creating methods are patched to
  show a warning) and the POS side can no longer create a `pos.order` flagging itself as a child;
* after a successful split the POS throws away its local data (`resetIndexedDB()` + page reload) so
  the terminal can never "invent" lines or amounts that the server did not compute.

| Concern | Component |
| --- | --- |
| Split/combine/undo RPCs, validation, idempotency, lineage creation | `pos.config` extension in `models/split_check.py` |
| Child-check waiter screen (OWL page `LrSplitScreen`) | `static/src/js/split_screen.js` + `static/src/xml/split_screen.xml` + `split_screen.css` |
| Blocking the native split & entering the waiter screen | `static/src/js/split_lineage.js` |
| Lineage fields on the check (`lr_split_root_id`, `lr_split_parent_id`, `lr_is_split_child`, `lr_check_label`) | `models/pos_order.py` (see [Order Lifecycle](la_recaida_pos_ops_addon_order_lifecycle.md)) |
| Audit trail (`split_check`, `combine_check`, `undo_split`) | `models/operation.py` (see [Operation Audit and Notices](la_recaida_pos_ops_addon_operation_audit_and_notices.md)) |
| Manager console for the same operations | `LrAdminScreen` in [la_recaida_pos_admin_addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon.md) |

---

## 1. Where the module sits in the system

```mermaid
flowchart LR
    subgraph POS["POS frontend (point_of_sale._assets_pos)"]
        CTL["ControlButtons<br/>openSplitPage (patch)"]
        SCR["LrSplitScreen<br/>pos_pages: LrSplitScreen"]
        NAT["SplitBillScreen<br/>native patched OUT"]
    end

    subgraph OPS["la_recaida_pos_ops"]
        SPL["models/split_check.py<br/>pos.config RPC surface"]
        ORD["models/pos_order.py<br/>lineage fields + server-first guards"]
        LINE["models/pos_order_line.py"]
        OPL["models/operation.py<br/>lr.pos.operation"]
    end

    subgraph Deps["Sibling add-ons"]
        EMP["la_recaida_employees<br/>_LR_SKIP_CAPACITY, capability guards"]
        KDS["la_recaida_kds<br/>_LR_KDS_INTERNAL, kds_state"]
        BRD["la_recaida_branding<br/>lr_is_pos_manager, errorMessage, lrNotifyError"]
    end

    subgraph Admin["la_recaida_pos_admin"]
        ADM["LrAdminScreen<br/>Salón tab: lr_checks_data / combine / undo"]
    end

    CTL --> SCR
    NAT -. "warn only" .-> SCR
    SCR -->|"lr_split_snapshot, lr_split_apply"| SPL
    ADM -->|"lr_checks_data, lr_checks_combine, lr_checks_undo"| SPL
    SPL --> ORD
    SPL --> LINE
    SPL --> OPL
    ORD --> OPL
    SPL --> EMP
    SPL --> KDS
    SPL --> BRD
```

`extra-addons/la_recaida_pos_ops/__manifest__.py` declares the dependencies
(`point_of_sale`, `pos_restaurant`, `la_recaida_branding`, `la_recaida_kds`, `la_recaida_pos_config`,
`la_recaida_employees`) and bundles `split_screen.js`, `split_screen.xml`, `split_screen.css` and
`split_lineage.js` inside the `point_of_sale._assets_pos` asset bundle.

---

## 2. Data model — check lineage

Lineage lives entirely on `pos.order`; there is no separate "split" model.

```mermaid
erDiagram
    POS_ORDER ||--o{ POS_ORDER : "lr_split_root_id (children of the root)"
    POS_ORDER ||--o{ POS_ORDER : "lr_split_parent_id (check the lines came from)"
    POS_ORDER ||--o{ LR_POS_OPERATION : "source_order_id / target_order_id"
    POS_CONFIG ||--o{ POS_ORDER : "config_id"
    RESTAURANT_TABLE ||--o{ POS_ORDER : "table_id"
```

| Field (`pos.order`) | Meaning |
| --- | --- |
| `lr_is_split_child` | `True` for a child check. Only `lr_split_apply` sets it |
| `lr_split_root_id` | The **root** check of the table (always the same for every child of that table, even after a child splits again) |
| `lr_split_parent_id` | The check whose lines were moved to build this child (usually the root) |
| `lr_check_label` | Human label ("Etiqueta") shown on the split screen and on receipts |

Invariants enforced by the module:

1. **Depth is flat for the root**: children always point at the *table root*
   (`root = source.lr_split_root_id or source`), regardless of which check was used as source.
2. **A normal draft never becomes a child.** `PosOrder.create()` / `write()` only *reconcile* lineage
   for orders that already carry `lr_is_split_child`; a plain draft created by the POS stays a root.
3. **A root with draft children cannot be cancelled.** `PosOrder.write()` strips `state='cancel'`
   from a non-child order that still has draft children — the lineage must be undone (or the children
   paid) first. See [Order Lifecycle](la_recaida_pos_ops_addon_order_lifecycle.md).
4. **The client cannot create children.** `PosOrder._get_open_order()` returns an empty recordset for
   any payload carrying `lr_is_split_child` / `lr_split_parent_id` whose `uuid` is not already on the
   server, and refuses to merge a new table draft into an existing lineage.

Feature flag: `pos.config.lr_split_enabled` (**`False` by default**). Every endpoint below (and the
"Dividir" button) refuses to run when it is off — this is the *"Split check en mantenimiento"* path.

---

## 3. RPC surface and authorization

All endpoints are `@api.model` methods on `pos.config` in `models/split_check.py`. They are called
from the POS through `this.orm.call("pos.config", ...)`.

| Endpoint | Who may call it | Guard helpers | Effect |
| --- | --- | --- | --- |
| `lr_split_snapshot(config_id, order_uuid)` | any POS user (`point_of_sale.group_pos_user`) | `_lr_split_require_user` | Read model for the waiter screen: root lines + every draft check of the lineage + `next_label` |
| `lr_split_apply(config_id, source_order_id, label, items, operation_uuid)` | any POS user | `_lr_split_require_user` | **Creates the child check** and moves the requested quantities |
| `lr_split_open_check(config_id, order_uuid)` | POS manager | `_lr_split_require_manager` | Resolves a check UUID to `{id, uuid, label}` |
| `lr_checks_data(config_id)` | POS manager | `_lr_split_require_manager` | Flat listing of open checks of the POS for the admin "Salón" tab |
| `lr_checks_combine(config_id, source_order_id, target_order_id, operation_uuid)` | POS manager | `_lr_split_require_manager` | Moves a child's lines back into its root and cancels the child |
| `lr_checks_undo(config_id, root_order_id, operation_uuid)` | POS manager | `_lr_split_require_manager` | Moves **all** children's lines back into the root and cancels every child |

> **Manager** is decided by the single authority `res.users.lr_is_pos_manager()`
> (`point_of_sale.group_pos_manager` or `base.group_system`), never re-implemented here — see
> [la_recaida_branding](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_branding_addon.md).
> Violations raise `AccessError`; invalid input raises `UserError` (all messages are Spanish
> user-facing strings translated with `self.env._`).

### Input-hardening helpers

Because the payload comes straight from a JSON-RPC client, every scalar is revalidated before use:

| Helper | Rule |
| --- | --- |
| `_lr_split_int(value, desc)` | Rejects `bool` and `None`, non-numeric input, non-finite floats and non-integral numbers (`1.5` → error) |
| `_lr_split_id(value, desc)` | `_lr_split_int` **and** `> 0` |
| `_lr_split_uuid(value)` | Non-empty string, `len <= 256`, whitespace-trimmed |
| `_lr_split_operation_uuid(value)` | `None` → `""`; otherwise same rules as a UUID |
| `_lr_split_qty(value)` | Rejects `bool`/`None`, non-numeric, non-finite |
| `_lr_split_label(label, source)` | `None`/string only, trimmed; empty falls back to `f"{source.id}B"` |
| `_lr_split_config(config_id)` | Browsed config must exist **and** pass `has_access("read")` |

### Shared check-state guard

`_lr_split_validate(order, config)` is the common precondition for every mutating endpoint:

* the order belongs to the given POS,
* `order.state == "draft"` (only open checks may change),
* `order.payment_ids` is empty (**a check with payments applied is frozen**),
* `order.session_id.state == "opened"`.

---

## 4. Creating a child check — `lr_split_apply`

```mermaid
sequenceDiagram
    autonumber
    participant UI as LrSplitScreen
    participant CFG as pos.config (split_check.py)
    participant LOG as lr.pos.operation
    participant ORD as pos.order
    UI->>CFG: lr_split_apply(config_id, source_order_id, label, items, operation_uuid)
    CFG->>CFG: _lr_split_config / _lr_split_require_user / _lr_split_require_enabled
    CFG->>LOG: _lr_split_replay(operation_uuid)
    LOG-->>CFG: child record or empty
    alt operation already applied
        CFG-->>UI: {child_id, child_uuid, replayed: true}
    else first attempt
        CFG->>ORD: SELECT id FROM pos_order WHERE id = %s FOR UPDATE
        CFG->>LOG: _lr_split_replay(operation_uuid) again after the lock
        CFG->>CFG: _lr_split_validate(source, config)
        CFG->>ORD: create child (draft, lr_is_split_child, lr_split_root_id, lr_check_label)
        loop each requested item (line_id, qty)
            alt qty >= line.qty
                CFG->>ORD: line.write({order_id: child}) under capacity bypass
            else partial quantity
                CFG->>ORD: line.copy({order_id: child, qty}) under KDS internal sentinel
                CFG->>ORD: recompute amounts on copy and on remainder
            end
        end
        CFG->>ORD: _compute_prices() on source and child
        CFG->>LOG: log("split_check", source, child, payload=operation_uuid or label, qty=moved)
        CFG-->>UI: {child_id, child_uuid, operation_uuid}
    end
```

Behavioural details worth knowing:

* **Child defaults.** The child inherits `session_id`, `config_id`, `company_id`, `user_id`,
  `employee_id`, `pricelist_id`, `fiscal_position_id` and `table_id` from the source, and starts with
  `state='draft'`, `customer_count=0` and zero amount fields (they are filled when the moved lines
  land and `_compute_prices()` runs).
* **Items are clamped, not trusted.** Each `{line_id, qty}` is looked up inside `source.lines`; a
  missing line or `qty <= 0` is skipped, and `qty` is capped at the line's current quantity. If
  nothing at all was moved, the freshly created child is unlinked and a `UserError`
  (*"No se movió ningún producto."*) is raised — no orphan children.
* **Full move vs. quantity split.** A full move re-parents the existing line
  (`write({"order_id": child.id})`), keeping its KDS history. A partial move `copy()`s the line into
  the child and rewrites both quantities, then recomputes each line's amounts with the
  `_compute_amount_line_all(qty)` helper.
* **KDS semantics on a quantity split.** The copy carries the source KDS columns
  (`kds_state`, `kds_sent_at`, `kds_started_at`, `kds_ready_at`, `kds_done_at`, `lr_kds_event`). If
  the original was already sent (`kds_sent_at`) or is `preparing`/`ready`, the copy is forced to
  `kds_state='done'` so the station does **not** receive a duplicate task — the split distributes a
  ticket that was already produced, it does not create a new one. The copy is created with
  `lr_skip_kds_print=True` (no second comanda) and `lr_kds_internal=_LR_KDS_INTERNAL` (see §7).
  Lowering the source quantity also triggers the KDS write hook that flags the remaining live lines
  of that station as `partial_cancel`, which is exactly what the kitchen needs to see.
* **Splitting from a child is allowed.** The child of a child still points at the *table root*
  (`lr_split_root_id = root.id`) and records `lr_split_parent_id = source.id`.

### Idempotency and concurrency

Two independent mechanisms protect against the classic offline-tablet failure modes:

```mermaid
flowchart TD
    A["lr_split_apply receives operation_uuid"] --> B{"_lr_split_replay found a<br/>split_check operation with<br/>payload = operation_uuid?"}
    B -->|yes| C["Return existing child<br/>replayed = true"]
    B -->|no| D["_lr_lock_order(source)<br/>SELECT ... FOR UPDATE"]
    D --> E{"_lr_split_replay again<br/>(another request may have<br/>won while waiting the lock)"}
    E -->|yes| C
    E -->|no| F["Validate, create child, move lines"]
```

* **Retry idempotency.** The waiter screen generates one `operationUuid`
  (`crypto.randomUUID()` with a timestamp fallback) per *attempt* and reuses it on retry, so a
  retried request returns the child that already exists instead of splitting twice. Replay is keyed on
  `lr.pos.operation` rows of type `split_check` whose `payload` equals the UUID, and it only answers
  when the target order still exists and is still a child.
* **Double-tap protection.** The row-level `FOR UPDATE` lock on the source check serialises concurrent
  operations on the same check; without it two requests would both read the lines before either moved
  them and each would create a child with the same quantity.
* When `operation_uuid` is empty, the logged `payload` falls back to the check label (or the child's
  label) and replay simply does not apply.

---

## 5. Combine and undo (manager recovery)

```mermaid
flowchart LR
    subgraph COMBINE["lr_checks_combine"]
        C1["source = child check"] --> C2["target = its root<br/>same table, both draft, no payments"]
        C2 --> C3["lines re-parented to root<br/>child state = cancel"]
        C3 --> C4["log combine_check"]
    end

    subgraph UNDO["lr_checks_undo"]
        U1["root check (must not be a child)"] --> U2["collect all children with state != cancel"]
        U2 --> U3{"every child still draft<br/>and unpaid?"}
        U3 -->|no| U4["UserError: la cuenta X tiene pagos aplicados"]
        U3 -->|yes| U5["lines of every child re-parented to root<br/>children state = cancel"]
        U5 --> U6["log undo_split with total moved qty"]
    end
```

* **Combine** is intentionally strict: the source must be a child, the target must be *its own root*,
  and both must share the same `table_id`. It refuses an empty source (*"La cuenta no tiene
  productos."*).
* **Undo** is all-or-nothing: if any child of the root is paid or already closed, nothing is moved.
* Both endpoints write the audit rows **after** the state changes and return small JSON summaries
  (`{source, target, moved}` / `{root, moved, children}`).
* Because of the root-cancellation guard in `PosOrder.write()`, these two endpoints are the *only*
  way back from a split — cancelling or paying the root directly will not orphan children.

---

## 6. Read endpoints

### `lr_split_snapshot(config_id, order_uuid)` — the waiter read model

Called by `LrSplitScreen` on mount and on *Actualizar*. It resolves the check by **UUID** (never by
id, so it is stable offline) and returns:

```jsonc
{
  "root_id": 0, "root_uuid": "", "table": "Mesa 5", "total": 0.0,
  "lines": [ /* id, product, qty, price, total, course — root's lines only */ ],
  "checks": [ /* id, uuid, label, total, lines, is_root, is_child */ ],
  "next_label": "5B" /* or "Barra-3" */
}
```

* The `checks` list is scoped to the lineage: `state='draft'`, same table, and
  (`id = root.id` **or** `lr_split_root_id = root.id`), ordered by id ascending.
* Labels fall back to `lr_check_label` → `floating_order_name` → `"Principal"` for the root / `#id`
  otherwise.
* `next_label` suggests `{table_number}{chr(65 + n)}` (A…Z, capped at 25) for a table, or
  `Barra-{n+1}` for walk-in checks.
* Access: any POS user, so a waiter can read but only managers can combine/undo.

### `lr_checks_data(config_id)` — the manager console read model

Flat list of every open check of the POS (`state='draft'`, session opened), ordered by
`table_id, id`, each row carrying `label`, `total`, `lines`, `is_child`, `root_id`, `parent_id`,
`can_combine` (`is_child and no payments`) and `has_children` (computed from the set of roots
referenced by any child). Consumed by `LrAdminScreen.loadChecks()` in the *Salón* tab of
[la_recaida_pos_admin](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon.md).

---

## 7. Cross-module side effects: the two sentinels

Structural operations performed here are *already authorised* by the module's own guards, so they must
not collide with the capability guards owned by other add-ons. Two server-only sentinel objects are
used as context flags — **object identity** (`is`) makes them unforgeable from JSON-RPC, since a
client can only ever send a plain boolean:

| Sentinel | Defined in | Passed by this module on | Bypasses |
| --- | --- | --- | --- |
| `_LR_SKIP_CAPACITY` (`lr_skip_capacity_check`) | `la_recaida_employees/models/_security.py` | every line re-parent/quantity write and every `state='cancel'` write of split endpoints | `PosOrder._lr_check_order_actor`, `_lr_check_cancel_actor`, `_lr_check_pay_capability`, `PosOrderLine._lr_check_line_vals`, `_lr_check_sent_line_delete` (see [la_recaida_employees](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon.md)) |
| `_LR_KDS_INTERNAL` (`lr_kds_internal`) | `la_recaida_kds/models/pos_order_line.py` | the child-line `copy()` and the child `state='cancel'` writes | `PosOrderLine._lr_check_kds_technical_write` / `_lr_check_kds_sent_write` (see [la_recaida_kds](../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md)) |

Without the KDS sentinel the partial-quantity `copy()` — which writes `kds_state='done'` — would be
rejected with *"El estado de la comanda solo puede cambiarlo la estación."*. Without the capacity
sentinel a waiter without `lr_can_take_orders` could not split, and no manager could undo a split that
was paid in between.

Every audit row is written through `lr.pos.operation.log()`, which forces `user_id` /
`company_id` from `env` and creates with `sudo()` (`lr.pos.operation` is only CRUD-able by
`point_of_sale.group_pos_manager` per `security/ir.access.csv`).

---

## 8. Frontend

### 8.1 `split_lineage.js` — one door in, the old door bricked up

```mermaid
flowchart TD
    T1["SplitBillScreen._createNewSplitOrder /<br/>createSplittedOrder / paySplittedOrder"] --> W["Warning notification:<br/>'Divide con la pantalla de La Recaída.'"]
    T2["ControlButtons.openSplitPage"] --> Q{"config.lr_split_enabled?"}
    Q -->|no| W2["Warning:<br/>'Split check en mantenimiento.'"]
    Q -->|yes| S["pos.syncAllOrders({orders:[currentOrder], force:true, throw:true})"]
    S -->|ok| N["pos.navigate('LrSplitScreen', {orderUuid})"]
    S -->|error| E["Danger:<br/>'No se pudo guardar la cuenta para dividir.'"]
```

The forced `syncAllOrders()` before navigation is deliberate: the server must own the check's current
lines before the waiter splits, otherwise the snapshot would be computed from data that has not been
committed yet. If the sync fails, the screen is never opened.

### 8.2 `LrSplitScreen` — the waiter page

Registered in the `pos_pages` registry as `LrSplitScreen` on the route
`/pos/ui/{pos_config_id}/split/{orderUuid}`; template `la_recaida_pos_ops.LrSplitScreen`
(`static/src/xml/split_screen.xml`), `storeOnOrder = false`.

| State | Purpose |
| --- | --- |
| `data` | Result of `lr_split_snapshot` (root lines + checks + `next_label`) |
| `loading` / `error` | Loading flag and user-facing error string |
| `saving` | Blocks double submit while `lr_split_apply` is in flight |
| `label` | Label of the new child, pre-filled with `data.next_label` |
| `qty` | Map `line.id -> quantity to move`, initialised to 0 for every root line |
| `operationUuid` | One UUID per attempt, reused on retry → server-side idempotency |

```mermaid
flowchart TD
    L["onMounted → load()"] --> S["orm.call(pos.config, lr_split_snapshot)"]
    S --> R["render: root lines table + checks list"]
    R --> Q{"waiter types quantities<br/>+ label"}
    Q --> A["applySplit()"]
    A --> C{"canApply()?<br/>items.length && label.trim() && !saving"}
    C -->|no| R
    C -->|yes| D{"data.checks.length > 0?"}
    D -->|yes| CD["ConfirmationDialog:<br/>'La mesa ya tiene una cuenta abierta'"]
    CD -->|confirmar| AP["_applySplit()"]
    CD -->|cancelar| R
    D -->|no| AP
    AP --> RC["orm.call(pos.config, lr_split_apply)"]
    RC -->|ok| OK["Success notification →<br/>resetIndexedDB() → window.location.reload()"]
    RC -->|error| ERR["state.error + lrNotifyError<br/>('La cuenta no cambió...')"]
```

* **Quantities are clamped client-side** (`setQty` → `Math.max(0, Math.min(value, line.qty))`) and
  re-clamped again on the server.
* **The duplicate-check warning** (phase 4 of the split plan) fires whenever the table already has an
  open check, so a waiter who was really trying to *add products* is stopped before creating a second
  tab. Note `data.checks` always contains the root, so this confirmation effectively shows on every
  split of a table with an open root — that is intentional.
* **Hard reload after success** is the server-first contract: no local reconciliation of amounts or
  lines, the POS re-reads everything.
* **`openCheck(check)`** finds the local order by UUID (never by id), `setOrder()`s it and navigates to
  `PaymentScreen`; if the UUID is not in the local store the waiter is told to reload
  (*"Recarga los datos del POS para abrir esta cuenta."*).
* Errors fall back to the shared branding helpers `errorMessage()` and `lrNotifyError()`
  (`la_recaida_branding`), and `formatMoney()` falls back to `$${value.toFixed(2)}` if the POS currency
  formatter is unavailable.

---

## 9. Error catalogue

| Condition | Exception | Message (Spanish) |
| --- | --- | --- |
| Non-manager calls a manager endpoint | `AccessError` | *Necesitas permisos de encargado para esta operación.* |
| User without `group_pos_user` | `AccessError` | *No tienes acceso al punto de venta.* |
| `lr_split_enabled` is off | `UserError` | *El split check está deshabilitado para este punto de venta.* |
| Bad scalar in the payload | `UserError` | *El valor de %s no es válido.* / *La cantidad no es válida.* / *El identificador de la cuenta no es válido.* |
| POS does not exist or not readable | `UserError` | *El punto de venta no es válido.* |
| Check not in this POS / not draft / paid / session closed | `UserError` | *La cuenta no pertenece a este punto de venta.*, *Solo se pueden modificar cuentas abiertas.*, *No puedes modificar una cuenta con pagos aplicados.*, *La sesión de caja no está abierta.* |
| Combine with same id, different tables, non-child source, target not the root | `UserError` | *Selecciona dos cuentas distintas.* / *Las cuentas deben ser de la misma mesa.* / *Solo puedes combinar una cuenta hija en su cuenta raíz.* |
| Undo on a child, or no children to undo | `UserError` | *Selecciona la cuenta raíz, no una cuenta hija.* / *No hay cuentas hijas para deshacer.* |
| Undo with a paid child | `UserError` | *No puedes deshacer: la cuenta %s tiene pagos aplicados.* |
| Nothing moved by `lr_split_apply` | `UserError` | *No se movió ningún producto.* (child unlinked first) |

---

## 10. Testing and operations

* **Automated E2E** — `qa/package.json` exposes `npm run test:dividir`
  (`QA_ALLOW_WRITES=1 playwright test specs/dividir.spec.mjs`) and includes `specs/dividir.spec.mjs`
  in `test:writes`. The write gate (`QA_ALLOW_WRITES=1`) exists because splitting mutates orders.
* **Feature flag** — enable `lr_split_enabled` per POS before a service; while off, the POS shows
  *"Split check en mantenimiento."* and every RPC raises.
* **Recovery drill** — a stuck split (waiter split a check, then the guest changed their mind) is
  recovered from the admin console *Salón* tab (`lr_checks_data` → `lr_checks_undo`), never by
  cancelling the root check. If a child was already paid, combine/undo will refuse by design: the
  paid child is a separate fiscal document.
* **Audit follow-up** — every split, combine and undo leaves a `lr.pos.operation` row
  (`split_check`, `combine_check`, `undo_split`) with `qty` and `payload`, readable from the audit
  add-on ([la_recaida_audit](../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon.md)).

---

## 11. Related documentation

* Parent add-on: [`la_recaida_pos_ops_addon`](../la_recaida_pos_ops_addon.md)
* [Order Lifecycle](la_recaida_pos_ops_addon_order_lifecycle.md) — `PosOrder` guards that protect the
  lineage (`_get_open_order`, root cancellation protection, `lr_check_label` reconciliation)
* [Table Service](la_recaida_pos_ops_addon_table_service.md) — floor state, `check_requested`, which
  cooperates with the root check of a table
* [Operation Audit and Notices](la_recaida_pos_ops_addon_operation_audit_and_notices.md) —
  `lr.pos.operation` schema, `log()` semantics and access rules
* [la_recaida_pos_admin_addon](../../User_experience,_branding,_and_administrative_interfaces/la_recaida_pos_admin_addon.md)
  — the manager console that consumes `lr_checks_data` / `lr_checks_combine` / `lr_checks_undo`
* [la_recaida_kds_addon](../../Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md) —
  `kds_state`, `lr_kds_event`, `_LR_KDS_INTERNAL` and the partial-cancel ticket
