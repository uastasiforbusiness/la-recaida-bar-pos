from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class LrTurnoAsignado(models.Model):
    _name = "lr.turno.asignado"
    _description = "Turno asignado del cuadrante"
    _order = "check_in_planned desc, id desc"

    employee_id = fields.Many2one(
        "hr.employee", string="Empleado", required=True, ondelete="cascade", index=True
    )
    config_id = fields.Many2one(
        "pos.config", string="Punto de venta", ondelete="set null", index=True
    )
    company_id = fields.Many2one(
        "res.company",
        string="Compania",
        required=True,
        index=True,
        default=lambda self: self.env.company,
    )
    date = fields.Date(
        string="Fecha", compute="_compute_date", store=True, index=True
    )
    check_in_planned = fields.Datetime(string="Entrada planificada", required=True)
    check_out_planned = fields.Datetime(string="Salida planificada", required=True)
    planned_hours = fields.Float(
        string="Horas planificadas", compute="_compute_planned_hours", store=True
    )
    state = fields.Selection(
        [("draft", "Borrador"), ("published", "Publicado")],
        string="Estado",
        required=True,
        default="draft",
        index=True,
    )
    employee_confirmed = fields.Boolean(
        string="Confirmado por el empleado", default=False, copy=False
    )
    confirmed_at = fields.Datetime(string="Confirmado el", readonly=True, copy=False)
    note = fields.Text(string="Nota")
    active = fields.Boolean(default=True)

    @api.depends("check_in_planned")
    def _compute_date(self):
        for turno in self:
            turno.date = (
                fields.Date.to_date(turno.check_in_planned)
                if turno.check_in_planned
                else False
            )

    @api.depends("check_in_planned", "check_out_planned")
    def _compute_planned_hours(self):
        for turno in self:
            if turno.check_in_planned and turno.check_out_planned:
                delta = turno.check_out_planned - turno.check_in_planned
                turno.planned_hours = delta.total_seconds() / 3600.0
            else:
                turno.planned_hours = 0.0

    @api.constrains("check_in_planned", "check_out_planned")
    def _check_planned_times(self):
        for turno in self:
            if not turno.check_in_planned or not turno.check_out_planned:
                continue
            if turno.check_out_planned <= turno.check_in_planned:
                raise ValidationError(
                    self.env._(
                        "La salida planificada debe ser posterior a la entrada."
                    )
                )

    @api.constrains("employee_id", "company_id")
    def _check_company(self):
        for turno in self:
            employee_company = turno.employee_id.company_id
            if employee_company and employee_company != turno.company_id:
                raise ValidationError(
                    self.env._(
                        "El empleado %(employee)s pertenece a otra compania.",
                        employee=turno.employee_id.name,
                    )
                )

    @api.constrains("employee_id", "check_in_planned", "check_out_planned", "active")
    def _check_overlap(self):
        for turno in self:
            if not turno.employee_id or not turno.active:
                continue
            overlap = self.search_count(
                [
                    ("employee_id", "=", turno.employee_id.id),
                    ("id", "!=", turno.id),
                    ("active", "=", True),
                    ("check_in_planned", "<", turno.check_out_planned),
                    ("check_out_planned", ">", turno.check_in_planned),
                ]
            )
            if overlap:
                raise ValidationError(
                    self.env._(
                        "El empleado %(employee)s ya tiene un turno que se cruza "
                        "con este horario.",
                        employee=turno.employee_id.name,
                    )
                )

    def action_publish(self):
        self.write({"state": "published"})

    def action_confirm(self):
        now = fields.Datetime.now()
        for turno in self:
            if turno.state != "published":
                raise UserError(
                    self.env._("Solo se confirma un turno publicado.")
                )
            turno.write({"employee_confirmed": True, "confirmed_at": now})

    @api.model
    def lr_pos_turno_pending(self, config_id):
        try:
            config_id = int(config_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("El punto de venta no es válido."))
        config = self.env["pos.config"].browse(config_id).exists()
        if not config:
            raise UserError(self.env._("El punto de venta no es válido."))
        actor = self.env["hr.employee"]._lr_actor_employee(config)
        if not actor:
            return False
        cutoff = fields.Datetime.now() - timedelta(days=1)
        turno = self.search(
            [
                ("employee_id", "=", actor.id),
                ("config_id", "=", config.id),
                ("state", "=", "published"),
                ("employee_confirmed", "=", False),
                ("check_in_planned", ">=", cutoff),
                ("active", "=", True),
            ],
            order="check_in_planned asc",
            limit=1,
        )
        if not turno:
            return False
        return {
            "turno_id": turno.id,
            "check_in": fields.Datetime.to_string(turno.check_in_planned)[:16],
            "check_out": fields.Datetime.to_string(turno.check_out_planned)[:16],
            "confirmed": False,
        }

    @api.model
    def lr_pos_turno_confirm(self, config_id, turno_id):
        """Confirma el turno propio desde el POS.

        El empleado solo puede aceptar el turno que tiene asignado en el POS
        donde esta logueado; un RPC no puede confirmar el turno de otro.
        """
        try:
            config_id = int(config_id)
            turno_id = int(turno_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("El turno no es valido."))
        config = self.env["pos.config"].browse(config_id).exists()
        turno = self.browse(turno_id).exists()
        if not config or not turno or turno.config_id != config:
            raise UserError(
                self.env._("El turno no pertenece a este punto de venta.")
            )
        actor = self.env["hr.employee"]._lr_actor_employee(config)
        if not actor or actor != turno.employee_id:
            raise AccessError(
                self.env._("Solo el empleado asignado puede confirmar su turno.")
            )
        if turno.state != "published":
            raise UserError(self.env._("El turno todavia no esta publicado."))
        turno.sudo().write(
            {"employee_confirmed": True, "confirmed_at": fields.Datetime.now()}
        )
        return True
