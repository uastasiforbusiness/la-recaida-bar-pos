# la_recaida_pos_standard

Ficha derivada del código el 2026-12-16. No se usó la documentación anterior.

## 1. Identidad

- Nombre: La Recaída POS Standard. Versión: `20.0.2.0.1` (`__manifest__.py:3`).
- `application: True` (`:27`), `auto_install: True` (`:28`), `post_init_hook` (`:25`).
- `depends` propios: `branding`, `kds`, `pos_config`, `employees`, `pos_ops`, `pos_admin`, `inventory`; externos: `point_of_sale`, `pos_restaurant` (`:8-18`).
- Concern: toggles de operación del bar que se aplican a los `pos.config`.

## 2. Modelos

### `lr.pos.standard` (nuevo)
`extra-addons/la_recaida_pos_standard/models/lr_pos_standard.py:13-64`

| Campo | Tipo | Detalle |
|---|---|---|
| `name` | Char | requerido, default "Estandar La Recaida" (`:18`) |
| `sequence` | Integer | default 10 (`:19`) |
| `active` | Boolean | default `True` (`:20`) |
| `company_id` | Many2one `res.company` | requerido, indexado, default `env.company` (`:21-23`) |
| `config_ids` | One2many `pos.config.lr_standard_id` (`:24`) |
| `kds_enabled` | Boolean | KDS; al apagarlo no hay comandas ni tablero, el cobro sigue (`:26-31`) |
| `reservations` | Boolean | apagado: el POS rechaza crear reservas (`:32-36`) |
| `split_bill` | Boolean | mapea `lr_split_enabled` (`:37-41`) |
| `tips` | Boolean | mapea `iface_tipproduct`; requiere producto `TIPS` (`:42-47`) |
| `inventory_86` | Boolean | mapea `lr_auto_86` (`:48-52`) |
| `theme` | Selection `dark`/`light` | mapea `lr_theme` (`:53-57`) |

- `_order = "sequence, id"` (`:16`).
- `write(vals)` (`:59-64`): si cambia algún campo de `STANDARD_TOGGLE_FIELDS` (`:3-10`), reaplica el estándar a `config_ids` con `_lr_apply_standard()`. El estándar es autoritativo.

### `pos.config` (hereda)
`extra-addons/la_recaida_pos_standard/models/pos_config.py:9-130`

| Miembro | Contrato |
|---|---|
| `lr_standard_id` | Many2one `lr.pos.standard`, indexado, `ondelete=set null` (`:12-18`). |
| `_lr_standard_flag(flag, default=True)` | Valor del toggle; sin estándar o con estándar archivado devuelve `default` (`:20-26`). |
| `_lr_kds_allowed()` | `_lr_standard_flag("kds_enabled")` (`:28-30`). |
| `_lr_resolve_tip_product()` | Busca `product.template` activo con `default_code = TIPS` o nombre "Tips" (multi-idioma), de la compañía o global, sin impuestos; prefiere compañía, luego código, luego menor id (`:32-77`). Devuelve la variante o un recordset vacío. |
| `_lr_apply_standard()` | Escribe `lr_split_enabled`, `lr_auto_86`, `lr_theme`; propina: enciende `iface_tipproduct` y `tip_product_id` si hay producto, si no la apaga y registra warning; sin propina la apaga. Escribe con contexto `lr_skip_standard_apply` (`:79-107`). |
| `create(vals_list)` | Tras crear, aplica el estándar a los que tengan `lr_standard_id` (`:109-113`). |
| `write(vals)` | Si cambia `lr_standard_id` y el contexto no lo evita, reaplica (`:115-121`). |
| `lr_reservation_create(config_id, table_id, vals)` | Si el estándar tiene `reservations` apagado, lanza `UserError`; si no, delega en `super()` (`:123-130`). Depende de la implementación de `la_recaida_pos_ops`. |

### `pos.order.line` (hereda)
`extra-addons/la_recaida_pos_standard/models/pos_order_line.py:4-17`

- `_kds_prep_ready()`: si el KDS está apagado en el estándar devuelve `False` sin escribir `kds_sent_at` ni imprimir; si no, delega en `super()`.

## 3. Vistas, menús y datos

- Datos: estándar por defecto con todos los toggles encendidos y tema oscuro (`data/lr_pos_standard_data.xml:3-12`, xmlid `lr_pos_standard_default`).
- Vistas (`views/lr_pos_standard_views.xml`): form con ribbon de archivado y grupos de operación (`:3-41`), lista con handle de secuencia (`:43-57`), búsqueda con activos/archivados (`:59-69`), acción `lr_pos_standard_action` (`:71-79`) y menú dentro de `la_recaida_pos_config.lr_config_menu` para `group_lr_config_viewer` (`:81-87`).
- `post_init_hook` (`hooks.py:6-31`): asigna el estándar por defecto a todo `pos.config` sin `lr_standard_id`. Es idempotente por el filtro; si no existe el estándar, solo avisa en el log.

## 4. Frontend

Sin assets propios: el módulo solo configura campos que consume el POS.

## 5. Seguridad

ACL de `lr.pos.standard` y regla multi-compañía en `seguridad.md`. `point_of_sale.group_pos_user` tiene lectura para que el cajero consulte los toggles al enviar comanda; la escritura sigue reservada a encargados y configuración POS. El módulo no crea grupos.

## 6. Tests

- `tests/test_standard.py`: los toggles llegan al `pos.config`; KDS apagado detiene el envío; reservas apagadas bloquean el POS; propina mapea producto; la resolución ignora productos gravados; sin producto limpio la propina queda apagada; sin estándar se conserva el comportamiento nativo; prefiere compañía y menor id; el hook del KDS sigue el flag; el cajero POS lee el estándar pero no puede escribirlo.
- `tests/test_payment_change.py`: pago en efectivo con cambio no altera la venta; pago exacto no genera cambio.
- `tests/test_tip_after_payment.py`: la propina posterior al pago no grava ni recarga la venta.
- `tests/test_tip_refund.py`: venta con propina y reembolso total neto a cero.

## 7. Observaciones

1. `auto_install: True` más el hook implican que, al instalarse, todo POS sin estándar recibe el estándar por defecto con todos los toggles encendidos y el tema oscuro (`hooks.py:23-26`).
2. `_lr_standard_flag` devuelve `True` por defecto cuando no hay estándar o está archivado (`pos_config.py:24-26`): KDS y reservas quedan permitidos salvo configuración explícita.
3. Encender propina sin producto `TIPS` no falla: apaga la propina y avisa en el log (`pos_config.py:96-103`).
4. `lr_reservation_create` llama a `_lr_reservation_config` y a `super()` que viven en `la_recaida_pos_ops`: acopla el estándar con POS Ops (`pos_config.py:125-130`).
5. El modelo declara `inventory_86` pero no `theme` como booleano; `STANDARD_TOGGLE_FIELDS` incluye ambos (`lr_pos_standard.py:3-10`).
