from odoo import models
from odoo.exceptions import AccessError


class PosSession(models.Model):
    _inherit = "pos.session"

    def try_cash_in_out(self, _type, amount, reason, partner_id):
        # The logged cashier's capability is authoritative over the shared Odoo user.
        actor = self.env["hr.employee"]._lr_actor_employee(self.config_id)
        if actor:
            if actor not in self.logged_employee_ids:
                raise AccessError(
                    self.env._(
                        "El empleado no esta logueado en esta sesion de caja."
                    )
                )
            if not actor._lr_has_capability(
                "lr_can_cash_in_out", config=self.config_id
            ):
                approver, approval_reason = self.env[
                    "hr.employee"
                ]._lr_approver_from_context("lr_can_cash_in_out", self.config_id)
                if not approver:
                    raise AccessError(
                        self.env._("Solo cajero o encargado puede mover efectivo.")
                    )
                self.env["hr.employee"]._lr_log_approval(
                    "cash_override",
                    actor,
                    approver,
                    approval_reason,
                    session=self,
                    payload=f"{_type} amount={amount}",
                )
            drawer = self.env["lr.pos.cash.drawer"]._lr_active_for_session(self)
            if drawer and drawer.state == "open" and actor != drawer.employee_id:
                drawer._lr_check_owner_or_manager("lr_can_cash_in_out")
        return super().try_cash_in_out(_type, amount, reason, partner_id)
