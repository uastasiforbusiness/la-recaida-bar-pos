# Seguridad

> Derivada de los archivos `security/` el 2026-12-16. No se usó la documentación anterior.

## 1. Modelo de acceso en Odoo 20

En Odoo 20 las ACL y las reglas de registro viven en el mismo modelo, `ir.access`:

- Fila **sin** `group_id` → restricción global (todo usuario debe cumplir el dominio).
- Fila **con** `group_id` → permiso para ese grupo.

Está documentado en el propio código: `extra-addons/la_recaida_inventory/security/la_recaida_inventory_security.xml:9-13`.

## 2. Grupos propios

| Grupo (`xmlid`) | Nombre | Implica | Privilegio POS | Fuente |
|---|---|---|---|---|
| `la_recaida_audit.group_lr_audit_viewer` | La Recaída / Auditoría (lectura) | `base.group_user` | no (se asigna por grupo/rol) | `extra-addons/la_recaida_audit/security/la_recaida_audit_security.xml:3-7` |
| `la_recaida_audit.group_lr_audit_manager` | La Recaída / Auditoría (gestión) | `group_lr_audit_viewer` | sí | `…/la_recaida_audit_security.xml:9-13` |
| `la_recaida_audit.group_lr_audit_external` | La Recaída / Auditoría externa | `base.group_user` | no | `…/la_recaida_audit_security.xml:15-18` |
| `la_recaida_employees.group_employee_viewer` | La Recaida / Empleados (lectura) | `base.group_user` | sí | `extra-addons/la_recaida_employees/security/la_recaida_employees_security.xml:3-7` |
| `la_recaida_employees.group_employee_manager` | La Recaida / Empleados (gestion) | `group_employee_viewer` | sí | `…/la_recaida_employees_security.xml:9-13` |
| `la_recaida_inventory.group_lr_recipe_manager` | La Recaida / Recetas de inventario | `point_of_sale.group_pos_manager` | sí | `extra-addons/la_recaida_inventory/security/la_recaida_inventory_security.xml:3-7` |
| `la_recaida_kds.group_lr_kds_user` | La Recaida / KDS (operar) | `base.group_user` | sí | `extra-addons/la_recaida_kds/security/la_recaida_kds_security.xml:3-7` |
| `la_recaida_kds.group_lr_kds_manager` | La Recaida / KDS (gestionar) | `group_lr_kds_user` | sí | `…/la_recaida_kds_security.xml:9-13` |
| `la_recaida_pos_config.group_lr_config_viewer` | La Recaida / Configuracion POS (lectura) | `point_of_sale.group_pos_user` | sí | `extra-addons/la_recaida_pos_config/security/la_recaida_pos_config_security.xml:3-7` |
| `la_recaida_pos_config.group_lr_config_manager` | La Recaida / Configuracion POS (edicion) | `group_lr_config_viewer`, `point_of_sale.group_pos_manager` | sí | `…/la_recaida_pos_config_security.xml:9-13` |

## 3. Herencia sobre grupos core

| Grupo core | Se le añade | Fuente |
|---|---|---|
| `point_of_sale.group_pos_user` | `la_recaida_employees.group_employee_viewer` | `extra-addons/la_recaida_employees/security/la_recaida_employees_security.xml:15-17` |
| `point_of_sale.group_pos_manager` | `la_recaida_employees.group_employee_manager` | `…/la_recaida_employees_security.xml:19-21` |
| `base.group_system` | `la_recaida_audit.group_lr_audit_manager` | `extra-addons/la_recaida_audit/security/la_recaida_audit_security.xml:21-24` |
| `point_of_sale.group_pos_manager` | `la_recaida_kds.group_lr_kds_manager` | `extra-addons/la_recaida_kds/security/la_recaida_kds_security.xml:15-17` |

Efecto: todo usuario POS tiene lectura de empleados; **no** toda cuenta POS ve auditoría (se retiró `viewer → group_pos_user` y `group_pos_manager → group_lr_audit_viewer`). El encargado POS gestiona empleados y KDS; la auditoría se asigna por grupo y el gerente (`base.group_system`) la gestiona. La consola de configuración exige `group_lr_config_viewer`/`group_lr_config_manager` o `base.group_system`; `point_of_sale.group_pos_manager` por sí solo ya no entra ni administra la consola.

