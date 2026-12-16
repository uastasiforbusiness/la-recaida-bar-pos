# Inconsistencias preexistentes I1 e I17 — 2026-12-14

## Origen
Consultas de solo lectura sobre `odoo_pos` (MCP `odoo-db`) y `odoo_pos_refactor` (psql
read-only). Datos existentes, no código nuevo. Commit base `c856e96`.

## I1 — Total de orden ≠ Σ líneas (2 filas)

Consulta I1 (`docs/pos-invariantes.md`):
`ABS(o.amount_total - SUM(l.price_subtotal_incl)) > 0.01`.

| Orden | `amount_total` | Σ `price_subtotal_incl` | Estado | Empleado | Σ pagos | Clasificación |
|---|---|---|---|---|---|---|
| 15 (`000003`) | `310.00` | `1105.00` | done | NULL | `310.00` ✓ | **dato real inconsistente (legacy)** |
| 1606 (`000059 REFUND`) | `-70.00` | `70.00` | paid | 55 | `-70.00` ✓ | **falso positivo de la comprobación** |

### Orden 1606 — falso positivo (convención del core)
- `is_refund = t`; línea 1355: qty `-1`, `price_unit` 70, `price_subtotal` y
  `price_subtotal_incl` = **+70.00** (positivos).
- El core guarda los subtotales de línea **siempre positivos**:
  `pos_order_line.py:180` → `'price_subtotal': abs(taxes['total_excluded'])` con el
  comentario *"Line prices are always positive"*; el signo de la orden se aplica en
  `pos_order.py:526-530` (`refund_factor = -1 if order.is_refund_or_negative()`,
  `order.amount_total = refund_factor * amount_total`).
- Por tanto Σ pagos (`-70`) = `amount_total` (`-70`) ✓ (I3 se cumple); la consulta I1
  compara `-70` contra `+70` y marca descuadre.
- **Acción:** hacer la verificación I1 consciente del signo (comparar `ABS(amount_total)`
  o excluir `is_refund`); nota añadida a `pos-invariantes.md`. Datos consistentes, no se
  corrige nada.

### Orden 15 — dato real inconsistente (legacy)
- `amount_total` `310.00`; Σ pagos `310.00` (2 pagos) ✓ I3.
- Líneas 27/28/29 (80 + 145 + 85 = **310**) creadas con la orden (2026-12-06 02:17).
- Líneas 40/43/45 (145 + 330 + 320 = 795) creadas **horas después** (05:56, 06:06, 06:08)
  sin recalcular el total; Σ líneas `1105` ≠ `310`. `write_date` de la orden: 2026-12-13.
- Causa: líneas añadidas a una orden ya pagada/cerrada (delta de comanda sobre orden
  `done`) sin recálculo de totales; toca además I4/I6 (orden pagada editada después del
  pago).
- **Acción:** aceptar como dato legacy y documentar (recalcular alteraría una orden pagada,
  contradiciendo I4). Decisión de fondo del dueño: ¿recalcular o dejar el histórico?

## I17 — Orden pagada sin empleado (2 filas)

Consulta: `state IN ('paid','done') AND employee_id IS NULL`; `module_pos_hr = true`
(config 2).

| Orden | `employee_id` | Estado | Sesión | Creada | Clasificación |
|---|---|---|---|---|---|
| 14 (`000001`) | NULL | done | 5 | 2026-12-06 02:15 | **dato real legacy** |
| 15 (`000003`) | NULL | done | 5 | 2026-12-06 02:17 | **dato real legacy** |

- Ambas de la sesión 5, creadas 2026-12-06 02:15–02:17 (datos tempranos de la copia de
  producción, anteriores a la atribución por empleado con PIN).
- **Acción:** aceptar como legacy (órdenes previas a la atribución) o asignar empleado
  retroactivo vía ORM. Decisión del dueño. Los pedidos nuevos sí exigen empleado
  (`module_pos_hr` + PIN).

## Plan de acción
1. I1: ajuste de la consulta (signo-aware) documentado en `pos-invariantes.md` — aplicado.
2. Filas I1/I17: aceptar + documentar; corrección opcional vía ORM si el dueño lo pide.
3. Ninguna consulta escribió datos; todo ejecutado en modo solo lectura.