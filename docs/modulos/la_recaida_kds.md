# la_recaida_kds

Ficha derivada del código el 2026-12-16. No se usó la documentación anterior (`docs/_legacy/`).

## 1. Identidad

- Nombre: La Recaída KDS. Versión: `20.0.2.0.0` (`__manifest__.py:3`).
- `depends`: `point_of_sale`, `pos_restaurant`, `la_recaida_base` (`:8`). Sin hook ni assets propios.
- Concern: comandas de preparación, estaciones Barra/Cocina, impresoras ESC/POS, cola persistente y tablero KDS.

## 2. Modelos

### `pos.category` (hereda)
`models/pos_category.py:4-12`
- `kds_station`: Selection `bar` / `kitchen` / `none` ("Sin comanda"), default `bar`. Destino de comanda de la categoría.

### `pos.config` (hereda)
`models/pos_config.py:4-10`
- `_lr_kds_allowed()`: hook que devuelve `True`; `la_recaida_pos_standard` lo sobrescribe para apagar el KDS por configuración.

### `pos.order` (hereda)
`models/pos_order.py:6-22`
- `write(vals)`: al cancelar la orden (y sin contexto interno KDS), marca `lr_kds_event = "cancel"` en las líneas ya enviadas y no entregadas (`:9-22`).

### `pos.order.line` (hereda)
`models/pos_order_line.py:23-380`

Campos:
| Campo | Tipo | Detalle |
|---|---|---|
| `kds_station` | Selection `bar`/`kitchen`, computed stored, indexado | de categorías POS del producto; Cocina gana sobre Barra; sin estación → `False` (`:26-32`, `:71-80`) |
| `kds_state` | Selection `new`/`preparing`/`ready`/`done`, default `new` | `copy=False` (`:33-39`) |
| `kds_sent_at` | Datetime | enviado a estación (`:40`) |
| `lr_kds_event` | Selection `new`/`modified`/`partial_cancel`/`cancel` | variante de comanda (`:41-54`) |
| `lr_kds_confirmed_at` | Datetime | cancelación confirmada por estación (`:55-57`) |
| `kds_started_at`, `kds_ready_at`, `kds_done_at` | Datetime | marcas de tiempo (`:58-60`) |

Métodos y contratos:

| Miembro | Contrato |
|---|---|
| `_load_pos_data_fields(config)` | Añade `kds_sent_at` y `kds_station` al frontend (`:62-69`). |
| `_kds_prep_ready()` | Material de comanda: orden existente, estación, cantidad > 0, no reembolso y curso sin disparar permitido solo si ya fue disparado (`:82-93`). |
| `_kds_visible()` | `_kds_prep_ready`, orden no cancelada, estado distinto de `done` y ya enviada (`:95-105`). |
| `_kds_visible_lines()` | Filtrado del recordset (`:107-108`). |
| `_kds_board_lines(station)` | Búsqueda por estación, estados activos y sesión abierta, límite 300, luego visibles (`:110-121`). |
| `kds_set_state(state)` | `@api.private`. Fija marcas (`started_at` al preparar, `ready_at`, `done_at`, confirmación de cancelación) y al volver a `new` resetea marcas, evento y confirmación (`:123-158`). |
| `_kds_print(qty_by_line)` | Agrupa por orden + estación y encola ticket; captura toda excepción y solo registra el fallo (`:160-173`). |
| `create(vals_list)` | Rellena `name` con el producto si llega vacío; marca enviadas las líneas pendientes con `lr_kds_event` `modified` si la cuenta ya tenía comanda o `new` si no; imprime salvo contexto `lr_skip_kds_print` (`:175-215`). |
| `_kds_pickup_data(company, config)` | Payload de la TV de recogida: `preparing`/`ready` agrupados por mesa u orden, solo nombre y cantidad, ordenados por etiqueta (`:217-267`). |
| `_lr_check_kds_sent_write(vals)` | Bloquea cambios de `kds_sent_at` hechos por el cliente; solo `su`, uid 1 o contexto interno (`:269-289`). |
| `_lr_flag_partial_cancel(order_id, station)` | Marca `partial_cancel` en las líneas vivas del ticket (`:291-311`). |
| `_lr_check_kds_technical_write(vals)` | Bloquea escrituras directas a los campos técnicos (`:313-340`). |
| `write(vals)` | Aplica ambos guardas; si baja la cantidad de una línea enviada marca cancelación parcial; si sube, marca `modified` e imprime solo el delta (`:342-369`). |
| `unlink()` | Antes de borrar recuerda los tickets afectados y después los marca como cancelación parcial (`:371-380`). |

