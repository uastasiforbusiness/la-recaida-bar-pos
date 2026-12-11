from odoo.exceptions import AccessError
from odoo.tests import tagged

from .common import LrInventoryCommon


@tagged("post_install", "-at_install")
class TestLr86Release(LrInventoryCommon):
    """Giro inverso del 86: al reactivar el insumo se ofrecen sus platillos.

    La oferta nunca es automática y sólo incluye platillos cuya única causa de
    86 es el insumo reactivado.
    """

    def _impact(self, record):
        return self.env["pos.config"].lr_inventory_86_release_impact(
            self.pos_config_usd.id, record.product_tmpl_id.id
        )

    def _release(self, record):
        return self.env["pos.config"].lr_inventory_86_release(
            self.pos_config_usd.id, record.product_tmpl_id.id
        )

    def _cascade(self, record):
        return self.env["pos.config"].lr_inventory_86_cascade(
            self.pos_config_usd.id, record.product_tmpl_id.id
        )

    def test_impact_lists_dish_marked_86(self):
        self._create_recipe(self.food, [(self.beef, 150.0, self.g_uom, 0.0)])
        self._cascade(self.beef)

        impact = self._impact(self.beef)

        self.assertEqual(impact["count"], 1)
        self.assertEqual(impact["products"][0]["id"], self.food.product_tmpl_id.id)
        self.assertEqual(impact["products"][0]["name"], self.food.product_tmpl_id.name)

    def test_impact_is_empty_when_nothing_is_86(self):
        self._create_recipe(self.food, [(self.beef, 150.0, self.g_uom, 0.0)])

        self.assertEqual(self._impact(self.beef)["count"], 0)

    def test_impact_is_empty_without_published_recipe(self):
        self.assertEqual(self._impact(self.beef)["count"], 0)

    def test_impact_skips_dish_blocked_by_another_ingredient(self):
        cheese = self._create_ingredient("QA Queso", self.g_uom)
        self._create_recipe(
            self.food,
            [
                (self.beef, 150.0, self.g_uom, 0.0),
                (cheese, 30.0, self.g_uom, 0.0),
            ],
        )
        self._cascade(self.beef)
        self.assertEqual(self._impact(self.beef)["count"], 1)

        # El platillo también depende de un insumo caído: no se puede ofrecer.
        cheese.product_tmpl_id.write(
            {"available_in_pos": False, "lr_86_manual": True}
        )

        self.assertEqual(self._impact(self.beef)["count"], 0)

    def test_release_reactivates_and_clears_the_manual_flag(self):
        self._create_recipe(self.food, [(self.beef, 150.0, self.g_uom, 0.0)])
        self._cascade(self.beef)

        result = self._release(self.beef)

        self.assertEqual(result["updated"], 1)
        template = self.food.product_tmpl_id
        self.assertTrue(template.available_in_pos)
        self.assertFalse(template.lr_86_manual)
        self.assertFalse(template.lr_86_reason)

    def test_release_is_idempotent(self):
        self._create_recipe(self.food, [(self.beef, 150.0, self.g_uom, 0.0)])
        self._cascade(self.beef)
        self._release(self.beef)

        second = self._release(self.beef)

        self.assertEqual(second["updated"], 0)
        self.assertTrue(self.food.product_tmpl_id.available_in_pos)

    def test_release_leaves_dish_blocked_by_another_ingredient(self):
        cheese = self._create_ingredient("QA Queso 2", self.g_uom)
        self._create_recipe(
            self.food,
            [
                (self.beef, 150.0, self.g_uom, 0.0),
                (cheese, 30.0, self.g_uom, 0.0),
            ],
        )
        self._cascade(self.beef)
        cheese.product_tmpl_id.write(
            {"available_in_pos": False, "lr_86_manual": True}
        )

        result = self._release(self.beef)

        self.assertEqual(result["updated"], 0)
        self.assertFalse(self.food.product_tmpl_id.available_in_pos)

    def test_release_does_not_touch_unrelated_dish(self):
        other = self._create_sale_product("QA Quesadilla", self.kitchen_category)
        other.product_tmpl_id.write(
            {"available_in_pos": False, "lr_86_manual": True}
        )
        self._create_recipe(self.food, [(self.beef, 150.0, self.g_uom, 0.0)])
        self._cascade(self.beef)

        result = self._release(self.beef)

        self.assertEqual(result["updated"], 1)
        self.assertFalse(other.product_tmpl_id.available_in_pos)

    def test_release_does_not_reactivate_the_ingredient(self):
        self._create_recipe(self.food, [(self.beef, 150.0, self.g_uom, 0.0)])
        self._cascade(self.beef)

        self._release(self.beef)

        # El insumo lo reactiva el usuario a mano: esta RPC sólo toca platillos.
        self.assertFalse(self.beef.product_tmpl_id.available_in_pos)

    def test_impact_requires_manager(self):
        cashier = self.env["res.users"].create(
            {
                "name": "QA cajero release",
                "login": "qa_release_cashier",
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
            self.env["pos.config"].with_user(cashier).lr_inventory_86_release_impact(
                self.pos_config_usd.id, self.beef.product_tmpl_id.id
            )

    def test_release_requires_manager(self):
        cashier = self.env["res.users"].create(
            {
                "name": "QA cajero release 2",
                "login": "qa_release_cashier_2",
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
            self.env["pos.config"].with_user(cashier).lr_inventory_86_release(
                self.pos_config_usd.id, self.beef.product_tmpl_id.id
            )
