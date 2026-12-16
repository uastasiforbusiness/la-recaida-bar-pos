# RPC y endpoints HTTP

> Derivado de los dos controllers del repo el 2026-12-16. No se usó la documentación anterior (archivada en `docs/_legacy/`).

Solo dos módulos propios exponen rutas HTTP:

- `la_recaida_kds` → `extra-addons/la_recaida_kds/controllers/kds.py`
- `la_recaida_pos_admin` → `extra-addons/la_recaida_pos_admin/controllers/customer_display.py`

## 1. Inventario de rutas

| Ruta | Tipo | `auth` | CSRF | Requiere | Fuente |
|---|---|---|---|---|---|
| `/kds` | http (pantalla) | `user` | — | `point_of_sale.group_pos_user` | `kds.py:417-431` |
| `/kds/data` | jsonrpc | `user` | — | `point_of_sale.group_pos_user` | `kds.py:433-503` |
| `/kds/set` | jsonrpc | `user` | — | `point_of_sale.group_pos_user` | `kds.py:554-576` |
| `/kds/ticket` | http (ticket) | `user` | — | `group_pos_user` + acceso de lectura a la orden | `kds.py:593-604` |
| `/kds/cuenta` | http (pre-cuenta) | `user` | — | `group_pos_user` + acceso de lectura a la orden | `kds.py:668-678` |
| `/lr/pickup/<int:config_id>/<token>` | http (TV de recogida) | `public` | — | `access_token` de `pos.config` | `kds.py:521-541` |
| `/lr/pickup/data` | jsonrpc | `public` | `False` | `access_token` de `pos.config` | `kds.py:543-552` |
| `/lr/customer-display/<int:config_id>/<token>` | http (pantalla cliente) | `public` | — | `access_token` de `pos.config` | `customer_display.py:105-114` |
| `/lr/customer-display/data` | jsonrpc | `public` | `False` | `access_token` de `pos.config` | `customer_display.py:116-121` |
| `/` y `/pos` | http (entrada) | `none` | — | cuenta `pos_terminal` | `pos_kiosk.py:44-60` |

Los cinco endpoints `/kds*` validan el grupo con `_check()` (`kds.py:413-415`), que lanza `404` si el usuario no es POS.

Los dos últimos controllers de `la_recaida_pos_admin` viven en `extra-addons/la_recaida_pos_admin/controllers/`; `pos_kiosk.py` es la entrada de la terminal y `customer_display.py` la pantalla de cliente.

## 2. Contratos

### 2.1 `/kds/data` (`kds.py:433-503`)

- Entrada: `station` (`bar` o `kitchen`; cualquier otro valor → `bar`, `:436-437`).
- Lee líneas con `pos.order.line._kds_board_lines(station)` (`:438`), sin `sudo`.
- Agrupa por **mesa + curso**; las cuentas de barra (sin mesa) por orden (`:444-447`).
- Devuelve una lista ordenada por minutos descendentes (`:503`). Cada ticket (`:448-502`):
  - `order_id`, `order_ids[]`, `table` (etiqueta), `state` (el menor estado de sus líneas), `event` (la mayor gravedad: `new` < `modified` < `partial_cancel` < `cancel`, `:17`, `:465-467`), `minutes` (máximo), `paid` (todas las órdenes pagadas/terminadas), `order_note` (primera nota general), `lines[]`.
  - Cada línea: `id`, `product`, `qty`, `state`, `course`, `event`, `modifiers[]`, `customer_note`, `note`, `sent_at`, `started_at`, `ready_at`.
- Etiqueta de orden: mesa → `Mesa <número>`; si no, nombre flotante, preset, nombre de orden o `Mostrador` (`:35-44`).

### 2.2 `/kds/set` (`kds.py:554-576`)

- Entrada: `line_ids` (lista), `state` ∈ {`new`, `preparing`, `ready`, `done`}, `station` ∈ {`bar`, `kitchen`}.
- Rechaza con `False` la estación desconocida, la lista vacía o el estado inválido (`:557-562`).
- Filtra líneas: misma estación, orden no cancelada y `config_id._lr_kds_allowed()` (`:563-572`).
- Aplica `lines.kds_set_state(state)` (`:575`) y devuelve `True`.
- Los IDs inválidos se descartan (`_int_list`, `:20-25`).

### 2.3 `/kds/ticket` (`kds.py:593-604`)

- Entrada: `order_id`, `station`.
- Exige que la orden exista y `has_access("read")` (`:598`); si no, `404`.
- Si la orden es de mesa, reúne **todas** las cuentas de la mesa con líneas pendientes de la estación (`_kds_ticket_orders`, `:578-591`) y suma la raíz de split (`:612-613`).
- Renderiza un ticket de 80 mm (`TICKET`, `:353-378`) con líneas, modificadores, notas, negocio y pie con el número de cuentas (`:606-666`).

### 2.4 `/kds/cuenta` (`kds.py:668-678`)

- Entrada: `order_id`. Exige `has_access("read")` (`:673`).
- Imprime la pre-cuenta (`CUENTA`, `:381-408`): líneas con `price_subtotal_incl or price_subtotal` (`:685`), total sumado en la moneda de la orden (`:686`, `:735`), leyenda fiscal según `iface_tax_included` (`:53-57`), mesa, hora, mesero y nota general (con fallback a la raíz de split, `:711-714`).

### 2.5 TV de recogida (`kds.py:508-552`)

