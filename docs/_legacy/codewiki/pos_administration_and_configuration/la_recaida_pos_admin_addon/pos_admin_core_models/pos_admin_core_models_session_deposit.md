# POS Admin Core Models — Session Deposit & Auto-86 Support

This module slice of `la_recaida_pos_admin` owns the **bank-deposit record on a closed POS
session** and the **product-level data that drives the automatic "86" (out-of-stock) control**.
It is the persistence and access-control layer behind the *Reportes* and *Inventario* tabs of the
in-POS manager console.

## Purpose and Scope

| Concern | What this slice provides | Where it is consumed |
| --- | --- | --- |
| Bank deposit on a shift | 5 `lr_deposit_*` fields on `pos.session`, plus `lr_day_complete` | `pos.config` console API, *Reportes* tab, Corte Z printout |
| Deposit immutability / role gate (finding **A-2**) | `PosSession.write()` guard + `lr_register_deposit()` | Cashier UI, manager console, `pos.config.lr_register_deposit` |
| Auto-86 thresholds (per product) | `lr_min_stock`, `lr_86_manual`, `lr_86_reason` on `product.template` | `PosConfig._lr_recompute_86`, `PosConfig.lr_inventory_data`, 5-minute cron |
| Auto-86 re-evaluation trigger | `PosOrder.write()` hook on `state in ("paid", "done")` | Sales flow, `point_of_sale` order sync |

Files in this module:

```
extra-addons/la_recaida_pos_admin/models/
├── __init__.py             # import order: pos_config → product_template → pos_order → pos_session → auditlog_rule
├── pos_session.py          # deposit fields + write guard + lr_register_deposit()
├── product_template.py     # lr_min_stock / lr_86_manual / lr_86_reason
└── pos_order.py            # write() hook that recomputes auto-86 on payment
```

The console-facing API of the same addon (the `pos.config` RPC endpoints, permissions, inventory
snapshot, reports and Z-cut serialization) is documented separately in
[POS Admin Core Models — Console API](pos_admin_core_models_console_api.md).
The overall model inventory lives in [POS Admin Core Models](../pos_admin_core_models.md).

## Component Map

```mermaid
flowchart TB
    subgraph sessiondep["pos_admin_core_models_session_deposit"]
        init["models/__init__.py<br/>import order"]
        sess["PosSession (pos.session)<br/>deposit fields + write guard"]
        tmpl["ProductTemplate (product.template)<br/>lr_min_stock / lr_86_manual / lr_86_reason"]
        order["PosOrder (pos.order)<br/>write() -> auto-86 recompute"]
    end

    subgraph consoleapi["pos_admin_core_models_console_api"]
        cfg["PosConfig<br/>lr_register_deposit / lr_reports_data / lr_session_z"]
        recalc["PosConfig._lr_recompute_86"]
        cron["ir.cron _cron_lr_auto_86<br/>every 5 minutes"]
    end

    subgraph external["Dependency modules"]
        brand["la_recaida_branding<br/>res.users.lr_is_pos_manager()"]
        emp["la_recaida_employees<br/>lr.pos.cash.drawer + lr_drawer_deposit_required"]
        audit["auditlog<br/>auditlog.rule on pos.session"]
        ui["pos_admin_frontend_screens<br/>LrAdminScreen"]
    end

    init --> sess
    init --> tmpl
    init --> order
    cfg --> sess
    cfg --> recalc
    order --> recalc
    cron --> recalc
    recalc --> tmpl
    sess --> brand
    cfg --> ui
    sess --> emp
    sess --> audit
```

## 1. Bank Deposit on `pos.session`

### Field Reference

| Field | Type | Notes |
| --- | --- | --- |
| `lr_deposit_amount` | `Monetary` (`currency_field="currency_id"`) | Amount physically taken to the bank. `copy=False`. |
| `lr_deposit_registered` | `Boolean`, default `False` | Set to `True` only through `lr_register_deposit()`. `copy=False`. |
| `lr_deposit_date` | `Datetime`, `readonly=True` | Stamped by `lr_register_deposit()`. `copy=False`. |
| `lr_deposit_by_id` | `Many2one("res.users")`, `ondelete="set null"` | The manager who registered the deposit. `copy=False`. |
| `lr_deposit_note` | `Text` | Free-text note ("deposit note"). `copy=False`. |
| `lr_day_complete` | `Boolean`, `compute="_compute_lr_day_complete"`, `store=True` | `state == "closed" and lr_deposit_registered`. |

