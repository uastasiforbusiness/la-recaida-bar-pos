# Blueprint técnico: `la_recaida_inventory`

| | |
|---|---|
| **Documento** | Blueprint de diseño para el módulo de inventario POS |
| **Versión** | 1.0 (borrador para aprobación) |
| **Fecha** | 2026-12-10 |
| **Estado** | Aprobado — decisiones D1–D8 ratificadas por el dueño (2026-12-10) |
| **Plan padre** | `PLAN_INVENTARIO_POS_LA_RECAIDA.md` |
| **Referencias** | `docs/pos-invariantes.md`, skills `odoo-pos-20` y `pos-restaurante`, fuente `reference/odoo-20.0/` (commit `4585e0391b`) |
| **Regla de oro** | Todo modelo, campo o xmlid marcado **[VERIFICAR]** se confirma contra el fuente local o GitHub rama 20.0 antes de escribir código. Nada se asume de memoria. |

---

## 1. Resumen ejecutivo

`la_recaida_inventory` descuenta ingredientes nativos de Odoo (`stock.move`) cuando una línea del KDS pasa a "En preparación", usando recetas versionadas y congeladas por orden. El diseño garantiza:

- **Idempotencia fuerte**: clave única a nivel de base de datos por (línea, tipo de evento, secuencia); reintentos, doble clic y dos tablets simultáneas no duplican consumo.
- **Nunca bloquea la operación**: un fallo de inventario deja el evento en `pendiente` y no detiene el KDS ni el cobro (patrón `kds_printer`, invariantes I13–I15).
- **Cero interferencia con `pos_stock`**: los productos de venta siguen siendo consumibles no storable; solo los ingredientes se rastrean. No hay doble descuento.
- **Convivencia con los flujos vivos del bar**: división de cuenta (`lr_split_apply`), recall, cancelación parcial y reembolsos tienen comportamiento explícito y probado.

## 2. Alcance

**Dentro:** recetas versionadas, consumo al preparar, deltas con signo, mermas con motivo, conteos auditados, mínimos/86, transferencias internas, compras básicas, reportes de variación.

**Fuera (no-goales explícitos):**

- Facturación de compras y conciliación proveedor (se registra recepción, no se factura).
- Trazabilidad lote a lote en consumo (Fase 6 lo habilita para ingredientes marcados; el consumo por lote con FIFO automático queda fuera del piloto).
- Bloqueo de venta por stock en el frontend del POS (la decisión D4 puede habilitarlo después; no en el piloto).
- `mrp` nativo: no se instala ni se usa. Justificación en §4.
- Preparación nativa del core (`pos.prep.order`/`pos.prep.line`): no se engancha. El único disparador es `la_recaida_kds`.

## 3. Arquitectura

```mermaid
flowchart TB
    subgraph POS["Frontend POS / KDS"]
        KDSUI["Tablero KDS (controller la_recaida_kds)"]
        ADMIN["Consola encargado (inventory_screen)"]
    end
    subgraph MOD["la_recaida_inventory"]
        EVT["lr.consume.event\n(máquina de estados)"]
        REC["lr.recipe / version / line"]
        WASTE["lr.waste"]
        COUNT["lr.inventory.count"]
        CRON["Cron: reintentos"]
    end
    subgraph EXIST["Módulos existentes"]
        KDS["la_recaida_kds\nkds_set_state"]
        OPS["la_recaida_pos_ops\nlr_split_apply"]
        ADMINM["la_recaida_pos_admin\nlr_inventory_data/save, 86"]
    end
    subgraph CORE["Odoo 20"]
        STOCK["stock / stock_account\n(move, quant, location)"]
        POSCORE["point_of_sale + pos_stock\n(sin picking: venta no storable)"]
    end
    KDSUI --> KDS --> EVT
    ADMIN --> ADMINM
    ADMIN --> WASTE
    ADMIN --> COUNT --> ADMINM
    REC --> EVT
    EVT --> STOCK
    WASTE --> STOCK
    OPS --> EVT
    EVT --> ADMINM
    CRON --> EVT
    POSCORE -.-> STOCK
```

### 3.1 Manifiesto propuesto

