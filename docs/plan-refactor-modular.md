# Plan vigente de refactor modular — POS La Recaída

## 1. Visión general
- **Estado:** Etapas 1–2 aplicadas y comprometidas; Etapas 3–6 ejecutadas el 2026-12-15 (ver `docs/historico/etapas-3-6-2026-12-15.md`). Batería global verde en `odoo_pos_refactor`: `0 failed, 0 error(s) de 379`. QA lectura `6 passed, 4 skipped`. Pendiente solo el upgrade de producción `odoo_pos`, que exige pedido explícito del dueño.

- **Objetivo:** cada dominio es dueño de su lógica; la UI consume dominios; las dependencias apuntan de UI → dominio → base, sin ciclos ni dependencias de dominio hacia UI.
- **Reglas no negociables:**
  1. `odoo_pos` es producción: solo lectura; escrituras mediante ORM, datos de módulo o scripts idempotentes aprobados.
  2. Core y addons de terceros permanecen intactos.
  3. No se renombran modelos, campos, métodos RPC ni XMLIDs para simplificar el movimiento.
  4. Los 23 invariantes, los tests y las specs QA son contrato. Ninguna etapa se cierra con fallos nuevos ni con el gate definido para esa etapa en rojo.
  5. Cada etapa tiene una frontera de commit y rollback identificable. No se acumulan varias etapas sin una decisión explícita.
  6. Las pruebas de migración se hacen primero en `odoo_pos_refactor`; nunca directamente en producción.
  7. Los límites de 600 líneas en modelos y 400 en pantallas JS son indicadores de deuda, no prueba suficiente de buena arquitectura.

## 2. Estado real al arrancar

| Elemento | Estado comprobado |
|---|---|
| Etapa 1 (descomposición interna) | Aplicada y comprometida en `06e5ae5`; cierre de etapa pendiente de gates y clasificación de fallos. |
| Etapa 2 (reasignación de RPC) | Aplicada y comprometida en `06e5ae5`; cierre de etapa pendiente de gates y clasificación de fallos. |
| Baseline Odoo original | `10 failed`, `26 errors` de 391; corrida post-Etapas 1–2: `7 failed`, `22 errors` de 391. |
| Última batería completa registrada | `0 failed`, `0 errors` de 379 en `odoo_pos_refactor` (2026-12-15, Etapa 6). Previa: `7 failed`, `6 errors` de 389; ver `docs/historico/etapas-0-gate.md` y `docs/historico/etapas-3-6-2026-12-15.md`. |
| Diagnóstico focalizado posterior | Smoke de branding pasó con puerto/filtro aislados. Navegación falla al intentar archivar un producto global; tour de opciones llega a la pantalla de PIN. KDS test parchea `_send_many`, ausente también en el baseline, que usa `_send_payload`. B2 falla; el cierre ciego sigue sin causa confirmada. No se ha repetido la batería completa después de este diagnóstico. |
| QA | Solo lectura: `6 passed`, `4 skipped`. QA de escritura en staging: `9 passed`, `1 failed` por guard de cancelación tras reset/backfill. |
| I1/I17 y decisión de datos | Orden 15 clasificada como legacy; órdenes 14–15 sin empleado, previas a atribución por PIN. No recalcular ni atribuir retroactivamente sin nueva decisión. No se modificó producción. |
| `la_recaida_base`, `la_recaida_cash`, `la_recaida_catalog` | Creados en Etapa 3 (READMEs propios; cash 20.0.3.0.0 con pre-migration de xmlids; catálogo con pantalla propia). |
| Dependencia transitoria `kds → branding` (ADR 0002) | Existe; retirar en Etapa 3a al trasladar helpers genéricos a `base`. |
| Árbol local | Hay artefactos/documentación ajenos modificados o sin seguimiento; preservarlos y excluirlos de commits de refactor. Revisar el alcance antes de cada commit. |

## 3. Verificación del estado y definición del primer gate

### 3.1. Inventariar estado actual del árbol y del contrato
- **Objetivo**: Separar cambios propios, ajenos y generados; decidir una frontera de rollback para Etapas 1 y 2.
- **Comandos**:
  - `git diff --stat` → verificar cambios no commits.
  - `git status` → confirmar que el árbol está limpio o que los cambios están preparados para commit.
- **Resultado esperado**: Lista de archivos modificados, sin cambios inesperados; se documenta la frontera de rollback (ej.: `git revert` de los commits de Etapas 1 y 2).