## 4. ACL por modelo

Operaciones: `c` crear, `r` leer, `u` escribir, `d` borrar.

### `la_recaida_audit`
Fuente: `extra-addons/la_recaida_audit/security/ir.access.csv`.

| Modelo | Grupo | Ops | Línea |
|---|---|---|---|
| `lr.audit.kind` | viewer / manager | `r` / `crud` | `:2-3` |
| `lr.audit.reason` | viewer / manager | `r` / `crud` | `:4-5` |
| `lr.audit.event` | viewer / manager | `r` / `r` | `:6-7` |
| `lr.audit.pack` | viewer / manager / external | `r` / `crud` / `r` (dominio `state in generated,verified`) | `:8-10` |
| `lr.audit.report` | viewer | `cr` | `:11` |
| `lr.audit.review` | viewer / manager | `r` / `crud` | `:12-13` |
| `lr.audit.review.line` | viewer / manager | `r` / `crud` | `:14-15` |
| `lr.audit.dashboard` | viewer / manager | `crud` / `crud` | `:16-17` |

Nadie tiene `u`/`d` sobre `lr.audit.event`: es append-only a nivel ACL. El auditor externo ya no tiene ACL global sobre eventos, motivos, reportes ni revisiones; solo lee paquetes generados/verificados (`la_recaida_audit/security/ir.access.csv:10`). Las filas sin grupo (`:18-23`) son restricciones globales por compañía.

`lr.audit.report` valida en el modelo el alcance (`company_id`/`config_id`): viewer solo su POS asignado/sesión abierta, manager/dueño su compañía; una configuración de otra compañía o un RPC directo se rechazan con `AccessError`. El dashboard aplica el mismo alcance (viewer = su POS; dueño = su compañía).

### `la_recaida_cash`
Fuente: `extra-addons/la_recaida_cash/security/ir.access.csv`.

| Modelo | Grupo | Ops | Línea |
|---|---|---|---|
| `lr.pos.cash.drawer` | `point_of_sale.group_pos_user` | `cru` | `:2` |
| `lr.pos.cash.drawer` | `point_of_sale.group_pos_manager` | `crud` | `:3` |
| `lr.pos.cash.drawer` | `hr.group_hr_manager` | `crud` | `:4` |

### `la_recaida_employees`
Fuente: `extra-addons/la_recaida_employees/security/ir.access.csv`.

| Modelo | Grupo | Ops | Línea |
|---|---|---|---|
| `lr.overtime.threshold` | `base.group_user` / `group_employee_manager` / `hr.group_hr_manager` | `r` / `crud` / `crud` | `:2-4` |
| `lr.turno.asignado` | `group_employee_viewer` / `group_employee_manager` / `hr.group_hr_user` / `hr.group_hr_manager` | `r` / `crud` / `r` / `crud` | `:5-8` |

### `la_recaida_inventory`
Fuente: `extra-addons/la_recaida_inventory/security/ir.access.csv`.

| Modelo | Grupo | Ops | Línea |
|---|---|---|---|
| `lr.recipe`, `lr.recipe.version`, `lr.recipe.line` | `point_of_sale.group_pos_user` / `group_lr_recipe_manager` | `r` / `crud` | `:2-7` |
| `lr.consume.event`, `lr.waste`, `lr.inventory.count`, `lr.inventory.count.line`, `lr.inventory.86` | `point_of_sale.group_pos_user` / `point_of_sale.group_pos_manager` | `r` / `crud` | `:8-17` |

### `la_recaida_kds`
Fuente: `extra-addons/la_recaida_kds/security/ir.access.csv`.

| Modelo | Grupo | Ops | Línea |
|---|---|---|---|
| `kds.printer` | `point_of_sale.group_pos_user` / `point_of_sale.group_pos_manager` | `r` / `crud` | `:2-3` |
| `kds.print.job` | `point_of_sale.group_pos_manager` | `r` | `:4` |

El controlador `/kds*` no se gobierna por estas ACL: exige
`la_recaida_kds.group_lr_kds_user` (tablero, avance de estados y cuenta) y
`la_recaida_kds.group_lr_kds_manager` (recall y reimpresión de comanda). El
encargado POS hereda gestión; los demás usuarios se asignan a mano. Un usuario
solo con `point_of_sale.group_pos_user` ya no entra al KDS.

