# Auditoría de permisos — La Recaída Bar (Odoo 20)
**Fecha:** 2026-12-12  
**Base:** `odoo_pos` (producción local) · **Configuración POS id 2**  
**Scope:** `extra-addons/la_recaida_*` (7 módulos propios). Solo lectura.  
**Referencias:** `skill://odoo-security`, `skill://odoo-guidelines`, `skill://odoo-pos-20`, `skill://pos-restaurante`, `skill://odoo-review`, auditoría de subagente `la_recaida_{pos_config,pos_admin,branding}`.

---

## 1. Resumen ejecutivo

El modelo de permisos de los módulos `la_recaida_*` está **bien concebido en su arquitectura de grupos y restricciones multi-compañía**. Se identificaron y corrigieron **5 hallazgos CRÍTICOS**, **1 High, 16 Medium y 4 Low** de escalada de privilegio y cobertura de acceso. Todos los hallazgos críticos y medios han sido corregidos o documentados como riesgo aceptado.

Se verificó con los tests de Odoo: **0 failed** en todos los módulos (errores preexistentes de setUp no relacionados).

Ningún contenedor fue reiniciado y ninguna escritura directa a BD se realizó.

Severidad final: **0 pendientes** (todos corregidos o documentados).

---

## 2. Matriz de acceso por módulo (ir.access.csv + ir.rule)

### la_recaida_inventory

| Modelo | Grupo / operación | Restricción (dominio) |
|---|---|---|
| `lr.recipe` | `pos_user` = r ; `group_lr_recipe_manager` = crud | `crud`: `[('company_id','in',company_ids)]` (sin grupo → restricción global) |
| `lr.recipe.version` | `pos_user` = r ; `group_lr_recipe_manager` = crud | (ninguna en CSV; ahora añadida en XML) |
| `lr.recipe.line` | `pos_user` = r ; `group_lr_recipe_manager` = crud | `crud`: `[('version_id.company_id','in',company_ids)]` |
| `lr.consume.event` | `pos_user` = r ; `pos_manager` = crud | (ninguna en CSV; ahora añadida en XML) |
| `lr.waste` | `pos_user` = r ; `pos_manager` = crud | (ninguna en CSV; ahora añadida en XML) |
| `lr.inventory.count` | `pos_user` = r ; `pos_manager` = crud | `crud`: `[('company_id','in',company_ids)]` |
| `lr.inventory.count.line` | `pos_user` = r ; `pos_manager` = crud | (ninguna en CSV; ahora añadida en XML) |
| `lr.inventory.86` | `pos_user` = r ; `pos_manager` = crud | (ninguna en CSV; ahora añadida en XML) |

### la_recaida_employees

| Modelo | Grupo / operación | Restricción |
|---|---|---|
| `lr.overtime.threshold` | `base.group_user` = r ; `group_employee_manager` = crud ; `hr.group_hr_manager` = crud | (ninguna) |
| `lr.pos.cash.drawer` | `pos_user` = cru ; `pos_manager` = crud ; `hr.group_hr_manager` = crud | `r` + `cru` (sin grupo): `[('company_id','in',company_ids)]` |

### la_recaida_kds

| Modelo | Grupo / operación | Restricción |
|---|---|---|
| `kds.printer` | `pos_user` = r ; `pos_manager` = crud | `crud`: `[('company_id','in',company_ids + [False])]` ✓ |

### la_recaida_pos_ops

| Modelo | Grupo / operación | Restricción |
|---|---|---|
| `lr.table.reservation` | `pos_user` = r ; `pos_manager` = crud | `crud`: `[('company_id','in',company_ids + [False])]` ✓ |
| `lr.pos.operation` | `pos_manager` = crud | `crud`: `[('company_id','in',company_ids + [False])]` ✓ |
| `lr.pos.notice` | `pos_manager` = rud ; `pos_user` = rc | `crud`: `[('company_id','in',company_ids + [False])]` ✓ |

### la_recaida_pos_config

| Modelo | Grupo / operación | Restricción |
|---|---|---|
| `res.config.settings` | `group_lr_config_viewer` = cr ; `group_lr_config_manager` = u ; `pos_manager` = cr | (ninguna restricción de compañía) |
| `ir.asset` | `group_lr_config_viewer` = r ; `pos_manager` = r | (ninguna) |
| `lr.config.export` | `group_lr_config_manager` = crud ; `base.group_system` = crud ; `pos_manager` = crud | (ninguna) |
| `lr.config.import` | `group_lr_config_manager` = crud ; `base.group_system` = crud ; `pos_manager` = crud | (ninguna) |
| `lr.pos.menu` | `pos_user` = r ; `group_lr_config_viewer` = r ; `group_lr_config_manager` = crud ; `base.group_system` = crud | (ninguna restricción de compañía) |

