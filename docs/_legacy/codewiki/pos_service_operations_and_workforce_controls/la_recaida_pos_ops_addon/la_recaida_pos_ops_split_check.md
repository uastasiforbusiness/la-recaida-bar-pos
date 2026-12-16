# Split Check — Server-First Check Splitting

The `la_recaida_pos_ops_split_check` sub-module implements **check splitting, combining and undo** for the La Recaída POS. It is deliberately *server-first*: the POS tablet never invents child orders or amounts locally — every split is a single RPC call that moves quantities in the database, recomputes prices, writes an audit record, and then forces the POS to reload its data. The native `pos_restaurant` split screen is disabled and replaced by a dedicated La Recaída page.

| Aspect | Value |
| --- | --- |
| Addon | `la_recaida_pos_ops` (version `20.0.2.0.2`) |
| Server components | `models/split_check.py` → `PosConfig` |
| Frontend components | `LrSplitScreen` page, `split_lineage.js` patches, `split_screen.xml`, `split_screen.css` |
| Entry RPCs | `pos.config.lr_split_snapshot`, `lr_split_apply`, `lr_checks_combine`, `lr_checks_undo`, `lr_checks_data`, `lr_split_open_check` |
| Audit sink | `lr.pos.operation` (`split_check`, `combine_check`, `undo_split`) |
| Feature flag | `pos.config.lr_split_enabled` |

---

## 1. Position in the system

```mermaid
flowchart TD
    subgraph FE["POS front end (OWL assets)"]
        CTL["ControlButtons.openSplitPage<br/>(patched)"]
        SCR["LrSplitScreen<br/>(pos_pages route)"]
        NAT["SplitBillScreen<br/>(native, blocked)"]
    end

    subgraph SV["pos.config server API (split_check.py)"]
        SNAP["lr_split_snapshot"]
        APLY["lr_split_apply"]
        CMB["lr_checks_combine"]
        UND["lr_checks_undo"]
        DAT["lr_checks_data"]
        OPN["lr_split_open_check"]
    end

    subgraph DEP["Cross-module dependencies"]
        ORD["pos.order lineage fields<br/>(pos_order.py)"]
        OPS["lr.pos.operation.log<br/>(operation.py)"]
        KDS["pos.order.line KDS state<br/>(la_recaida_kds)"]
        SEC["_LR_SKIP_CAPACITY<br/>(la_recaida_employees)"]
        BRD["errorMessage / lrNotifyError<br/>(la_recaida_branding)"]
    end

    CTL -->|"navigate"| SCR
    CTL -.->|"blocked"| NAT
    SCR -->|"orm.call"| SNAP
    SCR -->|"orm.call"| APLY
    APLY --> ORD
    APLY --> OPS
    APLY --> KDS
    APLY --> SEC
    CMB --> OPS
    CMB --> SEC
    UND --> OPS
    UND --> SEC
    DAT --> OPS
    SCR --> BRD
```

The feature depends on `point_of_sale`, `pos_restaurant`, `la_recaida_branding`, `la_recaida_kds`, `la_recaida_pos_config` and `la_recaida_employees` (see `extra-addons/la_recaida_pos_ops/__manifest__.py`). Because of the manifest asset ordering, `split_screen.js` / `split_lineage.js` are always loaded inside `point_of_sale._assets_pos`, after the branding helpers they import.

---

## 2. Data model: the check lineage

Splitting is expressed entirely through four fields on `pos.order`, declared in [the order lifecycle sub-module](la_recaida_pos_ops_order_lifecycle.md):

| Field | Meaning |
| --- | --- |
| `lr_split_root_id` | The table's root (principal) check every child hangs from |
| `lr_split_parent_id` | The check this one was split out of (root in practice) |
| `lr_is_split_child` | `True` for any check born from `lr_split_apply` |
| `lr_check_label` | Human label ("Mesa 5A", "Principal", …) |

