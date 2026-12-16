# Blueprint — `la_recaida_audit` (auditoría y reportes)

Fecha: 2026-12-12 · Base: `docs/investigacion-auditoria-reportes.md` · POS 2 · `odoo_pos`
Estado: **fases 1 a 4 implementadas y en producción** (`extra-addons/la_recaida_audit`,
instalado en `odoo_pos`, 28 tests en verde, 2026-12-12). Fases 1, 3, 4 y 5 completas;
la fase 2 queda parcial solo por comps y reapertura de cuenta. La fase 3 incluye el
checklist diario y la fase 5, PMIX, mermas, consumo, KDS, sesiones, bitácora y dashboards
por rol. El I23 fue aprobado por el dueño y ya está en `docs/pos-invariantes.md` y
`AGENTS.md`.

---

## 0. Estado de implementación (2026-12-12)

| Fase | Estado | Qué quedó hecho | Qué falta |
|---|---|---|---|
| **0** Aprobación | ✅ | Blueprint, 8 motivos semilla y 27 tipos de evento. | — |
| **1** Núcleo inmutable | ✅ | `lr.audit.kind`, `lr.audit.reason`, `lr.audit.event` con hash SHA-256, ACL por grupo y compañía, tests de inmutabilidad y cadena. | Prueba de 1.000 eventos (hoy 6) y test explícito de alcance por compañía. |
| **2** Captura y excepciones | ✅ parcial | Hooks desde `lr.pos.operation` (voids, descuentos, precio, reembolsos, cancelación, splits, traspasos, cambio de tipo, mesas abandonadas), void post-cobro, reportes 1–3. | Captura de **comps** como operación propia y de reapertura de cuenta; no existe el tipo `order_reopened`. |
| **3** Caja y propinas | ✅ | Diferencia de gaveta al cerrar, propina derivada de `tip_product_id`, captura de **propina editada/eliminada**, reportes de arqueo, propinas y pagos, y **checklist diario** (`lr.audit.review` + cron). | Cuadre automático contra el corte Z: hoy la diferencia se revisa, no se concilia sola. |
| **4** Evidencia | ✅ | `lr.audit.pack` con ZIP (CSV, manifiesto, cadena), SHA-256, generar/verificar/descargar. | Firma criptográfica del paquete y PDF dentro del ZIP (el PDF existe aparte, en el resumen). |
| **5** Operación | ✅ | PMIX, **mermas y consumo**, KDS, ventas por empleado/hora, sesiones, bitácora `auditlog`, **dashboards del dueño y del encargado**, panel en la consola del POS. | —; solo faltaría un dashboard configurable por el usuario. |

**Extra no previsto, ya implementado:** panel de solo lectura en la consola del POS,
captura de PIN fallido (login local y autorizaciones de servidor), deduplicación de
eventos de propina, **dashboards por rol**, **checklist diario con cron** y documentación
de industria/UI (`docs/investigacion-auditoria-ui.md`).

---

## 1. Objetivo y límites

**Objetivo:** que el dueño pueda responder, sin abrir la base, tres preguntas por turno:
quién hizo qué, cuánto costó, y qué no cuadra.

**Dentro del alcance:**

- Evento de negocio inmutable con motivo tipificado y aprobador.
- 12 reportes de excepción, caja, propinas y operación.
- Paquete de evidencia exportable y verificable para auditoría externa.
- Permisos separados para auditor, encargado y cajero.

**Fuera del alcance:**

- Sustituir `auditlog` (se usa tal cual, es addon de terceros).
- Contabilidad formal o conciliación bancaria automática.
- Reportes multi-sucursal o franquicia.
- Cualquier SQL propio, cualquier escritura directa a la base (I20).

**Invariantes que el módulo debe respetar:**
I1 (total = Σ líneas) · I3 (Σ pagos = total, cambio negativo) · I5 (propina no gravada) ·
I6 (trazabilidad; orden pagada no se edita) · I11 (arqueo honesto) · I12 (sesión cerrada
inmutable) · I17 (atribución por empleado) · I20 (escrituras solo por ORM) · I23 (auditoría
inmutable, aprobado el 2026-12-12).

---

## 2. Arquitectura en tres capas

