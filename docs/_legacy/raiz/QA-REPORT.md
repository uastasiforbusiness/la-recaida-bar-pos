# QA-REPORT — POS La Recaída (Playwright)

Fecha: 2026-12-12
Rama: `fix/playwright-qa`

## Cómo se levanta la app (detectado del código)

No es Next.js ni Vite. **No hay `package.json` ni runner de Playwright en el repo.**
La app es **Odoo 20 Community** en Docker; el POS es Owl servido por Odoo.

| Elemento | Valor real |
|---|---|
| Runtime | `docker compose` (ya levantado) |
| POS | `http://127.0.0.1:8069/pos/ui/2` (config id 2) |
| Login web | `http://127.0.0.1:8069/web/login?db=odoo_pos` |
| KDS | `/kds?station=bar`, `/kds?station=kitchen` |
| Staging | `http://127.0.0.1:8070` (`odoo_pos_staging`, perfil `dev`) |
| Herramienta QA | MCP `playwright` (no hay `npx playwright test`) |

Credenciales: nunca en código. Se usó el usuario `admin` y el NIP de la terminal.
`.env.test` quedó agregado a `.gitignore`; si se automatiza, usar
`QA_USER`, `QA_PASSWORD` y `QA_PIN` como variables de entorno.

## Resumen

| Módulo | Resultado | Fallas corregidas |
|---|---|---|
| `la_recaida_branding` | PASS | 2 |
| `la_recaida_pos_admin` | PASS | 1 |
| `la_recaida_employees` | PASS con observaciones | 1 |
| `la_recaida_kds` | PASS con observaciones | 0 |
| `la_recaida_pos_ops` | PASS con observaciones | 0 |

Verificación automática: `ruff` 0, `ty` 0, `oxlint` 0 errores. Consola del navegador
sin errores propios de la app (los únicos errores vistos fueron por rotar la sesión
al abrir staging en la misma pestaña; no se reproducen en uso normal).

---

## Módulo `la_recaida_branding`

**PASS** (con 2 fallas corregidas)

### Falla 1 — Botones del panel de orden cortados
- **Severidad:** Media
- **Pantalla:** Punto de venta, 1280×800
- **Error:** los botones inferiores mostraban `Cli…`, `S…` y solo iconos. El texto
  no se leía y el cajero no distinguía «Cliente» de «Salón».
- **Causa:** `.control-buttons` no envolvía a 1280 px; la regla de envoltura existía
  solo en `@media (max-width: 1100px)`.
- **Corrección:** `pos_shell.css` — envoltura y `min-width` para las etiquetas.
- **Evidencia:** `qa-product.png` (antes), `qa-product-fixed.png` (después).
- **Comprobado en vivo:** `flex-wrap: wrap`, «Cliente» = 84 px.

### Falla 2 — Tabla de Cuentas más ancha que su panel
- **Severidad:** Alta
- **Pantalla:** Cuentas abiertas, 1280×800
- **Error:** el estado «En curso» y los botones de fila (info, eliminar) quedaban
  detrás del panel derecho; el nombre de la orden se partía en 3 líneas.
- **Causa:** 9 columnas sin `table-layout` fijo; las columnas de contacto (vacías)
  y el cajero robaban ~180 px.
- **Corrección:** `pos_shell.css` — a 1101–1400 px se ocultan contacto y cajero y la
  tabla usa layout fijo.
- **Evidencia:** `qa-tickets2.png` (antes), `qa-tickets-fixed.png` (después).
- **Comprobado en vivo:** la tabla termina en 829 px, ya no pasa del panel.

### Observaciones sin cambio de código
- El carrito de Salón y la carta funcionan; el total con IVA incluido es correcto
  (Caguama $70.00 → impuestos $9.66).

## Módulo `la_recaida_pos_admin`

**PASS** (con 1 falla corregida)

### Falla 3 — «Gaveta: undefined» en la consola
- **Severidad:** Media
- **Pantalla:** Consola de encargado → Resumen → Cierre de turno
- **Error:** la etiqueta mostraba literalmente `Gaveta: undefined` cuando no había
  gaveta abierta.
- **Causa:** `_lr_drawer_data()` devolvía `{}`; un objeto vacío es *truthy* en JS y
  `drawer.employee_name` no existe.
- **Corrección:** `models/pos_config.py` devuelve `False`; además la plantilla
  valida `employee_name` (`static/src/xml/admin_screen.xml`).
- **Comprobado en vivo:** la etiqueta ahora dice `Sin gaveta`.

### Revisado sin fallas
Salón, Carta, Impresión, Cobros, Personal, Reportes, Ajustes, Sistema y Auditoría
cargan sin errores de consola y con datos coherentes (métodos de pago, diarios,
impresoras, respaldo y eventos).

## Módulo `la_recaida_employees`

**PASS con observaciones** (sin cambios de código)

