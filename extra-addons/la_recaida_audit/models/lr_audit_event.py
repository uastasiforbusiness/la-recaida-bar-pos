import hashlib

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError

GENESIS_HASH = "0" * 64
MIN_RETENTION_YEARS = 5


class LrAuditEvent(models.Model):
    _name = "lr.audit.event"
    _description = "Evento de auditoría"
    _order = "occurred_at desc, id desc"

    name = fields.Char(
        required=True,
        readonly=True,
        copy=False,
        default=lambda self: self.env["ir.sequence"].next_by_code("lr.audit.event")
        or "/",
    )
    kind_id = fields.Many2one("lr.audit.kind", string="Tipo", required=True, index=True)
    severity = fields.Selection(
        related="kind_id.severity", store=True, index=True
    )
    occurred_at = fields.Datetime(
        required=True,
        index=True,
        default=lambda self: fields.Datetime.now(),
        help="Hora del hecho, no la del registro.",
    )
    user_id = fields.Many2one(
        "res.users",
        string="Usuario del sistema",
        required=True,
        index=True,
        default=lambda self: self.env.user,
    )
    employee_id = fields.Many2one(
        "hr.employee", string="Empleado", index=True, ondelete="set null"
    )
    approver_id = fields.Many2one(
        "hr.employee", string="Autorizado por", index=True, ondelete="set null"
    )
    session_id = fields.Many2one(
        "pos.session", string="Sesión POS", index=True, ondelete="set null"
    )
    config_id = fields.Many2one(
        "pos.config", string="Punto de venta", index=True, ondelete="set null"
    )
    order_id = fields.Many2one(
        "pos.order", string="Cuenta", index=True, ondelete="set null"
    )
    line_id = fields.Many2one(
        "pos.order.line", string="Línea", ondelete="set null"
    )
    payment_id = fields.Many2one(
        "pos.payment", string="Pago", ondelete="set null"
    )
    table_id = fields.Many2one(
        "restaurant.table", string="Mesa", ondelete="set null"
    )
    currency_id = fields.Many2one(
        "res.currency",
        default=lambda self: self.env.company.currency_id,
        required=True,
    )
    amount = fields.Monetary(
        currency_field="currency_id",
        help="Monto asociado al evento; cero si el tipo no lleva importe.",
    )
    reason_id = fields.Many2one(
        "lr.audit.reason", string="Motivo", index=True, ondelete="set null"
    )
    reason_note = fields.Text(string="Nota del motivo")
    prev_value = fields.Text(help="Valor anterior en JSON, si aplica.")
    new_value = fields.Text(help="Valor nuevo en JSON, si aplica.")
    origin = fields.Char(help="Terminal o IP de origen, cuando el servidor la conoce.")
    hash_prev = fields.Char(size=64, readonly=True, copy=False)
    hash_self = fields.Char(size=64, readonly=True, copy=False)
    is_compliant = fields.Boolean(
        compute="_compute_is_compliant",
        string="Con motivo y aprobador",
        help="Falso cuando el tipo exige motivo o aprobador y el evento no lo trae.",
    )
    missing_approver = fields.Boolean(
        compute="_compute_is_compliant", string="Sin aprobador"
    )
    retention_until = fields.Date(
        readonly=True, help="Fecha mínima de conservación (5 años por defecto)."
    )
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, required=True, index=True
    )

    @api.depends("kind_id", "reason_id", "reason_note", "approver_id", "employee_id")
    def _compute_is_compliant(self):
        for event in self:
            kind = event.kind_id
            has_reason = bool(
                event.reason_id
                or (event.reason_note and event.reason_note.strip())
                or not kind.requires_reason
            )
            has_approver = bool(
                event.approver_id
                and event.employee_id
                and event.approver_id != event.employee_id
            )
            needs_approver = kind.requires_approver or (
                event.reason_id and event.reason_id.requires_approver
            )
            event.missing_approver = bool(needs_approver and not has_approver)
            event.is_compliant = bool(has_reason and not event.missing_approver)

    # ------------------------------------------------------------------
    # Inmutabilidad
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        now = fields.Datetime.now()
        for vals in vals_list:
            vals.setdefault("occurred_at", now)
            if isinstance(vals["occurred_at"], str):
                vals["occurred_at"] = fields.Datetime.to_datetime(vals["occurred_at"])
            if not vals.get("retention_until"):
                years = MIN_RETENTION_YEARS
                config = self.env["pos.config"].browse(vals.get("config_id"))
                if config and config.lr_audit_retention_years:
                    years = max(config.lr_audit_retention_years, MIN_RETENTION_YEARS)
                vals["retention_until"] = (
                    vals["occurred_at"] + relativedelta(years=years)
                ).date()
        records = super().create(vals_list)
        for record in records:
            record._lr_seal()
        return records

    def write(self, vals):
        raise AccessError(
            self.env._("Un evento de auditoría no se modifica ni se corrige.")
        )

    def unlink(self):
        raise AccessError(
            self.env._(
                "Un evento de auditoría no se borra: es evidencia del negocio."
            )
        )

    # ------------------------------------------------------------------
    # Cadena de hash
    # ------------------------------------------------------------------
    def _lr_payload(self):
        """Representación canónica y estable del evento (sin campos volátiles)."""
        self.ensure_one()
        amount = f"{self.currency_id.round(self.amount or 0.0):.2f}"
        return "|".join(
            [
                self.name or "",
                self.kind_id.code or "",
                fields.Datetime.to_string(self.occurred_at or fields.Datetime.now()),
                str(self.user_id.id or 0),
                str(self.employee_id.id or 0),
                str(self.approver_id.id or 0),
                str(self.session_id.id or 0),
                str(self.order_id.id or 0),
                str(self.reason_id.id or 0),
                amount,
                (self.reason_note or "").replace("\n", " "),
            ]
        )

    def _lr_seal(self):
        """Sella el evento con la cabeza de la cadena de su compañía.

        El contador de la compañía se escribe antes de leer la cabeza: esa
        escritura bloquea la fila y serializa a los que sellan a la vez, sin
        SQL propio (I20).
        """
        for event in self.sudo():
            company = event.company_id.sudo()
            company.write({"lr_audit_seq": company.lr_audit_seq + 1})
            prev_hash = company.lr_audit_head_hash or GENESIS_HASH
            payload = f"{prev_hash}|{event._lr_payload()}"
            digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            models.Model.write(
                event, {"hash_prev": prev_hash, "hash_self": digest}
            )
            company.write({"lr_audit_head_hash": digest})

    @api.model
    def _lr_verify(self, domain):
        """Recalcula la cadena del dominio dado, en orden de id.

        El primer evento del dominio aporta su enlace previo, así un reporte de
        un mes no fracasa por no empezar en el génesis. Los eventos siguientes
        deben encadenarse uno a uno: si se borra un evento de en medio, el
        enlace se rompe y la verificación falla.
        """
        events = self.sudo().search(domain, order="id asc")
        if not events:
            return {
                "ok": True,
                "count": 0,
                "head_hash": GENESIS_HASH,
                "first_bad_id": False,
            }
        expected_prev = events[0].hash_prev or GENESIS_HASH
        first_bad = False
        head = expected_prev
        for event in events:
            payload = f"{event.hash_prev}|{event._lr_payload()}"
            expected_self = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            if event.hash_prev != expected_prev or event.hash_self != expected_self:
                first_bad = event.id
                break
            expected_prev = expected_self
            head = expected_self
        return {
            "ok": not first_bad,
            "count": len(events),
            "head_hash": head,
            "first_bad_id": first_bad,
        }

    # ------------------------------------------------------------------
    # API interna de registro
    # ------------------------------------------------------------------
    @api.model
    def _lr_log(self, kind_code, **vals):
        """Registra un evento de negocio. Nunca bloquea el flujo que lo llama.

        Si el catálogo no tiene el tipo pedido se devuelve vacío: un catálogo
        incompleto no puede tumbar el cobro ni el cierre de caja.
        """
        company = self.env.company
        kind = self.search_kind(kind_code, company=company)
        if not kind:
            return self.browse()
        vals["kind_id"] = kind.id
        vals.setdefault("company_id", company.id)
        vals.setdefault("occurred_at", fields.Datetime.now())
        vals.setdefault("user_id", self.env.user.id)
        if not vals.get("currency_id"):
            vals["currency_id"] = company.currency_id.id
        return self.sudo().create(vals)

    @api.model
    def search_kind(self, code, company=None):
        company = company or self.env.company
        return (
            self.env["lr.audit.kind"]
            .sudo()
            .search(
                [
                    ("code", "=", code),
                    ("company_id", "in", [company.id, False]),
                ],
                limit=1,
            )
        )
