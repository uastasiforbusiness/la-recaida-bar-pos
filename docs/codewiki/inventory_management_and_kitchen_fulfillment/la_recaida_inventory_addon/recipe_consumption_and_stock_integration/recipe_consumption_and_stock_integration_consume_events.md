# Consume Events — `lr.consume.event` `y` `stock.move`

## Introducción

Este módulo documenta la **bitácora transaccional** que traduce una venta del POS en
movimientos reales de inventario. Su pieza central es el modelo `lr.consume.event`
(definido en `extra-addons/la_recaida_inventory/models/lr_consume_event.py`), junto con
la extensión mínima de `stock.move` que enlaza cada movimiento nativo con el evento que
lo originó.

El evento es **idempotente, auditable y tolerante a fallos**: se registra una sola vez
por línea de pedido y transición de estado, congela los ingredientes de la receta en un
*json snapshot*, y aplica los movimientos de stock dentro de un savepoint para que un
error de inventario nunca bloquee la cocina ni el cobro.

| Responsabilidad | Componente |
| --- | --- |
| Registrar/recuperar el evento idempotente | `LrConsumeEvent._lr_register` |
| Aplicar movimientos (`stock.move`) o mermas (`lr.waste`) | `_lr_apply`, `_lr_build_stock_moves` |
| Congelar la receta al momento de la venta | `_lr_snapshot_from_version`, `_lr_snapshot_absolute` |
| Actualizar el contador de la línea POS | `_lr_apply_side_effects` |
| Disparar el 86 en cascada | `_lr_refresh_86` |
| Reintento y archivado operativo | `action_retry`, `_lr_cron_retry`, `_lr_cron_archive` |
| Trazabilidad del movimiento nativo | `stock.move.lr_consume_event_id` |

> El disparador (qué transición del POS crea un evento) y las reglas de negocio de
> cantidades viven en la línea de pedido; ver
> [integración POS–inventario](../pos_inventory_integration.md).
> La definición de recetas y unidades está en
> [definición de receta](recipe_consumption_and_stock_integration_recipe_definition.md).
> Las mermas, conteos y el 86 están en
> [control y disponibilidad de inventario](../inventory_control_and_availability.md).

## Arquitectura y relaciones

```mermaid
flowchart TD
    subgraph POS["Flujo POS / KDS (disparadores)"]
        KDS["pos.order.line.kds_set_state"]
        QTY["pos.order.line.write(qty)"]
        CANCEL["pos.order.write(state=cancel)"]
        UNLINK["pos.order.line.unlink"]
        SPLIT["pos.config.lr_split_apply"]
    end

    subgraph LINE["Línea de pedido (pos_inventory_integration)"]
        CONSUME["_lr_consume_current_qty"]
        REVERSE["_lr_reverse_consumption"]
        WASTEC["_lr_waste_cancelled"]
        STATE["lr_consumed_qty / lr_last_consume_event_id"]
    end

    subgraph EVENTS["Eventos de consumo (esta página)"]
        REG["LrConsumeEvent._lr_register"]
        APPLY["LrConsumeEvent._lr_apply"]
        SNAP["recipe_snapshot (JSON congelado)"]
        MACHINE["máquina de estados pending/error/applied/reverted"]
    end

    subgraph EFFECTS["Efectos"]
        MOVES["stock.move + stock.move.line"]
        WASTES["lr.waste (source=consume)"]
        CFG86["pos.config._lr_recompute_86"]
        CONSOLE["consola POS: lr_event_retry"]
        CRON["ir.cron: retry cada 5 min / archive mensual"]
    end

    KDS --> CONSUME
    KDS --> REVERSE
    QTY --> CONSUME
    CANCEL --> WASTEC
    UNLINK --> WASTEC

    CONSUME --> REG
    REVERSE --> REG
    WASTEC --> REG
    REG --> SNAP
    REG --> APPLY
    APPLY --> MACHINE
    APPLY --> MOVES
    APPLY --> WASTES
    APPLY --> STATE
    APPLY --> CFG86
    MACHINE --> CONSOLE
    MACHINE --> CRON
    CRON --> APPLY
    CONSOLE --> APPLY
    SPLIT --> STATE
```

