# Dominio — La Recaída Bar

Entidades, estados, relaciones y flujos **según el código** de `extra-addons/la_recaida_*` y del core
Odoo 20 en `reference/odoo-20.0/`. Las reglas duras que estos flujos deben cumplir están en
`invariantes.md`; las fichas por módulo están en `modulos/`.

Las rutas abreviadas llevan el concern como primer segmento: `cash/models/cash_drawer.py:152`
equivale a `extra-addons/la_recaida_cash/models/cash_drawer.py`. Las rutas de `reference/` son del
core, solo lectura.

## 1. Entidades propias

27 modelos `_name = "lr.*"` más extensiones sobre modelos del core. Cada fila indica quién es dueño
del modelo y dónde viven sus reglas.

| Entidad | Modelo | Módulo dueño | Estado | Código |
|---|---|---|---|---|
| Gaveta de efectivo por empleado | `lr.pos.cash.drawer` | `cash` | `open` / `paused` / `closed` | `cash/models/cash_drawer.py:25-29` |
| Depósito bancario del día | campos sobre `pos.session` | `cash` | derivado: `lr_day_complete` | `cash/models/pos_session.py:19-43` |
| Cuenta dividida (linaje) | campos sobre `pos.order` | `pos_ops` | por `state` del core + `lr_split_root_id` | `pos_ops/models/split_check.py:336` |
| Operación privilegiada | `lr.pos.operation` | `pos_ops` | sin estado: bitácora append | `pos_ops/models/operation.py:10-19` |
| Aviso del POS | `lr.pos.notice` | `pos_ops` | nivel `error`/`warning`/`success`/`info` | `pos_ops/models/notice.py:30-36` |
| Reserva de mesa | `lr.table.reservation` | `pos_ops` | `reserved` / `seated` / `cancelled` / `no_show` | `pos_ops/models/reservation.py:8-13` |
| Estado de sala de la mesa | campos sobre `restaurant.table` | `pos_ops` | `check_requested` / `cleaning` / `blocked` / `abandoned` | `pos_ops/models/table_state.py:9-14` |
| Reimpresión de ticket | `lr.pos.receipt.print` | `pos_ops` | bitácora de impresión | `pos_ops/models/pos_order_receipt.py` |
| Receta de un platillo | `lr.recipe` | `inventory` | activa por producto/compañía | `inventory/models/lr_recipe.py:86` |
| Versión de receta | `lr.recipe.version` | `inventory` | `draft` / `published` / `archived` | `inventory/models/lr_recipe.py:135-141` |
| Ingrediente de receta | `lr.recipe.line` | `inventory` | hereda el de su versión | `inventory/models/lr_recipe.py:320-348` |
| Evento de consumo | `lr.consume.event` | `inventory` | `pending` / `applied` / `error` / `reverted` | `inventory/models/lr_consume_event.py:32-38` |
| Merma | `lr.waste` | `inventory` | sin estado: registro con motivo | `inventory/models/lr_waste.py:30-39` |
| Causa de 86 | `lr.inventory.86` | `inventory` | abierta mientras `released_at` es nulo | `inventory/models/lr_inventory_86.py:35-40` |
| Conteo físico | `lr.inventory.count` (+`.line`) | `inventory` | `draft` / `applied` | `inventory/models/lr_inventory_count.py:25-30` |
| Operación de inventario | `lr.pos.operation` (mismo modelo, otros tipos) | `inventory` | tipos `inventory_*` | `inventory/models/lr_pos_operation.py:7-11` |
| Comanda impresa | `kds.print.job` | `kds` | `pending` / `sent` / `failed` | `kds/models/kds_print_job.py:31-36` |
| Estado de línea en cocina | campos sobre `pos.order.line` | `kds` | `new` / `preparing` / `ready` / `done` | `kds/models/pos_order_line.py:33-39` |
| Turno asignado | `lr.turno.asignado` | `employees` | sin estado: vigencia por fechas | `employees/models/lr_turno_asignado.py:65-90` |
| Umbral de horas extra | `lr.overtime.threshold` | `employees` | vigencia por año/compañía | `employees/models/lr_overtime.py:33` |
| Menú/carta programada | `lr.pos.menu` | `pos_config` | por horario y rango de fechas | `pos_config/models/lr_pos_menu.py:122-140` |
| Exportación de configuración | `lr.config.export` | `pos_config` | transitorio (wizard) | `pos_config/models/lr_config_export.py` |
| Importación de configuración | `lr.config.import` | `pos_config` | transitorio (wizard) | `pos_config/models/lr_config_import.py` |
| Estándar del bar | `lr.pos.standard` | `pos_standard` | toggles por compañía | `pos_standard/models/lr_pos_standard.py` |
| Evento de auditoría | `lr.audit.event` | `audit` | append-only, sin estado editable | `audit/models/lr_audit_event.py:152-162` |
| Catálogo de tipos de evento | `lr.audit.kind` | `audit` | `requires_approver` por tipo | `audit/models/lr_audit_kind.py` |
| Catálogo de motivos | `lr.audit.reason` | `audit` | tipificado por código | `audit/models/lr_audit_reason.py` |
| Paquete de evidencia | `lr.audit.pack` | `audit` | `draft` / `generated` / `verified` / `failed` | `audit/models/lr_audit_pack.py:31-36` |
| Revisión diaria | `lr.audit.review` (+`.line`) | `audit` | `draft` / `done` | `audit/models/lr_audit_review.py:29-33` |
| Reporte calculado | `lr.audit.report` | `audit` | transitorio por periodo | `audit/models/lr_audit_report.py` |
| Tablero de auditoría | `lr.audit.dashboard` | `audit` | transitorio (vista manager/viewer) | `audit/models/lr_audit_dashboard.py` |

