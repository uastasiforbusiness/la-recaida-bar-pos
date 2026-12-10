# Plan maestro — Gestión de personal en POS (La Recaída)

> **Objetivo:** convertir `la_recaida_employees` en la capa única de personal del POS:
> identidad por empleado, roles exclusivos, asistencia desde el POS y UI táctil propia,
> sin tocar el core de Odoo ni addons de terceros.
>
> **Base verificada:** fuente Odoo 20.0 (`reference/odoo-20.0/addons/pos_hr`,
> `pos_hr_restaurant`, `point_of_sale`), tu módulo actual y el análisis de módulos
> comunitarios cerrado el 2026-12-09. Referencias: `docs/pos-invariantes.md`,
> `AGENTS.md` (reglas duras), `skill://odoo-pos-20`, `skill://odoo-guidelines`, `skill://pos-restaurante`.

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
   (`pos_hr`); en tu directorio, `barcode` y contacto de emergencia solo salen para
   encargados. Nada de PINs en claro en logs, tests ni fixtures con datos reales.
5. **Dinero y propinas.** La atribución por empleado usa `pos.order.employee_id`
   (lo fija `pos_hr` al agregar línea y al validar). La propina se atribuye al
   empleado de la orden y permanece separada de la venta (regla dura nº 3).
6. **Idempotencia y doble clic.** Toda acción mutante del POS (asistencia, guardado,
   archivado) es segura ante reintentos: el JS bloquea el doble envío
   (`state.saving`) y el servidor valida el estado esperado.
7. **Verificación antes de cerrar.** Lint/tipado + tests Odoo del módulo en contenedor;
   ningún reinicio ni `-u` en producción sin confirmación explícita.

## 2. Estado actual (línea base)

`la_recaida_employees` ya resuelve, con servidor validando:

- Directorio de empleados por POS (`lr_pos_employee_directory`): búsqueda en cliente,
  roles, asistencia del día, ventas del día, opciones de puesto/departamento.
- Alta/edición/archivado (`lr_pos_employee_save`, `lr_pos_employee_archive`) con:
  PIN único por compañía (4–6 dígitos), gafete único, foto ≤ 2 MB validada,
  roles exclusivos y `role_locked` para POS managers, rechazo de archivo con turno
  o sesión abiertos.
- Grupos `group_employee_viewer` (todo usuario POS) y `group_employee_manager`
  (encargados), cableados por implicación desde `group_pos_user/manager`.
- Pantalla completa propia (oscura, tarjetas, stats, drawer) registrada en
  `pos_pages` con ruta `/pos/ui/<config>/employees`.

**Huecos detectados** (del análisis de referentes): acción de asistencia desde el
POS, filtro por rol, override de encargado con PIN, login con grid de avatares,
atribución explícita de propina por empleado y endurecimiento de la precedencia
de roles heredada del core.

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
- **Operación de personal:** `la_recaida_employees` (tus 3 métodos actuales +
  1 nuevo de asistencia).
- **Datos:** `hr.employee`, `hr.attendance`, `pos.config` (4 campos de rol),
  `pos.order.employee_id`, `pos.session.logged_employee_ids`. Sin modelos nuevos
  salvo decisión explícita en Fase 5 (propinas).

## 4. Reglas de negocio a implementar (resumen normativo)

| # | Regla | Fuente de verdad |
|---|---|---|
| R1 | Se loguea el empleado (PIN/gafete hasheados), no el usuario; Lock ≠ cerrar caja | `pos_hr` |
| R2 | 1 empleado = 1 rol; POS manager solo puede ser encargado | `pos_config._pos_apply_exclusive_role` |
| R3 | Matriz de permisos según §“Matriz” del análisis; supervisado no valida pago | `access_right_plugin.js` |
| R4 | La orden pertenece a quien cobra (`employee_id` al validar); ventas/propina siguen a ese empleado | `order_payment_validation.js` + `pos_payment.employee_id` related |
| R5 | No archivar/borrar con turno o sesión abiertos; al archivar se retiran roles | Tu módulo (ya hecho) |
| R6 | PIN único por compañía entre activos; gafete único global | Tu módulo (ya hecho, más estricto que el core) |
| R7 | `barcode`, teléfono/correo de contacto y emergencia solo para encargados | Tu módulo (ya hecho) |
| R8 | Asistencia: entrar/salir lo puede pedir el propio empleado autenticado en caja; corrección manual solo encargado; nunca dos check-in abiertos | `hr_attendance` + Fase 2 |
| R9 | Propina separada de la venta; se atribuye al `employee_id` de la orden, jamás como producto gravado | `AGENTS.md` regla 3, invariante I5 |
| R10 | Precedencia de roles: documentar la quirk (`restrictive` antes que `manager_employee_ids`) y cubrirla con test; no parchear el core | `pos_hr/models/hr_employee.py:40-60` |

