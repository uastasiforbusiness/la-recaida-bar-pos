from odoo import api, fields, models
from odoo.exceptions import ValidationError


class LrPosMenu(models.Model):
    _name = "lr.pos.menu"
    _description = "Menú del POS con vigencia"
    _inherit = ["pos.load.mixin"]
    _order = "sequence, name"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    config_id = fields.Many2one(
        "pos.config",
        string="POS",
        required=True,
        ondelete="cascade",
        index=True,
    )
    company_id = fields.Many2one(
        related="config_id.company_id", store=True, index=True
    )
    category_ids = fields.Many2many(
        "pos.category",
        string="Categorías",
        help="Categorías de la carta que forman este menú.",
    )
    date_from = fields.Date(string="Vigente desde")
    date_to = fields.Date(string="Vigente hasta")
    hour_from = fields.Float(
        string="Desde la hora",
        default=0.0,
        help="Hora local del POS. Con una hora final menor, el menú cruza la medianoche.",
    )
    hour_to = fields.Float(string="Hasta la hora", default=24.0)
    monday = fields.Boolean(default=True)
    tuesday = fields.Boolean(default=True)
    wednesday = fields.Boolean(default=True)
    thursday = fields.Boolean(default=True)
    friday = fields.Boolean(default=True)
    saturday = fields.Boolean(default=True)
    sunday = fields.Boolean(default=True)
    is_current = fields.Boolean(
        string="Vigente ahora",
        compute="_compute_is_current",
        search="_search_is_current",
        help="Calculado con la zona horaria del usuario al abrir la vista.",
    )
    note = fields.Text()

    @api.depends(
        "active",
        "date_from",
        "date_to",
        "hour_from",
        "hour_to",
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    )
    def _compute_is_current(self):
        for menu in self:
            menu.is_current = menu._lr_is_current()

    def _search_is_current(self, operator, value):
        # El campo es calculado y no se guarda: se evalúa en memoria para que
        # los filtros de la vista de búsqueda funcionen.
        if operator not in ("=", "!="):
            return NotImplemented
        expected = bool(value)
        if operator == "!=":
            expected = not expected
        ids = self.search([]).filtered(
            lambda menu: menu._lr_is_current() == expected
        ).ids
        return [("id", "in", ids)]

    def _lr_is_current(self, moment=None):
        """Indica si el menú está vigente en ``moment``.

        ``moment`` es una fecha/hora local del POS; sin argumento se usa la
        hora actual del usuario. La comparación de horas soporta un rango que
        cruza la medianoche (por ejemplo, cena de 18:00 a 02:00).
        """
        self.ensure_one()
        if not self.active:
            return False
        if moment is None:
            moment = fields.Datetime.context_timestamp(
                self, fields.Datetime.now()
            )
        weekday = (
            "monday",
            "tuesday",
            "wednesday",
            "thursday",
            "friday",
            "saturday",
            "sunday",
        )[moment.weekday()]
        if not self[weekday]:
            return False
        current_date = moment.date()
        if self.date_from and current_date < self.date_from:
            return False
        if self.date_to and current_date > self.date_to:
            return False
        minutes = moment.hour * 60 + moment.minute
        start = int(round(self.hour_from * 60))
        end = int(round(self.hour_to * 60))
        if start == end:
            return True
        if start < end:
            return start <= minutes < end
        return minutes >= start or minutes < end

    @api.constrains("hour_from", "hour_to")
    def _check_hours(self):
        for menu in self:
            if not 0.0 <= menu.hour_from <= 24.0:
                raise ValidationError(
                    self.env._("La hora inicial debe estar entre 0 y 24.")
                )
            if not 0.0 <= menu.hour_to <= 24.0:
                raise ValidationError(
                    self.env._("La hora final debe estar entre 0 y 24.")
                )

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for menu in self:
            if menu.date_from and menu.date_to and menu.date_to < menu.date_from:
                raise ValidationError(
                    self.env._("La fecha final no puede ser anterior a la inicial.")
                )

    @api.constrains(
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    )
    def _check_weekdays(self):
        names = (
            "monday",
            "tuesday",
            "wednesday",
            "thursday",
            "friday",
            "saturday",
            "sunday",
        )
        for menu in self:
            if not any(menu[field] for field in names):
                raise ValidationError(
                    self.env._("Selecciona al menos un día de la semana.")
                )

    @api.model
    def _load_pos_data_domain(self, data):
        config = data.get("pos.config")
        if not config:
            return [("id", "=", 0)]
        return [("config_id", "=", config.id), ("active", "=", True)]

    @api.model
    def _load_pos_data_fields(self, config):
        return [
            "id",
            "name",
            "sequence",
            "config_id",
            "category_ids",
            "date_from",
            "date_to",
            "hour_from",
            "hour_to",
            "monday",
            "tuesday",
            "wednesday",
            "thursday",
            "friday",
            "saturday",
            "sunday",
        ]