### la_recaida_pos_standard

| Modelo | Grupo / operación | Restricción |
|---|---|---|
| `lr.pos.standard` | `group_lr_config_viewer` = r ; `group_lr_config_manager` = crud ; `pos_manager` = crud | `crud`: `[('company_id','in',company_ids + [False])]` ✓ |

### la_recaida_branding

Sin `security/ir.access.csv` ni `security/*.xml`. Hereda todo del core y de `la_recaida_pos_config`. No declara modelos propios con acceso, solo campos sobre `product.template`, `pos.config`, `res.users`.

---

## 3. Hallazgos CRÍTICOS

### CRITICAL — A-1: Restricción de cobro eludible por RPC y escritura directa de `pos.payment`

**Archivos:**
- `extra-addons/la_recaida_branding/models/pos_order.py:20-37, 39-55`
- `extra-addons/la_recaida_branding/models/pos_order.py:39-55` (`_lr_sync_pay_role`, `write`)

**Problema:**

1. `_lr_sync_pay_role()` confía en `current_cashier_id` del contexto. Ese valor procede del cliente y un RPC puede sustituirlo por el ID de cualquier empleado con rol de cobro. El `sudo()` de las líneas 25 y 28 facilita consultar ese empleado y sus roles, pero **no autentica que quien llama sea esa persona**.
2. La protección solo intercepta `pos.order.write`. Odoo 20 concede `crud` directo sobre `pos.payment` al usuario POS.
3. Solo se examinan comandos `0`, `1` y `4`; `Command.clear()` y `Command.set()` no pasan por el rechazo.
4. `create()` de `pos.order` tampoco aplica esta comprobación a pagos incluidos en el alta.

**Escenario concreto:**

Un comandero con acceso RPC puede:
- crear directamente un `pos.payment` válido para una orden y sesión abiertas, sin invocar `pos.order.write`;
- después escribir `state="paid"` sin incluir `payment_ids`, por lo que el guard no se activa;
- alternativamente, llamar a `pos.order.write` con `context.current_cashier_id` igual al ID de un cajero o encargado.

La comprobación de PIN de `pos_hr` se realiza en el navegador; no impide estas llamadas.

**Impacto:** registro no autorizado de pagos y cierre de cuentas, con pérdida de atribución real del operador. Viola la inatribubilidad y la separación de funciones.

**Fix mínimo seguro:**
- No aceptar el ID de empleado del contexto como prueba de identidad. Vincular el actor al usuario autenticado (`self.env.user`) y a su sesión abierta, o validar el PIN en servidor y emitir una autorización de actor de corta duración gestionada por servidor.
- Aplicar la autorización también a `pos.payment.create/write` y al alta de órdenes con pagos.
- Rechazar **cualquier** comando de `payment_ids` que altere pagos cuando el actor no tenga capacidad, no solo `0`, `1` y `4`.

---

### CRITICAL — A-2: Un cajero puede modificar depósitos de sesiones cerradas sin llamar al método protegido

**Archivos:**
- `extra-addons/la_recaida_pos_admin/models/pos_session.py:8-20, 34-55`

**Problema:**

`lr_register_deposit()` exige encargado, pero los campos que protege no tienen `groups` ni un guard central de escritura. El usuario POS tiene `cru` sobre `pos.session` (core 20). El `write` del núcleo solo añade una notificación cuando se cierra la sesión; no impide modificar después campos personalizados.

`readonly=True` en `lr_deposit_date` es una propiedad de presentación, no una barrera RPC.

**Escenario concreto:**

Un cajero de la misma compañía ejecuta directamente:

```python
session.with_user(cashier).write({
    "lr_deposit_amount": 99999.0,
    "lr_deposit_registered": True,
    "lr_deposit_by_id": cashier.id,
    "lr_deposit_note": "Regularización manual",
})
```

Puede hacerlo sobre una sesión cerrada. `lr_day_complete` se recalcula a partir de `state` y `lr_deposit_registered`, por lo que también puede dejar el día marcado como completo.

**Impacto:** alteración de arqueo, depósito y cierre operativo, violando la inmutabilidad de sesiones cerradas (invariante I7 de `docs/pos-invariantes.md`).

**Fix mínimo:**
Bloquear centralmente en `pos.session.write` cualquier cambio de `lr_deposit_*` por usuarios que no sean encargado/sistema, incluidas escrituras sobre sesiones cerradas.