```python
{
    "name": "La Recaída Inventario",
    "version": "20.0.1.0.0",
    "category": "Point of Sale",
    "author": "La Recaída Bar",
    "summary": "Recetas, consumo al preparar, mermas y conteos para el POS",
    "depends": [
        "stock",                  # arrastra stock_account → pos_stock (auto_install): ver §4
        "la_recaida_kds",         # hook kds_set_state y kds_station
        "la_recaida_pos_ops",     # rebalanceo de consumo en lr_split_apply
        "la_recaida_pos_admin",   # pantalla de conteo y 86 existente
    ],
    "data": [
        "security/la_recaida_inventory_security.xml",
        "security/ir.access.csv",
        "data/stock_location_data.xml",
        "data/auditlog_rules.xml",
        "data/ir_cron_data.xml",
        "views/lr_recipe_views.xml",
        "views/lr_consume_event_views.xml",
        "views/lr_waste_views.xml",
        "views/lr_inventory_count_views.xml",
        "views/pos_config_views.xml",
    ],
    "installable": True,
    "license": "LGPL-3",
}
```

Convenciones heredadas del repo: modelos `lr.*`, campos y RPC `lr_*`, helpers privados `_lr_*`, guardas `_lr_*_require_user/manager`, auditoría operativa por `lr.pos.operation.log()`.

## 4. Restricciones técnicas verificadas

| # | Hecho | Fuente | Consecuencia de diseño |
|---|---|---|---|
| R1 | `stock_account` y `pos_stock` son `auto_install: True`; instalar `stock` los activa en cadena | Manifiestos GitHub 20.0 | Los productos de venta NO deben ser `is_storable` (D1). Verificación obligatoria pre-go-live (§13) |
| R2 | `pos_stock._create_order_picking` genera picking solo para líneas con movimiento real; no expande BOMs | `pos_stock/models/stock_picking.py` | `mrp` no resuelve el consumo al preparar; receta propia justificada |
| R3 | `pos.order.line.uuid` existe, es `unique` en BD y `copy=False` | `point_of_sale/models/pos_order_line.py:62,73` | Clave estable del evento = `uuid` de la línea original; las copias por split parcial reciben uuid nuevo (§6.4) |
| R4 | Split total mueve la línea (`order_id` cambia, mismo id/uuid); split parcial copia a la hija y reduce la original | `la_recaida_pos_ops/models/split_check.py:341-364` | Split total: los eventos siguen a la línea sin tocar nada. Split parcial: rebalanceo explícito de `lr_consumed_qty` (§6.4) |
| R5 | El recall existe: `kds_set_state("new")` resetea `kds_started_at` | `la_recaida_kds/models/pos_order_line.py:113-117` | Evento `reversal` con movimiento compensatorio (§6.3, D3) |
| R6 | La cancelación parcial ya se modela con `lr_kds_event = partial_cancel` | `la_recaida_kds/models/pos_order_line.py:110` | Merma proporcional al confirmar la cancelación (§6.3) |
| R7 | La pantalla de conteo solo lista productos vendibles en POS (`sale_ok` + `available_in_pos`/`pos_categ_ids`) | `la_recaida_pos_admin/models/pos_config.py:410-426` | Extender el dominio para ingredientes (Fase 5) |
| R8 | El 86 automático se recalcula al crear la orden | `la_recaida_pos_admin/models/pos_order.py:12-16` | Recalcular también al aplicar/revertir eventos de consumo |
| R9 | Unidades nativas 20.0: `ml` (referencia de Volumen), `L`, `g`, `kg`, `Units`, `Pack of 6` | `uom/data/uom_data.xml` | No crear unidades duplicadas; solo "pieza"/"botella" si hacen falta |
| R10 | El core trae `pos.prep.order`/`pos.prep.line` (preparación nativa) | Skill `odoo-pos-20` | No enganchar; documentado como no-goal para no consumir dos veces |
| R11 | `point_of_sale_update_stock_quantities` (compañía) decide si `pos_stock` mueve stock en tiempo real o al cierre | `pos_stock/models/pos_session.py` | Con productos de venta no storable es irrelevante para ventas, pero se fija explícitamente en el piloto (D2) |

## 5. Modelo de datos

### 5.1 Diagrama ER

