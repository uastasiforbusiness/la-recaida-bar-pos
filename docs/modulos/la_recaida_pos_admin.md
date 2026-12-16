# la_recaida_pos_admin

Ficha derivada del código el 2026-12-16. No se usó la documentación anterior (`docs/_legacy/`).

## 1. Identidad

- Nombre: La Recaída POS Admin. Versión: `20.0.6.0.0` (`__manifest__.py:3`).
- `depends` propios: `branding`, `base`, `kds`, `pos_config`, `employees`, `cash`, `pos_ops`, `catalog`, `audit`; externos: `point_of_sale`, `stock`, `pos_hr`, `auditlog` (`:8-22`).
- `post_init_hook` (`:51`). Concern: shell/rail de consola dentro del POS, coordinación de RPC de consola, pantalla de cliente y entrada de terminal.

## 2. Modelos

### 2.1 `pos.config`: consola
`models/pos_config_admin.py:35-299`

- Autoridad: `_lr_admin_is_manager` delega en `lr_is_pos_manager` de `base`; viewer = manager o `group_lr_config_viewer`; auditor = `la_recaida_audit.group_lr_audit_viewer` (`:41-54`).
- `lr_admin_access(config_id)`: devuelve `can_access`/`can_view`/`can_manage` resueltos en servidor (`:56-70`).
- `_lr_admin_config`: valida id, existencia y compañía (`:87-100`); `_lr_admin_today_bounds` usa la zona del usuario (`:102-107`); `_lr_admin_checklist` lee los parámetros de checklist (`:109-115`).
- `lr_admin_snapshot(config_id)`: vista completa de la consola: ventas, cobros y propinas del día (métricas de `lr.audit.report`), pagos por método, sesión abierta o última cerrada, salones/mesas, empleados, categorías, impresoras KDS y de recibos, productos disponibles, comandas KDS pendientes, parámetros de configuración, checklist, gaveta, checklist de cierre y datos de sistema (`:120-299`).
- El conteo de `auditlog.log` solo se expone a `base.group_system` (`:227-235`).

### 2.2 `pos.config`: checklist de cierre
`models/pos_config_drawer.py:7-111`
- `_lr_close_checklist(config, session)` devuelve pendientes con severidad: solo avisan, salvo cuentas en borrador que el core bloquea. Incluye gaveta por contar, empleados sin salida, propinas por liquidar, pagadas por cerrar y depósito al banco (`:34-110`).

### 2.3 `pos.config`: configuración completa
`models/pos_config_settings.py:14-407`

| Método | Contrato |
|---|---|
| `_lr_config_selection(field_name)` | Opciones traducidas de un campo, filtradas a IVA incluido `total` (`:20-46`). |
| `lr_config_data(config_id)` | Valores actuales, selecciones, opciones (métodos de pago, diarios, listas, productos de propina, salones, empleados), checklist y permisos; `can_edit_header_footer` solo administrador (`:48-153`). |
| `_lr_config_ids(value)` | Lista de ids únicos ordenados (`:155-167`). |
| `lr_config_save(config_id, vals)` | Solo encargado; valida selecciones, hora de cierre 0-24, booleanos, fondo de gaveta ≥ 0, textos con límite, logo base64 ≤ 2 MB, many2one existentes y many2many existentes. Delega las listas de rol en `hr.employee` (autoridad única) y escribe solo diferencias. Header/footer exigen administrador del sistema (`:169-375`). |
| `lr_config_export(config_id)` | Arma el JSON v1 vía `res.config.settings`. (`:377-383`) |
| `lr_config_import(config_id, payload)` | Solo encargado; 8 MB; formato v1; el archivo debe ser del mismo POS; delega en el wizard de importación (`:385-407`). |

### 2.4 `pos.config`: sistema y auditoría
`models/pos_config_system.py:4-114`
- `lr_system_data(config_id)`: última venta, última sesión, sesión abierta, versiones, base, respaldo, terminales abiertas y roles del POS (`:10-114`).
- Las filas de `auditlog.log` solo se leen y muestran si el usuario es `base.group_system` (`:31-60`, `:110`).