## 5. Fases

### Fase 0 — Línea base y congelar contrato (½ día)

- [ ] Confirmar en BD (solo lectura, MCP `odoo-db`) que `pos_hr` está instalado en
      la config 2 y qué empleados ocupan cada rol hoy.
- [ ] Actualizar la referencia local: `scripts/fetch-odoo-src.sh` (tu clon no trae
      `pos_hr_restaurant`; verificar contra `odoo/odoo@20.0`).
- [ ] Correr la suite actual: `docker compose exec odoo odoo -d odoo_pos_test
      --test-tags /la_recaida_employees --stop-after-init` y dejar verde antes de tocar.
- **Criterio de salida:** baseline verde + foto de roles/PINs demo a rotar documentada.

### Fase 1 — Endurecer roles y permisos (1 día)

Sin UI nueva. Objetivo: que lo que el core promete, tu módulo lo garantice también
por la vía del directorio.

- [ ] Constraint/test de exclusividad: ningún empleado activo en dos campos de rol
      del mismo `pos.config` (detecta datos heredados; la precedencia con quirk R10
      queda cubierta por test, no por parche).
- [ ] Reusar UN helper de rol efectivo para `_lr_role_map` (misma precedencia que
      `pos_hr`, con `role_locked` derivado del grupo POS manager).
- [ ] Revisar que `lr_pos_employee_save` rechace: rol inválido, empleado de otra
      compañía, PIN duplicado, gafete duplicado, imagen > 2 MB o no-imagen
      (validación actual con `base64.b64decode(validate=True)` y sniffing de magic bytes).
- [ ] Rotación de PINs demo: generar nuevos, no commitear valores; verificación solo
      por conteo/hashes en BD de lectura.
- **Archivos:** `models/hr_employee.py`, `tests/test_hr_employee.py`.
- **Aceptación:** tests nuevos en verde; ningún cambio de comportamiento para roles bien formados.

### Fase 2 — Asistencia accionable desde el POS (1–2 días)

- [ ] Método nuevo `lr_pos_employee_attendance(config_id, employee_id, action)`
      con `action ∈ {check_in, check_out}`. Reglas: config válida y de la compañía
      del usuario; empleado perteneciente a esa compañía; `AccessError` si no es
      encargado **ni** el empleado logueado en caja; error claro si ya hay check-in
      abierto (idempotente ante doble clic: segundo intento devuelve el estado actual).
- [ ] Reusar `_lr_attendance_data` para devolver el directorio ya refrescado
      (mismo patrón que save/archive: retornar `lr_pos_employee_directory`).
- [ ] Corrección manual (editar hora) queda **fuera** de esta fase: solo
      entrar/salir con `now`. Si se necesita corregir, va por backend con grupo manager.
- **Archivos:** `models/hr_employee.py`, `static/src/js/employee_screen.js`,
  `static/src/xml/employee_screen.xml` (botón en tarjeta), tests.
- **Aceptación:** mesero entra/sale con un toque; doble clic no duplica asistencias;
  un restringido no puede fichar a otro; horas del día se actualizan sin recargar.

### Fase 3 — Login y cambio de cajero a la altura (1 día)

- [ ] Heredar `pos_hr.LoginScreen` (XML `t-inherit`) para ofrecer **grid de avatares**
      + PIN + gafete en el login, reutilizando `selectCashier(pin, login, list)` —
      nada de verificar PINs en tu código.
- [ ] Mantener el popup nativo de cambio (avatar 40 px, cajero actual + Lock, 5 + “More…”)
      tal cual; solo verificar que tu tema oscuro no rompe contraste ni targets táctiles.
- [ ] Chip de cajero en navbar con avatar (`hr.employee.public/avatar_128`) y rol;
      click abre el selector. “Lock” mantiene la caja abierta.
- **Archivos:** `static/src/xml/login_screen.xml` (nuevo), CSS bajo `static/src/css/`
  con tokens `--lr-*`, manifest `assets` actualizado.
- **Aceptación:** login con PIN y con gafete; PIN erróneo no entra; supervisor no
  puede validar un pago (debe cambiar a cajero/encargado); encargado sí puede desbloquear.

### Fase 4 — Pantalla “Personal” definitiva (1–2 días)

- [ ] Filtro por rol con chips (Todos / Encargado / Cajero / Supervisado /
      Restringido / Sin rol) combinado con la búsqueda textual existente.
- [ ] Tarjeta: avatar/inicial, nombre, puesto, chip de rol coloreado, estado de turno,
      horas hoy, ventas hoy, departamento, teléfono (visible según permiso).
