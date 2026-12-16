# Invariantes codificadas

Qué reglas del negocio **impone el código** y cuáles solo se verifican a mano. El catálogo
operativo de referencia (I1–I23, con SQL de comprobación) sigue en `pos-invariantes.md`; este
documento lo mapea contra el código propio y el core Odoo 20 (`reference/odoo-20.0/`, solo lectura)
y marca lo que el código **no** impone. Las rutas abreviadas llevan el concern como primer
segmento: `cash/models/cash_drawer.py:144` = `extra-addons/la_recaida_cash/models/cash_drawer.py:144`.

Leyenda de estado:

- **Código + test**: hay una guarda o constraint y un test que la cubre.
- **Constraint core**: lo impone `reference/odoo-20.0/`, no este repo.
- **Estructural**: no puede ocurrir por el esquema/ORM.
- **Test**: solo hay test de comportamiento.
- **QA / proceso**: no hay guarda automática; se verifica con checklist o comando.
- **Parcial**: cubierto solo en parte.

## 1. Resumen

| ID | Regla | Dónde se impone | Test | Estado |
|---|---|---|---|---|
| I1 | Total = Σ líneas | core calcula; `_lr_split_recompute` (`pos_ops/models/split_check.py:147`) | `test_split_check.py:93,344` | Test |
| I2 | IVA incluido | `pos_config/models/pos_config.py:144-152` | `test_pos_config_validations.py` | Código + test |
| I3 | Σ pagos = total; cambio negativo | core; propina después del pago | `test_payment_change.py:70,99`; `test_tip_after_payment.py:75` | Test |
| I4 | Split conserva centavos | `pos_ops/models/split_check.py:336` (idempotente `:336-342`) | `test_split_check.py:202,344` | Código + test |
| I5 | Propina no gravada | `pos_standard/models/pos_config.py:32-77`; `pos_config/models/pos_config.py:154-155` | `test_tip_after_payment.py:75`; `test_tip_refund.py` | Código + test |
| I6 | Trazabilidad de órdenes/sesiones | reglas `auditlog`; `lr.pos.operation` | `test_operation_log.py:20,38`; `test_audit_event.py:100` | Parcial |
| I7 | Mesa ocupada ⇔ órdenes abiertas | derivada, sin campo; `pos_ops/models/table_state.py:9-14` | `test_table_state.py:60-160`; `test_abandoned.py:56-120` | Código + test |
| I8 | Sin líneas huérfanas | core: `order_id` requerido, cascade, `unique(uuid)` | — | Estructural |
| I9 | Navegación sin pérdida | tours | `test_qa_tours.py`; `branding/tests/test_navigation_tour.py` | QA / tour |
| I10 | Una sesión abierta por config | core `reference/odoo-20.0/addons/point_of_sale/models/pos_session.py:375-383` | — | Constraint core |
| I11 | Arqueo honesto | `cash/models/cash_drawer.py:144-175,237-271` | `test_cash_drawer.py:112,129,161`; `test_blind_close.py`; `audit/tests/test_session_difference.py:77-116` | Código + test |
| I12 | Sesión cerrada inmutable | solo campos de depósito: `cash/models/pos_session.py:45-65` | `test_cash_session_guards.py` | Parcial |
| I13 | Pago ≠ entrega | KDS e inventario desacoplados | `kds/tests/test_kds.py:368,384`; `inventory/tests/test_kds_integration.py:130,143,157` | Código + test |
| I14 | Envío idempotente | `kds_sent_at` (`kds/models/pos_order_line.py:40`) | `test_kds.py:396,424,477`; `inventory/tests/test_consume_event.py:14` | Código + test |
| I15 | Impresora caída no bloquea | `kds/models/kds_print_job.py:58-116` | `test_kds.py:173,184`; `test_kds_integration.py:194` | Código + test |
| I16 | Ticket 80 mm legible | `kds/models/kds_printer.py:16-17,46` | — | QA |
| I17 | Atribución por empleado | guards de pago y PIN | `test_pos_guards.py:250,274,309`; `test_employee_pin.py:68` | Parcial |
| I18 | Terceros intactos | proceso | `git diff` | QA / proceso |
| I19 | Secretos fuera del repo | `.gitignore`, `.env.example` | `git ls-files` | QA / proceso |
| I20 | Escrituras por ORM | `lock_for_update` sin SQL propio (`audit/models/lr_audit_event.py:187`) | revisión de `cr.execute` | QA / proceso |
| I21 | Cobrar, gaveta y cierre separados | `cash/models/cash_drawer.py`; `cash/models/pos_session.py`; toggles `cash/models/pos_config.py:8-33` | `test_cash_drawer.py:91-294`; `test_admin_services.py:123` | Código + test |
| I22 | 86 por ingrediente, nunca automático | `inventory/models/pos_config_86.py`; `lr_inventory_86.py` | `test_86_cascade.py`; `test_86_release.py`; `test_86_provenance.py` | Código + test |
| I23 | Auditoría inmutable, sellada, 5 años | `audit/models/lr_audit_event.py:152-162,204,227`; `pos_config_audit.py:41-55,309-312` | `test_audit_event.py:38,48,61,80,117`; `test_audit_pack.py:28,45`; `test_audit_gaps.py:187-241` | Código + test |

