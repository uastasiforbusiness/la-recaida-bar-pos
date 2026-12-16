from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestEmployeePin(TransactionCase):
    """PIN de empleado: exactamente 4 dígitos y único en todos los empleados."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.employee = cls.env["hr.employee"].create(
            {"name": "PIN Base", "pin": "4821"}
        )

    def test_four_digit_pin_is_accepted(self):
        self.assertEqual(self.employee.pin, "4821")
        padded = self.env["hr.employee"].create(
            {"name": "PIN Ceros", "pin": "0075"}
        )
        self.assertEqual(padded.pin, "0075")
        spaced = self.env["hr.employee"].create(
            {"name": "PIN Espacios", "pin": " 6120 "}
        )
        self.assertEqual(spaced.pin, "6120")

    def test_pin_must_be_exactly_four_digits(self):
        for bad_pin in ("123", "12345", "12a4", " 12345", "١٢٣٤"):
            with self.subTest(pin=bad_pin):
                with self.assertRaises(ValidationError):
                    self.env["hr.employee"].create(
                        {"name": "PIN Invalido", "pin": bad_pin}
                    )
        with self.assertRaises(ValidationError):
            self.employee.write({"pin": "12345"})

    def test_duplicate_pin_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.env["hr.employee"].create({"name": "PIN Duplicado", "pin": "4821"})
        other = self.env["hr.employee"].create(
            {"name": "PIN Otro", "pin": "7395"}
        )
        with self.assertRaises(ValidationError):
            other.write({"pin": "4821"})

    def test_duplicate_pin_with_archived_employee_is_rejected(self):
        archived = self.env["hr.employee"].create(
            {"name": "PIN Archivado", "pin": "9037"}
        )
        archived.write({"active": False})
        self.assertFalse(archived.active)
        with self.assertRaises(ValidationError):
            self.env["hr.employee"].create(
                {"name": "PIN Nuevo", "pin": "9037"}
            )

    def test_clearing_pin_frees_it_for_reuse(self):
        other = self.env["hr.employee"].create(
            {"name": "PIN Liberado", "pin": "5518"}
        )
        other.write({"pin": False})
        self.assertFalse(other.pin)
        reused = self.env["hr.employee"].create(
            {"name": "PIN Reusado", "pin": "5518"}
        )
        self.assertEqual(reused.pin, "5518")

    def test_pos_save_rejects_invalid_and_duplicate_pin(self):
        journal = self.env["account.journal"].search(
            [
                ("company_id", "=", self.env.company.id),
                ("type", "=", "sale"),
            ],
            limit=1,
        )
        config = self.env["pos.config"].create(
            {
                "name": "PIN POS",
                "closing_journal_id": journal.id,
                "module_pos_hr": True,
            }
        )
        Employee = self.env["hr.employee"]
        with self.assertRaises(ValidationError):
            Employee.lr_pos_employee_save(
                config.id, 0, {"name": "PIN POS Corto", "pin": "123", "role": "cashier"}
            )
        with self.assertRaises(ValidationError):
            Employee.lr_pos_employee_save(
                config.id,
                0,
                {"name": "PIN POS Duplicado", "pin": "4821", "role": "cashier"},
            )
        archived = Employee.create({"name": "PIN POS Archivado", "pin": "6612"})
        archived.write({"active": False})
        with self.assertRaises(ValidationError):
            Employee.lr_pos_employee_save(
                config.id,
                0,
                {"name": "PIN POS Archivado Dup", "pin": "6612", "role": "cashier"},
            )
