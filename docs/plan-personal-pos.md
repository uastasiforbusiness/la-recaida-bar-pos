# Plan maestro — Gestión de personal en POS (La Recaída)

> **Objetivo:** convertir `la_recaida_employees` en la capa única de personal del POS:
> identidad por empleado, roles exclusivos, asistencia desde el POS y UI táctil propia,
> sin tocar el core de Odoo ni addons de terceros.
>
> **Base verificada:** fuente Odoo 20.0 (`reference/odoo-20.0/addons/pos_hr`,
> `pos_hr_restaurant`, `point_of_sale`), tu módulo actual, análisis de módulos
> comunitarios (2026-12-09) y contraste con industria/STPS (2026-12-11, §10).
> Referencias: `docs/pos-invariantes.md`, `AGENTS.md` (reglas duras),
> `skill://odoo-pos-20`, `skill://odoo-guidelines`, `skill://pos-restaurante`.

---

## 1. Principios (no negociables)

1. **Core intacto.** Todo vive en `extra-addons/la_recaida_employees/` (y, solo si hace
   falta, en un `la_recaida_pos_ops` ya existente). Nada en `odoo/odoo` ni terceros.
2. **`pos_hr` 20.0 es la autoridad de identidad y roles.** No se reimplementan PIN,
   gafetes ni la matriz de permisos: se hereda. Tu módulo aporta la capa operativa.
3. **Seguridad en servidor.** La UI puede esconder botones (UX), pero toda regla
   sensible se valida en Python con grupos. Ningún booleano tipo
   `hide_pos_payment` como frontera de seguridad (patrón del módulo comunitario,
   descartado).
4. **Sin fugas de credenciales/PII.** PIN/gafete solo viajan hasheados a la caja
   (`pos_hr`). En el directorio, gafete y contacto de emergencia solo salen para
   encargados. `work_phone`/`work_email` son públicos por diseño de Odoo
   (`hr.employee.public`): no se tratan como secreto, pero no se añaden campos
   privados nuevos al POS. Nada de PINs en claro en logs, tests ni fixtures reales.
5. **Dinero y propinas.** La atribución por empleado usa `pos.order.employee_id`
   (lo fija `pos_hr` al agregar línea y al validar). La propina se atribuye al
   empleado de la orden y permanece separada de la venta (regla dura nº 3).
6. **Idempotencia y doble clic.** Toda acción mutante del POS (asistencia, guardado,
   archivado) es segura ante reintentos: el JS bloquea el doble envío
   (`state.saving`) y el servidor valida el estado esperado.
7. **Verificación antes de cerrar.** Lint/tipado + tests Odoo del módulo en contenedor;
   ningún reinicio ni `-u` en producción sin confirmación explícita.

## 2. Estado actual (línea base 2026-12-11)

`la_recaida_employees` ya resuelve, con servidor validando:

- Identidad por empleado con PIN/gafete, cuatro roles exclusivos y `role_locked`
  para POS managers (sobre `pos_hr`, sin reimplementarlo).
- Directorio por POS (`lr_pos_employee_directory`): búsqueda, filtro por rol,
  activos/archivados, asistencia del día, ventas y propinas del día, opciones de
  puesto/departamento.
- Alta/edición/archivado (`lr_pos_employee_save`, `lr_pos_employee_archive`) con
  PIN 4–6 dígitos único por compañía, gafete validado, foto ≤ 2 MB, roles
  exclusivos y rechazo de archivo con turno o sesión abiertos.
- Asistencia accionable (`lr_pos_employee_attendance`): check-in/out idempotente,
  propio o por encargado, horas del día con turnos nocturnos.
- Pantalla propia “Personal” (tarjetas, stats, filtro, drawer, permisos) y grid de
  avatares en el login nativo.
- Capacidades `lr_can_*` con preset por rol, override individual y guards de
  servidor para cobro, descuento, precio, reembolso, cancelación y caja; la
  capacidad efectiva exige activo + rol y la caja ya atribuye al cajero (B2).
- Grupos viewer/manager, espejo en `hr.employee.public`, backfill y auditoría.

**Huecos cerrados en Fase 1** (2026-12-11, detalle en §4.1 y
`docs/blueprint-empleados-capacidades.md`): B1 creación de líneas sin guard,
B2 caja sin actor, B3 `take_orders` bloqueando cobro, B4 capacidades residuales
al quitar rol/archivar, B5 confusión precio automático vs manual, B6 cancelación
sin actor. Cerrados después el 2026-12-11: R12 v2 (motivo obligatorio), R15
(PIN de encargado en la misma pantalla para borrar línea enviada, descuento
sobre tope, reembolso, precio, cancelación y caja) y R13/R14 (jornada y horas
extra por año). Sigue abierta la UI de presets que todavía se infiere del
directorio.

## 3. Arquitectura objetivo

```mermaid
flowchart LR
    subgraph POS [Caja POS]
        LOGIN[LoginScreen pos_hr<br/>PIN / gafete]
        SWITCH[CashierSelectionPopup<br/>avatar + lock]
        REG[ProductScreen / Payment]
        PERS[LrEmployeeScreen<br/>gestión]
    end
    subgraph SRV [Servidor]
        POSHR[pos_hr 20.0<br/>roles + matriz de permisos]
        EMP[hr.employee<br/>la_recaida_employees]
        ATT[hr.attendance]
        ORD[pos.order.employee_id]
    end
    LOGIN --> POSHR
    SWITCH --> POSHR
    REG --> POSHR
    REG --> ORD
    PERS --> EMP
    EMP --> ATT
    EMP -. lee .-> ORD
```

