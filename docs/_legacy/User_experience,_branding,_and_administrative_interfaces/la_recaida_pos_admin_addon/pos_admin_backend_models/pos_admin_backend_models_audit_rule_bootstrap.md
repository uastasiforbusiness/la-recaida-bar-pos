# Audit Rule Bootstrap and Auto-86 Threshold Models

Backend glue of the `la_recaida_pos_admin` addon that (a) guarantees the existence of one
`auditlog.rule` per POS-related model **without duplicating rules or xmlids** on restored /
hand-built databases, and (b) provides the two small model hooks (`pos.order`,
`product.template`) that feed the *86 automático* (automatic out-of-stock) stock threshold.

- Addon page: [La Recaída POS Admin addon](../../la_recaida_pos_admin_addon.md)
- Parent module: [POS admin backend models](../pos_admin_backend_models.md)
- Sibling modules: [Console API](pos_admin_backend_models_console_api.md) ·
  [Session deposit controls](pos_admin_backend_models_session_deposit_controls.md)

---

## 1. Purpose and scope

| Responsibility | Component | Trigger |
| --- | --- | --- |
| Idempotent audit-rule / xmlid bootstrap | `auditlog.rule.lr_ensure_pos_audit_rules()` | module install (`post_init_hook`), module update (`<function>` in data XML), manual repair script |
| Register the backend model modules | `models/__init__.py` | Odoo module load |
| Threshold fields for automatic 86 | `product.template` (`lr_min_stock`, `lr_86_manual`, `lr_86_reason`) | field definition only |
| Re-evaluate 86 when an order becomes paid/done | `pos.order.write()` | any `write()` setting `state` to `paid` or `done` |

Everything in this module is **defensive by design**: the bootstrap never blocks an
installation or an upgrade, and the 86 hooks delegate the actual decision to
`pos.config._lr_recompute_86()` ([Console API module](pos_admin_backend_models_console_api.md)).

---

## 2. Architecture

```mermaid
flowchart TD
    subgraph addon["la_recaida_pos_admin"]
        INIT["models/__init__.py"] --> RULE["auditlog_rule.py<br/>AuditlogRule"]
        INIT --> ORDER["pos_order.py<br/>PosOrder"]
        INIT --> TMPL["product_template.py<br/>ProductTemplate"]
        HOOK["hooks.py::post_init_hook"] --> RULE
        XMLF["data/auditlog_rules.xml<br/>function call"] --> RULE
        CRON["data/ir_cron.xml<br/>cron_lr_auto_86"] --> PC
    end

    SCRIPT["scripts/fix_auditlog_rules.py<br/>manual repair"] --> RULE

    RULE --> ALRULE[("auditlog.rule")]
    RULE --> IRELMOD[("ir.model")]
    RULE --> IRMD[("ir.model.data")]

    ORDER --> PC["pos.config<br/>_lr_recompute_86()"]
    TMPL --> ORDER
    PC --> TMPL
    PC --> IN86[("lr.inventory.86<br/>86 cause rows")]

    ALRULE --> ENGINE["auditlog rule engine<br/>ORM patching"]
```

### 2.1 Model registration order

`extra-addons/la_recaida_pos_admin/models/__init__.py` imports, in this order:

```python
from . import pos_config_admin      # console API (sibling module)
from . import pos_config_drawer     # cash-drawer helpers (sibling module)
from . import pos_config_inventory  # inventory + 86 (sibling module)
from . import pos_config_reports    # reports / Z-cut (sibling module)
from . import pos_config_settings   # config export/import (sibling module)
from . import pos_config_system     # system + audit (sibling module)
from . import product_template      # this module
from . import pos_order             # this module
from . import pos_session           # deposit controls (sibling module)
from . import auditlog_rule         # this module
```

The order matters only cosmetically: each file declares its own `_inherit` of a core model,
so Odoo merges the inheritance classes regardless of position. The `pos_config_*` split files
are documented in [Console API](pos_admin_backend_models_console_api.md) and
[Session deposit controls](pos_admin_backend_models_session_deposit_controls.md).

---

## 3. Audit rule bootstrap (`auditlog.rule`)

### 3.1 Rule catalogue

`models/auditlog_rule.py` declares a module-level tuple `AUDIT_RULES` of
`(xmlid, technical model, human label)`:

| xmlid (`la_recaida_pos_admin.*`) | Model | Visible name |
| --- | --- | --- |
| `audit_rule_pos_config` | `pos.config` | Auditoria pos.config |
| `audit_rule_pos_order` | `pos.order` | Auditoria pos.order |
| `audit_rule_pos_session` | `pos.session` | Auditoria pos.session |
| `audit_rule_hr_employee` | `hr.employee` | Auditoria hr.employee |
| `audit_rule_kds_printer` | `kds.printer` | Auditoria kds.printer |
| `audit_rule_lr_pos_operation` | `lr.pos.operation` | Auditoria lr.pos.operation |
| `audit_rule_lr_reservation` | `lr.table.reservation` | Auditoria lr.table.reservation |
| `audit_rule_lr_pos_cash_drawer` | `lr.pos.cash.drawer` | Auditoria lr.pos.cash.drawer |

All rules are created `state="confirmed"` with `log_create`, `log_write` and `log_unlink`
enabled, i.e. the same effect a `<record>` with those flags would have, but resolved at
runtime instead of by XML id.

### 3.2 Why not plain `<record>` data?

The upstream `auditlog` addon declares a hard uniqueness constraint
(`_model_uniq = models.Constraint("unique(model_id)", ...)` in
`extra-addons/auditlog/models/auditlog_rule.py`) — one rule per model, ever. A restored
database (backup, staging clone, hand-made rule) frequently already contains the rule
**without** the `ir.model.data` xmlid, so a normal declarative record would try to create a
second rule for the same model and abort `-u la_recaida_pos_admin` with
`auditlog_rule_model_uniq`.

`data/auditlog_rules.xml` therefore contains a single `<function>` call:

```xml
<function model="auditlog.rule" name="lr_ensure_pos_audit_rules" eval="[]"/>
```

### 3.3 Algorithm

```mermaid
flowchart TD
    START(["lr_ensure_pos_audit_rules()"]) --> LOOP{"for each (xmlid, model, label)"}
    LOOP --> FIND["search auditlog.rule by model_id.model"]
    FIND --> EXISTS{"rule found?"}
    EXISTS -->|"yes"| LINK
    EXISTS -->|"no"| MODEL["search ir.model by model name"]
    MODEL --> MODELOK{"ir.model exists?"}
    MODELOK -->|"no"| SKIP["log warning, continue"] --> LOOP
    MODELOK -->|"yes"| CREATE["create rule<br/>state=confirmed<br/>log_create/write/unlink=True"]
    CREATE --> COUNT["created += 1"]
    COUNT --> LINK["search ir.model.data<br/>module=la_recaida_pos_admin, name=xmlid"]
    LINK --> DEXISTS{"xmlid exists?"}
    DEXISTS -->|"no"| DCREATE["create ir.model.data<br/>model=auditlog.rule, res_id=rule.id, noupdate=True"]
    DEXISTS -->|"yes"| DCHECK{"res_id / model / noupdate correct?"}
    DCHECK -->|"no"| DWRITE["write xmlid values"]
    DCHECK -->|"yes"| KEEP["leave untouched"]
    DCREATE --> LINKED["linked += 1"]
    DWRITE --> LINKED
    KEEP --> LINKED
    LINKED --> LOOP
    LOOP -->|"exhausted"| LOG["log info: enlazadas=N creadas=M"]
    LOG --> RET(["return (linked, created)"])
```

Key properties:

- **Idempotent.** Running it twice creates nothing new and renumbers nothing; the xmlid
  record is rewritten only if `res_id`, `model` or `noupdate` drifted.
- **Never raises.** Missing models are logged as warnings and skipped; the hook wrapper
  in `hooks.py` additionally swallows any exception, so an install/upgrade is never blocked.
- **`noupdate=True`** on the xmlid so subsequent module updates do not reset the relation.
- **Observable.** Returns `(linked, created)` and logs a single info line
  `la_recaida_pos_admin: reglas auditlog enlazadas=%d creadas=%d`.

### 3.4 Entry points

