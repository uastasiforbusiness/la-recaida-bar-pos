# Plan actualizado: `la_recaida_pos_config` y Salón

**Fecha:** 2026-12-10  
**Estado:** revisión 2 — citas re-verificadas contra `reference/odoo-20.0/` y el core del contenedor `uastasi-odoo20`; correcciones F1–F4 aplicadas  
**Alcance:** `la_recaida_pos_config`, `la_recaida_pos_ops`, `la_recaida_branding`, `la_recaida_pos_admin` (más el impacto sobre `la_recaida_pos_standard`, ver 1.2)  
**Regla de alcance:** no crear un modelo nuevo de configuración, no SQL directo, no tocar addons de terceros y no hacer `-u` en producción sin aprobación. Todo se prueba primero en `odoo_pos_test`.

---

## Hallazgo crítico que gobierna el plan

El botón Guardar del panel de ajustes no funciona para un manager que no sea administrador. En Odoo 20 `res.config.settings.execute()` exige `env.is_admin()` (`odoo/addons/base/models/res_config.py:347-365`), que equivale a `base.group_erp_manager` o superusuario (`odoo/orm/environments.py:184-187`, `res_users.py:1297-1301`). El webclient guarda el registro antes de ejecutar la acción: `SettingsFormController.save()` dispara el botón `execute`, y `beforeExecuteActionButton` hace `record.save()` (RPC #1, que commitea) antes del RPC de `execute()` (#2) (`web/static/src/views/form/form_controller.js:740-754`, `settings_form_controller.js`). Por tanto, un usuario sin `base.group_erp_manager` puede escribir los related y luego fallar en `execute()`: la UI falla pero el valor ya quedó escrito y commiteado.

**Cadena de alcanzabilidad verificada (no es teórica):** `la_recaida_pos_config/security/ir.access.csv` concede `u` sobre `res.config.settings` a `group_lr_config_manager`; ese grupo implica `point_of_sale.group_pos_manager` (`la_recaida_pos_config_security.xml`), que a su vez tiene `crud` sobre `pos.config` en el core; y `views/menu.xml` expone el panel a viewer y manager. El manager guarda, los related y el checklist se persisten en el RPC #1, y `execute()` falla en el RPC #2.

**Consecuencia:** el plan no empieza por la vista, sino por la decisión de rol del panel. Opciones:

- **A (más simple y recomendada si se acepta):** limitar el panel a `base.group_system`; el manager opera desde la consola in-POS. Requiere actualizar la documentación y tocar, como mínimo: `views/menu.xml` (los `groups` del menuitem; la acción `lr_pos_config_action` no tiene groups propios), las tres líneas de ACL sobre `res.config.settings` en `security/ir.access.csv` (viewer `cr`, manager `u`, pos_manager `cr`), los atributos `groups=` de `views/res_config_settings_views.xml`, y decidir el destino de `group_lr_config_viewer` porque `pos_sidebar.js` lo consulta para mostrar el rail de configuración in-POS. No toca `execute()`.
- **B (si el negocio exige manager en backend):** sobrescribir `execute()` en un módulo propio para permitir `group_lr_config_manager`, pero bloquear instalación/desinstalación de módulos (`module_*`) salvo admin. El docstring del core advierte explícitamente que `execute()` **SHOULD NOT** ser sobrescrito y que el install/uninstall de módulos debe ir siempre al final de la transacción (riesgo de desincronización registry↔BD); la vía viable es filtrar los `module_*` para no-admin y delegar en `super()`, no reimplementar la lógica. Es un cambio de comportamiento del core y requiere tests del flujo Guardar. Es más costoso y más riesgoso.

---

## P0 — Preparación

1. Clonar `odoo_pos` a `odoo_pos_test` y restaurar un backup reciente.
2. Guardar valores actuales de `lr_theme`, `lr_floor_view`, checklist y grupos de usuarios.
3. Decidir explícitamente entre A y B del hallazgo crítico.
4. Escribir un test manual del flujo Guardar: un usuario manager sin `base.group_erp_manager` intenta guardar el panel y se documenta el comportamiento real antes de corregirlo.

**Aceptación:** decisión escrita sobre A/B y reproducción del comportamiento de Guardar en staging.

---

## P1 — Seguridad y reglas críticas

### 1.1 Cerrar el método de respaldo

- Marcar `lr_build_config_payload()` como `@api.private` en `la_recaida_pos_config/models/res_config_settings.py:138-162`.
- Los call sites Python (`action_lr_export` y `la_recaida_pos_admin/models/pos_config.py:1095`) siguen funcionando.
- **No añadir** una comprobación de manager redundante en el método: el admin ya exige manager antes de llamarlo.

### 1.2 Proteger cambios sensibles en el ORM

En `la_recaida_pos_config/models/pos_config.py`:

- Validar en `write()` y en `create()` (`@api.model_create_multi`) los cambios de `iface_tax_included`, `iface_tipproduct`, `tip_product_id`, `lr_theme` y `lr_floor_view`.
- Exigir encargado para los campos de apariencia y salón, **permitiendo siempre `self.env.su`** para que instalaciones, data files y migraciones no rompan.
- Rechazar `iface_tax_included != 'total'` (I2). Decidir explícitamente el alcance: ¿todas las configs o solo la del bar (por xmlid/id)? Una validación global impide crear en el futuro otra config con subtotal (tests, segundo punto de venta).
- Rechazar `tip_product_id` con impuestos cuando `iface_tipproduct` esté activo (I5). Usar `taxes_id`, no `tax_ids`: el campo real está en `account/models/product.py:78`.
- No duplicar la validación de compañía de `pos.config`: el core ya tiene `rule_pos_config_multi_company` (`point_of_sale/security/ir.access.csv:27`).
- **Impacto no obvio:** `la_recaida_pos_standard._lr_apply_standard()` (`models/pos_config.py:34-63`) escribe `lr_theme`, `iface_tipproduct` y `tip_product_id` desde hooks de `create()`/`write()` de `pos.config`. La validación nueva la atraviesa: debe tolerar `su` y el flujo debe probarse con `--test-tags /la_recaida_pos_standard`.

**Mecanismo verificado (corrige la justificación de la revisión anterior):** los related escribibles del panel generan `_inverse_related` (`odoo/orm/fields.py:676,799-814`), que hace `target[field.name] = value`: un write ORM real sobre `pos.config`. Por tanto `@api.constrains` **sí** dispara al guardar el panel (la cita anterior a `res_config.py:522-553` apuntaba a otra cosa: la optimización de `create()` que descarta related sin cambio). Se elige `write()`/`create()` de todos modos porque: (a) el chequeo de rol (encargado) es control de acceso, no integridad de datos, y encaja mejor en `write()` con `AccessError` explícito; (b) cubre con un solo punto las otras rutas reales (consola in-POS de `la_recaida_pos_admin`, importador, `la_recaida_pos_standard`); (c) cada related se escribe en una llamada `write()` separada sobre `pos.config`, así que la validación ve estados intermedios campo a campo: I5 debe validarse en ambos sentidos (al cambiar `iface_tipproduct` y al cambiar `tip_product_id`). Alternativa igual de válida y más acorde a la guía de la casa (`orm.md`): I2/I5 como `@api.constrains` (decorando ambos campos) y el chequeo de rol en `write()`. `@api.onchange` es solo UI (`orm.md:39`) y no se usa.

### 1.3 Capa de UI

- En la vista, ocultar los controles de apariencia y salón al grupo viewer.
- Documentar que ocultar el setting no es la protección real; la protección real es la validación ORM del punto 1.2.
- Si se elige la opción B del hallazgo crítico, adaptar `execute()` y los `module_*` fields en el mismo commit.

### 1.4 Auditoría

- Auditar `pos.category`, `pos.config` e `ir.config_parameter` mediante reglas `auditlog.rule` desde módulo propio (OCA auditlog permite reglas sobre cualquier modelo). **`pos.config` no puede faltar:** ahí viven los campos sensibles (IVA, propina, tema, vista de salón); auditar solo categoría y parámetros dejaría fuera el historial principal.
- La atribución funciona aunque el checklist escriba con `sudo()`: en Odoo 20 `sudo()` preserva `env.uid` (solo activa el modo su), así que auditlog registra al encargado real, no a OdooBot.
- No usar `lr.pos.operation.log()` para el checklist: `operation.py` tiene una selección cerrada y no existe un `operation_type` para configuración. Si se necesita historial detallado del checklist, añadir un modelo propio `lr.config.audit` o una opción de selección con su test y justificación.
- Verificar en staging que las reglas de `ir.config_parameter` funcionan antes de escribir código.

### 1.5 Tests

- `@api.private`: llamada RPC al payload falla; `action_lr_export` sigue funcionando.
- `create()` y `write()` rechazan IVA/propina inválidos desde las tres superficies (panel, importador, consola).
- Guardar el panel con un usuario sin `base.group_erp_manager` produce el comportamiento documentado.
- Con la opción B: el guardado del manager completa sin error, y un no-admin que intente cambiar `module_*` recibe `AccessError` en `execute()`. **No** se puede testear que "los related no se escriben antes del fallo de `execute()`": el `web_save` es un RPC previo que ya commiteó; la persistencia parcial es inherente al flujo del webclient y debe documentarse, no eliminarse.
- Aplicar un estándar vía `lr_standard_id` sigue funcionando con la validación nueva, incluida la ruta `su` durante `-u la_recaida_pos_standard`.

---

## P2 — Propagación y UX del salón

### 2.1 Texto del aviso

El aviso actual (`views/res_config_settings_views.xml:17-19`) dice "Algunos cambios solo se aplican al cerrarla [sesión]". Antes de sustituirlo por "se aplican al recargar el POS", validar campo por campo: los toggles estructurales como `pos_module_pos_restaurant` (ya `readonly` con sesión abierta) requieren más que un recargo. Sugerencia de texto mixto: "La mayoría de los cambios se aplican al recargar el POS; los estructurales (modo restaurante) requieren cerrar la sesión". Es preciso y no promete publicación en caliente.

### 2.2 Comentario

Corregir `pos_shell.js:25-27`: el nativo lee `localStorage` en el constructor; el parche sobrescribe después de `super.init()`.

### 2.3 Notificación en caliente (opcional)

Solo si el negocio lo pide:

- Emitir un evento propio desde `write()` de `pos.config` cuando cambie `lr_floor_view`, imitando `FLOOR_PLAN_UPD` (`pos_restaurant/models/pos_config.py:242`).
- Escucharlo en JS (`pos_restaurant/static/src/app/services/pos_store.js:1073` es el patrón de suscripción; ojo, es el store parcheado de pos_restaurant, no el de point_of_sale).
- En el handler, actualizar `floorPlan.storedFloorPlanStyle` y disparar el re-render, sin llamar `refreshFloorPlan()`.

**No asumir** que `FLOOR_PLAN_UPD` resuelve la vista: su handler refresca pisos, no el estilo.

### 2.4 QA en tablet

Cambiar vista de mesas en backend, recargar POS y comprobar que `grid`/`kanban` ganan sobre `localStorage` (el constructor nativo de `FloorPlanStore` lee `localStorage` y el parche de `pos_shell.js` sobrescribe después en `init()`). Tener en cuenta que `"grid"` no es valor nativo: `isKanban()` solo compara con `"kanban"` (grid ≡ default) y `toggleFloorPlanStyle()` persiste `"kanban"`/`"default"`, así que un toggle manual en la tablet sobrescribe el valor de la config hasta el siguiente recargo.

---

## P3 — Arquitectura y propiedad de campos

1. Mover `lr_theme` y `lr_floor_view` de `la_recaida_pos_config/models/pos_config.py` a `la_recaida_branding/models/pos_config.py`.
2. **Renombrar** (no "mantener": hoy los related se llaman `lr_theme`/`lr_floor_view`, `res_config_settings.py:54-55`) al prefijo nativo `pos_`: `pos_lr_theme`, `pos_lr_floor_view`. Actualizar en el mismo commit las referencias de la vista (`views/res_config_settings_views.xml:44` y `:115`) y cualquier test que use los nombres viejos.
3. Actualizar `-u la_recaida_branding,la_recaida_pos_config` en staging.
4. Actualizar `test_lr_fields_reach_pos_frontend_loading`: los campos dejan de ser definidos por `la_recaida_pos_config` y pasan a ser de branding, pero deben seguir llegando al frontend. Dato verificado: `pos.config` no sobrescribe `_load_pos_data_fields`, y con la lista vacía del mixin `_load_pos_data_read` lee todos los campos, por lo que la carga al frontend no depende de qué módulo declare el campo.
5. Documentar en `pos_sidebar.js:38-46` que el rail consulta un grupo de config sin depender de él; es un contrato intencional.
6. **No invertir** `config → branding`: `config` usa `user.lr_is_pos_manager()` definido en `branding/models/res_users.py:11`, y varios módulos dependen de esa autoridad.

**Aceptación:** mismo comportamiento en el POS, tests actualizados, sin romper los `related` ni los tests existentes.

---

## P4 — Respaldo v2 (diferible)

- Formato `la_recaida_pos_config.v2` con claves naturales (xmlid/nombre), orden de dependencias y modo “solo plan”.
- Mantener lectura de v1.
- Incluir metadatos: fecha, versión, base de origen, autor y hash.
- No exportar secretos ni tokens; documentar qué campos se excluyen y por qué.

---

## Orden final recomendado

1. P0, incluida la decisión sobre `execute()`.
2. P1.1–P1.5, con la validación en `create()` y `write()`.
3. P2.1–P2.2, luego QA real.
4. P2.3 solo si se pide cambio en caliente.
5. P3, con actualización de tests.
6. P4.

---

## Verificación al cerrar cada fase

```bash
ruff check extra-addons/la_recaida_* scripts
ty check extra-addons/la_recaida_* scripts
oxlint extra-addons/la_recaida_*/static/src/js
semgrep scan --config=auto --error extra-addons/la_recaida_* scripts  # si semgrep existe
docker compose exec odoo odoo -d odoo_pos_test \
  --test-tags /la_recaida_pos_config,/la_recaida_pos_ops,/la_recaida_branding,/la_recaida_pos_admin,/la_recaida_pos_standard \
  --stop-after-init
```

Más `lsp diagnostics` sobre cada archivo tocado (lo exige AGENTS.md).

Revisar también los invariantes de `docs/pos-invariantes.md`: I2, I5, I6, I7, I10 y I20.

---

## Fuentes de esta revisión

Verificación interna (2026-12-10, fuente real — manda sobre cualquier blog):

- Core en el contenedor `uastasi-odoo20`: `res_config.py` (guard de `execute()` y docstring "SHOULD NOT be overridden"), `environments.py`/`res_users.py` (`is_admin`), `odoo/orm/fields.py` (`_inverse_related`), `odoo/orm/models.py:222` (guard RPC de `@api.private`), `web/static/src/views/form/form_controller.js` y `settings_form_controller.js`, ACL de `res.config.settings` (`base/security/ir.access.csv:117`), `point_of_sale/models/pos_load_mixin.py`.
- `reference/odoo-20.0/addons/`: `pos_restaurant` (`FLOOR_PLAN_UPD`, `floor_plan_service.js`, `pos_store.js:1073`), `account/models/product.py` (`taxes_id`), `point_of_sale/security/ir.access.csv:27`.
- Repo: `la_recaida_pos_config` (settings, ACL, `menu.xml`, vista, tests), `la_recaida_pos_admin`, `la_recaida_pos_standard` (`_lr_apply_standard`), `la_recaida_branding` (`res_users.py`, `pos_shell.js`, `pos_sidebar.js`), `la_recaida_pos_ops` (`operation.py`), `extra-addons/auditlog` (20.0.2.0.2), `docs/pos-invariantes.md`.

Referencias externas:

- [Política estable de Odoo](skill://odoo-stable-policy)
- [Guía de seguridad Odoo](skill://odoo-security)
- [ORM guidelines](skill://odoo-guidelines/guidelines/orm.md#computes-onchange-and-constraints)
- [Decorador oficial `api.private`](https://github.com/odoo/odoo/blob/20.0/odoo/orm/decorators.py)
- [Guard RPC oficial](https://github.com/odoo/odoo/blob/20.0/odoo/orm/models.py)
- [`res_config.py`](https://github.com/odoo/odoo/blob/20.0/odoo/addons/base/models/res_config.py)
- [`settings_form_controller.js`](https://github.com/odoo/odoo/blob/20.0/addons/web/static/src/webclient/settings_form_view/settings_form_controller.js)
- [OCA auditlog USAGE](https://github.com/OCA/server-tools/blob/19.0/auditlog/readme/USAGE.md)
- [PR de migración auditlog a 20.0](https://github.com/OCA/server-tools/pull/3771)
- [Foro sobre `res.config.settings` transient](https://www.odoo.com/forum/help-1/audit-log-for-general-setting-screen-274896)
- [Análisis experto de `@api.private`](https://www.karjout.com/blog/odoo-api-private-decorator)