### `la_recaida_pos_config`
Fuente: `extra-addons/la_recaida_pos_config/security/ir.access.csv`.

| Modelo | Grupo | Ops | Línea |
|---|---|---|---|
| `res.config.settings` | `group_lr_config_viewer` / `group_lr_config_manager` / `point_of_sale.group_pos_manager` | `cr` / `u` / `cr` | `:2-4` |
| `ir.asset` | viewer / `point_of_sale.group_pos_manager` | `r` / `r` | `:5-6` |
| `hr.employee` | viewer | `r` | `:7` |
| `ir.actions.act_window` | viewer | `r` | `:8` |
| `lr.config.export`, `lr.config.import` | `group_lr_config_manager` / `base.group_system` / `point_of_sale.group_pos_manager` | `crud` / `crud` / `crud` | `:9-14` |
| `lr.pos.menu` | `point_of_sale.group_pos_user` / viewer / `group_lr_config_manager` / `base.group_system` | `r` / `r` / `crud` / `crud` | `:15-18` |

### `la_recaida_pos_ops`
Fuente: `extra-addons/la_recaida_pos_ops/security/ir.access.csv`.

| Modelo | Grupo | Ops | Línea |
|---|---|---|---|
| `lr.table.reservation` | `point_of_sale.group_pos_user` / `point_of_sale.group_pos_manager` | `r` / `crud` | `:2-3` |
| `lr.pos.operation` | `point_of_sale.group_pos_manager` | `crud` | `:4` |
| `lr.pos.notice` | `point_of_sale.group_pos_manager` / `point_of_sale.group_pos_user` | `rud` / `c` | `:5-6` |

### `la_recaida_pos_standard`
Fuente: `extra-addons/la_recaida_pos_standard/security/ir.access.csv`.

| Modelo | Grupo | Ops | Línea |
|---|---|---|---|
| `lr.pos.standard` | `group_lr_config_viewer` / `group_lr_config_manager` / `point_of_sale.group_pos_manager` / `point_of_sale.group_pos_user` | `r` / `crud` / `crud` / `r` | `:2-5` |

## 5. Restricciones por compañía

Filas de `ir.access` sin grupo: se aplican a todos.

