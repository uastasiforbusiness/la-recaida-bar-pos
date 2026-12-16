# UI y frontend

Componentes Owl, parches, plantillas, menús y assets **según el código** de
`extra-addons/la_recaida_*/static/` y `views/`. Dominio y reglas de negocio en `dominio.md` e
`invariantes.md`; contratos RPC en `rpc.md`.

Las rutas abreviadas llevan el concern como primer segmento: `pos_admin/static/...` =
`extra-addons/la_recaida_pos_admin/static/...`.

## 1. Superficies

| Superficie | Tecnología | Dónde |
|---|---|---|
| POS (caja) | Owl + parches del core | `point_of_sale._assets_pos` en 10 módulos |
| Backend Odoo | Owl (dashboard de auditoría) + CSS | `web.assets_backend` |
| Login web | CSS | `web.assets_frontend` |
| Pantalla de cliente | HTML renderizado en servidor | `point_of_sale.customer_display_assets` + controller |
| KDS Barra/Cocina | HTML renderizado en servidor | `kds/controllers/kds.py` |
| Pantalla de recogida | HTML renderizado en servidor | `kds/controllers/kds.py:508-553` |

El POS no sustituye la lógica de venta: extiende pantallas y servicios del core con `patch(...)`
(`pos_admin/static/src/js/pos_sidebar.js:1-7`).

## 2. Assets por bundle

| Bundle | Módulos que aportan |
|---|---|
| `point_of_sale._assets_pos` | `base`, `branding`, `catalog`, `employees`, `cash`, `inventory`, `pos_config`, `pos_ops`, `pos_admin`, `audit` |
| `web.assets_backend` | `base` (tokens), `branding` (backend.css), `audit` (dashboard) |
| `web.assets_frontend` | `branding` (fuentes y login) |
| `point_of_sale.customer_display_assets` | `branding` (tokens, componentes, branding) |
| `web.assets_tests` | `employees`, `pos_admin`, `pos_ops` (tours) |

Detalle por módulo en el `__manifest__.py` de cada uno; los rangos de línea están en
`arquitectura.md` §5.

## 3. Pantallas Owl del POS

Se registran en `registry.category("pos_pages")` y se navegan con `pos.navigate(<nombre>, params)`.

| Pantalla | Ruta | Registro |
|---|---|---|
| `LrToolsScreen` | `/pos/ui/<config>/module/{module}` | `branding/static/src/js/tools_screen.js:149-154` |
| `LrCatalogScreen` | `/pos/ui/<config>/catalog` | `catalog/static/src/js/catalog_screen.js:386-391` |
| `LrEmployeeScreen` | `/pos/ui/<config>/employees` | `employees/static/src/js/employee_screen.js:528-533` |
| `LrShiftStartScreen` | `/pos/ui/<config>/shift` | `employees/static/src/js/shift_start_screen.js` |
| `LrInventoryScreen` | `/pos/ui/<config>/inventory` | `inventory/static/src/js/inventory_screen.js:696-701` |
| `LrAdminScreen` | `/pos/ui/<config>/admin/{tab}` | `pos_admin/static/src/js/admin_screen.js:1104-1109` |
| `LrSplitScreen` | `/pos/ui/<config>/split/{orderUuid}` | `pos_ops/static/src/js/split_screen.js:148-153` |

La navegación sale del rail y vuelve a `FloorScreen`:
`pos_sidebar.js:152-212,565,673,806,893`, `admin_screen.js:826-855`, `tools_screen.js:111`,
`catalog_screen.js:347`, `employee_screen.js:520`, `inventory_screen.js:688`.

**Inicio de turno obligatorio (`pos_shift_gate.js`)**: con `module_pos_hr`, si el empleado
logueado no tiene asistencia abierta (`lr_has_open_attendance === false`), `defaultPage`,
`selectCashier` y `navigate` redirigen a `LrShiftStartScreen`; el rail/shell se ocultan con
la clase `lr-shift-gate`. La pantalla llama a `hr.employee.lr_pos_status`, permite iniciar
sesión (o confirmar turno publicado) y, si falta turno confirmado, pide PIN + motivo de
encargado con `lrAskApproval`. Si el servidor rechaza, permanece en la página con el error.
`Salir turno` está en la barra lateral y en Personal; al cerrar asistencia se hace
`resetCashier` → `LoginScreen`. El cambio de cajero por PIN pasa por el mismo gate.