```mermaid
erDiagram
    LR_RECIPE ||--o{ LR_RECIPE_VERSION : "versiona"
    LR_RECIPE_VERSION ||--o{ LR_RECIPE_LINE : "contiene"
    LR_RECIPE_VERSION ||--o{ LR_CONSUME_EVENT : "congela"
    POS_ORDER ||--o{ POS_ORDER_LINE : ""
    POS_ORDER_LINE ||--o{ LR_CONSUME_EVENT : "line_uuid"
    LR_CONSUME_EVENT ||--o{ STOCK_MOVE : "genera"
    LR_CONSUME_EVENT |o--o| LR_WASTE : "cancel_waste"
    LR_WASTE ||--o| STOCK_MOVE : "genera"
    LR_INVENTORY_COUNT ||--o{ LR_INVENTORY_COUNT_LINE : ""
    PRODUCT_PRODUCT ||--o{ LR_RECIPE_LINE : "ingrediente"
```

### 5.2 `lr.recipe` — cabecera de receta

| Campo | Tipo | Reglas |
|---|---|---|
| `name` | Char | requerido |
| `product_id` | M2o `product.product` | requerido, `ondelete="restrict"`; variante vendida en POS |
| `active` | Boolean | default True |
| `current_version_id` | M2o `lr.recipe.version` | readonly; la versión `published` actual |
| `company_id` | M2o `res.company` | default compañía actual |

Constraint Python: una receta activa por producto y compañía.

### 5.3 `lr.recipe.version` — versión congelable

| Campo | Tipo | Reglas |
|---|---|---|
| `recipe_id` | M2o `lr.recipe` | requerido, cascade |
| `name` | Char | auto: `v1`, `v2`, … |
| `state` | Selection | `draft` / `published` / `archived` |
| `published_at` | Datetime | al publicar |
| `line_ids` | O2m `lr.recipe.line` | editables solo en `draft` |
| `note` | Text | |

Constraints Python: una sola versión `published` por receta (publicar archiva la anterior); líneas de versión publicada son inmutables (write/unlink rechazados).

### 5.4 `lr.recipe.line` — ingrediente

| Campo | Tipo | Reglas |
|---|---|---|
| `version_id` | M2o `lr.recipe.version` | requerido, cascade |
| `ingredient_id` | M2o `product.product` | requerido; constraint: `is_storable = True` |
| `qty` | Float | > 0, por unidad de producto de venta |
| `uom_id` | M2o `uom.uom` | requerido; misma categoría que la UoM del ingrediente |
| `waste_pc` | Float | % de merma de preparación (0–100); se aplica sobre `qty` |
| `is_modifier` | Boolean | ingrediente ligado a modificador/atributo |
| `sequence`, `note` | | |

### 5.5 `lr.consume.event` — corazón del sistema

| Campo | Tipo | Reglas |
|---|---|---|
| `name` | Char | secuencia `CONSUME/yyyy/#####` |
| `kind` | Selection | `initial` / `delta` / `reversal` / `cancel_waste` |
| `seq` | Integer | 0 para `initial`; incrementa por (línea, kind) |
| `state` | Selection | `pending` / `applied` / `error` / `reverted` |
| `order_id` | M2o `pos.order` | `ondelete="set null"`, index |
| `line_id` | M2o `pos.order.line` | `ondelete="set null"`, index |
| `line_uuid` | Char | requerido, index; = `pos.order.line.uuid` (R3) |
| `station` | Selection | `bar` / `kitchen` (desde `kds_station`) |
| `location_id` | M2o `stock.location` | origen del consumo (mapa estación→ubicación, D5) |
| `qty_signed` | Float | delta de cantidad POS que cubre el evento (con signo) |
| `consumed_after` | Float | `lr_consumed_qty` acumulado de la línea tras aplicar |
| `recipe_id`, `recipe_version_id` | M2o | `ondelete="set null"` |
| `recipe_snapshot` | Json | líneas congeladas: `[{ingredient_id, qty, uom_id, waste_pc}]` |
| `move_ids` | O2m `stock.move` (`lr_consume_event_id`) | movimientos nativos generados |
| `waste_id` | M2o `lr.waste` | solo `kind = cancel_waste` |
| `attempts` | Integer | reintentos del cron |
| `last_error` | Text | último error técnico |
| `employee_id`, `user_id`, `session_id`, `company_id` | | atribución (I17) y ámbito |

**Constraint SQL (la pieza central de idempotencia):**

```python
_sql_constraints = [
    ("unique_line_kind_seq", "unique(line_uuid, kind, seq)",
     "Ya existe un evento de consumo para esta línea, tipo y secuencia."),
]
```