Modelos del core extendidos por el bar (se detallan en cada ficha): `pos.config`, `pos.session`,
`pos.order`, `pos.order.line`, `pos.payment`, `product.template`, `product.product`,
`product.template.attribute.line`, `restaurant.table`, `hr.employee`, `res.users`, `res.company`,
`stock.move`, `stock.location`, `uom.uom`, `pos.category`, `ir.http`, `ir.cron`, `auditlog.rule`.

## 2. Relaciones entre dominios

Extraídas de los `Many2one`/`One2many`/`Many2many` declarados en `models/`. Solo se dibujan las
aristas que cruzan concerns o que definen propiedad de datos.

```mermaid
erDiagram
    POS_SESSION ||--o{ POS_ORDER : "session_id"
    POS_SESSION ||--o| LR_CASH_DRAWER : "una abierta o por contar"
    POS_ORDER ||--o{ POS_ORDER_LINE : "lines"
    POS_ORDER ||--o{ LR_CONSUME_EVENT : "order_id"
    POS_ORDER ||--o{ LR_AUDIT_EVENT : "order_id"
    POS_ORDER_LINE ||--o{ LR_CONSUME_EVENT : "line_id"
    LR_RECIPE ||--o{ LR_RECIPE_VERSION : "versiones"
    LR_RECIPE_VERSION ||--o{ LR_RECIPE_LINE : "ingredientes"
    LR_RECIPE_VERSION ||--o{ LR_CONSUME_EVENT : "recipe_version_id"
    LR_CONSUME_EVENT ||--o{ LR_WASTE : "event_id"
    LR_CONSUME_EVENT ||--o{ STOCK_MOVE : "lr_consume_event_id"
    LR_INVENTORY_COUNT ||--o{ LR_INVENTORY_COUNT_LINE : "line_ids"
    RESTAURANT_TABLE ||--o{ LR_TABLE_RESERVATION : "table_id"
    LR_TABLE_RESERVATION ||--o{ LR_POS_OPERATION : "reservation_id"
    LR_AUDIT_KIND ||--o{ LR_AUDIT_EVENT : "kind_id"
    LR_AUDIT_REASON ||--o{ LR_AUDIT_EVENT : "reason_id"
    LR_AUDIT_REVIEW ||--o{ LR_AUDIT_REVIEW_LINE : "review_id"
    LR_AUDIT_EVENT ||--o{ LR_AUDIT_REVIEW_LINE : "event_id"
    HR_EMPLOYEE ||--o{ LR_CASH_DRAWER : "employee_id"
    HR_EMPLOYEE ||--o{ LR_AUDIT_EVENT : "employee_id, approver_id"
```

