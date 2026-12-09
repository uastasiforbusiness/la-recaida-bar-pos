from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.exceptions import UserError
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestSplitCheck(CommonPosTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.pos_config_usd
        cls.config.lr_split_enabled = True
        cls.config.open_ui()
        cls.session = cls.config.current_session_id
        cls.session.set_opening_control(0, None)
        cls.product = cls.ten_dollars_with_15_excl.product_variant_id

    def _create_order(self, qty=5):
        order, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.config,
                "line_data": [{"product_id": self.product.id, "qty": qty}],
            }
        )
        return order

    def _split(self, order, line, qty, label="B"):
        return self.config.lr_split_apply(
            self.config.id,
            order.id,
            label,
            [{"line_id": line.id, "qty": qty}],
        )

    def test_partial_split_keeps_line_and_order_amounts(self):
        order = self._create_order(qty=5)
        line = order.lines
        total_before = order.amount_total
        self.assertGreater(total_before, 0)

        result = self._split(order, line, 2)
        child = self.env["pos.order"].browse(result["child_id"])
        order.invalidate_recordset()
        line.invalidate_recordset()
        child.invalidate_recordset()

        self.assertAlmostEqual(order.amount_total + child.amount_total, total_before, places=2)
        self.assertAlmostEqual(order.amount_total, total_before * 3 / 5, places=2)
        self.assertAlmostEqual(child.amount_total, total_before * 2 / 5, places=2)

        # The line amount is what receipts and accounting read; it must agree
        # with the order total once the quantity is reduced.
        self.assertAlmostEqual(line.qty, 3.0, places=2)
        self.assertAlmostEqual(line.price_subtotal_incl, order.amount_total, places=2)
        self.assertAlmostEqual(child.lines.price_subtotal_incl, child.amount_total, places=2)

    def test_full_line_split_moves_the_whole_line(self):
        order = self._create_order(qty=5)
        line = order.lines
        total_before = order.amount_total

        result = self._split(order, line, 5)
        child = self.env["pos.order"].browse(result["child_id"])
        order.invalidate_recordset()
        child.invalidate_recordset()

        self.assertFalse(order.lines)
        self.assertAlmostEqual(order.amount_total, 0.0, places=2)
        self.assertAlmostEqual(child.amount_total, total_before, places=2)
        self.assertAlmostEqual(child.lines.price_subtotal_incl, total_before, places=2)

    def _create_two_children(self):
        order = self._create_order(qty=5)
        order_line = order.lines
        first = self._split(order, order_line, 2, label="A")
        order.invalidate_recordset()
        second = self._split(order, order.lines, 1, label="B")
        return (
            self.env["pos.order"].browse(order.id),
            self.env["pos.order"].browse(first["child_id"]),
            self.env["pos.order"].browse(second["child_id"]),
        )

    def _pay_order(self, order):
        payment_method = self.config.payment_method_ids[:1]
        self.env["pos.payment"].create(
            {
                "pos_order_id": order.id,
                "payment_method_id": payment_method.id,
                "amount": order.amount_total,
            }
        )
        order.write({"state": "paid"})

    def test_undo_is_rejected_when_a_child_is_paid(self):
        root, first, second = self._create_two_children()
        self._pay_order(first)
        root_lines_before = len(root.lines)

        with self.assertRaises(UserError):
            self.config.lr_checks_undo(self.config.id, root.id)

        self.assertEqual(first.state, "paid")
        self.assertEqual(second.state, "draft")
        self.assertEqual(len(root.lines), root_lines_before)
        self.assertTrue(second.lines)

    def test_split_requires_enabled_flag(self):
        self.config.lr_split_enabled = False
        try:
            with self.assertRaises(UserError):
                self.config.lr_checks_data(self.config.id)
        finally:
            self.config.lr_split_enabled = True

    def test_root_sync_does_not_resolve_to_child(self):
        floor = self.env["restaurant.floor"].create({"name": "QA Split Floor"})
        table = self.env["restaurant.table"].create(
            {"floor_id": floor.id, "table_number": 99, "seats": 2}
        )
        order, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.config,
                "order_data": {"table_id": table.id},
                "line_data": [{"product_id": self.product.id, "qty": 5}],
            }
        )
        result = self._split(order, order.lines, 2, label="B")
        child = self.env["pos.order"].browse(result["child_id"])
        self.assertEqual(child.lr_split_root_id, order)

        found = self.env["pos.order"]._get_open_order(
            {
                "uuid": order.uuid,
                "session_id": self.session.id,
                "table_id": table.id,
                "state": "draft",
                "config_id": self.config.id,
            }
        )
        self.assertEqual(found, order)
        self.assertNotEqual(found, child)

    def test_combine_requires_the_root_as_target(self):
        root, first, second = self._create_two_children()

        with self.assertRaises(UserError):
            self.config.lr_checks_combine(self.config.id, first.id, second.id)

        self.assertEqual(first.state, "draft")
        self.assertEqual(second.state, "draft")
        self.assertTrue(first.lines)
        self.assertTrue(second.lines)

        self.config.lr_checks_combine(self.config.id, first.id, root.id)
        self.assertEqual(first.state, "cancel")
        self.assertTrue(root.lines)
