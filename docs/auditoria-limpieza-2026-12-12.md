# Auditoría y limpieza del código — La Recaída Bar POS

| | |
|---|---|
| **Fecha** | 2026-12-12 |
| **Repositorio** | `la-recaida-bar-pos` (`/home/recaida/Desktop/UASTASI`) |
| **Stack** | Odoo 20.0 Community · Docker Compose · PostgreSQL 16 · nginx TLS :8443 |
| **Alcance** | 9 módulos propios `la_recaida_*`, `scripts/`, `setup.sh`, `docker-compose.yml`, `config/`, documentación |
| **Método** | Revisión estática + linters + escaneos automatizados; APIs dudosas verificadas contra `reference/odoo-20.0/` y Context7 |
| **Estado** | Limpieza segura aplicada; backlog de prioridad alta pendiente de pruebas en contenedor |
| **Base de datos** | `odoo_pos` — **sin cambios, sin migraciones, sin escrituras** |

---

## 1. Resumen ejecutivo

- El código parte de una base sana: `ruff`, `ty` y `oxlint` pasan con **0 errores**.
- Se aplicaron **7 eliminaciones de código muerto**, correcciones de robustez en KDS, protección de `sessionStorage`, carga de fuentes en el login, deduplicación de CSS y actualización de documentación.
- Se corrigió **1 bug alto** verificado: `lr_split_apply` de inventario no tenía `@api.model`, por lo que la división de cuenta desde el POS fallaba en el dispatch RPC.
- Quedan **6 focos de prioridad alta** que tocan dinero, permisos o stock y que requieren pruebas en el contenedor antes de tocarse (arqueo ciego, autoridad por contexto del cliente, recálculo 86, ACL de `lr.pos.standard`, cabecera de ticket y conteo aplicado editable).
- Durante la sesión, **otro agente/proceso modificó el mismo árbol** (permisos y documentación). Ese trabajo se respetó y no se revirtió; una de sus líneas tiene un error señalado en §4.5.
- Los 8 archivos con trabajo en curso del usuario se conservaron.

---

## 2. Alcance y método

### Módulos auditados

| Módulo | Versión | Líneas aprox. |
|---|---|---|
| `la_recaida_branding` | 20.0.2.15.0 | 8 284 |
| `la_recaida_employees` | 20.0.3.8.0 | 5 232 |
| `la_recaida_inventory` | 20.0.1.6.0 | 4 807 |
| `la_recaida_kds` | 20.0.1.5.0 | 1 748 |
| `la_recaida_pos_admin` | 20.0.1.7.0 | 6 784 |
| `la_recaida_pos_config` | 20.0.1.3.0 | 1 773 |
| `la_recaida_pos_ops` | 20.0.2.0.2 | 4 963 |
| `la_recaida_pos_standard` | 20.0.1.0.0 | 561 |

Además: `scripts/` (15 scripts Python, 3 shell), `setup.sh`, `docker-compose.yml`, `config/`, `README.md` y `docs/`.

### Herramientas y verificaciones

- `ruff check extra-addons/la_recaida_* scripts` → **All checks passed**
- `ty check extra-addons/la_recaida_* scripts` → **All checks passed**
- `oxlint extra-addons/la_recaida_*/static/src/js` → **sin avisos**
- Parseo XML con `ElementTree` de todos los XML propios → **bien formados**
- `bash -n` en `setup.sh` y `scripts/*.sh` → **sintaxis OK**
- `bash scripts/ui_check.sh` → **OK** (sin colores literales, solo `tokens.css` declara variables)
- `git diff --check` → **sin espacios raros**
- `semgrep` **no está instalado** en el host: paso opcional no ejecutado.
- Tests Odoo **no ejecutados** (requieren contenedor y base; AGENTS pide no reiniciar nada sin pedirlo).

### Método

