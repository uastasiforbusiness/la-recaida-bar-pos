# Blueprint — Endurecer gestión de empleados y capacidades POS

> **Estado (2026-12-11):** E1–E3 implementadas y probadas en `odoo_pos_test`
> (ver §13). E4/E5 quedan para Fase 5b (borrado post-KDS y piloto).
> **Base:** código al 2026-12-11, plan maestro `docs/historico/plan-personal-pos.md`
> §4.1–§4.2, verificación de Odoo 20 y contraste de industria §10.
> **Objetivo:** cerrar B1–B6 sin romper pagos, KDS, split, inventario, consola ni
> sesiones, y dejar una ruta de despliegue reversible.

---

## 1. Resumen ejecutivo

El cambio no es “un guard más” en un módulo aislado. `pos.order.line` tiene **seis
herederos** y `pos.order` otros seis; cualquier guard nuevo entra en una cadena MRO
compartida. El blueprint separa el trabajo en cinco contratos:

1. **Actor único:** `current_cashier_id` en contexto, validado contra la sesión.
2. **Rol único:** helper en `la_recaida_branding` (módulo base) que employees y
   branding consumen sin ciclo.
3. **Capacidad efectiva:** activo + rol ≠ `none` + flag, calculada por POS.
4. **Aprobación auditable:** modelo propio en employees o “cambio de cajero” nativo;
   se decide antes de tocar `pos.order`/`pos.order.line`.
5. **Caja explícita:** el cajero puede mover efectivo solo con actor de sesión,
   capacidad y motivo; se extiende el permiso del core de forma acotada.

La recomendación es **no implementar R15 con tokens en la primera entrega**. Primero
se cierran B1–B6 con el patrón actual (el encargado cambia de cajero), y la aprobación
sin cambio de sesión se evalúa después con un piloto medido.

---

## 2. Grafo de dependencias actual

```mermaid
flowchart TD
    POS[point_of_sale + pos_restaurant + pos_hr]
    BRAND[la_recaida_branding]
    EMP[la_recaida_employees]
    KDS[la_recaida_kds]
    CFG[la_recaida_pos_config]
    OPS[la_recaida_pos_ops]
    ADMIN[la_recaida_pos_admin]
    INV[la_recaida_inventory]
    STD[la_recaida_pos_standard]

    POS --> BRAND
    POS --> KDS
    BRAND --> EMP
    BRAND --> CFG
    KDS --> CFG
    BRAND --> OPS
    KDS --> OPS
    CFG --> OPS
    BRAND --> ADMIN
    KDS --> ADMIN
    CFG --> ADMIN
    EMP --> ADMIN
    OPS --> ADMIN
    KDS --> INV
    OPS --> INV
    ADMIN --> INV
    BRAND --> STD
    KDS --> STD
    CFG --> STD
    EMP --> STD
    OPS --> STD
    ADMIN --> STD
```

**Regla de oro:** `la_recaida_employees` no puede depender de `pos_ops` (pos_ops
pasará a depender de employees). Todo lo que employees necesite de KDS debe leerse
en `pos_ops`/`kds`, no importarse desde employees.

**Cambio propuesto:** `la_recaida_pos_ops` agrega `la_recaida_employees` a `depends`.
No crea ciclo: employees → branding; pos_ops → branding, kds, pos_config, employees.

---

## 3. Contratos técnicos

### 3.1 Actor

- Fuente única: `env.context["current_cashier_id"]`.
- Validación: empleado existe, activo, de la compañía del POS y, si hay sesión,
  está en `pos_session.logged_employee_ids`.
- **Nunca** inferir el actor desde `env.user.employee_id`: la cuenta POS es compartida
  y atribuiría la acción al usuario equivocado.
- Sin actor:
  - Órdenes/líneas: no se gobierna (KDS, cron, consola, backend).
  - Cobro: branding mantiene su guard fail-closed.
  - Caja: se corrige para que el popup envíe el actor (B2) y se extiende el permiso
    del core para que el cajero con capacidad pueda mover efectivo.

**RPCs que deben llevar actor explícito**