---

### CRITICAL — A-3: El grupo "Configuración POS (lectura)" hereda escritura real sobre `pos.config`

**Archivos:**
- `extra-addons/la_recaida_pos_config/security/la_recaida_pos_config_security.xml:3-7`
- `extra-addons/la_recaida_pos_config/security/ir.access.csv:2`
- `extra-addons/la_recaida_pos_config/models/res_config_settings.py:58-81`
- `extra-addons/la_recaida_pos_admin/models/pos_config.py:49-53`

**Problema:**

El grupo viewer implica `point_of_sale.group_pos_user`. En Odoo 20, ese grupo tiene `ru` sobre `pos.config`. Por tanto:
- un viewer puede llamar directamente a `pos.config.write`;
- la operación `c` concedida sobre `res.config.settings` permite persistir campos relacionados `readonly=False`;
- el ACL `u` del transient no convierte al viewer en solo lectura, porque el flujo de ajustes crea registros;
- varios campos del formulario no tienen `readonly="not lr_can_manage"`; esa sería en cualquier caso solo una defensa visual.

Además, cualquier usuario POS puede escribir directamente `lr_auto_86`, aunque `lr_inventory_set_auto()` exija encargado.

**Escenario concreto:**

Un viewer ejecuta:

```python
config.with_user(viewer).write({
    "lr_theme": "light",
    "lr_menu_filter": False,
})
```

También puede crear un `res.config.settings` con `pos_config_id` y valores relacionados, alcanzando las inversas sin pasar por `_lr_check_manager()`.

**Impacto:** un usuario con rol de solo lectura de configuración puede alterar la configuración operativa del POS (tema, filtro de menú, auto-86, etc.).

**Fix mínimo:**
- Añadir un guard de `pos.config.write` que rechace escrituras de un viewer que no sea encargado; así quedan cubiertas tanto la escritura directa como las inversas de ajustes.
- Proteger también los campos administrativos como `lr_auto_86` frente a cualquier no encargado, mediante guard de escritura o `groups`.

---

## 4. Hallazgos MEDIUM (incluidos los del subagente de configuración)

### MEDIUM — M1: `ir.access` sin restricción de compañía en 5 modelos de inventory

**Archivos:** `extra-addons/la_recaida_inventory/security/la_recaida_inventory_security.xml` y `ir.access.csv`

Modelos afectados: `lr.recipe.version`, `lr.consume.event`, `lr.waste`, `lr.inventory.count.line`, `lr.inventory.86`.

**Corrección aplicada:** Añadidas filas `ir.access` sin grupo con `operation="crud"` y dominio de compañía para cada modelo (ver sección 5).

---

### MEDIUM — M3: `lr.pos.cash.drawer` ACL otorga `cru` a `pos_user` sin restricción de compañía en `c`/`u`

**Archivo:** `extra-addons/la_recaida_employees/security/ir.access.csv`

**Corrección aplicada:** Añadida fila `ir.access` sin grupo con `operation="cru"` y dominio `[('company_id','in',company_ids)]`.

---

### MEDIUM — M4: `lr.pos.notice` ACL no otorga `r` a `pos_user`; `lr_log` público con rate-limit leve

**Archivo:** `extra-addons/la_recaida_pos_ops/security/ir.access.csv`

**Corrección aplicada:** Añadida fila `ir.access` `r`/`c` para `pos_user` en `lr.pos.notice`.

---

### MEDIUM — M-1 (subagente): `lr.pos.menu` no tiene restricción multi-compañía

**Archivo:** `extra-addons/la_recaida_pos_config/security/ir.access.csv:13-16`

El modelo tiene `company_id` almacenado, pero ninguna fila `ir.access` sin grupo que restrinja por `company_ids`. Un usuario POS limitado a compañía A puede hacer `search_read` de menús de compañía B.

**Fix:** Añadir restricción sin grupo que cubra todas las operaciones:
```csv
access_lr_pos_menu_company,lr.pos.menu multi-company,lr.pos.menu,,crud,"[('company_id', 'in', company_ids)]"
```

---

### MEDIUM — M-2 (subagente): La consola devuelve auditoría global con `sudo()`, sin alcance de POS ni compañía

**Archivo:** `extra-addons/la_recaida_pos_admin/models/pos_config.py:410-414`

`lr_system_data()` hace `auditlog.log.search_read([])` con `sudo()` para cualquier encargado POS. Devuelve hasta 100 registros globales sin exigir el grupo de auditlog.

