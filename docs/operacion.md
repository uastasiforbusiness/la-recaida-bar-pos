# Operación y despliegue

Crons, datos, hooks, orden de carga, contenedores y scripts **según el código** del repo. La
topología de módulos y dependencias está en `arquitectura.md`; las rutas HTTP en `rpc.md`.

Rutas abreviadas: `audit/data/...` = `extra-addons/la_recaida_audit/data/...`.

## 1. Crons propios

Ocho crons declarados en XML:

| Cron | Código | Frecuencia | Archivo |
|---|---|---|---|
| Auditoría: revisión diaria de excepciones | `model._cron_generate_reviews()` | 1 día | `audit/data/ir_cron_data.xml:4-12` |
| Auditoría: escaneo de cola y offline | `model._lr_audit_scan_offline()` | 1 hora | `audit/data/ir_cron_data.xml:14-22` |
| Auditoría: entrega programada del resumen | `model._cron_send_delivery()` | 1 día | `audit/data/ir_cron_data.xml:24-32` |
| 86 automático | `model._cron_lr_auto_86()` | 5 minutos | `inventory/data/ir_cron_data.xml:3-10` |
| Reintentar consumo de inventario | `model._lr_cron_retry(limit=50)` | 5 minutos | `inventory/data/ir_cron_data.xml:12-20` |
| Archivar eventos de consumo | `model._lr_cron_archive(days=180)` | 1 mes | `inventory/data/ir_cron_data.xml:22-30` |
| Reintentar comandas pendientes (KDS) | `model._cron_retry()` | 1 minuto | `kds/data/ir_cron_data.xml:3-11` |
| Purgar avisos del POS | `model._cron_purge_notices()` | 1 día | `pos_ops/data/notice_data.xml:3-11` |

Los crons son reintentos y mantenimiento: el cobro no depende de ellos. El consumo de inventario
que falla queda en `error` y el cron lo reintenta; la impresión pendiente se reintenta con backoff
(ver `invariantes.md` §I13–I15).

## 2. Datos maestros (`data/`)

| Módulo | Archivo | Contenido |
|---|---|---|
| `audit` | `data/ir_sequence_data.xml` | Secuencias de evento, revisión y paquete |
| `audit` | `data/lr_audit_kind_data.xml` | Tipos de evento (`void`, `void_after_payment`, `line_deleted_sent`, …) |
| `audit` | `data/lr_audit_reason_data.xml` | Motivos tipificados |
| `employees` | `data/lr_overtime_thresholds.xml` | Umbrales de horas extra 2026–2030 |
| `inventory` | `data/ir_sequence_data.xml` | Secuencias de consumo, merma y conteo |
| `inventory` | `data/stock_location_data.xml` | Ubicación "Consumo La Recaída" |
| `inventory`, `pos_admin` | `data/auditlog_rules.xml` | Reglas de auditoría del POS |
| `pos_standard` | `data/lr_pos_standard_data.xml` | Estándar por defecto |

Los catálogos de auditoría son datos semilla: `lr.audit.kind` y `lr.audit.reason` se administran
desde el backend (menú Catálogos) y el evento referencia filas por `code`.

## 3. Hooks

Cuatro `post_init_hook`, todos en `hooks.py` del módulo:

| Módulo | Qué hace | Código |
|---|---|---|
| `employees` | Aplica el preset de capacidades a empleados ya asignados a un rol POS | `employees/hooks.py:6-15` |
| `inventory` | Deja las secuencias del piloto sin compañía (compartidas) | `inventory/hooks.py:4-10` |
| `pos_admin` | Enlaza reglas de auditoría al instalar; en updates corre el `<function>` del XML | `pos_admin/hooks.py:6-7` |
| `pos_standard` | Asigna el estándar por defecto a los POS que aún no tienen | `pos_standard/hooks.py:6-13` |

Un hook solo corre al instalar; tras un `-u` no se re-ejecuta. Los scripts de §6 cubren ese hueco
(por ejemplo `backfill_employee_caps.py`).

## 4. Orden de carga

1. **Módulos por `depends`**: Odoo carga en orden topológico del grafo (profundidad máxima 9; grafo completo en `arquitectura.md` §3). Un módulo nunca se carga antes que sus dependencias.
2. **Dentro de cada módulo, el orden de `data` del manifest**: primero seguridad (`security/*.xml`, `ir.access.csv`), luego `data/`, luego `views/`. Ejemplos: `audit/__manifest__.py:20-28`, `inventory/__manifest__.py:14-22`, `kds/__manifest__.py:9-16`.
3. **Assets**: se agregan al bundle cuando se compila el frontend (`point_of_sale._assets_pos`, `web.assets_backend/frontend/tests`), no en el orden del manifest; el orden efectivo es el del bundle final.
4. **Migraciones**: los `migrations/` y `upgrades/` corren durante `-u`, antes o después de cargar el módulo según la carpeta (`pre-`/`post-`).

### 4.1 Migraciones y upgrades versionados

| Módulo | Versión | Tipo | Archivo |
|---|---|---|---|
| `inventory` | `20.0.1.1.0` | migración | `inventory/migrations/20.0.1.1.0/post-global-sequences.py` |
| `pos_ops` | `20.0.1.5.0` | migración | `pos_ops/migrations/20.0.1.5.0/backfill_opened_at.py` |
| `pos_ops` | `20.0.2.0.2` | migración | `pos_ops/migrations/20.0.2.0.2/backfill_approvers.py` |
| `cash` | `20.0.3.0.0` | upgrade | `cash/upgrades/20.0.3.0.0/pre-migration.py` |
| `employees` | `20.0.3.0.0` | upgrade | `employees/upgrades/20.0.3.0.0/post-migration.py` |
| `employees` | `20.0.3.1.0` | upgrade | `employees/upgrades/20.0.3.1.0/pre-migration.py` |
| `inventory` | `20.0.3.0.0` | upgrade | `inventory/upgrades/20.0.3.0.0/pre-migration.py` |

