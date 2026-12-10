from odoo import models
from odoo.exceptions import AccessError


class PosSession(models.Model):
    _inherit = "pos.session"

    def try_cash_in_out(self, _type, amount, reason, partner_id):
        # El core exige _has_cash_move_permission (por res.users). Aqui se
        # suma la capacidad del empleado actor (PIN): cashier/manager.
        actor = self.env["hr.employee"]._lr_actor_employee()
        if actor and not actor._lr_has_capability("lr_can_cash_in_out"):
            raise AccessError(
                self.env._("Solo cajero o encargado puede mover efectivo.")
            )
        return super().try_cash_in_out(_type, amount, reason, partner_id)