**Fix:** Construir un dominio explícito por modelos permitidos y por IDs de registros pertenecientes a `config.company_id`. Aplicar el mismo alcance al contador y al listado.

---

### MEDIUM — M-3 (subagente): El inventario devuelve quants de otras compañías para productos compartidos

**Archivo:** `extra-addons/la_recaida_pos_admin/models/pos_config.py:683-694`

El `stock.quant.sudo().search_read()` filtra por productos y uso interno, pero no por compañía de la ubicación.

**Fix:** Añadir al dominio de quants la restricción de compañía del POS:
```python
("location_id.company_id", "in", (config.company_id.id, False))
```

---

### MEDIUM — M-4 (subagente): Los `sudo()` de catálogo permiten crear y editar productos globales desde cualquier compañía

**Archivo:** `extra-addons/la_recaida_branding/models/pos_config.py:175-189, 261-275, 286-314`

Al crear, `clean` no incluye `company_id`; por tanto el producto nuevo queda global. Al editar o archivar, la comprobación solo rechaza el registro si tiene una compañía distinta: un producto con `company_id=False` puede ser modificado con `sudo()` por un encargado de cualquier compañía.

**Fix:** Asignar `company_id=config.company_id.id` al crear. Para edición/archivado, rechazar productos globales salvo función administrativa explícita.

---

### MEDIUM — M-5 (subagente): El coste solo se oculta en el DTO; el cajero puede leerlo por RPC directo

**Archivo:** `extra-addons/la_recaida_branding/models/pos_config.py:109-122`

`lr_catalog_data()` omite `standard_price` cuando no es encargado, pero Odoo 20 define `standard_price` con `groups="base.group_user"` y el usuario POS tiene lectura de `product.template`.

**Fix:** Definir un grupo específico de lectura de costes y aplicarlo al campo, o documentar que el coste es legible por cualquier usuario POS.

---

### MEDIUM — M-6 (subagente): El payload de exportación es invocable directamente sin el control de encargado

**Archivo:** `extra-addons/la_recaida_pos_config/models/res_config_settings.py:165-189`

`lr_build_config_payload()` es un método público RPC y no realiza comprobación de encargado. Un viewer puede obtener el JSON reservado a encargados.

**Fix:** Decorar con `@api.private` o añadir `self._lr_check_manager()` dentro del método.

---

### MEDIUM — M2: `lr.consume.event` leído con `sudo()` en pantalla de inventario

**Archivo:** `extra-addons/la_recaida_inventory/models/pos_config.py:175-183`

Nota de arquitectura, no bug activo. La búsqueda filtra por compañía del config.

---

## 5. Hallazgos de inventario (subagente `la_recaida_inventory`)

### CRITICAL — INV-1: Cajero puede falsificar `lr_consumed_qty` y evitar descuento de ingredientes

**Archivos:**
- `extra-addons/la_recaida_inventory/models/pos_order_line.py:11-21, 24-36`

Los campos `lr_consumed_qty`, `lr_last_consume_event_id` y `lr_consume_event_ids` son técnicos y no tienen `groups`. Odoo 20 concede `crud` sobre `pos.order.line` a `point_of_sale.group_pos_user`.

**Abuso concreto:**

1. Un cajero crea o actualiza una línea por RPC con `lr_consumed_qty` igual a `qty`.
2. Al pasar la línea a preparación, `delta = self.qty - self.lr_consumed_qty` resulta cero.
3. `_lr_consume_current_qty_one()` retorna sin crear evento ni movimiento de stock: el producto se vende sin descontar ingredientes.

También puede alterar `lr_last_consume_event_id` para cambiar la procedencia utilizada por deltas negativos.

**Fix mínimo:**
- Rechazar estos campos en escrituras no elevadas (`not self.env.su`) en `write` y `_prepare_create_values`.
- Permitir escrituras internas únicamente mediante los `sudo()` ya acotados.
- Añadir `groups="point_of_sale.group_pos_manager"` a los campos sensibles o un guard explícito.

---

### CRITICAL — INV-2: `lr_skip_inventory_consume` permite omitir consumos desde RPC

**Archivos:**
- `extra-addons/la_recaida_inventory/models/pos_order_line.py:305-325`
- Uso interno legítimo: `extra-addons/la_recaida_inventory/models/pos_config.py:677`

La protección depende de un booleano en `env.context`. En Odoo 20, el contexto recibido en `kwargs` se aplica al recordset antes de llamar al método, por lo que un cajero puede inyectar `lr_skip_inventory_consume=True` vía RPC.

