from odoo.addons.point_of_sale.tests.test_frontend import TestPointOfSaleHttpCommon
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestOperationalOptionsTour(TestPointOfSaleHttpCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.main_pos_config.write(
            {
                "iface_print_auto": True,
                "iface_printbill": True,
                "use_download_invoice": True,
                "restrict_price_control": True,
                "show_product_images": True,
                "iface_big_scrollbars": True,
                "module_pos_restaurant": True,
                "module_pos_hr": True,
                "use_course_allocation": False,
                "default_screen": "tables",
            }
        )
        floor = cls.env["restaurant.floor"].create(
            {
                "name": "Lr Options Floor",
                "pos_config_ids": [(6, 0, [cls.main_pos_config.id])],
            }
        )
        cls.env["restaurant.table"].create(
            {"floor_id": floor.id, "table_number": 1, "seats": 4}
        )
        cls.main_pos_config.floor_ids = [(6, 0, [floor.id])]
        cls.env["product.template"].create(
            {
                "name": "Lr Options Product",
                "type": "consu",
                "sale_ok": True,
                "available_in_pos": True,
                "list_price": 40.0,
                "image_1920": (
                    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGOs"
                    "kJNjYGBgYmBgYGBgAAAI9AC4pPYhZwAAAABJRU5ErkJggg=="
                ),
            }
        )

    def test_operational_options_tour(self):
        self.start_pos_tour("LrOperationalOptionsTour", login="pos_admin")
