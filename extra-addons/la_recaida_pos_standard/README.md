# La Recaída POS Standard

Núcleo de activación del POS estándar. No reimplementa `branding`, `kds`, `pos_ops` ni
`pos_admin`: los agrupa, les da valores del bar y expone los toggles que los encienden.

## Instalación

```bash
docker compose exec odoo odoo -d odoo_pos -i la_recaida_pos_standard --stop-after-init
```

Al instalar, el estándar por defecto (`Estandar La Recaida`) se asigna a todo `pos.config`
sin estándar y aplica sus toggles. Reinstalar no duplica nada.

## Toggles aplicados (fase 1)

- `kds_enabled`: sin envío, impresión ni tablero KDS; el cobro y las mesas siguen.
  Corta en `pos.order.line._kds_prep_ready()` y en el hook `pos.config._lr_kds_allowed()`, que hace que `/kds/set` rechace cambios con KDS apagado sin consumir inventario.
- `reservations`: el POS rechaza crear reservas (`pos.config.lr_reservation_create`).
- `split_bill`: división de cuenta disponible (`pos.config.lr_split_enabled`).
- `tips`: propina en el cobro (`pos.config.iface_tipproduct`, `tip_product_id`). Requiere un
  producto activo con `default_code = TIPS` o nombre traducido `Tips`; se elige de forma determinista (compañía específica, `default_code`, id menor). Sin él queda apagada y se registra un warning.
- `inventory_86`: 86 automático por stock (`pos.config.lr_auto_86`).
- `theme`: tema del shell (`pos.config.lr_theme`).

Sin estándar asignado, el POS conserva su comportamiento nativo.

## Decisiones

- El estándar es **autoritativo**: cambiar un toggle reescribe el campo del POS; editar ese
  campo a mano se pierde en la siguiente aplicación.
- La propina no se enciende sin producto TIPS: se apaga y se registra un warning en el log en
  lugar de romper el cobro.
- `kds_enabled` corta en `_kds_prep_ready()`, que es el origen del envío. Así no quedan líneas
  con `kds_sent_at` a medias ni comandas huérfanas (I14).

## Dependencias

Depende de `la_recaida_inventory` además de los módulos de activación del POS, porque el estándar es dueño de toggles de inventario/86 y de la decisión de KDS.

## Pendiente (fases siguientes, ver `docs/modulo-estandar-pos.md`)

`kds_audio_alert`, `pickup_display`, `guest_count` y `manager_console` se añaden con su fase;
no se declaran aquí para no tener toggles que no hacen nada.