## 4. Componentes Owl propios

14 clases `extends Component`/`Base`:

| Componente | Archivo |
|---|---|
| `LrAuditDashboard` (backend) | `audit/static/src/js/audit_dashboard.js:8` |
| `LrToolsScreen` | `branding/static/src/js/tools_screen.js:70` |
| `LrCatalogScreen` | `catalog/static/src/js/catalog_screen.js:20` |
| `LrEmployeeScreen` | `employees/static/src/js/employee_screen.js:49` |
| `LrInventoryScreen` | `inventory/static/src/js/inventory_screen.js:15` |
| `LrAdminScreen` | `pos_admin/static/src/js/admin_screen.js:29` |
| `LrSidebar` | `pos_admin/static/src/js/pos_sidebar.js:58` |
| `LrTopbarTitle` | `pos_admin/static/src/js/pos_sidebar.js:216` |
| `LrOrderHeader` | `pos_admin/static/src/js/pos_sidebar.js:505` |
| `LrSalonMenu` | `pos_admin/static/src/js/pos_sidebar.js:921` |
| `LrSalonCart` | `pos_admin/static/src/js/pos_sidebar.js:1015` |
| `LrSalonAgenda` | `pos_admin/static/src/js/pos_sidebar.js:1184` |
| `LrSplitScreen` | `pos_ops/static/src/js/split_screen.js:15` |
| `LrPosMenu` (modelo, no componente) | `pos_config/static/src/js/menu_model.js:9-13` |

## 5. Parches al core

Todos usan `patch(<Clase>.prototype, { ... })`. Agrupados por concern:

### Shell, rail y navegación (`pos_admin`)
| Objetivo | Archivo |
|---|---|
| `Chrome` | `pos_shell.js:39` |
| `Navbar` | `pos_shell.js:43` |
| `ProductScreen` | `pos_shell.js:47` |
| `TicketScreen` | `pos_shell.js:51` |
| `FloorScreen` | `pos_shell.js:55` |
| `FloorScreen.prototype` | `pos_shell.js:63` |
| `FloorPlanStore.prototype` | `pos_shell.js:28` |
| `PosStore.prototype` (rail/menú) | `pos_sidebar.js:1323` |
| `TicketScreen.prototype` | `pos_sidebar.js:1378` |
| `PaymentScreen.prototype` | `pos_sidebar.js:1386,1413` |
| `CategorySelector` | `menu_filter.js:97` |
| `LrSalonMenu` | `menu_filter.js:115` |
| `PosStore.prototype` (vigencia de menús) | `menu_filter.js:53` |
| `PosOrder` / `LrSalonCart` (tipo de pedido) | `order_type.js:19,31` |
| `LrAdminScreen` / `LrSidebar` (panel auditoría) | `pos_audit_panel.js:21,142` |
| `PosStore.prototype` (autobloqueo 90 s) | `pos_autolock.js:12` |

### Caja, cobro y aprobaciones
| Objetivo | Archivo |
|---|---|
| `PosStore.prototype` (arqueo ciego) | `cash/static/src/js/pos_blind_close.js:15` |
| `ClosePosPopup` | `cash/static/src/js/pos_blind_close.js:30` |
| `CashMovePopup.prototype` (actor) | `employees/static/src/js/pos_actor_patches.js:24` |
| `PosStore.prototype` (actor) | `employees/static/src/js/pos_actor_patches.js:41` |
| `PosStore.prototype` (aprobación PIN) | `employees/static/src/js/pos_approval.js:58` |
| `OrderSummary` / `TicketScreen` / `CashMovePopup` | `employees/static/src/js/pos_approval.js:90,104,118` |
| `PosStore.prototype` (permiso de cobro) | `employees/static/src/js/pos_pay_permission.js:36` |
| `PaymentScreenStatus` / `FeedbackScreen` | `branding/static/src/js/payment_feedback.js:18,27` |
| `LoginScreen.prototype` (PIN) | `branding/static/src/js/login_pin.js:46` |