Manejo de carrera: el `IntegrityError` se captura en el método de aplicación y se interpreta como "otra tablet ya registró el evento" → se devuelve el evento existente sin duplicar (savepoint + retry de lectura).

### 5.6 `lr.waste` — merma

| Campo | Tipo | Reglas |
|---|---|---|
| `name` | Char | secuencia `MERMA/yyyy/#####` |
| `date` | Datetime | default now |
| `product_id` | M2o `product.product` | requerido |
| `qty` | Float | > 0 |
| `uom_id` | M2o `uom.uom` | |
| `location_id` | M2o `stock.location` | requerido |
| `reason` | Selection | `expired` / `prep` / `spill` / `damage` / `overproduction` / `cancel_after_prep` / `other` — requerido |
| `reason_text` | Char | obligatorio si `other` |
| `order_id`, `line_uuid`, `event_id` | | trazabilidad cuando proviene de cancelación |
| `move_id` | M2o `stock.move` | movimiento nativo a ubicación virtual de pérdidas **[VERIFICAR xmlid de la ubicación de pérdida nativa contra `stock/data`]** |
| `employee_id`, `user_id`, `company_id` | | responsable obligatorio (criterio de terminado del plan) |

### 5.7 `lr.inventory.count` / `lr.inventory.count.line` — hoja de conteo

Cabecera: `name`, `date`, `location_id`, `employee_id`, `state` (`draft`/`applied`), `company_id`.
Líneas: `product_id`, `expected_qty` (foto al abrir), `counted_qty`, `difference` (compute), `reason`.
La aplicación **delega en el mecanismo existente** (`stock.quant` en `inventory_mode` + `action_apply_inventory` + wizard `stock.inventory.conflict` vía `lr_inventory_save`): la hoja registra quién/cuándo/por qué y el rechazo de conteos desactualizados se reutiliza sin reimplementarlo.

### 5.8 Extensiones de modelos existentes

| Modelo | Campo nuevo | Propósito |
|---|---|---|
| `pos.config` | `lr_inventory_enabled` (Bool) | interruptor maestro del consumo |
| `pos.config` | `lr_bar_location_id`, `lr_kitchen_location_id` (M2o `stock.location`) | mapa estación → ubicación origen (D5) |
| `pos.config` | `lr_shortage_policy` (Sel: `allow_warn` / `block_prep`; default `allow_warn`) | política de stock insuficiente (D4) |
| `pos.order.line` | `lr_consumed_qty` (Float, stored) | cantidad ya consumida; base del cálculo de deltas |
| `pos.order.line` | `lr_consume_event_ids` (O2m) | trazabilidad por línea |
| `product.template` | — (se reutilizan `lr_min_stock`, `lr_86_manual`, `lr_86_reason`) | mínimos y 86 existentes |

Nota de frontend: si algún campo nuevo debe llegar a la UI del POS, se agrega a `_load_pos_data_fields` (`pos.load.mixin`). El tablero KDS es un controller propio que lee del servidor, por lo que en el piloto no se requiere tocar el mixin. **[VERIFICAR en Fase 4 si la consola de encargado necesita `lr_consumed_qty` en la carga POS.]**

### 5.9 Ubicaciones y datos

- `data/stock_location_data.xml`: ubicación virtual "Consumo La Recaída" (`usage="production"`) destino de los movimientos de consumo; las barras/cocina son ubicaciones internas creadas en el piloto (decisión D5).
- `data/auditlog_rules.xml`: reglas `confirmed` sobre `lr.recipe`, `lr.recipe.version`, `lr.waste`, `lr.inventory.count` (coherente con I6).
- `data/ir_cron_data.xml`: reintento de eventos `pending`/`error` cada 5 minutos (límite 50 eventos por pasada).

## 6. Lógica de consumo

### 6.1 Máquina de estados del evento

```mermaid
stateDiagram-v2
    [*] --> pending : crear (KDS "Empezar" / delta / cancelación)
    pending --> applied : movimientos done OK
    pending --> error : excepción técnica
    error --> applied : reintento (cron o botón) OK
    error --> pending : reprogramar
    applied --> reverted : recall (movimientos compensatorios)
    reverted --> [*]
    applied --> [*]
```

Reglas: solo `pending`/`error` son reintentables; `applied` únicamente se revierte con un evento `reversal` nuevo (nunca se edita el aplicado — mismo espíritu que I12: historia inmutable).

### 6.2 Algoritmo de delta (pseudo-código)