```mermaid
flowchart LR
    ROOT["Root check<br/>lr_is_split_child = false<br/>label 'Principal'"]
    CH1["Child A<br/>parent = root<br/>root = root"]
    CH2["Child B<br/>parent = root<br/>root = root"]
    CH3["Child C<br/>parent = root<br/>root = root"]
    ROOT --- CH1
    ROOT --- CH2
    ROOT --- CH3
```

Notes that matter when reading `split_check.py`:

- A child's `lr_split_root_id` is **always the root**, never an intermediate check — the shape is a two-level star, not a tree. `lr_split_apply` therefore resolves `root = source.lr_split_root_id or source` before creating the child.
- `lr_checks_combine` and `lr_checks_undo` only accept that star shape: a child can only be merged back into *its own* root, and undo refuses a record that is itself a child.
- `PosOrder.write` protects the invariant from the other side: a root that still has draft children **cannot be cancelled** (the `state` key is dropped from `vals`). That guard is documented in [order lifecycle](la_recaida_pos_ops_order_lifecycle.md).

---

## 3. Feature flag and configuration

`res.config.settings` / `pos.config` expose a single boolean:

```python
lr_split_enabled = fields.Boolean(string="Split check habilitado", default=False)
```

- `lr_split_enabled` is read client-side as `this.pos.config.lr_split_enabled`. `pos.config` has no explicit POS data field list in the core, so the inherited `_load_pos_data_fields` implementations leave the list empty ("all fields") and the flag reaches the tablet automatically (see `models/table_state.py` for the shared rationale).
- Every RPC that touches the split flow calls `_lr_split_require_enabled(config)`, so the flag is a **server-side** gate, not just a UI hint. Disabling it on a POS effectively puts the feature in maintenance mode: the control button shows *"Split check en mantenimiento."* and direct RPC calls raise `UserError`.

---

## 4. Server API (`models/split_check.py::PosConfig`)

### 4.1 Input hardening helpers

All RPC arguments arrive from a browser and are coerced before use. The helpers are private, pure and raise `UserError` with translated messages:

| Helper | Guarantees |
| --- | --- |
| `_lr_split_int` | Rejects `bool` and `None`, non-numeric, non-finite, and fractional floats |
| `_lr_split_id` | Same, plus strictly `> 0` (record ids) |
| `_lr_split_uuid` | Non-empty string, ≤ 256 chars, stripped (order uuids) |
| `_lr_split_operation_uuid` | Optional; same rules when present, `""` when `None` |
| `_lr_split_qty` | Finite float, rejects `bool`/`None` |
| `_lr_split_label` | String or `None`; falls back to `f"{source.id}B"` when blank |
| `_lr_split_config` | Resolves `pos.config`, checks `exists()` **and** `has_access("read")` |

### 4.2 Authorisation helpers

| Helper | Rule |
| --- | --- |
| `_lr_split_require_user` | `point_of_sale.group_pos_user` — needed to *open* the split page and to create a split |
| `_lr_split_require_manager` | `env.user.lr_is_pos_manager()` — needed for the check list, re-open, combine and undo |
| `_lr_split_require_enabled` | `config.lr_split_enabled` must be `True` |
| `_lr_split_validate(order, config)` | Order belongs to the config, `state == "draft"`, no `payment_ids`, session `opened` |

The asymmetry is intentional: a waiter may split a live check, but consolidating or unwinding splits is a supervisor action. `lr_is_pos_manager` is the single source of authority, defined in [`la_recaida_branding`](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_order_pay_role_and_receipts.md).

### 4.3 RPC surface

| Method | Actor | Purpose |
| --- | --- | --- |
| `lr_split_snapshot(config_id, order_uuid)` | POS user | Read-only snapshot used to render the split page |
| `lr_split_apply(config_id, source_order_id, label, items, operation_uuid)` | POS user | Create the child check and move quantities |
| `lr_checks_data(config_id)` | Manager | Flat list of every open check of the POS |
| `lr_checks_combine(config_id, source, target, operation_uuid)` | Manager | Merge a child back into its root |
| `lr_checks_undo(config_id, root_order_id, operation_uuid)` | Manager | Undo **all** children of a root at once |
| `lr_split_open_check(config_id, order_uuid)` | Manager | Resolve a uuid to `{id, uuid, label}` |

