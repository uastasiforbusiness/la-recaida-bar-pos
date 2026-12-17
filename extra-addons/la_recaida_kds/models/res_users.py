from odoo import models


class ResUsers(models.Model):
    _inherit = "res.users"

    def _lr_can_use_kds(self):
        """Acceso al tablero KDS: grupo POS base + grupo KDS propio.

        El grupo POS sigue siendo necesario para las ACL de pos.order,
        pos.order.line y pos.session; el grupo KDS es el que acota quién
        dentro de esos usuarios puede operar la pantalla.
        """
        return self.has_group(
            "point_of_sale.group_pos_user"
        ) and self.has_group("la_recaida_kds.group_lr_kds_user")

    def _lr_can_manage_kds(self):
        """Recall y reimpresión de comandas: solo el grupo de gestión."""
        return self.has_group("la_recaida_kds.group_lr_kds_manager")
