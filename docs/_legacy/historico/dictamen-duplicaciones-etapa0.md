# Dictamen de duplicaciones — Etapa 0

- **Fecha:** 2026-12-14
- **Commit base:** `c856e96`
- **Evidencia:** código en disco + consulta de solo lectura a `odoo_pos` vía MCP
  `odoo-db`.

## 1. Flujo 86 / inventario (`la_recaida_pos_admin` vs `la_recaida_inventory`)

### Hallazgo

No es una copia literal: es una implementación base partida entre dos módulos.

- `la_recaida_pos_admin`:
  - campo `pos.config.lr_auto_86` (`models/pos_config.py:50`);
  - helpers y métodos `_lr_inventory_require_user`, `_lr_quantities_by_product`,
    `lr_inventory_data`, `lr_inventory_save`, `lr_inventory_set_auto`,
    `_lr_recompute_86`, `_cron_lr_auto_86` (`models/pos_config.py:649-921`);
  - cron `cron_lr_auto_86` (`data/ir_cron.xml:3`);
  - reacción de orden pagada que recalcula 86 (`models/pos_order.py:12-16`).
- `la_recaida_inventory`:
  - extiende `lr_inventory_data` con eventos, mermas e ingredientes
    (`models/pos_config.py:88-172`);
  - extiende `lr_inventory_save` para registrar la causa en `lr.inventory.86`
    (`models/pos_config.py:612-633`);
  - dueño del modelo de procedencia, de la cascada y de la reactivación
    (`models/lr_inventory_86.py`, `lr_inventory_86_impact/cascade/release_*`);
  - consume `_lr_recompute_86` desde consumo y conteos
    (`models/lr_consume_event.py:422-428`, `models/pos_config.py:371-372`).
- La dependencia real es `la_recaida_inventory → la_recaida_pos_admin`
  (`la_recaida_inventory/__manifest__.py:14`). Por tanto, `pos_admin` no puede llamar
  código de `inventory` sin un ciclo directo.

### Autoridad

**`la_recaida_inventory` es la autoridad funcional del dominio 86**: definición de 86,
procedencia, cascada, reactivación y reglas de disponibilidad. El bloque de auto-stock en
`pos_admin` es una implementación transitoria que debe moverse a `inventory` en la Etapa 4
junto con `lr_auto_86`, `_lr_recompute_86`, `_cron_lr_auto_86` y el xmlid del cron.

### Decisión para Etapa 1

No se elimina el bloque de `pos_admin` en la Etapa 1: hacerlo rompería el contrato
`inventory → pos_admin` y obligaría a invertir dependencias antes de tiempo. Etapa 1 solo
puede dividir archivos y conservar el comportamiento; la deuda se mantiene visible y
dueña designada `inventory`. La deduplicación real pertenece a Etapa 4 (inversión) o a un
módulo `base` común si se decide extraer `_lr_quantities_by_product` y la autoridad de
86 antes. No hay una segunda copia que borrar.

## 2. Reglas `auditlog.rule`

### Hallazgo

Los dos módulos extienden `auditlog.rule` con el mismo patrón idempotente, pero con listas
disjuntas de modelos:

- `la_recaida_pos_admin/models/auditlog_rule.py`: 8 modelos (`pos.config`, `pos.order`,
  `pos.session`, `hr.employee`, `kds.printer`, `lr.pos.operation`,
  `lr.table.reservation`, `lr.pos.cash.drawer`), xmlid en `la_recaida_pos_admin`, invocado
  por su hook y `data/auditlog_rules.xml`.
- `la_recaida_inventory/models/auditlog_rule.py`: 4 modelos (`lr.recipe`,
  `lr.recipe.version`, `lr.waste`, `lr.inventory.count`), xmlid en
  `la_recaida_inventory`, invocado por su `data/auditlog_rules.xml`.

En `odoo_pos` hay 13 reglas `confirmed`, una por modelo, sin duplicados por
`auditlog_rule_model_uniq`. La regla extra de `product.template` (id 3) existe y no es
gestionada por estos dos helpers.

### Autoridad y decisión

La autoridad conceptual es `la_recaida_audit` (eventos y reglas transversales), pero en el
grafo actual `la_recaida_audit → la_recaida_pos_admin`; mover los helpers a `audit` y hacer
que `pos_admin` dependa de `audit` crearía un ciclo. `inventory` también depende de
`pos_admin`.

Decisión: **no se consolida en un solo módulo durante Etapa 1**. Se conserva cada lista en
su módulo dueño de los modelos y se registra la consolidación como trabajo de Etapa 4
(después de romper las aristas hacia `pos_admin`), preferentemente en `audit` o en
`base` con una lista inyectada. No es una duplicación de datos ni un bug actual; es
duplicación del helper de reconciliación.

## 3. XMLID de `lr.pos.cash.drawer` (employees vs audit)

### Hallazgo

`ir_model_data` tiene `model_lr_pos_cash_drawer` y `field_lr_pos_cash_drawer__id` /
`__display_name` en **dos** módulos: `la_recaida_employees` y `la_recaida_audit`, ambos con
los mismos `res_id` (25741) y `noupdate = false`.

### Dictamen: comportamiento esperado del core, no residuo

- Dueño del modelo: `la_recaida_employees/models/cash_drawer.py:5` (`_name =
  "lr.pos.cash.drawer"`). `la_recaida_audit/models/lr_pos_cash_drawer.py:4` es `_inherit`
  puro (override de `write()` que loguea `drawer_difference` vía `lr.audit.event`); desde su
  creación (`d8ae7de`) nunca fue dueño.
- El core crea `model_<name>` y `field_<model>__<field>` **por cada módulo que carga el
  modelo** (lo define o lo hereda). Evidencia en `odoo_pos`: `model_pos_order` en 13
  módulos (point_of_sale, pos_hr, pos_restaurant, la_recaida_audit, …) y
  `field_pos_order__id` / `__display_name` en 14; `model_hr_employee` en 7.
- Por tanto el xmlid de `audit` no es un duplicado anómalo ni un residuo que limpiar con
  `-u`: es la fila que el core registra para `audit` al cargar el modelo heredado.
- `lr_auto_86` (`field_pos_config__lr_auto_86`) vive solo en `la_recaida_pos_admin`,
  `noupdate = false` ✓ (módulo correcto según Etapa 2: `pos_admin` conserva el campo y el
  xmlid del cron como deuda para Etapa 4).

### Decisión

No se migra ni se limpia nada en Etapa 0. El dueño efectivo del modelo es `employees`;
`audit` solo aporta el hook de auditoría. Si Etapa 3b (`la_recaida_cash`) mueve el modelo,
los xmlids de employees pasan con él y los de audit se regeneran al cargar.
