# La Recaída POS Ops

Operación del salón: reservas, estado de mesas, cuentas, división y operaciones de servicio. También define la pre-cuenta/recibo (`lr_receipt` y `lr.pos.receipt.print`), conservando la vista y acción en `la_recaida_branding`.

## Dependencias

Requiere `point_of_sale`, `pos_restaurant`, branding, KDS, configuración POS y empleados.

## Configuración

Configura pisos y mesas en POS Restaurant. Habilita y configura las funciones de servicio según los controles disponibles en la configuración del POS.

## Concurrencia

Los cambios de estado y abandono de mesa bloquean la fila de la mesa con `lock_for_update()` y reintentos; `LockError` se convierte en error de usuario claro y el mismo estado es idempotente.

## Datos y assets

`data/notice_data.xml` instala los datos de avisos. Las ACL, vistas e informes se cargan desde `security/` y `views/`; componentes de servicio desde los assets POS.

Parte del ecosistema La Recaída POS.