| RPC | Hoy | Acción |
|---|---|---|
| `pos.order.sync_from_ui` | Sí, core inyecta contexto | Sin cambio |
| `pos.order.cancel_order_from_pos` | **No** (solo `device_identifier`) | **B6:** patch de `PosStore.deleteOrders` para enviar `current_cashier_id` |
| `pos.session.try_cash_in_out` | **No** | Patch de popup + extensión de `_has_cash_move_permission` (decisión B) |
| `pos.order.refund()` / acciones de devolución | Flujo de sync | Sin cambio |
| `lr_split_apply` (pos_ops) | No | Contexto de bypass estructural o actor explícito |
| KDS `/kds/set` | No | Sin actor: no se gobierna |
| Consola/admin | No | Sin actor: no se gobierna |

### 3.2 Rol

Mover la precedencia a `la_recaida_branding`:

```text
pos.config._lr_employee_role(employee) ->
  manager por group_pos_manager
  > supervised
  > cashier
  > restrictive
  > manager por lista
  > none
```

- Employees `_lr_role_for` delega en ese helper.
- Branding `_lr_sync_pay_role` delega en el mismo helper.
- Se elimina la lista `LR_PAY_ROLES` duplicada en JS/Python y se consume
  `lr_can_pay` con fallback al rol.
- Tests de equivalencia por precedencia y por POS manager sin lista.

### 3.3 Capacidad efectiva

```text
effective(cap, employee, config) =
    employee.active
    and role(employee, config) != "none"
    and employee[cap]
```

- Se aplica en `_lr_has_capability` y en la UI.
- Al pasar a `none` o archivar, se aplica preset vacío además del cálculo efectivo.
- `lr_can_take_orders` deja de bloquear `payment_ids`.
- `price_type` y `discount` discriminan precio manual vs automático.

### 3.4 Aprobación

**Opción A (recomendada para v1): cambio de cajero nativo.**
- El encargado se loguea con su PIN, ejecuta la acción y vuelve.
- Se registra el actor real; no se añaden campos ni tokens.
- Motivo obligatorio en la UI para descuento sobre tope, reembolso, precio y caja.
- Coste: fricción operativa; se mide en QA.

**Opción B (fase posterior): token de aprobación.**
- Modelo `lr.employee.approval` en employees: solicitante, aprobador, acción,
  config, orden/línea, motivo, token único, expiración, estado, compañía.
- RPC `lr_request_approval` valida rol/capacidad/PIN del aprobador y crea el token.
- El guard consume el token una sola vez; el token viaja en un campo de la línea o
  de la orden (implica migración de `pos.order`/`pos.order.line`) o en contexto por
  operación.
- **No funciona offline**; si el POS está sin red, la acción sensible se bloquea o
  se difiere.
- Requiere ACL, reglas multi-compañía, índice por token y regla de `auditlog` en
  pos_admin.

**Decisión cerrada (2026-12-11):** A para v1. B queda como piloto posterior si la
fricción operativa lo justifica; no se añaden campos a `pos.order` en E1–E5.

---

## 4. Cambios por módulo

| Módulo | Archivos | Cambio | Riesgo |
|---|---|---|---|
| `la_recaida_branding` | `models/pos_order.py`, `models/pos_config.py` (nuevo helper), `static/src/js/pos_sidebar.js`, tests | Helper único de rol; guard de cobro delega; UI de cobro lee `lr_can_pay`; tests de rol | Medio: toca el cobro |
| `la_recaida_employees` | `models/hr_employee.py`, `hr_employee_public.py`, `res_users.py` (nuevo), `pos_order.py`, `pos_order_line.py`, `pos_session.py`, `views/hr_employee_views.xml`, `security/*`, `hooks.py`, `static/src/js/cash_move_*`, tests | Campos nuevos, preset, capacidad efectiva, guards B1–B6, extensión de caja, backfill, aprobaciones (si B) | Alto: autoridad de personal |
| `la_recaida_pos_ops` | `models/pos_order_line.py` (guard post-KDS), `models/pos_order.py` (contexto), `models/split_check.py` (bypass estructural), `__manifest__.py`, tests | Lee `kds_sent_at`; delega capacidad; no bloquea split/recompute interno | Alto: KDS y split |
| `la_recaida_kds` | Sin cambios de lógica | Solo se prueba que create/write/unlink siguen imprimiendo y marcando eventos | Bajo |
| `la_recaida_inventory` | Sin cambios de lógica | Probar que consumo/merma sobreviven a create/write/unlink y rollback | Bajo |
| `la_recaida_pos_admin` | `models/auditlog_rule.py`, tests | Regla de auditoría para aprobaciones (si B); reporte de roles sin cambios | Bajo |
| `la_recaida_pos_config` | Sin cambios | Vista de roles sigue siendo lectura; constraint ya existe | Nulo |
| `la_recaida_pos_standard` | Sin cambios | KDS apagado ⇒ `kds_sent_at` falso ⇒ borrado “no enviado” | Bajo |

