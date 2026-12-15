# La Recaída Base

Módulo técnico para capacidades compartidas por los dominios del POS.
No añade menús ni procesos de venta.

## Responsabilidad

- Conversión de rangos de fechas locales a límites UTC para consultas de Odoo.
- Autoridad común para reconocer encargados de POS.
- Validación del acceso a una configuración POS por compañía.
- Rechazo de operaciones administrativas cuando el usuario no es encargado.
- Valores base de los tokens de interfaz compartidos.

## Dependencias

Depende únicamente de `point_of_sale`. Los módulos de dominio que usan sus
helpers declaran `la_recaida_base` directamente en su manifest.

## Helpers de fecha

`models/lr_dates.py` expone `lr_day_bounds(tz_name, start_date, end_date)`.
El rango de fechas locales es semiabierto: incluye el inicio y excluye el final.
El resultado son datetimes UTC sin zona, como los que guardan los modelos de Odoo.
El cálculo respeta cambios de horario de verano de la zona solicitada.

## Permisos y configuración

`res.users.lr_is_pos_manager()` usa `point_of_sale.group_pos_manager` y
`base.group_system` como autoridad. Los módulos no deben redefinir esta regla.
`pos.config._lr_pos_require_manager()` aplica el guard común.
`pos.config._lr_pos_config(config_id)` valida el identificador y restringe la
compañía a las compañías habilitadas para el usuario actual.

Los métodos son privados salvo `lr_is_pos_manager`, que conserva la API usada
por los modelos propios. No sustituyen las ACL ni las reglas de acceso de Odoo.

## Tokens de interfaz

`static/src/css/tokens.css` contiene valores neutrales de respaldo y medidas
compartidas. `la_recaida_branding` carga estos tokens antes de aplicar la paleta,
la tipografía y el tema de La Recaída. Otras pantallas pueden usar los valores
base sin depender de la identidad visual.

## Datos y configuración

El módulo no instala registros, campos persistentes, acciones ni cron.
No requiere configuración manual después de la instalación.

Parte del ecosistema La Recaída POS.