Notas de lectura:

- Los nombres del diagrama son etiquetas legibles; el modelo real es el de la tabla de §1.
- `lr.pos.operation` apunta a las **dos** órdenes de un split (`source_order_id`, `target_order_id`),
  a la mesa, al solicitante y al aprobador (`pos_ops/models/operation.py`).
- `pos.config.lr_standard_id` liga la configuración del POS con su estándar
  (`pos_standard/models/lr_pos_standard.py`).
- `pos.order.line.lr_last_consume_event_id` guarda el último evento aplicado, base del delta de
  consumo (`inventory/models/lr_consume_event.py`).

## 3. Máquinas de estado

### 3.1 Orden (`pos.order`, core)
`draft` → `paid` → `invoiced`/`done`; `cancel` como salida. El core no añade estados propios del
bar. El split crea órdenes **hijas** nuevas en `draft` ligadas por `lr_split_root_id`
(`pos_ops/models/split_check.py:336`); una hija pagada bloquea el *undo*
(`pos_ops/models/split_check.py:229`, test `test_split_check.py:153`).

### 3.2 Sesión (`pos.session`, core + `cash`)
El core impide más de una sesión no cerrada por configuración
(`reference/odoo-20.0/addons/point_of_sale/models/pos_session.py:375-383`). El bar añade el cierre
ciego y el depósito:

| Momento | Campo/estado | Código |
|---|---|---|
| Sesión abierta | `state = "opened"` | core |
| Cierre ciego | conteo físico sin mostrar el esperado | `cash/models/pos_session.py:111` |
| Sesión cerrada | `state = "closed"` | core |
| Depósito registrado | `lr_deposit_registered`, `lr_deposit_date` | `cash/models/pos_session.py:67-83` |
| Día completo | `lr_day_complete` = cerrada **y** depositada | `cash/models/pos_session.py:38-43` |

El depósito solo se registra **después** del cierre, no puede ser negativo y solo un encargado lo
escribe; modificarlo sobre una sesión cerrada está bloqueado salvo el contexto interno
(`cash/models/pos_session.py:45-78`).

### 3.3 Gaveta (`lr.pos.cash.drawer`)
`open` → `paused` (por contar) → `closed`. Solo una gaveta `open`/`paused` por sesión
(`cash/models/cash_drawer.py:60-61`). Una gaveta cerrada no se modifica ni se borra
(`cash/models/cash_drawer.py:82-90`). El esperado se calcula como fondo inicial + pagos en efectivo
de órdenes no facturadas + movimientos de efectivo de la sesión dentro de la ventana de la gaveta
(`cash/models/cash_drawer.py:144-175`). Al cerrar, la diferencia se redondea con la moneda y se
guarda; nunca se ajustan movimientos para cuadrar (`cash/models/cash_drawer.py:237-271`).

### 3.4 Línea en cocina (`pos.order.line.kds_state`)
`new` → `preparing` → `ready` → `done` (`kds/models/pos_order_line.py:33-39`). `kds_sent_at` marca
el envío a estación y es la base de la idempotencia: solo se envían líneas sin enviar o modificadas
después del último envío (`kds/models/pos_order_line.py:40`). `kds_done_at` registra la entrega,
no el cobro. La impresión es un trabajo aparte (`kds.print.job`) con reintentos
(`kds/models/kds_print_job.py:49-116`).

### 3.5 Consumo de inventario (`lr.consume.event`)
`pending` → `applied` | `error` → (`reverted`). Tipos de evento: `initial`, `delta`, `reversal`,
`cancel_waste` (`inventory/models/lr_consume_event.py:18-24`). La unicidad
`UNIQUE(line_uuid, kind, seq)` y el `CHECK(qty_signed IS NOT NULL)` están en la tabla
`lr_consume_event` (verificado en la BD `odoo_pos`). Un fallo deja el evento en `error`, suma
`attempts`, guarda `last_error` y **no** propaga la excepción al KDS ni al cobro
(`inventory/models/lr_consume_event.py:243-260`, `inventory/models/pos_order_line.py:119-127`).
Reintento por cron y por acción manual (`inventory/models/lr_consume_event.py:434-449`).

