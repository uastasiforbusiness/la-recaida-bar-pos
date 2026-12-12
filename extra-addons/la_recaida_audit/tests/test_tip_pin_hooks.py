from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestTipPinHooks(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Event = cls.env["lr.audit.event"]
        cls.config = cls.env["pos.config"].search([], limit=1)

    def test_tip_and_pin_kinds_are_seeded(self):
        self.assertTrue(self.Event.search_kind("tip_edited"))
        self.assertTrue(self.Event.search_kind("tip_removed"))
        self.assertTrue(self.Event.search_kind("pin_failed"))

    def test_wrong_pin_in_the_pos_is_recorded(self):
        if not self.config:
            self.skipTest("Sin punto de venta configurado en esta base")
        before = self.Event.search_count([("kind_id.code", "=", "pin_failed")])
        self.assertTrue(self.config.lr_audit_report_pin_failure(self.config.id))
        after = self.Event.search_count([("kind_id.code", "=", "pin_failed")])
        self.assertEqual(after, before + 1)
        event = self.Event.search(
            [("kind_id.code", "=", "pin_failed")], order="id desc", limit=1
        )
        self.assertEqual(event.config_id, self.config)
        self.assertEqual(event.origin, "pos")
        self.assertFalse(event.reason_note and "hash" in event.reason_note.lower())

    def test_wrong_approval_pin_is_recorded_server_side(self):
        if not self.config:
            self.skipTest("Sin punto de venta configurado en esta base")
        approver = self.env["hr.employee"]._lr_approver_from_pin(
            "0" * 40, "lr_can_close_session", self.config
        )
        self.assertFalse(approver)
        event = self.Event.search(
            [("kind_id.code", "=", "pin_failed")], order="id desc", limit=1
        )
        self.assertTrue(event)
        self.assertEqual(event.config_id, self.config)

    def test_reporting_a_pin_failure_does_not_require_a_valid_pos(self):
        if not self.config:
            self.skipTest("Sin punto de venta configurado en esta base")
        self.assertFalse(self.config.lr_audit_report_pin_failure(0))
