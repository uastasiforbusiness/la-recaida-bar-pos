import json
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestEmployeeBackup(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        journal = cls.env["account.journal"].search(
            [("company_id", "=", cls.company.id), ("type", "=", "sale")], limit=1
        )
        cls.config = cls.env["pos.config"].create(
            {
                "name": "POS Respaldo Personal",
                "company_id": cls.company.id,
                "closing_journal_id": journal.id,
            }
        )
        cls.employee = cls.env["hr.employee"].create(
            {
                "name": "Empleado respaldo único",
                "company_id": cls.company.id,
                "lr_can_pay": True,
                "lr_discount_limit_pct": 7.5,
            }
        )

    def test_export_excludes_pin_and_import_is_idempotent(self):
        now = fields.Datetime.now() + timedelta(days=2)
        turno = self.env["lr.turno.asignado"].create(
            {
                "employee_id": self.employee.id,
                "config_id": self.config.id,
                "check_in_planned": now,
                "check_out_planned": now + timedelta(hours=4),
                "state": "published",
            }
        )
        exported = self.env["hr.employee"].lr_employee_export(self.config.id)
        payload = json.loads(exported)
        self.assertNotIn('"pin"', exported)
        self.assertIn(self.employee.name, [row["name"] for row in payload["hr.employee"]])
        self.assertEqual(payload["lr.turno.asignado"][0]["employee"], self.employee.name)

        turno.unlink()
        result = self.env["hr.employee"].lr_employee_import(self.config.id, exported)
        self.assertGreaterEqual(result["empleados_actualizados"], 1)
        self.assertEqual(result["turnos_importados"], 1)
        repeated = self.env["hr.employee"].lr_employee_import(self.config.id, exported)
        self.assertEqual(repeated["turnos_importados"], 0)
        self.assertEqual(
            self.env["lr.turno.asignado"].search_count(
                [("employee_id", "=", self.employee.id), ("config_id", "=", self.config.id)]
            ),
            1,
        )
        self.assertTrue(self.employee.lr_can_pay)
        self.assertEqual(self.employee.lr_discount_limit_pct, 7.5)

    def test_non_manager_cannot_export_or_import(self):
        viewer = new_test_user(
            self.env,
            login="qa_employee_backup_viewer",
            groups="base.group_user",
            company_id=self.company.id,
            company_ids=[(6, 0, [self.company.id])],
        )
        employee_model = self.env["hr.employee"].with_user(viewer)
        with self.assertRaises(AccessError):
            employee_model.lr_employee_export(self.config.id)
        with self.assertRaises(AccessError):
            employee_model.lr_employee_import(
                self.config.id,
                json.dumps(
                    {"format": "la_recaida_employees.v1", "hr.employee": [], "lr.turno.asignado": []}
                ),
            )

    def test_overlapping_imported_shift_is_counted_as_skipped(self):
        start = fields.Datetime.now() + timedelta(days=3)
        self.env["lr.turno.asignado"].create(
            {
                "employee_id": self.employee.id,
                "config_id": self.config.id,
                "check_in_planned": start,
                "check_out_planned": start + timedelta(hours=4),
            }
        )
        payload = {
            "format": "la_recaida_employees.v1",
            "hr.employee": [],
            "lr.turno.asignado": [
                {
                    "employee": self.employee.name,
                    "check_in_planned": fields.Datetime.to_string(start + timedelta(hours=1)),
                    "check_out_planned": fields.Datetime.to_string(start + timedelta(hours=5)),
                    "state": "published",
                }
            ],
        }
        summary = self.env["hr.employee"].lr_employee_import(
            self.config.id, json.dumps(payload)
        )
        self.assertEqual(summary["turnos_importados"], 0)
        self.assertEqual(summary["turnos_omitidos"], 1)

    def test_import_rejects_invalid_format_and_oversized_input(self):
        with self.assertRaises(UserError):
            self.env["hr.employee"].lr_employee_import(self.config.id, "not json")
        with self.assertRaises(UserError):
            self.env["hr.employee"].lr_employee_import(
                self.config.id,
                json.dumps({"format": "wrong", "hr.employee": [], "lr.turno.asignado": []}),
            )
        with self.assertRaises(UserError):
            self.env["hr.employee"].lr_employee_import(self.config.id, " " * 8_000_001)
