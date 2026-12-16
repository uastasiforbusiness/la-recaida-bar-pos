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

    def _lr_kds_allowed(self):
        self.ensure_one()
        return self._lr_standard_flag("kds_enabled")

    def _lr_resolve_tip_product(self):
        self.ensure_one()
        company = self.company_id or self.env.company
        candidates = self.env["product.template"].search(
            [
                "|",
                ("default_code", "=", "TIPS"),
                ("name", "ilike", "Tips"),
                ("active", "=", True),
                ("company_id", "in", [company.id, False]),
            ],
            order="id asc",
        )
        installed = ["en_US", "es_MX"]
        try:
            installed += [
                code
                for code in self.env["res.lang"].search([]).mapped("code")
                if isinstance(code, str)
            ]
        except Exception:
            pass
        valid = []
        for template in candidates:
            code_ok = (template.default_code or "").strip().upper() == "TIPS"
            name_ok = any(
                (template.with_context(lang=lang).name or "").strip().lower()
                == "tips"
                for lang in dict.fromkeys(installed)
            )
            if not (code_ok or name_ok):
                continue
            if template.taxes_id:
                continue
            valid.append((template, code_ok))
        if not valid:
            return self.env["product.product"]
        template, _code_ok = min(
            valid,
            key=lambda item: (
                0 if item[0].company_id.id == company.id else 1,
                0 if item[1] else 1,
                item[0].id,
            ),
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
