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

- Rail lateral de 7 modulos (Mesas, Comandas, Carta, Impresion, Caja,
  Inventario, Personal), colapsado a 76 px y expandible a 210 px; incluye
  logo, indicador de terminal en linea, operador actual y bloqueo por PIN.
- Barra superior de 52 px con titulo de pantalla, ocupacion del salon,
  buscador de productos, cajero y menu.
- **Mesas**: cuadricula de 3 columnas con numero, estado, total y tiempo de
  la orden. Tocar una mesa abre su comanda (la navegacion nativa de Odoo se
  mantiene).
- **Carta / Comandas**: productos en 3 columnas con precio en Geist Mono,
  pestanas de categoria con "Todo" activo y panel de orden al 36% a la
  derecha, con cabecera Mesa/Orden, lineas, total, teclado y boton de pago
  ambar.
- **Caja** abre el cobro nativo del POS. **Impresion**, **Inventario** y
  **Personal** muestran sus datos dentro del mismo POS (ruta
  `/pos/ui/<config>/module/<modulo>`): impresoras KDS, existencias por
  ubicacion y personal de la compania, con buscador y boton de actualizar.
  Ya no abren el backend en otra pestana; las rutas `/odoo/lr-impresion`,
  `/odoo/lr-inventario` y `/odoo/lr-personal` siguen existiendo como enlaces
  directos al backend.
- Pendiente para una siguiente iteracion: panel derecho de detalle de mesa
  del mockup (hoy la mesa se abre directamente con un toque).
- Tras cambiar CSS/JS/XML, Odoo regenera el bundle al recargar. Si hiciera
  falta forzarlo:
  `docker exec uastasi-odoo20-db psql -U odoo -d odoo_pos -c "DELETE FROM ir_attachment WHERE name LIKE 'point_of_sale.assets_prod%';" && docker compose restart odoo`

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
  - Muestra las lineas enviadas a estacion (`kds_sent_at`); **al cobrar la orden
    sus lineas pasan a "done" automaticamente** (el tablero no queda con
    comandas viejas de ordenes ya pagadas). Hay recall manual (volver a "new").
  - Las comandas se agrupan por orden; cada tarjeta tiene **Imprimir**
    (ticket 80 mm en `/kds/ticket`) y **Cuenta** (`/kds/cuenta`). Todo el
    contenido (producto, nota, mesa) se escapa contra XSS, en servidor y en
    el tablero web.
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