Contexto interno: centinela `_LR_KDS_INTERNAL` expuesto por `lr_kds_internal_context()` y reconocido por `lr_is_kds_internal()` (`:8-20`).

### `restaurant.order.course` (hereda)
`models/restaurant_order_course.py:12-60`
- `_lr_lock_courses()`: bloquea con `lock_for_update` (Odoo 20), 8 reintentos de 50 ms y `UserError` al agotarlos (`:15-38`).
- `write(vals)`: al disparar `fired`, bloquea y envía solo las líneas de cursos que pasan de no disparados a disparados; no reenvía ni reimprime en escrituras repetidas (`:40-60`).

### `kds.printer` (nuevo)
`models/kds_printer.py:13-279`
- Campos: `name`, `company_id`, `station`, `ip`, `port` (9100), `auto_print`, `lr_floor_ids`, `lr_table_ids`, `active` (`:76-97`).
- `_check_network_target()`: exige IP válida, privada, no loopback ni link-local, y puerto 1-65535 (`:99-118`).
- `_lr_accepts(order)`: sin alcance imprime todo; con salas/mesas solo su zona; las ventas sin mesa no se imprimen en impresoras con alcance (`:120-130`).
- `print_test()`: solo encargado; envía ticket de prueba (`:136-155`).
- `_ticket_bytes(order, station, lines, qty_by_line)`: arma ESC/POS de 80 mm (48 columnas, 24 en negrita), PC437, sanea caracteres de control para impedir inyección de comandos, incluye mesa/orden, nota general (con fallback a la raíz de split), modificadores y notas por línea (`:25-32`, `:160-232`). El delta solo incluye lo agregado (`:163-173`).
- `_queue_ticket(...)`: busca impresoras de la estación, activas, con auto_print y de la compañía; crea `kds.print.job` con `sudo` y programa el envío en `postcommit` (`:234-279`).
- `_send_payload(ip, port, payload)`: socket TCP con timeout de 3 s; devuelve `False` si falla (`:39-51`).
- `_dispatch_jobs(...)`: hilo daemon con cursor propio que envía los trabajos tras el commit (`:54-69`).

### `kds.print.job` (nuevo)
`models/kds_print_job.py:13-122`
- Campos: `printer_id` (cascade), `order_id` (set null), `station`, `company_id` related stored, `payload` binario adjunto, `state` `pending`/`sent`/`failed`, `attempts`, `next_attempt_at`, `last_attempt_at`, `sent_at`, `last_error` (`:20-47`).
- `_MAX_ATTEMPTS = 5` (`:18`).
- `_payload_bytes()`: normaliza `BinaryValue`, base64 o bytes (`:49-56`).
- `_send_once()`: intenta y persiste; al fallar reprograma con espera exponencial `min(2**attempts, 60)` minutos o pasa a `failed` al agotar intentos (`:58-101`).
- `_cron_retry(limit=50)`: envía pendientes vencidos (`:103-114`).
- `action_retry()`: reencola manualmente (`:116-124`).