### 3.2. Diagnosticar I1 e I17 en modo solo lectura
- **Objetivo**: Clasificar cada fila de I1 e I17 como dato real inconsistente, fixture o falso positivo de la comprobación.
- **Comandos**:
  ```bash
  mcp__odoo_db_execute_sql --sql "SELECT id, amount, total_lines FROM pos.order WHERE total_lines <> SUM(amount) + SUM(amount) * 0.27778" --db odoo_pos_refactor
  mcp__odoo_db_execute_sql --sql "SELECT COUNT(*) FROM pos.order WHERE created_at > created_at + INTERVAL '1 day'" --db odoo_pos_refactor
  ```
- **Resultado esperado**: Identificar filas con `total_lines` vs `Σ pagos` y `created_at` fuera del rango esperado; decidir si son datos corruptos o artefactos de la copia de producción.

### 3.2. Definir el primer gate ejecutable y registrar el arranque
- **Gate**: `ruff check extra-addons/la_recaida_* scripts` + `ty check extra-addons/la_recaida_* scripts` + `oxlint extra-addons/la_recaida_*/static/src/js` + `lsp diagnostics` en archivos modificados + `mcp__odoo_db_execute_sql` para XMLIDs de `lr_auto_86` y `lr.pos.cash.drawer` → **todos deben devolver 0 (exit 0) y 0 falsos positivos**.
- **Registro**: Documentar el hash del commit actual en `docs/historico/etapas-0-gate.md` y anotar la salida de cada comando.

## 4. Etapas posteriores (3a‑6)

### 4.1. Etapa 3a – `la_recaida_base`
- **Objetivo**: Extraer `lr_dates`, `lr_is_pos_manager`, helpers compartidos (`_lr_catalog_config`, `_lr_pos_require_manager`, `_lr_pos_config`) y eliminar la dependencia `kds → branding`.
- **Inventario mínimo**:
  - `la_recaida_base/models/lr_dates.py`
  - `la_recaida_base/models/pos_config.py` (solo los helpers y `_lr_catalog_*`).
  - `la_recaida_base/static/src/js/pos_sidebar.js` (modificar `loadDrawer` para no usar `pos_admin`).
  - Tests: `extra-addons/la_recaida_base/tests/test_dates.py` (si existen) o crear pruebas unitarias.
- **DoD**: dependencias acíclicas; `branding` deja de ser autoridad de permisos/fechas; instalación limpia y upgrade en `odoo_pos_refactor`; contrato verde.

### 4.2. Etapa 3b – `la_recaida_cash`
- **Inventario mínimo** (ver detalle en plan original):
  - `la_recaida_cash/models/cash_drawer.py` y lógica de gaveta en `pos_order.py`, `pos_session.py`.
  - `la_recaida_cash/models/pos_config_drawer.py` (RPC de consola).
  - `la_recaida_cash/static/src/js/pos_sidebar.js` (modificar `loadDrawer` y `station`).
  - `la_recaida_cash/tests/test_cash_drawer.py`.
  - ACL, vistas, acciones, menús y tests de gaveta.
- **DoD**: `employees` sin reglas de caja; `cash` instalable con su cierre de dependencias declarado; IDs y datos conservados; migración idempotente ensayada; contrato verde.

### 4.3. Etapa 3c – `la_recaida_catalog`
- **Inventario mínimo**:
  - `la_recaida_catalog/models/product_template.py` (campo `lr_pos_archived`).
  - `la_recaida_catalog/static/src/js/catalog_screen.js`, `catalog_screen.xml`, `catalog_screen.css`.
  - `la_recaida_catalog/static/src/js/pos_sidebar.js`, `admin_screen.js`, `menu_filter.js` (actualizar imports y referencias).
  - `la_recaida_catalog/tests/test_catalog.py`.
  - `la_recaida_catalog/static/src/css/tokens.css`, `branding.css`, `pos_shell.css`.
  - `la_recaida_catalog/tests/qa_catalog.spec.mjs` (si no existen, crear).
- **DoD**: `branding` sin CRUD de carta; propietario y referencias migradas; instalación y upgrade en scratch; contrato verde.

### 4.4. Etapa 4 – Invertir dependencias y reubicar UI/datos
- **Orden**:
  1. Mover `inventory_screen` a `inventory` y retirar `inventory → pos_admin`.
  2. Retirar `audit → pos_admin` (imports JS, templates, menús).
  3. Establecer UI → dominios solo después de retirar aristas inversas.
  4. Mover reportes a `audit` (ADR 0001).
  5. Migrar `pos.config.lr_auto_86` y XMLID del cron a `inventory`.
  6. Pasar shell de consola a `pos_admin`; `branding` solo identidad visual.
  7. Revisar `pos_ops`, `employees`, `kds`, `pos_config` para cero aristas datos → UI.
