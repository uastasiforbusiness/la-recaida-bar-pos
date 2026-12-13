from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    # Cabeza de la cadena de hash. Se escribe al sellar cada evento; el
    # contador existe para que esa escritura bloquee la fila y ordene a los
    # que sellan a la vez, sin SQL propio (I20).
    lr_audit_head_hash = fields.Char(size=64, copy=False)
    lr_audit_seq = fields.Integer(default=0, copy=False)

    # Entrega programada del resumen: el cron lee esto por compañía.
    lr_audit_delivery_enabled = fields.Boolean(string="Enviar resumen de auditoría")
    lr_audit_delivery_emails = fields.Char(
        string="Correos del resumen", help="Uno o varios separados por coma."
    )
    lr_audit_delivery_period = fields.Selection(
        [("daily", "Diario"), ("weekly", "Semanal (lunes)")],
        string="Frecuencia",
        default="daily",
    )
    lr_audit_delivery_last_sent = fields.Datetime(readonly=True, copy=False)
    lr_audit_delivery_last_error = fields.Text(readonly=True, copy=False)
