# la_recaida_pos_ops

Ficha derivada del código el 2026-12-16. No se usó la documentación anterior (`docs/_legacy/`).

## 1. Identidad

- Nombre: La Recaída POS Ops. Versión: `20.0.2.0.0` (`__manifest__.py:3`).
- `depends` propios: `la_recaida_branding`, `la_recaida_base`, `la_recaida_kds`, `la_recaida_pos_config`, `la_recaida_employees`; externos: `point_of_sale`, `pos_restaurant` (`:8-16`).
- Concern: operación de mesas y cuentas: reservas, estados de mesa, división/combinación de cuentas, registro de operaciones y avisos del POS, y bitácora de servicio.

## 2. Modelos

### 2.1 `lr.pos.notice` (nuevo)
`models/notice.py:24-212`

- Campos: `level` (`error`/`warning`/`success`/`info`), `title`, `message`, `hint`, `technical`, `source`, `screen`, `config_id`, `session_id`, `order_id`, `order_reference`, `user_id`, `company_id`, `count`, `last_seen` (`:30-74`).
- `lr_log(notices)` (público): el contenido del navegador no se confía. Acepta hasta 50 avisos por lote, recorta cada campo a su límite (`:13-21`, `:136-194`), atribuye autor y compañía desde el entorno, nunca del payload (`:87-110`, `:172-181`), deduplica por 10 minutos incrementando `count`, limita a 60 por hora y crea con `sudo` (`:100-134`).
- `_cron_purge_notices()`: retención configurable en `ir.config_parameter` (90 días por defecto, mínimo 1), purga hasta 5000 (`:196-212`).

### 2.2 `lr.pos.operation` (nuevo)
`models/operation.py:5-118`

- Campos: `operation_type` (26 tipos, ampliables por otros módulos), `source_order_id`, `target_order_id`, `line_ids`, `qty`, `reservation_id`, `table_id`, `user_id`, `requester_id`, `approver_id`, `is_approval` (computado: aprobador distinto del solicitante), `reason`, `payload`, `company_id` (`:10-72`).
- `log(operation_type, **vals)` es `@api.private`: impone `user_id` y `company_id` del entorno actual (`:110-118`).
- `lr_log_preset_override(order_id, reason)`: solo encargado, motivo obligatorio, orden en borrador; registra el cambio de tipo tras el envío (`:82-108`).

### 2.3 `pos.order` (hereda): tipo, tiempos y linaje
`models/pos_order.py:6-269`

- Campos: `lr_order_type` (`dine_in`/`takeout`/`delivery`), `lr_opened_at`, `lr_abandoned`, `lr_abandon_reason`, `lr_closed_at`, `lr_service_minutes` (computado), `lr_split_root_id`, `lr_split_parent_id`, `lr_check_label`, `lr_is_split_child` (`:9-40`).
- `_get_open_order(order)`: el UUID manda; una hija nunca nace por sincronización del cliente; una cuenta nueva no se fusiona con una hija existente (`:42-67`).
- `write`: normaliza tipo vacío a `dine_in`; impide cancelar una raíz con hijas en borrador; registra transferencia de mesa; fija `lr_closed_at` la primera vez que sale de borrador; limpia "cuenta pedida" al cerrar; cancela reservas sentadas y reconcilia linaje de hijas (`:69-173`).
- `create`: arranca el reloj de mesa, sienta la reserva en curso (ventana de 1 h), reconcilia hijas que llegaron antes que su raíz y deja registro (`:186-269`).
- `unlink`: cancela reservas sentadas y limpia estados de mesa (`:175-184`).

### 2.4 `pos.order.line` (hereda): borrado de línea enviada
`models/pos_order_line.py:10-162`

- `_lr_check_sent_line_delete()`: borrar una línea ya enviada al KDS exige `lr_can_delete_sent_line` y motivo; deja registro en `lr.pos.operation` (`:13-74`).
- `lr_delete_sent_line(line_ids, reason, approver_pin)` (RPC): exige una sola cuenta, en borrador y sesión abierta, actor POS y capability de borrado; si la línea ya salió y el actor no puede, valida PIN de encargado con `_lr_approver_from_pin`; registra y borra con contexto interno (`:76-140`).
- `create`/`write` recalculan precios de la orden con `lr_skip_pos_write`; `unlink` pasa por el guard (`:142-162`).

### 2.5 `pos.order` (hereda): impresión de cuenta
`models/pos_order_receipt.py:6-72`

- `lr.pos.receipt.print` (AbstractModel) expone `lr_can_print_receipt()` sin cargar el modelo de usuarios (`:6-14`).
- `lr_receipt()`: cancelada no imprime; cobrada/terminada solo encargado y usa el recibo fiscal nativo; borrador imprime pre-cuenta HTML escapada con líneas, total y la leyenda "no es una factura" (`:33-72`).