```mermaid
flowchart LR
  A["POS / backend<br/>acciones del flujo"] -->|"evento de negocio<br/>(sudo interno)"| E["lr.audit.event<br/>append-only + hash"]
  B["Cualquier write<br/>a modelo auditado"] -->|"hook auditlog"| L["auditlog.log<br/>captura técnica"]
  E --> R["reportes ORM<br/>list/pivot/CSV/PDF"]
  L --> R
  E --> P["lr.audit.pack<br/>ZIP + SHA-256"]
```

Regla de oro: **el POS nunca escribe el evento directamente**. El POS manda `reason_id` y la
autorización; **el servidor** valida grupo, motivo y aprobador, y escribe el evento con
`sudo()` acotado, igual que `lr.pos.operation.log()` hoy.

Por qué no reutilizar solo `auditlog`: registra campos y valores, no **intención**. Un void y
una corrección de captura se ven igual. El auditor necesita el motivo y quién lo autorizó.

---

## 3. Modelos

### 3.1 `lr.audit.reason` — catálogo de motivos (nuevo)

| Campo | Tipo | Nota |
|---|---|---|
| `code` | Char, required | `unique(code)` por compañía. Se usa en reportes. |
| `name` | Char, required, translate | Texto visible en el POS. |
| `kind_ids` | M2m a `lr.audit.kind` | Qué eventos lo aceptan. |
| `requires_approver` | Boolean | Void/comp/reembolso: verdadero por defecto. |
| `requires_note` | Boolean | Nota libre además del motivo. |
| `active`, `company_id` | — | Multi-compañía, igual que el resto del repo. |

**Semilla (`data/`):** 8 motivos cerrados, basados en las prácticas citadas en la
investigación: *error de captura*, *producto agotado (86)*, *cortesía autorizada*,
*cliente inconforme*, *producto dañado*, *error de cocina*, *prueba de calidad*,
*cancelación fiscal*. Todos con `requires_approver` salvo los dos primeros.

### 3.2 `lr.audit.kind` — tipo de evento (nuevo)

Campos: `code`, `name`, `severity` (`info`/`warn`/`critical`), `needs_money`
(Boolean: el evento lleva importe), `requires_reason`, `requires_approver`, `sequence`,
`active`. Datos, no código: agregar un tipo es una fila, no un deploy.

Tipos cargados (27): `void`, `void_after_payment`, `line_deleted_sent`,
`discount_override`, `price_override`, `refund_override`, `comp`, `cancel_order`,
`abandoned_order`, `preset_override`, `table_transfer`, `transfer_server`, `check_split`,
`check_merge`, `undo_split`, `move_item`, `split_item`, `cash_in`, `cash_out`, `no_sale`,
`drawer_difference`, `drawer_override`, `deposit_registered`, `tip_edited`, `tip_removed`,
`pin_failed`, `permission_change`.

`void` y `preset_override` no estaban en la lista original; `discount_applied`,
`refund`, `order_reopened`, `drawer_open_no_sale`, `drawer_difference_note` y
`table_merge` no se cargaron (se usan `discount_override`, `refund_override`,
`drawer_difference` y `check_merge`).

### 3.3 `lr.audit.event` — el registro inmutable (nuevo, núcleo)

| Campo | Tipo | Regla |
|---|---|---|
| `name` | Char | `IR-sequence` global (`lr.audit.event`). |
| `kind_id` | M2o `lr.audit.kind`, required | — |
| `occurred_at` | Datetime, required, index | Hora del hecho, no del insert. |
| `user_id` | M2o `res.users`, required | **Siempre** `env.user` del servidor. |
| `employee_id` | M2o `hr.employee` | El cajero/mesero cuando exista (I17). |
| `session_id` | M2o `pos.session`, index | — |
| `order_id` | M2o `pos.order`, index | — |
| `line_id` | M2o `pos.order.line` | — |
| `payment_id` | M2o `pos.payment` | — |
| `config_id`, `table_id`, `company_id` | M2o | Alcance de reportes. |
| `amount` + `currency_id` | Monetary | Redondeo de moneda, sin floats crudos (I2). |
| `reason_id` | M2o `lr.audit.reason` | Opcional; su ausencia queda marcada como incumplida. |
| `reason_note` | Text | Texto del motivo o la nota del flujo original. |
| `approver_id` | M2o `hr.employee` | Distinto de `employee_id`; si no, se marca `missing_approver`. |
| `prev_value`, `new_value` | Text (JSON) | `json.dumps`, sin `eval`. |
| `origin` | Char | `pos` o el valor que el hook conozca; no se confía en el cliente. |
| `hash_prev`, `hash_self` | Char(64) | Cadena SHA-256 por compañía. |
| `retention_until` | Date | `occurred_at + 5 años`. |