Every stored field is `copy=False`: duplicating a session (standard POS action) must **not** carry
over the previous shift's deposit accounting.

### Why `lr_day_complete` is a stored computed field

`lr_day_complete` is the single truth used by reports and checklists to know whether a business day
is fully reconciled: the shift is closed **and** its cash was deposited. It depends only on
`("state", "lr_deposit_registered")`, so it is stored for cheap search/grouping while still
recomputing automatically whenever the session is closed or the deposit is registered.

```mermaid
stateDiagram-v2
    [*] --> opened: session opened
    opened --> closed: close_session_from_ui / cleanup scripts
    closed --> closed_waiting: lr_deposit_registered = False<br/>lr_day_complete = False
    opened --> closed_waiting: close without deposit
    closed_waiting --> day_complete: lr_register_deposit(amount, note)<br/>lr_day_complete = True
    state "closed · deposit registered" as day_complete
```

Once a session is `closed`, the deposit may be written **exactly once** through the sanctioned path;
after that, any further write on a closed session is rejected (see below).

### Deposit Registration Flow

```mermaid
sequenceDiagram
    participant UI as LrAdminScreen (Reportes tab)
    participant Cfg as pos.config.lr_register_deposit
    participant Sess as pos.session.lr_register_deposit
    participant Write as PosSession.write
    participant U as res.users.lr_is_pos_manager

    UI->>Cfg: call lr_register_deposit(config_id, session_id, amount, note)
    Cfg->>Cfg: _lr_admin_require_manager(), _lr_admin_config(config_id)
    Cfg->>Cfg: coerce int(session_id), float(amount) else UserError
    Cfg->>Cfg: verify session.config_id == config else UserError
    Cfg->>Sess: lr_register_deposit(amount, note)
    Sess->>U: lr_is_pos_manager()
    alt not a manager
        U-->>Sess: False
        Sess-->>UI: AccessError
    end
    Sess->>Sess: state != "closed" -> UserError
    Sess->>Sess: amount < 0 -> UserError
    Note over Sess: currency_id.round(float(amount))
    Sess->>Write: with_context(lr_deposit_internal=_LR_DEPOSIT_INTERNAL).write({...5 fields...})
    Write->>U: manager check (defence in depth)
    Write->>Write: closed + internal sentinel -> allowed
    Write-->>Sess: True
    Sess-->>Cfg: True
    Cfg-->>UI: {deposit_amount, deposit_registered, deposit_date, day_complete}
```

### Access Control (Finding A-2)

`PosSession.write()` is the primary guard. Any write whose keys intersect `_LR_DEPOSIT_FIELDS`
must satisfy **two** conditions:

1. **Role** — `self.env.user.lr_is_pos_manager()` must be truthy, otherwise
   `AccessError("Solo un encargado puede registrar o modificar el deposito de sesion.")`.
   `lr_is_pos_manager()` is the single authority for "POS manager" and is defined in
   [la_recaida_branding](../../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md)
   (`point_of_sale.group_pos_manager` or `base.group_system`).
2. **Immutability after close** — if any record being written is `state == "closed"` and the
   context flag `lr_deposit_internal` is **not** the module-level sentinel `_LR_DEPOSIT_INTERNAL`,
   the write raises `AccessError("No se puede modificar el deposito de una sesion ya cerrada.")`.

```mermaid
flowchart TD
    A["write(vals) called"] --> B{"vals ∩ _LR_DEPOSIT_FIELDS<br/>non-empty?"}
    B -- no --> OK["super().write(vals)"]
    B -- yes --> C{"user.lr_is_pos_manager()?"}
    C -- no --> E1["AccessError:<br/>solo un encargado"]
    C -- yes --> D{"any record<br/>state == closed?"}
    D -- no --> OK
    D -- yes --> F{"context['lr_deposit_internal']<br/>is _LR_DEPOSIT_INTERNAL?"}
    F -- no --> E2["AccessError:<br/>sesion ya cerrada"]
    F -- yes --> OK
```