- **Identidad/roles/autorización:** `pos_hr` (sin cambios).
- **Operación de personal:** `la_recaida_employees` (directorio, save, attendance,
  archive, capacidades y guards).
- **Datos:** `hr.employee`, `hr.attendance`, `pos.config` (4 campos de rol),
  `pos.order.employee_id`, `pos.session.logged_employee_ids`. Sin modelos nuevos
  salvo decisión explícita en Fase 5 (propinas). El estado de envío a KDS se lee
  (`kds_sent_at`) desde `pos_ops`/`kds`, sin cambiar el flujo de preparación.

## 4. Reglas de negocio a implementar (resumen normativo)

| # | Regla | Fuente de verdad |
|---|---|---|
| R1 | Se loguea el empleado (PIN/gafete hasheados), no el usuario; Lock ≠ cerrar caja | `pos_hr` |
| R2 | 1 empleado = 1 rol; POS manager solo puede ser encargado | `pos_config._pos_apply_exclusive_role` |
| R3 | Matriz de permisos según §“Matriz” del análisis; supervisado no valida pago | `access_right_plugin.js` |
| R4 | La orden pertenece a quien cobra (`employee_id` al validar); ventas/propina siguen a ese empleado | `order_payment_validation.js` + `pos_payment.employee_id` related |
| R5 | No archivar/borrar con turno o sesión abiertos; al archivar se retiran roles | Tu módulo (ya hecho) |
| R6 | PIN único por compañía entre activos; gafete único global (constraint `unique (barcode)` del core + validación amable del módulo) | Core `hr` + tu módulo |
| R7 | `barcode`, contacto de emergencia y datos privados solo para encargados; `work_phone`/`work_email` son públicos por diseño de Odoo (`hr.employee.public`) | Tu módulo + core `hr` |
| R8 | Asistencia: entrar/salir lo puede pedir el propio empleado autenticado en caja; corrección manual solo encargado; nunca dos check-in abiertos | `hr_attendance` + Fase 2 |
| R9 | Propina separada de la venta; se atribuye al `employee_id` de la orden, jamás como producto gravado | `AGENTS.md` regla 3, invariante I5 |
| R10 | Precedencia de roles: documentar la quirk (`restrictive` antes que `manager_employee_ids`) y cubrirla con test; no parchear el core | `pos_hr/models/hr_employee.py:40-60` |
| R11 | Descuentos **publicados** (happy hour, 2×1, promo de lista) quedan fuera del tope de `lr_discount_limit_pct`; el tope gobierna solo el descuento **manual** sobre la línea o la cuenta | Toast `3.1 Discounts` (manager-level vs “any user”) + §10 |
| R12 | Borrar línea se divide en dos permisos: **antes** de enviar a KDS (libre para quien toma órdenes) y **después** de enviar (requiere motivo + aprobación de encargado) | Fleksa/Tabres + MAC5 §3.4 + invariantes I13/I14 |
| R13 | La jornada laboral semanal parametrizada (48 h hoy; 46 h en 2027; 44 en 2028; 42 en 2029; 40 en 2030) debe leerse de `resource_calendar_id`, nunca de una constante | Reforma LFT/STPS §10 |
| R14 | Las reglas de horas extra usan como umbral la jornada ordinaria vigente: 49 hoy, 47 en 2027, 45 en 2028, 43 en 2029 y 41 en 2030; con tope de 12 al doble y 4 al triple | Reforma LFT/STPS §10 |
| R15 | Aprobación de encargado por **acción** (no sesión abierta del manager), en ≤ 6 dígitos, registrando solicitante, aprobador, motivo y timestamp | Fleksa/Tabres + OWASP §10 |
| R16 | Arqueo ciego opcional: cerrar caja sin ver el monto esperado, salvo permiso explícito | Toast `3.17 Cash Drawers (Blind)` vs `3.18 (Full)` |

### 4.1 Bypasses detectados (verificación de código 2026-12-11) — cerrados en Fase 1

Durante la revisión web+fuente se confirmaron **seis** fallas de enforcement en el
código actual. **Todas entraron como P0 de la Fase 1 y quedaron cerradas el
2026-12-11**; ninguna se cierra con UI sola (OWASP: la autoridad es el servidor,
`create` también). La columna “Fix” documenta lo implementado; el detalle de
pruebas está en `tests/test_pos_guards.py`.