1. Lectura completa de `la_recaida_branding`, `la_recaida_kds` y `la_recaida_pos_config`.
2. Auditoría delegada en paralelo del resto de módulos, con verificación de los hallazgos críticos contra el código real.
3. Escaneos automatizados propios: métodos Python/JS huérfanos, plantillas `t-name` sin referencia, imports JS sin usar, clases `.lr-*` definidas sin uso, selectores CSS duplicados, tokens sin consumidor, ACLs duplicadas, modelos propios sin ACL, `_name` duplicados, assets de manifest inexistentes.
4. Greps de seguridad: SQL crudo, `eval`/`exec`, `pickle`, `yaml.load`, `Markup`, `t-raw`, `innerHTML`, `console.log`, `TODO/FIXME`.
5. Contraste con `reference/odoo-20.0/` (checkout sparse del fuente Odoo 20) y Context7 para no afirmar APIs de memoria.

---

## 3. Cambios aplicados

| Área | Archivo | Cambio |
|---|---|---|
| Infra | `setup.sh:1` | Shebang corrupto (` ODOO_MASTER_PASSW#!/usr/bin/env bash`) corregido a `#!/usr/bin/env bash` |
| Scripts | `scripts/fix_auditlog_rules.py` | Añadido guard `CONFIRM_DESTRUCTIVE=1` y `env` tipado |
| Scripts | `scripts/la_recaida_inventory_pilot.py` | `env = cast(Any, globals().get("env"))` (elimina 17 errores de `ty`) |
| Config | `ruff.toml` | Eliminados los `per-file-ignores` de `F821` ya obsoletos |
| Branding | `models/lr_dates.py` | Type hints en `lr_day_bounds()` |
| Branding | `static/src/css/tokens.css` | Añadido `--lr-border` (era un token inexistente usado por `notify.css`) |
| Branding | `static/src/css/branding.css` | 8 declaraciones/reglas exactamente sobrescritas eliminadas |
| Branding | `static/src/js/pos_sidebar.js` | `sessionStorage` centralizado con `try/catch`; eliminado `collapsed()` |
| Branding | `static/src/js/notify.js` | Eliminado el export sin uso `lrNotifyWarning()` |
| Branding | `__manifest__.py` | `fonts.css` cargado en `web.assets_frontend` (el login usa esas fuentes) |
| KDS | `controllers/kds.py` | Token de recogida escapado con `json.dumps` + neutralización de `<`; `EVENT_RANK`/`order_state` con `.get()` |
| KDS | `models/kds_printer.py` | `_enc()` descarta caracteres de control ESC/POS (salvo `\t` y `\n`) |
| POS Config | `models/res_config_settings.py` | Eliminada la constante muerta `LR_MANAGER_GROUPS` |
| POS Config | `static/src/js/menu_filter.js` | Eliminado `_lrMenuIsCurrent()` (sin consumidores) |
| POS Admin | `static/src/js/admin_screen.js` | Eliminado `openTools()` (sin consumidores) |
| Inventario | `models/lr_inventory_86.py` | Eliminado `_lr_open_causes()` (sin consumidores; `_lr_open_for` se conserva) |
| Inventario | `models/pos_config.py:668` | Añadido `@api.model` al override `lr_split_apply` (bug de dispatch RPC) |
| Docs | `README.md` | Rail de 6 módulos, comportamiento real del KDS, regeneración de assets por ORM (no `psql`) |
| Docs | `la_recaida_pos_config/README.md` | Tres campos propios (`lr_theme`, `lr_floor_view`, `lr_menu_filter`) |

---

## 4. Hallazgos

### 4.1 Código muerto

**Eliminado:**

| Símbolo | Ubicación original |
|---|---|
| `collapsed()` | `branding/static/src/js/pos_sidebar.js:79-81` |
| `lrNotifyWarning()` | `branding/static/src/js/notify.js:250-252` |
| `_lrMenuIsCurrent()` | `pos_config/static/src/js/menu_filter.js:54-56` |
| `LR_MANAGER_GROUPS` | `pos_config/models/res_config_settings.py:43-47` |
| `openTools()` | `pos_admin/static/src/js/admin_screen.js:759-761` |
| `_lr_open_causes()` | `inventory/models/lr_inventory_86.py:78-80` |

**Conservado a propósito (requiere decisión):**