### 2.5 `auditlog.rule`: reglas de auditoría del POS
`models/auditlog_rule.py:20-84`
- `AUDIT_RULES`: 8 modelos auditados (`pos.config`, `pos.order`, `pos.session`, `hr.employee`, `kds.printer`, `lr.pos.operation`, `lr.table.reservation`, `lr.pos.cash.drawer`) (`:8-17`).
- `lr_ensure_pos_audit_rules()`: enlaza la regla existente o crea la que falte y registra el xmlid; nunca duplica (`:23-84`).
- `hooks.py:6-14`: al instalar enlaza las reglas; en actualización las enlaza la función XML `data/auditlog_rules.xml:10`.

### 2.6 `res.users` (hereda): cuentas protegidas
`models/res_users.py:11-39`
- `PROTECTED_LOGINS = ("admin", "pos_terminal")` (`:4`).
- `_lr_protected_password_users` / `_lr_check_password_change_allowed`: bloquea el cambio de contraseña salvo contexto `lr_allow_password_change` (`:14-21`).
- `write`, `_set_password`, `_set_new_password` y `_change_password` aplican el bloqueo (`:23-39`).

### 2.7 `ir.http` (hereda): terminal POS
`models/ir_http.py:13-45`
- `_lr_block_terminal_backend(path)`: `403` para `/web`, `/odoo` y `/odoo/*` cuando la sesión es de la cuenta de terminal (`:16-21`).
- `_authenticate_explicit(routing)`: si la ruta es de entrada POS y no hay sesión, inicia sesión con la cuenta de terminal; reintenta tras `SessionExpiredException` (`:23-45`).

### 2.8 Controllers
- Pantalla de cliente: `controllers/customer_display.py:104-225` (detalle en `rpc.md`).
- Kiosco de entrada: `controllers/pos_kiosk.py:44-60`. `GET /` y `GET /pos` (`auth="none"`) redirigen a `/pos/ui/2` tras iniciar sesión con la cuenta `pos_terminal`; un usuario interno ya logueado va a `/odoo`; sin cuenta de terminal responden `503`. `TERMINAL_LOGIN` y `POS_CONFIG_ID = 2` son constantes de código (`:6-7`).

## 3. Vistas, menús y datos

- `data/auditlog_rules.xml:3-11`: función idempotente de enlace de reglas.
- Sin vistas XML propias: la consola vive dentro del POS como assets Owl.

## 4. Frontend

`point_of_sale._assets_pos` (`__manifest__.py:30-46`):
- `admin_screen.js:29-...`: componente `LrAdminScreen`, que orquesta caja/gaveta, sistema, configuración, checklist, cuentas divididas, reservas, impresoras, auditoría e informes.
- `pos_sidebar.js:58-...`: `LrSidebar`, `LrTopbarTitle`, `LrOrderHeader`, `LrSalonAgenda`, `LrSalonMenu`, `LrSalonCart`; incluye el libro de líneas enviadas en almacenamiento del navegador (`:416-454`).
- `pos_audit_panel.js:21-...`: parches a `LrAdminScreen` y `LrSidebar` para la pestaña de auditoría, periodos y exportación CSV/PDF.
- `pos_shell.js:28-63`: parches a `FloorPlanStore`, `Chrome`, `Navbar`, `ProductScreen`, `TicketScreen` y `FloorScreen`.
- `menu_filter.js:53-138`: filtra carta por menús vigentes en `PosStore`, `CategorySelector` y `LrSalonMenu`.
- `order_type.js:19-40`: tipo de pedido en `PosOrder` y `LrSalonCart`.
- `pos_autolock.js:12-49`: parche a `PosStore.idleTimeout`; a los 90 s sin actividad vuelve a la pantalla de PIN si hay cajero logueado, no está en login ni en la pantalla de pago y la orden se puede guardar; conserva los pasos del core como respaldo.
- Plantillas: `admin_screen.xml:4`, `pos_shell.xml:7-353` (shell, topbar, cabecera de orden, agenda, menú, carrito y herencias de pantallas core), `pos_audit_panel.xml:4-7`, `menu_filter.xml:3-14`, `table_status.xml:3-16`.
- Tours en `web.assets_tests` (`__manifest__.py:27-29`).

