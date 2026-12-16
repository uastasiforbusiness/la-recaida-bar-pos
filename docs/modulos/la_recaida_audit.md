# la_recaida_audit

Ficha derivada del código el 2026-12-16. No se usó la documentación anterior.

## 1. Identidad

- Nombre: La Recaida Auditoria. Versión: `20.0.4.0.0` (`__manifest__.py:3`).
- `depends` propios: los otros 7 dominios (`base`, `branding`, `pos_ops`, `employees`, `cash`, `kds`, `inventory`); externos: `point_of_sale`, `pos_hr`, `auditlog` (`:8-19`).
- Concern: bitácora inmutable con cadena de hash, catálogo de tipos y motivos, reportes de excepción, revisión diaria, paquetes de evidencia, tableros y conciliación de sesión.

## 2. Modelos

### 2.1 `lr.audit.kind` (nuevo)
`models/lr_audit_kind.py:4-39`
- `code`, `name` traducible, `severity` (`info`/`warn`/`critical`), `needs_money`, `requires_reason` (default `True`), `requires_approver`, `sequence`, `active`, `company_id`.
- `UNIQUE (code, company_id)` (`:36-39`).

### 2.2 `lr.audit.reason` (nuevo)
`models/lr_audit_reason.py:4-33`
- `code`, `name`, `kind_ids` (vacío = aplica a todos), `requires_approver` (default `True`), `requires_note`, `active`, `company_id`.
- `UNIQUE (code, company_id)` (`:30-33`).

### 2.3 `lr.audit.event` (nuevo): bitácora inmutable
`models/lr_audit_event.py:18-306`

- Campos: `name` por secuencia, `kind_id`, `severity` related stored, `occurred_at`, `user_id`, `employee_id`, `approver_id`, `session_id`, `config_id`, `order_id`, `line_id`, `payment_id`, `table_id`, `currency_id`, `amount`, `reason_id`, `reason_note`, `prev_value`, `new_value`, `origin`, `hash_prev`, `hash_self`, `is_compliant`/`missing_approver` computados, `retention_until`, `company_id` (`:23-102`).
- `UNIQUE (company_id, name)` (`:104-107`).
- Cumplimiento (`:109-127`): exige motivo (salvo tipo que no lo pida) y aprobador distinto del empleado cuando el tipo o el motivo lo exigen.
- **Inmutabilidad**: `write` y `unlink` siempre lanzan `AccessError` (`:152-162`); `create` calcula la retención mínima (`:132-150`).
- **Cadena de hash**: payload canónico sin campos volátiles (`:167-185`); `_lr_lock_company` bloquea la fila de la compañía con `lock_for_update` y reintentos (`:187-202`); `_lr_seal` encadena `prev_hash|payload` en SHA-256 y avanza `lr_audit_head_hash`/`lr_audit_seq` (`:204-224`); `_lr_verify(domain)` recalcula el dominio en orden de id y detecta el primer evento alterado o faltante (`:226-259`).
- `_lr_log(kind_code, **vals)`: registra dentro de un savepoint; si el catálogo no tiene el tipo o algo falla, devuelve vacío y solo deja log: la auditoría nunca tumba cobro ni cierre (`:264-291`).
- `search_kind(code, company)`: busca tipo de la compañía o global (`:293-306`).

### 2.4 `res.company` (hereda)
`models/res_company.py:4-24`
- `lr_audit_head_hash`, `lr_audit_seq`: cabeza y contador de la cadena (`:10-11`).
- Entrega programada: `lr_audit_delivery_enabled`, `_emails`, `_period` (`daily`/`weekly`), `_last_sent`, `_last_error` (`:14-24`).

### 2.5 `lr.audit.pack` (nuevo): paquete de evidencia
`models/lr_audit_pack.py:15-210`
- Campos: `name`, `date_from`, `date_to`, `config_id` (vacío = todos), `state` (`draft`/`generated`/`verified`/`failed`), `event_count`, `head_hash`, `zip_file`, `sha256`, `generated_by_id`, `generated_at`, `verified_at`, `note`, `company_id` (`:20-52`).
- `action_generate`: verifica fechas, busca eventos, verifica la cadena, arma ZIP con `eventos.csv` (celdas neutralizadas contra fórmulas), `manifiesto.json` y `LEEME.txt`, y guarda SHA-256 (`:73-169`).
- `action_verify`: **reverifica la cadena viva de la BD** para el dominio del paquete, no el contenido del ZIP; si falla, avisa desde qué evento (`:171-200`).
- `action_download` (`:202-210`).

