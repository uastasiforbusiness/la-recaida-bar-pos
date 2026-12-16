# Plan — Funcionalidades básicas de empleados en POS (La Recaída)

> **Actualización 2026-12-11:** la verificación de industria y la revisión de código
> detectaron seis bypasses de enforcement (B1–B6: creación de líneas, caja, autoría,
> revocación de rol, precio automático y cancelación desde órdenes). El detalle, el fix y las decisiones
> pendientes viven en [`docs/plan-personal-pos.md`](plan-personal-pos.md) §4.1–§4.2
> y §10. Este documento conserva el contexto de las 7 funcionalidades básicas; donde
> haya conflicto, manda el plan maestro actualizado.

> **Objetivo:** cerrar las 7 funcionalidades básicas de gestión de empleados en el POS
> (login, roles, ocultar botones, capacidades, multi-cajero, alta desde POS y asistencia)
> con servidor como frontera de seguridad, sin tocar el core de Odoo ni addons de terceros.
>
> **Relación con el plan maestro:** este documento **complementa** a
> [`docs/plan-personal-pos.md`](plan-personal-pos.md), no lo reemplaza. El plan maestro
> cubre identidad, asistencia, pantalla Personal y propinas (Fases 0–6, reglas R1–R10);
> este plan añade la capa de **capacidades por rol**, la **matriz profesional de permisos**
> y el **retiro del auto-login sin PIN**.
>
> **Base verificada:** fuente Odoo 20.0 (`pos_hr/models/pos_config.py`,
> `pos_hr/static/src/app/plugins/access_right_plugin.js`, documentación oficial 20.0),
> módulos propios al 2026-12-09. Decisiones de esta versión: **confirmadas por el dueño
> el 2026-12-09** contra fuentes de la industria (ver §3).

---

## 1. Estado real verificado (línea base)

| Funcionalidad básica | Estado hoy en el repo |
|---|---|
| Login PIN/gafete + cambio de empleado | `pos_hr` + `LoginScreenGrid` en `la_recaida_employees` + `login_pin.js` en branding. **Auto-login sin PIN** en `la_recaida_pos_ops/static/src/js/auto_login.js` (recuerda último empleado por tablet). |
| Roles en 4 niveles | `supervised / restrictive / cashier / manager` en `pos.config`, exclusivos vía `_lr_apply_pos_role` en `la_recaida_employees`. **Tres escritores** de esas listas: `la_recaida_employees`, consola de `la_recaida_pos_admin` (`setConfigMulti`) y ajustes de `la_recaida_pos_config` — solo el primero garantiza exclusividad. |
| Ocultar botones sensibles | Solo **pago**: `pos_sidebar.js` (JS, `LR_PAY_ROLES`) + guard en servidor `la_recaida_branding/models/pos_order.py`. El resto (descuento, precio, borrar línea, reembolso) no se oculta ni se bloquea. |
| Capacidades otorgadas (estilo OCA) | No existen. Todo es por rol; no hay permisos finos («puede descontar pero no devolver»). |
| Varios empleados en la misma caja | `pos_hr` lo soporta (`logged_employee_ids`), pero `auto_login.js` solo recuerda **un** empleado por dispositivo. |
| Alta/edición/baja desde el POS | Completo en `la_recaida_employees` (PIN único 4–6 dígitos, foto ≤ 2 MB, gafete único, archivo seguro). |
| Asistencia check-in/out | Implementada (`lr_pos_employee_attendance`) con idempotencia ante doble clic. |

**Huecos críticos detectados:**

1. **Fail-open en branding:** `_lr_sync_pay_role()` devuelve `"manager"` si falta
   `current_cashier_id` en el contexto o el empleado no existe — una orden sincronizada
   sin contexto válido pasa el guard de pago **como encargada**.
2. **Dos definiciones de rol divergentes:** branding detecta al comandero *por exclusión*
   (no está en cashier/manager/restrictive → «supervised»), mientras el JS usa
   `hasEmployeeRole` del core (`pos_hr`). Un empleado sin rol (`none`) queda mal clasificado
   por la vía del servidor.
3. El guard de pago valida al empleado que **sincroniza** el dispositivo, no al autor
   de la orden (`pos.order.employee_id`) — con tablets compartidas, la atribución no
   coincide con la autoridad.
4. `restrictive` hoy **sí cobra** — confirmado correcto por Odoo 20 (ver §3.1), pero
   debe quedar explícito y con test, no implícito en una lista JS.

## 2. Principios (no negociables)

1. **Core intacto.** Todo vive en `extra-addons/la_recaida_*`. Nada en `odoo/odoo`
   ni en addons vendorizados de terceros (invariante I18).
2. **`pos_hr` 20.0 es la autoridad de identidad y roles.** No se reimplementan PIN,
   gafetes ni la matriz base: se hereda y se endurece.
3. **Servidor manda, UI solo esconde.** Ocultar un botón es UX; la regla sensible se
   valida en Python. Ningún booleano `hide_*` como frontera de seguridad.
4. **Un solo escritor de roles.** `la_recaida_employees` es el único que asigna rol;
   `la_recaida_pos_admin` y `la_recaida_pos_config` muestran y derivan, no escriben
   las 4 listas a su modo.
5. **Fail-closed.** Sin contexto de empleado válido → se deniega la acción sensible.
   Nunca `"manager"` por defecto.
6. **Sin módulos externos nuevos.** Se adopta el *modelo* (capacidades + checklist),
   no se instala NextFlow/MAC5/OCA (OCA no publica `pos_hr_access_right` para 20.0).
7. **Dinero e invariantes.** I1 (total = Σ líneas), I3 (pagos = total), I17 (orden
   pagada tiene `employee_id`) se verifican en cada fase (`docs/pos-invariantes.md`).
8. **Sin tocar KDS en esta fase.** El candado «solo si la línea no fue enviada a
   cocina» (estilo MAC5) queda fuera de alcance hasta que `la_recaida_employees`
   dependa explícitamente de `kds_state`.

## 3. Decisiones profesionales (fuentes de la industria)

### 3.1 Matriz rol × acción — alineada a Odoo 20 + control interno

**Decisión 1 — `restrictive` SÍ cobra.** Odoo 20 lo define en
`pos_hr/models/pos_config.py` (rama 20.0):