RPC que consume el frontend (llamados desde `static/src/js/*.js`):
- Consola: `lr_admin_access`, `lr_admin_snapshot`, `lr_system_data`, `lr_config_data`, `lr_config_save`, `lr_config_export`, `lr_config_import`, `lr_audit_panel`, `lr_reports_data`, `lr_reports_csv`, `lr_reports_pdf`, `lr_session_z` (varios de ellos implementados en `la_recaida_audit`).
- Caja: `lr_open_drawer_for_employee`, `lr_close_drawer`, `lr_register_deposit`.
- Reservas: `lr_reservations_data`, `lr_reservation_create`, `lr_reservation_cancel`, `lr_reservation_no_show`.
- Cuentas: `lr_checks_data`, `lr_checks_combine`, `lr_checks_undo`.
- Impresoras: `lr_admin_printer_save`, `lr_admin_printer_delete`, `lr_admin_set_station`, `lr_admin_printer_test`, `lr_receipt_printer_test`, `lr_receipt_printer_save`.
- Empleados: `lr_employee_export`, `lr_employee_import`.

## 5. Seguridad

Sin grupos ni ACL propios (usa los de `pos_config`, `audit` y core). El controller público valida el `access_token` del POS con `consteq` antes de usar `sudo` (`customer_display.py:127-143`). La consola resuelve permisos en el servidor (`pos_config_admin.py:56-70`); los datos transversales de auditoría se limitan a administradores del sistema (`:227-235`, `pos_config_system.py:31-60`).

## 6. Tests

- `test_admin_services.py` (24): superficies de lectura, cajero denegado en métodos de encargado, lectura de inventario/carta, reglas de auditoría, auditoría de orden/sesión, checklist y gaveta, edición de carta, perfil público, credenciales ocultas al cajero, importación, opciones operativas, formato de ticket, header/footer por administrador, etiquetas en español, IVA incluido, exportación de informes, URL de pantalla de cliente y terminales, IP de impresora inválida, alcance de impresora de recibos y prueba ePOS.
- `test_customer_display.py` (14): token inválido/ausente, sin sesión, sin orden, `table_id` inválido, orden de barra, orden de mesa, filtro por mesa, página con token válido, escapado de contenido, token incorrecto, sin token configurado, config desconocido, `table_id` inválido sin excepción.
- `test_operational_options_tour.py` (1 tour).
- `test_pos_kiosk.py` (8): la cuenta de terminal solo tiene grupos de usuario POS; las únicas cuentas internas activas son `admin` y `pos_terminal`; contraseña bloqueada sin flag y permitida con él; `/pos/ui/2` autoinicia sesión; `/` redirige al POS; backend bloqueado para la terminal pero `/web/login` permitido; la sesión de `admin` no se reemplaza.

## 7. Observaciones

1. La consola agrega datos de muchos módulos en un solo snapshot, con `sudo` en empleados, caja y auditoría (`pos_config_admin.py:120-299`).
2. La auditoría técnica transversal solo se muestra a administradores del sistema (`pos_config_admin.py:227-235`, `pos_config_system.py:31-36`).
3. Las listas de rol no se escriben aquí: se delegan a `hr.employee` para no perder capacidades (`pos_config_settings.py:308-331`).
4. El encabezado y pie del ticket siguen limitados al administrador por el core; la consola lo refleja y rechaza antes de escribir (`pos_config_settings.py:150-152`, `:355-365`).
5. Las reglas de auditoría se enlazan por función para sobrevivir bases restauradas sin xmlid (`auditlog_rule.py:23-84`).
6. La pantalla de cliente es pública con token; no usa sesión de usuario (`customer_display.py:105-121`).
7. El kiosco fija en código el login `pos_terminal` y el POS `2` (`controllers/pos_kiosk.py:6-7`).
8. La contraseña de `admin` y `pos_terminal` solo puede cambiarse con el contexto `lr_allow_password_change` (`models/res_users.py:14-21`).