**Inmutabilidad, en cuatro capas:**

1. ACL: solo `r` para los grupos de auditoría. Sin `c`, `u`, `d`.
2. `write()` y `unlink()` sobrescritos: lanzan `AccessError` siempre, incluso con `sudo()`,
   salvo el flag privado de sellado de hash en `create`.
3. Cadena de hash: `hash_self = sha256(hash_prev + payload_canónico)`. `hash_prev` es el
   `hash_self` del evento anterior de la compañía.
4. Restricción de compañía en `ir.access` (modelo unificado de Odoo 20) + secuencia e
   `hash` por evento.

**Sellado implementado:** `create()` inserta el evento y luego lo sella. La cabeza de la
cadena vive en `res.company.lr_audit_head_hash` y el contador `lr_audit_seq` se escribe antes
de leerla: esa escritura bloquea la fila de la compañía y serializa a los que sellan a la vez,
sin SQL propio ni flag de contexto (I20). `write()` y `unlink()` fallan siempre; el sello usa
`models.Model.write` desde dentro del servidor. El payload canónico se arma con campos fijos.

**Verificación:** recorre los eventos en orden de id desde el enlace del primero, así un
reporte de un mes no fracasa por no empezar en el génesis. Un evento borrado en medio rompe
el enlace y la verificación falla.

**Retención:** se fija por evento con `pos.config.lr_audit_retention_years` (mínimo 5) y no
existe cron de purga; `auditlog` conserva su cron desactivado.

### 3.4 `lr.audit.pack` — paquete de evidencia (nuevo)

| Campo | Tipo | Nota |
|---|---|---|
| `date_from`, `date_to`, `config_id` | — | Periodo y POS. |
| `state` | Selection | `draft` / `generated` / `verified` / `failed`. |
| `event_count`, `head_hash` | Integer, Char | Cabeza de la cadena al generar. |
| `zip_file` | Binary | ZIP con `eventos.csv`, `manifiesto.json`, `LEEME.txt` y la cadena. |
| `sha256` | Char(64) | Hash del ZIP final (verificable con `sha256sum`). |
| `generated_by_id`, `generated_at`, `verified_at` | — | Quién generó y cuándo se verificó. |

**Verificación implementada:** recalcula la cadena del rango, compara contra la cabeza
actual y deja `state = verified` o `failed`; si falla, avisa con el id del primer evento malo
y conserva el paquete original. El ZIP no lleva firma criptográfica ni PDF: el PDF del
resumen se genera aparte y el sello es SHA-256.

### 3.5 Campos de política en `pos.config` (extensión)

| Campo | Tipo | Uso |
|---|---|---|
| `lr_audit_void_max_pct` | Float, default 5.0 | Umbral de tasa de voids por mesero. |
| `lr_audit_comp_max_pct` | Float, default 4.0 | Umbral de comps. |
| `lr_audit_review_required` | Boolean | Exige marcar la revisión diaria. |
| `lr_audit_retention_years` | Integer, default 5 | Retención; nunca menor a 5. |

Los umbrales se usan **para alertar, nunca para bloquear el cobro** (misma regla que I15).

---

## 4. Los 12 reportes

Todos por ORM (`_read_group` + vistas `pivot`/`graph`/`list`), sin SQL propio. La exportación
nativa de Odoo cubre CSV/XLSX; el wizard **Resumen de auditoría** agrega PDF/CSV con KPIs por
empleado. Ninguno escribe. Filtran por compañía y por `config_id`.

