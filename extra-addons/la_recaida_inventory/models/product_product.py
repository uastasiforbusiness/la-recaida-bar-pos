from odoo import api, fields, models


class ProductProduct(models.Model):
    _inherit = "product.product"

    lr_cost_estimated = fields.Float(
        string="Costo estimado",
        compute="_compute_lr_cost",
        digits="Product Price",
        help="Costo de la receta publicada; si no hay receta, el costo del producto.",
    )
    lr_cost_source = fields.Selection(
        [
            ("recipe", "Receta publicada"),
            ("standard", "Costo del producto"),
            ("none", "Sin costo"),
        ],
        string="Origen del costo",
        compute="_compute_lr_cost",
    )
    lr_margin = fields.Float(
        string="Margen por unidad",
        compute="_compute_lr_margin",
        digits="Product Price",
    )
    lr_margin_pc = fields.Float(
        string="Margen (%)",
        compute="_compute_lr_margin",
        digits=(12, 2),
    )

    @api.depends("standard_price", "lst_price")
    def _compute_lr_cost(self):
        versions = self.env["lr.recipe.version"].search(
            [
                ("state", "=", "published"),
                ("recipe_id.active", "=", True),
                ("company_id", "=", self.env.company.id),
                ("product_id", "in", self.ids),
            ]
        )
        cost_by_product = {}
        for version in versions:
            cost_by_product.setdefault(version.product_id.id, version.cost_estimated)
        for product in self:
            if product.id in cost_by_product:
                product.lr_cost_estimated = cost_by_product[product.id]
                product.lr_cost_source = "recipe"
            elif product.standard_price:
                product.lr_cost_estimated = product.standard_price
                product.lr_cost_source = "standard"
            else:
                product.lr_cost_estimated = 0.0
                product.lr_cost_source = "none"

    @api.depends("lr_cost_estimated", "lr_cost_source", "lst_price")
    def _compute_lr_margin(self):
        for product in self:
            if product.lr_cost_source == "none":
                # Sin costo el margen no es 100%: se deja vacio para no
                # presentar como rentable lo que solo esta sin costear.
                product.lr_margin = False
                product.lr_margin_pc = False
                continue
            product.lr_margin = product.lst_price - product.lr_cost_estimated
            product.lr_margin_pc = (
                product.lr_margin / product.lst_price * 100.0 if product.lst_price else 0.0
            )