| # | Bypass | Dónde | Causa raíz | Fix |
|---|---|---|---|---|
| B1 | Descuento, tope %, cambio de precio y reembolso **no se validan al crear líneas** | `pos_order_line.py` solo sobrescribe `write`/`unlink` | El flujo de sync de Odoo 20 usa comandos `(0, 0, vals)` sobre `pos.order.lines`; eso dispara `create`, no `write`. Un reembolso crea líneas nuevas con `qty < 0` | Sobrescribir también `create` con el mismo guard, o centralizar en un `_lr_check_line_action(vals, is_create)` llamado por los tres métodos. Discriminar precio manual con `price_type == 'manual'` y descuento manual con `discount` |
| B2 | `lr_can_cash_in_out` **no gobierna nada** | `pos_session.try_cash_in_out` + `res.users._has_cash_move_permission` | El RPC del popup de caja no viaja con `current_cashier_id` (core solo lo inyecta en `getSyncAllOrdersContext`). Sin actor, el guard se salta. Además core exige manager/Billing, así que el preset “cajero” es hoy una promesa vacía | **Decisión B:** patchear `CashMovePopup._getCashInOutExtraParams()` para enviar `current_cashier_id`; extender `_has_cash_move_permission` para permitir con actor válido + `lr_can_cash_in_out`, conservando core sin actor; ajustar visibilidad UI por capacidad; validar contra `logged_employee_ids` y auditar |
| B3 | `lr_can_take_orders=False` **bloquea el cobro** de una orden válida | `pos_order._lr_check_order_actor` corre en todo `write` | El guard no distingue “crear/modificar líneas” de “cerrar pago”; el cobro es un `write` con `payment_ids` | Aplicar `lr_can_take_orders` solo cuando `lines` esté en `vals` o al crear la orden; el cobro lo gobierna `lr_can_pay` y la cancelación `lr_can_delete_order` |
| B4 | Quitar rol o archivar **no revoca capacidades** | `_lr_apply_pos_role` solo aplica preset si `role in ROLE_FIELDS`; `none` y archive no lo hacen | Capacidades residuales: descuento, reembolso, precio, caja siguen activas en servidor aunque el rol sea `none` | Capacidad efectiva = `active` AND rol ≠ `none` AND flag; aplicar preset vacío al pasar a `none`/archivar; el empleado ya no puede loguearse (core `getPosEmployees`, salvo el vinculado al usuario de la sesión) pero la sesión en curso queda bloqueada en servidor |
| B5 | El guard de precio **confunde precio automático con manual** | `pos_order_line._lr_check_write` compara solo `price_unit` | Odoo 20 distingue `price_type` (`original`/`manual`/`automatic`) y lo carga al POS. Un cambio de lista de precios o promo legítima envía `price_unit` con `price_type='automatic'` y el guard lo trata como override manual: bloquea al cajero aunque el core lo permita | Validar `price_type`/`discount` como discriminador: `manual` requiere `lr_can_change_price`; `automatic` es cambio de lista/promo y no cuenta contra el tope (R11). No confiar solo en el flag del cliente: en servidor, comparar contra el precio esperado de la lista cuando sea viable |
| B6 | Cancelar desde la vista de órdenes **no envía actor** | `pos.order.cancel_order_from_pos` llamado por `PosStore.deleteOrders` | El core manda solo `device_identifier` en el contexto; `_lr_check_order_actor` no ve `current_cashier_id` y `lr_can_delete_order` queda sin efecto | Patchear `deleteOrders` para incluir `current_cashier_id` o validar el actor desde la sesión en `cancel_order_from_pos`; test de cancelación por cajero |

### 4.2 Decisiones de negocio cerradas (2026-12-11)

1. **Caja para cajero: opción B.** El cajero **sí** puede mover efectivo con su PIN,
   con motivo obligatorio, actor de sesión y auditoría. Esto exige extender
   `res.users._has_cash_move_permission` en este módulo: con actor válido y
   `lr_can_cash_in_out`, permite; sin actor, conserva el permiso nativo del core.
   La UI de caja se ajusta para mostrar/ocultar según la capacidad, sin confiar en
   el flag estático. Requiere pruebas de cajero permitido, cajero revocado, sin actor,
   encargado y usuario contable.
2. **Promociones:** se modelan como **lista de precios** (`price_type='automatic'`).
   Se confirma en Fase 0 que happy hour/2×1 no usan el campo `discount`; si lo usan,
   se agrega una marca de origen antes de R11.
3. **Borrado post-KDS:** para v1, **siempre** pide aprobación de encargado cuando la
   línea ya fue enviada. Se afina a “solo si el KDS ya empezó” después de medir.
4. **Aprobación de excepciones:** **opción A** (cambio de cajero nativo) para la
   primera entrega. La opción B (PIN sin cambiar sesión) queda como piloto posterior.
5. **`lr_can_delete_line`:** se conserva **oculto una versión** como obsoleto, se
   migra su valor a `lr_can_delete_sent_line` y se elimina en la siguiente actualización.

## 5. Fases

> **Blueprint de impacto:** [`docs/blueprint-empleados-capacidades.md`](blueprint-empleados-capacidades.md)
> detalla el grafo de dependencias, la cadena MRO de `pos.order.line`, el orden de
> despliegue y las pruebas por módulo.

| Fase | Estado | Nota |
|---|---|---|
| 0 — Línea base | Parcial | Referencia y suites verificadas; foto de roles/PINs en BD pendiente |
| 1 — Roles y permisos | Implementada (servidor + UI de caja) | B1–B6 cerrados con tests; caja B activa |
| 2 — Asistencia | Implementada | Check-in/out idempotente y horas del día |
| 3 — Login y cambio de cajero | Implementada | Grid de avatares; QA visual pendiente |
| 4 — Pantalla Personal | Implementada (núcleo) | Falta Escape/confirmación de cambios sin guardar |
| 5 — Propinas | Parcial | Día actual; pooling no decidido |
| 5b — Refinamientos de industria | Parcial | R12 v2, R13/R14, R15 (seis acciones) y R16 hechos; R11 pendiente |
| 6 — QA y despliegue | Pendiente | Requiere ventana y backup |

### Fase 0 — Línea base y congelar contrato (½ día)

