from odoo import models
from odoo.exceptions import AccessError


class PosSession(models.Model):
    _inherit = "pos.session"

    def try_cash_in_out(self, _type, amount, reason, partner_id):
        # Decision §4.2.1 (opcion B): el cajero mueve efectivo con su PIN.
        # El core ya valida `_has_cash_move_permission` (extendido en
        # res_users); aqui se exige que el actor este logueado en ESTA sesion
        # y conserve la capacidad.
        actor = self.env["hr.employee"]._lr_actor_employee()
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
                raise AccessError(
                    self.env._("Solo cajero o encargado puede mover efectivo.")
                )
        return super().try_cash_in_out(_type, amount, reason, partner_id)