---

## 5. Cadena MRO: dónde entra cada guard

### `pos.order.line.create`

Orden efectivo (uno de los posibles; el orden exacto depende de la carga de módulos):

```text
inventory.create -> pos_ops.create -> employees.create (nuevo)
  -> kds.create -> core.create
```

- No se debe asumir un orden fijo entre módulos independientes. La regla es:
  employees valida **antes** de `super()` y KDS imprime **después** de su propio
  `super()`, así que el guard queda antes de la impresión en cualquier orden.
- Inventory solo fija `company_id`; no hay efecto sensible.
- KDS marca `kds_sent_at` después de crear; el guard de write no reacciona a ese campo.
- Prueba obligatoria: una línea rechazada no genera ticket ni evento de inventario.

### `pos.order.line.write`

- Employees guard corre en la cadena; KDS/inventory escriben `kds_*`/consumo.
- Los writes internos (`lr_kds_event`, `lr_consumed_qty`, `kds_sent_at`) no llevan
  campos sensibles y no deben evaluar capacidad.
- Los writes de `qty`/`discount`/`price_unit` sí.
- El guard debe ignorar `price_type='automatic'` (B5).

### `pos.order.line.unlink`

- Inventory registra merma antes de `super()`; si employees rechaza después, la
  transacción revierte también la merma.
- KDS recoge tickets antes de `super()`; si hay rechazo, no imprime.
- No usar `sudo()` ni saltos de contexto para “arreglar” el orden.

### `pos.order.write`

- Employees corre antes que branding (employees depende de branding).
- B3: `lr_can_take_orders` solo aplica si `lines` está en `vals` o al crear la orden;
  no bloquea `payment_ids` ni `state='paid'`. El cobro es de branding; la cancelación
  es de `lr_can_delete_order`.
- `pos_ops.write` llama `_compute_prices` con `lr_skip_pos_write=True`; employees debe
  honrar ese contexto o pos_ops debe usar `lr_skip_capacity_check=True`. **Decisión:
  estandarizar un solo contexto `lr_skip_capacity_check` para escrituras internas.**

### `pos.order.cancel_order_from_pos`

- El core manda solo `device_identifier`; sin `current_cashier_id`, el guard de
  cancelación no puede atribuir la acción (**B6**).
- Fix: patch de `PosStore.deleteOrders` para añadir `current_cashier_id` al contexto,
  o validar el actor desde `pos.session.logged_employee_ids` en el servidor cuando
  el RPC venga de la vista de órdenes.
- Prueba: cajero sin `lr_can_delete_order` no cancela desde la vista de órdenes;
  encargado sí; backend/consola no se bloquea.

### `pos.session.try_cash_in_out`

- Employees override corre antes de core.
- Con actor: valida capacidad y sesión.
- Core sigue exigiendo manager/Billing. Decisión §4.2 del plan: caja solo manager
  (v1) o extensión explícita.

---

## 6. Efectos en el resto del proyecto

### 6.1 Cobro y branding

- El guard de employees no debe bloquear `payment_ids`; el cobro sigue en branding.
- El helper de rol elimina la divergencia “none → supervised” y el fallback
  `"manager"` sin contexto.
- Prueba: comandero no cobra; cajero con `take_orders=false` sí cobra si `pay=true`;
  sin contexto se deniega en branding.

### 6.2 KDS

- `kds_sent_at` es la fuente para “enviada”.
- KDS apagado en el perfil estándar ⇒ todas las líneas cuentan como no enviadas.
- El guard post-KDS vive en pos_ops y no modifica impresión, estados ni tablero.
- Prueba: borrar línea enviada con aprobación; borrar no enviada sin aprobación;
  ticket de cancelación parcial sigue funcionando.

### 6.3 Split check

- `lr_split_apply` copia líneas con `copy()` y mueve `order_id`; si la línea original
  tenía `price_type='manual'`, el guard B1 podría interpretar la copia como un precio
  manual nuevo.
