from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestAuditReview(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        journal = cls.env["account.journal"].search(
            [
                ("type", "=", "sale"),
                ("company_id", "=", cls.env.company.id),
            ],
            limit=1,
        )
        cls.config = cls.env["pos.config"].create(
            {
                "name": "Auditoría QA",
                "company_id": cls.env.company.id,
                "closing_journal_id": journal.id if journal else False,
            }
        )
        cls.employee = cls.env["hr.employee"].create({"name": "Mesero revisión"})

    def _event(self, when=None, amount=80.0):
        return self.env["lr.audit.event"]._lr_log(
            "void_after_payment",
            config_id=self.config.id,
            employee_id=self.employee.id,
            reason_note="error de captura",
            amount=amount,
            occurred_at=when or fields.Datetime.now(),
        )

    def _review(self, date=None):
        return self.env["lr.audit.review"].create(
            {
                "date": date or fields.Date.context_today(self.env.user),
                "config_id": self.config.id,
            }
        )

    def test_checklist_gathers_exceptions_and_requires_handling(self):
        event = self._event()
        review = self._review()
        review.action_load_exceptions()
        self.assertIn(event, review.line_ids.event_id)
        self.assertGreaterEqual(review.pending_count, 1)
        with self.assertRaises(UserError):
            review.action_confirm()
        review.line_ids.write({"handled": True})
        review.action_confirm()
        self.assertEqual(review.state, "done")
        self.assertTrue(review.reviewed_at)

    def test_viewer_cannot_modify_review(self):
        viewer = new_test_user(
            self.env,
            login="qa_audit_viewer",
            groups="la_recaida_audit.group_lr_audit_viewer",
        )
        review = self._review()
        with self.assertRaises(AccessError):
            review.with_user(viewer).write({"note": "cambio"})

    def test_a_note_justifies_an_unmarked_item(self):
        self._event()
        review = self._review()
        review.action_load_exceptions()
        review.line_ids[0].note = "Se habló con el mesero; queda documentado."
        review.action_confirm()
        self.assertEqual(review.state, "done")

    def test_cron_creates_one_review_without_duplicates(self):
        self.config.lr_audit_review_required = True
        yesterday = fields.Date.context_today(self.env.user) - timedelta(days=1)
        event = self._event(
            when=fields.Datetime.to_datetime(yesterday) + timedelta(hours=20)
        )
        self.env["lr.audit.review"]._cron_generate_reviews()
        self.env["lr.audit.review"]._cron_generate_reviews()
        reviews = self.env["lr.audit.review"].search(
            [("config_id", "=", self.config.id), ("date", "=", yesterday)]
        )
        self.assertEqual(len(reviews), 1)
        self.assertIn(event, reviews.line_ids.event_id)