```
al pasar la línea a "preparing" (o al cambiar qty con consumo activo):
  si no config.lr_inventory_enabled o la línea no tiene receta published → salir
  delta = line.qty - line.lr_consumed_qty
  si delta == 0 → salir
  kind, seq = ("initial", 0) si lr_consumed_qty == 0
              else ("delta", siguiente seq de la línea)
  crear evento con recipe_snapshot congelado y location por estación
  si delta > 0 → aplicar: un stock.move por ingrediente
      qty_movimiento = delta × recipe_line.qty × (1 + waste_pc/100)
      conversión uom receta → uom stock con redondeo de la UoM
      origen = location_id ; destino = ubicación de consumo (production)
      confirmar y completar en la misma transacción
      line.lr_consumed_qty += delta ; evento = applied ; recalcular 86 (R8)
  si delta < 0 → D6 confirmado: NO devolver a stock; generar lr.waste
      proporcional reason=prep y ajustar lr_consumed_qty al nuevo qty
  si falta stock y lr_shortage_policy = allow_warn → mover igual (quant
      negativo permitido por el core) y registrar aviso en el evento
  cualquier excepción → evento pending/error + last_error + log warning
      (nunca propagar al KDS: R5/I13–I15)
```

Agrupación: todos los movimientos de un evento se crean y completan en una sola transacción; si uno falla, el savepoint revierte el evento completo (no quedan consumos a medias).

### 6.3 Disparadores y casos especiales

| Evento del bar | Disparador | Comportamiento |
|---|---|---|
| Empezar preparación | `kds_set_state("preparing")` | delta §6.2; constraint `(line_uuid, initial, 0)` impide duplicar entre tablets |
| Cambio de cantidad hacia arriba | write sobre `qty` con `lr_consumed_qty > 0` | evento `delta` seq+1 |
| Cambio de cantidad hacia abajo (sin cancelación) | igual | D6 confirmado: merma proporcional |
| Recall `preparing → new` | `kds_set_state("new")` | D3 confirmado — evento `reversal`: movimientos compensatorios destino→origen, `lr_consumed_qty = 0`, evento original pasa a `reverted` |
| Cancelación total antes de preparar | `lr_kds_event = cancel` con `lr_consumed_qty == 0` | nada que consumir |
| Cancelación total después de preparar | `state = cancel` u orden cancelada | `lr.waste` por lo consumido, `reason = cancel_after_prep`, linked al evento |
| Cancelación parcial | `lr_kds_event = partial_cancel` + qty reducida | merma proporcional a las unidades canceladas (D6) |
| Reembolso (`is_refund`) | — | no repone ingredientes (decisión del plan); si la línea reembolsada nunca se preparó, nunca consumió |
| Impresora caída / fallo de movimiento | — | nunca bloquea; el evento queda `pending` y el cron reintenta |

### 6.4 Interacción con la división de cuenta (R3, R4)

- **Split total** (la línea cambia de orden): mismo `id`, mismo `uuid`, mismos eventos y `lr_consumed_qty`. Sin acción.
- **Split parcial** (copia a orden hija): la hija recibe `uuid` nuevo. Extensión de `lr_split_apply` (el manifiesto depende de `la_recaida_pos_ops`):

```
moved_consumed = min(qty_movida, original.lr_consumed_qty)
hija.lr_consumed_qty = moved_consumed
original.lr_consumed_qty -= moved_consumed
log lr.pos.operation("inventory_split_rebalance", qty=moved_consumed)
```

Los eventos históricos permanecen ligados a la línea original (`line_uuid`); el rebalanceo evita que la reducción de `qty` de la original se interprete como delta negativo (§6.2). Test obligatorio T10.

## 7. Interfaces

### 7.1 Hooks de servidor (no RPC nuevo salvo consola)

| Punto | Módulo | Mecanismo |
|---|---|---|
| Transición KDS | `la_recaida_kds.pos_order_line.kds_set_state` | override en `la_recaida_inventory` con `super()` + `_lr_consume_on_state(line, state)` envuelto en try/except |
| Split | `la_recaida_pos_ops.pos.config.lr_split_apply` | override con `super()` + rebalanceo §6.4 |
| Cancelación | `la_recaida_kds.pos_order.write` (`state = cancel`) y `lr_kds_event` | generar `lr.waste` si hay consumo aplicado |
| 86 | `la_recaida_pos_admin.pos_config._lr_recompute_86` | llamada tras `applied`/`reverted` |

