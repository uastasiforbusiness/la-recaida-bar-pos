from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from .common import LrInventoryCommon


@tagged("post_install", "-at_install")
class TestLrInventorySecurity(LrInventoryCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.recipe, cls.version = cls._create_recipe(
            cls.beer, [(cls.beer_keg, 0.5, cls.litre_uom, 0.0)]
        )
        cls.cashier = new_test_user(
            cls.env,
            login="qa_lr_inventory_cashier",
            groups="base.group_user,point_of_sale.group_pos_user",
            company_id=cls.company.id,
            company_ids=[(6, 0, [cls.company.id])],
        )

    def test_group_implies_pos_manager(self):
        group = self.env.ref("la_recaida_inventory.group_lr_recipe_manager")
        self.assertIn(
            self.env.ref("point_of_sale.group_pos_manager"), group.implied_ids
        )

    # T16 ----------------------------------------------------------------
    def test_t16_cashier_can_read_but_not_edit_recipes(self):
        self.assertTrue(self.recipe.with_user(self.cashier).read(["name"]))
        with self.assertRaises(AccessError):
            self.recipe.with_user(self.cashier).write({"name": "QA hack"})
        with self.assertRaises(AccessError):
            self.env["lr.recipe"].with_user(self.cashier).create(
                {
                    "name": "QA receta del cajero",
                    "product_id": self.food.id,
                    "company_id": self.company.id,
                }
            )

    def test_t16_cashier_cannot_change_quantities(self):
        with self.assertRaises(AccessError):
            self.env["pos.config"].with_user(self.cashier).lr_waste_log(
                self.pos_config_usd.id,
                {
                    "product_id": self.beer_keg.id,
                    "location_id": self.bar_location.id,
                    "qty": 1.0,
                    "reason": "spill",
                },
            )
        with self.assertRaises(AccessError):
            self.env["pos.config"].with_user(self.cashier).lr_count_open(
                self.pos_config_usd.id, self.bar_location.id
            )

    def test_manager_can_log_waste(self):
        self._set_on_hand(self.beer_keg, 1000.0)
        result = self.env["pos.config"].lr_waste_log(
            self.pos_config_usd.id,
            {
                "product_id": self.beer_keg.id,
                "location_id": self.bar_location.id,
                "qty": 100.0,
                "reason": "spill",
            },
        )
        waste = self.env["lr.waste"].browse(result["id"])
        self.assertTrue(waste.name.startswith("MERMA/"))
        self.assertEqual(waste.source, "manual")
        self.assertTrue(waste.move_id)
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, 900.0)
