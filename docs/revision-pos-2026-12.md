# Revisión del POS "La Recaída Bar" + benchmark de los mejores POS del mercado

Fecha: 2026-12-07

> **Actualización post-revisión (2026-12-07):** corregidas #1, #2 (XSS servidor
> y cliente con `markupsafe.escape` + `esc()` en JS), #4 (las líneas pasan a
> `done` al cobrar la orden, vía `write` en `pos.order`), #5 (codepage PC437 +
> envoltura a 48/24 columnas en `kds_printer`), #8 (`type="jsonrpc"`), #9
> (ids validados con `_int_list`/`_int_or_none`) y #11 (fuentes locales en el
> KDS). Segunda pasada: #6 (la comanda se arma en la transacción y el socket
> se abre tras el commit, un hilo por impresora, vía `cr.postcommit` +
> `_queue_ticket`; medido 52 ms de `create` contra una IP que no responde,
> antes hasta 3 s por impresora) y #10 (`kds_set_state` con `@api.private` y
> `print_test` restringido a `group_pos_manager`). **#3 también corregida**:
> Odoo publica `0.0.0.0:8069` y el proxy nginx sirve HTTPS autofirmado en
> `0.0.0.0:8443` (`config/nginx/`); verificado por LAN `192.168.1.3` — login,
> `/pos/ui/2` (200), `/kds`, jsonrpc y redirecciones ya en `https://…:8443`
> (`proxy_mode = True`). Pendientes: #7 (backups), #12 (tests),
> #15 (stock tracking).
Alcance: `extra-addons/la_recaida_branding`, `extra-addons/la_recaida_kds`, despliegue Docker (`docker-compose.yml`), base `odoo_pos` (Odoo 20, POS config id 2).
Método: revisión de código contra las guías odoo-review / odoo-security, verificación en el contenedor (logs, ORM, vistas nativas) y pruebas e2e con navegador automatizado hechas antes; más investigación web de cómo operan los POS líderes.

---

## 1. Investigación: cómo funcionan los mejores POS (2026)

Fuentes consultadas: sitios oficiales de Toast y Square, comparativas de México/LatAm (puntodeventa.com.mx, programascontabilidad.com, apolonce.com) y guías de TPV para bares (sipos.ai, ingenieriademenu.com, digablopos.com), además de discusiones reales de dueños y bartenders en Reddit (r/restaurantowners, r/bartenders, r/TalesFromYourServer, r/POS) encontradas vía búsqueda.

### Lo que un POS de bar líder hace (patrón común)

- **Plano de mesas + barra** con estados en vivo, y comandas por mesa y por barra. (Toast, Square modo "bars", Lavu, Glop, HIOPOS, Sipos…)
- **KDS en tiempo real por estación** (barra/cocina): tickets con tiempo transcurrido, estados (nuevo → en preparación → listo → entregado), "recall" (reabrir ticket), e **aviso sonoro/visual al entrar comanda nueva**. Toast KDS además envía SMS al mesero cuando el pedido está listo. Nuestro KDS ya replica esto bien (columnas, minutos, beep, contador en el título).
- **Modo offline**: seguir vendiendo sin internet y sincronizar después. Toast lo anuncia como feature clave; en México/LatAm es requisito explícito (SIFO y StockBase son locales; HIOPOS/Tpv123/Glop son híbridos). Odoo POS ya lo tiene nativo y lo conservamos.
- **Pagos integrados al terminal** (el importe viaja solo a la datáfono, sin teclear dos veces), cobros divididos ("split it up" de Square) y reembolso al medio original.
- **Tabs / pre-autorización de tarjeta** para dejar la tarjeta abierta en la barra (Toast lo destaca para bares).
- **Inventario en tiempo real con "86 automático"**: al vender, se descuenta stock y el producto se marca no disponible solo (Toast). En México se exige además **control de merma** y **CFDI/SAT** (timbrado) — lo tenemos con `l10n_mx`.
- **Permisos por empleado / PIN** y ventas por persona (turnos). Lo tenemos con `pos_hr` + nuestro botón táctil de NIP.
- **Reportes por franja horaria, producto y empleado**, cierre de caja/Z-report. Odoo lo trae nativo (`report.pos.order`, reportes de sesión).
- **Extras modernos**: autopedido por QR en mesa, propina digital, happy hour (precios por horario), cuentas separadas, multi-sucursal, fidelización.

### Lo que dicen los dueños en Reddit (r/restaurantowners, r/bartenders)

- Square se elogia para multi-sucursal y simplicité; **Toast se elogia porque mete los pedidos online en el mismo sistema** (sin tablets paralelos por cada agregador).
- Lo que más critican de los POS malos: **no tener modo offline**, no tener plano de mesas cómodo, KDS lento o inexistente, y lentitud en hora punta.
- Para bares chicos buscan algo barato y rápido de cobrar; para bares con picos buscan handhelds + KDS + pagos integrados.

### En México/LatAm específicamente

El mercado exige: **CFDI (SAT)**, funcionar **sin internet**, inventario con merma, multi-sucursal, cuentas separadas y happy hour. Líderes locales: SIFO, Lavu, Alegra, StockBase, HIOPOS, Tpv123, Glop.

