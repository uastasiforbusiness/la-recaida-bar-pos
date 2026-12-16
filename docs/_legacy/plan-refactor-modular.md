# Plan vigente de refactor modular — POS La Recaída

## 1. Visión general
- **Estado:** Etapas 1–2 aplicadas y comprometidas; Etapas 3–6 ejecutadas el 2026-12-15 (ver `docs/historico/etapas-3-6-2026-12-15.md`). Batería global verde en `odoo_pos_refactor`: `0 failed, 0 error(s) de 379`. QA lectura `6 passed, 4 skipped`. Pendiente solo el upgrade de producción `odoo_pos`, que exige pedido explícito del dueño.

- **Objetivo:** cada dominio es dueño de su lógica; la UI consume dominios; las dependencias apuntan de UI → dominio → base, sin ciclos ni dependencias de dominio hacia UI.
- **Reglas no negociables:**
  1. `odoo_pos` es producción: solo lectura; escrituras mediante ORM, datos de módulo o scripts idempotentes aprobados.
  2. Core y addons de terceros permanecen intactos.
  3. No renombrar modelos, campos, métodos RPC ni XMLIDs para simplificar movimientos.
  4. Los 23 invariantes, los tests y las specs QA son contrato. Ninguna etapa se cierra con regresiones nuevas sin resolver.
  5. Cada etapa tiene frontera de commit y rollback identificable; no se acumulan etapas sin decisión explícita.
  6. Las pruebas de migración se hacen primero en `odoo_pos_refactor`; nunca directamente en producción.
  7. Los límites de 600 líneas en modelos y 400 en pantallas JS son indicadores de deuda, no prueba suficiente de buena arquitectura.

## 2. Estado comprobado

| Elemento | Estado |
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

## 3. Preparación y gates

### 3.1. Inventariar el árbol y fijar el límite de trabajo
- **Objetivo:** distinguir archivos de esta etapa de cambios ajenos o generados, preservarlos y fijar commit/rollback por etapa.
- **Comandos:** `git status` y `git diff --stat`; no limpiar ni revertir cambios ajenos.
- **Resultado esperado:** lista de archivos de la etapa, artefactos ajenos excluidos y frontera de commit/rollback documentada. Etapas 1–2 ya están comprometidas; no se revierten como parte de la siguiente etapa.

### 3.2. Registrar baseline y clasificar invariantes
- **Objetivo:** usar Gate 0 como comparación; no volver a presentar datos clasificados como hallazgos nuevos.
- **Referencia:** `docs/historico/etapas-0-gate.md`, `docs/historico/I1-I17-issues.md` y las consultas de solo lectura de `docs/pos-invariantes.md`.
- **Resultado esperado:** reconciliar filas contra la clasificación existente y anotar discrepancias nuevas. No corregir datos en `odoo_pos` sin aprobación explícita.

### 3.3. Gate de entrada para cada etapa
- Ejecutar lint, tipos y diagnósticos sobre archivos modificados.
- Entender dependencias y tests de los addons a tocar; comparar resultados globales con el baseline y clasificar regresiones antes de continuar.
- Registrar HEAD, base de prueba, addons actualizados, conteo de tests y fallos nuevos/preexistentes en `docs/historico/etapas-<N>-<fecha>.md`.
- Los tests de addons tocados deben pasar; los fallos de otros addons deben permanecer sin regresiones y con disposición documentada. El gate final requiere batería global verde.

## 4. Etapas posteriores (3a–6)

### 4.1. Etapa 3a — `la_recaida_base`
- **Objetivo:** extraer fechas, permisos y utilidades realmente compartidas; retirar la dependencia transitoria `kds → branding`.
- **Inventario mínimo:**
  - `la_recaida_base/models/lr_dates.py`.
  - Helpers genéricos como `lr_is_pos_manager`, `_lr_pos_require_manager` y `_lr_pos_config`, tras verificar sus callers.
  - Tokens CSS compartidos que no sean identidad visual exclusiva de `branding`.
  - Tests unitarios de fechas y permisos compartidos.