| # | Reporte | Fuente | Qué responde | Invariante |
|---|---|---|---|---|
| 1 | Excepciones del día | `lr.audit.event` | Voids, comps, descuentos, precio y reaperturas con motivo y aprobador | I6 |
| 2 | Tasa por mesero | `lr.audit.event` | % voids/comps sobre venta, por empleado y aprobador, contra 8 semanas | I17 |
| 3 | Void post-cobro | `lr.audit.event` + `pos.order` | Excepciones después de `state = paid`; el hueco que casi ningún POS cubre | I6, I12 |
| 4 | Arqueo por turno | `pos.session` + `lr.pos.cash.drawer` | Esperado vs contado, sobrante/faltante, nota y quién depositó | I11 |
| 5 | Propinas vs venta | líneas con `pos.config.tip_product_id` | Propina por empleado y turno, **fuera** de la base gravable | I5 |
| 6 | Ventas por hora y day-part | `pos.order` | Ticket promedio, comensales, rotación de mesa | I1 |
| 7 | PMIX | `pos.order.line` | Unidades, venta, share y voids por producto | I1 |
| 8 | Formas de pago y depósito | `pos.payment` | Σ pagos = total, efectivo vs depósito registrado | I3 |
| 9 | Mermas y consumo | `lr.waste`, `lr.consume.event` | Merma por producto/motivo y consumo por estación; **no costea** ni compara contra teórico | I11 / I17 |
| 10 | KDS | `pos.order.line` (`kds_*`) | Preparación, entrega, tardadas y canceladas | I13, I14 |
| 11 | Bitácora de accesos y configuración | `auditlog.log` filtrado a modelos POS | Login fallido, cambio de PIN/rol, cambio de precio de carta | I6 |
| 12 | Paquete de evidencia | `lr.audit.pack` | ZIP con CSV, manifiesto, cadena y SHA-256 del periodo | I6 |

**Estado de los 12:** implementados los 12, más **sesiones y cierre** como reporte extra.
El 9 se entrega como dos vistas de solo lectura sobre `lr.waste` y `lr.consume.event`
(`Mermas y consumo`), con pivote por motivo/estación, y sus totales aparecen en los
dashboards. El reporte 6 cubre ventas por empleado, día y hora, pero **no** comensales ni
rotación de mesa. La entrada sigue siendo el menú, el panel del POS y dos dashboards por
rol (`lr.audit.dashboard`, acciones cliente `lr_audit_dashboard`).

**Detalle de propina (verificado):** `pos.order.tip_amount` existe pero el core no lo llena
en el flujo del bar (`reference/odoo-20.0/addons/point_of_sale/models/pos_order.py:380-381`).
El reporte suma las líneas del producto configurado en `pos.config.tip_product_id`, no el
código `TIPS`; si no hay producto de propina, muestra cero y no inventa datos.

**Detalle de `report.pos.order`:** se usa para el análisis de ventas que ya trae (producto,
categoría, margen, preset). Para propina, empleado y KDS **no sirve**: es una vista SQL sin esos
campos. Los reportes 1–3 y 5–6 se agregan por ORM sobre `pos.order` / `pos.order.line`.

**Detalle del panel en el POS:** quedó como pestaña **Auditoría** dentro de la consola del
encargado (`LrAdminScreen`), no en "Reportes". Es solo lectura: periodo Hoy/Semana/Mes, KPIs,
últimos 60 eventos y excepciones por empleado. El RPC es `pos.config.lr_audit_panel`.

---

## 5. Permisos (separación de funciones)

| Grupo | Quién | Puede | No puede |
|---|---|---|---|
| `group_lr_audit_viewer` | Encargado | Ver los reportes y exportar | Editar eventos, autorizar excepciones |
| `group_lr_audit_manager` | Dueño / gerente | Catálogo de motivos, umbrales, generar y verificar paquetes | Cobrar ni abrir sesión como auditor; no hay flujo de “cerrar excepción” |
| `group_lr_audit_external` | Auditor externo / contador | Leer eventos y paquetes de su compañía | Ver caja, propinas nominales ni editar nada |
| `point_of_sale.group_pos_manager` | Encargado en piso | **Autorizar** un void/comp con motivo y PIN | Generar paquetes de evidencia |

Implementación real:

- `security/ir.access.csv`: `lr.audit.event` solo `r` (viewer, manager, external);
  `lr.audit.pack` `r` + `crud` para manager; `lr.audit.kind` y `lr.audit.reason` `r` para
  viewer, `crud` para manager, y `r` de motivos para external; wizard de reporte `crud`.
- Restricciones de compañía con filas sin grupo y dominio `company_id in company_ids`
  (`ir.access` de Odoo 20, no `ir.rule`).
- `group_lr_audit_viewer` está implicado por `point_of_sale.group_pos_manager`; manager
  implica viewer; external **no** implica `point_of_sale.group_pos_user`.
- Dashboards: el menú del dueño exige manager y el del encargado, viewer; el RPC
  `lr.audit.dashboard` revalida el rol en servidor y degrada a encargado si un viewer pide
  el del dueño. La revisión diaria es `crud` para viewer/manager y solo lectura para
  external; el checklist no bloquea el POS.
- **Cambio respecto al diseño:** la regla `approver_id != employee_id` **no bloquea**;
  se registra y el evento queda con `missing_approver` / `is_compliant = False`, porque el
  módulo nunca puede tumbar el cobro. Los reportes y el panel muestran esos eventos.

El reporte 11 usa dominio explícito por modelo y compañía, lo que de paso acota el hallazgo
**M-2** de la consola.

---

## 6. Contrato con el POS (servidor manda)

```text
Acción real (void, descuento, gaveta, propina, PIN)
       │
       ├─ el flujo del POS ya validó grupo/motivo/PIN donde corresponde
       ├─ hook del servidor mapea el hecho a un kind_code
       ├─ lr.audit.event._lr_log() escribe con sudo acotado,
       │   actor = env.user, hora del servidor, compañía de la operación
       ├─ si falta el tipo en el catálogo: no escribe y NO bloquea
       └─ si falta motivo o aprobador: escribe igual y lo marca incumplido
```

No existe un RPC `lr_audit_register` abierto al cliente: el POS no crea eventos directamente.
El único reporte desde el cliente es `lr_audit_report_pin_failure`, que no acepta payload libre
ni credenciales. Nada confía en el contexto del cliente: es la lección de los críticos A-1 y
L2 de `docs/historico/auditoria-permisos-2026-12-12.md`.

---

## 7. Fases

| Fase | Estado | Criterio de cierre | Resultado |
|---|---|---|---|
| **0** Aprobar blueprint y motivos | ✅ | Decisión escrita | Aprobado; 8 motivos y 27 tipos cargados. |
| **1** Núcleo, hash, ACL, tests | ✅ | `write`/`unlink` fallan incluso con `sudo`; cadena válida en 1.000 eventos | Cumple inmutabilidad; cadena probada con 6 eventos, no 1.000. |
| **2** Captura en voids, comps, descuentos, precio y reapertura + reportes 1–3 | ✅ parcial | Void post-cobro con motivo y aprobador; tasa por mesero | Voids, descuentos, precio, reembolsos, cancelación, splits y traspasos capturados; **comps y reapertura pendientes**. |
| **3** Arqueo, propinas, pagos y cierre diario | ✅ | Cuadre contra el corte Z sin diferencias | Arqueo, propinas (incluye edición/borrado), pagos y **checklist diario con cron** listos; el cuadre contra el corte Z sigue manual. |
| **4** Paquete de evidencia | ✅ | Alterar un evento en una copia → `failed` | Generar, verificar y descargar; falta firma criptográfica. |
| **5** PMIX, mermas, KDS, bitácora y dashboards | ✅ | Un dashboard por rol sin permisos extra | PMIX, mermas, consumo, KDS, sesiones, bitácora, panel POS y **dashboards del dueño y del encargado** listos, cada uno con su grupo. |

Cada fase: `ruff`, `ty`, `oxlint` (cuando hay JS), `--test-tags /la_recaida_audit` y
recorrido de los invariantes tocados. Sin reinicios ni `setup.sh` sin pedirlo.

---

## 8. Pruebas que debe traer el módulo

Implementados (28, todos en verde):

