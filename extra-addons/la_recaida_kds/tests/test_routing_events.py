from unittest import mock

from odoo.addons.la_recaida_employees.models._security import _LR_SKIP_CAPACITY
from odoo.addons.la_recaida_kds.models.pos_order_line import _LR_KDS_INTERNAL
from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.tests import tagged

SEND_PATH = "odoo.addons.la_recaida_kds.models.kds_printer._send_payload"


@tagged("post_install", "-at_install")
class TestKdsRoutingAndEvents(CommonPosTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.category = cls.env["pos.category"].create(
            {"name": "KDS Ruteo Test", "kds_station": "bar"}
        )
        template = cls.env["product.template"].create(
            {
                "name": "KDS Ruteo Beer",
                "available_in_pos": True,
                "list_price": 10.0,
                "pos_categ_ids": [(6, 0, [cls.category.id])],
            }
        )
        cls.product = template.product_variant_id
        cls.floor_a = cls.env["restaurant.floor"].create({"name": "QA Sala A"})
        cls.floor_b = cls.env["restaurant.floor"].create({"name": "QA Sala B"})
        cls.table_a = cls.env["restaurant.table"].create(
            {"floor_id": cls.floor_a.id, "table_number": 501, "seats": 4}
        )
        cls.table_b = cls.env["restaurant.table"].create(
            {"floor_id": cls.floor_b.id, "table_number": 502, "seats": 4}
        )
        cls.pos_config_usd.open_ui()
        cls.pos_config_usd.current_session_id.set_opening_control(0, None)
        cls.send_patcher = mock.patch(SEND_PATH)
        cls.send_mock = cls.send_patcher.start()

    @classmethod
    def tearDownClass(cls):
        cls.send_patcher.stop()
        super().tearDownClass()

    def _printer(self, name, floor_ids=None, table_ids=None, station="bar"):
        return self.env["kds.printer"].create(
            {
                "name": name,
                "station": station,
                "ip": "192.168.1.50",
                "auto_print": True,
                "lr_floor_ids": [(6, 0, floor_ids or [])],
                "lr_table_ids": [(6, 0, table_ids or [])],
            }
        )

    def _order(self, table=None, qty=2):
        order, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.pos_config_usd,
                "order_data": {"table_id": table.id} if table else {},
                "line_data": [
                    {
                        "product_id": self.product.id,
                        "qty": qty,
                        "price_unit": 10.0,
                        "price_subtotal": 10.0 * qty,
                        "price_subtotal_incl": 10.0 * qty,
                    }
                ],
            }
        )
        return order

    def test_floor_scope_routes_only_its_tables(self):
        printer = self._printer("Barra Sala A", floor_ids=[self.floor_a.id])
        self.assertTrue(printer._lr_accepts(self._order(table=self.table_a)))
        self.assertFalse(printer._lr_accepts(self._order(table=self.table_b)))

    def test_table_scope_wins_over_floor(self):
        printer = self._printer(
            "Barra mesa 502", floor_ids=[self.floor_a.id], table_ids=[self.table_b.id]
        )
        self.assertTrue(printer._lr_accepts(self._order(table=self.table_b)))
        self.assertTrue(printer._lr_accepts(self._order(table=self.table_a)))

    def test_scoped_printer_ignores_orders_without_table(self):
        printer = self._printer("Barra Sala A", floor_ids=[self.floor_a.id])
        order = self._order()
        self.assertFalse(printer._lr_accepts(order))
        self.assertFalse(printer._queue_ticket(order, "bar", order.lines))
        self.send_mock.assert_not_called()

    def test_unscoped_printer_keeps_working_for_everything(self):
        printer = self._printer("Barra general")
        table_order = self._order(table=self.table_b)
        counter_order = self._order()
        self.assertTrue(printer._lr_accepts(table_order))
        self.assertTrue(printer._lr_accepts(counter_order))
        self.assertTrue(printer._queue_ticket(counter_order, "bar", counter_order.lines))

    def test_first_comanda_is_new_and_added_line_is_modified(self):
        order = self._order(qty=1)
        self.assertEqual(order.lines.lr_kds_event, "new")
        extra = self.env["pos.order.line"].create(
            {
                "order_id": order.id,
                "product_id": self.product.id,
                "qty": 1,
                "price_unit": 10.0,
                "price_subtotal": 10.0,
                "price_subtotal_incl": 10.0,
            }
        )
        self.assertEqual(extra.lr_kds_event, "modified")
        original = order.lines - extra
        self.assertEqual(original.lr_kds_event, "new")

    def test_reducing_sent_qty_flags_partial_cancel(self):
        line = self._order(qty=2).lines
        self.assertEqual(line.lr_kds_event, "new")
        line.write({"qty": 1})
        self.assertEqual(line.lr_kds_event, "partial_cancel")
        self.assertTrue(line.kds_sent_at)

    def test_deleting_sent_line_flags_partial_cancel_on_the_rest(self):
        order = self._order(qty=1)
        keep = order.lines
        removed = self.env["pos.order.line"].create(
            {
                "order_id": order.id,
                "product_id": self.product.id,
                "qty": 1,
                "price_unit": 10.0,
                "price_subtotal": 10.0,
                "price_subtotal_incl": 10.0,
            }
        )
        removed.with_context(
            lr_skip_capacity_check=_LR_SKIP_CAPACITY
        ).unlink()
        self.assertEqual(keep.lr_kds_event, "partial_cancel")

    def test_cancelled_order_marks_comandas_and_kitchen_confirms(self):
        order = self._order(qty=1)
        line = order.lines
        order.with_context(
            lr_skip_capacity_check=_LR_SKIP_CAPACITY
        ).write({"state": "cancel"})
        self.assertEqual(line.lr_kds_event, "cancel")
        self.assertFalse(line.lr_kds_confirmed_at)
        line.kds_set_state("done")
        self.assertTrue(line.lr_kds_confirmed_at)

    def test_board_keeps_the_event_of_the_line(self):
        order = self._order(qty=1)
        order.lines.with_context(
            lr_kds_internal=_LR_KDS_INTERNAL,
            lr_skip_capacity_check=_LR_SKIP_CAPACITY,
        ).write({"lr_kds_event": "modified"})
        self.assertIn(order.lines, self.env["pos.order.line"]._kds_board_lines("bar"))
        self.assertEqual(order.lines.lr_kds_event, "modified")
