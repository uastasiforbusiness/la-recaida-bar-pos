# Gate 0 — Registro (2026-12-14)

Commit base: `c856e96`. Alcance: los 9 módulos `la_recaida_*` existentes
(`audit, branding, employees, inventory, kds, pos_admin, pos_config, pos_ops, pos_standard`).
`la_recaida_base/cash/catalog` no existen → se crean en Etapa 3 (ítems que los nombran:
diferidos, verde vacío). Fuente de autoridad de datos: `baseline-2026-12-14.md`.

| # | Ítem | Comando / evidencia | Resultado |
|---|---|---|---|
| 1 | Lint y tipos | `ruff check extra-addons/la_recaida_* scripts` · `ty check …` · `oxlint extra-addons/la_recaida_*/static/src/js` | ✓ exit 0 los tres ("All checks passed!") |
| 2 | lsp (archivos tocados) | `lsp diagnostics` sobre `models/*.py` + tests modificados | ✓ sin críticos; 3 ty *hints* (`audit/models/lr_audit_event.py:31 self`, `:141 vals`; `pos_config/models/lr_pos_menu.py:175 config`) |
| 3 | Cross-deps | `ir_model_fields` de `lr.pos.cash.drawer` / `pos.order` con `relation LIKE 'lr\_%'` | ✓ 0 filas |
| 4 | XMLIDs | `field_pos_config__lr_auto_86` → `la_recaida_pos_admin`, `noupdate=false` ✓; `model_lr_pos_cash_drawer` en employees (dueño `_name`) y audit (hereda `_inherit`), `noupdate=false` | ✓ dictamen en `dictamen-duplicaciones-etapa0.md` §3: xmlid por-módulo del core, no residuo; nada que limpiar |
| 5 | I1 (total ≠ Σ líneas) | query I1 sobre `odoo_pos` | 2 filas clasificadas: **15** = dato real legacy (líneas 40/43/45 añadidas post-pago sin recalcular; Σ pagos 310 = total ✓); **1606** = falso positivo (core guarda subtotales de línea `abs()` y aplica signo vía `refund_factor`; Σ pagos -70 = total ✓). Ver `I1-I17-issues.md` |
| 6 | I17 (orden pagada sin empleado) | query I17 | 2 filas: **14, 15** = dato real legacy (employee NULL, sesión 5, 2026-12-06, previos a atribución por PIN). Ver `I1-I17-issues.md` |
| 7 | Alcance `git diff --stat` | `git diff --stat` | **54 archivos tracked-modificados** (+863/−5233), solo el diff *unstaged-tracked*. El alcance total del árbol es mayor: ~326 paths unrecorded (docs reorganizados a `docs/historico/`, `codewiki/`, ADRs, módulos movidos) + 15 renames staged, que se commitean en el **bulk de Etapa 1-2** (commit aparte). Dentro del diff tracked, fuera de `la_recaida_*`: 18 (`docs/`, `qa/`, `AGENTS.md`, `PLAN_*`, `BLUEPRINT_*`) = alcance esperado; addons de terceros intactos (I18) → sin cambios inesperados |
| 8 | Rollback drill | `CONFIRM_DESTRUCTIVE=1 ./scripts/refactor_restore_drill.sh` (ya aprobado) | ✓ pg_restore OK; `restore_check modules=91 pos_configs=1 sessions=12 orders=39` (baseline §1); patch/revert/reapply ensayado en `la_recaida_branding` (plan §2) |
| 9 | Staging QA reset | `odoo_pos_staging` (read-only) + plan §2 | ✓ 0 draft (17 cancel / 70 done) → mesas libres; "tras reset y backfill: 9 passed, 1 failed por guard de cancelación" (plan §2) |
| 10 | oxlint `la_recaida_cash/catalog` | — | ○ **diferido a Etapa 3** (módulos no existen; verde vacío) |
| 11 | Batería de tests | `docker compose exec -T odoo /odoo-entrypoint.sh odoo -d odoo_pos_refactor -u <9 módulos> --test-tags /la_recaida_audit,…,/la_recaida_pos_standard --stop-after-init` | **7 failed, 6 errors of 389** (contrato rojo, esperado — plan §1) |

## Batería de tests — comparación

| corrida | failed | errors | total |
|---|---|---|---|
| Baseline original (restaurado, sin `-u`) | 10 | 26 | 391 |
| Post-Etapas 1–2 (plan §2) | 7 | 22 | 391 |
| **Esta corrida (refactor, `-u` 9 módulos)** | **7** | **6** | **389** |

Failed = 7 coincide con el baseline post-Etapas; errors bajan 22 → 6. Conjunto de fallos
difiere del baseline original: se resolvieron inventory `test_kds_integration`, pos_ops
(`approvals_r15`, `delete_line_r12`, `notice_log`, `service_report`) y pos_standard
`test_standard`; permanecen audit (`test_audit_event`, `test_pack_verify_detects_a_gap`),
employees (`test_b6_userless_actor_requires_logged_session`) y pos_admin
`test_customer_display`. **Apariciones a confirmar contra el baseline post-Etapas**
(no itemizado): branding `test_navigation_tour`/`test_ui_smoke_tour` (Runtime.evaluate),
pos_admin `test_operational_options_tour` (Runtime.evaluate), kds `TestKdsRoutingAndEvents`
setUpClass (`<module …>` — posible regresión de imports por ADR 0002/depends), employees
`test_blind_close`/`test_b2_cash_move_permission_uses_actor_capability`.

## Veredicto

Gate 0 **registrado**: lint/tipos verdes, metadatos correctos con dictamen, alcance
esperado, rollback y staging ensayados, I1/I17 clasificados y documentados. El contrato de
tests queda **rojo y documentado** (7 failed / 6 errors), consistente con plan §1 ("Etapa 0
no cerrada; el contrato sigue rojo"). La batería no exige verde en Etapa 0: establece el
baseline. Pendientes de revisión del dueño: las apariciones de fallos marcadas arriba y la
decisión sobre recálculo de la orden 15 / empleado retroactivo de 14–15.