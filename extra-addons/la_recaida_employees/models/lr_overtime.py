from odoo import api, fields, models
from odoo.exceptions import ValidationError


class LrOvertimeThreshold(models.Model):
    _name = "lr.overtime.threshold"
    _description = "Jornada ordinaria semanal por año (LFT)"
    _order = "year desc, company_id, id"

    year = fields.Integer(required=True, index=True)
    weekly_hours = fields.Float(
        string="Jornada ordinaria semanal",
        required=True,
        digits=(10, 2),
        help="Horas semanales a partir de las cuales empieza el tiempo extra.",
    )
    company_id = fields.Many2one(
        "res.company",
        string="Compañía",
        ondelete="cascade",
        index=True,
        help="Vacío = aplica a cualquier compañía que no tenga una regla propia.",
    )
    active = fields.Boolean(default=True)
    name = fields.Char(compute="_compute_name", store=True)

    @api.depends("year", "company_id", "weekly_hours")
    def _compute_name(self):
        for rule in self:
            company = rule.company_id.name or "Todas"
            rule.name = f"{rule.year} · {rule.weekly_hours:g} h · {company}"

    @api.constrains("year", "company_id")
    def _check_year_company(self):
        for rule in self:
            domain = [("year", "=", rule.year), ("id", "!=", rule.id)]
            if rule.company_id:
                domain.append(("company_id", "=", rule.company_id.id))
            else:
                domain.append(("company_id", "=", False))
            if self.search_count(domain):
                raise ValidationError(
                    self.env._(
                        "Ya existe una jornada configurada para %(year)s en esa compañía.",
                        year=rule.year,
                    )
                )
