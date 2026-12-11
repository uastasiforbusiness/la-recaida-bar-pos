from odoo.addons.point_of_sale.tests.test_frontend import (
    TestPointOfSaleHttpCommon,
)
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestBrandingUiSmokeTour(TestPointOfSaleHttpCommon):
    def test_ui_smoke_tour(self):
        self.start_pos_tour("LrUnifiedUiSmokeTour", login="pos_admin")