### Salón, split y líneas
| Objetivo | Archivo |
|---|---|
| `FloorPlan.prototype` / `PosStore.prototype` (reservas) | `pos_ops/static/src/js/floor_reservation.js:43,313` |
| `PosStore.prototype` (comensales) | `pos_ops/static/src/js/guest_count.js:21` |
| `SplitBillScreen.prototype` / `ControlButtons` (server-first) | `pos_ops/static/src/js/split_lineage.js:10,31` |
| `OrderSummary.prototype` (borrar línea enviada) | `pos_ops/static/src/js/delete_sent_line.js:22` |
| `PosStore.prototype` (transferencia auditada) | `pos_ops/static/src/js/table_transfer.js:38` |

### KDS, inventario y auditoría
| Objetivo | Archivo |
|---|---|
| `PosStore.prototype` / `PosAccessRightPlugin.prototype` (PIN fallido) | `audit/static/src/js/pos_pin_failure.js:24,34` |
| `PosStore.prototype` (cola de avisos) | `pos_ops/static/src/js/notice_log.js:147` |

## 6. Servicios

No se registra ningún servicio nuevo. Se consumen los del core (`orm`, `dialog`, `notification`,
`pos`) y se **parchea** el servicio `PosStore` en 12 archivos; ver §5. El modelo `lr.pos.menu` se
expone a `pos.models` registrándolo en `pos_available_models`
(`pos_config/static/src/js/menu_model.js:13`).

## 7. Plantillas Owl

### 7.1 Propias (`t-name`)
| Plantilla | Archivo |
|---|---|
| `la_recaida_audit.Dashboard` | `audit/static/src/xml/audit_dashboard.xml:3` |
| `la_recaida_branding.LrGlyph` | `branding/static/src/xml/components.xml:10` |
| `la_recaida_branding.NotificationWowl` | `branding/static/src/xml/notify.xml:8` |
| `la_recaida_branding.LrToolsScreen` | `branding/static/src/xml/tools_screen.xml:6` |
| `la_recaida_employees.BlindClosePopup` | `cash/static/src/xml/pos_blind_close.xml:4` |
| `la_recaida_catalog.LrCatalogScreen` | `catalog/static/src/xml/catalog_screen.xml:4` |
| `la_recaida_employees.LrEmployeeScreen` | `employees/static/src/xml/employee_screen.xml:4` |
| `la_recaida_employees.LrShiftStartScreen` | `employees/static/src/xml/shift_start_screen.xml` |
| `la_recaida_inventory.LrInventoryScreen` | `inventory/static/src/xml/inventory_screen.xml:4` |
| `la_recaida_pos_admin.LrAdminScreen` | `pos_admin/static/src/xml/admin_screen.xml:4` |
| `la_recaida_pos_admin.LrAdminScreenAudit` | `pos_admin/static/src/xml/pos_audit_panel.xml:4` |
| `la_recaida_pos_admin.LrSidebar` / `LrTopbarTitle` / `LrOrderHeader` / `LrSalonAgenda` / `LrSalonMenu` / `LrSalonCart` | `pos_admin/static/src/xml/pos_shell.xml:7,59,81,150,209,243` |
| `la_recaida_pos_ops.LrSplitScreen` | `pos_ops/static/src/xml/split_screen.xml:3` |

### 7.2 Extensiones (`t-inherit`)
| Plantilla extendida | Archivo |
|---|---|
| `web.NotificationWowl` | `branding/static/src/xml/notify.xml:8` |
| `point_of_sale.PaymentScreenStatus` / `FeedbackScreen` | `branding/static/src/xml/payment_feedback.xml:5,15` |
| `point_of_sale.ClosePosPopup` | `cash/static/src/xml/pos_blind_close.xml:5` |
| `point_of_sale.CategorySelector` | `pos_admin/static/src/xml/menu_filter.xml:3`; `pos_shell.xml:363` |
| `la_recaida_pos_admin.LrSalonMenu` | `pos_admin/static/src/xml/menu_filter.xml:13` |
| `la_recaida_pos_admin.LrAdminScreen` | `pos_admin/static/src/xml/pos_audit_panel.xml:5` |
| `point_of_sale.PaymentScreen` / `Chrome` / `Navbar` / `ProductScreen` / `TicketScreen` / `ProductCard` | `pos_admin/static/src/xml/pos_shell.xml:302,315,321,327,333,340,380` |
| `pos_restaurant.FloorScreen` / `floor_screen_element` | `pos_admin/static/src/xml/pos_shell.xml:348,387`; `table_status.xml:3` |
| `la_recaida_pos_admin.LrSalonCart` | `pos_admin/static/src/xml/table_status.xml:15` |

## 8. Menús