- [ ] Confirmar en BD (solo lectura, MCP `odoo-db`) que `pos_hr` está instalado en
      la config 2, qué empleados ocupan cada rol hoy y si hay promociones aplicadas
      como `price_type='automatic'` o como campo `discount`.
- [ ] Confirmar que `kds_sent_at` existe y qué estados usa el KDS instalado, sin
      modificar su flujo.
- [ ] Actualizar la referencia local: `scripts/fetch-odoo-src.sh` (tu clon no trae
      `pos_hr_restaurant`; verificar contra `odoo/odoo@20.0`).
- [ ] Correr la suite actual: `docker compose exec odoo odoo -d odoo_pos_test
      --test-tags /la_recaida_employees --stop-after-init` y dejar verde antes de tocar.
- **Criterio de salida:** baseline verde + foto de roles/PINs demo a rotar documentada.

### Fase 1 — Endurecer roles y permisos (2–3 días) — implementada

Sin pantallas nuevas; parches JS acotados para caja (B2) y cancelación (B6). Objetivo:
que lo que el core promete, tu módulo lo garantice también por la vía del directorio.

- [x] Constraint/test de exclusividad: ningún empleado activo en dos campos de rol
      del mismo `pos.config` (detecta datos heredados; la precedencia con quirk R10
      queda cubierta por test, no por parche).
- [x] Reusar UN helper de rol efectivo para `_lr_role_map` (misma precedencia que
      `pos_hr`, con `role_locked` derivado del grupo POS manager).
- [x] Revisar que `lr_pos_employee_save` rechace: rol inválido, empleado de otra
      compañía, PIN duplicado, gafete duplicado, imagen > 2 MB. No-imagen ya lo
      rechaza el campo `Image` del ORM (`fields_binary._image_process`).
- [ ] Validar el gafete también contra archivados (core tiene `unique (barcode)`
      global) y devolver mensaje amable en vez de `IntegrityError`; mensaje amable
      para imagen inválida.
- [ ] Rotación de PINs demo: generar nuevos, no commitear valores; verificación solo
      por conteo/hashes en BD de lectura.
- [x] **B1**: `pos.order.line.create` valida antes de `super()` con el mismo guard
      que `write` (descuento, tope %, precio manual, `qty < 0`). Un guard compartido
      `_lr_check_line_vals(vals, lines=None)` cubre create/write.
- [x] **B2**: (decisión B) `CashMovePopup._getCashInOutExtraParams()` envía
      `current_cashier_id`; `res.users._has_cash_move_permission` acepta actor
      logueado + `lr_can_cash_in_out` y conserva el permiso del core sin actor;
      `try_cash_in_out` valida sesión; la visibilidad del botón usa la capacidad.
- [x] **B3**: `lr_can_take_orders` solo se evalúa en el alta de orden y cuando
      `lines` está en `vals`; el cobro (`payment_ids`) no se bloquea.
- [x] **B4**: capacidad efectiva = activo + rol ≠ `none` + flag. Quitar rol aplica
      preset vacío; archivar desde POS o desde RRHH retira roles y capacidades en
      todos los POS. El cobro también exige `lr_can_pay` efectivo.
- [x] **B5**: `price_type == 'manual'` es el único override de precio; `automatic`
      (lista/promo) no se bloquea. El descuento solo cuenta si es > 0.
- [x] **B6**: `deleteOrders` inyecta `current_cashier_id`; `cancel_order_from_pos`
      resuelve el actor del contexto o de una sesión con un solo empleado, y
      deniega la llamada del POS sin actor.
- [x] Split de `pos_ops` usa `lr_skip_capacity_check` en sus escrituras
      estructurales (mover/copiar líneas, cancelar cuentas hijas).
- **Archivos:** `models/hr_employee.py`, `models/res_users.py` (nuevo),
  `models/pos_order.py`, `models/pos_order_line.py`, `models/pos_session.py`,
  `static/src/js/pos_actor_patches.js` (nuevo, caja + cancelación + botón),
  `models/split_check.py` (pos_ops), `tests/test_pos_guards.py` (nuevo).
- **Evidencia:** `ruff`, `ty` y `oxlint` limpios; 44 tests post-install de employees
  en verde en `odoo_pos_test`; regresión de branding/pos_ops/kds/inventario/
  pos_config/pos_standard en verde. Los 5 fallos de `TestCustomerDisplay` son
  preexistentes (se reproducen igual sin estos cambios: la BD de pruebas tiene
  sesiones/órdenes abiertas y configs sin token).
- **Aceptación:** tests nuevos en verde; ningún cambio de comportamiento para roles
  bien formados; cobro, pricelist y KDS sin regresiones.

### Fase 2 — Asistencia accionable desde el POS (1–2 días) — implementada

- [x] Método nuevo `lr_pos_employee_attendance(config_id, employee_id, action)`
      con `action ∈ {check_in, check_out}`. Reglas: config válida y de la compañía
      del usuario; empleado perteneciente a esa compañía; `AccessError` si no es
      encargado **ni** el empleado logueado en caja; error claro si ya hay check-in
      abierto (idempotente ante doble clic: segundo intento devuelve el estado actual).
- [x] Reusar `_lr_attendance_data` para devolver el directorio ya refrescado
      (mismo patrón que save/archive: retornar `lr_pos_employee_directory`).
- [x] Corrección manual (editar hora) queda **fuera** de esta fase: solo
      entrar/salir con `now`. Si se necesita corregir, va por backend con grupo manager.