#### Snapshot payload

`lr_split_snapshot` returns a structure purpose-built for the OWL component:

```text
{
  root_id, root_uuid,
  table:      "Mesa 5" | "Barra",
  total:      root.amount_total,
  lines:      [{id, product, qty, price, total, course}],
  checks:     [{id, uuid, label, total, lines, is_root, is_child}],
  next_label: "5A" | "Barra-2"
}
```

- `lines` come **only from the root**, so the operator always picks from the principal check.
- `checks` is the sibling set: `id = root.id` **or** `lr_split_root_id = root.id`, same table, `state = draft`.
- `next_label` is derived, not stored: `f"{table_number}{chr(65 + min(len(rows), 25))}"` for tables (5A, 5B, …) and `Barra-{n+1}` for the counter. The label remains editable in the UI.

#### `lr_split_apply` semantics

```mermaid
flowchart TD
    A["lr_split_apply(config_id, source_order_id, label, items, operation_uuid)"] --> B["_lr_split_config + require_user + require_enabled"]
    B --> C{"_lr_split_replay(operation_uuid)?"}
    C -->|hit| R1["return {child_id, child_uuid, replayed: true}"]
    C -->|miss| D["_lr_lock_order(source) — SELECT ... FOR UPDATE"]
    D --> E{"_lr_split_replay again?"}
    E -->|hit| R2["return cached result"]
    E -->|miss| F["_lr_split_validate(source, config)"]
    F --> G["create child order<br/>root_id, parent_id, lr_is_split_child, label"]
    G --> H{"for each item: qty >= line.qty?"}
    H -->|full| I["move line: write order_id = child"]
    H -->|partial| J["copy line with qty, propagate KDS fields,<br/>recompute both lines' amounts"]
    I --> K{"moved > 0?"}
    J --> K
    K -->|no| L["unlink child + raise 'No se movió ningún producto.'"]
    K -->|yes| M["_lr_split_recompute(source, child)"]
    M --> N["lr.pos.operation.log('split_check', ...)"]
    N --> O["return {child_id, child_uuid, operation_uuid}"]
```

Specifics worth knowing:

- **Full-line move** is a plain `write({"order_id": child.id})` — the original record survives, so its KDS history travels with it.
- **Partial split** uses `copy()`. The copy inherits `kds_state`, `kds_sent_at`, `kds_started_at`, `kds_ready_at`, `kds_done_at` and `lr_kds_event`, with one deliberate override: if the line was already sent (`kds_sent_at` set, or `kds_state` in `preparing`/`ready`), the copy is forced to `kds_state = "done"`. The comment states the reason — a split of an already-fired comanda **redistributes an existing task, it does not create a new one**; an active copy would make the station cook the same quantity twice. Both lines then have their amounts recomputed via `_compute_amount_line_all`.
- The copy is created with `lr_skip_kds_print=True` so no extra ticket is emitted, and every KDS/employee write in this flow carries `lr_kds_internal` / `lr_skip_capacity_check` server-only sentinels.
- `operation_uuid` is echoed back so the client can correlate retries.

---

## 5. Concurrency and idempotency

Two independent mechanisms protect the same check from being split twice:

```mermaid
sequenceDiagram
    participant T1 as Tablet A (retry)
    participant T2 as Tablet B
    participant S as pos.config RPC
    participant DB as pos_order

    T1->>S: lr_split_apply(..., operation_uuid = U)
    T2->>S: lr_split_apply(..., operation_uuid = U2)
    S->>DB: SELECT id FROM pos_order WHERE id = src FOR UPDATE
    Note over S,DB: T2 blocks here until T1 commits
    S->>S: _lr_split_replay(U2) -> miss
    S->>DB: create child, move lines, log operation
    S-->>T1: {child_id, ...}
    S->>DB: lock released, T2 proceeds
    S->>S: _lr_split_replay(U2) -> miss
    S->>DB: create a second child from the *remaining* lines
    S-->>T2: {child_id, ...}
```

