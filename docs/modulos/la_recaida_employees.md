# la_recaida_employees

Ficha derivada del código el 2026-12-16. No se usó la documentación anterior.

## 1. Identidad

- Nombre: La Recaida Empleados. Versión: `20.0.3.1.0` (`__manifest__.py:3`).
- `depends` propios: `la_recaida_branding`, `la_recaida_base`; externos: `hr`, `hr_attendance`, `pos_hr`, `point_of_sale` (`:8-15`).
- `post_init_hook` (`:41`). Concern: identidad y autoridad del personal POS: roles, capacidades, PIN, aprobaciones, asistencia, jornadas/cuadrante y respaldo.

## 2. Modelos

### 2.1 `hr.employee`: roles y capacidades
`models/hr_employee_roles.py:38-485`

- `ROLE_FIELDS` mapea rol → lista del `pos.config`: `supervised`, `restrictive`, `cashier`, `manager` (`:14-19`).
- `CAPABILITY_FIELDS`: 12 booleanos de capacidad (`:21-34`).
- Campos: `lr_emergency_contact_name/phone` (grupo RRHH) y las capacidades con `groups="hr.group_hr_user,point_of_sale.group_pos_user"` (`:41-101`). `lr_can_delete_line` queda obsoleto pero conservado (`:74-79`).
- `_lr_is_manager` / `_lr_check_manager` / `_lr_check_viewer`: autoridad de encargado desde `base`, con `group_employee_viewer` o `group_system` para lectura (`:103-122`).
- `_lr_today_bounds`, `_lr_attendance_data`, `_lr_sales_data`: horas de hoy por asistencia y ventas/propinas del día por empleado (`:125-192`).
- `_lr_role_for`: precedencia `manager` por grupo de usuario → `supervised` → `cashier` → `restrictive` → `manager` por lista → `none` (`:194-210`).
- `_lr_role_map(config, employees)` (`:212-223`).
- `_lr_image_payload`: base64 → data URI con MIME detectado por magic bytes (`:225-246`).
- `_lr_employee_options`: puestos y departamentos de la compañía o globales (`:248-261`).
- `_lr_clean_employee_vals`: valida nombre, campos de contacto, puesto/departamento de la compañía, PIN, gafete único e imagen ≤ 2 MB (`:263-325`).
- `_lr_apply_pos_role(config, employee, role)`: exige empleado activo; si el usuario es encargado POS solo admite `manager`; mueve al empleado entre las listas de rol con `Command.set` y aplica el preset (`:327-354`).
- `_lr_role_preset(role)`: matriz de capacidades por rol (`:356-427`).
- `_lr_apply_role_preset` (`:429-433`).
- `_lr_backfill_role_presets(dry_run)`: idempotente, recorre configs POS con `module_pos_hr` (`:435-467`).
- `_load_pos_data_fields`: añade 12 capacidades al POS (`:469-485`).

Presets (`hr_employee_roles.py:359-427`):

| Capacidad | supervised | restrictive | cashier | manager | none |
|---|---|---|---|---|---|
| `lr_can_take_orders` | ✅ | ✅ | ✅ | ✅ | — |
| `lr_can_pay` | — | ✅ | ✅ | ✅ | — |
| `lr_can_discount` | — | — | ✅ | ✅ | — |
| `lr_discount_limit_pct` | 0 | 0 | 5 | 0 | 0 |
| `lr_can_change_price` | — | — | — | ✅ | — |
| `lr_can_refund` | — | — | — | ✅ | — |
| `lr_can_cash_in_out` | — | — | ✅ | ✅ | — |
| `lr_can_close_session` | — | — | ✅ | ✅ | — |
| `lr_blind_cash_close` | — | — | — | ✅ | — |
| `lr_can_delete_line` (obsoleto) | — | — | — | ✅ | — |
| `lr_can_delete_unsent_line` | ✅ | ✅ | ✅ | ✅ | — |
| `lr_can_delete_sent_line` | — | — | — | ✅ | — |
| `lr_can_delete_order` | — | — | — | ✅ | — |

`none` apaga todas y deja el tope en 0 (`:423-427`).

### 2.2 `hr.employee`: actor y capacidad efectiva
`models/hr_employee_actor.py:6-126`