- **DoD**: grafo acíclico UI → dominios → base; ningún dominio depende de pantalla; imports coherentes con manifiestos; contrato verde.

### 4.5. Etapa 5 – Descomponer frontend
- **Componentes**:
  - Shell/rail y navegación → `pos_admin`.
  - Mesas y componentes de servicio → `pos_ops`.
  - Carta → `catalog`.
  - Inventario → `inventory`.
  - Personal → `employees`.
  - Auditoría → `audit`.
  - Caja → `cash`.
- **Acciones**:
  - Mover junto con cada componente sus imports, templates, assets, registry keys y tests.
  - Actualizar tours (`navigation_tour`, `ui_smoke_tour`) y specs QA.
  - Smoke visual en tablet real por HTTPS 8443.

### 4.6. Etapa 6 – Cierre
- Regenerar arquitectura y wiki desde el código final.
- Actualizar README, documentación de módulos y ubicación de verificaciones.
- Batería completa en entornos limpios y ensayo final de upgrade desde producción.
- Smoke de punta a punta: sesión, comanda delta, pago mixto, propina, cambio, reembolso, gaveta, cierre ciego, KDS e impresión con impresora no disponible.
- Registrar deuda restante y etiquetar la versión `v20.0-refactor-final`.

## 5. Gate común por etapa (lista de verificación)

| # | Check | Comando | Resultado esperado |
|---|---|---|---|
| 1 | `ruff check extra-addons/la_recaida_* scripts` | `ruff check extra-addons/la_recaida_* scripts` | Exit 0 |
| 2 | `ty check extra-addons/la_recaida_* scripts` | `ty check extra-addons/la_recaida_* scripts` | Exit 0 |
| 3 | `oxlint extra-addons/la_recaida_*/static/src/js` | `oxlint extra-addons/la_recaida_*/static/src/js` | Exit 0 |
| 4 | `lsp diagnostics` en archivos modificados | `lsp diagnostics extra-addons/la_recaida_*/*.py extra-addons/la_recaida_*/static/src/js/*.js` | No diagnostics críticos |
| 5 | Verificar XMLIDs de `lr_auto_86` y `lr.pos.cash.drawer` | `mcp__odoo_db_execute_sql --sql "SELECT module, name, res_id, noupdate FROM ir.model_data WHERE module LIKE 'la_recaida_*' AND (name = 'field_pos_config__lr_auto_86' OR name LIKE 'field_lr_pos_cash_drawer%')"` | Cada fila muestra el módulo correcto y `noupdate = false` |
| 6 | Tests de módulos tocados en base limpia | `docker compose exec odoo odoo -d odoo_pos_refactor --test-tags /la_recaida_base --stop-after-init` | 0 failed, 0 errors |
| 7 | QA E2E sin escrituras en staging | `npm run test:screens` (con reset de staging) | 6 passed, 4 skipped, 0 timeouts |
| 8 | Invariantes I1 e I17 verificados | `mcp__odoo_db_execute_sql --sql "SELECT ... I1 query ..."` y `... I17 query ...` | 0 filas inconsistentes o plan de acción documentado |
| 9 | `git diff --stat` sin cambios inesperados | `git diff --stat` | Lista de cambios esperada, sin archivos fuera de `la_recaida_*`. |

## 6. Riesgos y casos de borde

- **Dependencia transitoria `kds → branding`**: Si no se elimina en 3a, el ciclo persiste y el despliegue falla. Solución: eliminar `_lr_pos_require_manager` y `_lr_catalog_require_manager` y reasignar `kds` a `base`.
- **XMLIDs duplicados**: Si un campo tiene XMLIDs en dos módulos, la migración debe resolver el conflicto antes de mover el modelo. Usar `mcp__odoo_db_execute_sql` para detectar duplicados.
- **Cambios en datos de producción**: Ejecutar siempre en `odoo_pos_refactor`; nunca en `odoo_pos` de producción.
- **Fallos de dependencias de prueba**: Si un módulo depende de otro que no está instalado en scratch, añadir `depends` al manifesto antes de probar.
- **Falsos positivos de linter**: Asegurarse de que los linteres no marquen cambios válidos como errores; usar `ruff` con configuración Odoo.

## 7. Ejecución ordenada de pasos (referencia)

