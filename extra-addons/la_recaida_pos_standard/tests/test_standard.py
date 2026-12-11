from odoo.exceptions import UserError
from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestPosStandard(CommonPosTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.pos_config_usd
        cls.config.open_ui()
        cls.config.current_session_id.set_opening_control(0, None)
        cls.standard = cls.env["lr.pos.standard"].create(
            {"name": "QA estandar", "tips": False}
        )
        # Asignar el estandar aplica el mapeo; tips queda apagado para no
        # depender del producto TIPS en el resto de las pruebas.
        cls.config.lr_standard_id = cls.standard
        category = cls.env["pos.category"].create(
            {"name": "QA estandar barra", "kds_station": "bar"}
        )
        template = cls.env["product.template"].create(
            {
                "name": "QA estandar cerveza",
                "available_in_pos": True,
                "list_price": 10.0,
                "pos_categ_ids": [(6, 0, [category.id])],
            }
        )
        cls.product = template.product_variant_id

    def _order(self):
        order, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.config,
                "line_data": [
                    {
                        "product_id": self.product.id,
                        "qty": 1,
                        "price_unit": 10.0,
                        "price_subtotal": 10.0,
                        "price_subtotal_incl": 10.0,
                    }
                ],
            }
        )
        return order

    def test_toggles_reach_config(self):
        self.standard.write(
            {"split_bill": True, "inventory_86": True, "theme": "light"}
        )
        self.assertTrue(self.config.lr_split_enabled)
        self.assertTrue(self.config.lr_auto_86)
        self.assertEqual(self.config.lr_theme, "light")

        self.standard.write({"split_bill": False, "inventory_86": False})
        self.assertFalse(self.config.lr_split_enabled)
        self.assertFalse(self.config.lr_auto_86)

    def test_kds_disabled_stops_sending(self):
        self.standard.kds_enabled = False
        order = self._order()
        self.assertFalse(order.lines.kds_sent_at)
        self.assertFalse(self.env["pos.order.line"]._kds_board_lines("bar"))

        self.standard.kds_enabled = True
        order = self._order()
        self.assertTrue(order.lines.kds_sent_at)
        self.assertIn(order.lines, self.env["pos.order.line"]._kds_board_lines("bar"))

    def test_reservations_disabled_blocks_pos(self):
        self.standard.reservations = False
        with self.assertRaises(UserError):
            self.config.lr_reservation_create(self.config.id, 1, {})

    def test_tips_maps_product(self):
        template = self.env["product.template"].create(
            {
                "name": "Propina QA",
                "default_code": "TIPS",
                "available_in_pos": True,
                "list_price": 0.0,
            }
        )
        self.standard.tips = True
        self.assertTrue(self.config.iface_tipproduct)
        self.assertEqual(self.config.tip_product_id, template.product_variant_id)

        self.standard.tips = False
        self.assertFalse(self.config.iface_tipproduct)

    def test_config_without_standard_keeps_native_behavior(self):
        self.config.lr_standard_id = False
        self.assertTrue(self.config._lr_standard_flag("kds_enabled"))
        order = self._order()
        self.assertTrue(order.lines.kds_sent_at)
