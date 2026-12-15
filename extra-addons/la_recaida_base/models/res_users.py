from odoo import models


class ResUsers(models.Model):
    _inherit = "res.users"

    # Autoridad compartida de encargado: grupo POS o administrador del sistema.
    # Ningun modulo la_recaida_* redefine esta comprobacion.
    def lr_is_pos_manager(self, user=None):
        user = user or self
        if not user:
            return False
        return user.has_group(
            "point_of_sale.group_pos_manager"
        ) or user.has_group("base.group_system")
