# La Recaída POS Admin

Consola de encargado dentro del POS para supervisión y acceso a operaciones administrativas.

## Dependencias

Requiere `point_of_sale`, `stock`, `pos_hr`, los módulos branding, base, KDS, configuración, personal, caja, operaciones, catálogo y `la_recaida_audit` indicados en el manifest. La consola consume sus RPC; no define reglas de dominio.

## Configuración

Asigna grupos de encargado POS a los usuarios autorizados. Configura los dominios funcionales en sus módulos propietarios; esta consola los presenta, no reemplaza sus permisos.

## Datos y assets

`data/` instala reglas de auditlog. Es dueño del shell del POS (`pos_sidebar.js`, `pos_shell.js/xml/css`), de la consola (`admin_screen.*`), de la extensión de auditoría (`pos_audit_panel.*`) y de los parches de rail de dominio (`menu_filter.js/xml`, `order_type.js`, `table_status.xml`); las RPC de esos dominios siguen en `pos_config` y `pos_ops`. La pantalla de inventario pertenece a `la_recaida_inventory` y se enlaza por nombre de pantalla. Los tours de navegación y humo viven aquí y se incluyen en assets de pruebas.

Parte del ecosistema La Recaída POS.
