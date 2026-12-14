# Investigación — módulo de auditoría y reportes del POS

Fecha: 2026-12-12 · Alcance: `la_recaida_*`, POS 2, base `odoo_pos`
Método: 5 investigaciones web paralelas (estándares, plataformas, GitHub, comunidad, API Odoo 20)
+ verificación directa en `reference/odoo-20.0/` y en el código propio.

Este documento responde a una pregunta: **qué debe tener un módulo de auditoría y reportes
para este bar, y qué se puede reutilizar**. No propone copiar código de terceros.

---

## 0. Resumen en 10 líneas

1. No existe un estándar legal mexicano de "bitácora del POS". El CFF exige contabilidad en
   sistema, CFDI correcto y conservar **5 años**; no exige un log de auditoría del POS.
2. El estándar internacional que sí aplica es **PCI DSS 4.0.1 req. 10**: 6 campos por evento,
   log inmutable, retención 12 meses (3 consultables) y revisión **automatizada** diaria.
3. La industria no vende "auditoría": vende **excepciones con motivo y aprobador**. Toast,
   SpotOn y TouchBistro tienen 4 a 10 reportes de auditoría cada uno; Clover casi no tiene.
4. El fraude real que reporta la comunidad es concreto: voids después del cobro, borrar el
   ticket en efectivo, descuadre crónico y propinas manipuladas.
5. La defensa que todos recomiendan: tasa de voids/comps **por mesero y por aprobador**,
   arqueo ciego y conteo de licor teórico vs real.
6. En Odoo 20 hay `tip_amount` e `is_tipped`, pero **el core no los llena**: la propina en este
   POS es una línea del producto `TIPS`. Los reportes deben derivarla de la línea.
7. `report.pos.order` existe en 20, pero **no trae** propina, empleado, KDS ni campos `lr_*`.
   Los reportes propios no pueden colgarse de esa vista.
8. `auditlog` OCA **sí está en 20.0.2.0.2** en este repo, con el cron de purga a 180 días
   **desactivado**. La captura ya existe; falta la evidencia y los reportes.
9. Lo que falta hoy no es "registrar cambios": es **inmutabilidad, motivo tipificado,
   aprobador, retención y paquete de evidencia exportable**.
10. El módulo nuevo es `la_recaida_audit`: eventos de negocio inmutables con cadena de hash,
    catálogo de motivos y 12 reportes de excepción. Se apoya en lo que ya existe.

---

## 1. Estándares aplicables

| Norma | Qué exige | Aplica aquí |
|---|---|---|
| PCI DSS v4.0.1 req. 10 | Registrar acceso a datos de tarjeta, acciones de administrador, fallos de acceso y cambios de credenciales. 6 campos: usuario, evento, fecha/hora, éxito/fallo, origen, recurso afectado. Log protegido y respaldado. Revisión **diaria automatizada**. Retención 12 meses, 3 disponibles. | Sí, para cualquier pago con tarjeta. |
| NIST SP 800-92 / SP 800-53 (AU-2, AU-9, AU-11) | Política de log: qué se registra, protección de integridad, retención, archivo. | Guía de diseño. |
| ISO/IEC 27001:2022 A.8.15 | Registro de eventos, protección y retención del log. | Guía de diseño. |
| CFF (MX) art. 28 y 30 | Contabilidad en sistemas; conservar documentación **5 años**. | Retención mínima. |
| CFDI 4.0 / SAT | Cancelación con motivo y soporte documental; desde 2026 el plazo de cancelación cambia. | Motivo obligatorio en cancelaciones. |
| SOX / PCAOB AS 1215 | Documentación del auditor 7 años. | Solo si el bar entra en una auditoría formal. |
| NRA (National Restaurant Association) | Publica benchmarks operativos, **no** un estándar de auditoría de POS. | Benchmark de costos, no de log. |

Fuentes: PCI DSS v4.0.1 (docs-prv.pcisecuritystandards.org, SAQ D), NIST csrc.nist.gov/pubs/sp/800/92,
CFF diputados.gob.mx/LeyesBiblio/pdf/CFF.pdf, SAT minisitio Factura, AS 1215 pcaobus.org,
NRA restaurant.org/research-and-media.

**Regla de retención que se adopta:** guardar eventos **5 años** (fiscal), con los últimos
**12 meses** consultables en Odoo y **3 meses** calientes para revisión diaria. Base de tiempo
sincronizada (NTP) para que el evento cuadre con el corte y con el CFDI.

