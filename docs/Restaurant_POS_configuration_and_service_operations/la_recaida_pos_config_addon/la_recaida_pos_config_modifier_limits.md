# La Recaida POS Config — Modifier Limits

The **Modifier Limits** module is the smallest part of the `la_recaida_pos_config` addon, and the only
one that does not touch `pos.config` or `res.config.settings`. It adds an opt-in **per-attribute-group
min/max selection rule** to the product catalogue and enforces it on every POS order line written to
the database.

In plain terms: for any product template, the manager can say *"this group of modifiers must have at
least N options"* and *"never more than M options"* — and the server refuses any `pos.order.line` that
breaks those rules.

| Component | File | Role |
|---|---|---|
| `ProductTemplateAttributeLine` | `extra-addons/la_recaida_pos_config/models/product_template_attribute_line.py` | Stores and validates the two configuration fields `lr_min_select` / `lr_max_select` on the attribute group of a product template |
| `PosOrderLine` | `extra-addons/la_recaida_pos_config/models/product_template_attribute_line.py` | Enforces those limits on `pos.order.line` via `_lr_check_modifier_limits()`, hooked into `create()` and `write()` |
| Manifest + package init | `extra-addons/la_recaida_pos_config/__manifest__.py`, `__init__.py`, `models/__init__.py` | Registers the model file and the backend view that exposes the two columns |

Unlike the other pages of this addon, **no new model, no new field on `pos.config`, and no new
security rule** is introduced: the feature is a pure extension of existing core models.

Sibling pages of the addon:
[control center](la_recaida_pos_config_control_center.md),
[backup & restore](la_recaida_pos_config_backup_restore.md),
[menu schedule](la_recaida_pos_config_menu_schedule.md).
Addon-level overview: [la_recaida_pos_config_addon.md](../la_recaida_pos_config_addon.md).

---

## 1. Position in the system

The feature sits between the **catalogue** (where limits are configured) and the **POS order pipeline**
(where they are enforced). It depends only on `point_of_sale` and `product`, but it is packaged inside
`la_recaida_pos_config` because that is where the restaurant's catalogue-facing configuration lives.

```mermaid
flowchart TD
    subgraph CORE["Odoo 20 core"]
        PT["product.template"]
        PTAL["product.template.attribute.line<br/>attribute group per template"]
        PTAV["product.template.attribute.value<br/>selectable option of the group"]
        POL["pos.order.line<br/>line written by the POS sync"]
        POSYNC["pos.order.sync_from_ui()"]
    end

    subgraph MOD["Modifier Limits (this module)"]
        CFG["ProductTemplateAttributeLine<br/>lr_min_select / lr_max_select"]
        CHK["PosOrderLine<br/>_lr_check_modifier_limits()"]
    end

    subgraph ADDON["la_recaida_pos_config addon"]
        CC["Control Center<br/>res.config.settings panel"]
        BR["Backup / Restore<br/>lr.config.export / lr.config.import"]
        MENU["Menu schedule<br/>lr.pos.menu"]
    end

    VIEW["views/product_attribute_line_views.xml<br/>backend list columns"]

    PT --> PTAL
    PTAL --> PTAV
    PTAV --> POL
    PTAL --> CFG
    CFG --> VIEW
    POSYNC --> POL
    POL --> CHK
    CFG -.->|"limits read at validation time"| CHK
```

```mermaid
flowchart LR
    subgraph ALL["la_recaida_pos_config (addon) modules"]
        M1["Control Center<br/>pos.config + res.config.settings"]
        M2["Menu schedule<br/>lr.pos.menu"]
        M3["Backup / restore<br/>v1 JSON payload"]
        M4["Modifier limits<br/>(this page)"]
    end

    CORE["point_of_sale<br/>pos.order.line, product.template"] --> M1
    CORE --> M2
    CORE --> M3
    CORE --> M4
    M1 -.->|"same addon, different models"| M4
    M3 -.->|"does NOT export limits"| M4
```

Two relationships are worth stating explicitly:

