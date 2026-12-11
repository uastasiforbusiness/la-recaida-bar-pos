from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestCostReport(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.unit = cls.env.ref("uom.product_uom_unit")
        cls.ingredient = cls.env["product.product"].create(
            {
                "name": "Ingrediente QA",
                "is_storable": True,
                "standard_price": 10.0,
                "uom_id": cls.unit.id,
            }
        )
        cls.sold = cls.env["product.product"].create(
            {
                "name": "Trago QA",
                "is_storable": False,
                "available_in_pos": True,
                "list_price": 50.0,
                "uom_id": cls.unit.id,
            }
        )
        cls.recipe = cls.env["lr.recipe"].create(
            {"name": "Trago QA", "product_id": cls.sold.id}
        )
        cls.version = cls.env["lr.recipe.version"].create(
            {
                "recipe_id": cls.recipe.id,
                "name": "v1",
                "line_ids": [
                    (
                        0,
                        0,
                        {
                            "ingredient_id": cls.ingredient.id,
                            "qty": 2.0,
                            "uom_id": cls.unit.id,
                        },
                    )
                ],
            }
        )
        cls.version.action_publish()

    def test_cost_comes_from_the_published_version(self):
        self.assertEqual(self.recipe.cost_estimated, 20.0)

    def test_margin_uses_the_menu_price_without_changing_it(self):
        self.assertEqual(self.recipe.sale_price, 50.0)
        self.assertEqual(self.recipe.margin, 30.0)
        self.assertEqual(self.recipe.margin_pc, 60.0)
        self.assertEqual(self.sold.list_price, 50.0)

    def test_archived_recipe_has_no_current_cost(self):
        self.recipe.current_version_id.action_archive()
        self.assertEqual(self.recipe.cost_estimated, 0.0)