## Modelo de datos: `lr.consume.event`

`_order = "id desc"`, nombre generado por la secuencia global `lr.consume.event`
(`data/ir_sequence_data.xml`, prefijo `CONSUME/%(year)s/`, `company_id = False`).

### Campos

| Campo | Tipo | Rol |
| --- | --- | --- |
| `name` | Char, requerido | Referencia legible (`CONSUME/2025/00001`) |
| `kind` | Selection | Tipo de evento (`initial`, `delta`, `reversal`, `cancel_waste`) |
| `seq` | Integer | Secuencia **por línea y tipo**; junto a `line_uuid` forman la clave única lógica |
| `state` | Selection | `pending` → `applied` / `error` / `reverted` |
| `order_id` / `line_id` | Many2one | Enlaces débiles (`ondelete="set null"`) para no romper historia |
| `line_uuid` | Char, requerido | UUID de la línea POS; **sobrevive al split de cuenta** |
| `station` | Selection | `bar` / `kitchen`, copia de `kds_station` al crear el evento |
| `location_id` | Many2one | Origen (barra, cocina o ubicación virtual al revertir) |
| `location_dest_id` | Many2one | Destino de consumo (`stock_location_consumption`, `usage=production`) |
| `qty_signed` | Float | Delta de unidades vendidas cubierto por el evento, **con signo** |
| `consumed_after` | Float | Valor de `lr_consumed_qty` tras aplicar el evento |
| `recipe_id` / `recipe_version_id` | Many2one | Versión usada al momento de la venta |
| `recipe_snapshot` | Json | Ingredientes congelados (ver abajo) |
| `move_ids` | One2many | `stock.move` con `lr_consume_event_id = self.id` |
| `waste_ids` | One2many | `lr.waste` con `event_id = self.id` |
| `attempts` / `last_error` | Integer / Text | Reintentos acumulados y último error truncado a 2000 caracteres |
| `employee_id`, `user_id`, `session_id`, `company_id` | Many2one | Trazabilidad y multi-compañía |
| `active` | Boolean | Archivado por el cron mensual; nunca borra movimientos |

### Restricciones

- `_lr_line_kind_seq_uniq`: `UNIQUE (line_uuid, kind, seq)` — impide duplicar consumo
  entre tablets o reintentos concurrentes.
- `_lr_qty_signed_required`: `CHECK (qty_signed IS NOT NULL)` — el evento siempre se
  justifica con una cantidad.

### Extensión de `stock.move`

`stock_move.py` añade un único campo:

```python
lr_consume_event_id = fields.Many2one("lr.consume.event", string="Evento de consumo",
                                      ondelete="set null", index=True, copy=False)
```

Es el vínculo navegable evento ↔ movimiento nativo (pestaña *Movimientos* del formulario
`views/lr_consume_event_views.xml`). `ondelete="set null"` y `copy=False` garantizan que
la purga o duplicación no propague historia.

## Tipos de evento y su efecto

| `kind` | Cuándo | Movimientos | Merma | Efecto en la línea |
| --- | --- | --- | --- | --- |
| `initial` | Primera preparación (`qty > 0`, `lr_consumed_qty == 0`) | Sí: origen → consumo | No | `lr_consumed_qty += qty_signed` |
| `delta` positivo | La cantidad vendida sube después de preparar | Sí: origen → consumo | No (salvo `waste_pc` de receta) | `lr_consumed_qty += qty_signed` |
| `delta` negativo | La cantidad baja tras preparar (D6: no se repone) | **No** | Sí, `reason="prep"` | `lr_consumed_qty` baja (con suelo 0) |
| `reversal` | Recall: la línea vuelve a `new` desde `preparing`/`ready` | Sí, movimiento compensatorio consumo → origen | No | `lr_consumed_qty = 0` y eventos previos a `reverted` |
| `cancel_waste` | Cancelación o borrado **después** de preparar | **No** (el stock ya salió) | Sí, `reason="cancel_after_prep"` | `lr_consumed_qty` se conserva |

