from odoo import models


class ResUsers(models.Model):
    _inherit = "res.users"

    def _has_cash_move_permission(self):
        """Extiende el permiso nativo de caja al cajero con capacidad (B2).

        Sin actor mandan los grupos del core (manager de POS o facturacion).
        Con actor, se permite solo si esta logueado en una sesion abierta y
        conserva `lr_can_cash_in_out` (capacidad efectiva: activo + rol).
        """
        if super()._has_cash_move_permission():
            return True
        actor = self.env["hr.employee"]._lr_actor_employee()
        if not actor:
            return False
        session = self.env["hr.employee"]._lr_actor_open_session(actor)
        if not session:
            return False
        return actor._lr_has_capability(
            "lr_can_cash_in_out", config=session.config_id
        )