---

## 2. Qué ya hacemos bien (contra ese benchmark)

| Capacidad de los líderes | Estado en nuestro POS |
| --- | --- |
| Plano de mesas con estados/ocupación | ✅ pos_restaurant + tarjetas kanban con estado/total/tiempo |
| KDS barra/cocina con estados, tiempos, beep y contador | ✅ `la_recaida_kds` `/kds?station=...` |
| PIN por empleado + bloqueo de terminal | ✅ pos_hr + botón táctil propio |
| Modo offline y sync | ✅ nativo de Odoo POS (no tocado) |
| Cobros, pagos divididos, reembolsos | ✅ nativo (no tocado) |
| IVA incluido en precios | ✅ configurado |
| Facturación fiscal México (CFDI) | ✅ `l10n_mx` instalado |
| Reportes de venta / sesión / Z | ✅ nativos en backend |
| Impresión de comandas (navegador + ESC/POS opcional) | ✅ `/kds/ticket`, `/kds/cuenta`, `kds.printer` |

---

## 3. Fallas encontradas (por severidad, con archivo/línea y corrección)

### 🔴 Críticas

1. **XSS almacenado en el KDS (lado servidor)** — `extra-addons/la_recaida_kds/controllers/kds.py:299-311` y `:338-348`: `line.product_id.display_name` y `line.customer_note` se interpolan con `%s` directo en el HTML de `/kds/ticket` y `/kds/cuenta` **sin escapar**. Cualquier usuario del POS puede crear un producto o una nota de línea con `<script>...` y se ejecutará en el navegador de quien abra la comanda o la cuenta (barra, cocina, manager). *Fix*: `markupsafe.escape()` en todos los valores interpolados (o construir con `t-out`/QWeb).
2. **XSS en el tablero KDS (lado cliente)** — `kds.py:91-102`: el JS hace `div.innerHTML = ... t.table ... l.product ... l.note` con datos que vienen del JSON de `/kds/data` sin escapar. Mismo vector (nombre de producto / nota). *Fix*: usar `textContent`/`createElement` o escapar antes de componer el HTML.
3. **El POS solo es accesible desde localhost** — `docker-compose.yml:38`: `"127.0.0.1:8069:8069"`. Ninguna tablet/handheld en la red del bar puede abrir `http://<ip-servidor>:8069/pos/ui/2`. Para un bar con terminales móviles esto bloquea el despliegue real. *Fix*: publicar en la IP de la LAN (o `0.0.0.0`) detrás de HTTPS (reverse proxy con certificado).

### 🟠 Altas

4. **El KDS nunca se limpia: comandas "nuevas" eternas en órdenes ya pagadas** — `kds.py:233-244`: el dominio incluye `order_id.state in ['paid','done']` con `kds_state in ['new','preparing','ready']`, así que una orden cobrada whose lines nunca se marcaron "Entregar" se queda en el tablero para siempre (ya lo vimos en pruebas). *Fix*: al pagar la orden (override de `write` en `pos.order` cuando `state` pasa a `paid`/`done`/`invoicing`), marcar sus líneas `kds_state='done'`; o excluir `paid/done` del tablero salvo las últimas N minutos.
5. **Impresión ESC/POS rompe acentos y líneas largas** — `models/kds_printer.py:44-64`: el payload se codifica con `.encode()` (UTF-8) pero las impresoras ESC/POS esperan una codepage (típ. CP437); nombres con á/é/ñ/¿ salen corruptos, y las líneas > 48 columnas no se envuelven. *Fix*: enviar `ESC t <n>` para fijar codepage y codificar con `cp437(errors="replace")`, y envolver el texto a 48 columnas.
6. **Socket bloqueante dentro del `create` de líneas** — `models/pos_order_line.py:62-73`: hasta 3 s por impresora dentro del request de sincronización del POS; con varias impresoras retrasa cobros y sync en hora punta. *Fix*: diferir la impresión (post-commit / `queue_job` / cron) o al menos acortar el timeout y enviar en paralelo.
7. **Sin respaldos automáticos** — `auto_backup` no instala porque falta la dependencia Python `packaging` en la imagen. *Fix*: instalar `packaging` y activar el módulo, o un `pg_dump` programado del contenedor DB.

### 🟡 Medias