### 3.6 Receta (`lr.recipe.version`)
`draft` → `published` → `archived` (`inventory/models/lr_recipe.py:135-141`). Solo una versión
publicada por receta (`inventory/models/lr_recipe.py:161-162`) y solo una receta activa por
producto y compañía (`inventory/models/lr_recipe.py:85-86`). Publicar exige al menos un ingrediente
(`inventory/models/lr_recipe.py:227-234`); las líneas exigen cantidad positiva, ingrediente
almacenable y unidad de la misma categoría (`inventory/models/lr_recipe.py:320-348`).

### 3.7 Mesa y reserva (`pos_ops`)
Ocupación **derivada** de las órdenes abiertas: la mesa no guarda un flag de ocupada. El estado de
sala es manual y acotado (`pos_ops/models/table_state.py:9-14`):

| Estado | Exige | Código/test |
|---|---|---|
| `check_requested` | al menos una orden `draft`; se limpia al cobrar la última | `test_table_state.py:60,101,108` |
| `cleaning` | sin cuentas abiertas | `test_table_state.py:92` |
| `blocked` | encargado; rechaza reservas | `test_table_state.py:73,119` |
| `abandoned` | encargado, cuentas abiertas; cancela con traza | `test_abandoned.py:56-120` |

Reserva: `reserved` → `seated`, con salidas `cancelled` y `no_show`
(`pos_ops/models/reservation.py:8-13`). La ventana operativa empieza una hora antes del inicio
(`pos_ops/models/reservation.py:18`) y el solape por mesa se valida con constraint
(`pos_ops/models/reservation.py:74-75`).

### 3.8 Auditoría (`audit`)
El evento no tiene ciclo de vida: nace sellado y es inmutable. El paquete de evidencia sí:
`draft` → `generated` → `verified` | `failed` (`audit/models/lr_audit_pack.py:31-36`). La revisión
diaria pasa de `draft` a `done` cuando cada excepción queda atendida o justificada con nota
(`audit/models/lr_audit_review.py:29-33`, `test_audit_review.py:47-78`).

## 4. Flujo de dinero

```mermaid
flowchart LR
    A[Carta: precio final con IVA incluido] --> B[Cuenta: orden draft]
    B --> C[Cobro: pagos = total]
    C --> D{Propina después del pago}
    D -->|sí| E[Línea TIPS sin impuestos]
    D -->|no| F[Arqueo de gaveta]
    E --> F
    C -->|efectivo de más| G[Cambio: pago negativo]
    G --> F
    F --> H[Diferencia registrada, no corregida]
    H --> I[Cierre de sesión]
    I --> J[Depósito bancario]
    J --> K[lr_day_complete]
```

Reglas codificadas en ese recorrido:

1. **Precio de carta = precio final.** Constraint sobre `pos.config.iface_tax_included`: cualquier
   valor distinto de `"total"` levanta `ValidationError`
   (`pos_config/models/pos_config.py:144-152`, tests `test_pos_config_validations.py`).
2. **El cambio es un pago negativo**, `amount_return` queda positivo y la suma de pagos iguala el
   total (`pos_standard/tests/test_payment_change.py`).
3. **La propina es un producto `TIPS` sin impuestos de venta**, resuelto por código o por nombre,
   preferente de la compañía (`pos_standard/models/pos_config.py:32-77`); la config exige coherencia
   entre `iface_tipproduct` y `tip_product_id` (`pos_config/models/pos_config.py:154-155`). Los
   reportes separan venta, propina, IVA y base
   (`audit/tests/test_audit_gaps.py:259,302`).
4. **El cobro en efectivo exige gaveta abierta** cuando el toggle está activo, y solo su dueño (o un
   encargado con PIN) mueve efectivo en ella (`cash/models/pos_config.py:29`,
   `cash/models/cash_drawer.py:105-108`, tests `test_cash_drawer.py:183-294`).
