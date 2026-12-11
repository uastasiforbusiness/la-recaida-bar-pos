import logging

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

_LEVELS = ("error", "warning", "success", "info")
_DEDUPE_MINUTES = 10
_MAX_PER_HOUR = 60
_MAX_BATCH = 50

_LIMITS = {
    "title": 140,
    "message": 2000,
    "hint": 2000,
    "technical": 4000,
    "source": 32,
    "screen": 64,
    "order_reference": 64,
}


class LrPosNotice(models.Model):
    _name = "lr.pos.notice"
    _description = "Aviso o error del POS"
    _order = "last_seen desc, id desc"
    _rec_name = "title"

    level = fields.Selection(
        [
            ("error", "Error"),
            ("warning", "Aviso"),
            ("success", "Exito"),
            ("info", "Informacion"),
        ],
        string="Gravedad",
        required=True,
        default="error",
        index=True,
    )
    title = fields.Char(string="Titulo", required=True)
    message = fields.Text(string="Mensaje", required=True)
    hint = fields.Text(string="Como corregirlo")
    technical = fields.Text(string="Detalle tecnico")
    source = fields.Char(string="Origen", default="pos")
    screen = fields.Char(string="Pantalla")
    config_id = fields.Many2one("pos.config", string="Caja", ondelete="set null", index=True)
    session_id = fields.Many2one(
        "pos.session", string="Sesion", ondelete="set null", index=True
    )
    order_id = fields.Many2one("pos.order", string="Orden", ondelete="set null", index=True)
    order_reference = fields.Char(string="Referencia de la cuenta")
    user_id = fields.Many2one(
        "res.users",
        string="Usuario",
        required=True,
        index=True,
        default=lambda self: self.env.user,
    )
    company_id = fields.Many2one(
        "res.company",
        string="Compania",
        required=True,
        index=True,
        default=lambda self: self.env.company,
    )
    count = fields.Integer(string="Veces", default=1, required=True)
    last_seen = fields.Datetime(
        string="Ultima vez",
        default=fields.Datetime.now,
        required=True,
        index=True,
    )

    @api.model
    def lr_log(self, notices):
        """Registra avisos y errores enviados por el POS.

        Metodo publico: el contenido llega del navegador y no se confia en el.
        Solo se guardan las claves conocidas, el autor y la compania salen del
        entorno (nunca del payload) y el create va con sudo porque el cajero
        no tiene permiso de creacion directa sobre este modelo.
        """
        if not isinstance(notices, (list, tuple)):
            raise ValidationError(_("El lote de avisos debe ser una lista."))
        company = self.env.company
        now = fields.Datetime.now()
        prepared = [
            vals
            for vals in (
                self._lr_prepare_notice(raw, company, now)
                for raw in notices[:_MAX_BATCH]
            )
            if vals
        ]
        if not prepared:
            return 0

        user = self.env.user
        hour_start = fields.Datetime.subtract(now, hours=1)
        recent = self.sudo().search_count(
            [("user_id", "=", user.id), ("create_date", ">=", hour_start)]
        )
        budget = max(0, _MAX_PER_HOUR - recent)
        window_start = fields.Datetime.subtract(now, minutes=_DEDUPE_MINUTES)
        notice_model = self.sudo()
        written = 0
        for vals in prepared:
            vals.update({"user_id": user.id, "company_id": company.id})
            existing = notice_model.search(
                [
                    ("user_id", "=", user.id),
                    ("company_id", "=", company.id),
                    ("level", "=", vals["level"]),
                    ("title", "=", vals["title"]),
                    ("message", "=", vals["message"]),
                    ("config_id", "=", vals["config_id"]),
                    ("order_id", "=", vals["order_id"]),
                    ("create_date", ">=", window_start),
                ],
                order="id desc",
                limit=1,
            )
            if existing:
                existing.write({"count": existing.count + 1, "last_seen": now})
                written += 1
                continue
            if budget <= 0:
                continue
            notice_model.create(vals)
            budget -= 1
            written += 1
        return written

    def _lr_prepare_notice(self, raw, company, now):
        if not isinstance(raw, dict):
            return None
        level = raw.get("level")
        if level not in _LEVELS:
            level = "error"
        title = self._lr_text(raw.get("title"), _LIMITS["title"])
        message = self._lr_text(raw.get("message"), _LIMITS["message"])
        if not title and not message:
            return None
        title = title or _("Error del POS")
        message = message or title
        order = self._lr_attributed_record("pos.order", raw.get("order_id"), company)
        return {
            "level": level,
            "title": title,
            "message": message,
            "hint": self._lr_text(raw.get("hint"), _LIMITS["hint"]),
            "technical": self._lr_text(raw.get("technical"), _LIMITS["technical"]),
            "source": self._lr_text(raw.get("source"), _LIMITS["source"]) or "pos",
            "screen": self._lr_text(raw.get("screen"), _LIMITS["screen"]),
            "config_id": self._lr_attributed_record(
                "pos.config", raw.get("config_id"), company
            ).id
            or False,
            "session_id": self._lr_attributed_record(
                "pos.session", raw.get("session_id"), company
            ).id
            or False,
            "order_id": order.id or False,
            "order_reference": self._lr_text(
                raw.get("order_uuid"), _LIMITS["order_reference"]
            ),
            "last_seen": now,
        }

    def _lr_attributed_record(self, model_name, value, company):
        record_id = self._lr_int(value)
        if record_id <= 0:
            return self.env[model_name]
        record = self.env[model_name].browse(record_id).exists()
        if not record:
            return self.env[model_name]
        if "company_id" in record._fields and record.company_id != company:
            return self.env[model_name]
        return record

    @staticmethod
    def _lr_int(value):
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _lr_text(value, limit):
        if not isinstance(value, str):
            return ""
        return value.strip()[:limit]

    @api.model
    def _cron_purge_notices(self):
        params = self.env["ir.config_parameter"].sudo()
        days = params.get_int("la_recaida_pos_ops.notice_retention_days", 90)
        days = max(1, days)
        cutoff = fields.Datetime.subtract(fields.Datetime.now(), days=days)
        records = self.sudo().search([("create_date", "<", cutoff)], limit=5000)
        if records:
            count = len(records)
            records.unlink()
            _logger.info(
                "lr.pos.notice: %s avisos purgados (retencion %s dias)",
                count,
                days,
            )
            return count
        return 0
