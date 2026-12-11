# Blueprint técnico: `la_recaida_pos_config` y Salón

| | |
|---|---|
| **Documento** | Blueprint de implementación para desarrolladores |
| **Versión** | 1.0 |
| **Fecha** | 2026-12-10 |
| **Estado** | Aprobado — decisiones cerradas: **opción A** (panel solo admin) e **I2 solo POS 2** |
| **Plan padre** | `PLAN_CONFIG_SALON.md` (revisión 3) |
| **Referencias** | `docs/pos-invariantes.md`, skills `odoo-pos-20` y `pos-restaurante`, fuente `reference/odoo-20.0/`, core del contenedor `uastasi-odoo20` |
| **Regla de oro** | Todo modelo, campo o línea citado aquí fue verificado contra el fuente el 2026-12-10. Si al implementar algo no coincide, **para y re-verifica**; no asumas de memoria. |

---

## 1. Resumen ejecutivo

Trabajo sobre los módulos existentes `la_recaida_pos_config`, `la_recaida_pos_ops`, `la_recaida_branding`, `la_recaida_pos_admin` (con impacto medido en `la_recaida_pos_standard`). Cuatro objetivos:

1. **Cerrar el agujero de Guardar** (P0/P1.3): hoy un encargado sin `base.group_erp_manager` puede guardar el panel de ajustes; los valores se commitean pero `execute()` falla con `AccessError` y la UI miente. Solución decidida: **opción A** — el panel queda solo para `base.group_system`; el encargado opera desde la consola in-POS.
2. **Blindar los campos sensibles en el ORM** (P1.1/P1.2): `@api.private` en el payload de respaldo y validación en `write()`/`create()` de `pos.config` para IVA (I2), propina (I5) y campos de apariencia/salón, con exigencia de encargado y bypass `su`.
3. **Auditoría real** (P1.4): reglas `auditlog.rule` sobre `pos.config`, `pos.category` e `ir.config_parameter`.
4. **UX del salón y arquitectura de campos** (P2/P3): textos/comentarios correctos, notificación en caliente opcional, y mover `lr_theme`/`lr_floor_view` a `la_recaida_branding`.

**No-goales explícitos:** no crear un modelo nuevo de configuración, no SQL directo, no tocar core ni addons de terceros, no `-u` en producción sin aprobación, no sobrescribir `res.config.settings.execute()` (era la opción B, descartada).

## 2. El bug que gobierna todo (leer antes de tocar nada)

Flujo real, verificado en el core del contenedor:

1. El webclient de Ajustes ejecuta `record.save()` (**RPC #1, commitea**) y después llama `execute()` (**RPC #2**). Fuente: `web/static/src/views/form/form_controller.js:740-754` (`beforeExecuteActionButton`) y `settings_form_controller.js` (`save()` dispara el botón `execute`).
2. `execute()` exige `env.is_admin()` → `AccessError("Only administrators can change the settings")`. Fuente: `odoo/addons/base/models/res_config.py:347-365`. `is_admin()` = superusuario o `base.group_erp_manager` (`odoo/orm/environments.py:184-187`, `res_users.py:1297-1301`).
3. Nuestro `security/ir.access.csv` da `u` sobre `res.config.settings` a `group_lr_config_manager`; ese grupo implica `point_of_sale.group_pos_manager` (que tiene `crud` en `pos.config`); `views/menu.xml` expone el panel a viewer y manager.

**Resultado:** el encargado guarda → los related y el checklist se escriben y commitean en el RPC #1 → `execute()` falla en el RPC #2 → la UI dice "error" pero el cambio ya aplicó. **La persistencia parcial es inherente al webclient: no se puede eliminar, se elimina el acceso.**

### Por qué A y no B (registro)

- El encargado ya tiene la consola in-POS (`la_recaida_pos_admin`) con los mismos campos y control de permisos propio (`lr_is_pos_manager`).
- B (sobrescribir `execute()`) no arregla la persistencia parcial y el docstring del core dice explícitamente que `execute()` **SHOULD NOT** ser sobrescrito, con install/uninstall de módulos siempre al final de la transacción (riesgo registry↔BD).

## 3. Restricciones técnicas verificadas

| # | Hecho | Fuente | Consecuencia de diseño |
|---|---|---|---|
| R1 | Los related escribibles usan `_inverse_related`, que hace `target[field.name] = value`: un write ORM real sobre `pos.config` | `odoo/orm/fields.py:676,799-814` | `@api.constrains` **sí** dispara al guardar el panel. Se elige `write()/create()` por control de acceso y cobertura multi-ruta, no porque constrains "no funcione" |
| R2 | Cada related se escribe en una llamada `write()` separada sobre `pos.config` | mismo mecanismo | La validación ve estados intermedios campo a campo: I5 debe validarse en ambos sentidos (`iface_tipproduct` y `tip_product_id`) |
| R3 | `res.config.settings.create()` descarta related sin cambio (optimización) | `res_config.py:522-553` | No asumir que todos los campos llegan al write |
| R4 | `@api.private` bloquea RPC (guard en `odoo/orm/models.py:222`, escanea MRO); los call sites Python siguen funcionando | `odoo/orm/decorators.py:289-302` | Seguro marcar `lr_build_config_payload()` |
| R5 | `group_lr_config_manager` implica `point_of_sale.group_pos_manager` | `la_recaida_pos_config/security/la_recaida_pos_config_security.xml` | Cualquier encargado puede escribir `pos.config`; la guarda de I2/I5 debe estar en el ORM |
| R6 | La consola in-POS también escribe `iface_tax_included` (está en `CONFIG_FIELDS` y expone la selección `("subtotal","total")`) | `la_recaida_pos_admin/models/pos_config.py:29,967` | A sola no basta para I2: la guarda ORM es obligatoria; conviene quitar el toggle de la consola |
| R7 | `la_recaida_pos_standard._lr_apply_standard()` escribe `lr_theme`, `iface_tipproduct`, `tip_product_id` desde hooks de `create()`/`write()` | `la_recaida_pos_standard/models/pos_config.py:34-63` | La validación nueva debe tolerar `su` y probarse con `--test-tags /la_recaida_pos_standard` |
| R8 | `lr_is_pos_manager()` = `group_pos_manager` o `group_system`; es la autoridad única | `la_recaida_branding/models/res_users.py:11` | Toda guarda de rol la usa; nadie redefine la comprobación |
| R9 | `taxes_id` (no `tax_ids`) es el campo de impuestos de venta del producto | `account/models/product.py:78` | Validación I5 |
| R10 | El core ya tiene `rule_pos_config_multi_company` | `point_of_sale/security/ir.access.csv:27` | No duplicar validación de compañía |
| R11 | `sudo()` preserva `env.uid` (solo activa modo su) | comportamiento ORM 20 | `auditlog` atribuye al encargado real aunque el checklist escriba con `params.sudo()` |
| R12 | `pos.config` no sobrescribe `_load_pos_data_fields`; con la lista vacía del mixin, `_load_pos_data_read` lee todos los campos | `point_of_sale/models/pos_load_mixin.py`, `pos_config.py:333` | Mover campos de módulo (P3) no rompe la carga al frontend |
| R13 | `FloorPlanStore` lee `localStorage` en el **constructor**; el parche de `pos_shell.js` sobrescribe después en `init()` | `pos_restaurant/.../floor_plan_service.js:28-31`, `la_recaida_branding/static/src/js/pos_shell.js:25-37` | El comentario actual ("antes de que el store lea localStorage") es erróneo; corregir en P2.2 |
| R14 | `"grid"` no es valor nativo: `isKanban()` solo compara con `"kanban"`; `toggleFloorPlanStyle()` persiste `"kanban"`/`"default"` | `floor_plan_service.js:161-174` | Un toggle manual en tablet sobrescribe la config hasta el siguiente recargo; contemplarlo en QA |
| R15 | `FLOOR_PLAN_UPD` refresca pisos, no el estilo; suscripción en `pos_restaurant/static/src/app/services/pos_store.js:1073` | `pos_restaurant/models/pos_config.py:242` | Notificación en caliente (P2.3) necesita evento propio + handler que toque `storedFloorPlanStyle` |

## 4. Tareas de implementación

### T1 (P0) — Preparación en staging

1. Clonar `odoo_pos` → `odoo_pos_test` y restaurar backup reciente.
2. Guardar valores actuales de `lr_theme`, `lr_floor_view`, checklist y grupos de usuarios.
3. **Reproducir el bug en staging** con un usuario encargado sin `base.group_erp_manager`: guardar el panel, capturar el `AccessError` y demostrar que el valor quedó escrito. Documentar como evidencia antes de cambiar nada.

**Aceptación:** evidencia escrita del fallo original.

### T2 (P1.1) — `@api.private` en el payload de respaldo

- Marcar `lr_build_config_payload()` en `la_recaida_pos_config/models/res_config_settings.py:138-162` con `@api.private`.
- Call sites Python que siguen funcionando: `action_lr_export` (`:167`, ya llama `_lr_check_manager()`) y `la_recaida_pos_admin/models/pos_config.py:1095` (precedido de `_lr_admin_require_manager()`).
- **No** añadir comprobación de manager redundante dentro del método.

```python
@api.private
def lr_build_config_payload(self):
    ...
```

### T3 (P1.2) — Guardas ORM en `pos.config`

En `la_recaida_pos_config/models/pos_config.py`, sobrescribir `write()` y `create()` (`@api.model_create_multi`):

- **Rol:** para cambios de `lr_theme` y `lr_floor_view`, exigir `self.env.user.lr_is_pos_manager()`; **permitir siempre `self.env.su`** (instalaciones, data files, migraciones).
- **I2:** rechazar `iface_tax_included != 'total'` **solo en la config del bar (POS 2)**. No hay xmlid (el setup la crea dinámicamente): usar una constante explícita de id con comentario. Mensaje: `"El precio de carta incluye IVA; no se permite subtotal en este POS"`. En otras configs se permite.
- **I5:** rechazar `tip_product_id` con `taxes_id` no vacío cuando `iface_tipproduct` esté activo (estado resultante, no solo vals). Validar en ambos sentidos (R2).
- No duplicar la validación de compañía (R10).

Además: quitar u ocultar el toggle `iface_tax_included` de la consola in-POS (R6) para no ofrecer una opción que siempre fallará.

### T4 (P1.3) — Capa de UI (implementación de A)

En el mismo commit:
- `views/menu.xml`: quitar `la_recaida_pos_config.group_lr_config_viewer` de los groups del menuitem (queda `base.group_system`). La acción no tiene groups propios.
- `security/ir.access.csv`: eliminar las tres líneas sobre `res.config.settings` (viewer `cr`, manager `u`, pos_manager `cr`).
- `views/res_config_settings_views.xml`: retirar viewer/manager de los `groups=` (app, bloque de respaldo).
- Ocultar los controles de apariencia y salón al grupo viewer (la protección real es T3, no esto).
- `group_lr_config_viewer` se conserva: `pos_sidebar.js` lo consulta para el rail in-POS.
- **No tocar `execute()`.**

### T5 (P1.4) — Auditoría

Reglas `auditlog.rule` desde módulo propio (OCA auditlog vendorizado 20.0.2.0.2):
- `pos.config` (obligatoria: ahí viven IVA, propina, tema, vista), `pos.category`, `ir.config_parameter`.
- Verificar en staging que las reglas de `ir.config_parameter` funcionan antes de escribir más código.
- La atribución es correcta pese a `sudo()` (R11).
- **No** usar `lr.pos.operation.log()` para el checklist: `operation.py` tiene selección cerrada sin tipo de configuración. Si se necesita historial detallado del checklist, modelo propio `lr.config.audit` o nueva opción con test y justificación.

### T6 (P2) — Propagación y UX del salón

- **2.1 Texto del aviso** (`views/res_config_settings_views.xml:17-19`): sustituir por texto mixto validado campo por campo: "La mayoría de los cambios se aplican al recargar el POS; los estructurales (modo restaurante) requieren cerrar la sesión".
- **2.2 Comentario** (`pos_shell.js:25-27`): corregir a "el nativo lee `localStorage` en el constructor; el parche sobrescribe después de `super.init()`" (R13).
- **2.3 Notificación en caliente (solo si el negocio lo pide):** evento propio desde `write()` de `pos.config` al cambiar `lr_floor_view` (imitar `FLOOR_PLAN_UPD`, R15); suscripción siguiendo `pos_restaurant/.../pos_store.js:1073`; handler que actualiza `floorPlan.storedFloorPlanStyle` y re-renderiza **sin** `refreshFloorPlan()`.
- **2.4 QA en tablet:** cambiar vista en backend, recargar POS, comprobar que `grid`/`kanban` ganan sobre `localStorage`; probar también el toggle manual (R14).

### T7 (P3) — Arquitectura y propiedad de campos

1. Mover `lr_theme` y `lr_floor_view` de `la_recaida_pos_config/models/pos_config.py` a `la_recaida_branding/models/pos_config.py`.
2. **Renombrar** los related en `res_config_settings.py:54-55` (hoy `lr_theme`/`lr_floor_view`) a `pos_lr_theme`/`pos_lr_floor_view`, y actualizar en el mismo commit la vista (`:44` y `:115`) y tests que usen los nombres viejos.
3. `-u la_recaida_branding,la_recaida_pos_config` **solo en staging**.
4. Actualizar `test_lr_fields_reach_pos_frontend_loading` (la carga al frontend no depende del módulo propietario, R12).
5. Documentar en `pos_sidebar.js:38-46` que el rail consulta un grupo de config sin depender de él (contrato intencional).
6. **No invertir** `config → branding`: `config` usa `user.lr_is_pos_manager()` definido en branding (R8).

### T8 (P4, diferible) — Respaldo v2

Formato `la_recaida_pos_config.v2` con claves naturales (xmlid/nombre), orden de dependencias, modo "solo plan", lectura de v1, metadatos (fecha, versión, base, autor, hash) y exclusión documentada de secretos/tokens.

## 5. Seguridad y permisos (estado final con A)

| Actor | Panel ajustes backend | Consola in-POS | `pos.config` sensible |
|---|---|---|---|
| `base.group_system` | Acceso total | Acceso | Permitido |
| `group_lr_config_manager` (implica `group_pos_manager`) | **Sin acceso** (menú + ACL + vista) | Acceso (ruta oficial) | Solo vía consola; ORM valida I2/I5/rol |
| `group_lr_config_viewer` | Sin acceso | Rail visible, consola solo lectura según consola | Lectura |
| `su` / instalación | n/a | n/a | Bypass explícito de las guardas |

## 6. Plan de pruebas

- **T2:** RPC a `lr_build_config_payload` falla; `action_lr_export` y `lr_config_export` (consola) funcionan.
- **T3:** `create()`/`write()` rechazan IVA/propina inválidos desde las tres superficies (panel, importador, consola); aplicar un estándar vía `lr_standard_id` sigue funcionando, incluida la ruta `su` durante `-u la_recaida_pos_standard`.
- **T4:** encargado sin `base.group_system` no ve el menú del panel y no puede escribir en `res.config.settings` (AccessError por ACL); la consola in-POS sigue funcionando.
- **T3/I2:** `iface_tax_included='subtotal'` en POS 2 se rechaza (consola, importador, RPC directo); en otra config se permite; ruta `su` no bloqueada.
- **T5:** auditlog registra cambios de `pos.config`, `pos.category` e `ir.config_parameter` con el usuario correcto.
- **T6:** QA en tablet según 2.4.

Comandos de cierre de cada fase:

```bash
ruff check extra-addons/la_recaida_* scripts
ty check extra-addons/la_recaida_* scripts
oxlint extra-addons/la_recaida_*/static/src/js
semgrep scan --config=auto --error extra-addons/la_recaida_* scripts  # si semgrep existe
docker compose exec odoo odoo -d odoo_pos_test \
  --test-tags /la_recaida_pos_config,/la_recaida_pos_ops,/la_recaida_branding,/la_recaida_pos_admin,/la_recaida_pos_standard \
  --stop-after-init
```

Más `lsp diagnostics` sobre cada archivo tocado (AGENTS.md). Revisar invariantes I2, I5, I6, I7, I10 y I20 de `docs/pos-invariantes.md`.

## 7. Despliegue

- Todo se prueba primero en `odoo_pos_test`. Nada de `-u` en producción sin aprobación explícita.
- Orden: T1 → T2–T5 → T6.1–T6.2 + QA → T6.3 (opcional) → T7 → T8.
- Tras cambios JS/XML, forzar regeneración de assets si hace falta (procedimiento del README: borrar `ir_attachment` de `point_of_sale.assets_prod%` y reiniciar Odoo — reinicio solo con petición explícita).

## 8. Decisiones cerradas

| # | Decisión | Fecha |
|---|---|---|
| D1 | Opción A: panel de ajustes solo para `base.group_system`; encargado opera desde consola in-POS | 2026-12-10 |
| D2 | I2 se valida solo en la config del bar (POS 2), no globalmente; `su` siempre permitido | 2026-12-10 |
| D3 | Validación en `write()`/`create()` (rol + cobertura multi-ruta); constrains como alternativa válida para I2/I5 | 2026-12-10 |
| D4 | `@api.private` en el payload, sin comprobación de manager redundante | 2026-12-10 |
| D5 | `pos.config` incluido en la auditoría | 2026-12-10 |

## 9. Riesgos

- **Guardas demasiado estrictas** que rompan instalación/actualización o `la_recaida_pos_standard` → mitigado con bypass `su` y tests T3.
- **I2 global por descuido** → bloquearía otras configs; la constante de POS 2 debe quedar explícita y comentada.
- **Renombrado de related sin actualizar la vista** → rompe el formulario; T7 exige mismo commit.
- **Falsa sensación de seguridad por ocultar UI** → la protección real es ORM (T3), documentado en T4.