- Personal lista 4 empleados con rol, jornada y acciones. Correcto.
- **Observación Alta (datos):** en producción el usuario `admin` entra con la
  contraseña por defecto `admin`. El README dice que fue cambiada; no es así.
  Cambiarla es decisión del dueño, no se tocó.
- **Observación Alta (datos):** en staging los tres empleados comparten el NIP
  `1111`; al teclearlo aparece el selector de cajero y cualquiera entra. En
  producción el NIP resuelve a un solo empleado. Revisar que ningún NIP se repita.
- **Resuelto (datos):** en staging faltaban capacidades de rol. Se aplicó
  `_lr_backfill_role_presets` por ORM (Administrator y QA UI Auditoria como
  `manager`; Mesero Prueba como `cashier`). Ahora los tres tienen
  `lr_can_take_orders = True`, `lr_can_pay = True` y
  `lr_can_close_session = True`.

## Módulo `la_recaida_kds`

**PASS con observaciones**

- `/kds?station=bar` carga sin errores, con columnas Por preparar / En preparación /
  Listo y botones Empezar, Recall, Imprimir y Cuenta.
- **Observación Media (datos/operación):** la pantalla muestra comandas de ayer
  (por ejemplo «1316 min») porque las cuentas siguen abiertas desde el día anterior.
- **Observación Baja (UI):** el tiempo se muestra siempre en minutos; con más de
  60 min convendría «21 h 56 min».

## Módulo `la_recaida_pos_ops`

**PASS con observaciones**

- Salón, ocupación derivada de órdenes y acciones Cuenta / Bloquear / Se fue
  funcionan; el salvapantallas vuelve al PIN al tocarlo.
- **Observación Media (datos):** hay 20 cuentas abiertas y la sesión
  `La Recaída Bar/00148` lleva abierta desde el 2026-12-11 11:47.
- **Observación Baja (datos):** el salón tiene 6 mesas; el README documenta 7
  (falta la de 1 plaza).
- **Observación Baja (datos):** «Cerveza Media» y «Cubeta 12 Medias» con
  existencia −1 en Inventario.

## Flujos funcionales probados en staging (`odoo_pos_staging`)

Entrada con NIP `246810` (QA UI Auditoria, rol `manager`). Mesa 1, productos
Caguama $70 y Quesadilla $85.

| Flujo | Resultado | Evidencia |
| --- | --- | --- |
| Enviar comanda | **PASS** | Aviso «Comanda enviada a barra y cocina»; mesa pasa a Ocupada $155.00 |
| Cobro en efectivo | **PASS** | «Importe pagado $155.00»; orden `26POS/88-2-000001` en estado `paid` con pago Efectivo 155.00 |
| Cierre de mesa | **PASS** | Mesa 1 vuelve a «Disponible / Libre»; contador «2 de 6 ocupadas» |
| Reembolso en efectivo | **PASS** | Ticket $70 cobrado y reembolsado desde «Cuentas abiertas» → «Revisión» → «Reembolso». Orden `26POS/88-2-000003` con `is_refund=True`, total −70.00, pago Efectivo −70.00 y línea ligada a la original (`refunded_orderline_id`). La orden original queda `paid` con 70.00 y su pago intacto. |
| Cierre de sesión con arqueo | **PASS** | Sesión `La Recaída Bar/00042` cerrada. Esperado en efectivo $925.00, contado $899.50, faltante $25.50 con nota. El extracto registra el faltante en una línea propia «Corrección de efectivo −25.50». |

Sin errores en la consola del navegador durante el recorrido.

### Cierre con arqueo: movimientos

Antes del cierre el extracto tenía la línea 14 (corrección −375.00). Después del
cierre sigue igual y solo se agregaron líneas nuevas:

| Línea | Importe | Concepto |
| --- | --- | --- |
| 14 | −375.00 | Cash correction from La Recaída Bar/00042 (sin cambios) |
| 15 | +995.00 | Pagos en efectivo de la sesión |
| 16 | −70.00 | Reembolso en efectivo |
| 17 | −25.50 | Corrección de efectivo (faltante contado) |

Saldo inicial 375.00; esperado 925.00; contado y registrado 899.50. Ninguna línea
anterior se editó ni se borró: el faltante se asienta como movimiento nuevo.

- **Resuelto (auditoría):** antes el faltante quedaba solo en el asiento
  contable. Ahora `pos.session.close_session_from_ui` registra un evento
  `drawer_difference` con el monto (contado − esperado), el empleado que cerró,
  la sesión, el POS y una nota. No toca movimientos: el asiento lo sigue creando
  el núcleo. Ver «Cierre con diferencia: evento de auditoría» más abajo.
- **Observación Media (operación):** el cierre se bloquea si hay cuentas en
  borrador («No puede cerrar el PdV si aún hay órdenes del día en estado de
  borrador»). Es el comportamiento del núcleo y protege cuentas abiertas; en un
  turno real hay que cobrarlas o anularlas antes de cerrar.

### Arqueo ciego (R16)