> **Restrictive:** *"Can process sales and close payments, but not apply discounts,
> refunds, or cancel orders."*

Y `access_right_plugin.js` (`disableValidateOrder`) bloquea solo a quien no está en
`[cashier, manager, restrictive]`. Coincide con el código actual
(`LR_PAY_ROLES` en branding). No es un supuesto local: es la definición del producto.

**Decisión 2 — `cashier` SÍ descuenta, con tope y motivo.** Odoo 20 da
`canApplyDiscount = [manager, cashier]`, pero la literatura de control interno acota:

- **Toast** (referencia de industria en restaurantes): el permiso *Discounts* se asigna
  a managers y empleados designados; el cajero aplica descuentos **publicados/de lista**.
- **Guía de control de descuentos (jktechhub):** cashier hasta ~5%, manager hasta ~15%,
  por encima PIN de manager; *"A reason on every discount"* (complaint, staff meal,
  owner's guest). *"Discounts are the hardest leak to see, because a discount is a
  legitimate action."*
- **MealniX:** *"The person handling cash is not the person who can make sales disappear."*
- **Maduuka (matriz de permisos de cajero):** descuento = *published offers only*
  (cashier) / *approve exceptions* (manager) / *set price and margin rules* (owner).

**Decisión 3 — Cash in/out: `cashier` + `manager`, con motivo y empleado.** Odoo 20:
`canCashMove = [manager, cashier]`. Toast trata *Cash Drawer / Cash In-Out* como
permisos separados y auditados; MealniX clasifica *«opening the cash drawer without
a sale»* como acción sensible. En el bar rige además `skill://pos-restaurante` §6:
*«Entradas/salidas de efectivo requieren motivo y empleado»*. Nunca comandero ni
restrictive.

| Acción | supervised (comandero) | restrictive | cashier | manager |
|---|---|---|---|---|
| Tomar orden / enviar a KDS | ✅ | ✅ | ✅ | ✅ |
| Cerrar pago (cobrar) | ❌ | ✅ | ✅ | ✅ |
| Descuento | ❌ | ❌ | ✅ con tope % + motivo | ✅ sin tope |
| Cambiar precio unitario | ❌ | ❌ | ❌ (ver nota) | ✅ |
| Reembolso / devolución (qty negativa) | ❌ | ❌ | ❌ (ver nota) | ✅ |
| Cancelar orden | ❌ | ❌ | ❌ | ✅ |
| Borrar línea de orden | ❌ | ❌ | ❌ (Fase B: solo no-enviada, requiere dependencia KDS) | ✅ |
| Cash in/out + abrir cajón | ❌ | ❌ | ✅ con motivo | ✅ |
| Cerrar sesión / arqueo | ❌ | ❌ | ❌ (solo su turno) | ✅ |
| Reportes / exportar | ❌ | ❌ | ❌ | ✅ |

**Nota (precio y reembolso):** Odoo 20 concede a `cashier` descuentos, reembolsos y
cambio de precio (tabla oficial *Pricing and discounts*, solo cashier/manager). La
industria es **más estricta** en precio y reembolso (fugas clásicas). **Decisión
adoptada:** corte de industria para precio y reembolso (manager), corte de Odoo para
cobrar y descontar con tope. Si el dueño prefiere el corte Odoo puro, basta ajustar
los defaults de `lr_can_change_price` / `lr_can_refund` para cashier — la matriz de
capacidades lo absorbe sin rediseño.

### 3.2 Auto-login sin PIN — decisión: **SE RETIRA**

- **PCI DSS v4.0 Req. 8.2.1** (PCI Security Standards Council): *"All users are assigned
  a unique ID before access... is allowed"*; FAQ 8.2.2: cada usuario debe estar
  identificado *"such that every action taken is attributable to an individual user ID"*.
  Un login recordado por dispositivo atribuye la acción a la tablet, no a la persona.
- **PCI DSS 8.2.8:** re-autenticación tras 15 min de inactividad en consolas
  desatendidas — el auto-login permanente es lo contrario.
- **Tabres (guía POS 2026):** dos modelos válidos — PIN por acción, o unlock de
  dispositivo + sesiones por empleado con PIN in/out y botón Lock. En ambos: *"the name
  attached to every action is a real, single human being."*
- **Toast:** con cuenta compartida, limitar permisos y preferir cuentas individuales.
- `auto_login.js` ya mitiga parcialmente (invalida si cambia el PIN; 🔒 siempre pide
  PIN), pero entre apertura y lock cualquier persona que tome la tablet **es** el
  último empleado: rompe I17 en espíritu (atribución sin prueba de identidad).

**Decisión:** retirar `la_recaida_pos_ops/static/src/js/auto_login.js` y su lógica
`remember/recall` en `PosStore.setCashier/resetCashier`. El POS vuelve al flujo nativo
de `pos_hr` (PIN/gafete, cambio de empleado con avatar, 🔒 pide PIN). `LoginScreenGrid`
ya existe en `la_recaida_employees`, así que la fricción es mínima.

*Salvedad honesta:* PCI DSS obliga si la terminal toca datos de tarjeta; si el bar
cobra tarjeta en terminal bancaria separada, es referencia de buenas prácticas, no
obligación legal — pero es el estándar esperado por auditores y la industria lo adopta
igual.

### 3.3 Ubicación del plan — **complementa** a `plan-personal-pos.md`

El plan maestro ya cubre directorio, asistencia, pantalla Personal y propinas
(R1–R10, Fases 0–6). Este plan añade la capa de capacidades, la matriz profesional y
el retiro del auto-login. Reemplazarlo perdería el historial normativo y dejaría
huérfana la Fase 5 de propinas.

### 3.4 UI más funcional (síntesis de los mejores módulos, revisados 2026-12-09)

Fuentes revisadas en su ficha Odoo Apps 20.0 (NextFlow, Sensible, MAC5 y Cybrosys).
Licencias **OPL-1** en NextFlow/Sensible/MAC5: **no se copia código**, se adopta el
patrón de interacción. Cybrosys es LGPL-3, pero su UI es la menos completa.

| Módulo 20.0 | UI de configuración | UI en el POS | Lo mejor rescatable | Límite para La Recaída |
|---|---|---|---|---|
| **NextFlow** `nf_pos_employee_access_rights_restaurant` ($38.25, OPL-1) | Pestaña *POS Access Rights* en `hr.employee`, ~35 toggles en 5 grupos: **Restaurant / Payment / Customer / Order & Product / Navigation**. Capturas antes/después por control. | Oculta o deshabilita cada botón; modo offline. | La **organización en 5 grupos por contexto** y el checklist completo de botones/rutas del POS. Es la estructura de configuración a adoptar. | 35 booleanos `hide_*` como modelo es inmantenible y cosmético: aquí cada grupo mapea a **capacidades `lr_can_*`** (§4), no a un booleano por botón. Su fix 20.0.2 («crash con usuarios sin acceso a HR») confirma el riesgo del fallback a `hr.employee.public`: nuestros campos llevan `groups="hr.group_hr_user"`. |
| **Sensible** `sensible_restaurant_access_rights_employee` ($95.84, OPL-1) | Misma pestaña *POS Access Rights*; controles del popup de acciones de restaurante (Split, Guests, Transfer/Merge, Bill, Set Order Name, Transfer Course) + navegación (Order, Switch Floor View). | Oculta botones del popup y de navegación; **deshabilita pisos por empleado** y salta solo al primer piso accesible. | Ubicar el control **donde vive el botón** (popup de acciones, actionpad, menú) y respetar etiquetas Odoo 20 (`Set Order Name`). | **No se adopta** deshabilitar pisos ocultándolos: un piso con órdenes `draft` oculto rompe I7 (mesa ocupada ⇔ órdenes abiertas). Transfer/Merge ya está **prohibido** en este POS por decisión 2026-12-09 (fuera de alcance, §6): no necesita UI nueva. |
| **MAC5** `pos_restaurant_employee_access_mac5` ($87.65, OPL-1) | Sección *For Restaurant / Bar / Preparation Order* en la pestaña de acceso del empleado; 4 reglas por empleado. | **Prompt de error contextual** al intentar la acción; bloquea ratón, teclado y táctil; las líneas **no enviadas se editan libremente**. | El mejor **feedback en tiempo de ejecución**: bloquear con explicación del estado («línea ya enviada a preparación»), no un error genérico, y no castigar lo que aún no se envió. | Sus 4 reglas dependen de `kds_state`: quedan como **diseño previsto, fuera de esta fase** (§2.8, §6). En esta fase el feedback contextual se limita a pago/descuento/precio/reembolso/caja. |
| **Cybrosys** `pos_access_right_hr` (LGPL-3, gratis) | Flags *Allow Disabling…* por empleado; solo el administrador asigna. Multi-cajero por sesión. | **Deshabilita** (no oculta) Payment, Customer, numpad, +/−, Discount, Qty, Price y Remove. | La distinción **deshabilitar > ocultar** para botones transaccionales: el empleado ve el botón, entiende que existe y que no puede usarlo. | Sin restaurante, sin guard de servidor documentado y sin grupos: solo se rescata el criterio UX. |

**Veredicto — la UI más funcional es un híbrido, no un módulo:**

1. **Configuración agrupada (NextFlow)** en dos superficies sincronizadas: pestaña de
   `hr.employee` en backoffice y sección «Permisos» del drawer de Personal en el POS.
2. **Deshabilitar con razón, no ocultar a ciegas (Cybrosys + MAC5):** lo transaccional
   sensible se muestra deshabilitado con candado; tocarlo explica rol requerido.
   Ocultar solo lo estructural/irrelevante, y solo como derivado de una capacidad.
3. **Pantalla Personal propia como superficie operativa (ya existe y nadie la supera):**
   tarjetas con turno/ventas/propinas, filtro por rol, drawer con foto/PIN/gafete.
   Se le añade la sección de permisos; no se sustituye por una pestaña de backoffice.

#### A. Ficha del empleado — sección «Permisos» (drawer POS + pestaña backoffice)

- Misma agrupación de 5 grupos en ambas superficies, alimentada por las capacidades
  de §4 (ningún booleano decorativo sin guard en servidor):
  - **Restaurante:** `lr_can_take_orders` (crear orden y enviar a KDS), dividir cuenta
    solo si la capacidad de pago lo permite (se evalúa en Fase 3 contra `split_check`),
    imprimir pre-cuenta/bill.
  - **Pagos:** `lr_can_pay`, `lr_can_discount` + `lr_discount_limit_pct`,
    `lr_can_change_price`, `lr_can_refund`, `lr_can_cash_in_out`.
  - **Cliente:** sin capacidad nueva en esta fase (crear/editar cliente es cosmético,
    §6); se muestra solo lectura «según rol» para no prometer seguridad que no hay.
  - **Órdenes y productos:** `lr_can_delete_line`, `lr_can_delete_order`.
  - **Navegación:** se apoya en el `access_right_plugin.js` del core (`canAccessPricelist`,
    `canAccessFiscalPosition`, `canAccessQuotation`, `canAccessProductFinancials`)
    en vez de duplicar toggles; cerrar POS solo manager.
- **Preset por rol visible y restaurable:** al cambiar el rol en el drawer, las
  capacidades se recargan con los defaults del preset (§4) tras confirmar si había
  overrides («Se restablecerán N permisos personalizados»); botón **«Restablecer
  permisos del rol»** solo para `group_employee_manager`.
- **Chips de resumen:** cada capacidad efectiva se lee como chip en la tarjeta
  (p. ej. «Descuento ≤5%», «Sin reembolso») y, sin permiso de edición, en solo lectura.
- **Aviso de desviación:** si `lr_can_*` difiere del preset del rol, banner ámbar
  «Permisos personalizados difieren del preset Cajero (2)» — auditable y reversible.
- El campo numérico de tope (`lr_discount_limit_pct`) solo aparece si `lr_can_discount`
  está activo; desactivar descuento lo pone a 0 y lo oculta el guard, no la vista.

#### B. Comportamiento en el POS (runtime)

| Control | Comportamiento elegido | Fuente del patrón |
|---|---|---|
| Botón de pago (comandero) | **Ya existe correcto:** redirección + notificación «El cobro se hace en Punto de venta con un cajero» y guard en servidor. Se mantiene. | Branding actual + Odoo 20 `disableValidateOrder` |
| Descuento / precio / reembolso / cash in/out | **Deshabilitado con candado** si falta capacidad; al tocarlo, notificación con rol requerido («Solo encargado puede cambiar el precio»). Nunca silencio ni `AccessError` crudo en UI. | Cybrosys (deshabilitar) + MAC5 (prompt) |
| Numpad / +/− / cantidad / borrar línea | Deshabilitar **solo las acciones** sin capacidad (borrar línea, qty negativa). Cantidad normal y líneas no enviadas siguen libres. | NextFlow (Disable Qty/Discount/±) acotado por capacidad |
| Info, backend, debug, categorías, pricelist/fiscal/quotation | **Ocultar** para roles sin acceso, derivado de los getters del core `pos_hr` — no toggles nuevos. | NextFlow Navigation, vía core |
| Cerrar POS / cerrar sesión | manager (ya lo da el core); sin capacidad nueva. | Odoo 20 `canClosePos` del plugin |
| Pisos / mesas | **Sin cambio:** nada de pisos deshabilitados ocultos (I7). Piso con drafts siempre visible. | Rechazo explícito de Sensible |
| Transferir / unir mesas | **Sin UI nueva:** se usa el flujo nativo, reabierto el 2026-12-11 (I7 actualizada). El control de acceso sigue en las capacidades del rol. | Invariante I7 |
| Multi-cajero en sesión | Los estados deshabilitado/oculto se recalculan al `setCashier`: avatar + rol visibles siempre; sin rol (`none`) se deniega. | Cybrosys multi-cashier + `logged_employee_ids` |

- **Feedback contextual futuro (MAC5, fuera de esta fase):** línea con badge
  «Enviada a barra/cocina»; al intentar borrarla o bajar su cantidad, prompt específico
  del estado. Se diseña aquí para no rediseñar la UX después; se implementa cuando
  `la_recaida_employees` dependa de `kds_state` (§2.8).
- **Accesibilidad/táctil:** switches con ≥48 px de alto, `aria-label`/`aria-pressed`,
  foco visible, contraste AA sobre fondo oscuro, y ningún texto cortado a 390 px
  (criterio ya usado en la pantalla Personal).

#### C. Qué NO se adopta de los referentes (y por qué)

- Los ~35 booleanos `hide_*` de NextFlow/Sensible como modelo de datos: se respetan
  como **checklist de superficies** (cada grupo debe mapear), no como esquema.
- Ocultar pisos (Sensible): riesgoso por I7. Los botones de transferir/unir se reabrieron el
  2026-12-11 con el flujo nativo; no se ocultan.
- `Hide Tip Button` / toques a propina: la propina es flujo nativo y se atribuye al
  cajero (R4/R9 del plan maestro); ocultar el botón rompería el cobro.
- Configuración «solo admin de Odoo» de Cybrosys: aquí manda `group_employee_manager`
  propio, cableado desde POS manager — coherente con el resto del módulo.

## 4. Arquitectura objetivo

```text
hr.employee (la_recaida_employees)
  ├── rol POS efectivo  ← pos_hr (4 listas en pos.config) + precedencia única
  └── capacidades lr_*  ← Booleanos con default por rol, ajustables por encargado

Servidor (guards en la_recaida_employees / branding pos_order.write)
  └── valida contra el employee_id DE LA ORDEN, no contra quien sincroniza

Frontend (patch OWL en employees/branding)
  └── oculta/deshabilita según capacidad — nunca como única barrera
```

**Modelo de capacidades** (en vez de 40 booleanos `hide_*` por empleado): nombres de
negocio con *defaults por rol* derivados de la matriz §3.1:

| Capacidad | supervised | restrictive | cashier | manager |
|---|---|---|---|---|
| `lr_can_take_orders` | ✅ | ✅ | ✅ | ✅ |
| `lr_can_pay` | ❌ | ✅ | ✅ | ✅ |
| `lr_can_discount` | ❌ | ❌ | ✅ (tope) | ✅ |
| `lr_discount_limit_pct` (Float, %) | 0 | 0 | 5–10 (configurable) | sin tope |
| `lr_can_change_price` | ❌ | ❌ | ❌ | ✅ |
| `lr_can_refund` | ❌ | ❌ | ❌ | ✅ |
| `lr_can_delete_line` | ❌ | ❌ | ❌ | ✅ |
| `lr_can_delete_order` | ❌ | ❌ | ❌ | ✅ |
| `lr_can_cash_in_out` | ❌ | ❌ | ✅ | ✅ |
| `lr_can_manage_tables` (ya existe en pos_ops, se respeta) | según piso | — | — | ✅ |

Cada capacidad es un `fields.Boolean` en `hr.employee` con `groups="hr.group_hr_user"`
(mismo patrón que `lr_emergency_contact_*`, para que el fallback a
`hr.employee.public` no intente prefetchear en Odoo 20). El override manual es solo
para `group_employee_manager` y queda en `auditlog`. **Nunca** permiso por defecto al
crear un empleado: los defaults nacen al asignar/editar rol.

## 5. Fases

### Fase 0 — Línea base y contrato (½ día)

- [ ] Confirmar en BD (solo lectura, MCP `odoo-db`): `module_pos_hr` en config 2,
      empleados por rol, empleados sin rol, órdenes pagadas sin `employee_id`
      ( invariante I17 → esperado 0 filas ).
- [ ] Baseline verde: suites de `la_recaida_employees`, `la_recaida_branding`,
      `la_recaida_pos_ops`, `la_recaida_kds`.
- [x] Decisión cerrada (2026-12-10): tope de descuento cashier **5%** (configurable
      5–10 desde la ficha, campo `lr_discount_limit_pct`); corte precio/reembolso
      **solo manager** con override por empleado. Motivo obligatorio en cash in/out
      (el core ya lo exige en `try_cash_in_out`); en descuento > tope el guard
      exige manager en servidor, la UI solo muestra el candado. Justificación:
      guía jktechhub (cashier ~5%) + corte Toast/Maduuka, más estricto que Odoo
      puro y reversible por override sin tocar código.
- **Criterio de salida:** baseline verde + matriz §3.1 aprobada.

### Fase 1 — Unificar rol efectivo y único escritor (1–2 días)

Ataca las tres definiciones de rol y los tres escritores actuales.

- [ ] Precedencia única: `_lr_role_for` en `la_recaida_employees` (ya replica al core
      con test de precedencia restrictive/manager) como única fuente; branding deja de
      recalcular por exclusión.
- [ ] **Autoridad única de encargado** (§7, decisión 2026-12-09): función canónica
      `lr_is_pos_manager(user)` = `group_pos_manager` ∨ `base.group_system` en
      `la_recaida_employees`. Sustituir los 6 sitios (employees, ops ×3 incl. el
      duplicado interno, branding, admin, config) por delegación; ningún helper
      local nuevo. Nivel viewer se conserva por módulo solo como lectura.
      `group_employee_manager`/`group_lr_config_manager` dejan de decidir en
      Python. Tests de equivalencia por sitio (POS manager ✓, system ✓,
      solo-`group_employee_manager` ✗).
- [ ] **Corregir el fail-open:** `_lr_sync_pay_role` sin contexto válido → rol `none`
      (denegado), nunca `"manager"`. Guard de pago contra `order.employee_id`.
- [ ] Constraint `@api.constrains` sobre las 4 listas de rol en `pos.config`
      (solapamiento = error): único escritor efectivo = `la_recaida_employees`;
      `la_recaida_pos_admin` deja de escribir listas vía `setConfigMulti` (pasa a
      delegar o a solo lectura); `la_recaida_pos_config` queda protegida por el
      constraint sin tocar su UI.
- **Archivos:** `la_recaida_employees/models/hr_employee.py` (+ nuevo
  `models/pos_config.py`), `la_recaida_branding/models/pos_order.py`,
  `la_recaida_pos_admin/static/src/js/admin_screen.js` + `models/pos_config.py`,
  tests de los tres módulos.
- **Aceptación:** ningún empleado activo en dos listas (test + consulta BD);
  sincronizar pago como comandero desde tablet ajena → `AccessError`; cambio de rol
  desde Admin queda imposible o validado por employees.

### Fase 2 — Modelo de capacidades en servidor (2–3 días)

- [ ] Campos `lr_can_*` + `lr_discount_limit_pct` en `hr.employee` (§4), defaults por
      rol en `_lr_apply_pos_role`, override solo encargado + `auditlog`.
- [ ] Backfill idempotente por ORM/script autorizado (`CONFIRM_DESTRUCTIVE=1`,
      nunca SQL directo — invariante I20): capacidades según rol actual.
- [ ] Guards en servidor (generalizar el patrón existente de `branding/pos_order.py`):
  - `lr_can_pay` → `payment_ids` en `pos.order.write` (refactor de `LR_PAY_ROLES`).
  - `lr_can_discount` / `lr_can_change_price` → `write` en `pos.order.line`
    (cambio de `discount`/`price_unit` vs valor previo; descuento > `lr_discount_limit_pct`
    exige manager).
  - `lr_can_refund` → líneas con `qty < 0` o `refunded_orderline_id` en órdenes `is_refund`.
  - `lr_can_delete_order` → `unlink`/cancelación de `pos.order`.
  - `lr_can_delete_line` → borrado de `pos.order.line` (sin distinción KDS en esta fase).
  - `lr_can_cash_in_out` → `pos.session.get_cash_in_out_list` / movimientos de caja
    (motivo obligatorio, invariante I11: nunca «cuadrar» borrando movimientos).
- **Archivos:** `la_recaida_employees/models/hr_employee.py`, guards de línea/orden
  en `la_recaida_employees` (el guard de pago permanece en branding por dependencia;
  ver §7), `security/`, tests.
- **Aceptación:** cada capacidad bloquea en servidor aunque la UI se salte (test por
  capacidad, usuario sin permiso → `AccessError`); descuento del cashier sobre tope
  rechazado sin manager; orden pagada jamás editable (I6).

### Fase 3 — UI más funcional: permisos en ficha y runtime por capacidad (2–3 días, solo UX)

Implementa la síntesis de §3.4. La configuración vive en dos superficies sincronizadas
(pestaña de `hr.employee` y drawer de Personal); el runtime deshabilita con razón lo
sensible y oculta solo lo estructural derivado del core.

- [ ] Verificar contra `reference/odoo-20.0` cómo llega `hr.employee` al frontend
      (`pos_hr` carga PIN hasheado y rol; extender `_load_pos_data_fields` del modelo
      correspondiente — un campo nuevo que no se carga no existe en el POS). Campos
      `lr_can_*` con `groups="hr.group_hr_user"` (riesgo registrado por NextFlow 20.0.2).
- [ ] **Ficha (drawer POS + pestaña backoffice):** sección «Permisos» con los 5 grupos
      de §3.4-A, switches por capacidad, input de tope visible solo con descuento
      activo, preset por rol con botón «Restablecer permisos del rol» (solo manager),
      banner de desviación del preset, chips de resumen en tarjeta. Cambiar rol con
      overrides pide confirmación. La vista de backoffice se amplía en la página
      `lr_pos` existente de `views/hr_employee_views.xml` (hoy solo emergencia).
- [ ] **Payload del directorio:** `lr_pos_employee_directory` incluye capacidades
      efectivas + defaults del preset por rol; `lr_pos_employee_save` valida que solo
      `group_employee_manager` altere `lr_can_*` (defensa en profundidad aunque la UI
      oculte el control) y registra overrides en `auditlog`.
- [ ] **Runtime POS (§3.4-B):** pago del comandero se mantiene (redirección +
      notificación); descuento/precio/reembolso/cash in/out/borrar línea **deshabilitados
      con candado** y notificación con rol requerido; ocultación estructural derivada
      de los getters del core. Nada de pisos ocultos ni toggles de navegación propios.
- [ ] **Consolidación obligatoria:** `pos_sidebar.js` hoy parchea `PosStore.pay` y
      `PaymentScreen.setup` con `LR_PAY_ROLES`. Se mueve a consumir `lr_can_pay` con un
      solo dueño del patch; se elimina la lista paralela JS/Python. Los estados se
      recalculan en `setCashier` (multi-cajero) y se prueban con cambio de empleado.
- **Archivos:** `la_recaida_employees/static/src/js/employee_screen.js`,
  `static/src/xml/employee_screen.xml`, `static/src/css/employee_screen.css`,
  `views/hr_employee_views.xml`, `models/hr_employee.py` (payload + validación de
  capacidades), `la_recaida_branding/static/src/js/pos_sidebar.js`,
  `__manifest__.py` (assets), tours JS si aplica.
- **Aceptación:** encargado configura permisos desde el POS sin salir a backoffice
  (y se reflejan en la pestaña); cambiar rol restablece el preset tras confirmar;
  comandero no entra a pago (ni por URL); cashier sin `lr_can_discount` ve el botón
  deshabilitado con razón; sin permiso de edición los switches se ven en solo lectura;
  ningún piso con órdenes abiertas queda oculto (I7).

### Fase 4 — Retiro de auto-login y multi-cajero (1–2 días)

- [ ] **Retirar `la_recaida_pos_ops/static/src/js/auto_login.js`** y su
      `remember/recall` en `PosStore.setCashier/resetCashier` (§3.2). Volver al login
      nativo `pos_hr` (PIN/gafete, 🔒 pide PIN).
- [ ] Verificar en fuente 20.0 el comportamiento de `logged_employee_ids` con varios
      empleados por sesión antes de prometerlo; la pantalla Personal ya lo lee en
      `lr_pos_employee_archive`/`lr_pos_employee_attendance` (riesgo bajo).
- [ ] Test de regresión en `split_check.py` (`la_recaida_pos_ops`): la división copia
      `employee_id` a las partes hijas; la capacidad de pago se evalúa sobre el empleado
      copiado, no sobre el actual.
- **Archivos:** `la_recaida_pos_ops/static/src/js/auto_login.js` (borrado),
  `la_recaida_pos_ops/tests/test_split_check.py`, `la_recaida_employees` (sin cambios
  salvo tours de login).
- **Aceptación:** al abrir el POS se exige PIN/gafete; 🔒 siempre pide PIN; attributed
  por orden = empleado que cobró (I17); split conserva atribución.

### Fase 5 — QA, despliegue y rollback (1 día)

- [ ] Tours/tests: login PIN ✓, cambio de cajero ✓, comandero no cobra (JS **y**
      servidor) ✓, cashier sin descuento no descuenta ✓, descuento sobre tope exige
      manager ✓, split conserva atribución ✓, asistencia doble clic idempotente ✓.
- [ ] Invariantes I1, I3, I9, I13, I14, I17 con las consultas de
      `docs/pos-invariantes.md` (KDS intacto: pago no marca entregado, envío idempotente).
- [ ] Lint completo: `ruff check`, `ty check`, `oxlint`, `semgrep` (si existe) +
      `lsp diagnostics` en archivos tocados.
- [x] **Despliegue ensayado en staging (2026-12-10):** backup previo
      (`backups/odoo_pos_staging_pre_lr_caps_20261210.sql`, 33 MB), `-u` de los 5
      módulos, QA dry-run del backfill + directorio. **Producción NO se tocó:**
      tenía sesión abierta (desde 2026-12-08) — desplegar ahí sin ventana de
      cierre contradice el criterio de no tocar caja en servicio.
      Runbook de producción (ventana sin sesión abierta):
      1. Backup `odoo_pos` (pg_dump, verificar restore en staging si es nuevo).
      2. Paso A: `-u la_recaida_employees,la_recaida_branding` (campos + presets +
         `post_init_hook` de backfill). Verificar directorio y presets.
      3. Paso B: `-u la_recaida_pos_admin,la_recaida_pos_config,la_recaida_pos_ops`
         (guards, UI, retiro de auto-login). Hard reload + login PIN en caja prueba.
      4. Rollback: restaurar backup (datos) o volver el código y `-u` (campos
         inertes; las listas de rol no se pierden porque employees siempre fue
         el único escritor efectivo).
      Hallazgo colateral corregido de raíz: `data/auditlog_rules.xml` rompía el
      `-u` en bases con reglas sin xmlid (`UniqueViolation`); ahora es
      idempotente por función + hook (ver `lr_ensure_pos_audit_rules`).
- [ ] `-u` en `odoo_pos` solo con confirmación explícita; reinicio tras estáticos
      (service worker) + hard reload en caja de prueba.

## 6. Fuera de alcance (explícito)

- Candado post-KDS estilo MAC5 (bloquear solo si la línea ya fue a cocina).
- Pisos permitidos por empleado estilo Sensible.
- Turnos programados (`hr_shift`) y nómina — eso es `hr`, no POS.
- Vendedor por línea para propinas por mesero (la propina sigue al cajero, R4 del plan
  maestro).
- Cualquier módulo de terceros nuevo; tocar `pos_hr`/`point_of_sale`/`auditlog`.

## 7. Matriz de impacto por módulo

| Módulo | Impacto | Detalle |
|---|---|---|
| **`la_recaida_employees`** (dueño) | 🔴 Alto | Campos `lr_can_*`, defaults por rol, único escritor de roles, guards de línea/orden/caja, UI de capacidades en la ficha. |
| **`la_recaida_branding`** | 🔴 Alto | Guard de pago (`_lr_sync_pay_role` fail-open → fail-closed, validar por `employee_id` de la orden), patches de `pos_sidebar.js` consolidados a `lr_can_pay`. Depende de `pos_hr`, **no** de employees → no puede importar helpers de employees (ciclo): consume campos cargados o el guard se muda a employees en Fase 2. `login_pin.js` se revisa contra Fase 4. |
| **`la_recaida_pos_ops`** | 🟡 Medio | Retiro de `auto_login.js` (Fase 4); `split_check.py` solo test de atribución; `table_state.py` (`lr_can_manage_tables`) es de mesa, no se mezcla con capacidades de empleado. |
| **`la_recaida_pos_admin`** | 🟡 Medio | Deja de escribir las 4 listas de rol (delega en employees o solo lectura); su reporte `system.roles` pasa a rol efectivo. |
| **`la_recaida_pos_config`** | 🟢 Bajo | Solo lectura; el constraint de no-solapamiento en `pos.config` lo protege sin tocar su UI. |
| **`la_recaida_kds`** | 🟢 Bajo (con cuidado) | **No se toca.** Único riesgo: `lr_can_delete_line`/`lr_can_refund` sobre líneas enviadas. Regla de esta fase: bloqueo siempre; el matiz KDS queda para el candado post-KDS (fuera de alcance). Tests de regresión I13/I14. |
| **`auditlog`** (tercero) | 🟢 Nulo | Solo se consumen reglas confirmadas en `pos.order`/`pos.session` (I6). Nunca se edita (I18). |
| **Core `pos_hr`** | 🟢 Nulo | Intacto. Se hereda todo. |

⚠️ **Restricción de dependencias:** `employees → branding` ya existe; branding **no**
puede depender de employees (ciclo). Por eso el rol efectivo se resuelve en employees
y branding lo lee, o el guard de pago se traslada a employees. Decidir en Fase 0 según
orden de carga de assets.

### Medición de efectos por módulo (2026-12-09, sobre el código actual)

**Puntos de contacto contados** (archivos que nombran las 4 listas de rol,
`employee_id`, overrides de `write/create/unlink` y patches JS de pago/cajero):

| Módulo | Archivos tocados por el plan | Superficie medida | Efecto del plan |
|---|---|---|---|
| `la_recaida_employees` | 6 de 11 ficheros de código (py/js/xml) | `hr_employee.py` 511 líneas: `_lr_role_for`, `_lr_apply_pos_role`, directory/save/attendance/archive; `employee_screen.js` 410 líneas; 15 tests | 🔴 **Alto — es el dueño.** Nuevos campos `lr_can_*`, defaults por rol, guard de capacidades y sección Permisos. Riesgo concentrado aquí: un default mal asignado bloquea la caja.
| `la_recaida_branding` | 2 de 21 | `pos_order.py` (guard de pago, fail-open actual) + `pos_sidebar.js` 695 líneas (patch `PaymentScreen` con `LR_PAY_ROLES` duplicado en JS y Python) | 🔴 **Alto.** El guard pasa a validar `order.employee_id` y deja de devolver `manager` sin contexto. Si el guard se muda a employees (Fase 2), branding solo conserva el patch JS consolidado a `lr_can_pay`.
| `la_recaida_pos_admin` | 4 de 18 | `pos_config.py` 1.322 líneas: escribe las 4 listas vía `lr_config_save` + `setConfigMulti` en `admin_screen.js/xml`; lee roles para `lr_system_data`; 30 tests | 🟡 **Medio.** Debe dejar de escribir listas (o delegar en employees). Su módulo es el más grande del proyecto: cualquier cambio de firma en `lr_config_save`/`lr_config_data` obliga a revisar la consola y sus 30 tests.
| `la_recaida_pos_ops` | 3 de 22 | `auto_login.js` 89 líneas (a retirar); `split_check.py` copia `employee_id` a hijas; `pos_order_line.py` recalcula precios en cada create/write/unlink; 41 tests | 🟡 **Medio.** Retiro de auto-login (Fase 4) y test de atribución en split. Efecto colateral vigilado: si un guard de línea rechaza en `write`, el recálculo posterior de `pos_order_line.py` no debe ejecutarse sobre una orden a medias.
| `la_recaida_pos_config` | 2 de 16 | Vista con las 4 listas; `EXPORT_CONFIG_FIELDS` (sin listas hoy) e import/export de impresoras/categorías; 14 tests | 🟢 **Bajo.** Solo lectura: el constraint de no-solapamiento (Fase 1) lo protege sin tocar su UI. Si las capacidades `lr_can_*` se exportaran algún día, `EXPORT_CONFIG_FIELDS` debería ampliarse — fuera de este plan.
| `la_recaida_kds` | 0 archivos editados | `pos_order_line.py` imprime comanda al crear y marca `kds_sent_at`; `restaurant_order_course.py` dispara cursos; 9 tests | 🟢 **Nulo en código, real en operación.** No se toca. El efecto es conductual: con `lr_can_delete_line` bloqueando siempre, una línea ya enviada no podrá corregirse borrándola desde el POS (el candado por estado KDS está fuera de alcance, §6). Se vigila con los tests I13/I14 como regresión.
| Terceros (`auditlog`, `web_responsive`, `web_dark_mode`, `auto_backup`, core `pos_hr`) | 0 | Reglas `auditlog` confirmadas en `pos.order`/`pos.session`/`hr.employee`; sin tocar (I18) | 🟢 **Nulo.** Se consumen, no se modifican.

**Hallazgo transversal (fragmentación de «encargado») — solución profesional (decisión
confirmada 2026-12-09):** hoy hay **seis** definiciones distintas de encargado en 5
módulos, y no son equivalentes:

| # | Dónde | Definición | Usos |
|---|---|---|---|
| 1 | `la_recaida_employees` `_lr_is_manager()` | `group_employee_manager` ∨ `base.group_system` | Personal: editar/archivar empleados, `can_edit` |
| 2 | `la_recaida_pos_ops/reservation.py` `_lr_is_manager()` **y** `_lr_reservation_manager()` (duplicadas en el mismo archivo) | `group_pos_manager` ∨ `base.group_system` | Reservas, `can_manage`, `lr_can_manage_tables` |
| 3 | `la_recaida_pos_ops/split_check.py` `_lr_split_manager()` | `group_pos_manager` ∨ `base.group_system` | Combinar/deshacer cuentas, abrir cuenta |
| 4 | `la_recaida_branding` `_lr_catalog_is_manager()` | `group_pos_manager` ∨ `base.group_system` | Carta (precios/costos, archivar) |
| 5 | `la_recaida_pos_admin` `_lr_admin_is_manager()` | `group_lr_config_manager` ∨ `group_pos_manager` ∨ `base.group_system` | Consola, inventario, reportes |
| 6 | `la_recaida_pos_config` `lr_is_manager()` | `base.group_system` ∨ `group_lr_config_manager` ∨ `group_pos_manager` | Vista La Recaída, export/import |

Más ACL y menús que no pasan por Python: `group_pos_manager` con CRUD en
`lr.config.export/import`, y menús KDS (`group_pos_manager`) / Configuración
(`group_lr_config_viewer`).

**Por qué fragmenta:** `has_group('group_employee_manager')` solo devuelve
verdadero si el usuario tiene ese grupo (directo o implicado vía XML), pero las
 definiciones (2)–(6) **no** lo consultan — y la (1) no consulta
`group_lr_config_manager` ni `group_pos_manager` directamente. El mismo
usuario es encargado para una cosa y no para otra según el módulo.

**La autoridad correcta es el core:** verificado en `reference/odoo-20.0`
(`point_of_sale/security/point_of_sale_security.xml`: `group_pos_manager`
implica `group_pos_user` y `base.group_user`, privilegio *Point of Sale*
sequence 21; `pos_hr/models/pos_config.py`: todo usuario de `group_pos_manager`
se fuerza a rol `manager` y solo puede aparecer en `manager_employee_ids`). Es
 decir, **Odoo 20 ya define «encargado de POS» = `group_pos_manager`** y
`pos_hr` lo trata como tal en el rol efectivo. `group_employee_manager` y
`group_lr_config_manager` son grupos propios sin respaldo en el core.

**Solución (una autoridad, un helper, dos niveles derivados):**

1. **Autoridad única:** `point_of_sale.group_pos_manager` es *la* definición de
   encargado del POS en todo el proyecto. `base.group_system` se mantiene como
   ruptura de cristal (administrador de Odoo) en la misma función — es el
   patrón que ya usan los 6 sitios y el que usa el core (`env.is_admin()`).
2. **Función canónica única** en `la_recaida_employees` (dueño de personal y ya
   implicado por `group_pos_manager` vía `la_recaida_employees_security.xml`):
   `lr_is_pos_manager(user=None)` → `group_pos_manager ∨ base.group_system`.
   Los otros módulos **delegan** en ella; no redefinen. Donde un módulo no puede
   importar employees (ciclo branding↔employees), la comprobación se resuelve
   con el campo calculado en `pos.config` o se mueve el guard a employees
   (misma restricción de §7) — nunca con una copia local.
3. **Nivel viewer derivado, no definición nueva:** quien solo consulta (consola
   de solo lectura, directorio) no es «encargado»: se conserva como nivel
   inferior por módulo (`group_employee_viewer`, `group_lr_config_viewer`,
   `group_pos_user`) y **solo** alimenta flags de lectura (`can_manage` en
   reportes, mostrar teléfono en reservas). Ningún viewer deriva de la
   canónica manager.
4. **Los 6 sitios se sustituyen:** `_lr_is_manager` (employees y ops ×2,
   duplicado interno incluido), `_lr_reservation_manager`,
   `_lr_split_manager`, `_lr_catalog_is_manager`, `_lr_admin_is_manager` y
   `lr_is_manager` (config) pasan a delegar en la canónica. `group_employee_manager`
   y `group_lr_config_manager` **dejan de ser criterio de decisión** en Python;
   si se conservan como grupos, es solo por compatibilidad de ACL/menús ya
   asignados — no se les concede ningún chequeo nuevo.
5. **ACL/menús sin tocar en esta fase:** ya usan `group_pos_manager` /
   `group_lr_config_viewer`, compatibles con la autoridad única. La frontera
   que manda es la función canónica; la UI solo refleja. Retirar grupos
   huérfanos de ACL/menús sería un cambio transversal sin necesidad.
6. **Tests de equivalencia:** por cada sitio sustituido, un test con usuario
   `group_pos_manager`, usuario `base.group_system` y usuario solo
   `group_employee_manager`/`group_lr_config_manager` ( debe quedar **fuera**
   de la canónica si no tiene `group_pos_manager`).

Esto entra en la Fase 1 del plan (definición única de rol), no es alcance
nuevo: es la condición para que «un solo escritor» y los guards de la Fase 2
no hereden seis criterios distintos.

**Efectos operativos (no de código) a vigilar en QA:**

- **Hora pico:** retirar el auto-login añade un PIN por tablet al abrir y por
  cambio de cajero (🔒 ya lo pide). Medible en la caja de prueba (Fase 5), no en
  producción.
- **Comandero con orden abierta:** el guard fail-closed contra `employee_id`
  de la orden deja el draft íntegro listo para cobrar al cambiar a un cajero;
  nadie pierde la cuenta (I3/I17).
- **Caché de estáticos:** `-u` + restart + hard reload ya previstos en Fase 5;
  sin esto, el POS puede seguir mostrando el patch viejo de `PaymentScreen`.

## 8. Riesgos y mitigaciones

| Riesgo | Impacto | Mitigación |
|---|---|---|
| Defaults mal asignados dejan a cajeros sin cobrar en hora pico | Bloqueo de caja | Backfill por rol + Fase A sin guards + matriz firmada (Fase 0) |
| Orden offline de comandero sincronizada tarde se rechaza al cobrar | Orden atorada | Guard contra `employee_id` de la orden; el draft sobrevive y se cobra al cambiar a cajero |
| Service worker cachea JS viejo tras `-u` | UI no se refleja | Reinicio tras estáticos + hard reload en caja de prueba |
| PINs demo conocidos | Suplantación | Rotación Fase 0/1; nunca en git |
| Datos con doble rol heredados | Rol efectivo inesperado | Constraint Fase 1 (detecta, no silencia) |
| Retiro de auto-login baja velocidad de login en hora pico | Fricción operativa | PIN de 4 dígitos + grid de avatares ya existente; medir en QA, no en producción |
| Doble patch de `PaymentScreen` (branding + employees) | Comportamiento errático | Consolidación explícita en Fase 3, un solo dueño del patch |

## 9. Verificación (comandos del repo)

```bash
ruff check extra-addons/la_recaida_employees extra-addons/la_recaida_branding \
           extra-addons/la_recaida_pos_ops extra-addons/la_recaida_pos_admin \
           extra-addons/la_recaida_pos_config
ty check extra-addons/la_recaida_employees   # imports de Odoo ignorados por diseño
oxlint extra-addons/la_recaida_employees/static/src/js \
       extra-addons/la_recaida_branding/static/src/js \
       extra-addons/la_recaida_pos_ops/static/src/js
docker compose exec odoo odoo -d odoo_pos_test --test-tags /la_recaida_employees,--test-tags /la_recaida_branding,--test-tags /la_recaida_pos_ops --stop-after-init
```

Más `lsp diagnostics` sobre los archivos tocados y las consultas de invariantes
I1/I3/I17 de `docs/pos-invariantes.md`.

## 10. Definición de «terminado»

Las 7 funcionalidades básicas operan end-to-end con servidor validando: login por
PIN/gafete **sin auto-login**, rol único por empleado con único escritor, capacidades
por rol con tope de descuento y motivo, cash in/out solo cashier/manager, alta y
asistencia desde el POS — todo sobre `pos_hr` 20.0 intacto, KDS sin regresiones
(I13/I14), tests y lint en verde, en `la_recaida_*` únicamente. Este plan no toca
`docs/plan-personal-pos.md`: lo extiende.