## 5. Despliegue (`docker-compose.yml`)

Stack `uastasi-odoo20-pos` con cinco servicios:

| Servicio | Imagen | Puertos | Rol | Líneas |
|---|---|---|---|---|
| `db` | `postgres:16` | interno | Base `postgres`, volumen `odoo-db-data` | `:4-24` |
| `odoo` | `odoo:20.0` | `127.0.0.1:8069` | Producción (`odoo_pos`), `/dev/usb/lp0`, grupo `lp` | `:26-82` |
| `odoo-dev` | `odoo:20.0` | `127.0.0.1:8070` | Staging (`odoo_pos_staging`), perfil `dev`, `--dev=all`, sin crons | `:89-126` |
| `proxy` | `nginx:alpine` | `0.0.0.0:8443` | TLS hacia `odoo:8069` | `:131-148` |
| `virtual-printers` | `odoo:20.0` + script | `9100-9103` | Emuladores: panel, Barra, Cocina, Caja ePOS | `:151-181` |

Volúmenes: `odoo-db-data`, `odoo-web-data`, `virtual-printer-data` y la red `odoo-net`
(`docker-compose.yml:183-192`).

Detalles operativos:

- El `odoo` de producción solo publica HTTP en loopback; las tablets entran por HTTPS en `8443` (`docker-compose.yml:35-39`, `config/nginx/nginx.conf:6-19`).
- El entrypoint copia `odoo.conf` a `/tmp` con permisos `600`, añade `admin_passwd` desde el entorno y ejecuta el entrypoint de la imagen (`config/odoo-entrypoint.sh:1-13`). `config/odoo.conf` está montado de solo lectura y no se versiona.
- `odoo-dev` anula el `dbfilter` global con `--db-filter=^odoo_pos_staging$` para no reiniciar producción (`docker-compose.yml:84-87,109-117`).
- Healthchecks: `/web/login` en Odoo (`:68-79`), `/health` en los emuladores (`:168-175`) y `pg_isready` en la BD (`:17-21`).
- La base es un volumen de Postgres: los respaldos se hacen con `scripts/backup_odoo.sh` y se ensayan con `scripts/refactor_restore_drill.sh`.

## 6. Scripts (`scripts/`)

Todos usan ORM o herramientas del sistema; los que mutan exigen `CONFIRM_DESTRUCTIVE=1` y muchos
admiten `DRY_RUN=1`.

### 6.1 Arranque y configuración
| Script | Uso |
|---|---|
| `la_recaida_setup.py` | Configura el POS de restaurante-bar; idempotente; archiva demo sin borrar |
| `la_recaida_setup_floors.py` | Salón, servicios sin mesa y pantalla de entrada |
| `la_recaida_inventory_pilot.py` | Carga el piloto de inventario en una base existente (odoo shell) |
| `configure_virtual_printers.py` | Registra las tres impresoras virtuales por ORM |
| `setup_pos_kiosk_access.py` | Deja una sola cuenta POS-only y protege contraseñas |
| `load_product_costs.py` | Carga `standard_price` de productos que no lo tienen |
| `lr_cash_preinstall_align.py` | Alinea XMLIDs de caja para bases que nunca instalaron `la_recaida_cash` |

### 6.2 Reparación puntual
`backfill_employee_caps.py`, `fix_auditlog_rules.py`, `fix_caja_printer_ip.py`,
`fix_employee_roles_20261216.py`, `fix_stale_cron_xmlid.py`, `fix_tip_product.py`.

### 6.3 Operación y respaldo
| Script | Uso |
|---|---|
| `backup_odoo.sh` | Respalda base + filestore y registra la fecha en Odoo |
| `refactor_restore_drill.sh` | Ensaya restaurar un respaldo en una base scratch |
| `close_pos_session.py` / `cleanup_pos_session.py` | Cierran/cancelan una sesión POS por ORM, con confirmación |
| `ui_check.sh` | Falla si una hoja de pantalla declara colores literales |
| `fetch-odoo-src.sh` | Clona el fuente de Odoo 20 en `reference/odoo-20.0` (solo lectura) |
| `mcp_dsn.py` | DSN de solo lectura para el MCP desde `.env`, sin imprimir credenciales |

### 6.4 Impresión y hardware
`virtual_printers.py` (emuladores ESC/POS y ePOS), `epos_usb_bridge.py` (traductor ePOS → ESC/POS
por `/dev/usb/lp0`), `pos80_fase1.py` (prueba física), con `scripts/systemd/lr-epos-bridge.service`
y `scripts/udev/99-lr-pos80.rules`.

### 6.5 Utilidades con test
`tip_product_utils.py` y `test_tip_product_utils.py`; `epos_usb_bridge.py` y
`test_epos_usb_bridge.py` (fixtures en `scripts/fixtures/epos/`); `costos_carta.csv`.

## 7. Verificación operativa

- Lint/type del proyecto: `ruff check extra-addons/la_recaida_* scripts` y `ty check extra-addons/la_recaida_* scripts`.
- Tests propios: `test_tip_product_utils.py` y `test_epos_usb_bridge.py` son puros; los de Odoo van por `--test-tags /<módulo>`.
- `ui_check.sh` valida la capa de UI compartida.
- Estado del stack: `docker compose ps`, logs por servicio; no reiniciar contenedores ni ejecutar `setup.sh` sin petición explícita.