### `pos.config` (hereda): administración de impresoras
`models/pos_config_printers.py:11-235`
- `lr_admin_printer_test(printer_id)` (`:17-28`), `lr_admin_printer_save(printer_id, vals)` (`:30-77`), `lr_admin_printer_delete(printer_id)` (`:79-90`).
- `lr_receipt_printer_test(config_id, printer_id)` (`:92-169`): prueba ePOS por SOAP a una impresora de recibos vinculada al POS, con validaciones de tipo, IP, timeout y respuesta XML.
- `lr_receipt_printer_save(config_id, printer_id, vals)` (`:171-220`): valida dirección, tamaño de papel y timeout.
- `lr_admin_set_station(category_id, station)` (`:222-235`).
- Todos exigen `_lr_pos_require_manager()` salvo las validaciones internas.

## 3. Vistas, menús y datos

- `views/kds_views.xml:3-16`: acciones URL `/kds?station=bar` y `/kds?station=kitchen`; menú raíz "Barra y Cocina" bajo Punto de venta, solo encargados.
- `views/kds_printer_views.xml:3-50`: lista y form de `kds.printer`, acción y menú "Impresoras".
- `views/kds_print_job_views.xml:3-33`: lista de solo lectura de la cola con botón Reintentar; acción y menú "Cola de impresión".
- `views/pos_category_views.xml:3-23`: hereda las vistas de `pos.category` para exponer `kds_station`.
- `data/ir_cron_data.xml:3-11`: cron cada minuto que llama `model._cron_retry()`.

## 4. Frontend

Sin assets propios. Las pantallas KDS, tickets y TV de recogida se sirven como HTML/JS inline desde `controllers/kds.py`; rutas y contratos en `rpc.md`.

## 5. Seguridad

`kds.printer`: usuario POS lee, encargado gestiona; `kds.print.job`: solo encargado lee (`security/ir.access.csv:2-4`). Regla multi-compañía en `la_recaida_kds_security.xml:3-8`. El envío de la cola corre con `sudo` desde el cron (`kds_print_job.py:65-67`). Los guardas de `pos.order.line` impiden que el cliente POS altere el estado técnico (`pos_order_line.py:269-340`).

## 6. Tests

- `tests/test_kds.py` (27 tests): carga de `kds_sent_at`, escapado de notas en ticket y cuenta, nombre del negocio y leyenda fiscal, bloqueo de limpieza de `kds_sent_at` por cliente, cola de impresión (enviado, usuario admin, pendiente al fallar, fallida tras 5 intentos, trabajo persistente), nota raíz en split, cancelación, IP privada, nota general, delta térmico, reimpresión de mesa con todas las cuentas, barra sin mesa, nombre de línea, pago no marca entregado ni envía, incremento de cantidad, marcas y recall, cursos disparados, no reenvío y split de curso.
- `tests/test_pickup.py` (4 tests): preparando→listo, entregadas desaparecen, pedido de mostrador con nombre, payload sin precios.
- `tests/test_routing_events.py` (9 tests): alcance por sala/mesa, impresora sin alcance, evento `new`/`modified`, cancelación parcial por reducción y borrado, cancelación de orden confirmada por cocina, tablero conserva el evento.

## 7. Observaciones

1. La impresión nunca bloquea el cobro: `_kds_print` captura toda excepción (`pos_order_line.py:172-173`) y el socket corre después del commit (`kds_printer.py:234-279`).
2. El tablero limita a 300 líneas por estación (`pos_order_line.py:120`).
3. `kds_set_state` es `@api.private` y los campos técnicos solo se escriben desde contexto interno o `sudo` (`:123-158`, `:322-340`).
4. La IP de impresora se restringe a red privada, pero no hay validación de que la impresora esté efectivamente en la red del bar (`kds_printer.py:99-118`).
5. Los `kds.print.job` guardan el payload binario como adjunto (`kds_print_job.py:30`).
6. La TV de recogida y la pantalla de cliente usan `access_token` de `pos.config`; ver `rpc.md`.