- **Fix:** `lr_split_apply` usa `with_context(lr_skip_capacity_check=True)` para sus
  writes/copias estructurales. La autorización de split sigue siendo su propio guard
  (`lr_split_require_*`).
- Prueba: cajero divide una cuenta con línea de precio manual sin `lr_can_change_price`
  y la división funciona; el precio no cambia.

### 6.4 Inventario

- El consumo se dispara en create/write/unlink; el guard debe ser previo o revertir
  limpio.
- No se cambia `lr_skip_inventory_consume`.
- Prueba: reembolso rechazado no crea consumo/merma; cancelación normal sigue
  registrando merma; unlink rechazado no deja eventos.

### 6.5 Consola y reportes

- `pos_admin` guarda roles delegando en employees; los nuevos presets se aplican
  automáticamente.
- `lr_system_data` sigue leyendo las cuatro listas; no requiere cambios.
- Si B (token) se implementa, agregar regla `auditlog` y columna de aprobaciones en
  el reporte; si A, no hay cambio.

### 6.6 Offline

- La UI debe prevalidar capacidad antes de crear una línea sensible.
- Con la opción A (cambio de cajero), el encargado puede entrar sin red y la orden
  se sincroniza después con su actor; con la opción B (token), la aprobación exige
  servidor y no está disponible offline.
- Si una acción se cuela, el servidor la rechaza al sincronizar. La orden debe quedar
  en borrador y el POS mostrar un error accionable, nunca perder la cuenta.
- Prueba de sincronización con orden offline + línea no permitida.

### 6.7 Rendimiento

- `_lr_has_capability` no debe buscar `pos.config` por cada línea: calcular una vez
  por orden/sync y pasar el resultado.
- El guard de create/write no debe hacer `search_count` por línea.
- Presupuesto: costo constante por orden, independiente del número de líneas.
- Prueba de 100 líneas en un solo sync con conteo de queries.

### 6.8 Auditoría y datos

- `auditlog` ya audita `hr.employee`; los cambios de capacidad quedan cubiertos.
- Si B: `lr.employee.approval` con ACL de managers, regla multi-compañía y regla
  `auditlog` en pos_admin.
- PIN nunca en logs, ni en `payload` de operaciones.

### 6.9 Caja (decisión B: el cajero sí mueve efectivo)

- B2 no basta con restringir: el core exige manager/Billing y el preset del cajero
  dice que sí. Hay que **extender** `res.users._has_cash_move_permission` en
  employees:
  - con `current_cashier_id` válido, sesión abierta y `lr_can_cash_in_out`, permite;
  - sin actor, conserva la comprobación nativa (manager/Billing);
  - nunca permite a un empleado revocado.
- La UI de caja se ajusta para mostrarse/ocultarse según `lr_can_cash_in_out`, no
  solo por el flag estático de carga.
- El servidor sigue siendo la frontera: el popup envía actor, `try_cash_in_out`
  valida que el actor esté en `logged_employee_ids` y conserve la capacidad, y el
  core conserva su validación cuando no hay actor.
- **Desviación implementada:** no se exige que el `partner_id` del movimiento sea
  el del empleado. En Odoo 20 el popup envía `pos.user.partner_id` (el partner del
  usuario de Odoo), no el del empleado; compararlos rompería caja para empleados sin
  usuario. La atribución queda por sesión + empleado logueado + capacidad, que es
  el mismo modelo de confianza del login POS.
- Pruebas: cajero con capacidad mueve caja; cajero revocado no; sin contexto cae a
  core; encargado y usuario contable siguen funcionando; queda registro del actor.
- Riesgo residual: el actor viaja en el contexto del cliente, igual que la atribución
  de una venta. No es una prueba criptográfica; se acepta el mismo modelo de confianza
  del login POS y se mitiga validando `logged_employee_ids` y capacidad efectiva.
- Riesgo: ampliar una comprobación del core. Mitigación: hacerlo solo en employees,
  con actor y capacidad, y cubrirlo con tests de regresión de caja.

---

## 7. Migración y backfill

1. Campos aditivos en `hr.employee`; sin migración de datos obligatoria.
2. Presets:
   - `lr_can_delete_unsent_line`: `True` en los cuatro roles.
   - `lr_can_delete_sent_line`: `False` salvo manager.
   - `lr_blind_cash_close`: `True` manager, `False` resto.
   - `lr_can_cash_in_out`: según decisión §4.2.