1. **Row lock** — `_lr_lock_order` runs a raw `SELECT id FROM pos_order WHERE id = %s FOR UPDATE` and then `order.invalidate_recordset()`, serialising concurrent operations on the same source check. Without it, two requests would read the same lines and each create a child with the full quantity.
2. **Replay detection** — `_lr_split_replay(operation_uuid)` searches `lr.pos.operation` for `operation_type = 'split_check'` with `payload = operation_uuid` and returns the existing child if it is still a live split child. The client generates the uuid once per attempt (`crypto.randomUUID()` with a timestamp fallback) and keeps it across retries, so a tablet that lost the response gets the **already-created** check instead of a duplicate.

The replay check is executed **twice**: once before taking the lock (cheap fast path) and once after (covers the request that was waiting while another transaction completed the same operation). The audit log doubles as the idempotency ledger — no extra table is needed.

---

## 6. Combine and undo

```mermaid
sequenceDiagram
    participant U as Manager
    participant S as pos.config
    participant O as pos.order
    participant L as lr.pos.operation

    U->>S: lr_checks_combine(config, child_id, root_id, uuid)
    S->>S: require_manager + require_enabled
    S->>O: validate both (draft, no payments, session opened)
    S-->>U: UserError if tables differ / not child / target != root
    S->>O: child.lines.write({order_id: root.id})
    S->>O: child.write({state: cancel})
    S->>O: recompute prices on both
    S->>L: log('combine_check', source=child, target=root, payload=uuid)
    S-->>U: {source, target, moved}
```

`lr_checks_combine` guards, in order:

- both checks must exist, be distinct, belong to the config, be `draft`, unpaid, and on an open session;
- same `table_id`;
- `source` must be a **child**, and `target` must be exactly `source.lr_split_root_id`;
- the child must still have lines.

`lr_checks_undo` is the bulk version: it walks every non-cancelled child of a root, refuses the whole operation if any child is not `draft` or already carries payments (with the offending label in the message), moves all lines back, cancels the children and logs `undo_split` with `qty = total moved`.

Both operations write through the employee capacity guard with `lr_skip_capacity_check=_LR_SKIP_CAPACITY` and cancel children with `lr_kds_internal=_LR_KDS_INTERNAL`, because the operation was already authorised by a manager, and re-asking the per-line capability matrix would reject a legal structural action. See [employee master and access](../la_recaida_employees_addon/employee_master_and_access.md) for the sentinel's rationale: a boolean flag in the JSON-RPC context is not a trust boundary, so only Python code can supply the object.

---

## 7. Frontend

### 7.1 `split_lineage.js` — closing the native paths

Two patches keep a single entry point for splitting:

```mermaid
flowchart LR
    subgraph Blocked["SplitBillScreen (pos_restaurant) — blocked"]
        B1["_createNewSplitOrder"]
        B2["createSplittedOrder"]
        B3["paySplittedOrder"]
    end
    subgraph Enabled["ControlButtons — patched"]
        E1["openSplitPage()"]
    end
    B1 --> W["warning: 'Divide con la pantalla de La Recaída.'"]
    B2 --> W
    B3 --> W
    E1 --> F{"config.lr_split_enabled?"}
    F -->|no| W2["warning: 'Split check en mantenimiento.'"]
    F -->|yes| SYN["pos.syncAllOrders({force: true, throw: true})"]
    SYN --> NAV["pos.navigate('LrSplitScreen', {orderUuid})"]
    SYN -->|throws| ERR["danger: 'No se pudo guardar la cuenta para dividir.'"]
```

- The three native split methods return `null` / show a warning so that no client-side order creation path can bypass the server. This mirrors the `PosOrder._get_open_order` server guard which refuses to resolve a client-supplied child payload.
- `openSplitPage` **forces a sync before navigating**: the server needs the up-to-date lines, and the snapshot is read from the database. `throw: true` turns a failed sync into the danger notification instead of opening a page that would show stale data.

### 7.2 `LrSplitScreen` — the only split UI