| Test | Verifica |
|---|---|
| `test_event_is_created_with_sequence_and_retention` | Secuencia, retención y sello inicial |
| `test_cannot_create_without_the_server_context` | El cliente no puede crear eventos |
| `test_cannot_be_edited_even_with_sudo` | `write` y `unlink` fallan también con `sudo` |
| `test_unknown_kind_does_not_block_the_caller` | Catálogo incompleto no tumba el flujo |
| `test_hash_chain_is_continuous` / `test_verification_detects_a_missing_event` | Cadena continua y detección de evidencia faltante |
| `test_self_approval_is_flagged` / `test_distinct_approver_is_compliant` | Aprobador igual al ejecutor queda marcado |
| `test_operation_log_is_mirrored_as_an_event` | Hook de `lr.pos.operation` |
| `test_retention_below_five_years_is_rejected` | Retención mínima |
| `test_pack_generate_and_verify` / `test_pack_verify_detects_a_gap` / `test_download_requires_a_generated_pack` | ZIP, SHA-256, verificación y descarga |
| `test_empty_period_returns_zeroed_totals` / `test_events_are_aggregated_by_employee` / `test_csv_export_is_downloadable` | Resumen de auditoría |
| `test_panel_is_read_only_and_scoped_to_the_pos` / `test_panel_rejects_a_user_without_the_audit_group` | Panel del POS y permisos |
| `test_tip_and_pin_kinds_are_seeded` / `test_wrong_pin_in_the_pos_is_recorded` / `test_wrong_approval_pin_is_recorded_server_side` / `test_reporting_a_pin_failure_does_not_require_a_valid_pos` | PIN fallido y catálogo |
| `test_checklist_gathers_exceptions_and_requires_handling` / `test_a_note_justifies_an_unmarked_item` | Checklist: carga excepciones, exige marcar o justificar, y confirma |
| `test_cron_creates_one_review_without_duplicates` | El cron del día anterior es idempotente y no duplica el checklist |
| `test_manager_sees_the_owner_dashboard` / `test_viewer_gets_the_manager_dashboard_and_not_the_owner_one` | Dashboard por rol y rechazo sin grupo de auditoría |

Pendientes de prueba: cadena con 1.000 eventos, alcance por compañía con usuario de otra
compañía, void post-cobro dentro de una sesión POS real, edición/borrado de propina dentro
de una sesión POS, y render de los dashboards y de la consola en navegador (hoy la vista
Owl solo se verificó por lint y por carga de acciones).

---

## 9. Riesgos y decisiones pendientes

1. **Serialización del hash — resuelto.** El contador de la compañía se escribe dentro de la
   transacción y bloquea la fila, así dos sellados simultáneos se ordenan sin SQL propio.
2. **Volumen — pendiente.** 300–800 eventos por turno se quedan en la misma tabla; no hay
   archivo anual (`lr.audit.archive`). Revisar a los 12 meses.
3. **Propina — resuelto.** El reporte y la captura usan `pos.config.tip_product_id`, no el
   código `TIPS`.
4. **`auditlog` no es inmutable por diseño.** Sus filas se pueden borrar por RPC con el grupo
   correcto. El evento propio es la evidencia; `auditlog` es la pista técnica.
5. **I23 — aprobado y documentado** (2026-12-12) en `docs/pos-invariantes.md` y `AGENTS.md`.
6. **PIN fallido desde el POS.** El login compara el PIN en el cliente, así que ese fallo se
   reporta desde el navegador; un cliente malicioso podría omitirlo o spamear el evento. La
   autorización por PIN sí se registra en servidor. No se guarda PIN ni hash.
7. **Borrado de propina.** El flujo nativo de propina crea y borra líneas temporales en el
   cliente; el hook solo registra el `unlink` cuando la cuenta ya está propinada, pero un
   reintento de propina podría dejar un `tip_removed` de más. Revisar con una sesión real.
8. **Comps y reapertura.** No hay operación de comp ni tipo `order_reopened`; si el flujo se
   agrega, el mapeo es una fila en `KIND_BY_OPERATION` más el catálogo.
9. **Mermas por unidad.** El total de mermas suma `qty` de unidades distintas; sirve para
   detectar volumen, no para costear. El costo por producto y la conciliación contra el
   corte Z siguen fuera del módulo.
10. **Dashboards en navegador.** Las acciones cliente y el RPC están probados, pero el
    render Owl no se revisó visualmente; falta abrirlo con un usuario de cada rol.
