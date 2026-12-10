import unittest
from datetime import datetime, timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.tests import TransactionCase, new_test_user, tagged


class TestReservation(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.env["pos.config"].search(
            [("floor_ids", "!=", False)], limit=1
        )
        if not cls.config:
            raise unittest.SkipTest("No POS config with floors")
            return
        tables = cls.config.floor_ids.table_ids
        cls.table = next(
            (
                table
                for table in tables
                if not cls.env["pos.order"].search_count(
                    [("table_id", "=", table.id), ("state", "=", "draft")]
                )
            ),
            cls.env["restaurant.table"],
        )
        if not cls.table:
            raise unittest.SkipTest("No table")
            return
        cls.cashier = new_test_user(
            cls.env,
            login="lr_cashier_ops",
            groups="base.group_user,point_of_sale.group_pos_user",
            company_id=cls.config.company_id.id,
            company_ids=[(6, 0, [cls.config.company_id.id])],
        )

    def _start(self):
        local = fields.Datetime.context_timestamp(self.table, fields.Datetime.now())
        return local.strftime("%Y-%m-%dT%H:%M")

    def test_reservation_create_and_cancel(self):
        rid = self.config.lr_reservation_create(
            self.config.id,
            self.table.id,
            {
                "partner_name": "Prueba",
                "party_size": 4,
                "start_at": self._start(),
                "duration": 60,
            },
        )
        reservation = self.env["lr.table.reservation"].browse(rid)
        self.assertEqual(reservation.state, "reserved")
        self.assertEqual(self.table.lr_reservation_state, "reserved")
        self.assertIn("Prueba", self.table.lr_reservation_label)
        self.config.lr_reservation_cancel(self.config.id, rid)
        self.assertEqual(reservation.state, "cancelled")

    def test_overlap_rejected(self):
        start = self._start()
        self.config.lr_reservation_create(
            self.config.id,
            self.table.id,
            {"partner_name": "A", "party_size": 2, "start_at": start, "duration": 60},
        )
        with self.assertRaises(ValidationError):
            self.config.lr_reservation_create(
                self.config.id,
                self.table.id,
                {"partner_name": "B", "party_size": 2, "start_at": start, "duration": 60},
            )
        self.assertEqual(
            self.env["lr.table.reservation"].search_count(
                [("table_id", "=", self.table.id), ("state", "=", "reserved")]
            ),
            1,
        )

    def test_cashier_cannot_reserve(self):
        with self.assertRaises(AccessError):
            self.config.with_user(self.cashier).lr_reservation_create(
                self.config.id,
                self.table.id,
                {
                    "partner_name": "Cashier",
                    "party_size": 2,
                    "start_at": self._start(),
                    "duration": 60,
                },
            )

    def test_parse_start_explicit_z_is_utc(self):
        parsed = self.config._lr_reservation_parse_start("2026-12-08T10:00:00Z")
        self.assertEqual(parsed, datetime(2026, 12, 8, 10, 0))
        self.assertIsNone(parsed.tzinfo)

    def test_parse_start_nonzero_offset_converted(self):
        parsed = self.config._lr_reservation_parse_start("2026-12-08T10:00:00+02:00")
        self.assertEqual(parsed, datetime(2026, 12, 8, 8, 0))

    def test_parse_start_offset_same_as_user_tz(self):
        tokyo_user = new_test_user(
            self.env, login="lr_tokyo_parse", tz="Asia/Tokyo"
        )
        parsed = self.config.with_user(tokyo_user)._lr_reservation_parse_start(
            "2026-12-08T10:00:00+09:00"
        )
        self.assertEqual(parsed, datetime(2026, 12, 8, 1, 0))

    def test_parse_start_naive_uses_user_tz(self):
        tokyo_user = new_test_user(
            self.env, login="lr_tokyo_naive", tz="Asia/Tokyo"
        )
        parsed = self.config.with_user(tokyo_user)._lr_reservation_parse_start(
            "2026-12-08 10:00"
        )
        self.assertEqual(parsed, datetime(2026, 12, 8, 1, 0))

    def test_reservation_create_rejects_bad_inputs(self):
        base = {"partner_name": "X", "party_size": 2, "start_at": self._start(), "duration": 60}
        with self.assertRaises(UserError):
            self.config.lr_reservation_create(self.config.id, self.table.id, "no-dict")
        with self.assertRaises(UserError):
            self.config.lr_reservation_create(self.config.id, "abc", base)
        with self.assertRaises(UserError):
            self.config.lr_reservation_create(self.config.id, self.table.id, {**base, "party_size": 0})
        with self.assertRaises(UserError):
            self.config.lr_reservation_create(self.config.id, self.table.id, {**base, "party_size": 2.5})
        with self.assertRaises(UserError):
            self.config.lr_reservation_create(self.config.id, self.table.id, {**base, "party_size": float("inf")})
        with self.assertRaises(UserError):
            self.config.lr_reservation_create(self.config.id, self.table.id, {**base, "duration": 5})
        with self.assertRaises(UserError):
            self.config.lr_reservation_create(self.config.id, self.table.id, {**base, "duration": 721})
        with self.assertRaises(UserError):
            self.config.lr_reservation_create(self.config.id, self.table.id, {**base, "duration": float("nan")})
        self.assertEqual(
            self.env["lr.table.reservation"].search_count(
                [("table_id", "=", self.table.id), ("state", "in", ("reserved", "seated"))]
            ),
            0,
        )

    def test_reservation_cancel_and_no_show_reject_bad_ids(self):
        with self.assertRaises(UserError):
            self.config.lr_reservation_cancel(self.config.id, "no-sirvo")
        with self.assertRaises(UserError):
            self.config.lr_reservation_cancel(self.config.id, 0)
        with self.assertRaises(UserError):
            self.config.lr_reservation_no_show(self.config.id, -1)

    def test_parse_start_invalid_string(self):
        with self.assertRaises(UserError):
            self.config._lr_reservation_parse_start("no-es-fecha")

    def test_parse_start_default_now(self):
        with self.mock_datetime_and_now("2026-12-08 15:00:00"):
            parsed = self.config._lr_reservation_parse_start(False)
        self.assertEqual(parsed, datetime(2026, 12, 8, 15, 0))


@tagged("post_install", "-at_install")
class TestReservationSeat(CommonPosTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.pos_config_usd
        if not cls.config.current_session_id:
            cls.config.open_ui()
        cls.session = cls.config.current_session_id
        cls.session.set_opening_control(0, None)
        cls.floor = cls.env["restaurant.floor"].create({"name": "QA"})
        cls.table = cls.env["restaurant.table"].create(
            {"floor_id": cls.floor.id, "table_number": 900, "seats": 4}
        )
        cls.cashier = new_test_user(
            cls.env,
            login="lr_cashier_seat",
            groups="base.group_user,point_of_sale.group_pos_user",
            company_id=cls.config.company_id.id,
            company_ids=[(6, 0, [cls.config.company_id.id])],
        )

    def _reservation(self, start_at):
        return self.env["lr.table.reservation"].create(
            {
                "table_id": self.table.id,
                "partner_name": "QA",
                "party_size": 3,
                "start_at": start_at,
                "end_at": start_at + timedelta(hours=1),
                "company_id": self.config.company_id.id,
            }
        )

    def _order_as_cashier(self):
        return (
            self.env["pos.order"]
            .with_user(self.cashier)
            .create(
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
        )

    def test_cashier_sync_seats_current_reservation(self):
        reservation = self._reservation(fields.Datetime.now())
        self.env.invalidate_all()
        order = self._order_as_cashier()
        self.assertEqual(reservation.state, "seated")
        self.assertEqual(reservation.order_id, order)
        self.assertEqual(order.customer_count, 3)

    def test_future_reservation_stays_reserved(self):
        reservation = self._reservation(fields.Datetime.now() + timedelta(days=3))
        self.env.invalidate_all()
        self._order_as_cashier()
        self.assertEqual(reservation.state, "reserved")
        self.assertFalse(reservation.order_id)

    def test_reservation_hours_later_not_seated(self):
        reservation = self._reservation(fields.Datetime.now() + timedelta(hours=5))
        self.env.invalidate_all()
        self.assertFalse(self.table.lr_reservation_state)
        self._order_as_cashier()
        self.assertEqual(reservation.state, "reserved")
        self.assertFalse(reservation.order_id)

    def test_reservation_within_window_is_seated(self):
        reservation = self._reservation(fields.Datetime.now() + timedelta(minutes=30))
        self.env.invalidate_all()
        self.assertEqual(self.table.lr_reservation_state, "reserved")
        order = self._order_as_cashier()
        self.assertEqual(reservation.state, "seated")
        self.assertEqual(reservation.order_id, order)

    def test_past_reservation_not_marked(self):
        reservation = self._reservation(fields.Datetime.now() - timedelta(hours=2))
        self.env.invalidate_all()
        self.assertFalse(self.table.lr_reservation_state)
        self.assertFalse(self.table.lr_reservation_label)
        self.assertEqual(reservation.state, "reserved")
