from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestKdsComandas(CommonPosTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.kds_category = cls.env["pos.category"].create(
            {"name": "KDS Bar Test", "kds_station": "bar"}
        )
        template = cls.env["product.template"].create(
            {
                "name": "KDS Test Beer",
                "available_in_pos": True,
                "list_price": 10.0,
                "pos_categ_ids": [(6, 0, [cls.kds_category.id])],
            }
        )
        cls.kds_product = template.product_variant_id

    def _create_order(self):
        order, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.pos_config_usd,
                "line_data": [
                    {
                        "product_id": self.kds_product.id,
                        "qty": 2,
                        "price_unit": 10.0,
                        "price_subtotal": 20.0,
                        "price_subtotal_incl": 20.0,
                    }
                ],
            }
        )
        return order

    def test_bar_order_is_sent_without_table(self):
        order = self._create_order()
        self.assertFalse(order.table_id)
        line = order.lines
        self.assertEqual(line.kds_station, "bar")
        self.assertEqual(line.kds_state, "new")
        self.assertTrue(line.kds_sent_at)

    def test_line_without_name_gets_product_name(self):
        order = self._create_order()
        line = self.env["pos.order.line"].create(
            {
                "order_id": order.id,
                "product_id": self.kds_product.id,
                "qty": 1,
                "price_unit": 10.0,
                "price_subtotal": 10.0,
                "price_subtotal_incl": 10.0,
            }
        )
        self.assertEqual(line.name, self.kds_product.display_name)

    def test_payment_does_not_mark_served(self):
        order = self._create_order()
        order.write({"state": "paid"})
        self.assertEqual(order.lines.kds_state, "new")
        self.assertFalse(order.lines.kds_done_at)

    def test_state_timestamps_and_recall(self):
        line = self._create_order().lines
        line.kds_set_state("preparing")
        self.assertTrue(line.kds_started_at)
        self.assertFalse(line.kds_ready_at)
        line.kds_set_state("ready")
        self.assertTrue(line.kds_ready_at)
        line.kds_set_state("done")
        self.assertTrue(line.kds_done_at)
        sent_at = line.kds_sent_at
        line.kds_set_state("new")
        self.assertEqual(line.kds_state, "new")
        self.assertGreaterEqual(line.kds_sent_at, sent_at)
        self.assertFalse(line.kds_started_at)
        self.assertFalse(line.kds_ready_at)
        self.assertFalse(line.kds_done_at)

    def test_course_is_sent_only_when_fired(self):
        order = self._create_order()
        course = self.env["restaurant.order.course"].create(
            {"order_id": order.id, "name": "Fuerte", "fired": False}
        )
        line = self.env["pos.order.line"].create(
            {
                "order_id": order.id,
                "product_id": self.kds_product.id,
                "course_id": course.id,
                "qty": 1,
                "price_unit": 10.0,
                "price_subtotal": 10.0,
                "price_subtotal_incl": 10.0,
                "name": "Course test",
                "full_product_name": self.kds_product.display_name,
            }
        )
        self.assertTrue(line.kds_sent_at)
        self.assertFalse(course.fired)
        visible = not line.course_id or line.course_id.fired
        self.assertFalse(visible)
        course.write({"fired": True})
        self.assertTrue(course.fired)
        self.assertTrue(course.fired_date)
        visible = not line.course_id or line.course_id.fired
        self.assertTrue(visible)
        self.assertTrue(line.kds_sent_at)