- [ ] Drawer de ficha: foto, nombre, teléfono, correo, puesto, departamento, rol
      (bloqueado si `role_locked`), PIN (vacío = no cambiar), gafete, contacto de
      emergencia. Guardar deshabilitado sin nombre; toast de éxito/error; `Escape`/
      backdrop cierran sin perder tecleo accidental guardado.
- [ ] Archivados: solo encargados (backend ya lo exige); confirmación destructiva
      con `ConfirmationDialog`.
- [ ] Accesibilidad mínima: `aria-label`, foco visible, targets ≥ 42 px, contraste
      AA sobre fondo oscuro.
- **Archivos:** `static/src/js/employee_screen.js`, `static/src/xml/employee_screen.xml`,
  `static/src/css/employee_screen.css`, `__manifest__.py` (assets).
- **Aceptación:** flujo completo alta→rol→PIN→login→venta→ficha visible en una sola
  sesión de prueba; ningún texto cortado a 390 px de ancho.

### Fase 5 — Propinas por empleado (decisión + 1–2 días)

Precondición: decisión de negocio escrita (quién se queda la propina si cambia el
cajero a mitad de la cuenta). Por defecto se adopta **R4** (la cobra quien valida).

- [ ] Sin modelo nuevo al inicio: reporte por empleado desde `pos.order`
      (`employee_id`, estado `paid/done`, `tip` de la orden) reutilizando
      `_lr_sales_data` extendido con suma de propinas del día.
- [ ] Si aparece reparto/pooling, recién ahí se modela (`res.config` o campos en
      `pos.config`): porcentaje por rol/empleado, siempre con `compute_all` de Odoo
      para impuestos y propina fuera de la base gravable.
- [ ] Arqueo: el faltante/sobrante se registra como diferencia; nunca se “cuadra”
      alterando la orden (regla dura nº 5).
- **Archivos:** `models/hr_employee.py` (lectura), vista de reporte si se aprueba,
  tests de suma por empleado en día borde (TZ `lr_day_bounds`).
- **Aceptación:** total de propinas del día = Σ por empleado; la venta no cambia por
  asignar propina; cambio de cajero previo al cobro mueve la atribución de forma visible en el reporte.

### Fase 6 — QA, despliegue y operación (½–1 día)

- [ ] Verificación completa (ver §7) en `odoo_pos_test`; captura de pantallas de
      login, cambio de cajero, Personal y ficha en `docs/capturas/`.
- [ ] Despliegue: actualizar módulo en `odoo_pos` solo con confirmación del usuario
      (`-u la_recaida_employees`), reinicio de contenedor tras añadir estáticos
      (caché de service worker del POS), prueba de login real en caja 2.
- [ ] Rollback: el módulo es aditivo sobre `pos_hr`; revertir el commit del módulo
      y `-u` a la versión anterior no toca órdenes ni sesiones.
- [ ] Operación: runbook de 5 líneas en el propio PR/commit (rotar PINs, dar de
      baja = archivar, corregir una asistencia = backend encargado).

## 6. Fuera de alcance (explícito)

- Horarios/turnos programados, nómina, evaluaciones — eso es `hr`/`hr_holidays`, no POS.
- Mesero por mesa distinto del cajero como **entidad nueva** — primero se prueba si
  R4 (quien cobra) basta; si no, se diseña aparte sobre `pos_restaurant`.
- Toggles visuales por empleado estilo módulo comunitario (cosméticos, no seguridad).
- Tocar `pos_hr`, `point_of_sale` o agregar otro addon de terceros.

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
suma de propinas por empleado con cambio de cajero.

## 8. Riesgos y mitigaciones

| Riesgo | Impacto | Mitigación |
|---|---|---|
| `-u` en `odoo_pos` con datos vivos | Bloqueo de caja | Solo con confirmación; probar antes en `odoo_pos_test` |
| Service worker cachea assets viejos | UI no se refleja | Reinicio tras estáticos + hard reload de caja |
| PINs demo conocidos | Suplantación | Rotación en Fase 1; nunca en git |
| Datos con doble rol heredados | Rol efectivo inesperado | Constraint/test Fase 1 (detecta, no silencia) |
| Propina atribuida al cajero equivocado | Conflicto laboral | Decisión escrita Fase 5 + reporte visible el mismo día |

## 9. Definición de “terminado”

Personal opera end-to-end (alta → rol → PIN/gafete → login → venta → propina →
reporte del mismo día) usando solo `la_recaida_employees` sobre `pos_hr` 20.0,
con tests en verde, lint limpio y captura de evidencia en `docs/capturas/`.
El core queda intacto y revertir no deja datos huérfanos.