**Lo que no se pudo verificar:** texto literal de ISO 27001 A.8.15 (paywall); guías de AHLA/ACF
sobre POS (no hay fuente primaria); bitácoras de venta exigidas por licencias de alcohol
estatales (sin fuente).

---

## 2. Qué hacen las mejores plataformas

| Plataforma | Función de auditoría | Reportes de auditoría | Exporta | Permisos |
|---|---|---|---|---|
| Toast | *View Update History* (audit por check) + *Order Activity Log* + *Time Entry Audits* | Voided Orders, Removed Items, Discounts, No Sale, Refunds, Voided Payments, Cash Activity Audit, Cash Drawer Overview, Drawer History, Check Sequence Log | CSV/XLSX/PDF, SFTP | Permisos numerados, p. ej. 4.29 Check Audit |
| Square for Restaurants | *Activity Log* (solo en add-on Advanced Access) | Discounts/comps/voids, Cash drawers, Section sales, Kitchen performance, Close of day | CSV (los de caja **no** se exportan) | reports limited/detailed |
| Lightspeed (K/O/L) | *Audit* por usuario y por dispositivo + *Journal* del check | Cash drawer, Reconciliation, Invoices, X/Z con correcciones | CSV, PDF | por rol POS |
| Clover | **No tiene** audit log; solo *Removed items* y *Cash log* | Employee sales, Removed items, Closeout | CSV vía dashboard | roles + permisos |
| TouchBistro | *Reports → Audit* (10 sub-reportes) | Bills, Outstanding balances, Server gratuity, Tax summary, Reopened bills, Pay ins/outs | CSV/XLSX/PDF | roles editables |
| SpotOn | *Audit Log* + *Audit Actions Report* + *Electronic Journal* | Cash deposit, item removed, void, no sale, order cancelled, order transfer | CSV/XLSX | por puesto de trabajo |
| Oracle Simphony | *Audit Trail* del EMC (configuración) | Financial, Employee Open/Closed Check, Tip, Labor | PMC + BI | privilegios por rol |
| Odoo 20 nativo | Chatter + Caja con diferencia registrada; **sin** log de voids | Orders analysis, Sessions, cierre de caja | XLSX/CSV desde la vista | grupos POS |

**Comparación clave:** Odoo ya tiene la *contabilidad* del cierre y la vista pivote. Le falta
exactamente lo que Toast y SpotOn venden aparte: **reporte de excepciones con motivo y
aprobador**, y **un log que no se pueda borrar**.

Fuentes: support.toasttab.com (Update History, Access Permissions, Cash Management),
squareup.com/help (Reporting with Square for Restaurants), k-series-support.lightspeedhq.com,
clover.com/help (Removed items, Reports overview), help.touchbistro.com (Audit reports),
help.spoton.com (Audit Log, Cash Reconciliation), docs.oracle.com (Simphony Audit Trail).

---

## 3. Qué le duele a la gente (comunidad)

Los 10 problemas más citados, con la evidencia:

1. **Mesero cobra en efectivo y voida el ticket.** r/restaurantowners: *"Servers pocketing cash orders and voiding tickets"*.
2. **Un encargado borra órdenes en efectivo.** $23K sin rastro en la lista de voids; se detectó comparando el export semanal: r/restaurateur *"We just caught cash Embezzlement of $23K"*.
3. **Void o descuento aplicado después del cobro.** r/Restaurant_Managers: se probó con timestamps del POS contra cámaras.
4. **Descuadre de caja crónico.** "Ni un solo día cuadró en 5 años": r/restaurantowners.
5. **Voids post-cierre para cuadrar libros:** blog oficial de Toast sobre robo de empleados.
6. **Bebidas regaladas / sweethearting.** Solo se ve en conteo de licor teórico vs real: r/BarOwners.
7. **Propinas manipuladas y pool opaco:** r/bartenders, r/ToastPOS (glitch de shift review).
8. **No-sale: aperturas de cajón sin venta:** r/smallbusiness.
9. **Comps sin motivo**, concentrados en un mesero o solo en cuentas de efectivo: blogs de Lightspeed, Katalyst.
10. **Los reportes mismos no cuadran** (datos fantasma, totales que cambian): r/ToastPOS *"Reporting Errors... I am done"*.

Qué piden y qué falta:

