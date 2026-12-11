from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import LrInventoryCommon


@tagged("post_install", "-at_install")
class TestLrPosStockCoexistence(LrInventoryCommon):
    def test_t20_storable_sale_without_recipe_uses_only_pos_stock(self):
        storable = self._create_sale_product(
            "QA cerveza embotellada", self.bar_category, storable=True
        )
        self._set_on_hand(storable, 10.0, location=self.stock_location)
        order = self._create_order(storable, 1)
        line = order.lines
        line.kds_set_state("preparing")
        # Sin receta publicada no hay consumo propio; el movimiento nativo de
        # pos_stock se encarga al cobrar y no se duplica.
        self.assertFalse(line.lr_consume_event_ids)
        self.assertAlmostEqual(
            self._quant(storable, location=self.stock_location).quantity, 10.0
        )

    def test_t20_storable_sale_cannot_publish_recipe(self):
        storable = self._create_sale_product(
            "QA postre embotellado", self.bar_category, storable=True
        )
        recipe = self.env["lr.recipe"].create(
            {
                "name": "QA receta doble descuento",
                "product_id": storable.id,
                "company_id": self.company.id,
            }
        )
        version = self.env["lr.recipe.version"].create({"recipe_id": recipe.id})
        self.env["lr.recipe.line"].create(
            {
                "version_id": version.id,
                "ingredient_id": self.beer_keg.id,
                "qty": 0.5,
                "uom_id": self.litre_uom.id,
            }
        )
        with self.assertRaises(UserError):
            version.action_publish()
        self.assertEqual(version.state, "draft")
