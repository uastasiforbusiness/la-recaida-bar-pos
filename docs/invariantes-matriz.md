# Matriz invariante ↔ verificación

- **Fuente de los invariantes:** `docs/pos-invariantes.md` (I1–I23).
- **Cómo leerla:** cada fila enlaza el invariante con la verificación que lo cubre hoy.
  `test` = suite Odoo (`--test-tags`), `tour` = tour JS en assets de pruebas,
  `QA` = spec Playwright en `qa/specs/`, `SQL` = consulta de solo lectura documentada
  en `docs/pos-invariantes.md` (sección del invariante), `cmd` = comando de checklist.
- Ejecución de tests: base scratch `odoo_pos_refactor` (ver `CONTRIBUTING.md`);
  `odoo_pos` es producción, solo SQL de lectura.

| # | Invariante | Test automatizado | Tour / QA | SQL / manual |
|---|---|---|---|---|
| I1 | Total de orden = suma de líneas | — | — | SQL §I1 (esperado 0 filas) — backlog de test |
| I2 | IVA incluido en la config del bar | `extra-addons/la_recaida_pos_admin/tests/test_admin_services.py::TestAdminServices::test_tax_16_included` | QA centro de configuración | SQL §I2 |
| I3 | Conservación de pagos y cambio | `extra-addons/la_recaida_pos_standard/tests/test_payment_change.py` | — | SQL §I3 (0 filas) |
| I4 | División de cuenta conserva centavos | `extra-addons/la_recaida_pos_ops/tests/test_split_check.py`, `test_split_integration.py` (inventory) | QA mesa con split | SQL §I4 |
| I5 | Propina no gravada | `extra-addons/la_recaida_pos_standard/tests/test_tip_after_payment.py`, `test_tip_refund.py`; `extra-addons/la_recaida_audit/tests/test_tip_pin_hooks.py` | QA propina en cobro | SQL §I5 (impuesto NULL) |
| I6 | Trazabilidad de órdenes y sesiones | — (auditlog `data/auditlog_rules.xml` por módulo) | QA | SQL §I6 |
| I7 | Mesa ocupada ⇔ órdenes abiertas | `extra-addons/la_recaida_pos_ops/tests/test_table_state.py`, `test_abandoned.py` | `qa/specs/screens.spec.mjs` (salón) | SQL §I7 |
| I8 | Sin líneas huérfanas | — | — | SQL §I8 (0 filas) — backlog de test |
| I9 | Navegación sin pérdida de líneas | — | tour `extra-addons/la_recaida_branding/static/tests/tours/navigation_tour.js`; `qa/specs/screens.spec.mjs` | — |
| I10 | Una sesión abierta por configuración | — | — | SQL §I10 (0 filas) — backlog de test |
| I11 | Arqueo honesto | `extra-addons/la_recaida_audit/tests/test_session_difference.py` | QA arqueo | SQL §I11 |
| I12 | Sesión cerrada inmutable | `extra-addons/la_recaida_employees/tests/test_pos_guards.py` | — | SQL §I12 + auditlog |
| I13 | Pago y entrega son eventos independientes | `extra-addons/la_recaida_kds/tests/test_kds.py::test_payment_does_not_mark_served`, `::test_payment_does_not_send_unsent_line` | QA cobrar antes de entregar | — |
| I14 | Envío a estación idempotente | `extra-addons/la_recaida_kds/tests/test_routing_events.py` | QA doble clic | — |
| I15 | Impresora caída no bloquea el cobro | — (warning verificado en `la_recaida_kds/models/kds_printer.py`) | QA desconectar impresora | checklist §I15 |
| I16 | Ticket legible en 80 mm | — | QA imprimir nombre largo + ñandú | constantes §I16 |
| I17 | Atribución por empleado | `extra-addons/la_recaida_inventory/tests/test_86_provenance.py` (patrón), hooks de sesión | — | SQL §I17 |
| I18 | Addons de terceros intactos | — | — | `cmd` git §I18 (sin salida = OK) |
| I19 | Secretos fuera del repositorio | CI: job lint (grep de `.env`/`odoo.conf` no trackeados) | — | `cmd` §I19 |
| I20 | Escrituras solo por ORM o scripts autorizados | revisión de PR + MCP `odoo-db` en solo lectura | — | checklist §I20 |
| I21 | Cobrar, gaveta y cierre son acciones separadas | `extra-addons/la_recaida_cash/tests/test_cash_drawer.py::TestCashDrawer`; `extra-addons/la_recaida_pos_admin/tests/test_admin_services.py::TestAdminServices::test_close_checklist_and_drawer_from_console` | QA cierre desde consola | SQL §I21 |
| I22 | 86 por ingrediente: oferta, nunca automática | `extra-addons/la_recaida_inventory/tests/test_86_cascade.py::TestLr86Cascade`, `test_86_release.py::TestLr86Release`, `test_pos_stock_coexistence.py` | `qa/specs/inventario.spec.mjs` | SQL §I22 |
| I23 | Auditoría inmutable con motivo y aprobador | `extra-addons/la_recaida_audit/tests/test_audit_event.py`, `test_audit_pack.py`, `test_audit_review.py`, `test_audit_report.py`, `test_audit_dashboard.py` | panel de auditoría en consola (`la_recaida_pos_admin/static/src/js/pos_audit_panel.js`) | SQL §I23 (cadena de hash) |

## Brechas de automatización (backlog, no bloquean la entrega)

- I1, I8, I10: sin test fijo; hoy solo SQL programado. Candidatos directos a
  `TransactionCase` sobre datos de test propios.
- I6, I15, I16: verificación intrínsecamente operativa (auditlog en flujo real,
  impresora física, papel); se cubren en el checklist de `docs/historico/qa-final.md`.
- I9: el tour de navegación cubre carga de pantallas; la aserción "líneas intactas
  al cobro" queda en QA manual de mesa.
- La sección "Automatización prioritaria" de `docs/pos-invariantes.md` pide además un
  tour de UI para I22.

Actualizado: 2026-12-15 (Etapa 6 del refactor modular).
