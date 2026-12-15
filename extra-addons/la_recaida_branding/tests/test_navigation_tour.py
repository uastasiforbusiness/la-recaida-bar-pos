from odoo.addons.point_of_sale.tests.test_frontend import (
    TestPointOfSaleHttpCommon,
)
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestBrandingNavigationTour(TestPointOfSaleHttpCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        category = cls.env["pos.category"].create({"name": "Lr Nav Category"})
        for name in ("Lr Nav Beer", "Lr Nav Control"):
            cls.env["product.template"].create(
                {
                    "name": name,
                    "type": "consu",
                    "is_storable": True,
                    "sale_ok": True,
                    "company_id": cls.env.company.id,
                    "available_in_pos": True,
                    "list_price": 40.0,
                    "pos_categ_ids": [(6, 0, [category.id])],
                }
            )

    def test_navigation_tour(self):
        self.start_pos_tour("LrBrandingNavigationTour", login="pos_admin")
