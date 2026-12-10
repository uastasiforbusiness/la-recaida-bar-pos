from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


class ProductTemplateAttributeLine(models.Model):
    _inherit = "product.template.attribute.line"

    lr_min_select = fields.Integer(
        string="Mínimo a elegir",
        default=0,
        help="Opciones obligatorias de este grupo al vender en el POS. "
        "0 = sin mínimo.",
    )
    lr_max_select = fields.Integer(
        string="Máximo a elegir",
        default=0,
        help="Tope de opciones de este grupo por línea. 0 = sin límite.",
    )

    @api.constrains("lr_min_select", "lr_max_select")
    def _check_lr_select_limits(self):
        for line in self:
            if line.lr_min_select < 0 or line.lr_max_select < 0:
                raise ValidationError(
                    self.env._("Los límites de modificadores no pueden ser negativos.")
                )
            if line.lr_max_select and line.lr_min_select > line.lr_max_select:
                raise ValidationError(
                    self.env._(
                        "El mínimo de %(attribute)s no puede superar su máximo.",
                        attribute=line.attribute_id.display_name,
                    )
                )


class PosOrderLine(models.Model):
    _inherit = "pos.order.line"

    def _lr_check_modifier_limits(self):
        """Valida mín/máx de los grupos de modificadores configurados.

        Sin límites configurados no se toca nada: el catálogo actual sigue
        vendiéndose igual.
        """
        for line in self:
            template = line.product_id.product_tmpl_id
            limits = template.attribute_line_ids.filtered(
                lambda attr_line: attr_line.lr_min_select or attr_line.lr_max_select
            )
            for attr_line in limits:
                count = len(
                    line.attribute_value_ids.filtered(
                        lambda value, attribute=attr_line.attribute_id: (
                            value.attribute_id == attribute
                        )
                    )
                )
                if count < attr_line.lr_min_select:
                    raise UserError(
                        self.env._(
                            "%(product)s requiere al menos %(min)s opción(es) de "
                            "%(attribute)s.",
                            product=line.product_id.display_name,
                            min=attr_line.lr_min_select,
                            attribute=attr_line.attribute_id.display_name,
                        )
                    )
                if attr_line.lr_max_select and count > attr_line.lr_max_select:
                    raise UserError(
                        self.env._(
                            "%(product)s admite como máximo %(max)s opción(es) de "
                            "%(attribute)s.",
                            product=line.product_id.display_name,
                            max=attr_line.lr_max_select,
                            attribute=attr_line.attribute_id.display_name,
                        )
                    )

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._lr_check_modifier_limits()
        return lines

    def write(self, vals):
        res = super().write(vals)
        if "attribute_value_ids" in vals or "product_id" in vals:
            self._lr_check_modifier_limits()
        return res