```mermaid
sequenceDiagram
    participant Op as Operator / Odoo
    participant Mod as la_recaida_pos_admin
    participant Rule as auditlog.rule
    participant Data as ir.model.data
    participant Log as Logger

    Note over Op,Mod: Case A - fresh install
    Op->>Mod: install module
    Mod->>Rule: post_init_hook -> lr_ensure_pos_audit_rules()
    Rule->>Data: create / verify 8 xmlids
    Rule-->>Log: enlazadas=8 creadas=N

    Note over Op,Mod: Case B - module update
    Op->>Mod: odoo -u la_recaida_pos_admin
    Mod->>Rule: data/auditlog_rules.xml <function>
    Rule->>Rule: search rule by model, reuse if present
    Rule->>Data: link xmlid when missing

    Note over Op,Mod: Case C - hand repair
    Op->>Rule: scripts/fix_auditlog_rules.py in odoo shell
    Rule-->>Op: prints (linked, created) then commit
```

| Entry point | File | Notes |
| --- | --- | --- |
| `post_init_hook` | `extra-addons/la_recaida_pos_admin/hooks.py` | runs on **install** only; wraps the call in `try/except` and logs `enlace de reglas auditlog fallo; correr scripts/fix_auditlog_rules.py` |
| `<function>` record | `extra-addons/la_recaida_pos_admin/data/auditlog_rules.xml` | runs on every **update** |
| `../..-u` data reload | declared in `data` list of `__manifest__.py` | the manifest also loads `data/ir_cron.xml` |
| Manual script | `scripts/fix_auditlog_rules.py` | requires `CONFIRM_DESTRUCTIVE=1`, runs `env["auditlog.rule"].lr_ensure_pos_audit_rules()` and commits; documented in [Odoo operations and data scripts](../../../Engineering,_deployment,_recovery,_and_data_lifecycle/odoo_operations_and_data_scripts/odoo_operations_and_data_scripts_pos_session_recovery.md) |

The same pattern is replicated for inventory models by
`la_recaida_inventory`'s `AuditlogRule.lr_ensure_inventory_audit_rules()` — see
[Addon bootstrap and audit configuration](../../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/addon_bootstrap_and_audit_configuration.md).
Both share the mechanics described in the
[auditlog rule engine](../../../Audit_capture,_reporting,_and_compliance/auditlog_addon/auditlog_addon_rule_engine.md):
once a rule is `confirmed`, the addon patches `create/read/write/unlink/export_data` on the
target model class in the registry.

---

## 4. Auto-86 threshold models

### 4.1 `product.template` fields

`models/product_template.py` adds three fields used by the POS inventory screen and by the
recompute routine:

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `lr_min_stock` | `Float` | `0.0` | Minimum-stock threshold ("Stock mínimo POS"). `0` disables the automatic control for that product. |
| `lr_86_manual` | `Boolean` | `False` | The 86 was set by a manager; the automatic pass must not revert it. |
| `lr_86_reason` | `Char` | – | Free-text reason ("Motivo del 86"). |

`lr_min_stock` is the field edited through `pos.config.lr_inventory_save()`,
`lr_86_manual`/`lr_86_reason` through the `is_86` branch of the same method (see
[Console API](pos_admin_backend_models_console_api.md)).

### 4.2 `pos.order.write()` hook

```python
def write(self, vals):
    result = super().write(vals)
    if vals.get("state") in ("paid", "done"):
        for order in self:
            config = order.config_id
            if not config.lr_auto_86:
                continue
            templates = order.lines.product_id.product_tmpl_id
            if templates:
                config._lr_recompute_86(templates)
    return result
```

```mermaid
sequenceDiagram
    participant POS as POS / backend
    participant Order as pos.order
    participant Config as pos.config
    participant Tmpl as product.template
    participant Q as stock.quant

    POS->>Order: write({'state': 'paid'})
    Order->>Order: super().write(vals)
    Order->>Config: read lr_auto_86
    alt lr_auto_86 is False
        Config-->>Order: skip
    else auto 86 enabled
        Order->>Tmpl: product_tmpl_id of order lines
        Order->>Config: _lr_recompute_86(templates)
        Config->>Q: _lr_quantities_by_product()
        Q-->>Config: quantity per variant
        Config->>Tmpl: write available_in_pos = quantity > lr_min_stock
    end
```

Behavioural notes:

- The recompute happens **after** the state write, so stock consumed by the sale is already
  reflected in the quants read by `_lr_quantities_by_product()`.
- Only `paid` and `done` transitions trigger it; partial/other writes are no-ops.
- Templates without `is_storable`, with `lr_86_manual = True`, or with `lr_min_stock = 0`
  are filtered out inside `_lr_recompute_86()` and never auto-toggled.
- The same routine is also invoked by the 5-minute cron `cron_lr_auto_86`
  (`data/ir_cron.xml`, `model._cron_lr_auto_86()`), by `lr_inventory_save()` and by
  `lr_inventory_set_auto()`.

The 86 cause ledger (`lr.inventory.86`) that records *why* a dish is off the menu lives in the
inventory addon — see
[Inventory consumption and 86 tracking](../../../Workforce_and_inventory_resource_controls/la_recaida_inventory_addon/inventory_consumption_and_86_tracking.md).

---

## 5. Dependencies

```mermaid
flowchart LR
    MOD["la_recaida_pos_admin<br/>(this module)"] --> AL["auditlog"]
    MOD --> POS["point_of_sale"]
    MOD --> STOCK["stock"]
    MOD --> POSHR["pos_hr"]
    MOD --> BRAND["la_recaida_branding"]
    MOD --> KDS["la_recaida_kds"]
    MOD --> PCFG["la_recaida_pos_config"]
    MOD --> EMP["la_recaida_employees"]
    MOD --> OPS["la_recaida_pos_ops"]
```

| Dependency | Why this module needs it |
| --- | --- |
| `auditlog` | `auditlog.rule` model, `_model_uniq` constraint and the ORM-patching engine |
| `point_of_sale` | `pos.order`, `pos.config`, `pos.session` |
| `stock` | `product.template.is_storable`, `stock.quant` quantities used by the 86 recompute |
| `pos_hr` / `la_recaida_employees` | employee roles, cash drawer (`lr.pos.cash.drawer`), `lr_is_pos_manager()` authority |
| `la_recaida_kds` | `kds.printer` audited by one of the bootstrap rules |
| `la_recaida_pos_ops` | `lr.pos.operation` and `lr.table.reservation` audited by bootstrap rules |
| `la_recaida_branding` | `lr_day_bounds()` and the single manager-authority helper |

Models referenced by `AUDIT_RULES` that are not `_inherit`ed here are simply skipped (with a
warning) when their module is absent, so the bootstrap stays safe in reduced test databases.

---

## 6. Operational checklist

1. **Fresh database install** — `post_init_hook` links 8 xmlids; check the log line
   `reglas auditlog enlazadas=8 creadas=0`.
2. **Upgrade fails with `auditlog_rule_model_uniq`** — run
   `CONFIRM_DESTRUCTIVE=1 odoo shell -d <db> --no-http < scripts/fix_auditlog_rules.py`,
   then repeat the upgrade.
3. **A rule must be re-linked to a different record** — the routine rewrites the
   `ir.model.data` row when `res_id` differs, so re-running the script is sufficient.
4. **Auto-86 marks everything as out of stock** — verify `lr_auto_86` per POS, that
   `lr_min_stock > 0` only on the intended products, that products are `is_storable`, and
   that no unwanted `lr_86_manual` flag blocks the automatic pass.
5. **Manual 86 not being reverted** — expected: `lr_86_manual = True` is an explicit veto.

---

## 7. Related pages

- [La Recaída POS Admin addon](../../la_recaida_pos_admin_addon.md) — manifest, assets, hooks
- [POS admin backend models](../pos_admin_backend_models.md) — module overview
- [Console API](pos_admin_backend_models_console_api.md) — permission model, snapshot, inventory, reports
- [Session deposit controls](pos_admin_backend_models_session_deposit_controls.md) — deposit fields and closure immutability
- [Customer display controller](../customer_display_controller.md) — HTTP surface of the addon
- [POS admin frontend screens](../pos_admin_frontend_screens.md) — `LrAdminScreen`, `LrInventoryScreen`
- [auditlog rule engine](../../../Audit_capture,_reporting,_and_compliance/auditlog_addon/auditlog_addon_rule_engine.md)
- [Audit capture, reporting and compliance](../../../Audit_capture,_reporting,_and_compliance.md)