- **Archivos:** `models/hr_employee.py`, `static/src/js/employee_screen.js`,
  `static/src/xml/employee_screen.xml` (botón en tarjeta), tests.
- **Aceptación:** mesero entra/sale con un toque; doble clic no duplica asistencias;
  un restringido no puede fichar a quien no está logueado en esa caja; horas del día
  se actualizan sin recargar.

### Fase 3 — Login y cambio de cajero a la altura (1 día) — implementada

- [x] Heredar `pos_hr.LoginScreen` (XML `t-inherit`) para ofrecer **grid de avatares**
      + PIN + gafete en el login, reutilizando `selectCashier(pin, login, list)` —
      nada de verificar PINs en tu código.
- [x] Mantener el popup nativo de cambio (avatar 40 px, cajero actual + Lock, 5 + “More…”)
      tal cual; solo verificar que tu tema oscuro no rompe contraste ni targets táctiles
      (pendiente de confirmar en QA visual).
- [x] Nombre y rol del cajero en la barra lateral (`pos_sidebar.js`); click abre
      el selector. “Lock” mantiene la caja abierta.
- [ ] Avatar del cajero en la navbar (`hr.employee.public/avatar_128`): confirmar
      en QA visual si el tema actual ya lo muestra o falta.
- **Archivos:** `static/src/xml/login_screen.xml` (nuevo), CSS bajo `static/src/css/`
  con tokens `--lr-*`, manifest `assets` actualizado.
- **Aceptación:** login con PIN y con gafete; PIN erróneo no entra; supervisor no
  puede validar un pago (debe cambiar a cajero/encargado); encargado sí puede desbloquear.

### Fase 4 — Pantalla “Personal” definitiva (1–2 días) — implementada

- [x] Filtro por rol con chips (Todos / Encargado / Cajero / Supervisado /
      Restringido / Sin rol) combinado con la búsqueda textual existente.
- [x] Tarjeta: avatar/inicial, nombre, puesto, chip de rol coloreado, estado de turno,
      horas hoy, ventas hoy, departamento, teléfono (visible según permiso).
- [x] Drawer de ficha: foto, nombre, teléfono, correo, puesto, departamento, rol
      (bloqueado si `role_locked`), PIN (vacío = no cambiar), gafete, contacto de
      emergencia. Guardar deshabilitado sin nombre; toast de éxito/error.
- [ ] Cerrar el drawer con `Escape` y confirmar si hay cambios sin guardar; hoy el
      backdrop cierra y descarta el borrador sin aviso.
- [x] Archivados: solo encargados (backend ya lo exige); confirmación destructiva
      con `ConfirmationDialog`.
- [x] Accesibilidad mínima: `aria-label`, foco visible, targets ≥ 42 px, contraste
      AA sobre fondo oscuro (validar en QA visual).
- **Archivos:** `static/src/js/employee_screen.js`, `static/src/xml/employee_screen.xml`,
  `static/src/css/employee_screen.css`, `__manifest__.py` (assets).
- **Aceptación:** flujo completo alta→rol→PIN→login→venta→ficha visible en una sola
  sesión de prueba; ningún texto cortado a 390 px de ancho.

### Fase 5 — Propinas por empleado (decisión + 1–2 días) — parcial

Precondición: decisión de negocio escrita (quién se queda la propina si cambia el
cajero a mitad de la cuenta). Por defecto se adopta **R4** (la cobra quien valida).

- [x] Sin modelo nuevo al inicio: reporte por empleado desde `pos.order`
      (`employee_id`, estado `paid/done`, `tip` de la orden) reutilizando
      `_lr_sales_data` extendido con suma de propinas del día.
- [ ] Si aparece reparto/pooling, recién ahí se modela (`res.config` o campos en
      `pos.config`): porcentaje por rol/empleado, siempre con `compute_all` de Odoo
      para impuestos y propina fuera de la base gravable.
- [x] Arqueo: el faltante/sobrante se registra como diferencia; nunca se “cuadra”
      alterando la orden (regla dura nº 5).
- **Archivos:** `models/hr_employee.py` (lectura), vista de reporte si se aprueba,
  tests de suma por empleado en día borde (TZ `lr_day_bounds`).
- **Aceptación:** total de propinas del día = Σ por empleado; la venta no cambia por
  asignar propina; cambio de cajero previo al cobro mueve la atribución de forma visible en el reporte.

### Fase 5b — Refinamientos verificados en industria (3–4 días)

Matices detectados al contrastar con Toast/Square/Lightspeed/SpotOn/TouchBistro,
Fleksa, Tabres, OWASP y PCI (ver §10). Van después del núcleo funcional, no antes.

- [ ] **R11 — Descuento publicado vs manual.** El tope `lr_discount_limit_pct` debe
      gobernar solo el descuento manual (porcentaje libre sobre línea/cuenta). Las
      promos de lista (happy hour, 2×1, cupón) quedan fuera del tope; si se quiere
      gobernarlas, es un permiso aparte (`lr_can_apply_promo`), no un tope.
      Odoo 20 ya separa `price_type` (`original`/`manual`/`automatic`) en
      `pos.order.line`: el guard debe usar `price_type='manual'` para el override
      de precio y el campo `discount` para el descuento manual; un cambio de lista
      de precios llega como `automatic` y no debe bloquearse ni contar contra el tope.