**The sentinel trick.** `_LR_DEPOSIT_INTERNAL = object()` is a process-local identity token. Since it
cannot be serialized through JSON-RPC, no client can forge the context flag; only in-process Python
code that imports the module can pass it. `lr_register_deposit()` is the **only** supported way to
write deposit fields on a closed session — the guard still runs the manager check, so the internal
flag opens the closed-session door but never the role door.

Deposit field names are collected in `_LR_DEPOSIT_FIELDS`, so adding a new deposit column is a
one-line change in that tuple; the guard stays correct.

### Consumer Surfaces

The deposit values are read (never written directly) by the console API in
[pos_admin_core_models_console_api.md](pos_admin_core_models_console_api.md):

| Consumer | Use of the deposit data |
| --- | --- |
| `pos.config._lr_close_checklist()` | Adds a `deposit` item — `warning` when `config.lr_drawer_deposit_required` and the deposit is missing, otherwise `info` ("Registralo en Reportes" / "No requerido"). |
| `pos.config.lr_reports_data()` | `sessions[]` rows expose `deposit_amount`, `deposit_registered`, `deposit_date`, `day_complete`. |
| `pos.config.lr_session_z()` | Corte Z payload carries the same four keys. |
| `LrAdminScreen.printZ()` | Prints `Depósito: <amount>` or `Depósito: Sin registrar`. |
| `LrAdminScreen.registerDeposit()` | Posts the amount and reloads reports + snapshot. |

The per-POS policy switch `lr_drawer_deposit_required` lives on `pos.config` and is owned by
[la_recaida_employees](../../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md),
alongside the cash drawer model whose opening float feeds the deposit expectation.

## 2. Auto-86 Support Fields on `product.template`

| Field | Type | Meaning |
| --- | --- | --- |
| `lr_min_stock` | `Float`, default `0.0` | Threshold for automatic 86. `0` disables the per-product control. |
| `lr_86_manual` | `Boolean`, default `False` | The product was marked out-of-stock by a manager; the automatic rule must not revert it. |
| `lr_86_reason` | `Char` | Human-readable reason for the current 86 state. |

These three fields are the *data* half of the automatic-86 feature; the *logic* half
(`PosConfig._lr_recompute_86`, `Config.lr_inventory_save`, `lr_inventory_set_auto` and the
`_cron_lr_auto_86` cron declared in `data/ir_cron.xml`, every 5 minutes) lives in
[pos_admin_core_models_console_api.md](pos_admin_core_models_console_api.md).

The invariant enforced across both halves:

* products with `lr_86_manual = True` are **never** auto-reverted;
* products with `is_storable = False` are **never** treated as exhausted (they have no quants);
* `available_in_pos` is set to `quantity > lr_min_stock` only for the remaining set.

## 3. `PosOrder.write()` — Auto-86 Trigger

```mermaid
flowchart LR
    A["pos.order.write(vals)"] --> B["super().write(vals)"]
    B --> C{"vals.get('state') in<br/>('paid', 'done')?"}
    C -- no --> R["return result"]
    C -- yes --> D["for each order"]
    D --> E{"config.lr_auto_86?"}
    E -- no --> D
    E -- yes --> F["templates = order.lines.product_id.product_tmpl_id"]
    F --> G{"templates non-empty?"}
    G -- yes --> H["config._lr_recompute_86(templates)"]
    G -- no --> D
    H --> D
```

Design notes:

* `super().write(vals)` runs **first**, so the recompute sees the committed order state and the
  stock moves the payment produced.
* The loop is per order, so a batch write across several orders/configs only touches the configs
  that actually have `lr_auto_86` enabled.
* Only `product_tmpl_id` (not variants) is passed, because the 86 decision is per template; the
  recompute aggregates all variant quantities itself.
* The cron (`_cron_lr_auto_86`, `data/ir_cron.xml`, 5-minute interval, model
  `point_of_sale.model_pos_config`) covers stock movements that happen outside a POS payment
  (receipts, waste, transfers, manual inventory adjustments).

## 4. Data Flow Overview

