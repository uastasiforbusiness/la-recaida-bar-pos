# La Recaída POS Admin

Consola de encargado dentro del POS para supervisión y acceso a operaciones administrativas.

## Dependencias

Requiere `point_of_sale`, `stock`, `pos_hr`, y los módulos branding, KDS, configuración, personal, operaciones y `auditlog` indicados en el manifest.

## Configuración

Asigna grupos de encargado POS a los usuarios autorizados. Configura los dominios funcionales en sus módulos propietarios; esta consola los presenta, no reemplaza sus permisos.

## Datos y assets

`data/` instala cron y reglas de auditlog. Las pantallas y estilos de consola/inventario se registran en los assets POS; los tours se incluyen en assets de pruebas.

Parte del ecosistema La Recaída POS.