- [x] **R12 — Borrar línea en dos permisos.** Implementado el 2026-12-11.
      `lr_can_delete_unsent_line` (preset `True` en los cuatro roles) gobierna el
      borrado antes de `kds_sent_at` desde `la_recaida_employees`;
      `lr_can_delete_sent_line` (preset `False` salvo manager) se valida en
      `la_recaida_pos_ops`, que ahora depende de `la_recaida_employees` y conoce
      `kds_sent_at`. **R12 v2 (2026-12-11):** el motivo es obligatorio en toda vía
      (guard y RPC) y el cajero puede borrar sin cambiar de sesión: escribe el
      motivo y un encargado teclea su PIN en la misma pantalla. El RPC
      `pos.order.line.lr_delete_sent_line` resuelve al aprobador por el SHA-1 del
      PIN, valida capacidad y sesión abierta, y registra en `lr.pos.operation`
      (`delete_sent_line`) producto, cantidad, estado de KDS, solicitante,
      aprobador y motivo antes de borrar.
      `lr_can_delete_line` queda obsoleto y oculto una versión, sin migración de
      valor: el backfill por rol es la fuente de verdad y los overrides manuales se
      revisan en la ficha tras el despliegue.
- [x] **R15 — Aprobación por PIN sin cambiar de sesión (seis acciones).**
      Implementado el 2026-12-11. `hr.employee` expone `_lr_approver_from_pin` y
      `_lr_approver_from_context` (SHA-1 del PIN contra encargados activos con la
      capacidad efectiva en ese POS, motivo de 3+ caracteres) y el frontend pide
      el PIN solo cuando el cajero no puede realizar la acción. Cubre borrado
      post-KDS, descuento sobre tope, reembolso, cambio de precio, cancelación y
      caja; cada acción registra `*_override` en `lr.pos.operation` con
      solicitante, aprobador y motivo. No viaja el PIN en claro ni se abre la
      sesión del manager. El PIN del encargado se pide
      en el momento de la acción sensible (descuento sobre tope, reembolso, precio,
      borrar línea enviada, cancelación, cash in/out). No se abre la sesión del
      manager ni se deja el dispositivo desbloqueado. Se registra solicitante,
      aprobador, motivo (lista fija, no texto libre) y timestamp. Reutilizar
      `accessRight.checkPin` del core para la verificación del PIN; nunca registrar
      el PIN. En servidor, validar que el aprobador es encargado activo, de la
      compañía y con la capacidad; si se exige prueba criptográfica, enviar el
      hash SHA-1 del PIN y compararlo contra `employee.pin` en servidor (nunca PIN en claro).
      El registro de la aprobación usa el modelo de operaciones ya existente
      (`lr.pos.operation`) o el chatter de la orden; no se crea un modelo nuevo.
- [x] **R13/R14 — Jornada y horas extra parametrizadas.** Implementado el
      2026-12-11. La tabla `lr.overtime.threshold` guarda año → jornada semanal
      (48/46/44/42/40 para 2026–2030, editable en *Jornadas por año*); la jornada
      ordinaria es la del `resource_calendar_id` del empleado topada por la vigente
      del año, y `hr.employee.lr_overtime_breakdown(fecha, horas)` devuelve extra,
      doble, triple y excedente. Límites (12/4) y tolerancia son campos de
      `res.company`. Ninguna constante de jornada en el código: un año nuevo es una
      fila nueva y un test de 2027 ya calcula extra desde la hora 47.
- [x] **R16 — Arqueo ciego opcional.** Implementado el 2026-12-11.
      `lr_blind_cash_close` (preset `True` en manager, `False` en los demás roles).
      `pos.session.get_closing_control_data` **omite en servidor** `amount`,
      `opening` y `payment_amount` del efectivo cuando el actor no tiene el permiso,
      y marca `blind`; el frontend no prellena el conteo y oculta la diferencia
      hasta que el cajero teclea lo contado. Reduce el sesgo de “cuadrar” el
      faltante (invariante I5). Los tours de QA visual son opt-in (`lr_qa_tour`).
- **Archivos:** `models/hr_employee.py` (capacidades nuevas),
  `la_recaida_pos_ops/__manifest__.py` (dependencia), `la_recaida_pos_ops/models/pos_order_line.py`
  (guard por estado KDS, delegando en employees), `static/src/js/*` (flujo de aprobación),
  `views/hr_employee_views.xml`.
- **Aceptación:** descuento de lista no cuenta contra el tope; borrar línea enviada
  pide motivo+PIN de encargado y queda auditado con dos nombres; jornada de 2027
  calcula extra desde la hora 47 sin tocar código; arqueo ciego no revela el monto
  esperado a quien no tiene permiso.

### Fase 6 — QA, despliegue y operación (½–1 día)

> Runbook listo: [`docs/checklist-despliegue-empleados.md`](checklist-despliegue-empleados.md).
> Incluye el paso manual de backfill: `post_init_hook` **no** corre en `-u` (Odoo 20
> solo lo ejecuta al instalar), así que sin `scripts/backfill_employee_caps.py` los
> roles quedan sin capacidades y la caja se bloquea.

- [ ] Verificación completa (ver §7) en `odoo_pos_test`; captura de pantallas de
      login, cambio de cajero, Personal y ficha en `docs/capturas/`.
