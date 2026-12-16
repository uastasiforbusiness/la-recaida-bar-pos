from odoo.exceptions import UserError
from odoo.tests import HttpCase, tagged


@tagged("post_install", "-at_install")
class TestPosKiosk(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.terminal = (
            cls.env["res.users"]
            .sudo()
            .with_context(active_test=False)
            .search([("login", "=", "pos_terminal")], limit=1)
        )
        cls.admin = (
            cls.env["res.users"]
            .sudo()
            .with_context(active_test=False)
            .search([("login", "=", "admin")], limit=1)
        )

    def setUp(self):
        super().setUp()
        if not self.terminal:
            self.skipTest("Falta la cuenta pos_terminal")

    def test_terminal_user_has_only_pos_user_groups(self):
        self.assertTrue(self.terminal)
        self.assertTrue(self.terminal.active)
        self.assertTrue(self.terminal.has_group("point_of_sale.group_pos_user"))
        self.assertFalse(
            self.terminal.has_group("point_of_sale.group_pos_manager")
        )
        self.assertFalse(
            self.terminal.has_group(
                "la_recaida_pos_config.group_lr_config_manager"
            )
        )

    def test_only_admin_and_pos_terminal_are_active(self):
        active = (
            self.env["res.users"]
            .sudo()
            .search([("active", "=", True), ("share", "=", False)])
        )
        self.assertEqual(set(active.mapped("login")), {"admin", "pos_terminal"})

    def test_password_change_blocked_without_owner_flag(self):
        with self.assertRaises(UserError):
            self.terminal.sudo()._change_password("otra-clave")
        with self.assertRaises(UserError):
            self.terminal.sudo().write({"password": "otra-clave"})
        if self.admin:
            with self.assertRaises(UserError):
                self.admin.sudo()._change_password("otra-clave")

    def test_password_change_allowed_with_owner_flag(self):
        self.terminal.sudo().with_context(
            lr_allow_password_change=True
        )._change_password("clave-temporal")
        auth = self.env["res.users"].sudo().authenticate(
            {
                "login": self.terminal.login,
                "password": "clave-temporal",
                "type": "password",
            },
            {"interactive": True},
        )
        self.assertEqual(auth["uid"], self.terminal.id)

    def test_pos_route_auto_logs_terminal(self):
        self.authenticate(None, None)
        response = self.url_open("/pos/ui/2", allow_redirects=False)
        self.assertEqual(response.status_code, 200)
        self.assertIn("session_id", response.cookies)
        self.assertIn("point_of_sale", response.text)

    def test_root_redirects_to_pos(self):
        self.authenticate(None, None)
        response = self.url_open("/", allow_redirects=False)
        self.assertEqual(response.status_code, 303)
        self.assertTrue(response.headers["Location"].endswith("/pos/ui/2"))

    def test_terminal_blocked_from_backend(self):
        self.authenticate("pos_terminal", "x")
        self.assertEqual(
            self.url_open("/web", allow_redirects=False).status_code, 403
        )
        self.assertEqual(
            self.url_open("/odoo", allow_redirects=False).status_code, 403
        )
        self.assertEqual(
            self.url_open("/web/login", allow_redirects=False).status_code, 200
        )

    def test_admin_session_not_replaced(self):
        self.authenticate("admin", "admin")
        self.url_open("/pos/ui/2", allow_redirects=False)
        self.assertEqual(
            self.url_open("/web", allow_redirects=False).status_code, 200
        )