| Elemento | Ubicación | Nota |
|---|---|---|
| `_lr_sensitive_check()` | `employees/models/hr_employee.py:806` | Guarda definida y nunca invocada: ¿se conecta o se borra? |
| `_lr_inventory_require_recipe_manager()` | `inventory/models/pos_config.py:59` | Misma duda |
| `lr_pause()` | `employees/models/cash_drawer.py:221-235` | RPC público sin consumidor en el repo |
| `_load_pos_data_fields()` | `employees/models/pos_config.py:56-61` | Override no-op documentado |
| `.lr-login-ava` | `employees/static/src/css/employee_screen.css:398, 405-413` | Nunca se renderiza (la plantilla pinta `<img>`) |
| `lr_split_open_check()` | `pos_ops/models/split_check.py:390-401` | Solo lo usa un test |
| `logo.jpg`, `logo-gold.png` | `branding/static/src/img/` | Sin referencias; solo se usa `logo.png` |
| Tokens `--lr-space-6`, `--lr-radius-lg`, `--lr-control-h-lg` | `tokens.css:46,49,52` | Vocabulario de design system |
| Clases genéricas de `components.css` | `components.css:36-695` | API de componentes sin uso hoy |
| `__pycache__` propiedad de root | varios módulos | No rastreados; limpiar con `sudo` o desde el contenedor |

### 4.2 Linting y tipado

- `ty` solo fallaba en `scripts/la_recaida_inventory_pilot.py` por `env` inyectado por `odoo shell`; resuelto con el patrón ya usado en `la_recaida_setup.py`.
- No se añadieron anotaciones a los métodos de modelos Odoo (convención del framework); sí al helper puro de fechas.
- No hay docstrings redundantes que merezca la pena eliminar: la mayoría documentan reglas de negocio.
- `console.log`/`debugger`/`alert()`: **ninguno**. Solo hay `console.warn`/`console.error` intencionales (`notice_log.js:124`, `notify.js:56/229/258`).

### 4.3 Frontend OWL / JS / CSS

- **Convenciones Odoo 20 verificadas**: el POS de Odoo 20 usa `proxy()` (40 usos en `reference/odoo-20.0`) y **no** `useState` (0 usos). Los parches usan `@web/core/utils/patch`.
- **Duplicación CSS**: `branding.css` y `pos_shell.css` comparten 20 selectores. La consolidación masiva **no** se aplicó: `branding.css` también se carga solo en `customer_display_assets`, donde `pos_shell.css` no existe.
- **Presupuesto de `!important`**: 566 en el POS (objetivo declarado en `ui_check.sh`: ≤150). Deuda técnica documentada.
- **Paleta intacta**: `#0A0A0A`, `#E59A24`, `#DFC498` y las fuentes locales no se modificaron.

### 4.4 Seguridad y robustez

**Corregido:** shebang de `setup.sh`, inyección del token en la pantalla de recogida, inyección ESC/POS, `KeyError` en `/kds/data`, `sessionStorage` sin proteger, guard de confirmación en script de escritura y fuentes del login.

**Verificado sólido:**

- KDS: estación validada, `line_ids` convertidos, `state` en lista cerrada, `_check()` exige grupo POS, `request.not_found()` en vez de 500, token público con `consteq`, HTML escapado.
- Customer display: token con `consteq`, `table_id` coercionado, todo escapado con `html_escape`, rutas públicas sin escrituras.
- Carta POS: permisos en servidor, validación de tipos/imagen/tamaño/compañía, `sudo()` acotado.
- Consola de encargado: los 19 métodos `lr_*` tienen guarda `_lr_admin_require_manager/viewer`; `lr_config_save` valida tipos y existencia.
- `lr.pos.notice.lr_log`: público pero valida lote, claves conocidas, autor/compañía del entorno, dedupe y rate limit.

**Riesgos abiertos de prioridad alta:**