- [x] **Despliegue ejecutado el 2026-12-11** (aprobado por el dueño, incluye R12 y
      R16): backup `odoo_pos_20261211_050935.dump` + filestore, `-u` de
      `la_recaida_employees` y `la_recaida_pos_ops` con el servicio detenido, backfill
      aplicado (4 empleados, segunda corrida “a ajustar: 0”) y servicio arriba sin
      errores. Versiones: employees `20.0.3.2.0`, pos_ops `20.0.1.8.0`.
      El dueño autorizó cerrar la sesión 99 (`La Recaída Bar/00057`): se cancelaron
      con motivo las 3 cuentas en curso (mesas 6 y 5, barra) y quedó `closed`.
      **Pendiente:** hard reload y smoke test de los 21 casos en caja 2 (sin navegador
      en el servidor no se pudieron verificar las pantallas).
- [x] **Segundo despliegue 2026-12-11 05:28** (R12 v2, R13/R14 y R15 v1): backup
      `odoo_pos_20261211_052844.dump` (9.7 MB) + filestore (36 MB), `-u` de ambos
      módulos con el servicio detenido, exit 0 y 0 errores; servicio sano, 0
      sesiones abiertas. Versiones: employees `20.0.3.4.0`, pos_ops `20.0.1.9.0`.
      Verificado en producción: 5 umbrales (2026–2030), 3 ACL nuevas, límites
      12/4 y `lr_overtime_breakdown` operativo. **Pendiente:** probar en caja 2 el
      diálogo de motivo/PIN y el borrado post-KDS (sin navegador no se pudo).
      Tour de QA agregado después: `LrQaDeleteSentLineTour` (pos_ops) sincroniza
      la cuenta, marca la línea como enviada a KDS y recorre motivo + PIN de
      encargado; queda por ejecutar en un entorno con Chrome.

      La pantalla Personal muestra desde esta versión la jornada semanal, las
      horas trabajadas y el desglose de extra (doble/triple).
- [x] **Tercer despliegue 2026-12-11 06:20** (R15 en seis acciones y jornada en
      Personal): backup `odoo_pos_20261211_062040.dump` (9.7 MB) + filestore
      (36 MB), `-u` de ambos módulos con el servicio detenido, exit 0 y 0 errores.
      Versiones: employees `20.0.3.5.0`, pos_ops `20.0.2.0.0`; health 200, 28 tipos
      de operación, `lr_week_summary` operativo y sin errores en logs. Al verificar
      ya había 1 sesión abierta (uso normal en caja). **Pendiente:** probar en caja
      los casos 22–29 del checklist (aprobaciones y jornada en Personal).
- [x] Rollback: el módulo es aditivo sobre `pos_hr`; revertir el commit del módulo
      y `-u` a la versión anterior no toca órdenes ni sesiones. Restaurar el backup
      cubre datos + filestore.
- [x] Operación: runbook en `docs/checklist-despliegue-empleados.md` (rotar PINs, dar
      de baja = archivar, corregir una asistencia = backend encargado, backfill
      obligatorio tras cada `-u`).

## 6. Fuera de alcance (explícito)

- Nómina, evaluaciones, reclutamiento y administración laboral completa —
  eso es `hr`/`payroll`, no POS. Time Off/Planning solo como lectura opcional futura.
- Planificación de turnos rotativos (`planning`): fuera de este plan; aquí solo se
  **lee** el horario semanal (`resource_calendar_id`) ya configurado.
- Mesero por mesa distinto del cajero como **entidad nueva** — primero se prueba si
  R4 (quien cobra) basta; si no, se diseña aparte sobre `pos_restaurant`.
- Toggles visuales por empleado estilo módulo comunitario (cosméticos, no seguridad).
- Tocar `pos_hr`, `point_of_sale` o agregar otro addon de terceros.
- Modificar el flujo de KDS: R12 solo **lee** `kds_sent_at`/estado desde `pos_ops`
  o `kds`; no cambia la lógica de preparación ni de impresión.

## 7. Verificación (comandos del repo)

```bash
ruff check extra-addons/la_recaida_employees
ty check extra-addons/la_recaida_employees   # imports de Odoo ignorados por diseño
oxlint extra-addons/la_recaida_employees/static/src/js
semgrep scan --config=auto --error extra-addons/la_recaida_employees   # si existe
docker compose exec odoo odoo -d odoo_pos_test --test-tags /la_recaida_employees --stop-after-init
```

Más `lsp diagnostics` sobre los archivos tocados. Tests mínimos obligatorios por fase:
exclusividad de rol, PIN duplicado, archivo con turno/sesión abiertos, doble
check-in, fichar a otro sin permiso, PIN erróneo en login, supervisor no valida pago,
suma de propinas por empleado con cambio de cajero. **Tests P0 de la §4.1:**
reembolso creado por cajero sin capacidad (B1), línea nueva con descuento sobre el
tope (B1), línea nueva con precio manual (B1), cash in/out con capacidad concedida y
revocada (B2), cobro por cajero de una orden con `take_orders=False` (B3), empleado
degradado a `none` a mitad de sesión (B4), precio automático de lista de precios que
no debe bloquearse (B5), cancelación desde órdenes por cajero (B6), y regresión de
KDS sin actor de venta (B1/B3).

## 8. Riesgos y mitigaciones

