from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestSessionDifferenceAudit(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        journal = cls.env["account.journal"].create(
            {
                "name": "Caja Cierre",
                "code": "CCIER",
                "type": "cash",
                "company_id": cls.company.id,
            }
        )
        cls.cash_pm = cls.env["pos.payment.method"].create(
            {
                "name": "Efectivo Cierre",
                "type": "cash",
                "journal_id": journal.id,
                "company_id": cls.company.id,
            }
        )
        cls.config = cls.env["pos.config"].create(
            {
                "name": "Cierre POS",
                "closing_journal_id": journal.id,
                "module_pos_hr": True,
                "payment_method_ids": [(6, 0, [cls.cash_pm.id])],
                "lr_cash_float_amount": 100.0,
            }
        )
        cls.cashier = cls.env["hr.employee"].create({"name": "Cajero Cierre"})
        cls.env["hr.employee"].lr_pos_employee_save(
            cls.config.id,
            cls.cashier.id,
            {"name": cls.cashier.name, "role": "cashier"},
        )
        cls.manager = cls.env["hr.employee"].create(
            {"name": "Encargado Cierre", "pin": "8642"}
        )
        cls.env["hr.employee"].lr_pos_employee_save(
            cls.config.id,
            cls.manager.id,
            {"name": cls.manager.name, "role": "manager"},
        )
        for employee in (cls.cashier, cls.manager):
            cls.env["hr.attendance"].create({"employee_id": employee.id})

    def _session(self, balance):
        session = self.env["pos.session"].create({"config_id": self.config.id})
        session.write(
            {
                "state": "opened",
                "employee_id": self.cashier.id,
                "logged_employee_ids": [(6, 0, [self.cashier.id, self.manager.id])],
            }
        )
        statement = self.env["account.bank.statement"].create(
            {
                "name": "Cierre de prueba",
                "journal_id": self.cash_pm.journal_id.id,
                "balance_start": balance,
            }
        )
        session.bank_statement_id = statement
        return session

    def _events(self, session):
        return self.env["lr.audit.event"].search(
            [
                ("session_id", "=", session.id),
                ("kind_id.code", "=", "drawer_difference"),
            ]
        )

    def test_faltante_creates_event_without_touching_movements(self):
        session = self._session(100.0)
        statement = session.bank_statement_id
        before_ids = statement.line_ids.ids
        result = session.with_context(
            current_cashier_id=self.cashier.id
        ).close_session_from_ui({str(self.cash_pm.id): 90.0})
        self.assertTrue(result["status"])
        self.assertEqual(session.state, "closed")

        event = self._events(session)
        self.assertEqual(len(event), 1)
        self.assertEqual(event.kind_id.code, "drawer_difference")
        self.assertEqual(event.amount, -10.0)
        self.assertEqual(event.employee_id, self.cashier)
        self.assertEqual(event.config_id, self.config)
        self.assertIn("faltante", event.reason_note)
        self.assertEqual(event.currency_id, session.currency_id)
        self.assertEqual(event.origin, "session_close")

        # El movimiento anterior sigue igual: solo se agregó la corrección.
        self.assertTrue(set(before_ids).issubset(statement.line_ids.ids))
        self.assertEqual(len(statement.line_ids), len(before_ids) + 1)
        self.assertEqual(statement.balance_start, 100.0)
        self.assertEqual(statement.balance_end, 90.0)
        self.assertTrue(
            self.env["lr.audit.event"]._lr_verify([("company_id", "=", self.company.id)])[
                "ok"
            ]
        )

    def test_sobrante_is_positive(self):
        session = self._session(100.0)
        session.close_session_from_ui({str(self.cash_pm.id): 115.0})
        event = self._events(session)
        self.assertEqual(len(event), 1)
        self.assertEqual(event.amount, 15.0)
        self.assertIn("sobrante", event.reason_note)

    def test_no_event_without_difference(self):
        session = self._session(100.0)
        session.close_session_from_ui({str(self.cash_pm.id): 100.0})
        self.assertEqual(session.state, "closed")
        self.assertFalse(self._events(session))