8. **`type='json'` deprecado desde Odoo 19** — confirmado en los logs (`DeprecationWarning ... kds.py:209 ... alias de type='jsonrpc'`). *Fix*: cambiar las 2 rutas json a `type='jsonrpc'`.
9. **`int()` sin validar sobre entrada del usuario** — `kds.py:282` (`int(i)` en `kds_set`), `:295` y `:333` (`int(order_id)`): un id no numérico produce `ValueError` → HTTP 500 con traza. *Fix*: try/except → `not_found()`/`False`.
10. **Métodos públicos llamables por RPC** — `pos_order_line.py:38` `kds_set_state` y `kds_printer.py:32` `print_test`: cualquier usuario POS (tiene CRUD sobre `pos.order.line` y read sobre `kds.printer`) puede llamarlos vía `/web/dataset/call_kw`; `print_test` hace que el servidor abra conexiones TCP a las IPs configuradas. *Fix*: `@api.private` o verificación de `group_pos_manager`.
11. **El KDS carga Google Fonts desde el CDN** — `kds.py:12`: sin internet (corte) la pantalla puede quedar sin fuente, y se filtra la IP del bar a Google. *Fix*: usar las fuentes ya empaquetadas localmente (`la_recaida_branding/static/src/css/fonts.css`).
12. **Sin tests** — `la_recaida_kds` no tiene directorio `tests/`; las guías de Odoo piden tests para módulos nuevos (al menos del flujo comanda → KDS → estados).
13. **Ruido en cada carga del registro**: `Model auditlog.log.line.view has no table` (auditlog 20.0.2.0.2). Revisar compatibilidad/versión del módulo.
14. **Sesión POS id 10 abierta desde el 2026-12-06** con una orden draft vacía (id 16). Cerrar/void de la sesión para limpiar.
15. **Inventario vacío de verdad**: 0 `stock_move` y 0 `stock_quant` en la base — los productos no mueven stock, así que el rail "Inventario" no tiene datos y no se puede hacer "86 automático" estilo Toast. *Fix*: activar `tracking` en los productos de venta y cargar stock inicial.
16. `login_pin.js:64-65`: el `MutationObserver` observa `document.body` completo; conviene acotarlo al contenedor del login para no reescanear todo el DOM en cada mutación.
17. En `pos_shell.css` ocultamos `.navbar-menu .table-button`: verificar que no sea el selector nativo de mesa en ProductScreen; si lo es, se pierde cambiar de mesa sin ir al plano.

### ✅ Verificado que está bien

- `station` se valida contra las claves permitidas antes de interpolarlo en el JS de la página (kds.py:217-219, 231-232) — no hay inyección ahí.
- Todas las rutas KDS son `auth="user"` + check de `group_pos_user`; las rutas json usan content-type JSON (sin CSRF por diseño).
- `pos.order.line` tiene CRUD para `group_pos_user` (ir.access oficial), así que `/kds/data` funciona para meseros; la regla multi-compañía aplica.
- `ir.access.csv` de `kds.printer` quedó correcto (read para POS user, CRUD para manager) — `/odoo/lr-impresion` ya carga.
- `table.getOrder()` existe de verdad en Odoo 20 (`pos_restaurant/static/src/app/models/restaurant_table.js:33`), así que las tarjetas de mesa sí muestran orden real; `floorPlanStyle=kanban` es la clave correcta que lee el servicio nativo.
- `t-translation="off"` en los templates propios y uso de `proxy` (no `useState`) — el bundle carga sin errores de JS (verificado con Selenium).

---

## 4. Brechas funcionales vs. los mejores POS (roadmap sugerido)

| Feature de los líderes | Estado nuestro | Esfuerzo |
| --- | --- | --- |
| Cuentas separadas / split check | ❌ no nativo en Odoo POS | medio (módulo OCA o desarrollo propio) |
| Happy hour (precios por horario) | ⚠️ posible con pricelists con fechas aplicadas al POS | bajo (config) |
| Propinas | ⚠️ Odoo 20 POS lo soporta (producto de propina) pero no está configurado | bajo (config) |
| Pre-autorización de tarjeta / tabs | ❌ no nativo | alto |
| Autopedido QR en mesa | ❌ no | alto (OCA/website) |
| 86 automático | ❌ falta stock tracking (#15) | bajo (datos) |
| Reportes por franja/mesero/producto en el rail | ⚠️ existen en backend, falta exponerlos | bajo |
| Multi-terminal (tablets) | ❌ bloqueado por localhost (#3) | bajo (compose + HTTPS) |
| Transferir orden a otra mesa | ✅ nativo pos_restaurant | — |
| KDS con recall | ✅ (`kds_set` a "new") | — |

---

## 5. Prioridad recomendada

1. XSS en KDS (#1, #2) — hoy.
2. Limpieza del tablero al cobrar (#4).
3. Exponer el POS en la LAN + HTTPS si habrá tablets (#3).
4. Encoding ESC/POS y envoltura de líneas (#5).
5. Sacar la impresión del `create` (#6) y activar backups (#7).
6. `jsonrpc`, validación de `int()`, métodos privados (#8-#10), fuentes locales en KDS (#11), tests (#12), stock tracking (#15).

---

## Fuentes consultadas

- Toast POS general y para bares: https://pos.toasttab.com/ , https://pos.toasttab.com/restaurant-pos/bar-pos , KDS: https://pos.toasttab.com/hardware/kitchen-display-system
- Square POS: https://squareup.com/us/en/point-of-sale
- Reddit (vía búsqueda): r/restaurantowners "What POS do you use?", r/bartenders "POS systems - which one is your favorite?", r/TalesFromYourServer, r/POS
- México: puntodeventa.com.mx (Top 8 PDV México 2026), programascontabilidad.com (comparativas POS México), apolonce.com (11 sistemas POS México)
- Guías TPV bares: sipos.ai (checklist TPV para bares), ingenieriademenu.com, digablopos.com, pide.bar
