from unittest import mock

from odoo import fields
from odoo.exceptions import AccessError, LockError, UserError
from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.tests import new_test_user, tagged


@tagged("post_install", "-at_install")
class TestTableState(CommonPosTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.pos_config_usd
        # El salón se asigna antes de abrir sesión: pos_restaurant no permite
        # tocar floor_ids con una sesión abierta.
        cls.floor = cls.env["restaurant.floor"].create({"name": "QA estados"})
        cls.table = cls.env["restaurant.table"].create(
            {"floor_id": cls.floor.id, "table_number": 901, "seats": 4}
        )
        cls.config.floor_ids = [(4, cls.floor.id)]
        if not cls.config.current_session_id:
            cls.config.open_ui()
        cls.session = cls.config.current_session_id
        cls.session.set_opening_control(0, None)
        cls.cashier = new_test_user(
            cls.env,
            login="lr_cashier_state",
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
                "amount_total": 0,
                "amount_paid": 0,
                "amount_return": 0,
            }
        )

    def _set_state(self, state, reason=False, user=None):
        config = self.config.with_user(user) if user else self.config
        return config.lr_table_set_state(
            self.config.id, self.table.id, state, reason
        )

    def _last_operation(self, operation_type):
        return self.env["lr.pos.operation"].search(
            [("operation_type", "=", operation_type), ("table_id", "=", self.table.id)],
            order="id desc",
            limit=1,
        )

    def test_check_requested_requires_open_order(self):
        with self.assertRaises(UserError):
            self._set_state("check_requested")
        self._order()
        self._set_state("check_requested")
        self.assertEqual(self.table.lr_floor_state, "check_requested")
        self.assertEqual(self.table.lr_floor_state_user_id, self.env.user)
        self.assertTrue(self.table.lr_floor_state_since)
        operation = self._last_operation("table_check_requested")
        self.assertTrue(operation)
        self.assertEqual(operation.user_id, self.env.user)
        self.assertIn("Mesa 901", operation.payload)

    def test_blocked_requires_manager(self):
        with self.assertRaises(AccessError):
            self._set_state("blocked", user=self.cashier)
        self.assertFalse(self.table.lr_floor_state)
        self._set_state("blocked", reason="Pata rota")
        self.assertEqual(self.table.lr_floor_state, "blocked")
        self.assertEqual(self.table.lr_floor_state_note, "Pata rota")
        self.assertTrue(self._last_operation("table_blocked"))

    def test_clearing_blocked_requires_manager(self):
        self._set_state("blocked")
        with self.assertRaises(AccessError):
            self._set_state(False, user=self.cashier)
        self.assertEqual(self.table.lr_floor_state, "blocked")
        self._set_state(False)
        self.assertFalse(self.table.lr_floor_state)
        self.assertFalse(self.table.lr_floor_state_user_id)
        self.assertTrue(self._last_operation("table_state_clear"))

    def test_cleaning_requires_no_open_order(self):
        order = self._order()
        with self.assertRaises(UserError):
            self._set_state("cleaning")
        order.write({"state": "paid"})
        self._set_state("cleaning")
        self.assertEqual(self.table.lr_floor_state, "cleaning")
        self.assertTrue(self._last_operation("table_cleaning"))

    def test_payment_clears_check_requested(self):
        order = self._order()
        self._set_state("check_requested")
        order.write({"state": "paid"})
        self.assertFalse(self.table.lr_floor_state)
        self.assertTrue(self._last_operation("table_state_clear"))

    def test_check_requested_survives_other_open_checks(self):
        first = self._order()
        self._order()
        self._set_state("check_requested")
        first.write({"state": "paid"})
        self.assertEqual(self.table.lr_floor_state, "check_requested")

    def test_invalid_state_rejected(self):
        with self.assertRaises(UserError):
            self._set_state("inventado")

    def test_blocked_table_rejects_reservations(self):
        self._set_state("blocked")
        with self.assertRaises(UserError):
            self.config.lr_reservation_create(
                self.config.id,
                self.table.id,
                {
                    "partner_name": "Bloqueada",
                    "party_size": 2,
                    "start_at": fields.Datetime.now().strftime("%Y-%m-%dT%H:%M"),
                    "duration": 60,
                },
            )

    def test_lock_retries_and_logs_once(self):
        with mock.patch.object(
            type(self.table),
            "lock_for_update",
            side_effect=[LockError("ocupada"), True],
        ):
            self._set_state("cleaning")
        self.assertEqual(self.table.lr_floor_state, "cleaning")
        ops = self.env["lr.pos.operation"].search(
            [
                ("operation_type", "=", "table_cleaning"),
                ("table_id", "=", self.table.id),
            ]
        )
        self.assertEqual(len(ops), 1)
        # Repetir el mismo estado es idempotente: no duplica el evento.
        self._set_state("cleaning")
        self.assertEqual(
            self.env["lr.pos.operation"].search_count(
                [
                    ("operation_type", "=", "table_cleaning"),
                    ("table_id", "=", self.table.id),
                ]
            ),
            1,
        )

    def test_lock_exhausted_raises_clear_user_error(self):
        with mock.patch.object(
            type(self.table),
            "lock_for_update",
            side_effect=LockError("ocupada"),
        ):
            with self.assertRaises(UserError):
                self._set_state("cleaning")
        self.assertFalse(self.table.lr_floor_state)

    def test_state_is_exposed_to_pos(self):
        self._order()
        self._set_state("check_requested")
        data = self.config.lr_reservations_data(self.config.id)
        row = next(item for item in data["tables"] if item["id"] == self.table.id)
        self.assertEqual(row["floor_state"], "check_requested")
        self.assertIn("lr_floor_state", self.env["restaurant.table"]._load_pos_data_fields(self.config))
        # pos.config carga todos sus campos (lista vacía): el read debe traer
        # tanto el campo propio como los que el core espera del config.
        config_data = self.env["pos.config"]._load_pos_data_read(self.config, self.config)
        self.assertIn("lr_can_manage_tables", config_data[0])
        self.assertIn("use_pricelist", config_data[0])
