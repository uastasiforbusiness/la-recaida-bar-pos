from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestPickupDisplay(CommonPosTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.category = cls.env["pos.category"].create(
            {"name": "Recogida QA", "kds_station": "bar"}
        )
        template = cls.env["product.template"].create(
            {
                "name": "Recogida Beer",
                "available_in_pos": True,
                "list_price": 10.0,
                "pos_categ_ids": [(6, 0, [cls.category.id])],
            }
        )
        cls.product = template.product_variant_id
        cls.floor = cls.env["restaurant.floor"].create({"name": "QA recogida"})
        cls.table = cls.env["restaurant.table"].create(
            {"floor_id": cls.floor.id, "table_number": 77, "seats": 2}
        )
        cls.config = cls.pos_config_usd
        cls.config.floor_ids = [(4, cls.floor.id)]
        if not cls.config.current_session_id:
            cls.config.open_ui()
        cls.config.current_session_id.set_opening_control(0, None)

    def _order(self, table=True):
        order, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.config,
                "order_data": {"table_id": self.table.id} if table else {},
                "line_data": [
                    {
                        "product_id": self.product.id,
                        "qty": 2,
                        "price_unit": 10.0,
                        "price_subtotal": 20.0,
                        "price_subtotal_incl": 20.0,
                    }
                ],
            }
        )
        return order

    def test_preparing_then_ready_moves_between_columns(self):
        line = self._order().lines
        data = self.env["pos.order.line"]._kds_pickup_data()
        label = "Mesa 77"
        preparing = [ticket for ticket in data["preparing"] if ticket["label"] == label]
        self.assertEqual(len(preparing), 1)
        self.assertEqual(preparing[0]["items"][0]["qty"], 2)
        self.assertFalse([t for t in data["ready"] if t["label"] == label])

        line.kds_set_state("preparing")
        data = self.env["pos.order.line"]._kds_pickup_data()
        self.assertTrue([t for t in data["preparing"] if t["label"] == label])

        line.kds_set_state("ready")
        data = self.env["pos.order.line"]._kds_pickup_data()
        self.assertTrue([t for t in data["ready"] if t["label"] == label])
        self.assertFalse([t for t in data["preparing"] if t["label"] == label])

    def test_delivered_lines_leave_the_screen(self):
        line = self._order().lines
        line.kds_set_state("done")
        data = self.env["pos.order.line"]._kds_pickup_data()
        labels = [ticket["label"] for ticket in data["preparing"] + data["ready"]]
        self.assertNotIn("Mesa 77", labels)

    def test_counter_order_uses_its_name(self):
        line = self._order(table=False).lines
        data = self.env["pos.order.line"]._kds_pickup_data()
        labels = [ticket["label"] for ticket in data["preparing"] + data["ready"]]
        self.assertTrue(labels)
        self.assertTrue(all(label for label in labels))
        self.assertIn(line, self.env["pos.order.line"]._kds_board_lines("bar"))

    def test_payload_has_no_prices(self):
        self._order()
        data = self.env["pos.order.line"]._kds_pickup_data()
        ticket = (data["preparing"] + data["ready"])[0]
        self.assertEqual(set(ticket["items"][0]), {"name", "qty"})
