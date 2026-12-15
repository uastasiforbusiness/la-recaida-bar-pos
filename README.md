![CI](https://github.com/uastasiforbusiness/la-recaida-bar-pos/actions/workflows/ci.yml/badge.svg)

# Odoo 20.0 Community + Punto de Venta (Docker)

Stack local de Odoo 20.0 Community con PostgreSQL 16 y el modulo
`point_of_sale` (Punto de Venta).

## Arquitectura

| Servicio | Imagen | Puerto host |
|---|---|---|
| `odoo` | `odoo:20.0` | `127.0.0.1:8069` (HTTP solo local, diagnóstico) |
| `proxy` | `nginx:alpine` | `0.0.0.0:8443` (HTTPS con certificado autofirmado) |
| `db`   | `postgres:16` | solo red interna (no publicado) |

Volumenes persistentes:

- `odoo-db-data` -> `/var/lib/postgresql/data`
- `odoo-web-data` -> `/var/lib/odoo`

Addons propios: `./extra-addons` -> `/mnt/extra-addons`.

## Puesta en marcha

```bash
./setup.sh              # genera .env y config/odoo.conf (idempotente)
docker compose up -d    # levanta db + odoo
docker compose ps
docker compose logs -f odoo
```

Acceso: <http://localhost:8069>

## Acceso desde la red local (tablets del bar)

La máquina servidor tiene la IP de LAN `192.168.1.3` (hostname `LaRecaidaBar`).
Cualquier dispositivo en la misma red (tablets, laptops) puede abrir el POS:

- **Recomendado (HTTPS):** `https://192.168.1.3:8443/pos/ui/2`
  - Proxy `nginx` en el puerto **8443** termina TLS y reenvía a Odoo
    (`config/nginx/nginx.conf`), con soporte de WebSocket para el realtime.
  - Certificado **autofirmado** en `config/nginx/certs/` con SAN
    `LaRecaidaBar`, `localhost`, `127.0.0.1` y `192.168.1.3`.
    En cada tablet, al entrar la primera vez, hay que **aceptar el certificado**.
  - Para un dominio real con Let's Encrypt basta cambiar los certificados
    por los del dominio y ajustar el `server_name`.
- **HTTP solo local:** `http://127.0.0.1:8069/pos/ui/2` (diagnóstico en el
  servidor; **no** está publicado a la LAN).

Odoo corre con `proxy_mode = True` (`config/odoo.conf`), así que los enlaces
que genera ya salen con `https://…:8443` cuando se entra por el proxy.

## Base configurada: La Recaída Bar

La base **`odoo_pos`** ya tiene el POS de restaurante-bar **La Recaída Bar**
(configuracion POS real: **id 2**):

- Login web: <http://localhost:8069/web/login?db=odoo_pos>
- POS directo: <http://localhost:8069/pos/web?config_id=2>
- Menu: **Punto de Venta** > **Nueva sesion** (configuracion "La Recaída Bar", id 2)

Contenido configurado (verificado en la base):

- Modulos operativos instalados: `point_of_sale`, `pos_restaurant`, `stock`,
  `pos_hr` (empleados con PIN en POS) y `auditlog` (OCA, auditoria sobre
  `pos.order`, `pos.session` y `product.template`).
- Empleado de prueba: usuario `mesero` (empleado "Mesero Prueba") con PIN
  configurado; `module_pos_hr` activo en la config POS id 2.

- Empresa renombrada a **La Recaída Bar** con logo propio.
- Una sola configuracion POS activa (`La Recaída Bar`, id 2, modo restaurante)
  con salon **Salón Principal** y **7 mesas** (6 de 4 plazas + 1 de 1 plaza).
- Carta completa (23 productos activos en POS, precios con IVA incluido):
  - **Cervezas** (8), **Medios Litros** (5 a $95) y **Litros** (5 a $180).
  - **Alimentos** (5): Alitas $145, Hamburguesa $165, Quesadilla $85,
    Salmón $260, T-Bone $320.
  Las 4 categorias estan incluidas en el filtro de la config POS (id 2).
- Metodos de pago: Efectivo (cash) y Tarjeta (bank); otros metodos archivados.
- Impuestos incluidos en el precio (`iface_tax_included = total`).
- Secuencia de dispositivo POS creada (`pos.device`, prefijo `POS/`).
- Los datos demo (tiendas, productos, sesiones) quedaron **archivados**, no
  borrados, para conservar el historial.
- Modulo propio `extra-addons/la_recaida_branding`: quita el logo de Odoo de la
  barra superior, oculta el titulo de la pantalla de apertura y pone el logo de
  La Recaída como marca de agua centrada en el POS.

Comandos utiles:

```bash
docker compose ps                              # estado de contenedores
docker compose logs -f odoo                    # logs de Odoo
docker exec uastasi-odoo20-db psql -U odoo -d odoo_pos -c "SELECT ..."
./setup.sh                                     # regenera .env/config (idempotente)
docker compose run --rm -T -e CONFIRM_DESTRUCTIVE=1 odoo odoo shell -d odoo_pos --no-http < scripts/la_recaida_setup.py
```

Reaplicar la configuracion del bar. El script reescribe empresa, catalogo,
sesiones y configuracion POS: primero mira el alcance con `DRY_RUN=1` y luego
confirma con `CONFIRM_DESTRUCTIVE=1`. El logo es opcional:

```bash
docker compose run --rm -T -e DRY_RUN=1 \
  odoo odoo shell -d odoo_pos --no-http < scripts/la_recaida_setup.py

docker compose run --rm -T -e CONFIRM_DESTRUCTIVE=1 \
  -v /ruta/al/logo.jpg:/tmp/la-recaida-logo.jpg:ro \
  odoo odoo shell -d odoo_pos --no-http < scripts/la_recaida_setup.py
```

## Estado tras Fase 4 (flujo operativo verificado)

- Flujo POS probado de punta a punta en `odoo_pos` (config id 2): apertura de
  sesion, orden con bebidas + alimentos, pago mixto (Efectivo + Tarjeta) y
  cierre/arqueo de sesion. Ordenes y sesiones de prueba quedaron cerradas.
- `stock` instalado (sin movimientos aun: los productos POS son `consu` sin
  rastreo de stock). `auditlog` registra create/write de `pos.order`,
  `pos.session` y `product.template`.
- Correccion aplicada: `journal_id` y `closing_journal_id` de la config POS
  apuntan al journal de venta (`INV`, type=sale), requerido por Odoo 20.
- Respaldos `pg_dump` en `/tmp/odoo_pos_backup_*.dump`.

La contrasena maestra para crear/borrar bases esta en `.env`
(`ODOO_MASTER_PASSWORD`). No es la contrasena del usuario `admin`, que ya
fue cambiada por defecto y debe mantenerse fuera del repositorio.

## Interfaz (Fase UI)

- Referencias de diseno: `docs/ui-reference/` (login, PIN) y
  `docs/ui-reference/stitch/` (design system completo: mesas, carta,
  comandas, caja, inventario, personal, impresion).
- Paleta: fondo `#0A0A0A`, superficies `#121212/#161616/#1E1E1E`,
  ambar `#E59A24` (acciones), arena `#DFC498` (precios), lineas
  `rgba(255,255,255,0.07)`, texto `#FAFAFA` / `#8E8E93`.
- Implementado en `la_recaida_branding`:
  - `static/src/css/login.css` — login web oscuro.
  - `static/src/css/branding.css` — base oscura del POS (barra, mesas,
    carta, orden, cobro, ordenes, dialogos) + pantalla de NIP.
  - `static/src/css/pos_shell.css` — shell del design system Stitch.
  - `static/src/js/login_pin.js` — boton tactil de desbloqueo por NIP.
  - `static/src/js/pos_sidebar.js` / `pos_shell.js` y
    `static/src/xml/pos_shell.xml` — rail de modulos, titulo de pantalla,
    cabecera de orden y tarjetas de mesa.
- Fuentes empaquetadas localmente (`static/src/fonts/`, `fonts.css`):
  Plus Jakarta Sans, Geist y Geist Mono.

### Shell del POS (adaptacion del diseno Stitch)

- Rail lateral de 6 módulos (Punto de venta, Cuentas, Carta y precios,
  Inventario, Personal y Configuración), colapsado a 76 px y expandible a
  210 px; incluye logo, indicador de terminal en línea, operador actual y
  bloqueo por PIN.
- Barra superior de 52 px con titulo de pantalla, ocupacion del salon,
  buscador de productos, cajero y menu.
- **Mesas**: cuadricula de 3 columnas con numero, estado, total y tiempo de
  la orden. Tocar una mesa abre su comanda (la navegacion nativa de Odoo se
  mantiene).
- **Carta / Comandas**: productos en 3 columnas con precio en Geist Mono,
  pestanas de categoria con "Todo" activo y panel de orden al 36% a la
  derecha, con cabecera Mesa/Orden, lineas, total, teclado y boton de pago
  ambar.
- **Cuentas** abre la lista de cuentas abiertas del POS. **Inventario** y
  **Personal** muestran sus datos dentro del mismo POS (ruta
  `/pos/ui/<config>/module/<modulo>`): existencias por ubicacion y personal
  de la compania, con buscador y boton de actualizar. **Configuración** abre
  la consola del encargado. Ya no abren el backend en otra pestana; las rutas
  `/odoo/lr-inventario` y `/odoo/lr-personal` siguen existiendo como enlaces
  directos al backend.
- Pendiente para una siguiente iteracion: panel derecho de detalle de mesa
  del mockup (hoy la mesa se abre directamente con un toque).
- Tras cambiar CSS/JS/XML, Odoo regenera el bundle al recargar. Si hiciera
  falta forzarlo, borra los adjuntos de assets por ORM (nunca con `psql`):
  ```bash
  docker compose exec -T odoo odoo shell -d odoo_pos --no-http <<'PY'
  env["ir.attachment"].search([("name", "like", "point_of_sale.assets_prod%")]).unlink()
  env.cr.commit()
  PY
  docker compose restart odoo
  ```

## Centro de control de configuracion

El modulo propio `la_recaida_pos_config` instala un panel unico en
**Punto de Venta > Configuracion La Recaida**. Reune ocho secciones: general,
salon, carta, comandas e impresion, cobros, usuarios, apariencia y operacion.
El selector superior elige la configuracion POS (en esta base, id 2).

- No duplica datos: usa campos `related` de `res.config.settings` sobre
  `pos.config`. Solo anade `lr_theme` (oscuro/claro) y `lr_floor_view`
  (tarjetas/cuadricula), que el shell del POS lee al iniciar sesion.
- **Exportar/Importar JSON** respalda `pos.config`, impresoras KDS, estaciones
  de categoria y parametros `la_recaida.*`. La importacion valida el formato
  y aplica solo campos conocidos.
- **Checklist de apertura** (impresoras, venta de prueba, PINs, informes) se
  guarda por POS en `ir.config_parameter`.
- Permisos: administradores y el grupo `group_lr_config_manager` editan;
  `group_lr_config_viewer` solo lee.
- Investigacion y decision de diseno: `docs/investigacion-modulo-configuracion.md`.
  Detalles del modulo: `extra-addons/la_recaida_pos_config/README.md`.

## Auditoría y reportes

El modulo propio `la_recaida_audit` (instalado en `odoo_pos`) responde por turno
quién hizo qué, con qué autorización y qué no cuadra. Vive en el backend y en
la consola del encargado; no interviene en el cobro.

- **Evento inmutable** `lr.audit.event`: append-only, con cadena SHA-256 por
  compañía, motivo tipificado, solicitante, aprobador, sesión, cuenta, mesa e
  importe. Nadie lo edita ni lo borra, tampoco con `sudo`; la retención mínima
  es de 5 años. El catálogo (`lr.audit.kind` y `lr.audit.reason`) es dato, no
  código, y se edita en el menú.
- **Captura automática**: operaciones ya existentes de `lr.pos.operation`
  (anulaciones, descuentos, reembolsos, divisiones, traspasos, reaperturas),
  diferencia de caja al cerrar gaveta, edición o borrado de propina después
  del cobro, y PIN incorrecto (login y autorizaciones). El PIN nunca se guarda.
  Un void sobre una cuenta ya cobrada se registra como `void_after_payment`.
- **Reportes**: menú **Punto de Venta > Auditoría La Recaída** con eventos,
  excepciones, anulaciones post-cobro, tasa por mesero (pivote), arqueo,
  propinas, formas de pago, ventas por empleado y hora, PMIX, KDS, sesiones y
  bitácora técnica de `auditlog`. **Mermas y consumo** muestra `lr.waste`
  (por motivo, producto y origen) y `lr.consume.event` (por tipo y estación),
  en solo lectura. El **Resumen de auditoría** exporta PDF/CSV por periodo con
  umbrales de voids y cortesías.
- **Dashboards por rol**: **Dashboard del dueño** (mes de la compañía: venta,
  propinas, voids, cortesías, caja, mermas, consumos, aprobaciones y
  revisiones) y **Dashboard del encargado** (día de operación: excepciones,
  pendientes y equipo). El menú del dueño exige gestión; el del encargado,
  lectura. El RPC `lr.audit.dashboard` revalida el rol en el servidor.
- **Revisión diaria**: `lr.audit.review` arma un checklist con las excepciones
  del día; cada línea se marca revisada o se justifica y se confirma con
  usuario, empleado y hora. Un cron (11:00 UTC, madrugada en México) crea la
  revisión del día anterior para cada POS con `lr_audit_review_required`
  activo, sin duplicarla; se puede recalcular con **Cargar excepciones** si
  entró algo tarde. No bloquea el cobro ni el cierre de caja.
- **Panel en el POS**: pestaña **Auditoría** en la consola del encargado, de
  solo lectura, con periodo Hoy/Semana/Mes, KPIs, últimos 60 eventos y
  excepciones por empleado (`pos.config.lr_audit_panel`).
- **Evidencia**: `lr.audit.pack` genera un ZIP con `eventos.csv`, manifiesto,
  cadena de hashes y SHA-256; **Verificar cadena** recalcula el periodo y marca
  `failed` si algo no cuadra. Es lo que se entrega a un auditor externo.
- **Verificar el paquete fuera de Odoo**: descarga el ZIP y compara su SHA-256 con el campo
  **SHA-256 del ZIP** del paquete; después valida el conteo y la cadena de hashes del CSV:
  ```bash
sha256sum EVI-2026-0001.zip
unzip -o EVI-2026-0001.zip -d evidencia
python3 - <<'PY'
import csv, json, pathlib, sys

base = pathlib.Path("evidencia")
manifest = json.loads((base / "manifiesto.json").read_text(encoding="utf-8"))
rows = list(csv.DictReader(
    (base / "eventos.csv").open(encoding="utf-8-sig"), delimiter=";"
))
previous = manifest["genesis"]
for row in rows:
    if row["Hash previo"] != previous:
        sys.exit(f"Cadena rota en {row['Evento']}")
    previous = row["Hash"]
if len(rows) != manifest["events"] or previous != manifest["head_hash"]:
    sys.exit("No coincide con el manifiesto")
print(f"OK: {len(rows)} eventos, cabeza {previous[:16]}…")
PY
  ```
  Eso comprueba integridad del ZIP, número de eventos y eslabonado. El hash canónico de cada
  evento incluye campos que no viajan en el CSV, así que la verificación completa se hace en
  Odoo con **Verificar cadena**; si el CSV no coincide con la base, el paquete queda `failed`.
- **Configuración**: pestaña **Auditoría** en `pos.config` y bloque 9 de
  Ajustes > La Recaída (`lr_audit_void_max_pct`, `lr_audit_comp_max_pct`,
  `lr_audit_review_required`, `lr_audit_retention_years`). Los umbrales solo
  alertan: nunca bloquean cobro, anulación ni cierre.
- **Permisos**: `group_lr_audit_viewer` (encargado, implicado por
  `group_pos_manager`), `group_lr_audit_manager` (dueño/gerente) y
  `group_lr_audit_external` (contador, solo lectura, sin caja).
- **Verificación**: 28 tests Odoo (inmutabilidad, cadena de hash, paquete,
  reportes, panel, PIN, retención, checklist diario y dashboards por rol).
  ```bash
docker compose exec -T odoo sh -c 'odoo -d odoo_pos -u la_recaida_audit \
  --test-tags /la_recaida_audit --stop-after-init --no-http'
  ```
  Antes de actualizar, para evitar bloqueos, detener Odoo y correr el mismo
  comando con `docker compose run --rm --no-deps`.
- **Documentación**: investigación de industria y comunidad en
  `docs/investigacion-auditoria-reportes.md`; UI y configuración en
  `docs/investigacion-auditoria-ui.md`; diseño en
  `BLUEPRINT_AUDITORIA_REPORTES_LA_RECAIDA.md`.

## Desarrollo

- Ejecuta los checks documentados en [CONTRIBUTING.md](CONTRIBUTING.md).
- Los cambios pasan CI en cada push y pull request contra `main`.

## Modulos comunitarios y ecosistema Odoo 20.0

Estado real del ecosistema (verificado en GitHub/OCA, dic-2026):

- OCA/pos rama 20.0: solo `pos_config_logo` (el resto sigue en 19.0).
- OCA/web 20.0: `web_dark_mode` y `web_responsive` **instalados** (tema oscuro
  del backend y UI adaptable a tablet). `web_dark_mode` se activa por usuario
  (menu de usuario); se activo para `admin`.
- OCA/server-tools 20.0: `auto_backup` **descargado pero no instalado**
  (requiere `packaging` y `paramiko` ausentes en la imagen odoo:20.0).
- OCA/hr-attendance 20.0: solo `hr_attendance_rfid`; nativo `hr_attendance`
  **instalado** (personal/turnos basicos).
- Kitchen Display (KDS): **no existe gratis para 20.0**, por lo que se desarrollo
  `la_recaida_kds` (propio, sin costo):
  - Pantalla web `/kds?station=bar` y `/kds?station=kitchen` con 3 columnas
    (Por preparar / En preparacion / Listo), reloj, contador y auto-refresco 5 s.
  - Estacion por categoria POS (`pos.category.kds_station`: bar/kitchen).
  - Estados en `pos.order.line` (`kds_state`): new -> preparing -> ready -> done.
  - Muestra las lineas enviadas a estacion (`kds_sent_at`). El cobro **no**
    las marca entregadas: barra/cocina confirman con el tablero
    (new -> preparing -> ready -> done) y hay recall manual (volver a "new").
  - Las comandas se agrupan por mesa y curso (en cuentas sin mesa, por
    orden); cada tarjeta tiene **Imprimir** (ticket 80 mm en `/kds/ticket`)
    y **Cuenta** (`/kds/cuenta`). Todo el contenido (producto, nota, mesa)
    se escapa contra XSS, en servidor y en el tablero web.
  - Rutas RPC usan `type="jsonrpc"`; los ids recibidos se validan (sin 500).
  - La pagina KDS usa las fuentes locales (`fonts.css`), no Google Fonts.
  - Impresion directa opcional por Ethernet ESC/POS: modelo `kds.printer`
    (IP, puerto 9100, estacion y auto-impresion) en
    Punto de Venta > Barra y Cocina > Impresoras. Reglas de acceso en
    `security/ir.access.csv`. El ticket fija codepage PC437 (`ESC t 0`) y
    envuelve el texto a 48 columnas (24 en negrita) para que no se corte.
  - Menu: Punto de Venta > Barra y Cocina > KDS Barra / KDS Cocina.
- Impresion de comandas: gratis con el navegador (Ctrl+P) o impresora del sistema;
  `printer` viene en el core de Odoo 20. Opciones comerciales 20.0 en Odoo Apps Store:
  CodeTrade KOT ($100), POS Kitchen Display ($249), abichinger KDS ($164.74),
  Aerya ($54.95), BrowseInfo ($16.49), Cybrosys POS Kitchen Screen (gratis, pero
  rama 18.0).

## Crear otra base de datos e instalar el POS

1. El gestor está desactivado por seguridad (`list_db = False`). Para crear
   una base temporalmente:
   ```bash
   ODOO_LIST_DB=True ./setup.sh && docker compose up -d odoo
   ```
2. Abre <http://127.0.0.1:8069/web/database/manager> y pulsa **Create Database**.
3. Rellena:
   - **Master Password**: el valor de `ODOO_MASTER_PASSWORD` en `.env`.
   - **Database Name**: por ejemplo `odoo_pos`.
   - **Email** y **Password**: credenciales del usuario administrador de esa base.
   - Idioma: Espanol.
4. Al terminar, abre el menu de aplicaciones e instala **Punto de Venta**
   (o instala desde **Apps** buscando `point_of_sale`).

Tambien puedes inicializar por linea de comandos (sin interfaz). En Odoo 20
los datos demo solo se cargan si pasas `--with-demo`:

```bash
docker compose run --rm odoo odoo -d odoo_pos2 -i point_of_sale --with-demo --stop-after-init
```

## Operacion

```bash
docker compose logs -f odoo     # ver logs
docker compose logs -f db       # ver logs de PostgreSQL
docker compose restart odoo     # reiniciar Odoo
docker compose stop             # detener (conserva volumenes)
docker compose start            # volver a arrancar
docker compose down             # eliminar contenedores (conserva volumenes)
```

Para borrar tambien los datos (irreversible):

```bash
docker compose down -v
```

## Seguridad local

- HTTP `127.0.0.1:8069` solo para diagnóstico local; no se publica a la LAN.
- El POS para tablets va por **HTTPS 8443** (proxy nginx con certificado
  autofirmado). Deja el firewall permitiendo solo 8443 desde la LAN.
- `list_db = False` bloquea el listado/gestión de bases desde el navegador.
- `.env` contiene los secretos y esta en `.gitignore`. `config/odoo.conf`
  ya no guarda `db_password` ni `admin_passwd`: la contrasena de PostgreSQL
  llega por `PASSWORD` y la maestra se inyecta en un `/tmp/odoo.conf` con
  permisos 600 desde `config/odoo-entrypoint.sh`.
- Los certificados autofirmados de `config/nginx/certs/` tambien quedan
  fuera del repositorio.
- `admin_passwd` se genera aleatorio desde `ODOO_MASTER_PASSWORD` en `.env`
  (no es `admin`). No es la contrasena del usuario `admin` de la base.