* **Backup/restore does not cover this feature.** The v1 payload built by
  `ResConfigSettings.lr_build_config_payload()` (see
  [backup & restore](la_recaida_pos_config_backup_restore.md)) only carries `pos.config`,
  `kds.printer`, `pos.category` and the checklist `ir.config_parameter` keys. `lr_min_select` /
  `lr_max_select` live on `product.template.attribute.line` and are therefore **outside** the backup.
* **The Control Center panel does not manage them either.** The panel is a Settings façade on
  `pos.config` (see [control center](la_recaida_pos_config_control_center.md)); modifier limits are
  edited in the standard product form.

---

## 2. Configuration surface

### 2.1 The two fields

`ProductTemplateAttributeLine` inherits `product.template.attribute.line`, i.e. the *group of options*
of a given attribute for a given product template (one row per attribute of the product, and the row
owns the eligible values plus their extra prices).

| Field | Type | Default | Semantics |
|---|---|---|---|
| `lr_min_select` | `Integer` | `0` | Number of options of this group that **must** be chosen to sell the product in the POS. `0` = no minimum. |
| `lr_max_select` | `Integer` | `0` | Upper bound of options of this group **per order line**. `0` = no limit. |

Both labels and help texts are Spanish and user-facing (`"Mínimo a elegir"`, `"Máximo a elegir"`), and
the messages are wrapped in `self.env._(...)` so they stay translatable.

### 2.2 Where the manager edits them

`extra-addons/la_recaida_pos_config/views/product_attribute_line_views.xml` injects the two columns
into the attribute tab of the product template form:

```xml
<xpath expr="//field[@name='attribute_line_ids']/list/field[@name='value_ids']" position="after">
    <field name="lr_min_select" optional="show"/>
    <field name="lr_max_select" optional="show"/>
</xpath>
```

* The inherited view is `product.product_template_only_form_view` — the note in the XML explains why:
  the attribute tab only exists in that final view, so the xpath must target it there.
* `optional="show"` means the columns are visible by default but the user can hide them from the
  optional-columns menu, so the default product form stays uncluttered.
* The view file is loaded from the manifest `data` list (version `20.0.1.4.0`), together with the
  addon's security files and the other configuration views.

Position in the product form:

```mermaid
flowchart TD
    FORM["product.template form<br/>product.product_template_only_form_view"] --> TAB["Attributes tab"]
    TAB --> LIST["attribute_line_ids list"]
    LIST --> V["Attribute"]
    LIST --> VALS["value_ids<br/>eligible options"]
    VALS -->|"position=after, added by this module"| MIN["lr_min_select"]
    VALS --> MAX["lr_max_select"]
    MAX --> EXTRA["Price extra / other core columns"]
```

### 2.3 Configuration-time validation

A `@api.constrains` on the two fields keeps the data coherent before any sale happens:

```mermaid
flowchart TD
    W["write/create on product.template.attribute.line"] --> C{"_check_lr_select_limits"}
    C --> N{"min < 0 or max < 0?"}
    N -->|"yes"| E1["ValidationError<br/>'Los límites de modificadores no pueden ser negativos.'"]
    N -->|"no"| M{"max is set AND min > max?"}
    M -->|"yes"| E2["ValidationError<br/>'El mínimo de (attribute) no puede superar su máximo.'"]
    M -->|"no"| OK["accepted"]
```

Note that `max == 0` (no limit) is explicitly excluded from the second check, so `min = 2, max = 0`
("at least two, no ceiling") is a legal configuration.

---

## 3. Runtime enforcement

### 3.1 What a POS order line carries

In Odoo 20, `pos.order.line.attribute_value_ids` is a plain `Many2many` to
**`product.template.attribute.value`** (`reference/odoo-20.0/addons/point_of_sale/models/pos_order_line.py`),
and it is part of the data loaded to and from the client (`_load_pos_data_fields` includes
`attribute_value_ids`). Each of those values exposes `attribute_id` as a stored related field
(`reference/odoo-20.0/addons/product/models/product_template_attribute_value.py`), which is exactly
what makes "count how many chosen options belong to this group" cheap and reliable.

The validation therefore groups by attribute, not by attribute line id: for every line of the product
template that has at least one limit configured, it counts the selected values whose `attribute_id`
equals the group's attribute.

### 3.2 The algorithm

