# La Recaída Inventory

Recetas, consumo de ingredientes, mermas, conteos y disponibilidad 86 para el inventario del bar.

## Dependencias

Requiere `stock`, `la_recaida_base`, `la_recaida_kds` y `la_recaida_pos_ops`. Es dueño
de los campos `product.template.lr_min_stock`, `lr_86_manual`, `lr_86_reason`, de `pos.config.lr_auto_86`, su cron y la pantalla de inventario del POS (`LrInventoryScreen`). La consola de `la_recaida_pos_admin` solo la enlaza. El consumo se dispara al preparar (KDS) y al pasar la orden a `paid`/`done`; el delta por `lr_consumed_qty` evita duplicados, y con KDS apagado el cobro sigue descontando recetas.

## Configuración

Configura ubicaciones de stock y recetas con sus ingredientes/unidades. Publica recetas y define mínimos para activar el seguimiento de disponibilidad.

## Datos

`data/` inicializa la secuencia, ubicación de stock, reglas de auditlog y cron. Las ACL están en `security/`; vistas y menús en `views/`.

Parte del ecosistema La Recaída POS.
