from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user


class TestReservation(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.env["pos.config"].search(
            [("floor_ids", "!=", False)], limit=1
        )
        if not cls.config:
            raise cls.skipTest("No POS config with floors")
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
            raise cls.skipTest("No table")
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
