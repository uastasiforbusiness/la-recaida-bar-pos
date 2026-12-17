from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Borra la acción de recibo vieja de branding al moverla a pos_ops."""
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    data = env["ir.model.data"].search(
        [
            ("module", "=", "la_recaida_branding"),
            ("name", "=", "action_pos_order_lr_receipt"),
        ]
    )
    actions = env["ir.actions.server"].browse(data.mapped("res_id")).exists()
    data.unlink()
    actions.unlink()
