from unittest import SkipTest

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestCatalogCost(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.env["pos.config"].search([], limit=1)
        if not cls.config:
            raise SkipTest("No POS configuration in the test database")
        cls.company = cls.config.company_id
        cls.cashier = new_test_user(
            cls.env,
            login="qa_catalog_cashier",
            groups="base.group_user,point_of_sale.group_pos_user",
            company_id=cls.company.id,
            company_ids=[(6, 0, [cls.company.id])],
        )
        cls.manager = new_test_user(
            cls.env,
            login="qa_catalog_manager",
            groups="base.group_user,point_of_sale.group_pos_manager",
            company_id=cls.company.id,
            company_ids=[(6, 0, [cls.company.id])],
        )
        cls.product = cls.env["product.template"].create(
            {
                "name": "Costo Test Mezcal",
                "list_price": 100.0,
                "standard_price": 42.0,
                "sale_ok": True,
                "available_in_pos": True,
                "company_id": cls.company.id,
            }
        )

    def test_cashier_read_hides_cost(self):
        self.env.invalidate_all()
        data = self.config.with_user(self.cashier).lr_catalog_data(self.config.id)
        self.assertFalse(data["can_edit"])
        self.assertTrue(data["products"])
        self.assertNotIn("standard_price", data["products"][0])
        self.assertIn("list_price", data["products"][0])

    def test_manager_read_keeps_cost(self):
        self.env.invalidate_all()
        data = self.config.with_user(self.manager).lr_catalog_data(self.config.id)
        self.assertTrue(data["can_edit"])
        row = next(p for p in data["products"] if p["id"] == self.product.id)
        self.assertEqual(row["standard_price"], 42.0)

    def test_cashier_cannot_write_cost(self):
        self.env.invalidate_all()
        with self.assertRaises(AccessError):
            self.config.with_user(self.cashier).lr_catalog_save(
                self.config.id,
                self.product.id,
                {"name": "Costo Test Mezcal", "standard_price": 999.0},
            )
        self.assertEqual(self.product.standard_price, 42.0)

    def test_manager_can_write_cost(self):
        self.env.invalidate_all()
        product_id = self.config.with_user(self.manager).lr_catalog_save(
            self.config.id,
            self.product.id,
            {
                "name": "Costo Test Mezcal",
                "list_price": 110.0,
                "standard_price": 50.0,
            },
        )
        self.assertEqual(product_id, self.product.id)
        self.assertEqual(self.product.standard_price, 50.0)
        self.assertEqual(self.product.list_price, 110.0)
