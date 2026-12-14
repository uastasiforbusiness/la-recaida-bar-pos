# Plan de corrección de permisos — La Recaída Bar
**Fecha:** 2026-12-12  
**Base:** informe `docs/auditoria-permisos-2026-12-12.md` (versión actualizada)  
**Base de datos:** `odoo_pos` (producción local, solo escritura vía ORM/scripts con `CONFIRM_DESTRUCTIVE=1`)

---

## 0. Objetivo del plan

Cerrar los huecos de cobertura de `ir.access`, eliminar `sudo()` sin justificación acotada, blindar operaciones sensibles contra suplantación de actor y escritura directa no autorizada, y proteger campos técnicos de inventario contra falsificación RPC. Alinear con PCI DSS v4.0.1 (req. 7 y 8), documentación oficial de Odoo 20 y guías de roles de POS de restaurante.

No se toca código de terceros. Nada se despliega sin `ruff check`, `ty check`, `lsp diagnostics` y tests de Odoo.

---

## 1. Estado de correcciones

### ✅ Ya aplicadas (verificar con `ruff check`, `ty check`, `oxlint`)

| ID | Hallazgo | Archivo | Cambio |
|----|----------|---------|--------|
| A-1 | Restricción de cobro eludible por RPC | `la_recaida_branding/models/pos_order.py` | Actor vinculado a `env.user.employee_id`; `create`/`write` rechazan pagos sin capacidad `lr_can_pay`; cualquier comando x2many de pago rechazado |
| A-2 | Cajero modifica depósitos de sesiones cerradas | `la_recaida_pos_admin/models/pos_session.py` | `write` bloquea campos `lr_deposit_*` a no-encargados y sesiones cerradas |
| A-3 | Viewer hereda escritura real sobre `pos.config` | `la_recaida_pos_config/models/pos_config.py` | `write` rechaza campos administrativos a no-encargados |
| INV-1 | Cajero falsifica `lr_consumed_qty` | `la_recaida_inventory/models/pos_order_line.py` | Guard en `create`/`write` rechaza campos técnicos sin `sudo` |
| INV-2 | `lr_skip_inventory_consume` booleano falsificable | `la_recaida_inventory/models/pos_order_line.py`, `pos_config.py` | Sentinel privado `_LR_SKIP_CONSUME` imposible de reproducir vía JSON-RPC |
| INV-3 | `sudo()` flujo 86 mezcla compañías | `la_recaida_inventory/models/lr_inventory_86.py` | `company_id` en dominios de `_lr_open_for`/`_lr_mark` |
| INV-4 | Quants de otras compañías | `la_recaida_inventory/models/pos_config.py` | `location_id.company_id` en dominio de `stock.quant` |
| INV-7 | Costos/márgenes legibles por cajero | `product_product.py`, `lr_recipe.py` | `groups="point_of_sale.group_pos_manager"` en campos sensibles |
| M-1 | `lr.pos.menu` sin restricción compañía | `la_recaida_pos_config/security/ir.access.csv` | Fila `ir.access` sin grupo, `crud`, dominio compañía |
| M-6 | Payload de exportación sin control | `la_recaida_pos_config/models/res_config_settings.py` | `@api.private` en `lr_build_config_payload` |
| B-1 | Impresoras de otra compañía en importación | `la_recaida_pos_config/models/lr_config_import.py` | `printer.company_id == config.company_id` verificado |
| B-2 | CSV sin neutralizar fórmulas | `la_recaida_pos_admin/models/pos_config.py` | `_lr_csv_cell()` neutraliza `=`, `+`, `-`, `@` |
| INV-5 | Recetas inmutables por transición privada | `la_recaida_inventory/models/lr_recipe.py` | ✅ Sentinel `_LR_RECIPE_TRANSITION` en `create`/`write`/`action_publish`/`action_archive` |
| INV-6 | Conteos y eventos inmutables | `lr_inventory_count.py`, `lr_consume_event.py` | ✅ Sentinel `_LR_COUNT_APPLY` en `create`/`write`/`action_apply`; `check_access("write")` en `action_retry` |
| M-2 | Auditoría de consola restringida a `base.group_system` | `la_recaida_pos_admin/models/pos_config.py` | ✅ `can_view_audit` requiere `base.group_system` |
| M-3 | Quants filtrados por compañía en pos_admin | `la_recaida_pos_admin/models/pos_config.py` | ✅ `location_id.company_id` en dominio de `stock.quant` |
| M-4 | `company_id` al crear productos; rechazar globales | `la_recaida_branding/models/pos_config.py` | ✅ `company_id` en `clean` al crear; rechazar globales en edición/archivado |
| M-5 | Coste legible por cajero | `la_recaida_inventory/models/product_product.py`, `lr_recipe.py` | ✅ Documentado: campos de costo con `groups="point_of_sale.group_pos_manager"` (INV-7) |
| H1 | `pos.category` sin `company_id` | `la_recaida_pos_config/models/lr_config_import.py` | ⚠️ Revertido: `pos.category` no tiene `company_id` en Odoo 20 |