- Tasa de voids/comps **por mesero y por aprobador**, en porcentaje, contra su promedio de 8 semanas.
- **Arqueo ciego** (el cajero cuenta sin ver el esperado).
- **Motivo cerrado obligatorio** y aprobación de un segundo encargado; nadie aprueba su cuenta.
- Propinas declaradas vs ventas, y propinas del POS vs nómina.
- Comparar timestamps del POS con cámaras en cada excepción rara.
- Lo que no existe en casi ningún POS: **void post-tender separado del void previo**, y
  **quién movió un ítem entre cuentas** (Toast Community #13320).

**Límite de la investigación:** no se obtuvieron posts públicos citables de LinkedIn ni de
grupos de Facebook (contenido tras login). El término "mesas fantasma" no aparece en las
fuentes; el fenómeno real es "ticket borrado".

Fuentes: los hilos de Reddit citados arriba, community.toasttab.com, community.squareup.com,
levelcfo.com, paperchase.ac, katalystos.com, tableview.com.

---

## 4. Qué hay en GitHub (y qué sirve)

### 4.1 Odoo — lo que ya tenemos

| Repo | Versión | Estado | Uso |
|---|---|---|---|
| `OCA/server-tools` → `auditlog` | **20.0.2.0.2, vendorizado aquí** | Activo | Capa de captura campo a campo. Ya instalado y con reglas POS confirmadas. |
| `OCA/pos` → `pos_report_session_summary` | 18.0, sin rama 20 | Referencia | Informe PDF del resumen de sesión. Ya lo cubre `lr_reports_pdf`. |
| `OCA/pos` → `pos_blind_session_closing` | 18.0, sin rama 20 | Referencia | **Cierre ciego**: oculta el esperado salvo grupo "Can see POS closing amounts". |
| `OCA/pos` → `pos_cash_control_extension` | 18.0 | Referencia | Entradas/salidas de efectivo con motivo. |
| `OCA/reporting-engine` → `bi_sql_editor` | 19.0 | No usar | Vistas SQL → reportes. **Choca con I20** (SQL directo en módulo). |
| `OCA/account-financial-reporting` | 19.0, migración 20 en curso | Referencia | Cuadre de caja contra contabilidad. |

Corrección a la investigación inicial: la migración de `auditlog` a 20.0 **ya está hecha** en
este repo (`extra-addons/auditlog/__manifest__.py`, `version = 20.0.2.0.2`). No hay que portar nada.

Un detalle importante del propio `auditlog`: el cron de autovacuum existe pero viene
**desactivado** (`extra-addons/auditlog/data/ir_cron.xml`, `active = eval False`, purga a 180
días). Es decir, hoy no se borra nada; esa es la base correcta para retención larga.

### 4.2 Fuera de Odoo (referencia de diseño, no de código)

| Repo | Licencia | Por qué mirarlo |
|---|---|---|
| `Raktim94/orderrestro` | verificar LICENSE | Su changelog dice literal: el *Audit Log* se puede exportar y **ya no puede editarse ni borrarse**. Es el requisito exacto. |
| `satisfecho/pos` | AGPL-3.0 | Reportes por camarero, mesa, producto y forma de pago; rol `accountant` de solo lectura (`report:read`). |
| `Blair2004/NexoPOS` | GPL-3.0 | Activity tracking + roles; modelo de datos de auditoría de caja. |
| `floreantpos/floreantpos` | MRPL (no OSI) | "Shift report" clásico de restaurante. Solo UX. |
| `uniCenta/uniCentaPOS` | GPL-3.0 | Reportes de caja y auditoría fiscal multi-terminal. Solo ideas. |
| `django-commons/django-simple-history` | BSD-3 | Patrón de tabla histórica con usuario y tipo de cambio; misma idea que `auditlog`. |

Datos de estrellas y último commit: no verificados (la API de GitHub quedó limitada durante la
investigación). Las licencias GPL/AGPL **impiden** copiar código a este repo; se usan como
referencia funcional.

---

## 5. Hallazgos verificados en Odoo 20 (fuente local)

Comprobado en `reference/odoo-20.0/addons/`:

| Dato | Verificación | Consecuencia |
|---|---|---|
| `pos.order.tip_amount` e `is_tipped` existen | `point_of_sale/models/pos_order.py:380-381` | Son campos **solo lectura**. `grep` en todo `addons/` muestra que únicamente `pos_self_order` los escribe. **El core no los calcula.** |
| La propina en este POS es una línea del producto `TIPS` | `pos_config.py:155-156` (`iface_tipproduct`, `tip_product_id` = `product.product`) | Los reportes derivan la propina de la línea, no del campo. Mantiene I5. |
| `pos.order` tiene `amount_difference`, `is_edited`, `has_deleted_line` | `pos_order.py:335, 390, 391` | Señales ya listas para el reporte de excepción. |
| `pos.session` tiene `opening_balance`, `closing_balance`, `closing_difference`, `bank_statement_id` | `pos_session.py:67-86`, `_compute_closing_difference:143` | El arqueo se lee de ahí. Los campos `cash_register_*` de 17/18 **no existen**. |
| `report.pos.order` existe | `report/pos_order_report.py:8-42` | Trae fecha, producto, categoría, sesión, config, margen, forma de pago, preset. |
| `report.pos.order` **no** trae propina, empleado, KDS ni `lr_*` | mismo archivo, `_select()` | No se puede cuelgar el reporte propio de esa vista. Se agrega por ORM. |
| `employee_id` lo aporta `pos_hr` | `pos_hr/models/pos_order.py:9`, `pos_session.py:9` | El reporte por mesero exige `pos_hr` (I17). |
| `pos.payment.payment_status` existe | `pos_payment.py:55` | Filtro de pagos confirmados de I3. |

Consecuencia de diseño: **cero SQL propio** en el módulo nuevo (I20), agregación por
`read_group`/ORM y exportación CSV/PDF desde un wizard, igual que `lr_reports_csv` y
`lr_reports_pdf` de `la_recaida_pos_admin`.

---

## 6. Brecha real: qué tenemos y qué falta

| Capacidad | Hoy | Falta |
|---|---|---|
| Log técnico de cambios | `auditlog` 20.0.2.0.2 con reglas sobre `pos.order`, `pos.session`, `pos.config`, `hr.employee`, `kds.printer`, `lr.pos.operation`, reservas y gaveta | — |
| Evento de negocio | `lr.pos.operation` con tipo, solicitante, **aprobador**, motivo y payload | Motivo **tipificado** (catálogo), no texto libre |
| Inmutabilidad | `lr.pos.operation` no tiene write/unlink en ACL; `auditlog` tampoco borra (cron apagado) | Nadie lo verifica: sin cadena de hash ni prueba de integridad |
| Evidencia exportable | CSV y PDF de ventas (`lr_reports_csv`/`lr_reports_pdf`) | Paquete de auditoría con hash y firma del periodo |
| Reporte de excepciones (voids, comps, descuentos, precio) | No existe | Reporte central, con tasa por mesero y aprobador |
| Arqueo | Gaveta por empleado, `difference_amount`, nota obligatoria, día completo con depósito | Reporte de sobrante/faltante agregado por turno y empleado |
| Propinas | Producto `TIPS`, `iface_tipproduct` activo | Reporte propina vs venta por empleado (hoy solo el total del POS) |
| Permisos de reportes | `lr_reports_data` exige viewer; auditoría solo encargado | Grupo de **auditor de solo lectura**, separado de caja |

**Bug abierto que afecta al módulo:** M-2 de `docs/historico/auditoria-permisos-2026-12-12.md` — la
consola devuelve auditoría global con `sudo()` sin alcance de compañía
(`la_recaida_pos_admin/models/pos_config.py:410-414`). El módulo nuevo debe nacer con alcance
explícito; conviene cerrar M-2 en la misma fase.

---

## 7. Decisiones tomadas

1. **No se copia código de terceros.** Todo vive en `la_recaida_*` (I18).
2. **`auditlog` se queda como captura técnica.** No se reescribe ni se parchea (addon de
   terceros). El módulo nuevo **lee** `auditlog.log` y **escribe** sus propios eventos.
3. **Evento de negocio propio e inmutable** (`lr.audit.event`): append-only, cadena de hash,
   sin `write`/`unlink` para nadie.
4. **Motivo tipificado obligatorio** (catálogo `lr.audit.reason`), no texto libre.
5. **Separación de funciones:** el que cobra no autoriza excepciones; el auditor no toca caja.
6. **Reportes por ORM**, sin SQL en el módulo (I20). Reutilizan `lr_reports_*` como patrón.
7. **Propina derivada de la línea `TIPS`**, nunca de `tip_amount` (verificado: el core no lo llena).
8. **Retención 5 años** con 12 meses consultables; el cron de purga de `auditlog` se deja como está.

---

## 8. Lo que no se pudo verificar

- Estrellas y último commit exacto de los repos de GitHub (API limitada).
- Licencia de `orderrestro`, `ury-erp/ury` y `unicenta-pos` (falta abrir `LICENSE`).
- Matriz de exportación de Clover y de Oracle Reporting & Analytics.
- Existencia de rama 20.0 upstream en OCA (aquí ya está vendorizado, que es lo que importa).
- Requisito de bitácora por licencias de alcohol estatales en México.
