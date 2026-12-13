from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestAuditReport(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.today = fields.Date.context_today(cls.env.user)
        cls.employee = cls.env["hr.employee"].create({"name": "Mesero QA"})

    def _report(self):
        return self.env["lr.audit.report"].create(
            {"date_from": self.today, "date_to": self.today}
        )

    def test_empty_period_returns_zeroed_totals(self):
        report = self.env["lr.audit.report"].create(
            {"date_from": "2000-01-01", "date_to": "2000-01-01"}
        )
        data = report._lr_data()
        self.assertEqual(data["totals"]["sales"], 0.0)
        self.assertEqual(data["totals"]["voids_count"], 0)
        self.assertEqual(data["rows"], [])

    def test_events_are_aggregated_by_employee(self):
        self.env["lr.audit.event"]._lr_log(
            "void",
            employee_id=self.employee.id,
            reason_note="error de captura",
            amount=120.0,
        )
        data = self._report()._lr_data()
        row = next(
            row for row in data["rows"] if row["employee_id"] == self.employee.id
        )
        self.assertEqual(row["voids_count"], 1)
        self.assertEqual(row["voids_amount"], 120.0)

    def test_panel_is_read_only_and_scoped_to_the_pos(self):
        config = self.env["pos.config"].search([], limit=1)
        if not config:
            self.skipTest("Sin punto de venta configurado en esta base")
        self.env["lr.audit.event"]._lr_log(
            "void",
            config_id=config.id,
            employee_id=self.employee.id,
            reason_note="error de captura",
            amount=50.0,
        )
        data = config.lr_audit_panel(config.id, "today")
        self.assertTrue(data["can_view"])
        self.assertGreaterEqual(data["kpis"]["events"], 1)
        self.assertGreaterEqual(data["kpis"]["voids_amount"], 50.0)
        self.assertTrue(data["events"])
        self.assertIn("currency", data)

    def test_panel_rejects_a_user_without_the_audit_group(self):
        config = self.env["pos.config"].search([], limit=1)
        if not config:
            self.skipTest("Sin punto de venta configurado en esta base")
        user = self.env["res.users"].create(
            {"name": "QA sin auditoría", "login": "qa_no_audit"}
        )
        with self.assertRaises(AccessError):
            config.with_user(user).lr_audit_panel(config.id, "today")

    def test_csv_export_is_downloadable(self):
        self.env["lr.audit.event"]._lr_log(
            "void", employee_id=self.employee.id, reason_note="error de captura"
        )
        report = self._report()
        action = report.action_export_csv()
        self.assertEqual(action["type"], "ir.actions.act_url")
        self.assertIn("csv_file", action["url"])
        self.assertTrue(report.csv_file)
