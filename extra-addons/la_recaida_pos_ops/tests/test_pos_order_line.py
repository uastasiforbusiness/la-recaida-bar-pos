from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestPosOrderLineWrite(CommonPosTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.pos_config_usd
        cls.config.open_ui()
        cls.session = cls.config.current_session_id
        cls.session.set_opening_control(0, None)
        cls.product = cls.ten_dollars_with_15_excl.product_variant_id

    def _create_order(self, qty):
        order, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.config,
                "line_data": [{"product_id": self.product.id, "qty": qty}],
            }
        )
        return order

    def test_moving_a_line_recomputes_both_orders(self):
        source = self._create_order(qty=5)
        target = self._create_order(qty=1)
        source_total = source.amount_total
        target_total = target.amount_total

        source.lines.write({"order_id": target.id})
        source.invalidate_recordset()
        target.invalidate_recordset()

        self.assertFalse(source.lines)
        self.assertAlmostEqual(source.amount_total, 0.0, places=2)
        self.assertAlmostEqual(target.amount_total, source_total + target_total, places=2)