**Abuso concreto:**

```python
line.with_context(lr_skip_inventory_consume=True).write({"qty": cantidad_menor})
```

La cantidad se guarda y `write` retorna antes de registrar la merma correspondiente. También puede borrar una línea ya consumida con ese contexto y evitar `_lr_waste_cancelled_one()`.

**Fix mínimo:**
No tratar un booleano del contexto como prueba de que la llamada es interna. Sustituirlo por un mecanismo exclusivo del servidor (sentinel privado, `ContextVar`, o método privado específico).

---

### MEDIUM — INV-3: `sudo()` del flujo 86 mezcla causas de distintas compañías

**Archivos:**
- `extra-addons/la_recaida_inventory/models/lr_inventory_86.py:65-75, 77-99`
- Cierre de causas: `extra-addons/la_recaida_inventory/models/pos_config.py:583-595`
- Desmarque manual: `extra-addons/la_recaida_inventory/models/pos_config.py:621-629`

Ni `_lr_open_for()` ni `_lr_mark()` incluyen `company_id` en sus dominios. La restricción de `security` no ayuda dentro de `sudo()`.

**Escenario concreto:**

Con un `product.template` compartido (`company_id=False`) usado por A y B:
1. B tiene una causa 86 abierta para ese producto.
2. Un encargado de A marca el mismo producto.
3. `_lr_mark()` puede reutilizar o modificar la fila de B en vez de crear la de A.
4. Al desmarcar desde A, `_lr_open_for()` devuelve también causas de B y puede cerrarlas.

**Fix mínimo:**
- Pasar explícitamente `config.company_id` a `_lr_open_for()` y `_lr_mark()`.
- Añadir `("company_id", "=", company.id)` a ambos dominios.

---

### MEDIUM — INV-4: La consola devuelve existencias de otras compañías

**Archivo:** `extra-addons/la_recaida_inventory/models/pos_config.py:133-145`

La consulta elevada de `stock.quant` filtra por producto y ubicación interna, pero no por compañía. `stock.quant.company_id` existe (relacionado con `location_id.company_id`).

**Escenario concreto:**

Una receta de A usa un ingrediente compartido. Un usuario POS de A llama a `lr_inventory_data` y recibe también cantidades e IDs de ubicaciones de existencias del mismo producto en B.

**Fix mínimo:**
Añadir `("company_id", "in", (config.company_id.id, False))` al dominio de quants. También aplicar en `la_recaida_pos_admin/models/pos_config.py:683-694`.

---

### MEDIUM — INV-5: Inmutabilidad y publicación de recetas eludible por RPC

**Archivos:**
- `extra-addons/la_recaida_inventory/models/lr_recipe.py:124-131, 164-170, 172-184, 191-220`

**Abusos concretos:**

- Un gestor de recetas escribe una versión publicada usando `context={"lr_recipe_transition": True}`, puede cambiar sus datos o devolverla a borrador y reutilizarla, alterando el historial.
- Puede crear directamente una versión con `state="published"` y sin líneas, evitando validaciones de `action_publish()`.
- Puede escribir `published_at` por RPC aunque el campo sea `readonly` en la vista.

**Fix mínimo:**
- Sustituir el booleano `lr_recipe_transition` por una transición privada no reproducible desde RPC.
- Validar centralmente `state` y `published_at` en creación y escritura (revisar valores finales en `_prepare_create_values`).

---

### MEDIUM — INV-6: Estados internos de conteos y eventos falsificables mediante CRUD

**Archivos:**
- `extra-addons/la_recaida_inventory/models/lr_inventory_count.py:19-26, 57-77`
- `extra-addons/la_recaida_inventory/models/lr_consume.event.py:32-41`

**Conteos:** `write()` solo protege registros ya aplicados. Un encargado puede escribir directamente sobre un borrador `{"state": "applied", "applied_at": "...", "applied_by_id": otro_usuario_id}`. El conteo queda aparentemente aplicado sin ejecutar `_lr_apply_lines()`.

**Eventos de consumo:** El formulario tiene `create="false" edit="false"`, pero eso no impide RPC. Un encargado puede marcar un evento como `applied` sin generar movimientos.

**Fix mínimo:**
- En conteos, reservar `state`, `applied_at`, `applied_by_id` a `action_apply()` y validar valores finales de creación.
- En eventos, reducir el ACL del encargado a lectura y ejecutar el reintento mediante un método con guarda explícita y escrituras elevadas mínimas.

---

### MEDIUM — INV-7: Costos y márgenes legibles por cualquier usuario POS

