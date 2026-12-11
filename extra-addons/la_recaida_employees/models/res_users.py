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
        if actor._lr_has_capability("lr_can_cash_in_out", config=session.config_id):
            return True
        # R15: un encargado puede autorizar el movimiento con su PIN desde la
        # misma pantalla del cajero, sin abrir su sesión.
        approver, _reason = self.env[
            "hr.employee"
        ]._lr_approver_from_context("lr_can_cash_in_out", session.config_id)
        return bool(approver)