| Miembro | Contrato |
|---|---|
| `_lr_actor_employee(config)` | Empleado actor: el usuario autenticado manda. `current_cashier_id` solo se acepta si el usuario es encargado, o si el empleado no tiene usuario (o es el mismo) y está logueado en una sesión abierta del POS. Sin eso, `env.user.employee_id` (`:9-31`). |
| `_lr_actor_open_session(actor, config)` | Sesión abierta donde el actor está logueado (`:33-45`). |
| `_lr_effective_role(config, employee)` | Rol efectivo o `none` (`:47-51`). |
| `_lr_has_capability(capability, config)` | Activo + rol distinto de `none` + flag. Sin config busca un POS donde tenga rol (`:53-89`). |
| `_lr_remove_pos_roles(config, employee)` | Lo saca de las cuatro listas (`:91-98`). |
| `_lr_revoke_pos_access()` | Al archivar: lo saca de todos los POS y limpia capacidades (`:100-120`). |
| `write(vals)` | Si `active` pasa a `False`, revoca acceso POS (`:122-126`). |

### 2.3 `hr.employee`: aprobaciones por PIN
`models/hr_employee_approval.py:9-157`

- `_lr_pin_throttle_key` / `_lr_pin_throttle`: contador de fallos en `ir.config_parameter` (sin columnas nuevas). Ventana de 10 minutos; 5 fallos bloquean 5 minutos (`:12-65`).
- `_lr_approver_from_pin(pin, capability, config)`: recorre encargados activos con la capacidad efectiva y compara el PIN con `consteq` (`:67-90`).
- `_lr_approver_from_context(capability, config)`: solo con motivo ≥ 3 caracteres (`:92-106`).
- `_lr_log_approval(...)`: registra en `lr.pos.operation` si existe, si no en el chatter; nunca guarda el PIN (`:108-142`).
- `_lr_sensitive_check(capability, employee)`: guard fail-closed (`:144-157`).

### 2.4 `hr.employee`: jornada y horas extra
`models/hr_employee_overtime.py:8-156`

- Campos computados/relacionados: jornada ordinaria semanal y límites doble/triple de la compañía (`:13-27`).
- `_lr_weekly_threshold(day)`: regla de la compañía del año, luego global, luego la más antigua (`:29-64`).
- `_compute_lr_weekly_ordinary_hours`: mínimo entre calendario del empleado y jornada legal (`:66-79`).
- `lr_overtime_breakdown(week_start, hours_worked)`: resta tolerancia, reparte extra en doble, triple y excedente sobre el máximo legal, redondeado a 2 decimales (`:81-131`).
- `lr_week_summary(day)`: asistencia de la semana y desglose (`:133-156`).

### 2.5 `hr.employee`: PIN
`models/hr_employee_pin.py:11-57`

- Regex exacta de 4 dígitos (`:6`).
- Constraint `UNIQUE (pin)` en Odoo 20 (`:14-17`).
- `_lr_normalize_pin`, `_lr_check_pin_unique` (incluye archivados), `create` y `write` validan antes de guardar (`:19-57`).

### 2.6 `hr.employee`: directorio POS (RPC)
`models/hr_employee_pos.py:7-289`

| Método | Contrato |
|---|---|
| `lr_pos_employee_directory(config_id, archived=False)` | Requiere viewer; archivados solo encargado. Devuelve hasta 300 empleados de la compañía con rol, capacidades visibles (propias al empleado o preset al resto), asistencia, ventas/propinas, resumen semanal y PII solo para encargado o el propio empleado (`:10-138`). |
| `lr_pos_employee_save(config_id, employee_id, vals, archived=False)` | Solo encargado; valida rol; crea o actualiza y aplica rol + overrides de capacidad (`:140-169`). |
| `_lr_apply_capability_overrides` | Solo claves permitidas; tope de descuento ≥ 0 (`:171-203`). |
| `lr_pos_employee_attendance(config_id, employee_id, action, archived=False)` | Ficha entrada/salida; un no encargado solo puede fichar a alguien logueado en la sesión (`:205-248`). |
| `lr_pos_employee_archive(config_id, employee_id, archive=True, archived=False)` | Solo encargado; para archivar exige sin turno abierto ni sesión abierta; revoca roles y capacidades (`:250-289`). |