Reglas fijadas en el código:

- Los **modificadores** (`line.is_modifier`) se excluyen del snapshot: se decidirán por los
  atributos capturados en la línea, no por la receta base.
- Un **reembolso** (`order.is_refund`) o `qty <= 0` nunca genera consumo (I3).
- El consumo nace al pasar a `preparing` (R2); una edición de cantidad *antes* de preparar
  no descuenta nada.
- `cancel_waste` es idempotente: `PosOrderLine._lr_waste_cancelled_one` sale temprano si ya
  existe un evento `cancel_waste` para el mismo `line_uuid`.

## Ciclo de vida del evento

```mermaid
stateDiagram-v2
    [*] --> pending: _lr_register crea el evento
    pending --> applied: _lr_apply con exito
    pending --> error: excepcion capturada
    error --> applied: action_retry / _lr_cron_retry / lr_event_retry
    pending --> pending: otra peticion tiene el lock
    applied --> reverted: se aplica un evento kind=reversal
    applied --> applied: reintento ignorado (ya aplicado)
    reverted --> reverted: reintento ignorado
    applied --> arch: _lr_cron_archive (active=False)
    reverted --> arch: _lr_cron_archive (active=False)
```

`applied` y `reverted` son **estados terminales** para `_lr_apply`: el método hace
`continue` inmediato, de modo que reenviar la misma petición es seguro.

## Creación idempotente: `_lr_register`

```mermaid
sequenceDiagram
    participant POL as pos.order.line
    participant CE as lr.consume.event
    participant SEQ as ir.sequence
    participant DB as PostgreSQL

    POL->>CE: _lr_register(line, kind, qty_signed, version, location, location_dest)
    CE->>CE: snapshot = _lr_snapshot_from_version(version) si no se pasa
    CE->>CE: seq = _lr_next_seq(line_uuid, kind)
    CE->>DB: search(line_uuid, kind, seq) con active_test=False
    alt ya existe
        DB-->>CE: evento existente
        CE-->>POL: devuelve el mismo evento (no duplica)
    else no existe
        CE->>SEQ: next_by_code("lr.consume.event")
        CE->>DB: create(vals) dentro de savepoint
        alt IntegrityError por carrera
            DB-->>CE: violacion UNIQUE (line_uuid, kind, seq)
            CE->>DB: search(line_uuid, kind, seq)
            CE-->>POL: evento de la otra tablet
        else
            CE-->>POL: evento nuevo en estado pending
        end
    end
```

Detalles relevantes:

- `_lr_next_seq` cuenta los eventos **históricos** (incluidos los archivados y los
  `reverted`) con `with_context(active_test=False)`: tras un recall hay que volver a
  preparar y se necesita una secuencia nueva que no choque con la restricción única.
- El `IntegrityError` se captura con `self.env.cr.savepoint()` para no abortar la
  transacción completa del POS.
- `location_id` / `location_dest_id` se copian del contexto de la llamada: la línea decide
  el origen (mapa por estación `lr_bar_location_id` / `lr_kitchen_location_id`, con
  fallback al `default_location_src_id` del `picking_type`).
- `company_id` se toma de la configuración del POS, no del usuario.

## Formato del `recipe_snapshot`

El snapshot es una lista de diccionarios JSON y tiene **dos sabores**:

**Relativo a una unidad vendida** (`_lr_snapshot_from_version`, para `initial`/`delta+`):

```json
[
  {
    "ingredient_id": 42,
    "qty": 45.0,
    "uom_id": 3,
    "waste_pc": 5.0,
    "stock_uom_id": 1,
    "stock_qty": 47.25
  }
]
```

`stock_qty` ya incluye la merma de preparación y la conversión a la unidad de stock,
calculados por `LrRecipeLine._lr_stock_qty(1.0)`.