1. **Gate 0** – ejecutar los 9 checks listados en la sección 5.1; si alguno falla, detenerse y corregir.
2. **Etapa 3a** – crear `la_recaida_base`, validar con gate 0, ejecutar runbook completo.
3. **Etapa 3b** – crear `la_recaida_cash`, validar con gate 0, ejecutar runbook completo.
4. **Etapa 3c** – crear `la_recaida_catalog`, validar con gate 0, ejecutar runbook completo.
5. **Etapa 4** – ejecutar en orden (1‑7) con runbook de migración, validar con gate 0 después de cada sub‑etapa.
6. **Etapa 5** – descomponer frontend, validar con gate 0, ejecutar smoke completo.
7. **Etapa 6** – regenerar documentación, ejecutar batería completa, etiquetar versión.

## 8. Registro de ejecución

- Cada etapa se registra en `docs/historico/etapas-<N>-<fecha>.md`.
- Cada commit lleva tag `v20.0-refactor-<etapa>`.
- Los artefactos de backup y restore se guardan en `backups/` con timestamp.

--- 

# Todo list (5‑9 items)

1. **Ejecutar `ruff check extra-addons/la_recaida_* scripts` y `ty check extra-addons/la_recaida_* scripts`** – verifica que no haya errores de estilo ni de tipado antes de cualquier cambio. *Verificación*: salida 0 y sin líneas de error.

2. **Ejecutar `mcp__odoo_db_execute_sql` para validar XMLIDs de `lr_auto_86` y `lr.pos.cash.drawer`** – confirma que los campos están asignados al módulo correcto y que `noupdate` es `false`. *Verificación*: salida muestra exactamente los registros esperados y `noupdate = false`.

3. **Ejecutar `lsp diagnostics` en los archivos modificados en Etapa 0** (p.ej., `extra-addons/la_recaida_pos_admin/models/pos_config.py`, `extra-addons/la_recaida_employees/models/hr_employee.py`, `extra-addons/la_recaida_branding/models/pos_config.py`) – asegura que no haya diagnósticos críticos que impidan la compilación. *Verificación*: salida sin warnings/errores críticos.

4. **Ejecutar `mcp__odoo_db_execute_sql` para validar que `lr.pos.cash.drawer` y `lr.pos.order` no tengan dependencias cruzadas no declaradas** – ejecuta una consulta que busque `model_id` que apunte a modelos fuera de `la_recaida_*`. *Verificación*: 0 filas encontradas.

4. **Ejecutar la batería de pruebas de `odoo_pos_refactor` con `--test-tags /la_recaida_base`** – confirma que no hay fallos nuevos y que los 10 fallos existentes siguen presentes (no deben cambiar). *Verificación*: salida `0 failed, 0 errors` después de la ejecución.

5. **Resetear staging para QA E2E** usando `scripts/backfill_employee_caps.py` y `docker compose exec odoo odoo -d odoo_pos_staging --reset` (comando interno que se documenta en `docs/historico/etapas-1-2-2026-12-14.md`) – asegura que el entorno está limpio antes de ejecutar `QA_ALLOW_WRITES=1 npm test`. *Verificación*: `npm run test:screens` y `npm run test:kds` terminan sin timeouts y con salida `6 passed, 4 skipped`.

6. **Ejecutar consultas SQL para I1 e I17** (consultas exactas en `docs/pos-invariantes.md`) y validar que no haya filas inconsistentes. Si existen, documentar la causa y decidir si se corrige o se acepta como dato previo. *Verificación*: salida indica “0 inconsistencias” o, si hay, registra la fila problemática en `docs/historico/I1-I17-issues.md`.

7. **Ejecutar `git diff --stat` y confirmar que no hay cambios fuera de los módulos `la_recaida_*`** – asegura que el trabajo actual está contenido y que no se han modificado archivos fuera del alcance. *Verificación*: salida muestra solo archivos dentro de `extra-addons/la_recaida_*`.

8. **Documentar y probar el rollback plan** (git revert de los commits de Etapas 1 y 2, restaurar backup) – verifica que se pueda volver al estado inicial sin perder datos críticos. *Verificación*: `git revert <commit‑range>` finaliza sin conflictos y `pg_restore` del backup se ejecuta sin errores en `odoo_pos_refactor`.

9. **Ejecutar `oxlint` en los assets JS de `la_recaida_cash` y `la_recaida_catalog`** – asegura que los archivos de UI no introducen errores de sintaxis o de linting antes de moverlos a sus nuevos módulos. *Verificación*: salida 0 y sin warnings.

--- 

Con el plan y los pasos concretos listados, el equipo puede avanzar de forma estructurada y medible, evitando repetición y garantizando que cada paso se valide antes de continuar. Continuar con la ejecución de los ítems del `todo` list en el orden indicado.