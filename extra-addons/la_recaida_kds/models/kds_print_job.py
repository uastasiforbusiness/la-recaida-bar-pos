import base64
import logging
from datetime import timedelta

from odoo import api, fields, models
from odoo.tools.binary import BinaryValue

from .kds_printer import _send_to_printer

_logger = logging.getLogger(__name__)


class KdsPrintJob(models.Model):
    _name = "kds.print.job"
    _description = "Cola persistente de comandas KDS"
    _order = "create_date desc, id desc"

    _MAX_ATTEMPTS = 5

    printer_id = fields.Many2one(
        "kds.printer", required=True, ondelete="cascade", index=True
    )
    order_id = fields.Many2one("pos.order", ondelete="set null", index=True)
    station = fields.Selection(
        [("bar", "Barra"), ("kitchen", "Cocina")], required=True
    )
    company_id = fields.Many2one(
        related="printer_id.company_id", store=True, index=True
    )
    payload = fields.Binary(required=True, attachment=True)
    state = fields.Selection(
        [
            ("pending", "Pendiente"),
            ("sent", "Enviada"),
            ("failed", "Fallida"),
        ],
        default="pending",
        required=True,
        index=True,
    )
    attempts = fields.Integer(default=0)
    next_attempt_at = fields.Datetime(
        default=fields.Datetime.now, index=True
    )
    last_attempt_at = fields.Datetime()
    sent_at = fields.Datetime()
    last_error = fields.Text()

    def _payload_bytes(self):
        self.ensure_one()
        payload = self.payload or b""
        if isinstance(payload, BinaryValue):
            return payload.content
        if isinstance(payload, str):
            return base64.b64decode(payload)
        return payload

    def _send_once(self):
        """Intenta enviar el trabajo y persiste el resultado.

        Un fallo no se pierde: queda en `pending` con un nuevo
        `next_attempt_at`, o en `failed` al agotar los intentos.
        """
        now = fields.Datetime.now()
        # El cron corre con un usuario sin permisos sobre la cola: el trabajo
        # pertenece al sistema, no al usuario que disparó la comanda.
        for job in self.sudo():
            result = _send_to_printer(job.printer_id, job._payload_bytes())
            if isinstance(result, dict):
                ok = bool(result.get("ok"))
                error = result.get("error") or ""
            else:
                ok = bool(result)
                error = ""
            attempts = job.attempts + 1
            vals = {
                "attempts": attempts,
                "last_attempt_at": now,
            }
            if ok:
                vals.update(
                    {
                        "state": "sent",
                        "sent_at": now,
                        "last_error": False,
                    }
                )
            else:
                vals["last_error"] = error or self.env._(
                    "No se pudo conectar con la impresora."
                )
                if attempts >= self._MAX_ATTEMPTS:
                    vals["state"] = "failed"
                else:
                    vals.update(
                        {
                            "state": "pending",
                            "next_attempt_at": now
                            + timedelta(minutes=min(2 ** attempts, 60)),
                        }
                    )
            job.write(vals)
        return True

    @api.model
    def _cron_retry(self, limit=50):
        jobs = self.sudo().search(
            [
                ("state", "=", "pending"),
                ("next_attempt_at", "<=", fields.Datetime.now()),
            ],
            limit=limit,
            order="next_attempt_at, id",
        )
        jobs._send_once()
        return len(jobs)

    def action_retry(self):
        self.sudo().write(
            {
                "state": "pending",
                "attempts": 0,
                "next_attempt_at": fields.Datetime.now(),
                "last_error": False,
            }
        )
        return True
