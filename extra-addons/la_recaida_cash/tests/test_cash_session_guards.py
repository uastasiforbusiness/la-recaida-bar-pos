from unittest.mock import patch as mock_patch

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestCashSessionGuards(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        journal = cls.env["account.journal"].search(
            [("company_id", "=", cls.company.id), ("type", "=", "sale")],
            limit=1,
        )
        cls.config = cls.env["pos.config"].create(
            {
                "name": "Cash Guard POS",
                "closing_journal_id": journal.id,
                "module_pos_hr": True,
            }
        )
        cls.cashier = cls.env["hr.employee"].create({"name": "Cash Guard Cashier"})
        cls.supervisor = cls.env["hr.employee"].create(
            {"name": "Cash Guard Supervisor"}
        )
        cls._save_role(cls.cashier, "cashier")
        cls._save_role(cls.supervisor, "supervised")
        cls.session = cls.env["pos.session"].create({"config_id": cls.config.id})
        cls.session.write({"state": "opened", "employee_id": cls.cashier.id})
        for employee in (cls.cashier, cls.supervisor):
            cls.env["hr.attendance"].create({"employee_id": employee.id})

    @classmethod
    def _save_role(cls, employee, role):
        cls.env["hr.employee"].lr_pos_employee_save(
            cls.config.id, employee.id, {"name": employee.name, "role": role}
        )

    def test_cash_move_rejects_an_unlogged_actor(self):
        with self.assertRaises(AccessError):
            self.session.with_context(
                current_cashier_id=self.supervisor.id
            ).try_cash_in_out("in", 100.0, "Cambio", False)

    def test_cash_move_rejects_revoked_capability(self):
        self.session.write({"logged_employee_ids": [(4, self.supervisor.id)]})
        with self.assertRaises(AccessError):
            self.session.with_context(
                current_cashier_id=self.supervisor.id
            ).try_cash_in_out("in", 100.0, "Cambio", False)

    def test_cashier_with_capability_can_move_cash(self):
        cash_journal = self.env["account.journal"].create(
            {
                "name": "Cash Guard Journal",
                "code": "CGUA",
                "type": "cash",
                "company_id": self.company.id,
            }
        )
        cash_pm = self.config.payment_method_ids.filtered(
            lambda method: method.type == "cash"
        )[:1]
        if not cash_pm:
            cash_pm = self.env["pos.payment.method"].create(
                {
                    "name": "Cash Guard Method",
                    "type": "cash",
                    "journal_id": cash_journal.id,
                    "company_id": self.company.id,
                }
            )
            self.config.write({"payment_method_ids": [(4, cash_pm.id)]})
        payment_method = type(self.env["pos.payment.method"])
        with mock_patch.object(
            payment_method,
            "_create_cash_payment_line",
            return_value=self.env["account.move.line"],
        ):
            self.session.with_context(
                current_cashier_id=self.cashier.id
            ).try_cash_in_out("in", 100.0, "Cambio", False)
