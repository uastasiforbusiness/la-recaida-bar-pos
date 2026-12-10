from odoo import models


class ResUsers(models.Model):
    _inherit = "res.users"

    # Autoridad unica de encargado del POS (ver plan §7). El core 20 ya define
    # encargado de POS como point_of_sale.group_pos_manager (pos_hr fuerza a
    # sus usuarios a rol manager); base.group_system es la ruptura de cristal.
    # Ningun modulo la_recaida_* redefine esta comprobacion: todos delegan aqui.
    def lr_is_pos_manager(self, user=None):
        user = user or self
        if not user:
            return False
        return user.has_group(
            "point_of_sale.group_pos_manager"
        ) or user.has_group("base.group_system")