5. **La diferencia de gaveta se registra** y exige nota si `lr_drawer_require_note` está activo
   (`cash/models/pos_config.py:14`, `cash/models/cash_drawer.py:237-271`,
   `test_cash_drawer.py:161`). En auditoría, faltante y sobrante generan evento sin tocar
   movimientos (`audit/tests/test_session_difference.py:77-116`).
6. **El día no está completo sin depósito** (`cash/models/pos_session.py:38-43`), y el checklist de
   cierre avisa pendientes sin bloquear (`pos_admin/tests/test_admin_services.py`).

## 5. Flujo operativo de servicio

1. **Mesa y reserva**: sentar una reserva abre o reutiliza la cuenta; una mesa bloqueada no acepta
   reservas (`pos_ops/models/reservation.py:96,314`).
2. **Comanda**: solo líneas nuevas o modificadas llegan a estación; la tarjeta vive hasta marcarla
   entregada aunque la cuenta ya esté pagada (`kds/models/pos_order_line.py:33-40`).
3. **División de cuenta**: servidor primero. `lr_split_apply` exige el flag
   `lr_split_enabled` (`pos_ops/models/split_check.py:19`), valida ids/uuids, bloquea la orden y es
   idempotente por `operation_uuid` (`pos_ops/models/split_check.py:336-342`). Combinar exige la
   raíz como destino (`pos_ops/models/split_check.py:187`); deshacer se rechaza si alguna hija ya
   está pagada (`pos_ops/models/split_check.py:229`).
4. **Cancelación y borrado de líneas**: una línea ya enviada a estación exige encargado o PIN de
   encargado y motivo (`pos_ops/tests/test_delete_line_r12.py:75-200`).
5. **Reembolso**: orden negativa ligada a la original, con PIN de encargado
   (`pos_ops/tests/test_approvals_r15.py:146`, `pos_ops/tests/test_qa_tours.py:142`).
6. **Descuentos y cambios de precio**: por encima del límite del rol exigen aprobación con PIN, con
   throttling de intentos (`pos_ops/tests/test_approvals_r15.py:54-133`,
   `employees/models/hr_employee_approval.py:17-93`).

## 6. Trazabilidad

Dos bitácoras con propósitos distintos:

- **`lr.pos.operation`** (`pos_ops`, ampliado por `inventory`): qué operación privilegiada se pidió,
  quién la pidió, quién la aprobó y sobre qué orden/mesa/reserva
  (`pos_ops/models/operation.py:10-19`).
- **`lr.audit.event`** (`audit`): evidencia inmutable con motivo tipificado y aprobador. Append-only
  por ORM (`audit/models/lr_audit_event.py:152-162`), cadena SHA-256 por compañía sellada bajo
  bloqueo de fila (`audit/models/lr_audit_event.py:187-224`), verificación que detecta huecos
  (`audit/models/lr_audit_event.py:227`), retención mínima de 5 años impuesta por constraint Python
  y `CHECK` SQL (`audit/models/pos_config_audit.py:41-55,309-312`). Un fallo al registrar el evento
  se aísla en un savepoint y no detiene el flujo de negocio
  (`audit/models/lr_audit_event.py:265`, `test_audit_gaps.py:213-241`).

## 7. Fronteras entre dominios

- El **cobro** no llama al KDS ni al inventario de forma bloqueante: ambos son best-effort y dejan
  rastro de error (`inventory/models/pos_order_line.py:119-127`).
- El **inventario** consume por delta sobre `lr_consumed_qty`, así un consumo ya hecho por el KDS no
  se descuenta dos veces al pagar (`inventory/models/lr_consume_event.py:167-222`).
- La **auditoría** observa a los demás dominios; ningún dominio de negocio depende de ella para
  operar (catálogo incompleto o fallo de escritura = flujo sigue,
  `audit/tests/test_audit_gaps.py:223-241`).
- La **consola** (`pos_admin`) consume RPC de los dominios; no define reglas de caja, inventario ni
  catálogo (regla de ubicación de `AGENTS.md`).