### 2.6 `lr.table.reservation` (nuevo)
`models/reservation.py:31-138`

- Estados: `reserved`, `seated`, `cancelled`, `no_show` (`:8-13`).
- Campos: `table_id`, `partner_name`, `party_size`, `start_at`, `end_at`, `phone`, `note`, `state`, `order_id`, `created_by`, `company_id` (`:36-52`).
- Constraint de solape en mesa para reservas activas (`:74-88`).
- `create`: la mesa debe existir, no estar bloqueada ni tener cuenta abierta, y el horario debe estar libre (`:90-114`).
- `action_cancel` / `action_no_show`: solo encargado, registran operación (`:116-138`).
- `_lr_active_reservation`: una reserva "en curso" va de 1 hora antes del inicio hasta el fin (`:15-28`).

### 2.7 `restaurant.table` (hereda)
- Reservas calculadas: `lr_reservation_state`, `lr_reservation_label`, `lr_reservation_party_size` (`reservation.py:141-183`).
- Estado de sala: `lr_floor_state` (`check_requested`/`cleaning`/`blocked`/`abandoned`), `lr_floor_state_since`, `lr_floor_state_user_id`, `lr_floor_state_note`, `lr_attention_min` (default 45) (`table_state.py:24-38`).
- `_lr_clear_floor_state` registra la liberación; `_lr_clear_check_requested` limpia "cuenta pedida" cuando la mesa ya no tiene cuentas abiertas (`table_state.py:40-67`).

### 2.8 `pos.config`: reservas
`models/reservation.py:186-380`
- `_lr_reservation_config`: valida config y compañía (`:189-197`).
- `lr_reservations_data(config_id)`: mesas y reservas activas de las salas del POS; teléfono y nota solo para encargado (`:241-295`).
- `lr_reservation_create`: solo encargado; valida mesa del POS, bloqueo, duración 15-720 min, comensales > 0 y hueco libre; registra operación (`:297-354`).
- `lr_reservation_cancel` / `lr_reservation_no_show` (`:356-380`).

### 2.9 `pos.config`: división y combinación de cuentas
`models/split_check.py:16-452`

- `lr_split_enabled` (Boolean, default `False`) (`:19`).
- Helpers de validación estricta de enteros, ids, UUID y cantidad (`:21-49`, `:97-111`).
- `_lr_split_replay(operation_uuid)`: idempotencia por operación registrada (`:51-72`).
- `_lr_lock_order(order)`: `lock_for_update` con 8 reintentos de 50 ms (`:74-95`).
- `_lr_split_config`, `_lr_split_manager`, `_lr_split_require_manager`, `_lr_split_require_user`, `_lr_split_require_enabled`, `_lr_split_validate` (misma config, borrador, sin pagos, sesión abierta) (`:113-145`).
- `lr_checks_data(config_id)`: solo encargado; lista cuentas abiertas con totales, hijos y posibilidad de combinar (`:152-184`).
- `lr_checks_combine`: solo encargado; mueve líneas de una hija a su raíz y cancela la hija (`:186-226`).
- `lr_checks_undo`: solo encargado; rechaza si alguna hija tiene pagos; devuelve líneas a la raíz y cancela hijas (`:228-270`).
- `lr_split_snapshot(config_id, order_uuid)`: usuario POS; devuelve cuentas de la mesa y líneas de la raíz para la pantalla de split (`:272-333`).
- `lr_split_apply(...)`: usuario POS; idempotente, bloquea la cuenta, crea la hija, mueve o copia líneas parciales conservando el estado KDS (una comanda ya enviada no se duplica), recalcula y registra operación (`:335-439`).
- `lr_split_open_check(config_id, order_uuid)`: solo encargado (`:441-452`).

### 2.10 `pos.config`: estados de mesa y abandono
`models/table_state.py:80-299`

- `lr_can_manage_tables` computado y cargado al POS.
- `_lr_lock_table(table)`: `lock_for_update` con 8 reintentos y `UserError` al agotar (`:101-125`).
- `lr_table_mark_abandoned(config_id, table_id, reason)`: solo encargado; marca y cancela cada cuenta abierta, deja la mesa `abandoned` y registra todo; idempotente si ya no hay cuentas (`:127-186`).
- `lr_log_table_transfer(...)`: traza de transferencia/merge sin bloquear (`:188-232`).
- `lr_table_set_state(config_id, table_id, state, reason)`: valida mesa del POS, bloquea, exige encargado para `blocked`, impide `cleaning`/`blocked` con cuenta abierta, exige cuenta abierta para `check_requested`, prohíbe `abandoned` como simple estado y registra la operación (`:234-299`).

## 3. Vistas, menús y datos