- Página: `/lr/pickup/<config_id>/<token>`; si el token no corresponde, `404` (`:524-525`).
- Datos: `/lr/pickup/data` con `{config_id, token}`; si el token no corresponde, devuelve `False` (`:546-547`).
- `_lr_pickup_config` (`:508-519`): coerción a entero, `sudo().browse().exists()` y comparación constante con `consteq` del `access_token`.
- El token se incrusta en JS con `json.dumps` y se neutralizan `<`, U+2028 y U+2029 (`:526-534`).
- Payload: lo produce `pos.order.line._kds_pickup_data(config=config)` (`:548-552`); el JS espera `{preparing, ready}` con `{label, items:[{qty, name}]}` (`:318-324`, `:337-338`).

### 2.6 Entrada de terminal (`pos_kiosk.py:44-60`)

- `GET /` y `GET /pos` con `auth="none"` (`:45`).
- Si ya hay sesión: la cuenta de terminal va a `/pos/ui/2`; un usuario interno va a `/odoo` (`:48-52`).
- Sin sesión y sin cuenta de terminal: `503` con mensaje en texto plano (`:53-58`).
- Con cuenta de terminal: `login_terminal` abre sesión limpia (`:30-41`) y redirige a `/pos/ui/2` (`:59-60`).
- `POS_CONFIG_ID = 2` y `TERMINAL_LOGIN = "pos_terminal"` están fijos en código (`:6-7`).
- Complemento de sesión: `ir.http` bloquea el backend para la cuenta de terminal (`extra-addons/la_recaida_pos_admin/models/ir_http.py:16-21`) y autoautentica las rutas de entrada POS (`:23-45`).

### 2.7 Pantalla de cliente (`customer_display.py:105-121`)

- Página: `/lr/customer-display/<config_id>/<token>` con `table_id` opcional.
- Datos: `/lr/customer-display/data` con `{config_id, token, table_id}`; si el token no corresponde, `False` (`:118-121`).
- `_lr_get_config` (`:127-143`): `sudo().browse().exists()` y `consteq`.
- `_lr_order_payload` (`:145-198`): toma la última orden `draft` de la sesión abierta y, si se pasa `table_id`, la de esa mesa. Devuelve `{company, order, table, lines:[{name, qty, price, note}], total, currency}` (`:183-198`).
- La página se renderiza escapando cada valor dinámico con `html_escape` (`:200-224`).

## 3. Seguridad

- Las rutas públicas no exponen el ORM: el `sudo` se usa solo después de validar el token (`kds.py:514`, `customer_display.py:133`, `:161`).
- La comparación de tokens es de tiempo constante (`consteq`: `kds.py:517`, `customer_display.py:141`).
- `csrf=False` se usa únicamente en los dos endpoints JSON públicos protegidos por token (`kds.py:543`, `customer_display.py:116`).
- Las pantallas KDS escapan con `escape`/`Markup` (`kds.py:4`, `:618-666`, `:688-710`); la pantalla de cliente usa `html_escape`; el JS de recogida escapa en el navegador (`kds.py:306-310`).
- `/kds/set` es la única ruta que muta estado visible: filtra por estación, orden no cancelada y configuración habilitada (`kds.py:563-572`).
- La entrada de terminal es `auth="none"` pero inicia sesión con una cuenta POS sin privilegios de encargado; el backend queda bloqueado para esa cuenta (`pos_kiosk.py:30-60`, `extra-addons/la_recaida_pos_admin/models/ir_http.py:16-21`).

## 4. Llamadas desde el frontend

| Cliente | Ruta | Fuente |
|---|---|---|
| Pantalla KDS | `/kds/data` cada 5 s; `/kds/set` (línea, lote y recall); `/kds/ticket` y `/kds/cuenta` en ventana nueva | `kds.py:139-143`, `:208`, `:219`, `:226`, `:238`, `:244`, `:251`, `:272` |
| TV de recogida | `/lr/pickup/data` cada 5 s | `kds.py:327-339`, `:348` |
| Pantalla de cliente | `/lr/customer-display/data` cada 5 s | `customer_display.py:74-93` |

## 5. Observaciones (estado actual, sin corregir)

1. Estación inválida se corrige en silencio a `bar` en `/kds` y `/kds/data` (`kds.py:420-421`, `:436-437`), pero `/kds/set` devuelve `False` (`:557-562`): criterios distintos para el mismo parámetro.
2. Token inválido: las páginas devuelven `404` (`kds.py:524-525`, `customer_display.py:109`) mientras los endpoints de datos devuelven `False` (`kds.py:546-547`, `customer_display.py:120`).
3. Sin sesión abierta, `_lr_order_payload` sustituye la sesión por un recordset vacío y busca órdenes `draft` con `session_id = False` (`customer_display.py:158-160`). Es el comportamiento observado, no necesariamente el deseado.
4. El KDS sirve HTML, CSS y JS como cadenas inline en el controller (`kds.py:69-275`, `:278-350`, `:353-408`) en lugar de assets OWL; por eso `la_recaida_kds` no aporta assets en su manifiesto.
5. La pre-cuenta suma `price_subtotal_incl` como `float` de Python (`kds.py:682`, `:686`): el redondeo se hace al formatear a 2 decimales (`:694`, `:735`).
6. La terminal queda atada al POS `2` y al login `pos_terminal` en código (`pos_kiosk.py:6-7`), no por configuración.
