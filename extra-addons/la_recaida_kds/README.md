# La Recaída KDS

Enrutamiento y preparación de comandas para estaciones de barra y cocina, con impresión y seguimiento de trabajos.

## Dependencias

Requiere `point_of_sale`, `pos_restaurant` y `la_recaida_branding`.

## Configuración

Define estaciones KDS y asocia categorías de producto a la estación que debe preparar sus líneas. Configura las impresoras de preparación y verifica su conectividad.

## Datos

`data/ir_cron_data.xml` configura tareas de mantenimiento/reintento. Seguridad y ACL se declaran en `security/`; vistas de estaciones, impresoras y trabajos en `views/`.

Parte del ecosistema La Recaída POS.
