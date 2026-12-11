from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    orders = env["pos.order"].search(
        [("lr_opened_at", "=", False), ("state", "=", "draft")]
    )
    for order in orders:
        order.lr_opened_at = order.date_order or order.create_date