### 2.7 `hr.employee`: respaldo
`models/lr_employee_backup.py:12-205`

- `lr_employee_export(config_id)`: JSON `la_recaida_employees.v1` con empleados, rol, capacidades y turnos; **sin PIN** (`:15-70`).
- `lr_employee_import(config_id, raw)`: límite 8 MB, valida formato, crea/actualiza por nombre dentro de la compañía, aplica rol y capacidades, importa turnos con savepoint y omite cruces (`:72-205`).

### 2.8 `hr.employee.public` (espeja capacidades)
`models/hr_employee_public.py:4-53`
- Related con `compute_sudo=True` de 14 campos de capacidad para que `pos_user` pueda cargarlos sin acceso a `hr.employee` (`:17-53`).

### 2.9 `pos.config`: listas de rol exclusivas
`models/pos_config.py:12-39`
- Constraint sobre las cuatro listas: un empleado no puede estar en dos roles a la vez (`:15-32`).

### 2.10 `pos.order`: guardas de cobro, órdenes y cancelación
`models/pos_order.py:7-232`

| Miembro | Contrato |
|---|---|
| `LR_PAY_ROLES = ("cashier","manager","restrictive")` | Roles que pueden mover dinero; `supervised` no cobra (`:13`). |
| `_lr_sync_pay_role(config)` | Rol del actor, `manager` si `pos_hr` no aplica, `none` sin actor (`:16-33`). |
| `_lr_has_pay_write_commands(payments)` | Detecta comandos `(0,1,4,5,6)` sobre pagos (`:35-44`). |
| `_lr_check_pay_role(payments, config)` | Rechaza si el rol no está en `LR_PAY_ROLES`; solo el centinela interno salta (`:46-65`). |
| `_lr_check_order_actor(vals)` | Cambios de líneas exigen `lr_can_take_orders`; si la orden es de otro empleado manda el autor (`:67-104`). |
| `_lr_check_cancel_actor()` | Cancelar exige `lr_can_delete_order` o aprobación por PIN registrada (`:106-123`). |
| `_lr_check_pay_capability(vals, config)` | Fail-closed: cobrar exige `lr_can_pay` efectiva (`:125-143`). |
| `create`, `write` | Aplican rol/capability de cobro antes de crear y guardas en escritura; cancelar valida actor (`:145-188`). |
| `cancel_order_from_pos()` | Resuelve actor del contexto o de la sesión (único empleado logueado) y lo reinyecta (`:190-220`). |
| `unlink()` | Borrar orden exige `lr_can_delete_order` (`:222-232`). |

### 2.11 `pos.order.line`: guardas de línea
`models/pos_order_line.py:9-181`
- `_lr_check_line_vals(vals, lines)`: reembolso (cantidad negativa) exige `lr_can_refund` o aprobación; descuento manual cuenta contra el tope del actor y del aprobador; cambio de precio solo bloquea `price_type == "manual"`; el autor de la orden debe poder tomar órdenes (`:12-153`).
- `create` valida antes de crear y `write` antes de escribir; `unlink` exige `lr_can_delete_unsent_line` (`:155-181`).

### 2.12 Otros
- `res.company` (`models/res_company.py:4-21`): límites de extra doble (12 h), triple (4 h) y tolerancia (0).
- `res.users` (`models/res_users.py:4-29`): `_has_cash_move_permission` amplía el permiso core al cajero con capability y sesión abierta, o con aprobador por PIN.
- `_security.py:7-19`: centinela de servidor `_LR_SKIP_CAPACITY`, expuesto por `lr_skip_capacity_context()`; un booleano del contexto del cliente no sirve como frontera de confianza.

## 3. Vistas, menús y datos

- `views/hr_employee_views.xml:3-38`: pestaña "POS La Recaida" en el form de empleado (jornada, permisos y contacto de emergencia).
- `views/lr_employee_menus.xml:3-15`: mención "Empleados" bajo Punto de venta.
- `views/lr_overtime_views.xml:3-48`: lista/form de jornadas por año y menú.
- `views/lr_turno_asignado_views.xml:3-107`: lista, form con Publicar/Confirmar, calendario, búsqueda y menú Cuadrante.
- `data/lr_overtime_thresholds.xml:3-25`: jornada legal 2026-2030 (48, 46, 44, 42, 40 h), `noupdate`.

