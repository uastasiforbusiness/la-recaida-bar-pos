from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestCostReport(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.unit = cls.env.ref("uom.product_uom_unit")
        cls.iva = cls.env["account.tax"].create(
            {
                "name": "IVA QA 16% incluido",
                "amount": 16.0,
                "amount_type": "percent",
                "type_tax_use": "sale",
                "price_include_override": "tax_included",
            }
        )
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
                "taxes_id": [(6, 0, cls.iva.ids)],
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

    def test_margin_uses_the_net_price_without_changing_the_menu_price(self):
        self.assertEqual(self.sold.lr_price_net, 43.10)
        self.assertAlmostEqual(self.recipe.margin, 23.10)
        self.assertAlmostEqual(self.recipe.margin_pc, 53.60, places=1)
        self.assertEqual(self.recipe.sale_price, 50.0)
        self.assertEqual(self.sold.list_price, 50.0)

    def test_product_without_recipe_uses_its_own_cost(self):
        product = self.env["product.product"].create(
            {
                "name": "Cerveza QA sin receta",
                "is_storable": True,
                "available_in_pos": True,
                "list_price": 40.0,
                "standard_price": 14.2,
                "taxes_id": [(6, 0, [])],
            }
        )
        self.assertEqual(product.lr_cost_source, "standard")
        self.assertAlmostEqual(product.lr_cost_estimated, 14.2)
        self.assertAlmostEqual(product.lr_price_net, 40.0)
        self.assertAlmostEqual(product.lr_margin, 25.8)
        self.assertAlmostEqual(product.lr_margin_pc, 64.5)

    def test_margin_discounts_the_included_tax(self):
        product = self.env["product.product"].create(
            {
                "name": "Cerveza QA con IVA",
                "is_storable": True,
                "available_in_pos": True,
                "list_price": 40.0,
                "standard_price": 14.2,
                "taxes_id": [(6, 0, self.iva.ids)],
            }
        )
        self.assertAlmostEqual(product.lr_price_net, 34.48)
        self.assertAlmostEqual(product.lr_margin, 20.28)
        self.assertAlmostEqual(product.lr_margin_pc, 58.82, places=1)
        self.assertEqual(product.lst_price, 40.0)

    def test_published_recipe_wins_over_the_product_cost(self):
        self.sold.standard_price = 5.0
        self.env.invalidate_all()
        self.assertEqual(self.sold.lr_cost_source, "recipe")
        self.assertAlmostEqual(self.sold.lr_cost_estimated, 20.0)
        self.assertAlmostEqual(self.sold.lr_margin, 23.10)

    def test_product_without_cost_is_reported_as_missing(self):
        product = self.env["product.product"].create(
            {"name": "Sin costo QA", "is_storable": True, "list_price": 10.0}
        )
        self.assertEqual(product.lr_cost_source, "none")
        self.assertEqual(product.lr_cost_estimated, 0.0)
        self.assertFalse(product.lr_margin)
        self.assertFalse(product.lr_margin_pc)

    def test_archived_recipe_has_no_current_cost(self):
        self.recipe.current_version_id.action_archive()
        self.assertEqual(self.recipe.cost_estimated, 0.0)