**Absoluto** (`_lr_snapshot_absolute`, para `reversal` y `cancel_waste`):

```json
[
  {
    "absolute": true,
    "ingredient_id": 42,
    "stock_uom_id": 1,
    "stock_qty": 94.5,
    "location_id": 8
  }
]
```

Con `absolute: true`, `_lr_snapshot_pairs` usa `stock_qty` tal cual (no lo multiplica por
`abs(qty_signed)`) y respeta `location_id` por entrada. Así una reversión compensa **lo
realmente consumido**, no lo que la receta actual diría.

`_lr_snapshot_pairs` además degrada con elegancia: si el ingrediente o la unidad ya no
existen, omite la entrada o cae al `uom_id` del producto; si `uom.is_zero(qty)`, descarta.

## Aplicación: `_lr_apply`

Protección de concurrencia y aislamiento de errores en tres capas:

1. **Salto de terminales**: `state in ("applied", "reverted")` → `continue`.
2. **Lock de fila**: `event.try_lock_for_update()`; si otra petición lo tiene, el evento se
   omite y el reintento posterior lo encontrará `applied`. Tras el lock se invalida el
   recordset y se re-verifica el estado (patrón *double-check*).
3. **Savepoint + captura total**: cualquier `Exception` deja el evento en `error` con
   `attempts += 1` y `last_error` truncado, registra un `warning` y **continúa** — el KDS y
   el cobro nunca se bloquean (I13).

### Construcción de movimientos

```mermaid
flowchart TD
    A["_lr_build_stock_moves()"] --> B{"pairs desde _lr_snapshot_pairs()"}
    B -->|vacio| Z["devuelve stock.move vacio"]
    B -->|hay pares| C{"kind == cancel_waste?"}
    C -->|si| W1["_lr_create_wastes(reason=cancel_after_prep)"]
    C -->|no| D{"kind == delta y qty_signed negativo?"}
    D -->|si| W2["_lr_create_wastes(reason=prep)"]
    D -->|no| E{"kind == reversal?"}
    E -->|si| M2["_lr_create_moves(source=location_id, dest por par)"]
    E -->|no| M1["_lr_create_moves(source=location_id, dest=location_dest_id)"]
```

- `_lr_create_moves` crea **un `stock.move` por ingrediente** en una sola transacción, con
  `state="confirmed"`, `picked=True`, una `move_line_ids` con `Command.create` y la
  cantidad ya en unidad de stock; luego llama `moves._action_done()`.
- Exige ubicación de origen y de destino; si faltan, lanza `UserError` que `_lr_apply`
  convierte en estado `error` (y por tanto reintentable).
- `_lr_create_wastes` crea `lr.waste` con `source="consume"` y `event_id`, sin movimiento
  propio: la merma derivada **solo documenta** algo que ya salió del stock.

### Efectos colaterales: `_lr_apply_side_effects`

```mermaid
sequenceDiagram
    participant EV as lr.consume.event
    participant LINE as pos.order.line
    participant SNAP as eventos previos
    participant CFG as pos.config

    EV->>EV: _lr_create_moves / _lr_create_wastes
    alt kind == reversal
        EV->>LINE: lr_consumed_qty = 0
        EV->>SNAP: _lr_mark_reverted() sobre kind in (initial, delta)
    else kind == cancel_waste
        Note over EV: no toca la linea: el stock ya salio
    else initial / delta
        EV->>LINE: lr_consumed_qty = max(actual + qty_signed, 0)
        EV->>LINE: lr_last_consume_event_id = self.id
        EV->>EV: consumed_after = nuevo valor
        EV->>CFG: _lr_refresh_86() si lr_auto_86
    end
```

`_lr_refresh_86` reúne los `product.tmpl_id` de los ingredientes del snapshot y llama
`config._lr_recompute_86(templates)`, que evalúa mínimos y marca 86. La lógica de cascada
y liberación de platillos está documentada en
[control y disponibilidad de inventario](../inventory_control_and_availability.md).

