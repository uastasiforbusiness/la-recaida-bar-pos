from odoo import api, models
from odoo.exceptions import AccessError, UserError


class PosConfig(models.Model):
    _inherit = "pos.config"

    def _lr_pos_require_manager(self):
        if not self.env.user.lr_is_pos_manager():
            raise AccessError(
                self.env._("Necesitas permisos de encargado para esta acción.")
            )

    def _lr_pos_is_viewer(self):
        return (
            self.env.user.lr_is_pos_manager()
            or self.env.user.has_group("la_recaida_pos_config.group_lr_config_viewer")
        )

    def _lr_pos_require_viewer(self):
        if not self._lr_pos_is_viewer():
            raise AccessError(
                self.env._("No tienes permisos para abrir la consola del POS.")
            )

    @api.model
    def _lr_pos_config(self, config_id):
        try:
            config_id = int(config_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("El punto de venta no es válido."))
        config = self.browse(config_id).exists()
        if not config:
            raise UserError(self.env._("El punto de venta no existe."))
        if not config.company_id or config.company_id not in self.env.companies:
            raise AccessError(
                self.env._("No tienes acceso a la compañía de este punto de venta.")
            )
        return config