| # | Hallazgo | Ubicación |
|---|---|---|
| 1 | Arqueo ciego: `amount` ausente provoca crash en `getInitialState()` y diferencia `NaN` | `employees/static/src/js/pos_blind_close.js:42-51` + `models/pos_session.py:46-51` |
| 2 | El actor de autorización sale de `context["current_cashier_id"]`, controlado por el cliente | `employees/models/hr_employee.py:537-543` |
| 3 | Banderas de bypass por contexto: `lr_skip_capacity_check`, `lr_skip_pos_write`, `lr_skip_inventory_consume`, `lr_recipe_transition` | `employees/models/pos_order.py`, `inventory/models/pos_order_line.py:308,324`, `pos_ops/models/pos_order.py`, `inventory/models/lr_recipe.py:172-184` |
| 4 | `_lr_recompute_86` puede reactivar productos desactivados a propósito y revertir el pago en combos | `pos_admin/models/pos_config.py:842-878` + `pos_order.py:9-16` |
| 5 | `lr.pos.standard` no es legible por cajeros; `_kds_prep_ready` lo lee al crear líneas | `pos_standard/models/pos_config.py:20-26` + `security/ir.access.csv` |
| 6 | `receipt_header/footer` se normalizan a `""` y Odoo los prohíbe a no-administradores | `pos_admin/models/pos_config.py:1164-1165, 1293-1295, 1365-1369` |
| 7 | Conteo aplicado sigue editable (líneas y `lr_count_save`) | `inventory/models/lr_inventory_count.py:57-64,212-215`, `pos_config.py:331-358` |

**Prioridad media consolidada:**

- *employees*: fichar por otros sin ser encargado (`hr_employee.py:1054-1066`); aprobación por hash SHA-1 replayable y comparación no constante; `bool("false") == True` y `NaN/inf` en capacidades/montos; gaveta pausada congela el esperado; ~1 500 consultas al pintar 300 empleados; semana calculada en UTC; ciclo de implicación de grupos; menú de gaveta visible sin ACL; `lr.overtime.threshold` sin regla multi-compañía; sesión puede cerrarse con gaveta abierta; dependencia de `pos_ops` no declarada.
- *inventory*: `NaN`/tipos no validados en RPC de conteo/merma; merma escribe a ubicación de ajuste; sin soporte lote/serie; concurrencia en `_lr_next_seq`; cron de reintento sin backoff; `lr_shortage_policy` no hace nada; `applied_qty` e `is_modifier` sin efecto/vista; `search_default_active` inexistente; `_compute_cost_estimated` sin `@api.depends`.
- *pos_admin*: cierre de gaveta con diferencia imposible desde la consola (falta nota); 86 multi-compañía; ajuste solo primera variante/quant con tracking; depósito `lr_deposit_*` escribible por cajeros; pantalla de inventario depende de un módulo no declarado; `document.write` con símbolo de moneda sin escapar; `NaN` en montos.
- *pos_ops*: mesa abandonada puede dejar cuenta `draft` marcada abandonada; `_compute_lr_reservation` no depende de `end_at`; `lr_log` público sin grupo; botones visibles sin permiso; `order.updateLastChange?.()` no existe en Odoo 20 (usar `order.markDirty()`); borrado de línea enviada si falta `current_cashier_id`.

**Infraestructura:**

| Hallazgo | Ubicación | Recomendación |
|---|---|---|
| Contraseña de PostgreSQL en argv | `scripts/backup_odoo.sh:38` | Usar `PGPASSWORD` o configuración |
| `virtual-printers` corre como root y publica 9100-9103 en `0.0.0.0` | `docker-compose.yml:142-158` | Mover a `profiles: ["dev"]` o `127.0.0.1` |
| nginx fuerza `Connection: upgrade` y no añade cabeceras de seguridad | `config/nginx/nginx.conf:27-29` | Map `$connection_upgrade`, HSTS, `X-Content-Type-Options` |
| `config/odoo.conf` rastreado pese a `.gitignore` | `.gitignore:3` | `git rm --cached config/odoo.conf` (setup.sh lo regenera) |

### 4.5 Trabajo concurrente detectado

Entre las 00:07 y 00:16 del 2026-12-12 aparecieron en el árbol, sin ser parte de esta auditoría:

- `docs/auditoria-permisos-2026-12-12.md` y `docs/plan-permisos-2026-12-12.md`.
- Nuevas filas de `ir.access` en `employees`, `inventory` y `pos_ops`.
- Cambio en `pos_config/models/lr_config_import.py`.

**Alerta:** `lr_config_import.py:198` comprueba `category.company_id`, pero `pos.category` **no tiene** ese campo en Odoo 20 (verificado en `reference/odoo-20.0/addons/point_of_sale/models/pos_category.py`). Importar un JSON con categorías lanzaría `AttributeError`. Recomendación: quitar el chequeo (la categoría es global) o validar a través de `pos_config_ids`.

---

## 5. Backlog priorizado

| Prioridad | Acción | Módulo |
|---|---|---|
| P0 | Arreglar arqueo ciego (crash + `NaN`) y probarlo en contenedor | employees |
| P0 | Derivar el actor de autorización en servidor, no del contexto | employees |
| P0 | Quitar/bypass seguro de banderas de contexto (`lr_skip_*`, `lr_recipe_transition`) | employees, inventory, pos_ops |
| P0 | Corregir `_lr_recompute_86` (combos, productos desactivados, compañía) | pos_admin |
| P1 | ACL de lectura de `lr.pos.standard` para `group_pos_user` | pos_standard |
| P1 | Normalizar `receipt_header/footer` a `False` antes de comparar/escribir | pos_admin |
| P1 | Bloquear edición de conteos aplicados | inventory |
| P1 | Validar `math.isfinite` y tipos en RPC de montos/conteos/mermas | employees, inventory, pos_admin |
| P1 | Revisar la corrección concurrente de `lr_config_import.py:198` | pos_config |
| P2 | Limpiar guards/constantes/plantillas muertas restantes | varios |
| P2 | Reducir `!important` (566 → objetivo 150) por fases | branding |
| P2 | Endurecer infraestructura (backup, virtual-printers, nginx, odoo.conf) | infra |

---

## 6. Plan de limpieza e impacto en producción

**Eliminado/refactorizado:** 7 símbolos muertos confirmados, reglas CSS exactamente sobrescritas, token inexistente completado, `sessionStorage` protegido, token de recogida escapado, ESC/POS saneado, shebang y guard de script.

**Conservado a propósito:** guardas huérfanas, imágenes y tokens sin uso, clases genéricas del design system y la consolidación masiva de CSS, porque podrían representar una intención no documentada o romper la pantalla de cliente.

**Impacto en la base de datos `odoo_pos`: ninguno.**

- Sin cambios de modelos, campos, esquema ni migraciones.
- Sin escrituras de datos ni ejecución de tests sobre la base.
- Sin reinicio de contenedores ni ejecución de `setup.sh`.
- Los 8 archivos con trabajo en curso del usuario se conservaron.

---

## 7. Verificación

```text
ruff check extra-addons/la_recaida_* scripts   -> All checks passed!
ty check extra-addons/la_recaida_* scripts     -> All checks passed!
oxlint extra-addons/la_recaida_*/static/src/js -> exit 0
XML propios (ElementTree)                      -> bien formados
bash -n setup.sh scripts/*.sh                  -> sintaxis OK
bash scripts/ui_check.sh                      -> Resultado: OK
git diff --check                              -> sin espacios raros
```

Pendiente cuando se autorice:

```bash
docker compose exec odoo odoo -d odoo_pos --test-tags /la_recaida_kds --stop-after-init
docker compose exec odoo odoo -d odoo_pos --test-tags /la_recaida_branding --stop-after-init
docker compose exec odoo odoo -d odoo_pos --test-tags /la_recaida_pos_config --stop-after-init
```

Regeneración de assets (por ORM, nunca `psql`):

```bash
docker compose exec -T odoo odoo shell -d odoo_pos --no-http <<'PY'
env["ir.attachment"].search([("name", "like", "point_of_sale.assets_prod%")]).unlink()
env.cr.commit()
PY
docker compose restart odoo
```
