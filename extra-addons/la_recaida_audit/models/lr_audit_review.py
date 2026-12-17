from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

from odoo.addons.la_recaida_base.models.lr_dates import lr_day_bounds


class LrAuditReview(models.Model):
    _name = "lr.audit.review"
    _description = "Revisión diaria de excepciones de auditoría"
    _order = "date desc, id desc"

    name = fields.Char(
        required=True,
        copy=False,
        default=lambda self: self.env["ir.sequence"].next_by_code("lr.audit.review")
        or "/",
    )
    date = fields.Date(
        required=True,
        index=True,
        default=lambda self: fields.Date.context_today(self),
    )
    config_id = fields.Many2one(
        "pos.config", string="Punto de venta", required=True, ondelete="cascade"
    )
    company_id = fields.Many2one(
        related="config_id.company_id", store=True, index=True
    )
    state = fields.Selection(
        [("draft", "Pendiente"), ("done", "Revisada")],
        default="draft",
        required=True,
        index=True,
    )
    user_id = fields.Many2one(
        "res.users",
        string="Revisó (usuario)",
        default=lambda self: self.env.user,
        readonly=True,
    )
    reviewer_id = fields.Many2one("hr.employee", string="Revisó (empleado)")
    reviewed_at = fields.Datetime(readonly=True)
    note = fields.Text(string="Conclusión de la revisión")
    line_ids = fields.One2many("lr.audit.review.line", "review_id", string="Checklist")
    line_count = fields.Integer(compute="_compute_counts")
    pending_count = fields.Integer(compute="_compute_counts")

    _date_config_unique = models.Constraint(
        "UNIQUE(date, config_id)",
        "Ya existe una revisión para ese día y punto de venta.",
    )

    @api.depends("line_ids.handled")
    def _compute_counts(self):
        for review in self:
            review.line_count = len(review.line_ids)
            review.pending_count = len(review.line_ids.filtered(lambda line: not line.handled))

    def _lr_bounds(self):
        self.ensure_one()
        return lr_day_bounds(
            self.env.user.tz, self.date, self.date + timedelta(days=1)
        )

    def _lr_pending_events(self):
        """Eventos de excepción del día que todavía no están en otra revisión."""
        self.ensure_one()
        start, end = self._lr_bounds()
        ReviewLine = self.env["lr.audit.review.line"].sudo()
        used = ReviewLine.search([("event_id", "!=", False)]).event_id.ids
        domain = [
            ("company_id", "=", self.company_id.id),
            ("config_id", "=", self.config_id.id),
            ("occurred_at", ">=", start),
            ("occurred_at", "<", end),
            ("severity", "in", ("warn", "critical")),
            ("id", "not in", used),
        ]
        return self.env["lr.audit.event"].sudo().search(domain, order="occurred_at, id")

    def action_load_exceptions(self):
        self.ensure_one()
        if self.state == "done":
            raise UserError(self.env._("Una revisión cerrada no se puede recargar."))
        events = self._lr_pending_events()
        self.env["lr.audit.review.line"].sudo().create(
            [{"review_id": self.id, "event_id": event.id} for event in events]
        )
        return True

    def action_confirm(self):
        self.ensure_one()
        if self.state == "done":
            return True
        if not self.line_ids:
            self.write(
                {
                    "state": "done",
                    "reviewed_at": fields.Datetime.now(),
                    "reviewer_id": self.env.user.employee_id.id,
                    "note": self.note or self.env._("Día sin excepciones."),
                }
            )
            return True
        unchecked = self.line_ids.filtered(
            lambda line: not line.handled and not (line.note or self.note)
        )
        if unchecked:
            raise UserError(
                self.env._(
                    "Faltan %(count)s excepciones por marcar o justificar.",
                    count=len(unchecked),
                )
            )
        self.write(
            {
                "state": "done",
                "reviewed_at": fields.Datetime.now(),
                "reviewer_id": self.env.user.employee_id.id,
            }
        )
        return True

    def action_reopen(self):
        for review in self.filtered(lambda review: review.state == "done"):
            review.write({"state": "draft", "reviewed_at": False})
        return True

    @api.model
    def _cron_generate_reviews(self):
        """Crea la revisión del día anterior una sola vez por POS y día.

        No escribe en el POS ni bloquea nada: solo arma el checklist que el
        encargado o el dueño revisan por la mañana.
        """
        yesterday = fields.Date.context_today(self) - timedelta(days=1)
        configs = self.env["pos.config"].search(
            [
                ("lr_audit_review_required", "=", True),
                ("company_id", "in", self.env.companies.ids),
            ]
        )
        created = self.browse()
        for config in configs:
            review = self.search(
                [("date", "=", yesterday), ("config_id", "=", config.id)], limit=1
            )
            if not review:
                review = self.create(
                    {
                        "name": self.env["ir.sequence"].next_by_code("lr.audit.review")
                        or "/",
                        "date": yesterday,
                        "config_id": config.id,
                    }
                )
            if not review.line_ids:
                review.action_load_exceptions()
            created |= review
        return created


class LrAuditReviewLine(models.Model):
    _name = "lr.audit.review.line"
    _description = "Excepción incluida en una revisión diaria"
    _order = "occurred_at, id"

    review_id = fields.Many2one(
        "lr.audit.review", required=True, ondelete="cascade", index=True
    )
    event_id = fields.Many2one(
        "lr.audit.event", required=True, ondelete="restrict", index=True
    )
    occurred_at = fields.Datetime(related="event_id.occurred_at", store=True)
    kind_id = fields.Many2one(related="event_id.kind_id")
    employee_id = fields.Many2one(related="event_id.employee_id")
    approver_id = fields.Many2one(related="event_id.approver_id")
    severity = fields.Selection(related="event_id.severity")
    amount = fields.Monetary(related="event_id.amount", currency_field="currency_id")
    currency_id = fields.Many2one(related="event_id.currency_id")
    reason = fields.Text(related="event_id.reason_note", string="Motivo registrado")
    handled = fields.Boolean(string="Revisada")
    note = fields.Text(string="Observación")

    _event_review_unique = models.Constraint(
        "UNIQUE(review_id, event_id)",
        "El evento ya está en esta revisión.",
    )