## 4. Frontend

`point_of_sale._assets_pos` (`__manifest__.py:25-37`):
- `employee_screen.js:49-533`: componente `LrEmployeeScreen` (directorio, filtros, asistencia, capacidades, alta/edición, archivado), registrado en `pos_pages` (`:528`).
- `employee_screen.xml:4-280`: plantilla `la_recaida_employees.LrEmployeeScreen`.
- `pos_approval.js:24-135`: `lrAskApproval`, parches a `PosStore` (descuento, contexto/sincronización), `OrderSummary` (precio), `TicketScreen` (reembolso) y `CashMovePopup` (confirmación).
- `pos_actor_patches.js:24-42`: parámetros extra de movimiento de caja y borrado de órdenes.
- `pos_pay_permission.js:14-46`: `lrCanPay`, `lrApplyPayPermission` y parches a `setCashier`/`resetCashier`.
- Tours en `static/tests/tours/qa_tours.js`.

## 5. Seguridad

Grupos `group_employee_viewer` / `group_employee_manager` y ACL en `seguridad.md`. La autoridad fina combina rol POS + capacidad efectiva + PIN de encargado con throttling. Los guards son fail-closed y usan centinelas de servidor, no booleanos de contexto.

## 6. Migraciones y hook

- `upgrades/20.0.3.0.0/post-migration.py:17-46`: conserva XMLIDs legacy de caja y crea los del namespace `la_recaida_cash`.
- `upgrades/20.0.3.1.0/pre-migration.py:8-32`: limpia PIN duplicados antes de crear el `UNIQUE (pin)`.
- `hooks.py:6-30`: en la instalación aplica presets a empleados con rol; un `-u` no ejecuta el hook (comentario `:9-12`), se corre `scripts/backfill_employee_caps.py`.

## 7. Tests

- `test_hr_employee.py` (22 tests): horas de turno nocturno y cruces, alcance por compañía, roles exclusivos y precedencia, asistencia idempotente, propinas, presets, solapamiento de listas, autoridad de encargado, backfill, presets R12 y tope de descuento.
- `test_pos_guards.py` (27 tests): descuento sobre tope, reembolso, precio manual/automático, contexto del cliente no salta guardas, rol y capability de cobro, archivado revoca, cancelación B6, permisos de caja B2.
- `test_employee_pin.py` (6 tests): PIN de 4 dígitos, formato, duplicados (incluido archivado), liberación al limpiar, guardas del RPC.
- `test_employee_backup.py` (4 tests): export sin PIN e import idempotente, no encargado bloqueado, turno solapado omitido, formato/tamaño inválido.
- `test_overtime.py` (10 tests): 48 h en 2026, inicio de extra en 2027, reparto doble/triple, excedente, calendario menor, tolerancia, año sin código nuevo, regla de compañía.
- `test_turno_asignado.py` (10 tests): fecha y horas, salida anterior, solape, turnos contiguos, otro empleado, compañía, publicar/confirmar, pendiente y confirmación desde POS.
- `test_qa_tours.py` (4 tours): login, movimiento de caja, borrar línea R12 y aprobación de descuento.

## 8. Observaciones

1. `hr.employee.public` espeja `lr_can_delete_line` (obsoleto) (`hr_employee_public.py:33-35`), pero `_load_pos_data_fields` no lo carga (`hr_employee_roles.py:469-485`).
2. El PIN es único incluso entre empleados archivados (`hr_employee_pin.py:29-41`).
3. `current_cashier_id` del contexto no se acepta como identidad salvo para encargados o empleados sin usuario logueados en sesión abierta (`hr_employee_actor.py:11-31`).
4. Quitar el rol o archivar al empleado revoca todas las capacidades en servidor aunque el booleano siga activo (`hr_employee_actor.py:53-62`, `:100-120`).
5. El directorio usa `sudo` para leer empleados e imágenes y filtra PII (teléfono, correo, gafete) por rol o propiedad (`hr_employee_pos.py:19-104`).
6. El respaldo exporta capacidades y rol, pero no PIN; el import reasigna por nombre de empleado (`lr_employee_backup.py:16-18`, `:90-99`).
7. El hook de instalación puede no correr en actualizaciones; el propio código lo advierte (`hooks.py:9-12`).

