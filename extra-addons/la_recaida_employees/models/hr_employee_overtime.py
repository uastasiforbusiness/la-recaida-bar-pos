from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_round


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    # R13/R14: jornada y horas extra derivadas de la tabla por año, nunca de
    # constantes en el código.
    lr_weekly_ordinary_hours = fields.Float(
        string="Jornada ordinaria semanal",
        compute="_compute_lr_weekly_ordinary_hours",
        groups="hr.group_hr_user",
    )
    lr_overtime_double_limit = fields.Float(
        string="Limite de extra al doble",
        related="company_id.lr_overtime_double_limit",
        groups="hr.group_hr_user",
    )
    lr_overtime_triple_limit = fields.Float(
        string="Limite de extra al triple",
        related="company_id.lr_overtime_triple_limit",
        groups="hr.group_hr_user",
    )

    def _lr_weekly_threshold(self, day):
        """Jornada ordinaria vigente para la fecha, con la tabla por año.

        Prioridad: regla de la compañía del empleado, luego regla global. Se
        toma el último año configurado menor o igual (la reforma LFT mantiene
        la última jornada si aún no hay fila del año) y, si no hay ninguna
        anterior, la más antigua.
        """
        self.ensure_one()
        company = self.company_id or self.env.company
        threshold_model = self.env["lr.overtime.threshold"].sudo()
        base = [("active", "=", True)]
        rule = threshold_model.search(
            base + [("company_id", "=", company.id), ("year", "<=", day.year)],
            order="year desc",
            limit=1,
        )
        if not rule:
            rule = threshold_model.search(
                base + [("company_id", "=", False), ("year", "<=", day.year)],
                order="year desc",
                limit=1,
            )
        if not rule:
            rule = threshold_model.search(
                base + [("company_id", "=", company.id)],
                order="year asc",
                limit=1,
            )
        if not rule:
            rule = threshold_model.search(
                base + [("company_id", "=", False)],
                order="year asc",
                limit=1,
            )
        return rule

    @api.depends("resource_calendar_id", "company_id")
    def _compute_lr_weekly_ordinary_hours(self):
        today = fields.Date.context_today(self)
        for employee in self:
            rule = employee._lr_weekly_threshold(today)
            calendar_hours = employee.resource_calendar_id.hours_per_week or 0.0
            if not rule:
                employee.lr_weekly_ordinary_hours = 0.0
            elif calendar_hours:
                employee.lr_weekly_ordinary_hours = min(
                    calendar_hours, rule.weekly_hours
                )
            else:
                employee.lr_weekly_ordinary_hours = rule.weekly_hours

    def lr_overtime_breakdown(self, week_start, hours_worked):
        """Desglose semanal de jornada y horas extra (R13/R14).

        La jornada ordinaria es la del calendario del empleado, topada por la
        jornada legal vigente del año de `week_start`. El excedente se reparte
        en doble y triple según los límites de la compañía; lo que sobra se
        reporta como `excess_hours` (por encima del máximo legal).
        """
        self.ensure_one()
        day = fields.Date.to_date(week_start)
        if not day:
            raise UserError(self.env._("La fecha de la semana no es valida."))
        rule = self._lr_weekly_threshold(day)
        if not rule:
            raise UserError(
                self.env._(
                    "No hay jornada configurada para %(year)s. "
                    "Agrega una fila en Jornadas por año.",
                    year=day.year,
                )
            )
        company = self.company_id or self.env.company
        calendar_hours = self.resource_calendar_id.hours_per_week or 0.0
        ordinary = (
            min(calendar_hours, rule.weekly_hours)
            if calendar_hours
            else rule.weekly_hours
        )
        tolerance = max(0.0, company.lr_overtime_tolerance_hours or 0.0)
        worked = max(0.0, float(hours_worked or 0.0) - tolerance)
        overtime = max(0.0, worked - ordinary)
        double_limit = max(0.0, company.lr_overtime_double_limit or 0.0)
        triple_limit = max(0.0, company.lr_overtime_triple_limit or 0.0)
        double = min(overtime, double_limit)
        triple = min(max(0.0, overtime - double_limit), triple_limit)
        excess = max(0.0, overtime - double_limit - triple_limit)
        def round2(value):
            return float_round(value, precision_digits=2)

        return {
            "year": day.year,
            "threshold_hours": round2(rule.weekly_hours),
            "calendar_hours": round2(calendar_hours),
            "ordinary_hours": round2(ordinary),
            "worked_hours": round2(worked),
            "tolerance_hours": round2(tolerance),
            "overtime_hours": round2(overtime),
            "double_hours": round2(double),
            "triple_hours": round2(triple),
            "excess_hours": round2(excess),
        }

    def lr_week_summary(self, day=None):
        """Resumen semanal para la pantalla Personal (R13/R14)."""
        self.ensure_one()
        today = fields.Date.to_date(day) if day else fields.Date.context_today(self)
        week_start = today - timedelta(days=today.weekday())
        start = fields.Datetime.to_datetime(week_start)
        end = start + timedelta(days=7)
        attendances = (
            self.env["hr.attendance"]
            .sudo()
            .search(
                [
                    ("employee_id", "=", self.id),
                    ("check_in", ">=", start),
                    ("check_in", "<", end),
                ]
            )
        )
        data = self.lr_overtime_breakdown(
            week_start, sum(attendances.mapped("worked_hours"))
        )
        data["week_start"] = week_start.isoformat()
        data["employee_id"] = self.id
        return data
