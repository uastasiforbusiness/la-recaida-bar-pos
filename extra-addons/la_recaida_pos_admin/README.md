# La Recaída POS Admin

Consola de encargado dentro del POS para supervisión y acceso a operaciones administrativas.

## Dependencias

Requiere `point_of_sale`, `stock`, `pos_hr`, los módulos branding, base, KDS, configuración, personal, caja, operaciones, catálogo y `la_recaida_audit` indicados en el manifest. La consola consume sus RPC; no define reglas de dominio.

## Configuración

Asigna grupos de encargado POS a los usuarios autorizados. Configura los dominios funcionales en sus módulos propietarios; esta consola los presenta, no reemplaza sus permisos.

## Datos y assets

`data/` instala reglas de auditlog. El shell (`admin_screen.*`) y la extensión de auditoría (`pos_audit_panel.*`) se registran en los assets POS; la pantalla de inventario pertenece a `la_recaida_inventory` y se enlaza por nombre de pantalla. Los tours se incluyen en assets de pruebas.

Parte del ecosistema La Recaída POS.
