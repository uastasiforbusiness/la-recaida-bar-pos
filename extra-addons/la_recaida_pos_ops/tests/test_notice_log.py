from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user


class TestNoticeLog(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cashier = new_test_user(
            cls.env,
            login="lr_cashier_notice",
            groups="base.group_user,point_of_sale.group_pos_user",
            company_id=cls.env.company.id,
            company_ids=[(6, 0, [cls.env.company.id])],
        )
        cls.manager = new_test_user(
            cls.env,
            login="lr_manager_notice",
            groups="base.group_user,point_of_sale.group_pos_manager",
            company_id=cls.env.company.id,
            company_ids=[(6, 0, [cls.env.company.id])],
        )

    def _log(self, **vals):
        payload = {
            "level": "error",
            "title": "No se pudo enviar la comanda",
            "message": "La impresora no respondio.",
            "hint": "Revisa la impresora y vuelve a enviar.",
            "technical": "OSError: timeout",
            "source": "pos",
            "screen": "FloorScreen",
        }
        payload.update(vals)
        return self.env["lr.pos.notice"].with_user(self.cashier).lr_log([payload])

    def test_log_attributes_notice_to_caller(self):
        admin = self.env.ref("base.user_admin")
        self.assertEqual(self._log(user_id=admin.id), 1)
        notice = self.env["lr.pos.notice"].search(
            [("user_id", "=", self.cashier.id)], limit=1
        )
        self.assertTrue(notice)
        self.assertEqual(notice.user_id, self.cashier)
        self.assertEqual(notice.company_id, self.env.company)
        self.assertEqual(notice.level, "error")
        self.assertEqual(notice.screen, "FloorScreen")

    def test_repeated_notice_is_counted_not_duplicated(self):
        self._log()
        self._log()
        notices = self.env["lr.pos.notice"].search(
            [("user_id", "=", self.cashier.id)]
        )
        self.assertEqual(len(notices), 1)
        self.assertEqual(notices.count, 2)

    def test_input_is_whitelisted_and_truncated(self):
        self.assertEqual(
            self._log(
                level="nope",
                title="T" * 200,
                message="M" * 3000,
                technical="X" * 9000,
            ),
            1,
        )
        notice = self.env["lr.pos.notice"].search(
            [("user_id", "=", self.cashier.id)], limit=1
        )
        self.assertEqual(notice.level, "error")
        self.assertEqual(len(notice.title), 140)
        self.assertEqual(len(notice.message), 2000)
        self.assertEqual(len(notice.technical), 4000)

    def test_malformed_batches_are_rejected_without_noise(self):
        notices = self.env["lr.pos.notice"].with_user(self.cashier)
        self.assertEqual(notices.lr_log([]), 0)
        with self.assertRaises(ValidationError):
            notices.lr_log("no-es-una-lista")
        self.assertEqual(notices.lr_log([None, {"title": ""}, {}]), 0)

    def test_only_managers_read_notices(self):
        self._log()
        with self.assertRaises(AccessError):
            self.env["lr.pos.notice"].with_user(self.cashier).search([])
        self.assertTrue(self.env["lr.pos.notice"].with_user(self.manager).search([]))

    def test_purge_respects_retention(self):
        with self.mock_datetime_and_now("2025-01-01 10:00:00"):
            self._log()
        notice = self.env["lr.pos.notice"].search(
            [("user_id", "=", self.cashier.id)], limit=1
        )
        self.env["ir.config_parameter"].sudo().set_int(
            "la_recaida_pos_ops.notice_retention_days", 90
        )
        self.assertEqual(self.env["lr.pos.notice"]._cron_purge_notices(), 1)
        self.assertFalse(notice.exists())
