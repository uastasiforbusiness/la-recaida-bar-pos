from odoo import SUPERUSER_ID, Command, api


def migrate(cr, version):
    """Rompe el ciclo viewer <-> group_pos_user en bases ya instaladas.

    La versión anterior implicaba `point_of_sale.group_pos_user` desde
    `group_employee_viewer`; al cambiarlo a `base.group_user` con
    `Command.link`, el vínculo viejo quedó en la base. Ahora el flujo es
    unidireccional: `group_pos_user` implica `group_employee_viewer`.
    """
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    Data = env["ir.model.data"].sudo()
    viewer_data = Data.search(
        [
            ("module", "=", "la_recaida_employees"),
            ("name", "=", "group_employee_viewer"),
        ],
        limit=1,
    )
    pos_user_data = Data.search(
        [
            ("module", "=", "point_of_sale"),
            ("name", "=", "group_pos_user"),
        ],
        limit=1,
    )
    if not viewer_data or not pos_user_data:
        return
    viewer = env["res.groups"].sudo().browse(viewer_data.res_id).exists()
    pos_user = env["res.groups"].sudo().browse(pos_user_data.res_id).exists()
    if viewer and pos_user and pos_user in viewer.implied_ids:
        viewer.write({"implied_ids": [Command.unlink(pos_user.id)]})
