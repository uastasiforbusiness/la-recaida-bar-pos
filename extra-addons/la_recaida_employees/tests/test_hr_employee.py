from datetime import datetime

from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestAttendanceHoursToday(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.employee = cls.env["hr.employee"].create({"name": "Test Employee"})

    def _attendance(self, check_in, check_out=False):
        return self.env["hr.attendance"].create(
            {
                "employee_id": self.employee.id,
                "check_in": check_in,
                "check_out": check_out,
            }
        )

    def test_night_shift_counts_post_midnight_hours(self):
        # Shift 20:00-02:00 crossing midnight: only the 2 post-midnight hours
        # fall inside today's interval.
        with self.mock_datetime_and_now("2026-12-08 14:00:00"):
            self._attendance(
                datetime(2026, 12, 7, 20, 0), datetime(2026, 12, 8, 2, 0)
            )
            data = self.env["hr.employee"]._lr_attendance_data(self.employee)
        self.assertAlmostEqual(data[self.employee.id]["hours_today"], 2.0)

    def test_no_double_count_when_conditions_overlap(self):
        # A shift both starting and ending today matches two domain branches;
        # its interval is counted once.
        with self.mock_datetime_and_now("2026-12-08 14:00:00"):
            self._attendance(
                datetime(2026, 12, 8, 8, 0), datetime(2026, 12, 8, 12, 0)
            )
            data = self.env["hr.employee"]._lr_attendance_data(self.employee)
        self.assertAlmostEqual(data[self.employee.id]["hours_today"], 4.0)

    def test_shift_entirely_before_today_is_zero(self):
        with self.mock_datetime_and_now("2026-12-08 14:00:00"):
            self._attendance(
                datetime(2026, 12, 6, 10, 0), datetime(2026, 12, 6, 12, 0)
            )
            data = self.env["hr.employee"]._lr_attendance_data(self.employee)
        self.assertAlmostEqual(data.get(self.employee.id, {}).get("hours_today", 0.0), 0.0)

    def test_open_shift_counts_until_now(self):
        with self.mock_datetime_and_now("2026-12-08 14:00:00"):
            attendance = self._attendance(datetime(2026, 12, 8, 10, 0))
            data = self.env["hr.employee"]._lr_attendance_data(self.employee)
        self.assertAlmostEqual(data[self.employee.id]["hours_today"], 4.0)
        self.assertEqual(data[self.employee.id]["state"], "checked_in")
        self.assertEqual(
            data[self.employee.id]["check_in"], attendance.check_in
        )

    def test_open_shift_started_yesterday_counts_only_today(self):
        with self.mock_datetime_and_now("2026-12-08 14:00:00"):
            self._attendance(datetime(2026, 12, 7, 20, 0))
            data = self.env["hr.employee"]._lr_attendance_data(self.employee)
        self.assertAlmostEqual(data[self.employee.id]["hours_today"], 14.0)

    def test_empty_result(self):
        with self.mock_datetime_and_now("2026-12-08 14:00:00"):
            self.assertEqual(
                self.env["hr.employee"]._lr_attendance_data(self.employee), {}
            )
            self.assertEqual(
                self.env["hr.employee"]._lr_attendance_data(
                    self.env["hr.employee"]
                ),
                {},
            )


@tagged("post_install", "-at_install")
class TestEmployeeCompanyScoping(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.company
        cls.company_b = cls.env["res.company"].create({"name": "Company B"})
        closing_a = cls.env["pos.config"].search([], limit=1).closing_journal_id
        if not closing_a:
            closing_a = cls.env["account.journal"].search(
                [("company_id", "=", cls.company_a.id), ("type", "=", "sale")], limit=1
            )
        cls.config_a = cls.env["pos.config"].create(
            {"name": "POS A", "closing_journal_id": closing_a.id}
        )
        closing_b = cls.env["account.journal"].with_company(cls.company_b).search(
            [("company_id", "=", cls.company_b.id), ("type", "=", "sale")], limit=1
        )
        if not closing_b:
            closing_b = cls.env["account.journal"].with_company(cls.company_b).create(
                {
                    "name": "POS B",
                    "code": "POSB",
                    "type": "sale",
                    "company_id": cls.company_b.id,
                }
            )
        cls.config_b = cls.env["pos.config"].create(
            {
                "name": "POS B",
                "company_id": cls.company_b.id,
                "journal_id": closing_b.id,
                "closing_journal_id": closing_b.id,
                "payment_method_ids": [(6, 0, [])],
            }
        )
        cls.foreign_employee = cls.env["hr.employee"].create(
            {"name": "Foreign Employee", "company_id": cls.company_b.id}
        )
        cls.env_a = cls.env(
            context={**cls.env.context, "allowed_company_ids": [cls.company_a.id]}
        )

    def test_directory_rejects_config_without_user_company(self):
        with self.assertRaises(AccessError):
            self.env_a["hr.employee"].lr_pos_employee_directory(self.config_b.id)

    def test_save_rejects_employee_of_other_company(self):
        with self.assertRaises(UserError):
            self.env["hr.employee"].lr_pos_employee_save(
                self.config_a.id, self.foreign_employee.id, {"name": "X"}
            )

    def test_archive_rejects_employee_of_other_company(self):
        with self.assertRaises(UserError):
            self.env["hr.employee"].lr_pos_employee_archive(
                self.config_a.id, self.foreign_employee.id
            )

    def test_create_takes_company_from_config_not_env(self):
        self.env["hr.employee"].with_company(
            self.company_a
        ).lr_pos_employee_save(self.config_b.id, False, {"name": "B Employee"})
        employee = self.env["hr.employee"].search(
            [("name", "=", "B Employee")], limit=1
        )
        self.assertEqual(employee.company_id, self.company_b)


@tagged("post_install", "-at_install")
class TestEmployeeAttendanceAndTips(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company_b = cls.env["res.company"].create({"name": "Company B Att"})
        closing = cls.env["pos.config"].search([], limit=1).closing_journal_id
        if not closing:
            closing = cls.env["account.journal"].search(
                [("company_id", "=", cls.company.id), ("type", "=", "sale")], limit=1
            )
        cls.config = cls.env["pos.config"].create(
            {"name": "POS Att", "closing_journal_id": closing.id}
        )
        cls.employee = cls.env["hr.employee"].create(
            {"name": "Attendance Emp", "company_id": cls.company.id}
        )
        cls.foreign = cls.env["hr.employee"].create(
            {"name": "Foreign Att", "company_id": cls.company_b.id}
        )

    def _directory_row(self, employee):
        data = self.env["hr.employee"].lr_pos_employee_directory(self.config.id)
        return next(row for row in data["employees"] if row["id"] == employee.id)

    def test_role_save_is_exclusive(self):
        employee_model = self.env["hr.employee"]
        employee_model.lr_pos_employee_save(
            self.config.id, self.employee.id, {"name": self.employee.name, "role": "cashier"}
        )
        self.assertIn(self.employee, self.config.cashier_employee_ids)
        employee_model.lr_pos_employee_save(
            self.config.id, self.employee.id, {"name": self.employee.name, "role": "manager"}
        )
        self.assertIn(self.employee, self.config.manager_employee_ids)
        self.assertNotIn(self.employee, self.config.cashier_employee_ids)
        self.assertNotIn(self.employee, self.config.supervised_employee_ids)
        self.assertNotIn(self.employee, self.config.restrictive_employee_ids)

    def test_role_precedence_restrictive_before_listed_manager(self):
        role = self.env["hr.employee"]._lr_role_for(
            self.employee, set(), {self.employee.id}, set(), {self.employee.id}
        )
        self.assertEqual(role, "restrictive")

    def test_attendance_check_in_out_is_idempotent(self):
        model = self.env["hr.employee"]
        with self.mock_datetime_and_now("2026-12-08 10:00:00"):
            model.lr_pos_employee_attendance(
                self.config.id, self.employee.id, "check_in"
            )
            model.lr_pos_employee_attendance(
                self.config.id, self.employee.id, "check_in"
            )
        open_count = self.env["hr.attendance"].search_count(
            [("employee_id", "=", self.employee.id), ("check_out", "=", False)]
        )
        self.assertEqual(open_count, 1)
        with self.mock_datetime_and_now("2026-12-08 18:00:00"):
            model.lr_pos_employee_attendance(
                self.config.id, self.employee.id, "check_out"
            )
            model.lr_pos_employee_attendance(
                self.config.id, self.employee.id, "check_out"
            )
        closed = self.env["hr.attendance"].search(
            [("employee_id", "=", self.employee.id), ("check_out", "!=", False)]
        )
        self.assertEqual(len(closed), 1)
        self.assertTrue(closed.check_out)

    def test_attendance_rejects_invalid_action_and_foreign_employee(self):
        model = self.env["hr.employee"]
        with self.assertRaises(UserError):
            model.lr_pos_employee_attendance(
                self.config.id, self.employee.id, "pause"
            )
        with self.assertRaises(UserError):
            model.lr_pos_employee_attendance(
                self.config.id, self.foreign.id, "check_in"
            )

    def test_directory_row_includes_tips_today(self):
        row = self._directory_row(self.employee)
        self.assertEqual(row["tips_today"], 0.0)
        self.assertEqual(row["sales_today"], 0.0)
