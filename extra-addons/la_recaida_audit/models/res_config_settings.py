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