## 2. Constraints reales en la base `odoo_pos`

Consultadas en solo lectura con el MCP `odoo-db`. Son las únicas `UNIQUE`/`CHECK` de las tablas
`lr_*` además de las claves primarias:

| Tabla | Constraint |
|---|---|
| `lr_audit_event` | `UNIQUE (company_id, name)` |
| `lr_audit_kind` | `UNIQUE (code, company_id)` |
| `lr_audit_reason` | `UNIQUE (code, company_id)` |
| `lr_audit_review` | `UNIQUE (date, config_id)` |
| `lr_audit_review_line` | `UNIQUE (review_id, event_id)` |
| `lr_consume_event` | `UNIQUE (line_uuid, kind, seq)`; `CHECK (qty_signed IS NOT NULL)` |

En código, además: `UNIQUE (pin)` en `hr.employee` (`employees/models/hr_employee_pin.py:14`),
`CHECK(lr_audit_retention_years >= 5)` (`audit/models/pos_config_audit.py:309-312`) y
`unique(uuid)` de órdenes y líneas del core
(`reference/odoo-20.0/addons/point_of_sale/models/pos_order.py:407`,
`reference/odoo-20.0/addons/point_of_sale/models/pos_order_line.py:73`).

## 3. Detalle

### I2 — IVA incluido
`pos.config.iface_tax_included` debe ser `"total"`; cualquier otro valor levanta `ValidationError`
con el mensaje "El POS debe mostrar precios con IVA incluido (total)."
(`pos_config/models/pos_config.py:144-152`). Es la única regla fiscal impuesta como constraint.

### I3 / I5 — Pagos, cambio y propina
El cambio se registra como pago negativo y `amount_return` queda positivo; lo cubren
`TestCashChange` (`pos_standard/tests/test_payment_change.py:7-99`). La propina después del pago
sube `amount_total` sin crear pago: la verificación debe comparar
`Σ pagos + tip_amount = amount_total` (`test_tip_after_payment.py:75`). El producto `TIPS` se
resuelve por `default_code` o nombre, con preferencia de compañía (`pos_standard/models/pos_config.py:32-77`),
y la config valida `iface_tipproduct` contra `tip_product_id` (`pos_config/models/pos_config.py:154-155`).
Los reportes de auditoría separan venta, propina, IVA y base (`audit/tests/test_audit_gaps.py:259,302`).

### I4 / I7 — Split, mesas y concurrencia
El split es del servidor: `lr_split_apply` valida ids/uuids, exige `lr_split_enabled`
(`pos_ops/models/split_check.py:19`), bloquea la orden y reproduce la operación por
`operation_uuid` en vez de duplicarla (`pos_ops/models/split_check.py:336-342`). La ocupación de
mesa no se almacena: se deriva de órdenes abiertas; el estado de sala es un campo aparte y acotado
(`pos_ops/models/table_state.py:9-14`). Los cambios de estado bloquean la fila con reintentos y
devuelven error claro si se agotan (`table_state.py:6-7`; tests `test_table_state.py:133,160`).

### I8 / I10 — Reglas del core
No hay código propio: `pos.order.line.order_id` es requerido con cascade y las uuids son únicas
(`reference/odoo-20.0/addons/point_of_sale/models/pos_order_line.py:73`), y el core rechaza más de
una sesión no cerrada por configuración
(`reference/odoo-20.0/addons/point_of_sale/models/pos_session.py:375-383`).

