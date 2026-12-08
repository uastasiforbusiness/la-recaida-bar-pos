from odoo import SUPERUSER_ID, api, fields


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    lines = env["pos.order.line"].search(
        [
            ("kds_station", "!=", False),
            ("kds_state", "in", ("new", "preparing", "ready")),
            ("order_id.state", "in", ("paid", "done", "invoiced")),
        ]
    )
    if lines:
        lines.write(
            {"kds_state": "done", "kds_done_at": fields.Datetime.now()}
        )