- **No mover aquí:** `_lr_catalog_*` (pertenece a `catalog`) ni `pos_sidebar.js`/`pos_shell.js` (el shell pertenece a `pos_admin`).
- **DoD:** dependencias acíclicas; `branding` deja de ser autoridad de permisos/fechas; instalación limpia y upgrade en `odoo_pos_refactor`; sin fallos nuevos en tests afectados.

### 4.2. Etapa 3b — `la_recaida_cash`
- **Inventario mínimo:**
  - `la_recaida_cash/models/cash_drawer.py` y lógica de gaveta, cierre ciego y depósitos hoy repartida entre `employees` y `pos_admin`.
  - `la_recaida_cash/models/pos_config_drawer.py` con RPC de caja.
  - ACL, vistas, acciones, menús y tests de caja.
  - Mantener en `employees` RRHH, turnos, roles, capacidades y PIN; coordinar consumidores UI con el shell que se trasladará a `pos_admin` en Etapa 5.
- **No mover aquí:** `pos_sidebar.js` ni el shell global; su único destino de navegación/shell es `pos_admin`.
- **DoD:** `employees` sin lógica de gaveta/caja; `cash` instalable con dependencias declaradas; modelos/campos/RPC/XMLIDs conservados; migración idempotente ensayada en scratch; tests afectados sin regresiones nuevas.

### 4.3. Etapa 3c — `la_recaida_catalog`
- **Inventario mínimo:**
  - Modelos, campos y RPC propios de carta/producto; pantalla y assets exclusivos del catálogo (`catalog_screen.js`, XML/SCSS y tests).
  - `menu_filter.js` solo si el inventario de importadores confirma que es exclusivo del catálogo.
  - Tests de catálogo y QA específica.
- **No mover aquí:** `pos_sidebar.js`, `pos_shell.js` ni `admin_screen.js` (shell/consola → `pos_admin`); tokens compartidos → `base`; tema, logo y fuentes → `branding`.
- **DoD:** `branding` sin CRUD de carta; referencias/assets migrados; instalación y upgrade en scratch; tests afectados sin regresiones nuevas.

### 4.4. Etapa 4 — Invertir dependencias y reubicar UI/datos
- **Orden:**
  1. Mover `inventory_screen` a `inventory` y retirar `inventory → pos_admin`.
  2. Retirar `audit → pos_admin` (imports JS, templates y menús).
  3. Establecer UI → dominios solo después de retirar aristas inversas.
  4. Mover reportes a `audit` (ADR 0001), evitando ciclos.
  5. Migrar `pos.config.lr_auto_86` y el XMLID del cron a `inventory`.
  6. Revisar `pos_ops`, `employees`, `kds` y `pos_config` para retirar aristas de dominio → UI.
- **DoD:** dependencias acíclicas UI → dominios → base; ningún dominio depende de una pantalla; imports y manifiestos reflejan propiedad funcional; sin regresiones nuevas.

### 4.5. Etapa 5 — Reubicar y descomponer frontend
- **Componentes:**
  - Shell/rail y navegación, incluidos `pos_sidebar.js` y `pos_shell.js` → `pos_admin`.
  - Mesas y componentes de servicio → `pos_ops`.
  - Carta → `catalog`.
  - Inventario → `inventory`.
  - Personal → `employees`.
  - Auditoría → `audit`.
  - Caja → `cash`.
- **Acciones:** mover cada componente con imports, templates, assets, registry keys y tests; actualizar manifiestos, tours (`navigation_tour`, `ui_smoke_tour`) y specs QA. Hacer smoke visual en tablet real por HTTPS 8443.

### 4.6. Etapa 6 — Cierre
- Regenerar arquitectura y wiki desde el código final.
- Actualizar README, documentación de módulos y ubicación de verificaciones.
- Ejecutar batería completa en entorno limpio y ensayar upgrade desde una copia de producción en `odoo_pos_refactor`; nunca ejecutar el upgrade de ensayo en producción.
- Smoke de punta a punta: sesión, comanda delta, pago mixto, propina, cambio, reembolso, gaveta, cierre ciego, KDS e impresión con impresora no disponible.
- Registrar deuda restante y etiquetar la versión `v20.0-refactor-final`.

