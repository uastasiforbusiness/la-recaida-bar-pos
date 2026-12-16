from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestBlindCashClose(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        journal = cls.env["account.journal"].create(
            {
                "name": "Caja Blind",
                "code": "CBLD",
                "type": "cash",
                "company_id": cls.company.id,
            }
        )
        cls.cash_pm = cls.env["pos.payment.method"].create(
            {
                "name": "Efectivo Blind",
                "type": "cash",
                "journal_id": journal.id,
                "company_id": cls.company.id,
            }
        )
        cls.config = cls.env["pos.config"].create(
            {
                "name": "Blind POS",
                "closing_journal_id": journal.id,
                "module_pos_hr": True,
                "payment_method_ids": [(6, 0, [cls.cash_pm.id])],
            }
        )
        Employee = cls.env["hr.employee"].create
        cls.cashier = Employee({"name": "Cajero Blind"})
        cls.manager = Employee({"name": "Encargado Blind"})
        model = cls.env["hr.employee"]
        model.lr_pos_employee_save(
            cls.config.id, cls.cashier.id, {"name": cls.cashier.name, "role": "cashier"}
        )
        model.lr_pos_employee_save(
            cls.config.id, cls.manager.id, {"name": cls.manager.name, "role": "manager"}
        )
        cls.session = cls.env["pos.session"].create({"config_id": cls.config.id})
        cls.session.write(
            {
                "state": "opened",
                "employee_id": cls.cashier.id,
                "logged_employee_ids": [(6, 0, [cls.cashier.id, cls.manager.id])],
            }
        )
        for employee in (cls.cashier, cls.manager):
            cls.env["hr.attendance"].create({"employee_id": employee.id})

    def _data(self, employee):
        return self.session.with_context(
            current_cashier_id=employee.id
        ).get_closing_control_data()

    def test_cashier_receives_blind_payload(self):
        cash = self._data(self.cashier)["default_cash_details"]
        self.assertTrue(cash.get("blind"))
        self.assertNotIn("amount", cash)
        self.assertNotIn("opening", cash)
        self.assertNotIn("payment_amount", cash)
        # El id y los movimientos se conservan: la caja sigue operable.
        self.assertEqual(cash["id"], self.cash_pm.id)
        self.assertIn("moves", cash)

    def test_manager_receives_full_payload(self):
        cash = self._data(self.manager)["default_cash_details"]
        self.assertNotIn("blind", cash)
        self.assertIn("amount", cash)
        self.assertIn("opening", cash)

    def test_shared_pos_user_keeps_cashier_blind(self):
        # El usuario de Odoo puede estar ligado a un encargado; el cajero con
        # PIN en la sesion manda y no hereda los permisos de ese usuario.
        user = self.env["res.users"].with_context(no_reset_password=True).create(
            {
                "name": "Caja compartida",
                "login": "caja_blind_shared",
                "employee_id": self.manager.id,
            }
        )
        self.session.write({"logged_employee_ids": [(4, self.cashier.id)]})
        cash = self.session.with_user(user).with_context(
            current_cashier_id=self.cashier.id
        ).get_closing_control_data()["default_cash_details"]
        self.assertTrue(cash.get("blind"))
        self.assertNotIn("amount", cash)
        self.assertNotIn("opening", cash)

    def test_no_actor_keeps_backend_payload(self):
        cash = self.session.get_closing_control_data()["default_cash_details"]
        self.assertNotIn("blind", cash)
        self.assertIn("amount", cash)

    def test_role_preset_blind_close(self):
        model = self.env["hr.employee"]
        for role, blind in (
            ("cashier", False),
            ("supervised", False),
            ("restrictive", False),
            ("manager", True),
        ):
            model.lr_pos_employee_save(
                self.config.id,
                self.cashier.id,
                {"name": self.cashier.name, "role": role},
            )
            self.assertEqual(self.cashier.lr_blind_cash_close, blind, role)
