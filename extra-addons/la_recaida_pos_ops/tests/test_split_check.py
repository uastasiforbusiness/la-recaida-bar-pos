from unittest import mock

from odoo import fields
from odoo.addons.la_recaida_kds.models.kds_printer import KdsPrinter
from odoo.addons.la_recaida_kds.models.pos_order_line import lr_kds_internal_context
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
        kds_category = cls.env["pos.category"].create(
            {"name": "KDS Split Bar", "kds_station": "bar"}
        )
        kds_template = cls.env["product.template"].create(
            {
                "name": "KDS Split Beer",
                "available_in_pos": True,
                "list_price": 10.0,
                "pos_categ_ids": [(6, 0, [kds_category.id])],
            }
        )
        cls.kds_product = kds_template.product_variant_id

    def _create_order(self, qty=5):
        order, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.config,
                "line_data": [{"product_id": self.product.id, "qty": qty}],
            }
        )
        return order

    def _create_kds_order(self, qty=2):
        order, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.config,
                "line_data": [{"product_id": self.kds_product.id, "qty": qty}],
            }
        )
        return order

    def _kds_board(self):
        return self.env["pos.order.line"]._kds_board_lines("bar")

    def _split(self, order, line, qty, label="B", operation_uuid=None):
        return self.config.lr_split_apply(
            self.config.id,
            order.id,
            label,
            [{"line_id": line.id, "qty": qty}],
            operation_uuid,
        )

    def test_split_apply_rejects_bad_items(self):
        order = self._create_order(qty=2)
        line = order.lines
        bad_calls = [
            (order.id, "B", "no-lista"),
            (order.id, "B", ["x"]),
            (order.id, "B", [{"line_id": line.id, "qty": float("nan")}]),
            (order.id, "B", [{"line_id": line.id, "qty": float("inf")}]),
            (order.id, "B", [{"line_id": "x", "qty": 1}]),
            (order.id, 2.5, [{"line_id": line.id, "qty": 1}]),
        ]
        for source_id, label, items in bad_calls:
            with self.assertRaises(UserError):
                self.config.lr_split_apply(self.config.id, source_id, label, items)
        order.invalidate_recordset()
        self.assertEqual(order.lines.qty, 2.0)

    def test_split_entry_points_reject_bad_ids_and_uuids(self):
        with self.assertRaises(UserError):
            self.config.lr_checks_data("abc")
        with self.assertRaises(UserError):
            self.config.lr_checks_combine(self.config.id, "x", 1)
        with self.assertRaises(UserError):
            self.config.lr_checks_undo(self.config.id, 0)
        with self.assertRaises(UserError):
            self.config.lr_split_snapshot(self.config.id, 12345)
        with self.assertRaises(UserError):
            self.config.lr_split_open_check(self.config.id, None)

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

    def test_split_apply_is_idempotent_per_operation(self):
        order = self._create_order(qty=5)
        line = order.lines
        operation_uuid = "qa-split-op-0001"

        first = self._split(order, line, 2, label="B", operation_uuid=operation_uuid)
        # Simular el reintento de la tablet sobre la operación ya aplicada:
        # la segunda llamada lleva el mismo uuid de la primera.
        replay = self.config.lr_split_apply(
            self.config.id,
            order.id,
            "B",
            [{"line_id": line.id, "qty": 2}],
            operation_uuid,
        )

        self.assertEqual(replay["child_id"], first["child_id"])
        self.assertTrue(replay["replayed"])
        children = self.env["pos.order"].search(
            [("lr_split_root_id", "=", order.id), ("state", "!=", "cancel")]
        )
        self.assertEqual(len(children), 1)

    def test_new_draft_is_never_converted_to_child(self):
        floor = self.env["restaurant.floor"].create({"name": "QA Single Root"})
        table = self.env["restaurant.table"].create(
            {"floor_id": floor.id, "table_number": 97, "seats": 2}
        )
        root, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.config,
                "order_data": {"table_id": table.id},
                "line_data": [{"product_id": self.product.id, "qty": 2}],
            }
        )
        other, _refund2 = self.create_backend_pos_order(
            {
                "pos_config": self.config,
                "order_data": {"table_id": table.id},
                "line_data": [{"product_id": self.product.id, "qty": 1}],
            }
        )
        root.invalidate_recordset()
        other.invalidate_recordset()

        self.assertFalse(other.lr_is_split_child)
        self.assertFalse(other.lr_split_root_id)
        self.assertFalse(root.lr_is_split_child)
        self.assertEqual(
            self.env["pos.order"].search_count(
                [("table_id", "=", table.id), ("state", "=", "draft")]
            ),
            2,
        )

    def test_salon_multi_check_course_and_payment_flow(self):
        floor = self.env["restaurant.floor"].create({"name": "QA Salon Floor"})
        table = self.env["restaurant.table"].create(
            {"floor_id": floor.id, "table_number": 98, "seats": 4}
        )
        root, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.config,
                "order_data": {"table_id": table.id},
                "line_data": [{"product_id": self.kds_product.id, "qty": 3}],
            }
        )
        course = self.env["restaurant.order.course"].create(
            {"order_id": root.id, "name": "Fuerte", "fired": False}
        )
        root.lines.course_id = course
        root.lines.with_context(**lr_kds_internal_context()).kds_sent_at = False
        total_before = root.amount_total

        result = self._split(root, root.lines, 1, label="Cuenta B")
        child = self.env["pos.order"].browse(result["child_id"])
        root.invalidate_recordset()
        child.invalidate_recordset()

        for order in (root, child):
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

        # Una segunda terminal no debe absorber una cuenta nueva en las
        # cuentas divididas que ya existen en la misma mesa.
        new_order = self.env["pos.order"]._get_open_order(
            {
                "uuid": "qa-second-terminal-new-order",
                "session_id": self.session.id,
                "table_id": table.id,
                "state": "draft",
                "config_id": self.config.id,
            }
        )
        self.assertFalse(new_order)
        self.assertAlmostEqual(root.amount_total + child.amount_total, total_before, places=2)
        self.assertFalse(self._kds_board())

        with mock.patch.object(KdsPrinter, "_queue_ticket", return_value=True) as queue:
            course.write({"fired": True})
        self.assertEqual(queue.call_count, 2)
        self.assertEqual(len(self._kds_board()), 2)

        self._pay_order(child)
        self.assertEqual(child.state, "paid")
        self.assertEqual(root.state, "draft")
        self.assertEqual(child.lines.kds_state, "new")
        self.assertFalse(child.lines.kds_done_at)
        self.assertEqual(len(self._kds_board()), 2)

        child.lines.kds_set_state("done")
        self.assertEqual(self._kds_board(), root.lines)
        self.assertEqual(root.lines.kds_state, "new")

    def test_combine_requires_the_root_as_target(self):
        root, first, second = self._create_two_children()

        with self.assertRaises(UserError):
            self.config.lr_checks_combine(self.config.id, first.id, second.id)

        self.assertEqual(first.state, "draft")
        self.assertEqual(second.state, "draft")
        self.assertTrue(first.lines)
        self.assertTrue(second.lines)

        moved = first.lines
        moved.with_context(**lr_kds_internal_context()).write(
            {"lr_kds_event": "modified"}
        )
        self.config.lr_checks_combine(self.config.id, first.id, root.id)
        self.assertEqual(first.state, "cancel")
        self.assertTrue(root.lines)
        self.assertEqual(moved.lr_kds_event, "modified")

    def test_combine_is_idempotent_per_operation(self):
        root, first, _second = self._create_two_children()
        operation_uuid = "qa-combine-op-0001"
        moved = first.lines

        result = self.config.lr_checks_combine(
            self.config.id, first.id, root.id, operation_uuid
        )
        self.assertEqual(result["moved"], len(moved))
        self.assertEqual(first.state, "cancel")
        root_lines = len(root.lines)

        replay = self.config.lr_checks_combine(
            self.config.id, first.id, root.id, operation_uuid
        )
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["source"], first.id)
        self.assertEqual(replay["target"], root.id)
        self.assertEqual(len(root.lines), root_lines)
        self.assertEqual(
            self.env["lr.pos.operation"].search_count(
                [
                    ("operation_type", "=", "combine_check"),
                    ("payload", "=", operation_uuid),
                ]
            ),
            1,
        )

    def test_undo_is_idempotent_per_operation(self):
        root, first, second = self._create_two_children()
        operation_uuid = "qa-undo-op-0001"
        root_lines_before = len(root.lines)

        result = self.config.lr_checks_undo(
            self.config.id, root.id, operation_uuid
        )
        self.assertEqual(result["root"], root.id)
        self.assertGreater(result["moved"], 0)
        restored_lines = len(root.lines)
        self.assertGreater(restored_lines, root_lines_before)

        replay = self.config.lr_checks_undo(
            self.config.id, root.id, operation_uuid
        )
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["root"], root.id)
        self.assertEqual(replay["moved"], result["moved"])
        self.assertEqual(len(root.lines), restored_lines)
        self.assertEqual(first.state, "cancel")
        self.assertEqual(second.state, "cancel")
        self.assertEqual(
            self.env["lr.pos.operation"].search_count(
                [
                    ("operation_type", "=", "undo_split"),
                    ("payload", "=", operation_uuid),
                ]
            ),
            1,
        )

    def test_split_partial_preserves_kds_confirmed_at(self):
        order = self._create_kds_order(qty=2)
        line = order.lines
        confirmed = fields.Datetime.now()
        line.with_context(**lr_kds_internal_context()).write(
            {"lr_kds_confirmed_at": confirmed}
        )

        result = self._split(order, line, 1)
        child = self.env["pos.order"].browse(result["child_id"])
        copy = child.lines
        self.assertEqual(line.qty, 1.0)
        self.assertEqual(copy.qty, 1.0)
        self.assertEqual(copy.lr_kds_confirmed_at, confirmed)

    def test_split_preserves_cents_across_three_checks(self):
        """$260.01 en 3 cuentas: 86.67 + 86.67 + 86.67, sin perder centavos.

        La división mueve cantidades, no importes. Con un precio unitario con
        centavos, cada parte debe conservar su importe y la suma de las partes
        debe seguir siendo el total original (I1 e I4).
        """
        template = self.env["product.template"].create(
            {
                "name": "QA split centavos 86.67",
                "available_in_pos": True,
                "list_price": 86.67,
                "taxes_id": [(5, 0)],
            }
        )
        product = template.product_variant_id
        order, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.config,
                "line_data": [{"product_id": product.id, "qty": 3}],
            }
        )
        original_total = order.amount_total
        self.assertAlmostEqual(original_total, 260.01, places=2)

        children = self.env["pos.order"]
        for label in ("A", "B", "C"):
            result = self._split(order, order.lines, 1, label=label)
            order.invalidate_recordset()
            child = self.env["pos.order"].browse(result["child_id"])
            child.invalidate_recordset()
            children |= child
            self.assertAlmostEqual(
                order.amount_total + sum(children.mapped("amount_total")),
                original_total,
                places=2,
            )

        self.assertFalse(order.lines)
        self.assertAlmostEqual(order.amount_total, 0.0, places=2)
        self.assertEqual(len(children), 3)
        for child in children:
            self.assertAlmostEqual(child.amount_total, 86.67, places=2)
            self.assertAlmostEqual(
                sum(child.lines.mapped("price_subtotal_incl")),
                child.amount_total,
                places=2,
            )
        self.assertAlmostEqual(
            sum(children.mapped("amount_total")), original_total, places=2
        )
        self.assertEqual(
            self.env["lr.pos.operation"].search_count(
                [
                    ("operation_type", "=", "split_check"),
                    ("source_order_id", "=", order.id),
                ]
            ),
            3,
        )

    def test_split_preparing_line_does_not_duplicate_active_tasks(self):
        order = self._create_kds_order(qty=2)
        line = order.lines
        line.kds_set_state("preparing")
        line.with_context(**lr_kds_internal_context()).write(
            {"lr_kds_event": "modified"}
        )
        total_before = order.amount_total
        self.assertGreater(total_before, 0)

        result = self._split(order, line, 1)
        child = self.env["pos.order"].browse(result["child_id"])
        copy = child.lines

        self.assertEqual(line.qty, 1.0)
        self.assertEqual(line.kds_state, "preparing")
        self.assertEqual(copy.qty, 1.0)
        # La estación ya recibió la comanda: la copia parcial no vuelve
        # a aparecer en el tablero como nueva o en preparación.
        self.assertEqual(copy.kds_state, "done")
        self.assertEqual(copy.kds_sent_at, line.kds_sent_at)
        self.assertEqual(copy.lr_kds_event, "modified")
        self.assertFalse(copy.kds_done_at)
        self.assertFalse(copy._kds_visible())
        board = self._kds_board()
        self.assertEqual(len(board), 1)
        self.assertEqual(board, line)
        # La division conserva los importes.
        self.assertAlmostEqual(order.amount_total + child.amount_total, total_before, places=2)
        self.assertAlmostEqual(child.amount_total, total_before / 2, places=2)

    def test_split_ready_line_never_returns_to_active(self):
        order = self._create_kds_order(qty=2)
        line = order.lines
        line.kds_set_state("ready")

        result = self._split(order, line, 1)
        child = self.env["pos.order"].browse(result["child_id"])
        copy = child.lines

        self.assertEqual(line.kds_state, "ready")
        self.assertEqual(copy.kds_state, "done")
        self.assertFalse(copy.kds_done_at)
        self.assertFalse(copy._kds_visible())
        board = self._kds_board()
        self.assertEqual(len(board), 1)
        self.assertEqual(board, line)

    def test_split_unsent_line_keeps_normal_behavior(self):
        order = self._create_kds_order(qty=2)
        course = self.env["restaurant.order.course"].create(
            {"order_id": order.id, "name": "Fuerte", "fired": False}
        )
        line = order.lines
        line.course_id = course
        line.with_context(**lr_kds_internal_context()).write(
            {"kds_sent_at": False, "kds_state": "new"}
        )
        self.assertFalse(line.kds_sent_at)

        result = self._split(order, line, 1)
        child = self.env["pos.order"].browse(result["child_id"])
        copy = child.lines

        # Sin disparar el curso, ninguna parte se ve en el tablero; las
        # dos se envían (y se imprimen, una comanda por cuenta) al disparar.
        self.assertEqual(line.kds_state, "new")
        self.assertEqual(copy.kds_state, "new")
        self.assertFalse(line.kds_sent_at)
        self.assertFalse(copy.kds_sent_at)
        self.assertFalse(copy._kds_visible())
        self.assertFalse(self._kds_board())

        with mock.patch.object(KdsPrinter, "_queue_ticket", return_value=True) as queue:
            course.write({"fired": True})
        self.assertTrue(line.kds_sent_at)
        self.assertTrue(copy.kds_sent_at)
        self.assertTrue(line._kds_visible())
        self.assertTrue(copy._kds_visible())
        self.assertEqual(queue.call_count, 2)