### 8.1 Backend
Cuatro raíces, cada una bajo un menú del core:

| Raíz | Padre | Módulo |
|---|---|---|
| Auditoría La Recaída | — (raíz propia) | `audit/views/menu.xml:3` |
| Inventario La Recaída | — (raíz propia) | `inventory/views/menu.xml:3` |
| Barra y Cocina | `point_of_sale.menu_point_root` | `kds/views/kds_views.xml:14` |
| Configuración La Recaída | `point_of_sale.menu_point_root` | `pos_config/views/menu.xml:11` |

Las raíces agrupan dashboards, eventos, excepciones, revisión diaria, reportes, paquetes de
evidencia, catálogos, recetas, consumo, mermas, conteos, impresoras y cola de impresión. Los
submenús de auditoría se listan completos en `audit/views/menu.xml:7-69`.

El dashboard de auditoría es una acción cliente con dos variantes (dueño y encargado)
(`audit/views/dashboard_views.xml:3,9`) servida por el componente registrado en
`audit/static/src/js/audit_dashboard.js:57`.

### 8.2 POS (rail)
El rail no es estático: `pos_sidebar.js` combina el rol del empleado con los registros de
`lr.pos.menu` (modelo expuesto por `pos_config`) y con los toggles de la configuración. Las
pantallas dedicadas (`catalog`, `employees`, `inventory`, `split`, `admin`) y `LrToolsScreen`
(para módulos sin pantalla propia) se abren según el rol: cajero/encargado ven más que el
comandero (`pos_sidebar.js:152-212`).

Si `lr_menu_filter` está activo, la carta muestra solo las categorías de los menús vigentes por
fecha, día y hora; sin menú vigente se mantiene la carta completa
(`pos_admin/static/src/js/menu_filter.js:1-10`).

## 9. Superficies renderizadas en servidor

- **KDS Barra/Cocina**: HTML con CSS y JS embebidos en `kds/controllers/kds.py:63-420`; los datos
  se refrescan por `/kds/data` (`:434`). El ticket y la cuenta se arman en
  `_kds_ticket_html`/`_kds_cuenta_html` (`:606,680`).
- **Pantalla de recogida**: `pickup_page`/`pickup_data` (`kds/controllers/kds.py:522,544`).
- **Pantalla de cliente**: el controller de `pos_admin` arma la página y recibe datos por
  `/lr/customer-display/data`; el test cubre el render en
  `pos_admin/tests/test_customer_display.py:222`.

No usan plantillas QWeb del cliente: `_render_template` sustituye marcadores en cadenas
(`kds/controllers/kds.py:13-14`).

## 10. Estilos

| Archivo | Bundle | Uso |
|---|---|---|
| `base/static/src/css/tokens.css` | POS + backend | Tokens compartidos |
| `branding/static/src/css/tokens.css` | POS + cliente | Identidad del bar |
| `branding/static/src/css/components.css` | POS + cliente | Componentes |
| `branding/static/src/css/notify.css` | POS | Avisos |
| `branding/static/src/css/branding.css` | POS + cliente | Tema |
| `branding/static/src/css/fonts.css`, `login.css` | frontend | Fuentes y login |
| `branding/static/src/css/backend.css` | backend | Branding del backend |
| `audit/static/src/css/audit_dashboard.css` | backend | Dashboard |
| `pos_admin/static/src/css/{admin_screen,pos_audit_panel,pos_shell}.css` | POS | Shell y consola |
| `catalog/…/catalog_screen.css`, `employees/…/employee_screen.css`, `inventory/…/inventory_screen.css` | POS | Pantallas de módulo |
| `pos_ops/…/{split_screen,table_status}.css` | POS | Split y estado de mesa |

## 11. Observaciones

1. La UI es mayormente **parches**: 40 sitios de `patch(...)` sobre 25 clases del core. Una actualización de Odoo que cambie esos objetivos rompe el frontend aunque el backend compile.
2. No hay servicios nuevos: la lógica vive en `PosStore` parcheado y en métodos del backend; el navegador nunca escribe stock ni caja directo (ver `invariantes.md`).
3. Las plantillas QWeb del POS se extienden con `t-inherit`; no se reemplazan pantallas completas salvo las propias (`pos_pages`).
4. Los tours cubren parte de este frontend (`web.assets_tests` en `employees`, `pos_admin`, `pos_ops`); el resto es QA visual.
