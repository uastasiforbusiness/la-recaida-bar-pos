from odoo import SUPERUSER_ID, Command, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    manager_group = env.ref(
        "point_of_sale.group_pos_manager", raise_if_not_found=False
    )
    viewer_group = env.ref(
        "la_recaida_audit.group_lr_audit_viewer", raise_if_not_found=False
    )
    if (
        manager_group
        and viewer_group
        and viewer_group in manager_group.implied_ids
    ):
        manager_group.write({"implied_ids": [Command.unlink(viewer_group.id)]})