## Operación y resiliencia

| Vía | Entrada | Comportamiento |
| --- | --- | --- |
| UI de evento | `action_retry` (botón *Reintentar*) | `check_access("write")` (INV-6) y reintenta solo `pending`/`error` |
| Cron de reintento | `cron_lr_consume_retry` (`data/ir_cron_data.xml`, cada 5 min) | `_lr_cron_retry(limit=50)` en orden `id asc` |
| Cron de archivado | `cron_lr_consume_archive` (mensual) | `_lr_cron_archive(days=180)` archiva `applied`/`reverted` antiguos |
| Consola POS | `pos.config.lr_event_retry` | Valida compañía, manager y estado; retorna el nuevo `state` |
| Pantalla de inventario | `pos.config._lr_pending_events_data` | Lista hasta 50 eventos `pending`/`error` de la compañía con `attempts` y `last_error` |

Los reintentos son seguros por construcción: la clave única + la búsqueda previa en
`_lr_register` impiden aplicar dos veces el mismo consumo, y `_lr_apply` ignora los
eventos ya terminales.

## Seguridad y acceso

- **ACL** (`security/ir.access.csv`): `point_of_sale.group_pos_user` → lectura;
  `point_of_sale.group_pos_manager` → CRUD sobre `lr.consume.event`.
- Las vistas (`views/lr_consume_event_views.xml`) se abren con `create="false" edit="false"`:
  los eventos **no se editan a mano**, solo se reintentan.
- `action_retry` verifica escritura antes de reaplicar.
- Los campos técnicos de consumo en `pos.order.line` (`lr_consumed_qty`,
  `lr_consume_event_id`) se rechazan desde RPC salvo `sudo` o el centinela interno
  `_LR_SKIP_CONSUME` (INV-1/INV-2, ver [integración POS–inventario](../pos_inventory_integration.md)).
- `lr.consume.event` **no** está en `AUDIT_RULES` de `models/auditlog_rule.py`: la
  auditoría formal cubre `lr.recipe`, `lr.recipe.version`, `lr.waste` y
  `lr.inventory.count` (ver [auditoría de inventario](../inventory_audit_rule_configuration.md)).

## Relación con el split de cuenta

`line_uuid` es la clave que permite que el consumo sobreviva a la división de la cuenta.
Cuando `pos.config.lr_split_apply` reduce `qty` de la línea original y crea una copia con
UUID nuevo, `_lr_split_rebalance_consumption` reparte `lr_consumed_qty` entre ambas
**con `lr_skip_inventory_consume=_LR_SKIP_CONSUME`**, de modo que la reducción no se lea
como un delta negativo y genere una merma falsa (T10). Esa misma bandera evita que el
rebalanceo dispare nuevos eventos.

## Referencias

- [Integración POS–inventario](../pos_inventory_integration.md) — disparadores, guardas de
  campos técnicos y mapa de ubicaciones por estación.
- [Definición de receta](recipe_consumption_and_stock_integration_recipe_definition.md) —
  `lr.recipe.version`, `LrRecipeLine._lr_stock_qty` y validación de unidades.
- [Costeo de producto](recipe_consumption_and_stock_integration_product_costing.md) —
  costo estimado y margen derivados del snapshot de receta.
- [Control y disponibilidad de inventario](../inventory_control_and_availability.md) —
  `lr.waste`, conteos y causas de 86 (`lr.inventory.86`).
- [Auditoría de inventario](../inventory_audit_rule_configuration.md) — reglas `auditlog`
  y su enlace idempotente.
- [Addon `la_recaida_kds`](../../la_recaida_kds_addon.md) — `kds_state` / `kds_station`,
  origen de las transiciones que crean los eventos.
- [Auditoría POS y operaciones](../../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon/la_recaida_pos_ops_operation_audit.md)
  — `lr.pos.operation` (`inventory_split_rebalance`, `inventory_reversal`,
  `inventory_count`).