- `views/notice_views.xml:3-54`: lista y form de avisos del POS.
- `views/report_views.xml:3-...`: lista/pivote de tiempos de mesa, acción "Tiempos de mesa" y búsqueda de cuentas abandonadas.
- `data/notice_data.xml:3-10`: cron diario de purga de avisos.
- Migraciones `20.0.1.5.0/backfill_opened_at.py` y `20.0.2.0.2/backfill_approvers.py`.

## 4. Frontend

`point_of_sale._assets_pos` (`__manifest__.py:24-40`):
- `split_screen.js:15-148`: componente `LrSplitScreen` registrado en `pos_pages` (`:148`); plantilla `split_screen.xml:3`.
- `split_lineage.js:10-32`: parches a `SplitBillScreen` y `ControlButtons`.
- `delete_sent_line.js:22-...`: parche a `OrderSummary` para pedir motivo/PIN al borrar una línea enviada.
- `floor_reservation.js:43-...`: parche a `FloorPlan`: estado, tiempos, demora, abandono, bloqueo y reserva.
- `table_transfer.js:38-72`: parche a `PosStore` para transferir y fusionar mesas.
- `guest_count.js:21-...`: parche a `setTableFromUi`.
- `notice_log.js:79-151`: cola local de avisos en `localStorage`, envío por lotes a `lr.pos.notice.lr_log`, registrada con `setNoticeRecorder` de branding.
- Tours `qa_flujos_tour.js`, `qa_tours.js` en `web.assets_tests`.

## 5. Seguridad

ACL de reservas, operaciones y avisos en `seguridad.md`. Reglas multi-compañía para los tres modelos (`la_recaida_pos_ops_security.xml:3-20`). `lr.pos.operation.log` es privado y atribuye al entorno; `lr.pos.notice.lr_log` es público pero con lista blanca y atribución al llamador. La autorización fina de mesa/cuenta combina `lr_is_pos_manager`, capabilities de `la_recaida_employees` y PIN de encargado.

## 6. Tests

- `test_split_check.py` (20): validaciones de entrada, montos al dividir, línea completa, deshacer con pago, flag habilitado, sync de raíz, idempotencia, linaje, flujo salón multi-cuenta, combinar solo en raíz, centavos, KDS preparado/listo/no enviado.
- `test_reservation.py` (17): crear/cancelar, solape, cajero no reserva, parseo de horas con `Z`/offset/zona, entradas inválidas, sentar reserva en ventana y no fuera de ella.
- `test_table_state.py` (12): cuenta pedida, bloqueo solo encargado, limpieza sin cuenta, pago limpia, persistencia con otras cuentas, estado inválido, reserva bloqueada, reintentos de lock, estado expuesto al POS.
- `test_abandoned.py` (6): abandono cancela y deja traza, visible en el plano, solo encargado, requiere cuentas, idempotente, no es estado simple.
- `test_delete_line_r12.py` (15): borrado de línea no enviada por cajero/supervisado, enviada solo encargado, motivo obligatorio, PIN, SHA-1 no válido, RPC, autoaprobación, llamador interno y contexto de cliente.
- `test_approvals_r15.py` (14): descuento sobre tope con PIN, dentro del tope sin PIN, motivo corto, PIN incorrecto, PIN simple, SHA-1 inválido, bloqueo por intentos, encargado sin PIN, precio, reembolso, caja, cajero mueve caja, cancelación.
- `test_notice_log.py` (6): atribución, deduplicación, lista blanca/truncado, lote malformado, lectura solo encargado, retención.
- `test_operation_log.py` (5): atribución, campos de aprobación, migración de aprobadores, override de preset.
- `test_order_type.py` (5), `test_pos_order_line.py` (1), `test_service_report.py` (4), `test_qa_tours.py` (4 tours).

## 7. Observaciones

1. El linaje de split es server-first: las hijas solo las crea `lr_split_apply`; la sincronización del cliente no puede fabricarlas (`pos_order.py:42-67`, `:233-268`).
2. `lr_split_apply` es idempotente por `operation_uuid` y bloquea la cuenta origen (`split_check.py:341-354`).
3. Las operaciones se atribuyen siempre al usuario y compañía del entorno, nunca a un payload RPC (`operation.py:110-118`).
4. Los avisos del POS se listan en blanco, se truncan, deduplican y limitan por hora (`notice.py:100-134`).
5. `lr_checks_data` exige encargado (`split_check.py:155`), pero `lr_split_apply` solo exige usuario POS (`:338`).
6. `lr_split_enabled` viene apagado por defecto (`split_check.py:19`).
7. El abandono de mesa cancela las cuentas, no las borra, y la mesa queda marcada hasta liberarla (`table_state.py:127-186`).
8. Una reserva solo se considera en curso desde una hora antes de su inicio (`reservation.py:15-18`).
9. Los locks de mesa, curso, split y cuenta usan `lock_for_update` con reintentos cortos, no SQL directo (`table_state.py:101-125`, `split_check.py:74-95`).
