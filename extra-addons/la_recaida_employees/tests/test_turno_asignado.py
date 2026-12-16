from datetime import datetime

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestTurnoAsignado(TransactionCase):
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
                    "name": "Ventas turnos",
                    "code": "VTN",
                    "type": "sale",
                    "company_id": cls.company.id,
                }
            )
        cls.config = cls.env["pos.config"].create(
            {
                "name": "POS Turnos",
                "company_id": cls.company.id,
                "closing_journal_id": journal.id,
            }
        )
        cls.employee = cls.env["hr.employee"].create(
            {"name": "Empleado turnos", "company_id": cls.company.id}
        )
        cls.other_employee = cls.env["hr.employee"].create(
            {"name": "Otro empleado turnos", "company_id": cls.company.id}
        )

    def _turno(self, employee, check_in, check_out, **values):
        return self.env["lr.turno.asignado"].create(
            {
                "employee_id": employee.id,
                "config_id": self.config.id,
                "check_in_planned": check_in,
                "check_out_planned": check_out,
                **values,
            }
        )

    def test_create_computes_date_and_planned_hours(self):
        turno = self._turno(
            self.employee, datetime(2026, 12, 14, 13, 0), datetime(2026, 12, 14, 17, 0)
        )
        self.assertEqual(str(turno.date), "2026-12-14")
        self.assertAlmostEqual(turno.planned_hours, 4.0)
        self.assertEqual(turno.state, "draft")
        self.assertFalse(turno.employee_confirmed)

    def test_check_out_before_check_in_raises(self):
        with self.assertRaises(ValidationError):
            self._turno(
                self.employee,
                datetime(2026, 12, 14, 17, 0),
                datetime(2026, 12, 14, 13, 0),
            )

    def test_overlapping_shift_raises(self):
        self._turno(
            self.employee, datetime(2026, 12, 14, 13, 0), datetime(2026, 12, 14, 17, 0)
        )
        with self.assertRaises(ValidationError):
            self._turno(
                self.employee,
                datetime(2026, 12, 14, 16, 0),
                datetime(2026, 12, 14, 19, 0),
            )

    def test_back_to_back_shift_is_allowed(self):
        self._turno(
            self.employee, datetime(2026, 12, 14, 13, 0), datetime(2026, 12, 14, 17, 0)
        )
        turno = self._turno(
            self.employee, datetime(2026, 12, 14, 17, 0), datetime(2026, 12, 14, 23, 0)
        )
        self.assertAlmostEqual(turno.planned_hours, 6.0)

    def test_other_employee_can_share_time_range(self):
        self._turno(
            self.employee, datetime(2026, 12, 14, 13, 0), datetime(2026, 12, 14, 17, 0)
        )
        turno = self._turno(
            self.other_employee,
            datetime(2026, 12, 14, 13, 0),
            datetime(2026, 12, 14, 17, 0),
        )
        self.assertTrue(turno.exists())

    def test_company_mismatch_raises(self):
        other_company = self.env["res.company"].create({"name": "Otra compania turnos"})
        with self.assertRaises(ValidationError):
            self._turno(
                self.employee,
                datetime(2026, 12, 14, 13, 0),
                datetime(2026, 12, 14, 17, 0),
                company_id=other_company.id,
            )

    def test_publish_then_confirm(self):
        turno = self._turno(
            self.employee, datetime(2026, 12, 14, 13, 0), datetime(2026, 12, 14, 17, 0)
        )
        with self.assertRaises(UserError):
            turno.action_confirm()
        turno.action_publish()
        self.assertEqual(turno.state, "published")
        turno.action_confirm()
        self.assertTrue(turno.employee_confirmed)
        self.assertTrue(turno.confirmed_at)

    def test_pos_turno_pending_without_actor_returns_false(self):
        turno = self._turno(
            self.employee,
            datetime(2026, 12, 16, 13, 0),
            datetime(2026, 12, 16, 17, 0),
            state="published",
        )
        pending = self.env["lr.turno.asignado"].with_context(
            current_cashier_id=False
        ).lr_pos_turno_pending(self.config.id)
        self.assertFalse(pending)
        self.assertFalse(turno.employee_confirmed)

    def test_pos_turno_pending_returns_only_actor_shift(self):
        turno = self._turno(
            self.employee,
            datetime(2026, 12, 16, 13, 0),
            datetime(2026, 12, 16, 17, 0),
            state="published",
        )
        self.assertFalse(
            self.env["lr.turno.asignado"]
            .with_context(current_cashier_id=self.other_employee.id)
            .lr_pos_turno_pending(self.config.id)
        )
        pending = self.env["lr.turno.asignado"].with_context(
            current_cashier_id=self.employee.id
        ).lr_pos_turno_pending(self.config.id)
        self.assertEqual(pending["turno_id"], turno.id)
        self.assertFalse(pending["confirmed"])
        self.env["lr.turno.asignado"].with_context(
            current_cashier_id=self.employee.id
        ).lr_pos_turno_confirm(self.config.id, turno.id)
        self.assertFalse(
            self.env["lr.turno.asignado"]
            .with_context(current_cashier_id=self.employee.id)
            .lr_pos_turno_pending(self.config.id)
        )

    def test_pos_confirm_requires_assigned_employee(self):
        turno = self._turno(
            self.employee,
            datetime(2026, 12, 14, 13, 0),
            datetime(2026, 12, 14, 17, 0),
        )
        turno.action_publish()
        with self.assertRaises(AccessError):
            self.env["lr.turno.asignado"].lr_pos_turno_confirm(
                self.config.id, turno.id
            )
        self.assertFalse(turno.employee_confirmed)
