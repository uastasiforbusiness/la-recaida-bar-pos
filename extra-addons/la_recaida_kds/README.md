# La Recaída KDS

Enrutamiento y preparación de comandas para estaciones de barra y cocina, con impresión y seguimiento de trabajos.

## Dependencias

Depende de `point_of_sale`, `pos_restaurant` y `la_recaida_base`.
No depende del shell o del tema visual del POS para prestar el servicio KDS.

## Configuración

1. Define las estaciones de preparación que usa el bar.
2. Asocia cada categoría de producto con Barra o Cocina.
3. Configura impresoras de preparación y verifica su conectividad.
4. Abre la pantalla KDS con un usuario del grupo **La Recaída / KDS (operar)**.
   El grupo **KDS (gestionar)** habilita Recall y la reimpresión de comandas; el
   encargado POS lo hereda. Un usuario solo con acceso POS general no entra al KDS.

Las estaciones reciben líneas nuevas y sus cambios; el envío no debe impedir el cobro si una impresora no responde.

## Pantallas y rutas

- `/kds?station=bar` muestra la cola de Barra.
- `/kds?station=kitchen` muestra la cola de Cocina.
- La pantalla de recogida se habilita por configuración POS y token.
- Los tickets y cuentas imprimibles se generan desde las rutas del módulo.

La interfaz autónoma utiliza los tokens base compartidos y tipografía del sistema; no carga el logo, las fuentes ni los estilos de `la_recaida_branding`.

## Datos

`data/ir_cron_data.xml` configura tareas de mantenimiento y reintento. Seguridad y ACL se declaran en `security/`; vistas de estaciones, impresoras y trabajos en `views/`.

`kds.printer` conserva la configuración de destino y papel. Los trabajos quedan registrados para consultar entrega y errores de transporte.

Parte del ecosistema La Recaída POS.