| Modelo | Dominio | Operación | Fuente |
|---|---|---|---|
| `lr.pos.cash.drawer` | `company_id in company_ids` | `r` | `extra-addons/la_recaida_cash/security/ir.access.csv:5` |
| `lr.pos.cash.drawer` | `company_id in company_ids` | `cru` | `…/la_recaida_cash/security/ir.access.csv:6` |
| `lr.turno.asignado` | `company_id in company_ids` | `r` | `extra-addons/la_recaida_employees/security/ir.access.csv:9` |
| `lr.turno.asignado` | `company_id in company_ids` | `cru` | `…/la_recaida_employees/security/ir.access.csv:10` |
| `lr.audit.review` | `company_id in company_ids` | `crud` | `extra-addons/la_recaida_audit/security/ir.access.csv:18` |
| `lr.audit.review.line` | `review_id.company_id in company_ids` | `crud` | `…/la_recaida_audit/security/ir.access.csv:19` |
| `lr.audit.event` | `company_id in company_ids` | `crud` | `…/la_recaida_audit/security/ir.access.csv:20` |
| `lr.audit.kind` | `company_id in company_ids` | `crud` | `…/la_recaida_audit/security/ir.access.csv:21` |
| `lr.audit.reason` | `company_id in company_ids` | `crud` | `…/la_recaida_audit/security/ir.access.csv:22` |
| `lr.audit.pack` | `company_id in company_ids` | `crud` | `…/la_recaida_audit/security/ir.access.csv:23` |
| `kds.printer` | `company_id in company_ids + [False]` | `crud` | `extra-addons/la_recaida_kds/security/la_recaida_kds_security.xml:3-8` |
| `lr.pos.menu` | `company_id in company_ids` | `crud` | `extra-addons/la_recaida_pos_config/security/ir.access.csv:19` |
| `lr.table.reservation` | `company_id in company_ids + [False]` | `crud` | `extra-addons/la_recaida_pos_ops/security/la_recaida_pos_ops_security.xml:3-8` |
| `lr.pos.operation` | `company_id in company_ids + [False]` | `crud` | `…/la_recaida_pos_ops_security.xml:9-14` |
| `lr.pos.notice` | `company_id in company_ids + [False]` | `crud` | `…/la_recaida_pos_ops_security.xml:15-20` |
| `lr.pos.standard` | `company_id in company_ids + [False]` | `crud` | `extra-addons/la_recaida_pos_standard/security/la_recaida_pos_standard_security.xml:3-8` |
| `lr.recipe` | `company_id in company_ids` | `crud` | `extra-addons/la_recaida_inventory/security/la_recaida_inventory_security.xml:14-19` |
| `lr.consume.event` | `company_id in company_ids` | `crud` | `…/la_recaida_inventory_security.xml:21-26` (duplicado en `:56-61`) |
| `lr.waste` | `company_id in company_ids` | `crud` | `…/la_recaida_inventory_security.xml:28-33` (duplicado en `:63-68`) |
| `lr.inventory.count` | `company_id in company_ids` | `crud` | `…/la_recaida_inventory_security.xml:35-40` |
| `lr.recipe.line` | `version_id.company_id in company_ids` | `crud` | `…/la_recaida_inventory_security.xml:42-47` |
| `lr.recipe.version` | `recipe_id.company_id in company_ids` | `crud` | `…/la_recaida_inventory_security.xml:49-54` |
| `lr.inventory.count.line` | `count_id.company_id in company_ids` | `crud` | `…/la_recaida_inventory_security.xml:70-75` |
| `lr.inventory.86` | `company_id in company_ids` | `crud` | `…/la_recaida_inventory_security.xml:77-82` |

## 6. Rutas públicas y terminal POS

Dos pantallas y sus endpoints de datos son `auth="public"`: se protegen con el `access_token` de `pos.config`, comparado con `consteq`. Detalle de rutas, parámetros y payloads en `rpc.md`.

La entrada de la terminal (`/`, `/pos`) es `auth="none"` y abre sesión con la cuenta `pos_terminal`; `ir.http` le bloquea el backend (`/web`, `/odoo`, `/odoo/*` → 403) y el modelo `res.users` protege la contraseña de `admin` y `pos_terminal` salvo contexto `lr_allow_password_change` (`extra-addons/la_recaida_pos_admin/models/ir_http.py:16-21`, `extra-addons/la_recaida_pos_admin/models/res_users.py:14-21`). No añade grupos ni ACL: la cuenta de terminal usa los grupos POS existentes.

## 7. Observaciones (estado actual, sin corregir)

1. **XML IDs duplicados** en `la_recaida_inventory_security.xml`: ya corregidos; se conserva un solo registro por regla y cada dominio queda en su campo.
2. `lr.audit.report` tiene `cr` y `lr.audit.dashboard` `crud` para el grupo *viewer* (`extra-addons/la_recaida_audit/security/ir.access.csv:11`, `:16`): ya no lo hereda cualquier usuario POS; solo quien tenga el grupo viewer asignado (o `base.group_system`/manager) y el modelo valida el alcance por POS/compañía.
3. `lr.audit.event` es de solo lectura para *viewer* y *manager* (`:6-7`), consistente con ser append-only.
4. `lr.pos.notice`: el usuario POS solo puede crear (`c`, `:6`); el encargado puede leer, editar y borrar (`rud`, `:5`) pero no crear. Como `group_pos_manager` normalmente implica `group_pos_user`, en la práctica el encargado también crea. Depende de esa herencia core, no está garantizada aquí.
5. `hr.employee` se expone en lectura al grupo *viewer* de configuración (`la_recaida_pos_config/security/ir.access.csv:7`).
6. El grupo *auditor externo* implica `base.group_user` (acceso al backend) pero no el privilegio POS; su única ACL sobre auditoría es lectura de paquetes generados o verificados (`:10`, con dominio).
7. Las reglas con `company_ids + [False]` (KDS, POS Ops, POS Standard) permiten registros sin compañía; las demás exigen compañía.