## 5. Gate común por etapa

| # | Check | Comando/evidencia | Resultado esperado |
|---|---|---|---|
| 1 | Ruff | `ruff check extra-addons/la_recaida_* scripts` | Exit 0 |
| 2 | Tipos | `ty check extra-addons/la_recaida_* scripts` | Exit 0 |
| 3 | JavaScript | `oxlint extra-addons/la_recaida_*/static/src/js` | Exit 0 |
| 4 | LSP | Diagnósticos en archivos modificados | Sin diagnósticos críticos nuevos |
| 5 | XMLIDs | Consulta de solo lectura por MCP a `ir_model_data` para los XMLIDs migrados | XMLIDs conservados; sin duplicados ni cambios fuera del alcance |
| 6 | Tests Odoo | Instalar/actualizar addons tocados en `odoo_pos_refactor` y ejecutar sus tests | Sin regresiones respecto al baseline; tests del dominio migrado pasan. Gate final: batería global verde |
| 7 | QA E2E | Specs pertinentes en entorno QA con datos preparados; cualquier reset requiere autorización del dueño del entorno | Sin regresiones funcionales/visuales ni timeouts no explicados |
| 8 | Invariantes I1/I17 | Consultas de solo lectura de `docs/pos-invariantes.md`, reconciliadas con `I1-I17-issues.md` | Ninguna fila nueva sin clasificar; decisiones sobre datos existentes respetadas; sin escrituras no autorizadas en producción |
| 9 | Alcance | Revisar diff/status antes de cada commit | Solo archivos de la etapa; preservar y excluir cambios locales ajenos y artefactos generados |

## 6. Riesgos y casos de borde

- **Dependencia transitoria `kds → branding`:** retirarla en 3a trasladando helpers genéricos a `base`; los helpers propios del catálogo deben quedar en `catalog`.
- **XMLIDs duplicados:** resolverlos antes de mover la propiedad de campos/modelos; verificar con consulta MCP de solo lectura.
- **Cambios en datos de producción:** probar siempre en `odoo_pos_refactor`; ninguna escritura o migración en `odoo_pos` sin aprobación explícita.
- **Dependencias de test:** declarar `depends` si un addon requiere otro que no esté instalado en scratch.
- **Rollback:** ensayar por etapa con el conjunto real de archivos, manifiestos y XMLIDs movidos; el ensayo previo de un solo archivo no cubre el rollback completo de Etapas 1–2.

## 7. Ejecución ordenada

1. **Preparación:** reconciliar baseline y diagnóstico focalizado; preservar cambios locales ajenos; no iniciar migraciones de producción.
2. **Etapa 3a:** crear `la_recaida_base`; validar tests y dependencias afectados.
3. **Etapa 3b:** crear `la_recaida_cash`; ensayar migración y permisos en scratch.
4. **Etapa 3c:** crear `la_recaida_catalog`; validar modelos, assets y tests en scratch.
5. **Etapa 4:** mover inventario y auditoría, retirar aristas hacia UI y migrar XMLIDs con verificación.
6. **Etapa 5:** mover el shell a `pos_admin` y cada pantalla a su dominio; ejecutar tours y QA.
7. **Etapa 6:** batería completa verde, upgrade ensayado en copia scratch, regenerar arquitectura y registrar deuda residual.

## 8. Registro de ejecución

- Registrar cada etapa en `docs/historico/etapas-<N>-<fecha>.md`.
- Cada commit debe tener frontera clara y tag `v20.0-refactor-<etapa>`.
- Guardar artefactos de backup/restore en `backups/` con timestamp.

## 9. Próximo paso

- Reconciliar el resultado de Gate 0 con los diagnósticos focalizados antes de iniciar la Etapa 3a.
- Revisar el estado del árbol y excluir cambios locales ajenos en cada frontera de commit.
- No ejecutar resets ni migraciones sobre producción; las pruebas de upgrade van primero en `odoo_pos_refactor`.
