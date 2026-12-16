# la_recaida_cash

Ficha derivada del código el 2026-12-16. No se usó la documentación anterior.

## 1. Identidad

- Nombre: La Recaida Caja. Versión: `20.0.3.0.0` (`__manifest__.py:3`).
- `depends` propios: `la_recaida_base`, `la_recaida_employees`; externos: `point_of_sale`, `pos_hr`, `hr`, `hr_attendance` (`:8-15`).
- Concern: gaveta de efectivo por empleado, arqueo ciego, depósitos de caja y guardas de cobro en efectivo.

## 2. Modelos

### `lr.pos.cash.drawer` (nuevo)
`models/cash_drawer.py:5-276`

Campos (`:10-58`): `session_id` (requerido, cascade), `config_id`/`company_id`/`currency_id` related stored, `employee_id` (requerido, restrict), `state` (`open`/`paused`/`closed`), `opening_amount`, `expected_amount`, `counted_amount`, `difference_amount`, `started_at`, `paused_at`, `closed_at`, `counted_by_id`, `note`. `_order = started_at desc, id desc`.

| Miembro | Contrato |
|---|---|
| `_lr_check_single_active_drawer` | Constraint: una sola gaveta `open`/`paused` por sesión (`:60-80`). |
| `write` / `unlink` | Prohibidos si la gaveta está cerrada (`:82-90`). |
| `_lr_active_for_session(session)` | Gaveta abierta o por contar de la sesión (`:92-103`). |
| `_lr_actor()` | Empleado actor resuelto por `hr.employee._lr_actor_employee(config)`. (`:105-106`) |
| `_lr_check_owner_or_manager(capability)` | Autoriza al dueño, al encargado con la capability, a la consola de encargado, o a un aprobador por contexto (registra la aprobación); si no, `AccessError` (`:108-142`). |
| `_lr_expected_at(end_at)` | Fondo inicial + pagos en efectivo no facturados de la ventana + movimientos de efectivo de la sesión, redondeado a la moneda (`:144-173`). |
| `lr_open_drawer(session_id, employee_id, opening_amount)` | Exige sesión abierta, empleado logueado y con `lr_can_close_session`, sin otra gaveta activa; fondo sugerido: último conteo cerrado o `lr_cash_float_amount` (`:175-219`). |
| `lr_pause()` | Solo desde `open`; fija `expected_amount` al momento; exige dueño o encargado (`:221-235`). |
| `lr_close(counted_amount, note)` | Exige no cerrada y conteo no negativo; calcula diferencia contra el esperado pausado o recalculado; exige nota si hay diferencia y la configuración lo pide; escribe cierre, contado, contado por y diferencia (`:237-276`). |

### `pos.config` (hereda)
`models/pos_config.py:5-117`

- Campos de configuración (`:8-34`): `lr_cash_float_amount`, `lr_drawer_require_note` (default `True`), `lr_drawer_deposit_required` (default `True`), `lr_drawer_block_clocked_in` (default `False`), `lr_require_open_drawer` (default `False`).
- `_lr_drawer_data(session)`: resumen de la gaveta activa o `False` (`:36-55`).
- RPC: `lr_open_drawer_for_employee(config_id, employee_id)` (`:57-73`), `lr_close_drawer(config_id, drawer_id, counted_amount)` (`:75-94`, fuerza contexto de consola de encargado) y `lr_register_deposit(config_id, session_id, amount, note)` (`:96-117`). Todos exigen encargado y configuración válida.

### `pos.order` (hereda)
`models/pos_order.py:7-121`

| Miembro | Contrato |
|---|---|
| `_lr_check_open_drawer(config, session, payments)` | Si `lr_require_open_drawer` está activo y hay pago en efectivo, exige gaveta `open` (`:10-28`). |
| `_lr_cash_implicated_method_ids(payments)` | Métodos de pago afectados por comandos `(0,1,4,5,6)` de `payment_ids` (`:30-59`). |
| `_lr_check_cash_pay_capability(vals)` | Con actor POS: exige gaveta abierta si la configuración lo pide y, si la gaveta es de otro empleado, dueño o encargado con `lr_can_pay`; sin actor y con `pos_hr`, `AccessError` (`:61-92`). |
| `create(vals_list)` | Aplica la guarda de gaveta **antes** de crear la orden (`:94-111`). |
| `write(vals)` | Aplica primero las guardas de gaveta y capability sobre `payment_ids` (`:113-121`). |

### `pos.session` (hereda)
`models/pos_session.py:16-138`

