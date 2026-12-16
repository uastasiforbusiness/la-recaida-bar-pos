# la_recaida_pos_config

Ficha derivada del código el 2026-12-16. No se usó la documentación anterior (`docs/_legacy/`).

## 1. Identidad

- Nombre: La Recaida POS Config. Versión: `20.0.3.0.0` (`__manifest__.py:3`).
- `application: True` (`:35`). `depends` propios: `la_recaida_kds`, `la_recaida_branding`, `la_recaida_base`, `la_recaida_cash`; externos: `point_of_sale`, `pos_restaurant`, `pos_hr`, `l10n_mx` (`:8-17`).
- Concern: centro de configuración del POS (backend), menús con vigencia, límites de modificadores y exportación/importación de configuración.

## 2. Modelos

### 2.1 `pos.config` (hereda)
`models/pos_config.py:122-211`

- Campos: `lr_theme` (`dark`/`light`), `lr_floor_view` (`kanban`/`grid`), `lr_menu_filter` (Boolean) (`:125-142`).
- Constraint `iface_tax_included == "total"`: el POS debe mostrar precios con IVA incluido (`:144-152`).
- Constraint de propina: si está activa debe tener producto y ese producto no debe tener impuestos (`:154-171`).
- `_lr_pickup_action()`: abre `/lr/pickup/<config>/<token>` con el token del POS activo (`:173-196`).
- `write(vals)`: rechaza cambios en `_LR_CONFIG_ADMIN_FIELDS` (94 campos: apariencia, propina, auditoría, roles, estándar, inventario, core, caja, tokens, fiscales, impresoras, descuentos, etc.) si el usuario no es encargado (`:7-119`, `:198-211`). Cierra la brecha de que `group_pos_user` en Odoo 20 puede escribir `pos.config` (`:4-6`).

### 2.2 `pos.session` (hereda)
`models/pos_session.py:4-9`
- `_load_pos_data_models` añade `lr.pos.menu` a los modelos que viajan al POS.

### 2.3 `lr.pos.menu` (nuevo)
`models/lr_pos_menu.py:5-193`

- Hereda `pos.load.mixin`, `_order = sequence, name`.
- Campos: `name` traducible, `sequence`, `active`, `config_id` (cascade), `company_id` related stored, `category_ids` (Many2many `pos.category`), `date_from`, `date_to`, `hour_from`, `hour_to`, días de la semana, `is_current` (compute + search), `note` (`:11-50`).
- `_lr_is_current(moment)`: valida fecha, día, rango horario y soporta cruce de medianoche (`hour_from > hour_to`) (`:83-120`).
- `_search_is_current`: evalúa en memoria porque el campo no se guarda (`:70-81`).
- Constraints: horas 0-24 (`:122-132`), fechas coherentes (`:134-140`), al menos un día (`:142-165`).
- Carga al POS: solo menús activos del `pos.config` (`:167-193`).

### 2.4 Límites de modificadores
`models/product_template_attribute_line.py:5-89`

- `product.template.attribute.line`: `lr_min_select`, `lr_max_select` (0 = sin límite); constraint no negativos y mínimo ≤ máximo (`:8-33`).
- `pos.order.line._lr_check_modifier_limits()`: valida mínimos y máximos de los grupos configurados; sin límites no cambia nada. Se ejecuta en `create` y en `write` cuando cambian atributos o producto (`:36-89`).

### 2.5 `res.config.settings` (hereda)
`models/res_config_settings.py:57-292`

- `CHECK_PARAMS` (4): impresoras probadas, venta de prueba, PINs asignados, informes revisados, guardados en `ir.config_parameter` por POS (`:7-20`).
- `EXPORT_CONFIG_FIELDS` (24), `PRINTER_FIELDS`, `CATEGORY_FIELDS` (`:22-49`).
- `lr_is_manager(user)`: delega en la autoridad de `base` (`:52-54`).
- Campos related a `pos_config_id` (tema, salón, filtro de menú, caja/gaveta) y campos de checklist computados con inverse (`:60-108`).
- Resumen de solo lectura de la impresora de recibos (`:110-184`).
- `lr_build_config_payload()` (`@api.private`): arma el JSON `la_recaida_pos_config.v1` con config, impresoras KDS, categorías y parámetros de checklist del POS (`:220-245`).
- Acciones `action_lr_open_pos_inventory`, `action_lr_open_pos_standard`, `action_lr_export` (descarga el JSON) y `action_lr_import` (`:247-292`).

