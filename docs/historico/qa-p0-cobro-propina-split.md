# QA P0 — cobro con cambio, propina después del pago y split con centavos

**Fecha:** 2026-12-12 · **Base de ejecución:** `odoo_pos_staging` (contenedor `odoo-dev`).
**Alcance:** tres flujos P0 que el QA de producción dejó sin verificar. No se tocó
producción ni se modificó lógica de negocio.

## Qué se agregó

| Flujo | Test | Invariantes |
|---|---|---|
| Cobro en efectivo con cambio | `TestCashChange` en `la_recaida_pos_standard/tests/test_payment_change.py` | I1, I2, I3 |
| Propina después del pago | `TestTipAfterPayment` en `la_recaida_pos_standard/tests/test_tip_after_payment.py` | I5 |
| Split con centavos | `TestSplitCheck.test_split_preserves_cents_across_three_checks` | I1, I4 |

### Cobro con cambio

Simula el payload real del POS (`sync_from_ui`): pago en efectivo de $20 sobre una
cuenta de $10 con IVA 15 % incluido y `amount_return = -10`. Verifica que el servidor:

- crea el pago de cambio negativo y lo marca `is_change`,
- guarda `amount_return = 10` (positivo),
- deja `Σ pagos = total = Σ líneas`,
- no suma IVA encima del precio de carta.

También cubre el caso de efectivo exacto: no debe existir pago de cambio.

### Propina después del pago

Cobra una cerveza de $95 con tarjeta y luego agrega una línea TIPS de $20 a la orden
ya pagada, como hace la pantalla de propina de Odoo 20. Verifica que:

- la orden sigue `paid` y el pago original no se altera,
- `amount_total = 115` y `tip_amount = 20`,
- el IVA no cambia: la propina no lleva impuesto,
- `amount_paid + tip_amount = amount_total` (la venta se cobra; la propina se separa),
- recalcular precios no duplica la propina.

### Split con centavos

Cuenta de 3 × $86.67 ($260.01) dividida en tres cuentas hijas de una unidad. Verifica
que cada parte conserva $86.67, que la suma de las partes es el total original y que
cada parte cumple `Σ líneas = total`. Deja registro de las tres operaciones
`split_check`.

**Límite:** el shell actual divide moviendo cantidades, no importes. La división
monetaria igualitaria del ejemplo de I4 ($260 / 3) sigue pendiente de validación; este
test cubre el caso real de unidades con precio en centavos.

## Cómo ejecutarlo

```bash
docker compose exec -T odoo-dev /odoo-entrypoint.sh odoo \
  -d odoo_pos_staging --no-http --stop-after-init \
  --test-tags '/la_recaida_pos_standard:TestCashChange,/la_recaida_pos_standard:TestTipAfterPayment,/la_recaida_pos_ops:TestSplitCheck.test_split_preserves_cents_across_three_checks'
```

## Hallazgo: I3 y la propina después del pago

Con propina después del pago, `amount_total` sube con la línea TIPS pero `Σ pagos`
solo cubre el consumo. Odoo no crea un pago por la propina. Por eso el test fija la
regla real:

```text
Σ pagos + tip_amount = amount_total
```

La consulta SQL de I3 debe excluir o compensar `is_tipped`; de lo contrario reporta
un descuadre falso en cada propina cobrada después del pago. Se dejó la nota en
`docs/pos-invariantes.md` (I3).

## Flujos siguientes: ya estaban cubiertos

Los tres flujos que quedaban como pendientes ya tenían tests; se corrieron en
`odoo_pos_staging` para confirmar que siguen verdes:

| Flujo | Tests |
|---|---|
| Comanda impresa/delta | `TestKdsComandas.test_qty_increase_on_sent_line_prints_only_delta` (solo imprime la diferencia) |
| Reembolso/cancelación | `TestTipRefund.test_tip_sale_and_full_refund_nets_to_zero`, `TestApprovalsR15.test_refund_with_manager_pin`, `TestApprovalsR15.test_cancel_with_manager_pin` |
| Cierre con arqueo | `TestCashDrawer.test_close_records_difference_and_locks`, `TestCashDrawer.test_close_requires_note_on_difference`, `TestBlindCashClose` (4 pruebas), `TestAdminServices.test_close_checklist_and_drawer_from_console` |

No se agregaron tests nuevos de modelo para no duplicar cobertura.

## Tours de UI (opt-in, tag `lr_qa_tour`)

Se agregaron tres tours que recorren la pantalla real del POS y se ejecutaron
con éxito en `odoo_pos_staging` (contenedor `odoo-dev` con Chrome instalado).
Quedan fuera de la suite normal con el tag `lr_qa_tour`:

| Flujo | Tour | Qué verifica | Estado |
|---|---|---|---|
| Comanda/delta | `LrQaComandaDeltaTour` | Enviar comanda, subir cantidad a 3, reenviar y confirmar en el backend `qty=3`, `kds_sent_at` y evento `modified` | PASS |
| Reembolso | `LrQaRefundTour` | Cobrar $10, reembolsar 1 unidad con aprobación de gerente (motivo + PIN 9876) y ver `10.00 Refunded` en la orden original | PASS |
| Cierre/arqueo | `LrQaCashCloseTour` | Abrir con $0, vender $10 en efectivo, declarar $8, ver faltante `-2.00` y confirmar el cierre | PASS |

Archivo: `extra-addons/la_recaida_pos_ops/static/tests/tours/qa_flujos_tour.js`.
Fixtures (incluyen el empleado gerente con PIN para la aprobación de reembolso):
`extra-addons/la_recaida_pos_ops/tests/test_qa_tours.py`.

```bash
docker compose exec -T odoo-dev /odoo-entrypoint.sh odoo \
  -d odoo_pos_staging --db-filter='^odoo_pos_staging$' --http-port=8072 \
  --stop-after-init -u la_recaida_pos_ops \
  --test-tags '/la_recaida_pos_ops:TestQaComandaDeltaTour,/la_recaida_pos_ops:TestQaRefundTour,/la_recaida_pos_ops:TestQaCashCloseTour'
```

## Evidencia

Ejecución del 2026-12-12 en `odoo_pos_staging`:

```text
0 failed, 0 error(s) of 4 tests when loading database 'odoo_pos_staging'
0 failed, 0 error(s) of 11 tests when loading database 'odoo_pos_staging'
0 failed, 0 error(s) of 3 tests when loading database 'odoo_pos_staging'
```

La última línea son los tres tours de UI: comanda, reembolso y cierre de caja.

Verificación estática de los archivos tocados:

```text
ruff check   -> All checks passed!
ty check     -> All checks passed!
oxlint       -> no issues (exit 0)
git diff     -> no whitespace errors
```

## Referencias

- `docs/pos-invariantes.md` — I1, I2, I3, I4, I5.
- `docs/investigacion-qa-pos-industria.md` — plan de QA por capas y compuertas.
- `QA-REPORT.md` — flujos que quedaron sin verificar en producción.