### 2.6 `lr.audit.review` / `lr.audit.review.line` (nuevos)
`models/lr_audit_review.py:7-188`
- Revisión diaria por POS: `date`, `config_id`, `company_id`, `state` (`draft`/`done`), `user_id`, `reviewer_id`, `reviewed_at`, `note`, `line_ids`, conteos; `UNIQUE(date, config_id)` (`:12-51`).
- `action_load_exceptions`: carga eventos `warn`/`critical` del día que no estén en otra revisión (`:65-89`).
- `action_confirm`: exige marcar o justificar cada excepción; sin líneas cierra como "día sin excepciones" (`:91-122`).
- `action_reopen` (`:124-127`).
- `_cron_generate_reviews`: crea la revisión del día anterior una vez por POS con `lr_audit_review_required` (`:129-160`).
- Línea: referencias al evento, `handled`, `note`; `UNIQUE(review_id, event_id)` (`:163-188`).

### 2.7 `lr.audit.dashboard` (nuevo)
`models/lr_audit_dashboard.py:14-297`
- `_lr_check_role`: dueño si el usuario es `base.group_system` o auditoría manager; viewer queda forzado a encargado; sin grupo, `AccessError` (`:18-27`).
- `lr_dashboard(role, period)`: KPIs de ventas, cobros, propinas, voids, cortesías, excepciones, diferencias de caja, mermas, consumo y revisiones; paneles de salón, mano de obra e inventario; top de tipos, empleados y serie diaria (`:47-297`).
- El cálculo de ventas es el canónico de `lr.audit.report._lr_sales_metrics` (`:71-75`).

### 2.8 `lr.audit.report` (TransientModel)
`models/lr_audit_report.py:13-331`
- Filtros `date_from`, `date_to`, `config_id`, `company_id`, `currency_id`, `csv_file`, `pdf_file` (`:17-33`).
- `_lr_sales_metrics(order_domain, company)`: cálculo canónico: `total_cobrado = Σ amount_total`, `tips = líneas TIPS`, `revenue = total − tips`, `tax = Σ amount_tax`, `base = revenue − tax` (`:89-110`).
- `_lr_data()`: una fila por empleado con ventas, propinas, voids, descuentos, cortesías, caja, excepciones y aprobador faltante; totales; alertas; aprobaciones; umbrales y filas sobre el umbral; brecha de propinas (`:120-248`).
- `_lr_labor_data(data)`: horas de asistencia en el periodo (turno abierto recortado a ahora) y productividad (`:253-331`).

### 2.9 `lr.audit.report`: secciones
`models/lr_audit_report_sections.py:8-380`
- `_lr_floor_data`: rotación de mesa y comensales; solo cuentas con mesa (`:14-118`).
- `_lr_inventory_data`: consumo teórico, mermas y ajustes de conteo, con conversión de UoM y variación en valor (`:123-230`).
- `_lr_offline_data`: sincronizadas tarde, desfase de reloj y UUID repetidos (`:235-262`).
- `_cron_send_delivery` / `_lr_send_delivery`: genera CSV+PDF, crea adjuntos y envía correo; guarda último envío o error en la compañía (`:267-380`).

### 2.10 `lr.audit.report`: exportaciones
`models/lr_audit_report_export.py:10-600`
- `action_export_csv`: resumen por empleado, propinas, mano de obra, salón, inventario y cola/offline; celdas neutralizadas (`:17-255`).
- `action_export_pdf`: documento reportlab con las mismas secciones, umbrales de voids y aprobaciones; trunca la tabla de eventos, no el CSV (`:257-600`).

### 2.11 `pos.config`: política y panel
`models/pos_config_audit.py:15-312`
- Campos: `lr_audit_void_max_pct` (5 %), `lr_audit_comp_max_pct` (4 %), `lr_audit_review_required` (True), `lr_audit_retention_years` (5) (`:18-39`).
- Constraints: retención ≥ 5 años, umbrales ≥ 0 (`:41-55`), más `CHECK(lr_audit_retention_years >= 5)` (`:309-312`).
- `lr_audit_panel(config_id, period)`: solo auditoría viewer o sistema; periodo hoy/semana/mes; KPIs, paneles, umbrales, 60 eventos y empleados (`:57-280`).
- `lr_audit_report_pin_failure(config_id)`: evidencia de PIN incorrecto tecleado en el POS, sin guardar el PIN; devuelve `False` si no aplica (`:282-307`).

### 2.12 `pos.config`: descargas y reporte Z
`models/pos_config_audit_reports.py:10-197`
- `lr_audit_export_csv` / `lr_audit_export_pdf`: descarga del periodo con las mismas validaciones de alcance; celdas neutralizadas; el PDF corta a 500 filas (`:13-193`).

