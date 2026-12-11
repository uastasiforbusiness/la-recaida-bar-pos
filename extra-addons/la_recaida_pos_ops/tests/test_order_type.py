from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestOrderTypeAndTime(CommonPosTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.pos_config_usd
        cls.floor = cls.env["restaurant.floor"].create({"name": "QA tiempos"})
        cls.table = cls.env["restaurant.table"].create(
            {"floor_id": cls.floor.id, "table_number": 902, "seats": 4}
        )
        cls.config.floor_ids = [(4, cls.floor.id)]
        cls.product = cls.env["product.product"].search(
            [("available_in_pos", "=", True)], limit=1
        )
        cls.config.open_ui()
        cls.config.current_session_id.set_opening_control(0, None)

    def _order(self, **extra):
        order, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.config,
                "order_data": {"table_id": self.table.id, **extra},
                "line_data": [{"product_id": self.product.id}],
            }
        )
        return order

    def test_order_type_defaults_to_dine_in(self):
        order = self._order()
        self.assertEqual(order.lr_order_type, "dine_in")
        self.assertTrue(order.lr_opened_at)

    def test_order_type_is_settable(self):
        order = self._order()
        order.write({"lr_order_type": "takeout"})
        self.assertEqual(order.lr_order_type, "takeout")

    def test_order_type_false_from_pos_payload_defaults(self):
        # El POS serializa los campos sin valor como false (undefined -> false),
        # no los omite: el default del ORM no aplica y required=True reventaba
        # el INSERT con NULL en la columna.
        order = self._order(lr_order_type=False)
        self.assertEqual(order.lr_order_type, "dine_in")
        order.write({"lr_order_type": False})
        self.assertEqual(order.lr_order_type, "dine_in")

    def test_attention_threshold_default_and_loaded(self):
        self.assertEqual(self.table.lr_attention_min, 45)
        self.assertIn(
            "lr_attention_min",
            self.env["restaurant.table"]._load_pos_data_fields(self.config),
        )

    def test_order_fields_reach_the_pos(self):
        # pos.order no declara lista de campos: la lista vacia significa
        # "todos", y por eso lr_order_type y lr_opened_at viajan solos. Si
        # alguien la rellena, este test lo detecta.
        fields_list = self.env["pos.order"]._load_pos_data_fields(self.config)
        if fields_list:
            self.assertIn("lr_order_type", fields_list)
            self.assertIn("lr_opened_at", fields_list)
        order = self._order()
        data = self.env["pos.order"]._load_pos_data_read(order, self.config)
        self.assertEqual(data[0]["lr_order_type"], "dine_in")
        self.assertTrue(data[0]["lr_opened_at"])
