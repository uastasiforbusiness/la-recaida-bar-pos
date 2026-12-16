"""Cierra una sesión POS abierta cancelando sus órdenes draft y cerrando caja.

Uso (dentro del contenedor, solo con confirmación explícita):
    CONFIRM_DESTRUCTIVE=1 docker compose exec -e CONFIRM_DESTRUCTIVE=1 odoo \
        odoo shell -d odoo_pos --no-http < scripts/close_pos_session.py

Sin CONFIRM_DESTRUCTIVE=1 no muta nada: solo imprime el estado.

Comportamiento:
- Sesión objetivo: SESSION_ID (por defecto 12) o la única sesión 'opened'.
- Cancela las órdenes en draft con motivo registrado (auditlog vigila
  pos.order); las órdenes pagadas quedan intactas (regla dura 4).
- Cierra con close_session_from_ui pasando el arqueo de efectivo contado
  CASH_COUNTED (por defecto = suma de pagos en efectivo de la sesión, es
  decir diferencia 0; el faltante/sobrante real se registra tal cual,
  nunca se "cuadra", regla dura 5).
"""

import os
from typing import Any, cast

from odoo.addons.la_recaida_employees.models._security import (
    lr_skip_capacity_context,
)

env = cast(Any, globals().get("env"))

CONFIRMED = os.environ.get("CONFIRM_DESTRUCTIVE") == "1"
SESSION_ID = int(os.environ.get("SESSION_ID", "0"))
CASH_COUNTED = os.environ.get("CASH_COUNTED", "")  # vacío = esperado en efectivo

Session = env["pos.session"]
if SESSION_ID:
    session = Session.browse(SESSION_ID).exists()
else:
    session = Session.search([("state", "=", "opened")], limit=1)
if not session:
    raise SystemExit("No hay sesión abierta para cerrar.")

drafts = session.order_ids.filtered(lambda o: o.state == "draft")
paid = session.order_ids.filtered(lambda o: o.state in ("paid", "done"))
cash_pm = session.config_id._get_cash_payment_method()
cash_expected = sum(
    session.order_ids.mapped("payment_ids")
    .filtered(lambda p: cash_pm and p.payment_method_id == cash_pm)
    .mapped("amount")
)
counted = float(CASH_COUNTED) if CASH_COUNTED else cash_expected

print(f"Sesión {session.id} ({session.name}) estado={session.state}")
print(f"  órdenes draft a cancelar: {len(drafts)} -> {drafts.ids}")
print(f"  órdenes pagadas (intocables): {len(paid)}")
print(f"  efectivo esperado={cash_expected:.2f} contado={counted:.2f} "
      f"diferencia={counted - cash_expected:+.2f}")

if not CONFIRMED:
    print("Solo lectura: pasa CONFIRM_DESTRUCTIVE=1 para ejecutar el cierre.")
    raise SystemExit(0)

ctx = lr_skip_capacity_context(**env.context)
for order in drafts:
    order.with_context(ctx).write(
        {"state": "cancel", "internal_note": "Cancelada al cerrar la sesión (operador)."}
    )
    print(f"  cancelada orden {order.id} (total {order.amount_total})")

result = session.with_context(ctx).close_session_from_ui(
    {str(cash_pm.id): counted} if cash_pm else {}
)
print(f"close_session_from_ui -> {result}")
env.cr.commit()
print(f"Sesión {session.id} estado final: "
      f"{Session.browse(session.id).state}")
