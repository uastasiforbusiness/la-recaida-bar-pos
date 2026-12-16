from unittest import mock

from odoo.exceptions import AccessError, LockError, UserError
from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.tests import new_test_user, tagged


@tagged("post_install", "-at_install")
class TestAbandonedTable(CommonPosTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.pos_config_usd
        cls.floor = cls.env["restaurant.floor"].create({"name": "QA abandono"})
        cls.table = cls.env["restaurant.table"].create(
            {"floor_id": cls.floor.id, "table_number": 903, "seats": 4}
        )
        cls.config.floor_ids = [(4, cls.floor.id)]
        if not cls.config.current_session_id:
            cls.config.open_ui()
        cls.config.current_session_id.set_opening_control(0, None)
        cls.manager = new_test_user(
            cls.env,
            login="lr_walkout_manager",
            groups="base.group_user,point_of_sale.group_pos_manager",
            company_id=cls.config.company_id.id,
            company_ids=[(6, 0, [cls.config.company_id.id])],
        )
        cls.cashier = new_test_user(
            cls.env,
            login="lr_walkout_cashier",
            groups="base.group_user,point_of_sale.group_pos_user",
            company_id=cls.config.company_id.id,
            company_ids=[(6, 0, [cls.config.company_id.id])],
        )

    def _order(self):
        return self.env["pos.order"].create(
            {
                "company_id": self.config.company_id.id,
                "session_id": self.config.current_session_id.id,
                "table_id": self.table.id,
                "amount_tax": 0,
                "amount_total": 100,
                "amount_paid": 0,
                "amount_return": 0,
            }
        )

    def _mark(self, user=None):
        config = self.config.with_user(user) if user else self.config
        return config.lr_table_mark_abandoned(
            self.config.id, self.table.id, "Se fue sin pagar"
        )

    def test_walkout_cancels_checks_with_trace(self):
        order = self._order()
        self.assertTrue(self._mark(self.manager))
        self.assertTrue(order.lr_abandoned)
        self.assertEqual(order.lr_abandon_reason, "Se fue sin pagar")
        self.assertEqual(order.state, "cancel")
        self.assertEqual(self.table.lr_floor_state, "abandoned")
        self.assertEqual(self.table.lr_floor_state_note, "Se fue sin pagar")
        operation = self.env["lr.pos.operation"].search(
            [
                ("operation_type", "=", "table_abandoned"),
                ("table_id", "=", self.table.id),
            ]
        )
        self.assertTrue(operation)
        self.assertEqual(operation.source_order_id, order)
        self.assertEqual(operation.user_id, self.manager)
        # Nada se borró: la cuenta sigue existiendo para auditoría.
        self.assertTrue(order.exists())

    def test_abandoned_table_is_visible_in_floor_data(self):
        self._order()
        self._mark(self.manager)
        data = self.config.with_user(self.manager).lr_reservations_data(self.config.id)
        row = next(item for item in data["tables"] if item["id"] == self.table.id)
        self.assertEqual(row["floor_state"], "abandoned")

    def test_walkout_requires_a_manager(self):
        self._order()
        with self.assertRaises(AccessError):
            self._mark(self.cashier)

    def test_walkout_requires_open_checks(self):
        with self.assertRaises(UserError):
            self._mark(self.manager)

    def test_walkout_lock_retries_and_is_idempotent(self):
        order = self._order()
        with mock.patch.object(
            type(self.table),
            "lock_for_update",
            side_effect=[LockError("ocupada"), True],
        ):
            self.assertTrue(self._mark(self.manager))
        operations = self.env["lr.pos.operation"].search(
            [
                ("operation_type", "=", "table_abandoned"),
                ("table_id", "=", self.table.id),
            ]
        )
        self.assertEqual(len(operations), 1)
        self.assertEqual(operations.source_order_id, order)
        # Reintento tras el abandono: no duplica el evento ni falla.
        self.assertTrue(self._mark(self.manager))
        self.assertEqual(
            self.env["lr.pos.operation"].search_count(
                [
                    ("operation_type", "=", "table_abandoned"),
                    ("table_id", "=", self.table.id),
                ]
            ),
            1,
        )

    def test_abandoned_cannot_be_set_as_a_plain_state(self):
        self._order()
        with self.assertRaises(UserError):
            self.config.with_user(self.manager).lr_table_set_state(
                self.config.id, self.table.id, "abandoned"
            )
