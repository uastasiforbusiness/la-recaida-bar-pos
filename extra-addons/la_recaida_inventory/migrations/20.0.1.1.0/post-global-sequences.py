from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    codes = ("lr.consume.event", "lr.waste", "lr.inventory.count")
    env["ir.sequence"].sudo().search([("code", "in", codes)]).filtered(
        "company_id"
    ).write({"company_id": False})