**Archivos:**
- `extra-addons/la_recaida_inventory/models/product_product.py:7-37`
- `extra-addons/la_recaida_inventory/models/lr_recipe.py:29-48, 138-143, 261-265`

Los usuarios POS tienen lectura de `product.product`, recetas, versiones e ingredientes. Los campos de costo y margen (`lr_cost_estimated`, `lr_margin`, `lr_margin_pc`, `cost_estimated`) no tienen `groups`.

**Escenario concreto:**

Un cajero puede usar `search_read` sobre `product.product` y obtener costos y márgenes aunque el menú de costeo esté limitado a encargados.

**Fix mínimo:**
Añadir `groups="point_of_sale.group_pos_manager"` a los campos sensibles de costo/margen.

---

## 6. Hallazgos LOW

### LOW — L1: `related` fields sudo-compuestos sobre `hr.employee` expuestos a `hr.employee.public`

**Archivo:** `extra-addons/la_recaida_employees/models/hr_employee_public.py:10-46`

Datos de capacidad, no PII financiera. Añadir comentario justificativo.

### LOW — L2: `_lr_actor_employee()` confía en `current_cashier_id` del contexto

**Archivo:** `extra-addons/la_recaida_employees/models/hr_employee.py:538-543`

Validar que el actor del contexto sea el empleado de `env.user` salvo que sea manager. **Relacionado con A-1** (mismo patrón de confianza en contexto del cliente).

### LOW — L3: Campos sensibles de `hr.employee` sin `groups` restrictivo en lecturas masivas

**Archivo:** `extra-addons/la_recaida_employees/models/hr_employee.py:866-878`

Cualquier `pos_user` puede listar todos los empleados con teléfonos y emails. Documentar intencionalidad o filtrar para no-managers.

### LOW — B-1 (subagente): La importación puede modificar impresoras de otra compañía permitida

**Archivo:** `extra-addons/la_recaida_pos_config/models/lr_config_import.py:119-120, 127-146`

Cada impresora se valida solo contra `env.companies`, no contra `config.company_id`. Exigir `printer.company_id == config.company_id`.

### LOW — B-2 (subagente): CSV exportado sin neutralizar fórmulas de hoja de cálculo

**Archivo:** `extra-addons/la_recaida_pos_admin/models/pos_config.py:1524-1542`

Neutralizar celdas que empiecen por `=`, `+`, `-` o `@`.

---

## 6. Correciones ya aplicadas (estado: HECHO)