```mermaid
flowchart TB
    subgraph sales["Sales path"]
        pay["pos.order reaches<br/>state paid / done"] --> hook["PosOrder.write"]
    end

    subgraph inv["Inventory path"]
        cron["ir.cron every 5 min"] --> rc["PosConfig._lr_recompute_86"]
        save["lr_inventory_save<br/>(min_stock / is_86)"] --> rc
        auto["lr_inventory_set_auto"] --> rc
    end

    hook --> rc
    rc --> tmpl["product.template<br/>available_in_pos, lr_86_manual, lr_86_reason"]
    tmpl --> board["POS product list / LrInventoryScreen"]

    subgraph cash["Cash path"]
        drawer["lr.pos.cash.drawer.lr_close"] --> sess["pos.session"]
        close["close_session_from_ui"] --> sess
        sess --> dep["lr_register_deposit()<br/>deposit fields + lr_day_complete"]
    end

    dep --> reports["lr_reports_data / lr_session_z / _lr_close_checklist"]
    reports --> ui["LrAdminScreen<br/>Reportes · Corte Z"]
```

## 5. Dependencies and Boundaries

| Direction | Module / artifact | Interaction |
| --- | --- | --- |
| Depends on | [la_recaida_branding](../../../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md) | `res.users.lr_is_pos_manager()` is the only role authority consulted by `write()` and `lr_register_deposit()`. |
| Depends on | [la_recaida_employees](../../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon.md) | `lr.pos.cash.drawer` and `pos.config.lr_drawer_deposit_required` define the expected cash that the deposit reconciles. |
| Depends on | [auditlog](../../../audit_compliance_and_quality_assurance/auditlog_addon.md) | `pos.session` is audited; the addon registers its rules from [audit_rule_configuration](../audit_rule_configuration.md) (`post_init_hook` → `auditlog.rule.lr_ensure_pos_audit_rules`). |
| Depends on | [la_recaida_kds](../../../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md) | `product.template`/`pos.order` are also inherited by KDS; the 86 fields do not collide. |
| Consumed by | [pos_admin_core_models_console_api.md](pos_admin_core_models_console_api.md) | All RPC entry points that read/write the deposit and the 86 thresholds. |
| Consumed by | [pos_admin_frontend_screens](../pos_admin_frontend_screens.md) | `LrInventoryScreen` edits `min_stock` / `is_86`; `LrAdminScreen` registers deposits and prints the Z cut. |
| Operationally touched by | [operational scripts — POS data and session fixes](../../../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_pos_data_and_session_fixes.md) | `scripts/close_pos_session.py` and `scripts/cleanup_pos_session.py` close sessions through `close_session_from_ui`, i.e. **without** registering a deposit — such sessions stay `lr_day_complete = False` and are flagged in the close checklist. |

### Consequences of the operational scripts

Neither `scripts/close_pos_session.py` nor `scripts/cleanup_pos_session.py` passes
`lr_deposit_internal`, so they can never write deposit fields on the sessions they close. That is
intentional: a session closed by an operator must still be reconciled by a manager from the
*Reportes* tab, which is where `lr_day_complete` becomes `True`.

## 6. Extension and Maintenance Notes

* **Adding a deposit column** — append the name to `_LR_DEPOSIT_FIELDS`; the write guard, the
  closed-session lock and the internal sentinel path all apply automatically. Remember
  `copy=False` to keep session duplication clean.
* **Adding another "close the shift" rule** — do it in `write()` (see the analogous
  `_LR_CONFIG_ADMIN_FIELDS` guard on `pos.config` in
  [la_recaida_pos_config_addon](../../la_recaida_pos_config_addon.md))
  rather than in the UI, because the POS client and the backend both write through the ORM.
* **Never** expose `_LR_DEPOSIT_INTERNAL` over RPC or store it in a database parameter — its
  security value depends on being an unforgeable in-process identity token.
* **Never** let `_lr_recompute_86` resurrect a product with `lr_86_manual = True`; the manual flag
  is the manager's override and the invariant is asserted in both the cron and the write path.
* `import` order in `models/__init__.py` matters: `pos_config` must load before `pos_order` and
  `pos_session`, because the console API and the order hook reference methods defined there.
