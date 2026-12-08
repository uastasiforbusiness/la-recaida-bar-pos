"""Cancel draft orders and close one POS session through the ORM.

Usage inside odoo shell:
    CONFIRM_DESTRUCTIVE=1 POS_SESSION_ID=10 \
        odoo shell -d odoo_pos --no-http < scripts/cleanup_pos_session.py

The cash and bank closing amounts are taken from the session payments, so the
session closes without an artificial cash difference.
"""

import os
from typing import Any, cast

env = cast(Any, globals().get("env"))

session_id = int(os.environ.get("POS_SESSION_ID", "0") or 0)
if not session_id:
    raise SystemExit("POS_SESSION_ID is required")
if os.environ.get("CONFIRM_DESTRUCTIVE") != "1":
    raise SystemExit("Run with CONFIRM_DESTRUCTIVE=1")

session = env["pos.session"].browse(session_id).exists()
if not session:
    raise SystemExit(f"POS session {session_id} does not exist")

drafts = session.get_session_orders().filtered(lambda order: order.state == "draft")
if drafts:
    print("Cancelling draft orders:", drafts.ids)
    drafts.with_context(active_ids=drafts.ids).action_pos_order_cancel()
    env.cr.commit()
    session = env["pos.session"].browse(session_id)
else:
    print("No draft orders in session", session_id)

if session.state == "closed":
    print("Session already closed:", session.name)
    raise SystemExit(0)

remaining = session.get_session_orders().filtered(lambda order: order.state == "draft")
if remaining:
    raise SystemExit(f"Draft orders remain in session {session_id}: {remaining.ids}")

payments = session.order_ids.mapped("payment_ids")
closing = {}
for method in session.payment_method_ids:
    closing[str(method.id)] = sum(
        payments.filtered(lambda payment, m=method: payment.payment_method_id == m).mapped(
            "amount"
        )
    )

print("Closing session", session.name, "with counts", closing)
result = session.close_session_from_ui(closing)
print("Close result:", result)
if not result.get("status"):
    raise SystemExit(f"Session close failed: {result}")

env.cr.commit()
print("Session", session_id, "closed; state =", session.state)
