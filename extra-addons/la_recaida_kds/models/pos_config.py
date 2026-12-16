from odoo import models


class PosConfig(models.Model):
    _inherit = "pos.config"

    def _lr_kds_allowed(self):
        """Hook para que el modulo estandar apague el KDS por configuracion."""
        self.ensure_one()
        return True
