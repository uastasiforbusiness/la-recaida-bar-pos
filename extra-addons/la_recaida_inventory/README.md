# La Recaída Inventory

Recetas, consumo de ingredientes, mermas, conteos y disponibilidad 86 para el inventario del bar.

## Dependencias

Requiere `stock`, `la_recaida_kds`, `la_recaida_pos_ops` y `la_recaida_pos_admin`.

## Configuración

Configura ubicaciones de stock y recetas con sus ingredientes/unidades. Publica recetas y define mínimos para activar el seguimiento de disponibilidad.

## Datos

`data/` inicializa la secuencia, ubicación de stock, reglas de auditlog y cron. Las ACL están en `security/`; vistas y menús en `views/`.

Parte del ecosistema La Recaída POS.
