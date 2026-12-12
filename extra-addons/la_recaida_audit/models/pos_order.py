import json
from datetime import timedelta

from odoo import fields, models

PAID_STATES = ("paid", "done", "invoiced")
TIP_DEDUPE_SECONDS = 5


class PosOrder(models.Model):
    _inherit = "pos.order"

    def write(self, vals):
        tracked = "tip_amount" in vals
        before = (
            {order.id: (order.tip_amount, order.is_tipped) for order in self}
            if tracked
            else {}
        )
        result = super().write(vals)
        if tracked:
            for order in self:
                old_tip, was_tipped = before[order.id]
                if not was_tipped or order.state not in PAID_STATES:
                    continue
                delta = order.currency_id.round((order.tip_amount or 0.0) - (old_tip or 0.0))
                if not delta:
                    continue
                # La edición normal del POS escribe primero la línea y luego el
                # total: si la línea ya dejó su evento, no se duplica.
                recent = (
                    self.env["lr.audit.event"]
                    .sudo()
                    .search_count(
                        [
                            ("order_id", "=", order.id),
                            ("kind_id.code", "=", "tip_edited"),
                            (
                                "occurred_at",
                                ">=",
                                fields.Datetime.now()
                                - timedelta(seconds=TIP_DEDUPE_SECONDS),
                            ),
                        ]
                    )
                )
                if recent:
                    continue
                self.env["lr.audit.event"]._lr_log(
                    "tip_edited",
                    employee_id=order.employee_id.id,
                    session_id=order.session_id.id,
                    config_id=order.config_id.id,
                    order_id=order.id,
                    amount=delta,
                    currency_id=order.currency_id.id,
                    reason_note="Propina modificada después del cobro",
                    prev_value=json.dumps({"tip_amount": old_tip or 0.0}),
                    new_value=json.dumps({"tip_amount": order.tip_amount or 0.0}),
                    company_id=order.company_id.id,
                )
        return result
