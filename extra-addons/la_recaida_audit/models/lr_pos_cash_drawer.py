from odoo import models


class LrPosCashDrawer(models.Model):
    _inherit = "lr.pos.cash.drawer"

    def write(self, vals):
        before = {
            drawer.id: (drawer.state, bool(drawer.difference_amount))
            for drawer in self
        }
        result = super().write(vals)
        for drawer in self:
            previous = before.get(drawer.id)
            if not previous:
                continue
            was_open, _had_difference = previous
            if (
                was_open != "closed"
                and drawer.state == "closed"
                and drawer.difference_amount
            ):
                self.env["lr.audit.event"]._lr_log(
                    "drawer_difference",
                    employee_id=drawer.employee_id.id,
                    approver_id=drawer.counted_by_id.id,
                    session_id=drawer.session_id.id,
                    config_id=drawer.config_id.id,
                    amount=drawer.difference_amount,
                    currency_id=drawer.currency_id.id,
                    reason_note=drawer.note,
                    new_value=f"esperado={drawer.expected_amount} contado={drawer.counted_amount}",
                    company_id=drawer.company_id.id,
                )
        return result
