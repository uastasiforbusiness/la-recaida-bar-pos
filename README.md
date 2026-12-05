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

La base **`odoo_pos`** ya tiene el POS de restaurante-bar **La Recaída Bar**:

- Login web: <http://localhost:8069/web/login?db=odoo_pos>
- Usuario: `admin` / Contrasena: `admin` (**cambiala en Ajustes > Usuarios**)
- POS directo: <http://localhost:8069/pos/web?config_id=7>
- Menu: **Punto de Venta** > **Nueva sesion** (configuracion "La Recaída Bar")

Contenido configurado:

- Empresa renombrada a **La Recaída Bar** con logo propio.
- Una sola configuracion POS activa (`La Recaída Bar`, id 7, modo restaurante)
  con salon **Salón Principal** y 6 mesas.
- Menu de bebidas (18 productos): Cervezas, Medios Litros y Litros.
  La categoria **Alimentos** esta creada y vacia (pendiente menu de comida).
- Metodos de pago: Efectivo y Tarjeta.
- Los datos demo (tiendas, productos, sesiones) quedaron **archivados**, no
  borrados, para conservar el historial.
- Modulo propio `extra-addons/la_recaida_branding`: quita el logo de Odoo de la
  barra superior, oculta el titulo de la pantalla de apertura y pone el logo de
  La Recaída como marca de agua centrada en el POS.

Reaplicar la configuracion del bar (idempotente):

```bash
docker compose run --rm -T \
  -v /ruta/al/logo.jpg:/tmp/la-recaida-logo.jpg:ro \
  odoo odoo shell -d odoo_pos --no-http < scripts/la_recaida_setup.py
```

La contrasena maestra para crear/borrar bases esta en `.env`
(`ODOO_MASTER_PASSWORD`). No es la contrasena del usuario `admin`.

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
