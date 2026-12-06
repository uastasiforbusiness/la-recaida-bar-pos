# Odoo 20.0 Community + Punto de Venta (Docker)

Stack local de Odoo 20.0 Community con PostgreSQL 16 y el modulo
`point_of_sale` (Punto de Venta).

## Arquitectura

| Servicio | Imagen | Puerto host |
|---|---|---|
| `odoo` | `odoo:20.0` | `127.0.0.1:8069` |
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
docker compose run --rm -T odoo odoo shell -d odoo_pos --no-http < scripts/la_recaida_setup.py
```

Reaplicar la configuracion del bar (idempotente, con logo opcional montado en /tmp):

```bash
docker compose run --rm -T \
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
  - `static/src/css/branding.css` — POS completo (barra, mesas, carta,
    orden, cobro, ordenes, dialogos) + pantalla de NIP.
  - `static/src/js/login_pin.js` — boton tactil de desbloqueo por NIP.
- Fuentes empaquetadas localmente (`static/src/fonts/`, `fonts.css`):
  Plus Jakarta Sans, Geist y Geist Mono.
- Layout: carta a la izquierda (64%) y panel de orden a la derecha (36%),
  como en la maqueta; navegacion nativa de Odoo (Mesas/Caja/Ordenes) en la
  barra superior en lugar del rail de 7 modulos del diseno.
- Tras cambiar CSS/JS hay que regenerar assets, p. ej.:
  `docker exec uastasi-odoo20-db psql -U odoo -d odoo_pos -c "DELETE FROM ir_attachment WHERE name LIKE '%_assets_pos%';" && docker compose restart odoo`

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
  - Solo muestra comandas enviadas (`pos.order.nb_print > 0`) o cobradas.
  - Menu: Punto de Venta > Barra y Cocina > KDS Barra / KDS Cocina.
- Impresion de comandas: gratis con el navegador (Ctrl+P) o impresora del sistema;
  `printer` viene en el core de Odoo 20. Opciones comerciales 20.0 en Odoo Apps Store:
  CodeTrade KOT ($100), POS Kitchen Display ($249), abichinger KDS ($164.74),
  Aerya ($54.95), BrowseInfo ($16.49), Cybrosys POS Kitchen Screen (gratis, pero
  rama 18.0).

## Crear otra base de datos e instalar el POS

1. Abre <http://localhost:8069/web/database/manager>.
2. Pulsa **Create Database**.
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

- El puerto 8069 se publica solo en `127.0.0.1`. Para exponerlo en la red
  local cambia en `docker-compose.yml` a `"0.0.0.0:8069:8069"` y usa
  firewall/HTTPS.
- `.env` y `config/odoo.conf` contienen secretos y estan en `.gitignore`.
- `admin_passwd` es la contrasena maestra de gestion de bases de datos;
  no es la contrasena del usuario `admin`.
