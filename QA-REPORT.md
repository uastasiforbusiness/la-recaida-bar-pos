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
| `la_recaida_employees` | PASS con observaciones | 0 |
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

Sin errores en la consola del navegador durante el recorrido.

## No verificado

- Cobro con tarjeta, propina, cambio y pago mixto.
- Comanda impresa y su delta.
- Reembolso, cancelación y cierre de sesión con arqueo.
- Cualquier flujo escrito en producción: no se tocó la base real.

## Archivos modificados

- `extra-addons/la_recaida_branding/static/src/css/pos_shell.css`
- `extra-addons/la_recaida_pos_admin/models/pos_config.py`
- `extra-addons/la_recaida_pos_admin/static/src/xml/admin_screen.xml`
- `.gitignore` (`.env.test`)

## Nota de despliegue

El CSS y las plantillas ya se ven en el POS (se regeneró el bundle de assets con
ORM). El cambio de Python (`pos_config.py`) ya está activo: se reinició Odoo con
permiso del dueño y la consola muestra «Sin gaveta» sin `undefined`. El reinicio
cierra la sesión del POS en cada tablet; hay que teclear el NIP otra vez.