- Campos de depósito: `lr_deposit_amount`, `lr_deposit_registered`, `lr_deposit_date`, `lr_deposit_by_id`, `lr_deposit_note` y `lr_day_complete` computado stored (`:19-36`, `:38-43`).
- `write(vals)`: los campos de depósito exigen encargado y no se modifican tras el cierre salvo contexto interno (`:45-65`).
- `lr_register_deposit(amount, note)`: solo encargado, solo sesión cerrada, monto no negativo; escribe los campos con contexto interno (`:67-87`).
- `close_session_from_ui(...)`: si la configuración lo pide, bloquea el cierre con empleados logueados sin salida de asistencia (`:89-109`).
- `get_closing_control_data()`: si el cajero no tiene `lr_blind_cash_close`, elimina del payload el efectivo esperado, la apertura y los cobros, y marca `blind` (`:111-125`).
- `_lr_closing_actor()`: resuelve cajero por contexto `current_cashier_id` o actor del POS (`:127-138`).

### `pos.session` (guardas de efectivo)
`models/pos_session_cashier.py:5-39`
- `try_cash_in_out(...)`: el cajero logueado debe estar en la sesión y tener `lr_can_cash_in_out` o aprobación registrada; si hay gaveta abierta de otro empleado, exige dueño o encargado; luego delega en el core (`:8-39`).

## 3. Vistas, menús y datos

- `views/cash_drawer_views.xml`: lista (`:3-19`) y form (`:21-54`) de gavetas, acción (`:56-61`) y menú "Gavetas" bajo Punto de venta para `hr.group_hr_user` (`:63-68`).

## 4. Frontend

`point_of_sale._assets_pos` (`__manifest__.py:20-25`):
- `static/src/js/pos_blind_close.js:15-52`: parchea `PosStore.getClosePosInfo` para enviar el cajero actual y `ClosePosPopup` para no prellenar el conteo, ocultar la diferencia hasta que haya conteo y marcar el arqueo ciego.
- `static/src/xml/pos_blind_close.xml:3-38`: hereda `point_of_sale.ClosePosPopup` y oculta monto esperado, desglose de apertura/cobros y diferencia hasta teclear el conteo.

## 5. Seguridad

ACL de `lr.pos.cash.drawer` en `seguridad.md`. La autoridad fina combina grupos POS/HR con el sistema de capabilities de `la_recaida_employees` (`cash_drawer.py:108-142`).

## 6. Tests

- `tests/test_cash_drawer.py` (15 tests): roles predefinidos, apertura con fondo y bloqueo de segunda gaveta, cajero supervisado no abre, esperado con pagos y movimientos, cierre con diferencia y bloqueo posterior, otro empleado bloqueado, override con PIN de encargado, nota obligatoria, bloqueo por empleados sin salida, guardas de pago en efectivo (create/write/clear), sin actor denegado, escritura bloqueada no persiste.
- `tests/test_cash_session_guards.py` (3 tests): movimientos de efectivo con actor no logueado, capability revocada y cajero con capability.
- `tests/test_blind_close.py` (5 tests): cajero recibe payload ciego, encargado completo, usuario POS compartido sigue ciego, sin actor se conserva el payload del backend, rol predefinido con cierre ciego.
- `tests/test_cash_xmlid_migration.py` (1 test): ids nuevos y alias legacy apuntan a los mismos registros.

## 7. Observaciones

1. `lr_require_open_drawer` viene apagado por defecto "para no bloquear el cobro" (`pos_config.py:29-34`).
2. El arqueo ciego se oculta en el servidor (`pos_session.py:111-125`), no solo en la UI.
3. El esperado solo suma pagos en efectivo no facturados y movimientos de la sesión dentro de la ventana (`cash_drawer.py:153-172`).
4. Una gaveta cerrada es inmutable por ORM (`cash_drawer.py:82-90`).
5. El RPC `lr_close_drawer` cierra con contexto de consola de encargado (`pos_config.py:87`), saltando la comprobación de dueño de gaveta.
6. El depósito al banco exige sesión ya cerrada y encargado (`pos_session.py:67-87`).

## 8. Asistencia abierta (cambio 2026-12-16)

- `pos_session_cashier.py::try_cash_in_out` exige actor logueado en la sesión y con asistencia abierta; fail-closed si `module_pos_hr` y hay `current_cashier_id` sin actor resoluble; el override por PIN de encargado exige la asistencia del solicitante y registra `cash_override`.
- `pos_order.py` (`_lr_check_cash_pay_capability`, `_lr_check_open_drawer`) valida asistencia del actor antes de cobrar en efectivo.
- `cash_drawer.py` (`lr_open_drawer`, `lr_pause`, `lr_close`, `_lr_check_owner_or_manager`) exige asistencia abierta del actor/dueño; el override de encargado queda auditado.
- `pos_session.py::close_session_from_ui` conserva y prueba el bloqueo `lr_drawer_block_clocked_in`.
- Fixtures de `test_cash_drawer.py`, `test_cash_session_guards.py`, `test_blind_close.py` y `test_session_difference.py` abren asistencia para los empleados usados como actores.