`models/pos_config_reports.py:12-364`
- `lr_reports_data(config_id, period)`: ventas sin propina, impuestos, pagos por método, empleados, top 10 productos, ventas por hora, métricas KDS y últimas 10 sesiones (`:18-176`).
- `lr_session_z(config_id, session_id)`: corte Z de una sesión concreta (`:178-237`).
- `lr_reports_csv` / `lr_reports_pdf` (`:239-364`).

### 2.13 `pos.order` (hereda): offline, desfase y propinas
`models/pos_order.py:16-172`
- `lr_audit_sync_lag_minutes` (retraso `create_date − date_order`), `lr_audit_offline` (> 5 min), `lr_audit_clock_skew` (fecha futura > 1 min) (`:19-57`).
- `_lr_audit_scan_offline`: cron que sella eventos `offline_sync_late`, `offline_clock_skew` y `offline_duplicate` en cuentas recientes, sin duplicar por cuenta y tipo (`:59-121`).
- `write`: registra `tip_edited` cuando cambia la propina de una cuenta ya cobrada, con dedupe de 5 s (`:123-172`).

### 2.14 `pos.order.line` (hereda)
`models/pos_order_line.py:8-230`
- `lr_is_tip` computado stored del producto de propina del POS, congelado al crear la línea (`:11-18`, `:83-94`).
- `lr_employee_id`, `lr_order_date`, `lr_session_id` related stored para conciliar por turno (`:19-40`).
- Minutos KDS de espera, preparación y total (`:41-81`).
- Registra cortesía al 100 % de descuento (con PIN de aprobador si aplica), edición y eliminación de propina en cuentas cobradas (`:96-230`).

### 2.15 `pos.session` (hereda): conciliación
`models/pos_session.py:6-199`
- Campos computados en vivo: total de cuentas, pagos cobrados (cambio negativo), cambio entregado, IVA, propinas, diferencia pagos − cuentas y "cuadra" (`:9-45`).
- La diferencia debe ser cero (Σ pagos = total); distinto de cero es hallazgo (`:36-41`).
- Filtro de búsqueda `_search_lr_audit_difference` (`:107-122`).
- `close_session_from_ui`: registra `drawer_difference` con el sobrante/faltante del cierre, una sola vez, sin tocar movimientos (`:124-199`).

### 2.16 Puentes con otros modelos
- `lr.pos.cash.drawer` (`models/lr_pos_cash_drawer.py:4-35`): al cerrar con diferencia, registra `drawer_difference` con esperado/contado.
- `lr.pos.operation` (`models/lr_pos_operation.py:39-99`): traduce 29 tipos de operación a tipos de auditoría; `void` pasa a `void_after_payment` si la cuenta ya estaba cobrada; calcula importe (cortesía con precio de lista + impuestos) y copia evidencia.
- `hr.employee` (`models/hr_employee.py:4-26`): al fallar el PIN de aprobación, deja evento `pin_failed` sin guardar el PIN.
- `res.config.settings` (`models/res_config_settings.py:4-49`): campos related de política y entrega, y `action_lr_audit_send_now`.

## 3. Vistas, menús y datos

- Catálogo: 43 tipos de evento (`data/lr_audit_kind_data.xml:5-303`) y 8 motivos (`data/lr_audit_reason_data.xml:4-43`).
- Secuencias `lr.audit.event`, `lr.audit.review`, `lr.audit.pack` (`data/ir_sequence_data.xml:4-24`).
- Crons: revisión diaria a las 11:00, escaneo offline cada hora y entrega del resumen a las 07:30 (`data/ir_cron_data.xml:4-33`).
- Menú raíz "Auditoría La Recaída" con dashboards de dueño/encargado, eventos, excepciones, revisión diaria, voids post-cobro, tasa por mesero, resumen PDF/CSV, arqueo, propinas, formas de pago, ventas, PMIX, reembolsos, salón, KDS, sesiones, bitácora técnica, paquetes de evidencia, consumo, cola/offline, mermas y consumo (`views/menu.xml:3-61`).
- Vistas: eventos (lista/form/búsqueda/pivote/gráfico), tipos, paquetes, motivos, resumen, revisión, mermas/consumo/PMIX y los reportes de caja, propinas, pagos, ventas, KDS, técnico y reembolsos (`views/*.xml`).
- Configuración: sección de auditoría en ajustes del POS (`views/res_config_settings_views.xml:3`).

## 4. Frontend

- `static/src/js/audit_dashboard.js:8-57`: componente `LrAuditDashboard` registrado como acción cliente `lr_audit_dashboard`; plantilla `la_recaida_audit.Dashboard` (`static/src/xml/audit_dashboard.xml:3`).
- `static/src/js/pos_pin_failure.js:24-35`: parchea `PosStore.selectCashier` y `PosAccessRightPlugin.checkPin` para reportar PIN incorrecto al servidor.

## 5. Seguridad