| Aspect | Detail |
| --- | --- |
| Registration | `registry.category("pos_pages").add("LrSplitScreen", …)` |
| Route | `/pos/ui/${odoo.pos_config_id}/split/{string:orderUuid}` |
| Props | `orderUuid` (declared with `useProps`) |
| Persistence | `static storeOnOrder = false` — screen state is never written onto the order |
| Store | `proxy({data, loading, error, saving, label, qty, operationUuid})` |

Behaviour:

1. **`load()`** calls `lr_split_snapshot` and seeds `state.label` from `next_label` and `state.qty[line.id] = 0` for every root line. Missing `pos.data.orm` short-circuits to *"El servicio de datos del POS no está disponible."*
2. **`setQty`** clamps the typed quantity into `[0, line.qty]`, so the UI can never ask the server for more than exists (the server clamps again in `lr_split_apply`).
3. **`canApply()`** requires at least one item with `qty > 0`, a non-blank label, and no in-flight save.
4. **`applySplit()`** first shows a `ConfirmationDialog` when the table already has open checks — *"Vas a crear una segunda cuenta para la misma mesa. Si solo querías agregar productos, vuelve y usa la cuenta existente."* — because a second tab usually means a duplicated check. Confirming proceeds to `_applySplit()`.
5. **`_applySplit()`** calls `lr_split_apply`, then `await this.pos.data.resetIndexedDB()` and `window.location.reload()`. Reloading is the deliberate, blunt way to guarantee the local POS model matches the server after the lineage changed; the comment notes it avoids the UI inventing lines or amounts.
6. **Errors** go through `errorMessage` and `lrNotifyError` from [`la_recaida_branding`](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon/la_recaida_branding_addon_readable_errors.md), with a hint that the check was left untouched.
7. **`openCheck(check)`** resolves the uuid in `pos.models["pos.order"]`; if the local model has not been refreshed it warns *"Recarga los datos del POS para abrir esta cuenta."* rather than opening an empty payment screen. `back()` returns to `ProductScreen`.

The template `static/src/xml/split_screen.xml` (`t-name="la_recaida_pos_ops.LrSplitScreen"`) renders the root lines with a quantity input per line, a label field, the primary button, and the list of the table's checks with an *Abrir / Cobrar* action. `static/src/css/split_screen.css` carries the layout; the assets are declared in `point_of_sale._assets_pos`.

---

## 8. Interaction with other modules

| Module | Relationship |
| --- | --- |
| [order lifecycle](la_recaida_pos_ops_order_lifecycle.md) | Owns the `lr_split_*` fields, blocks cancelling a root with draft children, and refuses to negotiate a client-created child in `_get_open_order` |
| [operation audit](la_recaida_pos_ops_operation_audit.md) | `lr.pos.operation.log` is the sink for `split_check` / `combine_check` / `undo_split` **and** the idempotency ledger |
| [`la_recaida_kds`](../../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md) | Partial splits propagate and neutralise `kds_*` fields; `lr_kds_internal` unlocks technical KDS writes; `lr_skip_kds_print` avoids duplicate tickets |
| [`la_recaida_employees`](../la_recaida_employees_addon.md) | `_LR_SKIP_CAPACITY` bypasses the per-line capability guard (`discount`, `price`, `refund`, sent-line deletion) for manager-authorised structural moves |
| [`la_recaida_branding`](../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md) | `lr_is_pos_manager` (authority), `errorMessage`, `lrNotifyError`, `LrGlyph` |
| [`la_recaida_audit`](../../audit_compliance_and_quality_assurance/la_recaida_audit_addon.md) | Reads `lr.pos.operation` rows; a split shows up as an audited POS operation |

Because the audit model declares a multi-company record rule (`security/la_recaida_pos_ops_security.xml`), `lr.pos.operation` writes from the split flow stay within the current company — `log()` forces both `user_id` and `company_id` from the environment so an RPC caller cannot attribute the operation elsewhere.

---

## 9. Error catalogue