3. Migración del campo viejo `lr_can_delete_line`:
   - `lr_can_delete_sent_line = lr_can_delete_line` para conservar la política actual.
   - `lr_can_delete_unsent_line = True`.
   - Mantener `lr_can_delete_line` una versión como campo obsoleto (oculto en vista),
     sin borrarlo en el mismo despliegue.
4. Backfill idempotente:
   - Extender `_lr_role_preset` y `_lr_backfill_role_presets`.
   - El `post_init_hook` ya ejecuta el backfill; el script manual sigue sirviendo.
5. Espejo público:
   - Añadir los campos nuevos a `hr.employee.public` con `compute_sudo=True`.
6. Carga POS:
   - Añadir los campos nuevos a `_load_pos_data_fields`.
7. Verificación:
   - Dry-run del backfill en `odoo_pos_test`; comparar conteos antes/después.
   - No commitear PINs ni datos reales.

---

## 8. Orden de despliegue

1. **Backup** de `odoo_pos` y verificación de restore en staging.
2. `-u la_recaida_branding,la_recaida_employees`:
   - helper de rol, campos, modelo/ACL (si B), backfill.
3. `-u la_recaida_pos_ops,la_recaida_pos_admin`:
   - dependencia employees, guard post-KDS, split, auditoría.
4. `-u la_recaida_pos_standard,la_recaida_inventory` (solo si sus tests lo requieren;
   no hay cambios de lógica).
5. Hard reload del POS / limpiar service worker.
6. Smoke test en caja 2:
   - login, venta normal, descuento permitido, descuento sobre tope, reembolso,
     caja con cajero (B), caja con encargado, split, KDS, cancelación, cierre de sesión.
7. Modo observación:
   - `ir.config_parameter` `la_recaida_employees.guard_mode = log` durante un turno.
   - Revisar logs de “would deny”; corregir falsos positivos.
8. Cambiar a `enforce`; repetir smoke test.

**Rollback:** revertir código y `-u`; los campos nuevos quedan inertes. Si B, las
aprobaciones históricas permanecen; no se borran.

---

## 9. Matriz de pruebas

| Módulo | Prueba | Qué protege |
|---|---|---|
| employees | B1 reembolso creado por cajero sin capacidad | Devolución no autorizada |
| employees | B1 línea nueva con descuento sobre tope | Fuga por descuento |
| employees | B1 línea nueva con precio manual | Cambio de precio |
| employees | B5 lista de precios automática no bloqueada | Operación normal |
| employees | B2 caja con capacidad concedida y revocada | Efectivo |
| employees | B3 cobro con `take_orders=false` y `pay=true` | Caja no se atora |
| employees | B4 empleado a `none` en sesión | Revocación real |
| employees | B6 cancelación desde la vista de órdenes por cajero | Cancelación no autorizada |
| employees | Rol/precedencia y preset | Autoridad de rol |
| branding | Helper de rol vs core; comandero no cobra; sin contexto deniega | Cobro |
| pos_ops | Split con línea manual; KDS borrado; recompute interno | Split/KDS |
| kds | Create rechazado no imprime; cancelación parcial sigue | Comandas |
| inventory | Reembolso/cancelación/unlink y consumo | Inventario |
| pos_admin | Delegación de roles; auditoría de aprobación (si B) | Consola |
| pos_standard | KDS apagado ⇒ borrado no enviado permitido | Perfil estándar |
| performance | 100 líneas, queries constantes | Hora pico |

Comandos: `ruff`, `ty`, `oxlint`, `semgrep`, `lsp diagnostics`, suite Odoo por módulo
en `odoo_pos_test`, tours JS de login/cobro/permisos.

---

## 10. Riesgos y mitigaciones

