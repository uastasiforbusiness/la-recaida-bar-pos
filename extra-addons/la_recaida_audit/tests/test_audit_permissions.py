from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestAuditPermissions(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        journal = cls.env["account.journal"].search(
            [("company_id", "=", cls.company.id), ("type", "=", "sale")], limit=1
        )
        if not journal:
            journal = cls.env["account.journal"].create(
                {
                    "name": "Audit Perm Ventas",
                    "code": "AUDPERM",
                    "type": "sale",
                    "company_id": cls.company.id,
                }
            )
        cls.config = cls.env["pos.config"].create(
            {
                "name": "Audit Perm POS",
                "closing_journal_id": journal.id,
            }
        )
        cls.config_other = cls.env["pos.config"].create(
            {
                "name": "Audit Perm Otro POS",
                "closing_journal_id": journal.id,
            }
        )
        common = {
            "company_id": cls.company.id,
            "company_ids": [(6, 0, [cls.company.id])],
        }
        cls.cashier_user = new_test_user(
            cls.env,
            login="qa_auditperm_cashier",
            groups="base.group_user,point_of_sale.group_pos_user",
            **common,
        )
        cls.viewer = new_test_user(
            cls.env,
            login="qa_auditperm_viewer",
            groups="base.group_user,la_recaida_audit.group_lr_audit_viewer",
            **common,
        )
        cls.owner = new_test_user(
            cls.env,
            login="qa_auditperm_owner",
            groups="base.group_user,la_recaida_audit.group_lr_audit_manager",
            **common,
        )
        cls.external = new_test_user(
            cls.env,
            login="qa_auditperm_external",
            groups="base.group_user,la_recaida_audit.group_lr_audit_external",
            **common,
        )
        cls.viewer_employee = cls.env["hr.employee"].create(
            {"name": "Encargado Auditoria", "user_id": cls.viewer.id}
        )
        cls.config.write({"cashier_employee_ids": [(4, cls.viewer_employee.id)]})

    def _report(self, user, **vals):
        today = fields.Date.context_today(self.env.user)
        values = {"date_from": today, "date_to": today}
        values.update(vals)
        return self.env["lr.audit.report"].with_user(user).create(values)

    def test_cashier_has_no_audit_group_nor_panel(self):
        self.assertFalse(
            self.cashier_user.has_group("la_recaida_audit.group_lr_audit_viewer")
        )
        with self.assertRaises(AccessError):
            self.config.with_user(self.cashier_user).lr_audit_panel(
                self.config.id, "today"
            )

    def test_viewer_report_requires_a_pos(self):
        with self.assertRaises(AccessError):
            self._report(self.viewer)
        report = self._report(self.viewer, config_id=self.config.id)
        self.assertTrue(report)

    def test_company_mismatch_is_rejected(self):
        other_company = self.env["res.company"].create(
            {"name": "Auditoria Otra Compania"}
        )
        with self.assertRaises(AccessError):
            self._report(self.owner, company_id=other_company.id)
        with self.assertRaises(AccessError):
            self._report(
                self.owner,
                company_id=other_company.id,
                config_id=self.config.id,
            )

    def test_external_cannot_create_report(self):
        with self.assertRaises(AccessError):
            self._report(self.external, config_id=self.config.id)

    def test_owner_can_create_company_wide_report(self):
        report = self._report(self.owner)
        self.assertTrue(report)

    def test_viewer_cannot_report_other_pos(self):
        report = self._report(self.viewer, config_id=self.config.id)
        self.assertTrue(report)
        with self.assertRaises(AccessError):
            self._report(self.viewer, config_id=self.config_other.id)
        with self.assertRaises(AccessError):
            self.config_other.with_user(self.viewer).lr_audit_panel(
                self.config_other.id, "today"
            )
        panel = self.config.with_user(self.viewer).lr_audit_panel(
            self.config.id, "today"
        )
        self.assertTrue(panel["can_view"])

    def test_viewer_dashboard_is_scoped_to_own_pos(self):
        Event = self.env["lr.audit.event"]
        Event._lr_log("void", config_id=self.config.id, amount=10.0, reason_note="qa")
        Event._lr_log(
            "void", config_id=self.config_other.id, amount=50.0, reason_note="qa"
        )
        data = (
            self.env["lr.audit.dashboard"]
            .with_user(self.viewer)
            .lr_dashboard("manager", "today")
        )
        self.assertEqual(data["role"], "manager")
        self.assertEqual(data["kpis"]["voids_amount"], 10.0)
        self.assertEqual(data["kpis"]["voids_count"], 1)

    def test_pos_manager_does_not_inherit_audit_viewer(self):
        manager_group = self.env.ref("point_of_sale.group_pos_manager")
        self.assertNotIn(
            self.env.ref("la_recaida_audit.group_lr_audit_viewer"),
            manager_group.implied_ids,
        )

    def test_system_manager_inherits_audit_manager(self):
        system_group = self.env.ref("base.group_system")
        self.assertIn(
            self.env.ref("la_recaida_audit.group_lr_audit_manager"),
            system_group.implied_ids,
        )