### 7.2 RPC para la consola de encargado (patrón `pos.config` existente)

| Método | Permiso | Idempotencia |
|---|---|---|
| `lr_inventory_data(config_id)` *(existente, dominio extendido)* | `group_pos_user` | lectura |
| `lr_inventory_save(config_id, template_id, vals)` *(existente)* | manager elevado | wizard de conflicto protege |
| `lr_waste_log(config_id, vals)` | manager | `operation_uuid` opcional (patrón split) |
| `lr_count_open/apply(config_id, location_id)` | manager | aplicación vía quant + conflicto |
| `lr_event_retry(config_id, event_id)` | manager | constraint `(line_uuid, kind, seq)` |

Validación en todos: ids existentes, compañía del usuario, ubicación interna de la compañía, producto storable. Sin SQL directo (I20).

### 7.3 Backend (vistas)

Menú "Inventario La Recaída": Recetas (lista/form con versiones en pestaña), Eventos de consumo (lista con filtro por estado, botón "Reintentar"), Mermas, Conteos, y ajustes de `pos.config` en la vista existente.

## 8. Flujo principal

```mermaid
sequenceDiagram
    participant T as Tablet KDS
    participant K as la_recaida_kds
    participant I as la_recaida_inventory
    participant S as stock (Odoo)
    T->>K: Empezar (preparing)
    K->>I: kds_set_state("preparing") [override]
    I->>I: delta = qty - lr_consumed_qty
    alt delta > 0
        I->>I: crear lr.consume.event (unique line_uuid,initial,0)
        I->>S: stock.move por ingrediente (1 transacción)
        S-->>I: done
        I->>I: applied + lr_consumed_qty += delta + 86
    else excepción
        I->>I: pending/error + warning (no bloquea)
        Note over I,S: cron reintenta cada 5 min
    end
    I-->>K: ok (siempre)
    K-->>T: tarjeta "En preparación"
```

## 9. Seguridad y auditoría

### 9.1 Matriz de permisos (ratificada por el dueño el 2026-12-10 — D7)

| Operación | Cajero/mesero (`group_pos_user`) | Encargado (`group_pos_manager`) | Grupo nuevo `group_lr_recipe_manager` | Admin |
|---|---|---|---|---|
| Ver pantalla inventario/contar en pantalla | ✔ (lectura) | ✔ | ✔ | ✔ |
| Aplicar conteos y ajustes | ✘ | ✔ | ✔ | ✔ |
| Registrar mermas | ✘ | ✔ | ✔ | ✔ |
| Editar recetas/versiones | ✘ | ✘ | ✔ | ✔ |
| Reintentar eventos | ✘ | ✔ (backend) | ✔ | ✔ |
| Configurar ubicaciones/políticas | ✘ | ✘ | ✘ | ✔ |

`group_lr_recipe_manager` se crea en `la_recaida_inventory` e implica `group_pos_manager`. El consumo automático se ejecuta con los privilegios del flujo KDS existente (`sudo()` puntual solo en movimientos, como ya hace el módulo de admin con quants) — cada `sudo` queda justificado en el código y auditado.

### 9.2 Auditoría

- `auditlog.rule` confirmed: `lr.recipe`, `lr.recipe.version`, `lr.waste`, `lr.inventory.count` (data XML, no manual).
- `lr.pos.operation`: nuevos `operation_type` = `inventory_split_rebalance`, `inventory_reversal`, `inventory_count`. El consumo normal NO se duplica en el log operativo: el evento ya es el registro (decisión de rendimiento).
- `ir.model.access`: lectura de eventos para `group_pos_user` (transparencia en consola), escritura solo manager+.

## 10. Contabilidad y valoración

- **Piloto:** ingredientes con `valuation = manual` y `cost_method = standard`. Los movimientos de consumo no generan asientos; el costo de receta es estimado (`standard_price` cargado a mano).
- **Fase 6:** decisión de pasar a `real_time` (FIFO/AVCO por lote). Consecuencia: cada movimiento de consumo genera asiento (cuenta de consumo vs. valoración de stock) — evaluar volumen antes de activar.
- `pos_stock` valora solo productos de venta storable en el cierre de sesión; con venta no storable (D1) esa rama queda inactiva y no hay asientos de venta por stock.
- El arqueo y los asientos de sesión (I11, I12) no se tocan: el consumo vive en movimientos de stock, jamás en el extracto bancario.