| Riesgo | Impacto | Mitigación |
|---|---|---|
| Guard B1 valida después de `super()` | Ticket de línea rechazada | Validar antes de `super()` en employees; test |
| Guard B3 bloquea cobro | Caja detenida | Acotar a líneas/estado; test de cobro con autor distinto |
| Split copia precio manual | División bloqueada | Bypass estructural en `lr_split_apply`; test |
| Recompute de pos_ops dispara guard | Falso positivo en hora pico | Contexto único `lr_skip_capacity_check`; test |
| Caja core exige manager/Billing | Cajero no puede mover efectivo | **Decisión B:** extender `_has_cash_move_permission` con actor + capacidad; UI por capacidad; tests |
| Extensión de caja demasiado amplia | Cualquiera mueve efectivo | Solo con actor de sesión válido + `lr_can_cash_in_out`; sin actor, core |
| Aprobación offline | Acción imposible o rechazo tardío | Precheck UI; bloqueo explícito; no prometer R15 offline |
| Cancelación sin actor (B6) | Cajero cancela sin capacidad | Patch `deleteOrders`; test de cancelación desde órdenes |
| Campos nuevos sin espejo público | POS no abre | `hr.employee.public` + `_load_pos_data_fields`; test de carga |
| Backfill toca empleados en sesión | Cambio de permisos en vivo | Ejecutar en ventana; dry-run; log mode |
| Doble autoridad de rol | Divergencia employees/branding | Helper único en branding; tests |
| Modelo de aprobación mal ACL | Fuga de datos | ACL managers, record rule compañía, auditlog |

---

## 11. Secuencia y esfuerzo

| Entrega | Contenido | Esfuerzo |
|---|---|---|
| E1 | Helper de rol en branding + tests | 1 día |
| E2 | B1–B6 en employees + backfill + espejo público | 2–3 días |
| E3 | B2 cash move (contexto + extensión de permiso + UI) + pos_ops dependency + split context | 1–2 días |
| E4 | Guard post-KDS en pos_ops + defaults R12 | 1–2 días |
| E5 | QA cruzada, modo log, despliegue y enforce | 1–2 días |
| E6 (opcional) | Aprobación con token (B) y reporte | 2–3 días |

**Total núcleo:** 7–10 días. **Con aprobación por token:** +2–3 días.

---

## 12. Decisiones cerradas (2026-12-11)

| # | Decisión | Resultado | Efecto en el blueprint |
|---|---|---|---|
| 1 | Caja | **B:** cajero también, con actor + capacidad + motivo + auditoría | Se agrega `models/res_users.py` y parches de UI de caja; E3 sube de riesgo |
| 2 | Promociones | Lista de precios (`price_type='automatic'`) | R11 usa `price_type` y no toca promos publicadas |
| 3 | Borrar línea enviada | Siempre aprobación en v1 | R12 arranca estricto; se afina después |
| 4 | Aprobación | **A:** cambio de cajero primero; token después | R15 se pospone; no se añaden campos a `pos.order` en E1–E5 |
| 5 | `lr_can_delete_line` | Conservar oculto una versión | Migración con campo obsoleto y limpieza posterior |

Con esto, E1–E5 quedan desbloqueadas. La única decisión que añade trabajo inmediato
es la caja (B), que ya está reflejada en E3 y en la matriz de pruebas.

---

## 13. Implementado el 2026-12-11 (E1–E3)