```mermaid
flowchart TD
    S["_lr_check_modifier_limits()<br/>on pos.order.line recordset"] --> L1{"for each line"}
    L1 --> T["template = line.product_id.product_tmpl_id"]
    T --> F["limits = template.attribute_line_ids<br/>filtered on lr_min_select or lr_max_select"]
    F --> Z{"limits empty?"}
    Z -->|"yes"| SKIP["nothing to check<br/>(zero-configuration products untouched)"]
    Z -->|"no"| G{"for each attr_line in limits"}
    G --> CNT["count = number of line.attribute_value_ids<br/>whose attribute_id == attr_line.attribute_id"]
    CNT --> MINC{"count < lr_min_select?"}
    MINC -->|"yes"| UM["UserError<br/>'product requiere al menos min opción(es)<br/>de attribute.'"]
    MINC -->|"no"| MAXC{"lr_max_select set<br/>AND count > lr_max_select?"}
    MAXC -->|"yes"| UX["UserError<br/>'product admite como máximo max opción(es)<br/>de attribute.'"]
    MAXC -->|"no"| NEXT["next group"]
    NEXT --> G
```

Two properties are deliberate:

1. **Opt-in and backwards compatible.** The `filtered(... or ...)` on the limits is a fast path: a
   product with no configured limits is never validated, so the whole existing catalogue keeps selling
   exactly as before (this is stated in the method docstring: *"Sin límites configurados no se toca
   nada"*).
2. **`0` means "no rule".** `lr_min_select = 0` skips the minimum branch, `lr_max_select = 0` skips the
   maximum branch.

### 3.3 The hooks: `create()` and `write()`

```python
@api.model_create_multi
def create(self, vals_list):
    lines = super().create(vals_list)
    lines._lr_check_modifier_limits()
    return lines

def write(self, vals):
    res = super().write(vals)
    if "attribute_value_ids" in vals or "product_id" in vals:
        self._lr_check_modifier_limits()
    return res
```

* `create()` validates the whole batch after `super()`, which is why a single bad line aborts the
  creation of the batch (and, transactionally, the surrounding request).
* `write()` only re-validates when the write actually changes the selected options or the product —
  this keeps ordinary writes (quantity, discount, notes, KDS timestamps, audit fields written by
  `la_recaida_audit` or `la_recaida_pos_ops`) free of validation cost and free of surprises.

### 3.4 End-to-end flow: from the POS to the database

The POS client never evaluates the limits itself; the check is purely server-side. The interaction is
therefore a sync round-trip:

```mermaid
sequenceDiagram
    participant C as POS client (browser)
    participant S as pos.order.sync_from_ui()
    participant L as pos.order.line
    participant M as _lr_check_modifier_limits()
    participant P as product.template.attribute.line

    C->>S: sync order payload (lines with attribute_value_ids)
    S->>L: create / write line
    L->>M: run validation after super()
    M->>P: read lr_min_select / lr_max_select of the product template
    alt limits satisfied
        P-->>M: counts within range
        M-->>L: ok
        L-->>S: order stored
        S-->>C: read_pos_data (saved order)
    else limit violated
        P-->>M: count out of range
        M-->>S: UserError (translated message)
        S-->>C: RPC error, order not stored
    end
```

### 3.5 Why the POS does not pre-validate

Core Odoo 20 ships `product.template.attribute.line` to the POS through the `pos.load.mixin` whitelist
`_load_pos_data_fields()` = `['display_name', 'attribute_id', 'product_template_value_ids', 'active']`
(`reference/odoo-20.0/addons/point_of_sale/models/product_attribute.py`). **The two `lr_*` fields are
not in that list**, and this module adds no JavaScript asset and no override of that whitelist.

Consequences to keep in mind when operating the restaurant:

* The cashier discovers the rule **only when the order syncs**, with a server-side `UserError` message.
  Because `pos.order.sync_from_ui()` does not catch the exception, the failing call aborts and the order
  stays unsynchronised on the terminal / in the session.
* If client-side feedback is ever wanted, the correct hook is an override of
  `_load_pos_data_fields()` on `product.template.attribute.line` that calls `super()` and appends
  `lr_min_select` and `lr_max_select` — the data pipeline already exists
  (`product.template.attribute.line` is loaded per `product.template`).
* The limits are a *catalogue* rule, so a change takes effect for new syncs immediately (the limits are
  read from the DB on every validation); no session restart is needed for the server-side check.

---

## 4. Operational notes and edge cases

| Situation | Behaviour |
|---|---|
| Product with no limits configured | Validation is skipped entirely; identical to stock Odoo. |
| `lr_min_select = 0`, `lr_max_select > 0` | Only the ceiling is enforced. |
| `lr_min_select > 0`, `lr_max_select = 0` | Only the floor is enforced. |
| Both fields `> 0` | Inclusive range: `min <= count <= max`. |
| Line with an empty `attribute_value_ids` | Counts as `0`, so it violates any `lr_min_select > 0`. This matters for lines created by automation (scripts, server-side order creation) instead of the POS configurator. |
| Limits changed after orders exist | Existing lines are not retro-validated: the rule only runs on `create()` and on `write()` of `attribute_value_ids` / `product_id`. |
| Draft order edited in the POS | The client re-sends the full line payload, `attribute_value_ids` is in `vals`, so the rule runs again on `write()`. |
| Refunds / server-side order creation | `pos.order.line._prepare_refund_data()` in core does not copy `attribute_value_ids`, so any ORM path that rebuilds a line from scratch instead of replaying the client payload can trip the minimum rule. Validate refunds on a product with `lr_min_select > 0` before enabling minimums on refundable catalogue items. |
| Permissions | No ACL or record rule is added by this module (`security/ir.access.csv` contains no rows for these models). Configuring the limits requires ordinary write access on `product.template` / `product.template.attribute.line`; a POS user who can edit products can therefore change the rule. Enforcing the limits themselves is done with `UserError`, which applies to every caller, including admin and imports. |
| Error type | Configuration errors raise `ValidationError`; sale-time errors raise `UserError`. Both abort the transaction, so a violation never leaves a half-saved order. |

---

## 5. Code map

```mermaid
classDiagram
    class ProductTemplateAttributeLine {
        +Integer lr_min_select
        +Integer lr_max_select
        +_check_lr_select_limits()
    }
    class PosOrderLine {
        +_lr_check_modifier_limits()
        +create(vals_list)
        +write(vals)
    }
    ProductTemplateAttributeLine --|> product_template_attribute_line : inherits
    PosOrderLine --|> pos_order_line : inherits
    PosOrderLine ..> ProductTemplateAttributeLine : reads limits through product_id.product_tmpl_id.attribute_line_ids
```

| Path | Content |
|---|---|
| `extra-addons/la_recaida_pos_config/__manifest__.py` | Version `20.0.1.4.0`; depends on `point_of_sale`, `pos_restaurant`, `pos_hr`, `l10n_mx`, `la_recaida_kds`, `la_recaida_branding`; loads `views/product_attribute_line_views.xml` in `data`; POS assets are the menu filter JS of the addon, **not** this feature |
| `extra-addons/la_recaida_pos_config/__init__.py`, `models/__init__.py` | Import chain that registers `models/product_template_attribute_line.py` |
| `extra-addons/la_recaida_pos_config/models/product_template_attribute_line.py` | The two classes documented above |
| `extra-addons/la_recaida_pos_config/views/product_attribute_line_views.xml` | Backend columns in the product form |

---

## 6. Verification

* Install/upgrade the addon and check the two columns appear in the *Attributes* tab of a product with
  attribute lines, and that `min > max` and negative values are rejected when saving.
* Configure a product with `lr_min_select = 1`, sell it from the POS without choosing the option, and
  confirm the sync fails with the Spanish `UserError` (order not stored) instead of silently saving.
* Regression check for existing catalogue: sell a product **without** limits and confirm no message and
  no behaviour change.
* Tooling used elsewhere in this repository: `ruff check` / `ty check` (`ruff.toml`, `ty.toml`) and the
  Odoo test runner through the compose service, e.g.
  `docker compose exec odoo odoo -d odoo_pos --test-tags /la_recaida_pos_config --stop-after-init`
  (see `docker-compose.yml` and the addon's design notes in
  `docs/investigacion-modulo-configuracion.md`).
