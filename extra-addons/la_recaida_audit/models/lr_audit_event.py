import hashlib
import logging
import time

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, LockError

GENESIS_HASH = "0" * 64
MIN_RETENTION_YEARS = 5
SEAL_LOCK_RETRIES = 40
SEAL_LOCK_DELAY = 0.05

_logger = logging.getLogger(__name__)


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
    payload_version = fields.Integer(
        string="Versión del payload",
        default=1,
        readonly=True,
        copy=False,
        help="1: eventos históricos; 2: incluye vínculos y valores antes/después.",
    )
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

    _lr_name_company_uniq = models.Constraint(
        "UNIQUE(company_id, name)",
        "El número de evento de auditoría debe ser único por compañía.",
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
            vals.setdefault("payload_version", 2)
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
    def _lr_payload(self, version=None):
        """Representación canónica y estable del evento (sin campos volátiles)."""
        self.ensure_one()
        version = version or self.payload_version or 1
        amount = f"{self.currency_id.round(self.amount or 0.0):.2f}"
        values = [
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
        if version >= 2:
            values += [
                str(self.config_id.id or 0),
                str(self.line_id.id or 0),
                str(self.payment_id.id or 0),
                str(self.table_id.id or 0),
                str(self.company_id.id or 0),
                str(self.currency_id.id or 0),
                (self.prev_value or "").replace("\n", " "),
                (self.new_value or "").replace("\n", " "),
                (self.origin or "").replace("\n", " "),
            ]
        return "|".join(values)

    def _lr_lock_company(self, company):
        """Toma el bloqueo de fila de la compañía antes de leer su cadena.

        `lock_for_update` usa SKIP LOCKED en Odoo 20; ante contención se
        reintenta con espera corta para serializar el sello sin SQL propio
        (I20). El llamador de negocio nunca se bloquea: `_lr_log` aísla el
        fallo en un savepoint.
        """
        for attempt in range(SEAL_LOCK_RETRIES):
            try:
                company.lock_for_update()
                return
            except LockError:
                if attempt + 1 >= SEAL_LOCK_RETRIES:
                    raise
                time.sleep(SEAL_LOCK_DELAY)

    def _lr_seal(self):
        """Sella el evento con la cabeza de la cadena de su compañía."""
        for event in self.sudo():
            company = event.company_id.sudo()
            self._lr_lock_company(company)
            company.invalidate_recordset(
                ["lr_audit_seq", "lr_audit_head_hash"]
            )
            seq = company.lr_audit_seq or 0
            prev_hash = company.lr_audit_head_hash or GENESIS_HASH
            payload = f"{prev_hash}|{event._lr_payload()}"
            digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            models.Model.write(
                event, {"hash_prev": prev_hash, "hash_self": digest}
            )
            company.write(
                {
                    "lr_audit_seq": seq + 1,
                    "lr_audit_head_hash": digest,
                }
            )

    @api.model
    def _lr_verify(self, domain, company=None):
        """Verifica la cadena del dominio y su anclaje con la compañía.

        Además de recalcular cada eslabón, valida:
        - el eslabón anterior al primer evento del rango (o el génesis);
        - el eslabón siguiente al último evento del rango (o la cabeza de la
          compañía cuando el rango llega al final);
        - el conteo de la compañía contra `lr_audit_seq` cuando el rango
          cubre toda la cadena.
        Así se detectan borrados al inicio, en medio y al final.
        """
        events = self.sudo().search(domain, order="id asc")
        if not events:
            return {
                "ok": True,
                "count": 0,
                "head_hash": GENESIS_HASH,
                "first_bad_id": False,
            }

        def fail(event_id, count, head):
            return {
                "ok": False,
                "count": count,
                "head_hash": head,
                "first_bad_id": event_id,
            }

        first = events[0]
        last = events[-1]
        event_company = (company or first.company_id).sudo()
        previous = self.sudo().search(
            [("company_id", "=", event_company.id), ("id", "<", first.id)],
            order="id desc",
            limit=1,
        )
        if previous:
            if first.hash_prev != previous.hash_self:
                return fail(first.id, len(events), first.hash_prev or GENESIS_HASH)
        elif first.hash_prev != GENESIS_HASH:
            return fail(first.id, len(events), GENESIS_HASH)

        expected_prev = first.hash_prev or GENESIS_HASH
        first_bad = False
        head = expected_prev
        for event in events:
            if event.company_id != first.company_id:
                first_bad = event.id
                break
            payload = f"{event.hash_prev}|{event._lr_payload()}"
            expected_self = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            if event.hash_prev != expected_prev or event.hash_self != expected_self:
                first_bad = event.id
                break
            expected_prev = expected_self
            head = expected_self
        if first_bad:
            return fail(first_bad, len(events), head)

        last_company = last.company_id.sudo()
        next_event = self.sudo().search(
            [("company_id", "=", last_company.id), ("id", ">", last.id)],
            order="id asc",
            limit=1,
        )
        if next_event:
            if next_event.hash_prev != last.hash_self:
                return fail(next_event.id, len(events), head)
        else:
            if last.hash_self != (last_company.lr_audit_head_hash or GENESIS_HASH):
                return fail(last.id, len(events), head)
            first_company_event = self.sudo().search(
                [("company_id", "=", last_company.id)], order="id asc", limit=1
            )
            if first_company_event and first_company_event.id == first.id:
                total = self.sudo().search_count(
                    [("company_id", "=", last_company.id)]
                )
                if total != (last_company.lr_audit_seq or 0):
                    return fail(last.id, len(events), head)
        return {
            "ok": True,
            "count": len(events),
            "head_hash": head,
            "first_bad_id": False,
        }

    # ------------------------------------------------------------------
    # API interna de registro
    # ------------------------------------------------------------------
    @api.model
    def _lr_log(self, kind_code, **vals):
        """Registra un evento de negocio. Nunca bloquea el flujo que lo llama.

        Si el catálogo no tiene el tipo pedido se devuelve vacío. Cualquier
        fallo al crear o sellar revierte solo el savepoint del evento y se
        registra en el log: un fallo de auditoría no puede tumbar el cobro
        ni el cierre de caja.
        """
        company = self.env.company
        try:
            with self.env.cr.savepoint():
                kind = self.search_kind(kind_code, company=company)
                if not kind:
                    return self.browse()
                vals["kind_id"] = kind.id
                vals.setdefault("company_id", company.id)
                vals.setdefault("occurred_at", fields.Datetime.now())
                vals.setdefault("user_id", self.env.user.id)
                if not vals.get("currency_id"):
                    vals["currency_id"] = company.currency_id.id
                vals.setdefault("payload_version", 2)
                return self.sudo().create(vals)
        except Exception:
            _logger.exception(
                "Auditoría: no se pudo registrar el evento %s; el flujo sigue.",
                kind_code,
            )
            return self.browse()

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