## 9. Asistencia abierta obligatoria y página de inicio de turno

- **Autorización central** (`models/pos_authorization.py`): con `module_pos_hr`, operar exige empleado activo de la compañía del POS, actor resoluble, logueado en la sesión abierta del POS, rol distinto de `none`, capacidad efectiva y asistencia abierta (`hr.attendance.check_out = False`). `_lr_has_open_attendance()` falla si hay más de una abierta; `_lr_check_pos_authorization(config, capability, require_shift)` devuelve `AccessError` con mensaje claro; `lr_pos_status(config_id)` (RPC público; `_lr_pos_status` conserva la lógica interna) alimenta la pantalla de turno; `lr_has_open_attendance` es computado no almacenado y se agrega a `_load_pos_data_fields`.
- **Actor** (`models/hr_employee_actor.py`): con `module_pos_hr`, un encargado con `current_cashier_id` de otro empleado solo lo representa si está logueado y tiene asistencia abierta; una terminal sin empleado resuelve únicamente si hay un solo logueado activo en la sesión abierta del POS. `logged_employee_ids` es histórico de `pos_hr`: no se escribe ni se usa para revocar; la revocación es cerrar asistencia.
- **Órdenes/líneas/pagos**: `models/pos_order.py` valida alta con líneas/pagos (fail-closed sin actor), cambios de líneas y cobro (rol + capacidad + autorización); `models/pos_order_line.py` valida asistencia del actor y del autor antes de crear/modificar. El centinela interno `lr_skip_capacity_check` se conserva para split/cierres/crons.
- **Fichaje** (`models/hr_employee_pos.py`): `check_in` rechaza duplicados y empleados archivados/de otra compañía; acepta turno publicado y confirmado; sin turno confirmado exige override de encargado (PIN + motivo) auditado como `shift_override`. `check_out` bloquea si hay órdenes abiertas, gaveta abierta o pendientes, salvo override auditado; cierra asistencia sin tocar `logged_employee_ids`. `lr_pos_employee_archive` sigue exigiendo sin asistencia ni sesión abierta.
- **UI**: `static/src/js/shift_start_screen.js` + XML + CSS (`LrShiftStartScreen`, ruta `/pos/ui/<config>/shift`); `static/src/js/pos_shift_gate.js` intercepta `defaultPage`, `selectCashier` y `navigate`; oculta rail/shell con `lr-shift-gate`; `pos_sidebar.js` agrega `Salir turno`; `employee_screen.js` confirma fichaje de otro empleado; `pos_pay_permission.js`/`pos_actor_patches.js` deshabilitan cobro/caja sin `can_operate`.
- **Caja** (`la_recaida_cash`): `try_cash_in_out` exige asistencia y login; `_lr_check_cash_pay_capability`/`_lr_check_open_drawer` y `cash_drawer` (`lr_open_drawer`, `lr_pause`, `lr_close`, `_lr_check_owner_or_manager`) exigen asistencia del actor/dueño; `close_session_from_ui` conserva `lr_drawer_block_clocked_in`.
- **Pruebas**: `tests/test_pos_authorization.py` (sin asistencia bloquea orden/línea/pago/caja, checkout revoca, override de turno y salida con pendientes, autor offline, terminal sin actor, centinela interno, estado de turno); `test_hr_employee.py` actualizado a una sola asistencia abierta (rechazo de duplicados); fixtures de `test_pos_guards`, `test_cash_drawer`, `test_cash_session_guards`, `test_blind_close`, `test_session_difference`, `test_approvals_r15` con asistencia abierta y logueo. `tests/test_shift_gate.mjs` (`node --test`) ejecuta el parche real de `PosStore` y la pantalla de turno con un shim mínimo: bloqueo tras PIN, desbloqueo tras fichaje, override con PIN y motivo, offline, cambio de cajero y coincidencia con el contrato de `lr_pos_status`.