| Caso | Resultado | Evidencia |
| --- | --- | --- |
| Servidor, cajero sin `lr_blind_cash_close` | **PASS** | `get_closing_control_data` con el usuario POS compartido y el cajero Mesero Prueba (id 6, `lr_blind_cash_close=False`) devuelve `blind=True` y **sin** `amount`, `opening` ni `payment_amount`. |
| Servidor, encargado con el permiso | **PASS** | QA UI Auditoria (id 122, `lr_blind_cash_close=True`) recibe `amount=300.00`, `opening=300.00` y `payment_amount`. |

- **Falla corregida (Alta):** el servidor entregaba el efectivo esperado a un cajero
  sin `lr_blind_cash_close` cuando el usuario de Odoo estaba ligado a un encargado
  (el caso normal del POS compartido: usuario `admin` → empleado Administrator,
  rol manager). `_lr_actor_employee()` tomaba `res.users.employee_id` e ignoraba al
  cajero que entró con PIN.
- **Corrección:** `models/pos_session.py` agrega `_lr_closing_actor()`: acepta
  `current_cashier_id` solo si ese empleado ya está en `logged_employee_ids` de la
  sesión (prueba de PIN, no se puede suplantar desde el contexto); si no, usa el
  actor anterior. Test de regresión:
  `tests/test_blind_close.py::test_shared_pos_user_keeps_cashier_blind`.
- **Pop-up:** con `blind=True`, `pos_blind_close.js` deja el conteo vacío y
  `pos_blind_close.xml` oculta el esperado, el fondo y la diferencia hasta que se
  teclea un conteo.
- **No verificado en pantalla:** la sesión de Playwright se perdió al reiniciarse el
  equipo y el contenedor `uastasi-odoo20-dev` quedó detenido. Falta abrir el cierre
  en el POS y ver que no se muestre el esperado ni venga el conteo prellenado.
- **Observación Media (operación):** el core solo muestra «Cerrar caja» al rol
  `manager` (`pos_hr`, `canCloseSession`). Un cajero con `lr_can_close_session` no
  puede cerrar la sesión desde el POS; esa capacidad aplica a su gaveta
  `lr.pos.cash.drawer`. Por eso la prueba se hizo con un encargado y el permiso
  apagado.
- Tests `TestBlindCashClose` en una copia de staging: 5 pruebas, 0 fallas.

### Cierre con diferencia: evento de auditoría

Prueba en staging con la sesión `La Recaída Bar/00047`: esperado $300.00,
contado $275.00 (faltante $25.00), cierre con el cajero Mesero Prueba.

| Comprobación | Resultado |
| --- | --- |
| Evento en `lr.audit.event` | **PASS** — `AUD/2026/000205`, tipo `drawer_difference`, monto −25.00, empleado Mesero Prueba, origen `session_close` |
| Nota y detalle | **PASS** — «Cierre de sesión con faltante de efectivo…» y `esperado=300.0 contado=275.0` |
| Movimientos | **PASS** — la línea 18 (−599.50) sigue igual; solo se agregó la línea 19 (−25.00). Saldo final 275.00 |
| Cadena de hash | **PASS** — `_lr_verify` ok, 10 eventos, sin eslabón roto |

- El evento queda como **sin aprobador** (`is_compliant = False`): el cierre no
  pide una segunda firma. El reporte lo marca para revisión del dueño.
- Tests `TestSessionDifferenceAudit`: 3 pruebas, 0 fallas (faltante, sobrante y
  sin diferencia).
- Solo se audita el efectivo. La diferencia de métodos de pago bancarios sigue
  solo en su asiento de corrección.

## No verificado

- Cobro con tarjeta, propina, cambio y pago mixto.
- Comanda impresa y su delta.
- Cancelación de líneas enviadas.
- El pop-up de arqueo ciego en el navegador (solo se confirmó la respuesta del
  servidor y el código del pop-up).
- Cualquier flujo escrito en producción: no se tocó la base real.

## Archivos modificados

- `extra-addons/la_recaida_branding/static/src/css/pos_shell.css`
- `extra-addons/la_recaida_pos_admin/models/pos_config.py`
- `extra-addons/la_recaida_pos_admin/static/src/xml/admin_screen.xml`
- `extra-addons/la_recaida_employees/models/pos_session.py`
- `extra-addons/la_recaida_employees/tests/test_blind_close.py`
- `extra-addons/la_recaida_audit/models/pos_session.py` (nuevo)
- `extra-addons/la_recaida_audit/models/__init__.py`
- `extra-addons/la_recaida_audit/tests/test_session_difference.py` (nuevo)
- `extra-addons/la_recaida_audit/tests/__init__.py`
- `.gitignore` (`.env.test`)

## Nota de despliegue

El CSS y las plantillas ya se ven en el POS (se regeneró el bundle de assets con
ORM). El cambio de Python (`pos_config.py`) ya está activo: se reinició Odoo con
permiso del dueño y la consola muestra «Sin gaveta» sin `undefined`. El reinicio
cierra la sesión del POS en cada tablet; hay que teclear el NIP otra vez.