### I11 / I21 — Caja
El esperado de la gaveta replica la definición del cierre del core: fondo + pagos en efectivo de
órdenes no facturadas + movimientos de la ventana (`cash/models/cash_drawer.py:144-175`). Al cerrar
se guarda la diferencia; una gaveta cerrada no se edita ni se borra (`cash/models/cash_drawer.py:82-90`).
El depósito se registra después del cierre, solo por encargado, y `lr_day_complete` exige sesión
cerrada **y** depósito (`cash/models/pos_session.py:38-43,67-83`). Los toggles
(`lr_require_open_drawer`, `lr_drawer_require_note`, `lr_drawer_deposit_required`,
`lr_drawer_block_clocked_in`) viven en `cash/models/pos_config.py:8-33`.

### I12 — Sesión cerrada (parcial)
El código propio solo protege los campos de depósito de una sesión cerrada
(`cash/models/pos_session.py:45-65`). No hay una guarda propia general que impida crear órdenes en
una sesión cerrada ni reabrirla: eso depende del core y de las reglas de `auditlog`. La regla I12 no
está impuesta de extremo a extremo por este repo.

### I13 / I14 / I15 — KDS e inventario
Cobrar no marca entregado ni envía líneas no enviadas
(`kds/tests/test_kds.py:368,384`). El envío se apoya en `kds_sent_at` y solo imprime deltas
(`test_kds.py:396,424,477`). La impresión es un trabajo aparte con reintentos exponenciales
(`min(2**attempts, 60)` minutos, máximo 5 intentos) y nunca propaga el error al cobro
(`kds/models/kds_print_job.py:18,58-116`; tests `:173,184`). El inventario consume al pagar aunque
el KDS esté apagado y evita doble descuento por `lr_consumed_qty`
(`inventory/tests/test_kds_integration.py:130,143,157`).

### I16 — Ticket legible (QA)
`COLS = 48`, `COLS_BOLD = 24` y conexión con `timeout=3` (`kds/models/kds_printer.py:16-17,46`).
No hay test automatizado del ancho ni del codepage: es checklist de QA.

### I17 — Atribución por empleado (parcial)
Los guards exigen actor y capacidad para cobrar o mover efectivo
(`employees/tests/test_pos_guards.py:250,274,309`), y el PIN es único de 4 dígitos
(`employees/models/hr_employee_pin.py:6,14`; `test_employee_pin.py:16-68`). No hay constraint de BD
que obligue `pos_order.employee_id` en órdenes pagadas; el invariante se sostiene por el flujo, no
por el esquema.

### I18 / I19 / I20 — Reglas de proceso
No son código: se verifican con `git diff` sobre addons de terceros, `git ls-files` para secretos y
revisión de `cr.execute`/`psql`. La auditoría evita SQL propio usando `lock_for_update`
(`audit/models/lr_audit_event.py:187`) y los scripts operativos exigen
`CONFIRM_DESTRUCTIVE=1` para mutar.

### I22 — 86 con procedencia
Cada 86 deja una causa en `lr.inventory.86` (`manual`, `cascade`, `stock`); un platillo vuelve a la
venta solo cuando no le queda causa abierta (`inventory/models/lr_inventory_86.py:35-40`). La
cascada solo agrega marcas; el giro inverso ofrece reactivaciones. Límite conocido: el 86
automático por stock no registra causa y se evalúa por criterio de descarte.

### I23 — Auditoría
Eventos append-only incluso con `sudo` (`audit/models/lr_audit_event.py:152-162`), cadena SHA-256
por compañía sellada bajo bloqueo (`:204`), verificación que detecta huecos (`:227`) y retención
mínima de 5 años por constraint Python y `CHECK` SQL
(`pos_config_audit.py:41-55,309-312`). Un catálogo incompleto o un fallo de escritura no bloquea el
cobro (`test_audit_gaps.py:223-241`).

## 4. Verificación

Tests Odoo (contenedor, sobre `odoo_pos`):

```bash
docker compose exec odoo odoo -d odoo_pos --test-tags /la_recaida_pos_standard --stop-after-init
docker compose exec odoo odoo -d odoo_pos --test-tags /la_recaida_cash --stop-after-init
docker compose exec odoo odoo -d odoo_pos --test-tags /la_recaida_audit --stop-after-init
docker compose exec odoo odoo -d odoo_pos --test-tags /la_recaida_inventory --stop-after-init
```

Consultas de solo lectura: las de `pos-invariantes.md` §I1–I23, ejecutables con el MCP `odoo-db`.
Si el código cambia, una referencia deja de resolver y este documento debe corregirse.
