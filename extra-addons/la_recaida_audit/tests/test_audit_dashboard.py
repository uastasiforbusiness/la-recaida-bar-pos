from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestAuditDashboard(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.viewer = cls.env["res.users"].create(
            {
                "name": "Encargado dashboard",
                "login": "qa_dashboard_viewer",
                "group_ids": [
                    (4, cls.env.ref("base.group_user").id),
                    (4, cls.env.ref("la_recaida_audit.group_lr_audit_viewer").id),
                ],
            }
        )
        cls.manager = cls.env["res.users"].create(
            {
                "name": "Dueño dashboard",
                "login": "qa_dashboard_manager",
                "group_ids": [
                    (4, cls.env.ref("base.group_user").id),
                    (4, cls.env.ref("la_recaida_audit.group_lr_audit_manager").id),
                ],
            }
        )
        cls.outsider = cls.env["res.users"].create(
            {
                "name": "Sin auditoría dashboard",
                "login": "qa_dashboard_outsider",
                "group_ids": [(4, cls.env.ref("base.group_user").id)],
            }
        )

    def test_manager_sees_the_owner_dashboard(self):
        data = (
            self.env["lr.audit.dashboard"]
            .with_user(self.manager)
            .lr_dashboard("owner", "month")
        )
        self.assertEqual(data["role"], "owner")
        self.assertIn("kpis", data)
        self.assertIn("top_kinds", data)

    def test_viewer_gets_the_manager_dashboard_and_not_the_owner_one(self):
        data = (
            self.env["lr.audit.dashboard"]
            .with_user(self.viewer)
            .lr_dashboard("owner", "today")
        )
        self.assertEqual(data["role"], "manager")
        self.assertEqual(data["period"], "today")
        with self.assertRaises(AccessError):
            self.env["lr.audit.dashboard"].with_user(self.outsider).lr_dashboard(
                "manager"
            )
