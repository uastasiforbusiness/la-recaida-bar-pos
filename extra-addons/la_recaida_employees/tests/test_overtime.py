from datetime import date, timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestOvertime(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.calendar = cls.env["resource.calendar"].create(
            {"name": "Jornada 48 h", "company_id": cls.company.id}
        )
        cls.calendar.write(
            {"hours_per_week": 48.0, "hours_per_day": 8.0, "days_per_week": 6.0}
        )
        cls.employee = cls.env["hr.employee"].create(
            {
                "name": "Prueba jornada",
                "company_id": cls.company.id,
                "resource_calendar_id": cls.calendar.id,
            }
        )

    def _breakdown(self, day, hours):
        return self.employee.lr_overtime_breakdown(day, hours)

    def test_2026_keeps_48_hours(self):
        data = self._breakdown(date(2026, 3, 2), 50)
        self.assertEqual(data["threshold_hours"], 48)
        self.assertEqual(data["ordinary_hours"], 48)
        self.assertEqual(data["overtime_hours"], 2)
        self.assertEqual(data["double_hours"], 2)
        self.assertEqual(data["triple_hours"], 0)
        self.assertEqual(data["excess_hours"], 0)

    def test_2027_overtime_starts_at_hour_47(self):
        # Reforma LFT: 46 h en 2027, sin tocar código ni datos.
        data = self._breakdown(date(2027, 3, 1), 46)
        self.assertEqual(data["threshold_hours"], 46)
        self.assertEqual(data["calendar_hours"], 48)
        self.assertEqual(data["ordinary_hours"], 46)
        self.assertEqual(data["overtime_hours"], 0)

        data = self._breakdown(date(2027, 3, 1), 47)
        self.assertEqual(data["overtime_hours"], 1)
        self.assertEqual(data["double_hours"], 1)

    def test_double_and_triple_split(self):
        data = self._breakdown(date(2027, 3, 1), 60)
        self.assertEqual(data["ordinary_hours"], 46)
        self.assertEqual(data["overtime_hours"], 14)
        self.assertEqual(data["double_hours"], 12)
        self.assertEqual(data["triple_hours"], 2)
        self.assertEqual(data["excess_hours"], 0)

    def test_excess_above_legal_max(self):
        data = self._breakdown(date(2027, 3, 1), 65)
        self.assertEqual(data["overtime_hours"], 19)
        self.assertEqual(data["double_hours"], 12)
        self.assertEqual(data["triple_hours"], 4)
        self.assertEqual(data["excess_hours"], 3)

    def test_calendar_below_legal_threshold(self):
        self.calendar.write({"hours_per_week": 40.0})
        data = self._breakdown(date(2026, 3, 2), 42)
        self.assertEqual(data["ordinary_hours"], 40)
        self.assertEqual(data["overtime_hours"], 2)

    def test_company_tolerance(self):
        self.company.write({"lr_overtime_tolerance_hours": 1.0})
        data = self._breakdown(date(2027, 3, 1), 47)
        self.assertEqual(data["worked_hours"], 46)
        self.assertEqual(data["overtime_hours"], 0)

    def test_new_year_without_code_change(self):
        self.env["lr.overtime.threshold"].create(
            {"year": 2031, "weekly_hours": 40.0, "company_id": self.company.id}
        )
        data = self._breakdown(date(2031, 1, 6), 42)
        self.assertEqual(data["threshold_hours"], 40)
        self.assertEqual(data["ordinary_hours"], 40)
        self.assertEqual(data["overtime_hours"], 2)

    def test_future_year_uses_last_configured(self):
        data = self._breakdown(date(2032, 1, 5), 42)
        self.assertEqual(data["threshold_hours"], 40)
        self.assertEqual(data["overtime_hours"], 2)

    def test_week_summary_reads_attendance(self):
        now = fields.Datetime.now()
        self.env["hr.attendance"].create(
            {
                "employee_id": self.employee.id,
                "check_in": now - timedelta(hours=2),
                "check_out": now,
            }
        )
        data = self.employee.lr_week_summary()
        today = fields.Date.context_today(self.employee)
        self.assertEqual(
            data["week_start"],
            (today - timedelta(days=today.weekday())).isoformat(),
        )
        self.assertEqual(data["worked_hours"], 2.0)
        self.assertEqual(data["ordinary_hours"], 48.0)

    def test_company_rule_wins_over_global(self):
        self.env["lr.overtime.threshold"].create(
            {"year": 2028, "weekly_hours": 40.0, "company_id": self.company.id}
        )
        data = self._breakdown(date(2028, 2, 7), 42)
        self.assertEqual(data["threshold_hours"], 40)
        self.assertEqual(data["ordinary_hours"], 40)
        self.assertEqual(data["overtime_hours"], 2)
