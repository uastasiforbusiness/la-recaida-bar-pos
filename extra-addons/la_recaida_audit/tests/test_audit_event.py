from unittest import SkipTest

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestAuditEvent(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Event = cls.env["lr.audit.event"]
        cls.employee = cls.env["hr.employee"].create({"name": "Mesero QA"})
        cls.approver = cls.env["hr.employee"].create({"name": "Encargado QA"})

    def _event(self, **vals):
        return self.Event._lr_log("void", reason_note="prueba QA", **vals)

    def test_event_is_created_with_sequence_and_retention(self):
        if self.Event.search_count([("company_id", "=", self.env.company.id)]):
            raise SkipTest("La verificación de génesis requiere una BD recién creada")
        event = self._event()
        self.assertTrue(event)
        self.assertTrue(event.name)
        self.assertEqual(event.severity, "info")
        self.assertTrue(event.retention_until)
        self.assertEqual(event.hash_prev, "0" * 64)
        self.assertEqual(len(event.hash_self), 64)

    def test_a_plain_user_cannot_create_an_event(self):
        user = self.env["res.users"].create(
            {"name": "QA sin permisos", "login": "qa_no_audit_event"}
        )
        kind = self.env["lr.audit.kind"].search([], limit=1)
        with self.assertRaises(AccessError):
            self.env["lr.audit.event"].with_user(user).create({"kind_id": kind.id})

    def test_cannot_be_edited_even_with_sudo(self):
        event = self._event()
        with self.assertRaises(AccessError):
            event.sudo().write({"reason_note": "cambiado"})
        with self.assertRaises(AccessError):
            event.sudo().unlink()

    def test_unknown_kind_does_not_block_the_caller(self):
        self.assertFalse(self.Event._lr_log("kind_that_does_not_exist"))

    def test_hash_chain_is_continuous(self):
        events = self.Event.browse()
        for _index in range(6):
            events |= self._event()
        previous = self.Event.browse()
        for event in events.sorted("id"):
            if previous:
                self.assertEqual(event.hash_prev, previous.hash_self)
            previous = event
        result = self.Event._lr_verify([("company_id", "=", self.env.company.id)])
        self.assertTrue(result["ok"])
        self.assertEqual(result["head_hash"], previous.hash_self)

    def test_verification_detects_a_missing_event(self):
        self._event()
        gap = self._event()
        self._event()
        result = self.Event._lr_verify(
            [("company_id", "=", self.env.company.id), ("id", "!=", gap.id)]
        )
        self.assertFalse(result["ok"])
        self.assertTrue(result["first_bad_id"])

    def test_a_partial_range_verifies_without_the_genesis(self):
        first = self._event()
        second = self._event()
        result = self.Event._lr_verify(
            [("company_id", "=", self.env.company.id), ("id", ">", first.id)]
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["head_hash"], second.hash_self)

    def test_self_approval_is_flagged(self):
        event = self.Event._lr_log(
            "void_after_payment",
            employee_id=self.employee.id,
            approver_id=self.employee.id,
            reason_note="sin segundo encargado",
        )
        self.assertTrue(event.missing_approver)
        self.assertFalse(event.is_compliant)

    def test_distinct_approver_is_compliant(self):
        event = self.Event._lr_log(
            "void_after_payment",
            employee_id=self.employee.id,
            approver_id=self.approver.id,
            reason_note="autorizado",
        )
        self.assertFalse(event.missing_approver)
        self.assertTrue(event.is_compliant)

    def test_operation_log_is_mirrored_as_an_event(self):
        operation = self.env["lr.pos.operation"].log(
            "void",
            requester_id=self.employee.id,
            approver_id=self.approver.id,
            reason="error de captura",
        )
        event = self.Event.search(
            [
                ("kind_id.code", "=", "void"),
                ("employee_id", "=", self.employee.id),
            ],
            limit=1,
        )
        self.assertTrue(event)
        self.assertEqual(event.user_id, operation.user_id)

    def test_retention_below_five_years_is_rejected(self):
        config = self.env["pos.config"].search([], limit=1)
        if not config:
            self.skipTest("Sin punto de venta configurado en esta base")
        with self.assertRaises(ValidationError):
            config.write({"lr_audit_retention_years": 3})
