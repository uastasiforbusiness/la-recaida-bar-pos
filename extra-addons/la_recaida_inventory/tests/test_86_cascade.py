from odoo.exceptions import AccessError
from odoo.tests import tagged

from .common import LrInventoryCommon


@tagged("post_install", "-at_install")
class TestLr86Cascade(LrInventoryCommon):
    """86 por ingrediente: qué platillos se caen cuando se agota un insumo."""

    def _template_id(self, record):
        # Acepta product.product o product.template: el RPC espera la plantilla.
        if record._name == "product.product":
            return record.product_tmpl_id.id
        return record.id

    def _impact(self, record):
        return self.env["pos.config"].lr_inventory_86_impact(
            self.pos_config_usd.id, self._template_id(record)
        )

    def _cascade(self, record, reason=None):
        return self.env["pos.config"].lr_inventory_86_cascade(
            self.pos_config_usd.id, self._template_id(record), reason
        )

    def test_impact_lists_sold_products_using_ingredient(self):
        self._create_recipe(self.food, [(self.beef, 150.0, self.g_uom, 0.0)])

        impact = self._impact(self.beef)

        self.assertEqual(impact["count"], 1)
        self.assertEqual(impact["pending"], 1)
        self.assertEqual(impact["products"][0]["id"], self.food.product_tmpl_id.id)

    def test_impact_is_empty_without_published_recipe(self):
        recipe = self.env["lr.recipe"].create(
            {
                "name": "QA receta en borrador",
                "product_id": self.food.id,
                "company_id": self.company.id,
            }
        )
        version = self.env["lr.recipe.version"].create({"recipe_id": recipe.id})
        self.env["lr.recipe.line"].create(
            {
                "version_id": version.id,
                "ingredient_id": self.beef.id,
                "qty": 100.0,
                "uom_id": self.g_uom.id,
            }
        )

        self.assertEqual(self._impact(self.beef)["count"], 0)

    def test_cascade_marks_dependents_as_manual_86(self):
        self._create_recipe(self.food, [(self.beef, 150.0, self.g_uom, 0.0)])

        result = self._cascade(self.beef)

        self.assertEqual(result["updated"], 1)
        self.assertFalse(self.food.product_tmpl_id.available_in_pos)
        self.assertTrue(self.food.product_tmpl_id.lr_86_manual)
        self.assertIn("QA Carne molida", self.food.product_tmpl_id.lr_86_reason)

    def test_cascade_does_not_touch_the_ingredient(self):
        self._create_recipe(self.food, [(self.beef, 150.0, self.g_uom, 0.0)])

        self._cascade(self.beef)

        # El ingrediente no es un platillo de carta: la cascada no lo marca.
        ingredient = self.beef.product_tmpl_id
        self.assertFalse(ingredient.lr_86_manual)
        self.assertFalse(ingredient.lr_86_reason)

    def test_cascade_only_affects_products_that_use_the_ingredient(self):
        self._create_recipe(self.food, [(self.beef, 150.0, self.g_uom, 0.0)])
        self._create_recipe(self.beer, [(self.beer_keg, 500.0, self.ml_uom, 0.0)])

        self._cascade(self.beef)

        self.assertFalse(self.food.product_tmpl_id.available_in_pos)
        self.assertTrue(self.beer.product_tmpl_id.available_in_pos)

    def test_cascade_is_idempotent(self):
        self._create_recipe(self.food, [(self.beef, 150.0, self.g_uom, 0.0)])
        self._cascade(self.beef)
        reason = self.food.product_tmpl_id.lr_86_reason

        second = self._cascade(self.beef)

        self.assertEqual(second["updated"], 0)
        self.assertEqual(self.food.product_tmpl_id.lr_86_reason, reason)

    def test_cascade_ignores_archived_sold_product(self):
        self._create_recipe(self.food, [(self.beef, 150.0, self.g_uom, 0.0)])
        self.food.product_tmpl_id.write({"active": False})

        impact = self._impact(self.beef)

        self.assertEqual(impact["count"], 0)

    def test_impact_requires_manager(self):
        cashier = self.env["res.users"].create(
            {
                "name": "QA cajero cascada",
                "login": "qa_cascada_cashier",
                "group_ids": [
                    (
                        6,
                        0,
                        [self.env.ref("point_of_sale.group_pos_user").id],
                    )
                ],
            }
        )

        with self.assertRaises(AccessError):
            self.env["pos.config"].with_user(cashier).lr_inventory_86_impact(
                self.pos_config_usd.id, self.beef.product_tmpl_id.id
            )

    def test_cascade_requires_manager(self):
        cashier = self.env["res.users"].create(
            {
                "name": "QA cajero cascada 2",
                "login": "qa_cascada_cashier_2",
                "group_ids": [
                    (
                        6,
                        0,
                        [self.env.ref("point_of_sale.group_pos_user").id],
                    )
                ],
            }
        )

        with self.assertRaises(AccessError):
            self.env["pos.config"].with_user(cashier).lr_inventory_86_cascade(
                self.pos_config_usd.id, self.beef.product_tmpl_id.id
            )