## 11. Rendimiento

- Estimación: ~400 líneas/día × ~4 ingredientes ≈ 1.600 `stock.move`/día. Aceptable para el stack actual (PostgreSQL 16, un solo local).
- Mitigaciones: un savepoint por evento (no por ingrediente); índices en `lr.consume.event(state)`, `(line_uuid)`, `stock.move(lr_consume_event_id)`; cron con límite por pasada; conversión de UoM cacheada por pareja de unidades.
- El hook de consumo no añade RPC al KDS: corre dentro del `kds_set_state` existente (una llamada, mismo viaje).
- Vacumm/depuración: eventos `applied` con >180 días se archivan (`active = False`) por cron mensual, sin borrar movimientos.

## 12. Plan de pruebas

Mapeo de las 20 pruebas obligatorias del plan a archivos y tipo. Todas corren con `docker compose exec odoo odoo -d odoo_pos --test-tags /la_recaida_inventory --stop-after-init`.

| # | Prueba | Archivo | Invariante ligada |
|---|---|---|---|
| T1 | Reintento no duplica | `test_consume_event.py` | I14 |
| T2 | Dos llamadas simultáneas no duplican (IntegrityError manejado) | `test_consume_event.py` | I14 |
| T3 | Delta positivo consume solo la diferencia | `test_consume_event.py` | — |
| T4 | Delta negativo aplica regla D6 y no deja huérfanos | `test_consume_event.py` | — |
| T5 | Receta congelada (snapshot no cambia al editar versión) | `test_recipe.py` | — |
| T6 | Cancelación antes de preparar no consume | `test_kds_integration.py` | I13 |
| T7 | Cancelación después de preparar genera merma | `test_kds_integration.py` | — |
| T8 | Cancelación parcial genera merma proporcional | `test_kds_integration.py` | — |
| T9 | Recall revierte consumo (movimientos compensatorios) | `test_kds_integration.py` | I13 |
| T10 | Split total y parcial después de preparar: sin re-consumo ni pérdida | `test_split_integration.py` | I4, I13 |
| T11 | Reembolso no repone ingredientes | `test_kds_integration.py` | I3 |
| T12 | Conteo desactualizado se rechaza (wizard conflicto) | `test_count_screen.py` *(existe, extender)* | — |
| T13 | Ingredientes no vendibles aparecen en pantalla de conteo | `test_count_screen.py` | — |
| T14 | Conversiones ml↔L, g↔kg conservan cantidad | `test_recipe.py` | — |
| T15 | Política de stock insuficiente consistente (allow_warn mueve en negativo) | `test_consume_event.py` | — |
| T16 | Cajero no edita recetas ni ajustes | `test_security.py` | — |
| T17 | Flujo mesa→KDS→cobro→cierre intacto | tour JS (plantilla core) | I9, I13, I14 |
| T18 | Idempotencia tras reconexión offline | `test_consume_event.py` | I14 |
| T19 | Fallo de movimiento no bloquea KDS ni cobro | `test_kds_integration.py` | I13, I15 |
| T20 | Producto storable vendido sin receta: un solo movimiento nativo (`pos_stock`), sin doble descuento | `test_pos_stock_coexistence.py` | — |

Verificación previa a merge (AGENTS.md): `ruff`, `ty`, `oxlint` (si hay JS), `lsp diagnostics`, semgrep.

## 13. Despliegue y corte

Checklist de go-live (orden obligatorio):

1. Base de pruebas: instalar módulo, correr suite completa (§12).
2. **Verificación `pos_stock` en producción**: `SELECT is_storable, COUNT(*) FROM product_product ... GROUP BY 1` → ningún producto de venta storable; confirmar `point_of_sale_update_stock_quantities` (D2).
3. Crear ubicaciones (almacén, barra, cocina) y mapear estaciones en `pos.config` (D5).
4. Cargar recetas del piloto y publicar versiones.
5. **Existencias iniciales vía hoja de conteo** (`lr.inventory.count` → `lr_inventory_save`), no ajustes manuales: el primer conteo queda auditado.
6. Activar `lr_inventory_enabled` con `lr_shortage_policy = allow_warn`.
7. Tratamiento de líneas ya en preparación al activar: sin consumo retroactivo (`lr_consumed_qty` parte en 0 solo para transiciones nuevas).
8. Respaldo (`scripts/backup_odoo.sh`) inmediatamente antes del paso 6.
9. Primer cierre de sesión: revisar reportes de variación y eventos `pending`/`error` = 0.
10. Rollback: desactivar `lr_inventory_enabled` (el módulo deja de consumir sin desinstalar); desinstalación completa solo en base de pruebas.