### 2.6 `lr.config.export` / `lr.config.import` (TransientModel)
- `lr.config.export`: `name` y `data` binario de solo lectura (`models/lr_config_export.py:4-9`).
- `lr.config.import` (`models/lr_config_import.py:19-212`):
  - `action_import()`: solo encargado; límite 8 MB; JSON con `format = la_recaida_pos_config.v1` (`:26-53`).
  - Valida tipos por campo antes de escribir (`:60-86`), impresoras (`:88-103`), existencia y compañía de config/impresoras/categorías (`:105-171`), y parámetros de checklist solo del POS destino (`:173-185`).
  - Escribe solo diferencias reales en la config (`:187-197`), luego impresoras, categorías y parámetros (`:198-206`).

## 3. Vistas, menús y datos

- `views/menu.xml:3-11`: menú "Configuracion La Recaida" bajo Punto de venta, acción al formulario de ajustes.
- `views/res_config_settings_views.xml`: acciones a impresoras de recibos y preparación, y el formulario de configuración heredado.
- `views/lr_pos_menu_views.xml`: lista/form/búsqueda de menús, acción y menús "Menús del POS" y "Pantalla de recogida (TV)".
- `views/product_attribute_line_views.xml`: límites de modificadores en el form de producto.
- `views/lr_config_export_views.xml`, `views/lr_config_import_views.xml`.

## 4. Frontend

- `static/src/js/menu_model.js:9-13`: registra `lr.pos.menu` en `pos_available_models` para que el POS lo exponga en `pos.models`.

## 5. Seguridad

Grupos `group_lr_config_viewer` / `group_lr_config_manager` y ACL (incluida la regla multi-compañía de `lr.pos.menu`) en `seguridad.md`. La escritura de campos administrativos de `pos.config` se restringe además en el ORM (`pos_config.py:198-211`), no solo en la UI.

## 6. Tests

- `test_pos_config_guard.py` (3): cajero no cambia campos sensibles, campos sensibles del core están en la lista, encargado sí.
- `test_pos_config_validations.py` (6): IVA incluido `total` permitido y `subtotal` rechazado, propina con/sin producto y con/sin impuesto, propina inactiva.
- `test_modifier_limits.py` (5): mínimo, máximo, dentro de rango, mínimo > máximo, productos sin límites.
- `test_pos_menu.py` (8): vigencia dentro/fuera de ventana, día apagado, rango de fechas, cruce de medianoche, al menos un día, fechas invertidas, acción de recogida con token.
- `test_lr_config_import.py` (9): sección faltante, id booleano/inexistente, header sin cambios, header no editable por encargado, cambio válido, estación y puerto inválidos sin escrituras, parámetros solo del POS destino.
- `test_res_config_settings.py` (7): checklist individual sin pisar otros, viewer no escribe, export filtra por POS, encargado crea wizard, campos llegan al POS, viewer abre panel pero no guarda, panel simple con campos core.
- `test_pos_config_printing.py` (7): acciones por tipo de uso, reutilización de campos core, resumen de impresora de caja, sin ruta de edición extra, sin impresora, bloque de formato de ticket, toggle escribe el campo core.

## 7. Observaciones

1. `_LR_CONFIG_ADMIN_FIELDS` cubre 94 campos del core y propios; un cajero no puede cambiarlos aunque el ACL core se lo permita (`pos_config.py:7-119`).
2. El IVA incluido no es opcional: la constraint obliga a `total` (`:144-152`).
3. La importación valida tipos, existencia, compañía y lista blanca antes de escribir, y no escribe valores sin cambio (`lr_config_import.py:60-197`).
4. `_lr_is_current` soporta horarios que cruzan medianoche (`lr_pos_menu.py:113-120`); el filtro de búsqueda evalúa todos los menús en memoria (`:70-81`).
5. El token de acceso del POS viaja en las URLs de recogida y pantalla de cliente (`pos_config.py:194`, `pos_config_settings.py:68`).
6. El payload exportado incluye **todas** las categorías POS y las impresoras KDS de la compañía o globales, no solo las del POS (`res_config_settings.py:240-243`).
7. Límite de modificadores: `0` significa "sin límite" tanto en mínimo como en máximo (`product_template_attribute_line.py:8-18`).
