import logging

from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class PosConfig(models.Model):
    _inherit = "pos.config"

    lr_standard_id = fields.Many2one(
        "lr.pos.standard",
        string="Estandar POS",
        index=True,
        ondelete="set null",
        help="Estandar cuyos toggles gobiernan este POS.",
    )

    def _lr_standard_flag(self, flag, default=True):
        """Valor de un toggle del estandar; sin estandar se conserva el POS."""
        self.ensure_one()
        standard = self.lr_standard_id
        if not standard or not standard.active:
            return default
        return bool(standard[flag])

    def _lr_resolve_tip_product(self):
        template = self.env["product.template"].search(
            [("default_code", "=", "TIPS")], limit=1
        )
        return template.product_variant_id

    def _lr_apply_standard(self):
        """Aplica los toggles a los campos reales del POS."""
        for config in self:
            standard = config.lr_standard_id
            if not standard or not standard.active:
                continue
            vals = {
                "lr_split_enabled": standard.split_bill,
                "lr_auto_86": standard.inventory_86,
                "lr_theme": standard.theme,
            }
            if standard.tips:
                tip_product = config._lr_resolve_tip_product()
                if tip_product:
                    vals["iface_tipproduct"] = True
                    vals["tip_product_id"] = tip_product.id
                else:
                    # Encender la propina sin producto dejaria el cobro roto:
                    # se apaga y se avisa en el log en vez de fallar la carga.
                    _logger.warning(
                        "la_recaida_pos_standard: POS %s no tiene producto "
                        "con default_code TIPS; propina queda apagada.",
                        config.name,
                    )
                    vals["iface_tipproduct"] = False
            else:
                vals["iface_tipproduct"] = False
            config.with_context(lr_skip_standard_apply=True).write(vals)
        return True

    @api.model_create_multi
    def create(self, vals_list):
        configs = super().create(vals_list)
        configs.filtered("lr_standard_id")._lr_apply_standard()
        return configs

    def write(self, vals):
        res = super().write(vals)
        if "lr_standard_id" in vals and not self.env.context.get(
            "lr_skip_standard_apply"
        ):
            self._lr_apply_standard()
        return res

    @api.model
    def lr_reservation_create(self, config_id, table_id, vals):
        config = self._lr_reservation_config(config_id)
        if config and not config._lr_standard_flag("reservations"):
            raise UserError(
                self.env._("Las reservas estan desactivadas en el estandar del POS.")
            )
        return super().lr_reservation_create(config_id, table_id, vals)