## 14. Decisiones (cerradas — ratificadas por el dueño el 2026-12-10)

Todas se confirman con el default propuesto. Quedan cerradas para Fase 0; cualquier cambio posterior requiere nueva aprobación del dueño y actualización de este documento.

| # | Decisión | Valor confirmado | Se aplica en |
|---|---|---|---|
| D1 | Productos de venta siguen no storable; solo ingredientes rastreables | Sí | Fase 0 + constraint de receta (§15) + checklist paso 2 (§13) |
| D2 | `point_of_sale_update_stock_quantities` | `closing` (por higiene; irrelevante con D1) | Checklist paso 2 (§13) |
| D3 | Recall ("En preparación" → "Por preparar") | Revierte el consumo (evento `reversal` + movimientos compensatorios) | Fase 4, §6.3, T9 |
| D4 | Stock insuficiente | `allow_warn`: permite negativo con aviso; nunca bloquea KDS ni cobro | Fase 3, §6.2, T15 |
| D5 | Ubicaciones | Almacén, barra y cocina internas; mapa estación→ubicación en `pos.config` (`lr_bar_location_id`, `lr_kitchen_location_id`) | Fase 0, checklist paso 3 (§13) |
| D6 | Delta negativo / cancelación parcial después de preparar | Merma proporcional (`lr.waste`, `reason = prep` / `cancel_after_prep`); sin devolución automática a stock | Fase 4, §6.2–§6.3, T4, T8 |
| D7 | Grupo propio para recetas | Sí: `la_recaida_inventory.group_lr_recipe_manager` (implica `group_pos_manager`) | Fase 1, §9.1 |
| D8 | Piloto | Cerveza (litro/medio litro) + 3 alimentos con receta publicada | Fase 0, checklist pasos 4–6 (§13) |

## 15. Riesgos

| Riesgo | Prob. | Impacto | Mitigación |
|---|---|---|---|
| Alguien marca un producto de venta como storable y activa el doble descuento | Media | Alto | Test T20 en CI + verificación checklist paso 2 + constraint Python: producto con receta published debe ser no storable |
| El override de `lr_split_apply` se rompe en un refactor futuro de `pos_ops` | Baja | Alto | T10 cubre split total y parcial; los módulos viven en el mismo repo |
| Latencia del KDS en hora pico por movimientos | Baja | Medio | Todo en la misma transacción del estado; sin RPC extra; métrica de tiempo en logs |
| Recuento durante servicio dispara conflictos masivos | Media | Bajo | Política de conteos fuera de servicio (Fase 5) + wizard de conflicto ya probado |
| `pos_stock` cambia de comportamiento en un parche menor de Odoo 20 | Baja | Medio | Pin de versión del contenedor; re-verificación del fuente tras cada update |
| Eventos `pending` acumulados pasan desapercibidos | Media | Medio | Contador en la consola de encargado + alerta si `pending` > umbral al cierre de sesión |

## 16. Entregables por fase (del plan) con criterio de aceptación

| Fase | Entregable | Aceptación |
|---|---|---|
| 0 | Decisiones D1–D8 ya ratificadas (§14); entregar reporte `pos_stock` en BD real | Reporte verificado + checklist §13 paso 2 ejecutado en pruebas |
| 1 | Módulo instalable + constraint única en BD | T5, T16 pasan; `ruff`/`ty` limpios |
| 2 | Recetas con unidades nativas y costo estimado | T14 pasa; receta publicada inmutable |
| 3 | Consumo idempotente con deltas | T1–T4, T15, T18 pasan |
| 4 | Integración KDS/POS/split | T6–T11, T17, T19 pasan |
| 5 | Conteos, mermas, mínimos, 86 al consumir | T12, T13 pasan; 86 reacciona a un consumo |
| 6 | Compras, lotes, transferencias, valoración | Recepción→consumo trazable de punta a punta |
| 7 | Reportes con umbral de variación | Variación teórico vs. físico del piloto < umbral definido |
