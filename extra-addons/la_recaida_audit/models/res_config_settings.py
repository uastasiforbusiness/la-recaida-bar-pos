from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    lr_audit_void_max_pct = fields.Float(
        related="pos_config_id.lr_audit_void_max_pct", readonly=False
    )
    lr_audit_comp_max_pct = fields.Float(
        related="pos_config_id.lr_audit_comp_max_pct", readonly=False
    )
    lr_audit_review_required = fields.Boolean(
        related="pos_config_id.lr_audit_review_required", readonly=False
    )
    lr_audit_retention_years = fields.Integer(
        related="pos_config_id.lr_audit_retention_years", readonly=False
    )
    lr_audit_delivery_enabled = fields.Boolean(
        related="company_id.lr_audit_delivery_enabled", readonly=False
    )
    lr_audit_delivery_emails = fields.Char(
        related="company_id.lr_audit_delivery_emails", readonly=False
    )
    lr_audit_delivery_period = fields.Selection(
        related="company_id.lr_audit_delivery_period", readonly=False
    )
    lr_audit_delivery_last_sent = fields.Datetime(
        related="company_id.lr_audit_delivery_last_sent", readonly=True
    )
    lr_audit_delivery_last_error = fields.Text(
        related="company_id.lr_audit_delivery_last_error", readonly=True
    )

    def action_lr_audit_send_now(self):
        """Envía el resumen al instante, sin esperar al cron."""
        self.ensure_one()
        self.env["lr.audit.report"]._lr_send_delivery(self.company_id)
        error = self.company_id.lr_audit_delivery_last_error
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": "Resumen de auditoría",
                "message": error or "Enviado.",
                "type": "warning" if error else "success",
                "sticky": False,
            },
        }
