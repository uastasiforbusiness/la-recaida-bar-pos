from odoo import api, fields, models


class ProductProduct(models.Model):
    _inherit = "product.product"

    lr_cost_estimated = fields.Float(
        string="Costo estimado",
        compute="_compute_lr_cost",
        digits="Product Price",
        groups="point_of_sale.group_pos_manager",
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
    lr_price_net = fields.Float(
        string="Precio sin IVA",
        compute="_compute_lr_price_net",
        digits="Product Price",
        groups="point_of_sale.group_pos_manager",
        help="Precio de carta sin el IVA incluido; base del margen.",
    )
    lr_margin = fields.Float(
        string="Margen por unidad",
        compute="_compute_lr_margin",
        digits="Product Price",
        groups="point_of_sale.group_pos_manager",
    )
    lr_margin_pc = fields.Float(
        string="Margen (%)",
        compute="_compute_lr_margin",
        digits=(12, 2),
        groups="point_of_sale.group_pos_manager",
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

    @api.depends("lst_price", "taxes_id")
    def _compute_lr_price_net(self):
        for product in self:
            if not product.taxes_id:
                product.lr_price_net = product.lst_price
                continue
            price = product.taxes_id.compute_all(
                product.lst_price,
                currency=self.env.company.currency_id,
                quantity=1.0,
                product=product,
            )
            product.lr_price_net = price["total_excluded"]

    @api.depends("lr_cost_estimated", "lr_cost_source", "lr_price_net")
    def _compute_lr_margin(self):
        for product in self:
            if product.lr_cost_source == "none":
                # Sin costo el margen no es 100%: se deja vacio para no
                # presentar como rentable lo que solo esta sin costear.
                product.lr_margin = False
                product.lr_margin_pc = False
                continue
            price_net = product.lr_price_net
            product.lr_margin = price_net - product.lr_cost_estimated
            product.lr_margin_pc = (
                product.lr_margin / price_net * 100.0 if price_net else 0.0
            )