| Condition | Error |
| --- | --- |
| Non-numeric / boolean / `NaN` / fractional id or qty | `UserError` — *"El valor de %s no es válido."* |
| Bad order uuid | `UserError` — *"El identificador de la cuenta no es válido."* |
| Bad operation uuid | `UserError` — *"El identificador de la operación no es válido."* |
| Config missing or unreadable | `UserError` — *"El punto de venta no es válido."* |
| Feature flag off | `UserError` — *"El split check está deshabilitado para este punto de venta."* |
| Check from another POS | `UserError` — *"La cuenta no pertenece a este punto de venta."* |
| Not draft | `UserError` — *"Solo se pueden modificar cuentas abiertas."* |
| Payments applied | `UserError` — *"No puedes modificar una cuenta con pagos aplicados."* |
| Session closed | `UserError` — *"La sesión de caja no está abierta."* |
| Non-manager on combine/undo/list | `AccessError` — *"Necesitas permisos de encargado para esta operación."* |
| No POS group | `AccessError` — *"No tienes acceso al punto de venta."* |
| Same source and target | `UserError` — *"Selecciona dos cuentas distintas."* |
| Different tables on combine | `UserError` — *"Las cuentas deben ser de la misma mesa."* |
| Combining a non-child or into a non-root | `UserError` — *"Solo puedes combinar una cuenta hija en su cuenta raíz."* |
| Undo on a child | `UserError` — *"Selecciona la cuenta raíz, no una cuenta hija."* |
| Undo with a paid child | `UserError` — *"No puedes deshacer: la cuenta %s tiene pagos aplicados."* |
| Nothing moved | `UserError` — *"No se movió ningún producto."* (child is unlinked first) |

---

## 10. Testing and operations

- End-to-end coverage lives in the Playwright suite: `npm run test:dividir` (see [`qa/package.json`](../../audit_compliance_and_quality_assurance/qa_and_audit.md)), which runs `specs/dividir.spec.mjs` with `QA_ALLOW_WRITES=1`. It is also part of `test:writes`.
- Manual smoke test for a new POS: enable `lr_split_enabled`, open a check on a table, split two items, confirm the child appears in *"Cuentas de la mesa"*, then combine it back (manager) and finally undo a multi-child split.
- Both combine and undo should leave matching rows in *Operaciones POS* (`lr.pos.operation`) with the expected `operation_type`.
- The repository also ships `scripts/ui_check.sh` (see [runtime deployment](../../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md)) for a quick UI sanity pass.

---

## 11. Extension notes

- **Adding a field to the snapshot** requires touching `lr_split_snapshot`'s row builders and `split_screen.xml`; the component keeps everything in `state.data`, so no client-side model change is needed.
- **Adding a new structural operation** should follow the existing pattern: harden the ids with the `_lr_split_*` helpers, reuse `_lr_split_validate`, log through `lr.pos.operation.log`, and carry `lr_skip_capacity_check` / `lr_kds_internal` when the action is already manager-authorised.
- **Idempotency is keyed on the audit `payload`**, so any new RPC that must be retry-safe should pass its `operation_uuid` through `_lr_split_operation_uuid` and into `log(payload=…)` the same way, plus a matching `_lr_split_replay`-style lookup.
- The `_lr_lock_order` lock is scoped to the source order row. Operations spanning several orders (undo) should be extended with a lock on the root if concurrent splits on the same root become realistic.

---

## Related pages

- [la_recaida_pos_ops addon](../la_recaida_pos_ops_addon.md)
- [POS service operations and workforce controls](../../pos_service_operations_and_workforce_controls.md)
- [Order lifecycle](la_recaida_pos_ops_order_lifecycle.md)
- [Operation audit](la_recaida_pos_ops_operation_audit.md)
- [Floor reservations](la_recaida_pos_ops_floor_reservations.md)
- [Notice logging](la_recaida_pos_ops_notice_logging.md)
- [la_recaida_employees addon](../la_recaida_employees_addon.md)
- [la_recaida_kds addon](../../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md)
- [QA and audit](../../audit_compliance_and_quality_assurance/qa_and_audit.md)