Tres grupos (`viewer`, `manager`, `external`) y ACL en `seguridad.md`. La inmutabilidad se impone en el ORM (`lr_audit_event.py:152-162`), la retención mínima de 5 años en constraint y SQL (`pos_config_audit.py:41-55`, `:309-312`), y el sellado usa escritura directa de modelo (`lr_audit_event.py:216-218`) para poder fijar los hashes.

## 6. Tests

- `test_audit_event.py` (10): secuencia y retención, usuario sin permiso, no editable ni con `sudo`, tipo desconocido no bloquea, cadena continua, detección de evento faltante, rango parcial, autoaprobación marcada, aprobador distinto cumple, operación espejada, retención < 5 años rechazada.
- `test_audit_gaps.py` (13): bandera de propina congelada, cortesía, cobertura de tipos por operación, transferencia directa y merge, unicidad por compañía, reintentos de sello, savepoint, catálogo incompleto, split canónico y venta sin propina entre reportes.
- `test_audit_pack.py` (3): generar/verificar, detectar hueco y descarga solo si existe paquete.
- `test_audit_report.py` (5): periodo vacío, agregación por empleado, panel de solo lectura acotado al POS, usuario sin grupo y export CSV descargable.
- `test_audit_review.py` (4): checklist de excepciones, viewer no modifica, nota justifica, cron sin duplicados.
- `test_audit_dashboard.py` (2): encargado ve dashboard de dueño; viewer queda en el de encargado.
- `test_session_difference.py` (3): faltante crea evento sin tocar movimientos, sobrante positivo, sin diferencia no hay evento.
- `test_tip_pin_hooks.py` (4): tipos semilla, PIN incorrecto en POS, PIN de aprobación del lado servidor, reporte sin POS válido.

## 7. Observaciones

1. La inmutabilidad es total por ORM: `write`/`unlink` fallan siempre, incluso con `sudo` (`lr_audit_event.py:152-162`); el sello se escribe con `models.Model.write` directo (`:216-218`).
2. `_lr_log` nunca propaga errores al flujo de negocio; usa savepoint (`:264-291`).
3. La cadena es **por compañía** y se serializa con bloqueo de la fila de la compañía (`:187-224`); `_lr_verify` acepta rangos parciales partiendo del enlace previo del primer evento (`:226-259`).
4. `action_verify` del paquete revalida la cadena viva de la base para el periodo, no el ZIP generado (`lr_audit_pack.py:171-184`).
5. La venta canónica excluye la propina: `revenue = total_cobrado − tips`, y `base = revenue − tax` (`lr_audit_report.py:89-110`).
6. El dashboard permite al grupo manager pedir el rol de dueño: `_lr_check_role` devuelve el rol pedido si el usuario es del grupo manager de auditoría (`lr_audit_dashboard.py:19-27`).
7. La retención mínima está doblemente impuesta: constraint Python y `CHECK` SQL (`pos_config_audit.py:41-55`, `:309-312`).
8. El escaneo offline se basa en `date_order` vs `create_date`, no en una tabla de cola (`pos_order.py:9-13`, `:235-262`).
9. El reporte de PIN incorrecto desde el POS es de acceso amplio (usuario POS o sistema) y devuelve `False` en silencio si el POS no es válido (`pos_config_audit.py:282-307`).
10. Las exportaciones CSV neutralizan fórmulas de hoja de cálculo (`lr_audit_pack.py:67-71`, `pos_config_audit_reports.py:39-44`).

## 8. Roles y alcance (cambio 2026-12-16)

- `group_lr_audit_viewer` ya no implica `point_of_sale.group_pos_user`; implica `base.group_user`. Se mantiene `group_pos_manager → group_lr_audit_viewer`. El auditor externo solo tiene ACL de lectura sobre `lr.audit.pack` con dominio `state in (generated, verified)`; se le retiraron eventos, motivos, reportes y revisiones (ACL y RPC).
- `lr.audit.report` valida el alcance en `create` y `_lr_bounds`: viewer solo su POS (sesión abierta o listas de empleados del POS), manager/dueño solo su compañía; se rechaza `company_id`/`config_id` de otra compañía y el RPC directo sin alcance.
- `lr.audit.dashboard._lr_scope` acota al encargado a su POS (sesión abierta o POS donde tenga rol) y al dueño a su compañía.
- Nuevo tipo `shift_override` en `lr.pos.operation`, `KIND_BY_OPERATION` y semilla `lr.audit.kind` (`requires_approver=True`, severidad `warn`).
- Pruebas nuevas: `test_audit_permissions.py` (cajero sin auditoría, viewer exige POS, compañía cruzada rechazada, externo sin reporte, dueño puede, dashboard del viewer acotado a su POS, herencia de `group_pos_manager`).