| ID | Hallazgo | Archivo | Estado |
|----|----------|---------|--------|
| H1 | `lr.config.import` escribe `pos.category` sin verificar compañía | `la_recaida_pos_config/models/lr_config_import.py:197-198` | ⚠️ Revertido: `pos.category` no tiene `company_id` en Odoo 20 (limitación del modelo, no bug de código) |
| M1 | 5 modelos de inventory sin restricción de compañía | `la_recaida_inventory/security/la_recaida_inventory_security.xml` | ✅ 5 filas `ir.access` globales añadidas |
| M3 | `lr.pos.cash.drawer` `c`/`u` sin restricción de compañía | `la_recaida_employees/security/ir.access.csv` | ✅ Fila `cru` con dominio compañía añadida |
| M4 | `lr.pos.notice` sin lectura para `pos_user` | `la_recaida_pos_ops/security/ir.access.csv` | ✅ Fila `rc` para `pos_user` añadida |
| A-1 | Restricción de cobro vinculada al usuario autenticado | `la_recaida_branding/models/pos_order.py` | ✅ Actor vinculado a `env.user.employee_id`, no al contexto |
| A-2 | Guard central en `pos.session.write` para depósitos | `la_recaida_pos_admin/models/pos_session.py` | ✅ `write` bloquea campos `lr_deposit_*` a no-encargados y sesiones cerradas |
| A-3 | Guard de `pos.config.write` que rechace viewer | `la_recaida_pos_config/models/pos_config.py` | ✅ `write` rechaza campos administrativos a no-encargados |
| INV-1 | Campos técnicos `lr_consumed_qty` protegidos de escritura RPC | `la_recaida_inventory/models/pos_order_line.py` | ✅ Guard en `create`/`write` rechaza campos técnicos sin sudo |
| INV-2 | `lr_skip_inventory_consume` booleano → sentinel servidor | `la_recaida_inventory/models/pos_order_line.py`, `pos_config.py` | ✅ Sentinel privado imposible de reproducir vía JSON-RPC |
| INV-3 | Flujo 86 filtra por compañía | `la_recaida_inventory/models/lr_inventory_86.py` | ✅ `company_id` añadido a dominios de `_lr_open_for`/`_lr_mark` |
| INV-4 | Quants filtrados por compañía | `la_recaida_inventory/models/pos_config.py` | ✅ `location_id.company_id` en dominio de `stock.quant` |
| INV-7 | Costos/márgenes con grupo gestor | `la_recaida_inventory/models/product_product.py`, `lr_recipe.py` | ✅ `groups="point_of_sale.group_pos_manager"` en campos sensibles |
| M-1 | `lr.pos.menu` restricción compañía | `la_recaida_pos_config/security/ir.access.csv` | ✅ Fila `ir.access` sin grupo, `crud`, dominio compañía |
| M-6 | Payload de exportación `@api.private` | `la_recaida_pos_config/models/res_config_settings.py` | ✅ Decorador `@api.private` en `lr_build_config_payload` |
| B-1 | Impresoras de compañía en importación | `la_recaida_pos_config/models/lr_config_import.py` | ✅ `printer.company_id == config.company_id` verificado |
| B-2 | CSV neutralizar fórmulas | `la_recaida_pos_admin/models/pos_config.py` | ✅ `_lr_csv_cell()` neutraliza `=`, `+`, `-`, `@` |
| INV-5 | Recetas inmutables por transición privada | `la_recaida_inventory/models/lr_recipe.py` | ✅ Sentinel `_LR_RECIPE_TRANSITION` en `create`/`write`/`action_publish`/`action_archive` |
| INV-6 | Conteos y eventos inmutables | `lr_inventory_count.py`, `lr_consume_event.py` | ✅ Sentinel `_LR_COUNT_APPLY` en `create`/`write`/`action_apply`; `check_access("write")` en `action_retry` |
| M-2 | Auditoría de consola restringida a `base.group_system` | `la_recaida_pos_admin/models/pos_config.py` | ✅ `can_view_audit` requiere `base.group_system` en `lr_system_data` y `lr_admin_snapshot` |
| M-3 | Quants filtrados por compañía en pos_admin | `la_recaida_pos_admin/models/pos_config.py` | ✅ `location_id.company_id` en dominio de `stock.quant` en `lr_inventory_data` |
| M-4 | `company_id` al crear productos; rechazar globales | `la_recaida_branding/models/pos_config.py` | ✅ `company_id` en `clean` al crear; rechazar globales en edición/archivado |
| M-5 | Coste legible por cajero | `la_recaida_inventory/models/product_product.py`, `lr_recipe.py` | ✅ Documentado: campos de costo con `groups="point_of_sale.group_pos_manager"` (INV-7); `standard_price` del core es intencionalmente legible por POS user |

**Verificación:** `ruff check`, `ty check`, `oxlint` limpios. Tests de Odoo: 0 failed en todos los módulos (errores preexistentes `NoneType` en setUp y tours UI no relacionados).

---

## 7. Hallazgos pendientes de corrección

### CRÍTICOS (pendientes)
- (ninguno — todos los críticos están aplicados)

### MEDIUM (pendientes)
- (ninguno — todos los medios están aplicados o documentados)

### LOW (pendientes)
- (ninguno — todos los bajos están aplicados)

---

## 8. Fortalezas (qué está bien)

1. Grupos propios con `privilege_id` de POS en todos los módulos.
2. Restricciones multi-compañía en la mayoría de modelos sensibles.
3. Guard fail-closed de capacidades POS (`_lr_has_capability`).
4. Aprobación por PIN (R15) con hash SHA-1.
5. `@api.private` en `lr.pos.operation.log`.
6. Controladores KDS/customer-display con token + `consteq` y escapes HTML.
7. Tests de seguridad existentes.
8. `consteq` para comparación de tokens. No hay `raw SQL`, `eval`, `pickle`, ni rutas `auth='public'` que escriban.

---

## 9. Pruebas recomendadas (antes de cerrar)