| Riesgo | Impacto | Mitigación |
|---|---|---|
| `-u` en `odoo_pos` con datos vivos | Bloqueo de caja | Solo con confirmación; probar antes en `odoo_pos_test` |
| Service worker cachea assets viejos | UI no se refleja | Reinicio tras estáticos + hard reload de caja |
| PINs demo conocidos | Suplantación | Rotación en Fase 1; nunca en git |
| Datos con doble rol heredados | Rol efectivo inesperado | Constraint/test Fase 1 (detecta, no silencia) |
| Propina atribuida al cajero equivocado | Conflicto laboral | Decisión escrita Fase 5 + reporte visible el mismo día |
| PIN de encargado compartido por fricción | Todo el control se vuelve teatro | Aprobación en ≤ 6 dígitos en la misma pantalla (R15); medir tiempo de aprobación en QA |
| Reglas de jornada desactualizadas | Incumplimiento LFT | Calendario parametrizado por año (R13/R14); revisión anual documentada |
| Extensión de caja demasiado amplia | Cualquiera mueve efectivo | Solo con actor de sesión + `lr_can_cash_in_out`; sin actor, core; tests |
| Bloqueo de cobro por guard de autoría | Caja detenida | Acotar B3 antes de desplegar; test de cobro con autor distinto |
| Sobre-bloqueo post-KDS | Operación más lenta que el beneficio | Liberar corrección antes de enviar (R12) y medir en una semana piloto |

## 9. Definición de “terminado”

Personal opera end-to-end (alta → rol → PIN/gafete → login → venta → propina →
reporte del mismo día) usando `la_recaida_employees` sobre `pos_hr` 20.0, con tests
en verde, lint limpio y captura de evidencia en `docs/capturas/`. Además:

- B1–B6 cerrados con test que reproduce el bypass.
- En v1, toda acción sensible queda atribuida al empleado que la ejecuta y, cuando
  hubo excepción, con motivo; el registro de solicitante + aprobador llega con la
  opción B (piloto posterior).
- La jornada y las horas extra se calculan desde configuración, no desde constantes.
- KDS, split, pagos y cierres de sesión sin regresiones.
- El core y los addons de terceros quedan intactos; revertir no deja datos huérfanos.

## 10. Contraste con industria y marco legal (2026-12-11)

Este plan se contrastó con documentación de POS de restaurante, seguridad y la
reforma laboral mexicana. Conclusiones que cambiaron el plan:

| Fuente | Qué confirma | Regla que originó |
|---|---|---|
| [Toast Access Permissions](https://support.toasttab.com/en/article/Access-Permissions-Reference) | ~70 permisos separados; descuentos de manager vs “any user”; caja ciega vs completa; editar horas ajenas es permiso de manager; overrides individuales sobre el rol | R11, R15, R16, R8 |
| [Square: team members](https://squareup.com/help/us/en/article/8356-add-and-manage-team-members) y [permission sets](https://squareup.com/help/article/5822-employee-permissions) | Passcode personal por empleado; el passcode compartido no permite atribuir ventas, tiempo ni acciones | R1, R15 |
| [SpotOn: Employee POS Permissions](https://help.spoton.com/space/SK/3683876865/Employee+POS+Permissions+%7C+Dashboard+%7C+SpotOn+Express) | PIN de manager/shift lead por acción: cancelar cuenta, abrir cajón, void, refund, descuentos | R15, R16 |
| [TouchBistro: Staff Permissions](https://help.touchbistro.com/s/article/Staff-Permissions) | Autorización de voids/descuentos con o sin aprobación, por rol | R12, R15 |
| [Lightspeed: POS users](https://k-series-support.lightspeedhq.com/hc/en-us/articles/1260804647189-About-POS-users) | Reporte laboral por empleado con tips, ventas, descuentos, horas y voids | Fase 5 |
| [Fleksa: POS permissions](https://fleksa.com/en/blog/which-pos-permissions-should-a-restaurant-separate) | Revisar accesos al cambiar rol o salir; registrar iniciador, aprobador y motivo; no compartir login | R15, B4 |
| [Tabres: POS permissions](https://tabres.com/es/articles/pos-permissions-what-waiters-should-be-able-to-do) | Corrección de línea no enviada es libre; enviada requiere motivo; el tope es para descuento manual, no para promos de lista | R11, R12 |
| [OWASP Authorization Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html) | Prohibido confiar en la UI; mínimo privilegio; denegar por defecto; validar en cada petición; probar la autorización | B1–B6, Fase 1 |
| [PCI DSS Requirement 8](https://www.pcisecuritystandards.org/documents/PCIDSS_QRGv3_1.pdf) | ID único por persona; cuentas compartidas solo excepcionales y aprobadas | R1, R15 |
| [STPS: reducción de jornada](https://www.gob.mx/stps/documentos/reduccion-de-la-jornada-laboral-a-40-horas-preguntas-frecuentes?state=published) | 48 h hoy; 46 h en 2027; 44 en 2028; 42 en 2029; 40 en 2030; extra desde la hora siguiente a la jornada vigente (49→47→45→43→41); 12 al doble y 4 al triple; registro electrónico de jornada | R13, R14 |

**Matices de industria incorporados:** (1) borrar línea antes/después de KDS;
(2) descuento publicado fuera del tope manual, usando `price_type` como discriminador
del precio automático; (3) aprobación por acción en segundos, no por sesión abierta;
(4) arqueo ciego opcional; (5) jornada y horas extra parametrizadas por año.
**No incorporado:** permisos por “trabajo fichado” (estilo Toast `4.22`), porque en
este bar el rol es estable por empleado y añadirlo complicaría el modelo sin
beneficio medido.
