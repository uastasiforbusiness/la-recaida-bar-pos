from datetime import timedelta

from odoo import fields
from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestServiceReport(CommonPosTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.pos_config_usd
        cls.product = cls.env["product.product"].search(
            [("available_in_pos", "=", True)], limit=1
        )
        if not cls.config.current_session_id:
            cls.config.open_ui()
        cls.config.current_session_id.set_opening_control(0, None)

    def _order(self):
        order, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.config,
                "line_data": [{"product_id": self.product.id, "qty": 1}],
            }
        )
        return order

    def test_closing_sets_closed_at_and_service_minutes(self):
        order = self._order()
        order.write({"lr_opened_at": fields.Datetime.now() - timedelta(minutes=30)})
        self.assertFalse(order.lr_closed_at)
        order.write({"state": "paid"})
        self.assertTrue(order.lr_closed_at)
        self.assertGreaterEqual(order.lr_service_minutes, 29)
        self.assertLess(order.lr_service_minutes, 32)

    def test_cancel_also_closes_the_clock(self):
        order = self._order()
        order.with_context(current_cashier_id=False).write({"state": "cancel"})
        self.assertTrue(order.lr_closed_at)
        self.assertGreaterEqual(order.lr_service_minutes, 0)

    def test_second_state_change_keeps_the_first_close(self):
        order = self._order()
        order.write({"state": "paid"})
        closed_at = order.lr_closed_at
        order.write({"state": "done"})
        self.assertEqual(order.lr_closed_at, closed_at)

    def test_abandoned_orders_are_reportable(self):
        order = self._order()
        order.with_context(current_cashier_id=False).write(
            {
                "lr_abandoned": True,
                "lr_abandon_reason": "Se fue sin pagar",
                "state": "cancel",
            }
        )
        found = self.env["pos.order"].search(
            [("lr_abandoned", "=", True), ("id", "=", order.id)]
        )
        self.assertEqual(found, order)
        self.assertEqual(found.lr_abandon_reason, "Se fue sin pagar")
        self.assertTrue(found.lr_closed_at)