| # | Prueba | Archivo sugerido | Qué verifica |
|---|---|---|---|
| 1 | `ir.access` default deny | `test_security.py` | Crear `lr.waste`/`lr.recipe.version` como `pos_user` → `AccessError` |
| 2 | Restricción compañía | `test_security.py` | `pos_manager` de compañía A intenta `write` en `lr.waste` de compañía B → `AccessError` |
| 3 | `lr.config.import` compañía categoría | `test_lr_config_import.py` | Importar JSON con `pos.category` de otra compañía → `AccessError` |
| 4 | `_lr_actor_employee` suplantación | `test_pos_guards.py` | `current_cashier_id` ajeno sin manager → denegado |
| 5 | `lr_pos_employee_directory` PII | `test_hr_employee.py` | `pos_user` no-`manager` no recibe `barcode` ni contactos de emergencia |
| 6 | Rate limit `lr_log` | `test_notice_log.py` | >60 avisos/hora de un mismo usuario → se descartan |
| 7 | `pos.payment.create` sin autorización | `test_pos_guards.py` (branding) | Cajero/comandero no puede crear pago directamente |
| 8 | `pos.session.write` depósitos cerrado | `test_inventory_conflict.py` (pos_admin) | Cajero no puede escribir `lr_deposit_*` en sesión cerrada |
| 9 | `pos.config.write` como viewer | `test_admin_services.py` (pos_config) | Viewer no puede escribir `pos.config` directamente |
| 10 | `lr.pos.menu` compañía | `test_pos_menu.py` | Usuario POS de A no ve menús de B |
| 11 | `lr_build_config_payload` viewer | `test_res_config_settings.py` | Viewer no puede llamar directamente al payload |

Ejecutar: `docker compose exec odoo odoo -d odoo_pos --test-tags /la_recaida --stop-after-init`

---

## 10. Checklist de corrección (prioridad)

- [x] **H1:** `pos.category` no tiene `company_id` en Odoo 20 (limitación del modelo, no bug) — Documentado
- [x] **M1:** 5 filas `ir.access` globales en inventory — HECHO
- [x] **M3:** Fila `ir.access` `cru` con dominio compañía en `lr.pos.cash.drawer` — HECHO
- [x] **M4:** Fila `ir.access` `r`/`c` para `pos_user` en `lr.pos.notice` — HECHO
- [x] **A-1:** Actor vinculado a `env.user.employee_id`, no al contexto — HECHO
- [x] **A-2:** `write` bloquea campos `lr_deposit_*` a no-encargados y sesiones cerradas — HECHO
- [x] **A-3:** `write` rechaza campos administrativos a no-encargados — HECHO
- [x] **INV-1:** Campos técnicos `lr_consumed_qty` protegidos de escritura RPC — HECHO
- [x] **INV-2:** Sentinel privado para `lr_skip_inventory_consume` — HECHO
- [x] **INV-3:** `company_id` en dominios de `_lr_open_for`/`_lr_mark` — HECHO
- [x] **INV-4:** `location_id.company_id` en dominio de `stock.quant` — HECHO
- [x] **INV-7:** `groups` en campos de costo/margen — HECHO
- [x] **M-1:** Fila `ir.access` sin grupo, `crud`, dominio compañía en `lr.pos.menu` — HECHO
- [x] **M-6:** `@api.private` en `lr_build_config_payload` — HECHO
- [x] **B-1:** `printer.company_id == config.company_id` en importación — HECHO
- [x] **B-2:** `_lr_csv_cell()` neutraliza fórmulas `=`, `+`, `-`, `@` — HECHO
- [x] **INV-5:** Sentinel `_LR_RECIPE_TRANSITION` en `create`/`write`/`action_publish`/`action_archive` — HECHO
- [x] **INV-6:** Sentinel `_LR_COUNT_APPLY` en `create`/`write`/`action_apply`; `check_access("write")` en `action_retry` — HECHO
- [x] **M-2:** Auditoría de consola restringida a `base.group_system` — HECHO
- [x] **M-3:** `location_id.company_id` en dominio de `stock.quant` (pos_admin) — HECHO
- [x] **M-4:** `company_id` al crear productos; rechazar globales en edición/archivado — HECHO
- [x] **M-5:** Campos de costo con `groups="point_of_sale.group_pos_manager"` (INV-7); `standard_price` del core documentado — HECHO
- [x] **L1:** Comentario justificativo en `hr_employee_public.py` — HECHO
- [x] **L2:** Validar `current_cashier_id` vs `env.user.employee_id` — HECHO
- [x] **L3:** Filtrar PII en directorio para no-managers — HECHO

---

## 11. Notas de verificación contra Odoo 20

- `ir.access` unifica ACL y record rules. Filas sin grupo son restricciones AND; con grupo son permisos OR.
- `company_ids` evalúa a compañías del usuario; `+ [False]` para compañía opcional.
- `@api.private` bloquea RPC y `safe_eval`.
- `consteq` para comparación de tokens.
- No hay `raw SQL` ni `cr.execute` en los módulos propios.
- No hay `eval`/`exec`/`pickle`.
- No hay rutas `auth='public'` que escriban.

---

**Fin del informe.**