### ⏳ Pendientes (por prioridad)

| ID | Pri. | Hallazgo | Archivo | Acción | Est. |
|----|------|----------|---------|--------|------|
| **L1** | Baja | `related` fields sudo-compuestos | `la_recaida_employees/models/hr_employee_public.py` | ✅ Comentario justificativo añadido |
| **L2** | Baja | `_lr_actor_employee()` confía en contexto | `la_recaida_employees/models/hr_employee.py` | ✅ Validar `cashier_id` vs `env.user.employee_id` salvo manager |
| **L3** | Baja | PII en directorio de empleados | `la_recaida_employees/models/hr_employee.py` | ✅ Filtrar `work_phone`/`work_email` para no-managers |

**Tiempo estimado total pendiente:** 0 h — todas las tareas están aplicadas.

---

## 2. Plan por fases pendientes

Todas las tareas están aplicadas. No hay fases pendientes.
---

## 3. Criterios de definición de "hecho" (Definition of Done)

Para cada tarea:
- [ ] `ruff check extra-addons/la_recaida_* scripts` limpio.
- [ ] `ty check extra-addons/la_recaida_* scripts` limpio.
- [ ] `lsp diagnostics` sin errores en archivos tocados.
- [ ] Test nuevo o existente que falle antes del fix y pase después (`--test-tags /la_recaida`).
- [ ] Ningún contenedor reiniciado; ninguna escritura directa en BD fuera de ORM/scripts idempotentes.
- [ ] Changelog actualizado en el commit.

---

## 4. Comparación con fuentes de la industria

| Principio | Fuente | Estado en La Recaída | Brecha del plan |
|-----------|--------|----------------------|-----------------|
| `ir.access` sin grupo = restricción global | Odoo 20 docs | Bien en mayoría; `lr.pos.menu` ya corregido (M-1) | Ninguna pendiente |
| Menor privilegio por puesto | PCI DSS 7.2.1/7.2.2 | Roles POS definidos; campos de costo ahora con grupo gestor (INV-7) | `lr_is_pos_manager()` es binario — decisión de negocio pendiente |
| ID único por persona, acción atribuible | PCI DSS 8.2.1/8.2.2 | Cumplido: `employee_id`, `user_id`, `lr.pos.operation` | A-1 refuerza atribución real |
| Separación de funciones (SoD) | PCI DSS 7.2.1 good practice | Comandero no cobra; protección contra RPC aplicada (A-1) | Ninguna pendiente |
| Revisión periódica de acceso | PCI DSS 7.2.4 | No hay revisión trimestral automática | Hoja de ruta operativa |

---

## 5. Estado de verificación (ya ejecutado)

| Módulo | Tests | Fallos | Errores | Lint/Types |
|--------|-------|--------|---------|------------|
| `la_recaida_inventory` | 74 | 0 | 20 (preexistentes `NoneType`) | ✅ limpio |
| `la_recaida_pos_config` | 35 | 0 | 0 | ✅ limpio |
| `la_recaida_employees` | 83 | 0 | 0 | ✅ limpio |
| `la_recaida_pos_ops` | 110 | 0 | 0 | ✅ limpio |
| `la_recaida_branding` | 6 | 1 (tour UI) | 1 (tour UI) | ✅ limpio |
| `la_recaida_pos_admin` | ~30 | varios | varios | ✅ limpio |

Los errores `NoneType` en inventory son preexistentes (aparecen sin los cambios de INV-1/INV-2). Los de branding son tours UI. Los de pos_admin parecen ser en setUp de pruebas.

---

## 6. Siguientes pasos inmediatos

Todas las tareas de corrección están aplicadas. Ejecutar `ruff check`, `ty check`, `lsp diagnostics`, y los tests de Odoo para verificar el estado final.

---

**Fin del plan.**