| Entrega | Archivos | Qué quedó |
|---|---|---|
| Capacidad efectiva (B4) | `models/hr_employee.py` | `_lr_has_capability` exige activo + rol != `none` + flag; preset vacío para "sin rol"; `write(active=False)` retira roles y capacidades en todos los POS, venga de POS o de RRHH |
| Actor y sesión | `models/hr_employee.py` | `_lr_actor_open_session` (sudo) valida `logged_employee_ids`; resolución de config por listas de rol cuando no se pasa POS |
| Líneas (B1/B5) | `models/pos_order_line.py` | Guard compartido create/write; `price_type='manual'` es el único override; `discount > 0` cuenta contra tope; `qty < 0` exige `lr_can_refund` |
| Orden (B3/B4/B6) | `models/pos_order.py` | `take_orders` solo en alta y cambio de líneas; cobro exige `lr_can_pay` efectivo; cancelación resuelve actor y reinyecta contexto |
| Caja (B2) | `models/res_users.py`, `models/pos_session.py`, `static/src/js/pos_actor_patches.js` | Permiso extendido con actor + capacidad + sesión; popup envía actor; botón visible por capacidad |
| Cancelación (B6) | `static/src/js/pos_actor_patches.js` | `deleteOrders` inyecta `current_cashier_id` solo en `cancel_order_from_pos` y restaura el servicio |
| Split | `la_recaida_pos_ops/models/split_check.py` | Escrituras estructurales con `lr_skip_capacity_check`; no bloquea mover/copiar líneas |
| R16 | `models/hr_employee.py`, `models/pos_session.py`, `models/hr_employee_public.py`, `static/src/js/pos_blind_close.js`, `static/src/xml/pos_blind_close.xml` | `lr_blind_cash_close` (manager `True`, resto `False`); el servidor omite el efectivo esperado y su desglose al actor sin permiso, el conteo no se prellena y la diferencia aparece al teclear. Tours QA opt-in |
| R12 | `models/hr_employee.py`, `models/pos_order_line.py`, `models/hr_employee_public.py`, `la_recaida_pos_ops/models/pos_order_line.py`, `models/operation.py`, `la_recaida_pos_ops/static/src/js/delete_sent_line.js` | `lr_can_delete_unsent_line` (True en los cuatro roles) y `lr_can_delete_sent_line` (False salvo manager). El guard post-KDS vive en `pos_ops` (depende de employees); desde R12 v2 el motivo es obligatorio y `lr_delete_sent_line` permite aprobar con PIN de encargado sin cambiar de cajero. Registra `delete_sent_line` con producto, cantidad, estado, solicitante, aprobador y motivo. `lr_can_delete_line` queda obsoleto y oculto |
| R13/R14 | `models/lr_overtime.py`, `models/res_company.py`, `models/hr_employee.py`, `data/lr_overtime_thresholds.xml`, `views/lr_overtime_views.xml`, `security/ir.access.csv` | Tabla año → jornada (48/46/44/42/40 en 2026–2030) como datos `noupdate`, `lr_overtime_breakdown` lee el calendario del empleado y topa con la jornada vigente; doble/triple (12/4) y tolerancia por compañía |
| R15 | `models/hr_employee.py` (`_lr_approver_from_pin`, `_lr_approver_from_context`), `models/pos_order_line.py`, `models/pos_order.py`, `models/pos_session.py`, `models/res_users.py`, `static/src/js/pos_approval.js`, `la_recaida_pos_ops/models/pos_order_line.py`, `la_recaida_pos_ops/static/src/js/delete_sent_line.js` | Aprobación por acción con SHA-1 del PIN del encargado, sin abrir su sesión; registra solicitante, aprobador y motivo en `lr.pos.operation`. Cubre borrado post-KDS, descuento sobre tope, reembolso, precio, cancelación y caja. En descuento también se valida el tope del aprobador |
| Pruebas | `tests/test_pos_guards.py` | 23 pruebas P0 (B1–B6, caja, archivo, skip context) |

**Desviaciones respecto al blueprint:**

- Los tres parches JS se consolidaron en `pos_actor_patches.js` (caja, botón y
  cancelación) en vez de tres archivos.
- Se agregó `_lr_check_pay_capability` en employees: branding decide por rol y no
  puede depender de employees (ciclo), así que el override manual `lr_can_pay=False`
  se hace valer en el módulo dueño de la capacidad.
- `cancel_order_from_pos` se implementó en servidor **y** en cliente: el cliente
  manda el actor; el servidor resuelve el caso de una sesión con un solo empleado y
  deniega la llamada del POS sin actor.
- R12 llegó en la misma entrega: sí agrega campos (`lr_can_delete_unsent_line`,
  `lr_can_delete_sent_line`). No se creó migración de valor del campo viejo: el
  backfill por rol sobrescribe presets y los overrides manuales se revisan en la
  ficha tras el despliegue. R16 también llegó: oculta el esperado en servidor, no
  solo en la UI, y queda opt-in en los tours de QA.
- R15 no llegó como piloto de tokens sino como aprobación por PIN del encargado
  en la misma pantalla. El contexto de aprobación viaja en el sync (descuento,
  precio, reembolso), en la cancelación y en la caja; el servidor resuelve al
  aprobador por el SHA-1 del PIN y exige motivo de 3+ caracteres. R13/R14 sí se
  adelantaron: la tabla por año es dato editable, no constantes.

**Evidencia:** `ruff`, `ty` y `oxlint` limpios; 141 tests post-install de employees
y pos_ops en verde (incluye overtime, R12 v2 y R15 en seis acciones); regresión de branding, pos_ops, kds, inventario, pos_config, pos_standard
y pos_admin en verde salvo 5 fallos preexistentes de `TestCustomerDisplay` por datos
residuales en `odoo_pos_test` (se reproducen con los cambios revertidos).
