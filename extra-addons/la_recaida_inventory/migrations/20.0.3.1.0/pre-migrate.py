from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Reenlaza el xmlid del servidor del cron 86 a su modulo actual.

    El cron se movio de pos_admin a inventory en una version anterior y el
    xmlid generado del servidor quedo bajo pos_admin. Al actualizar, Odoo
    intentaba borrar la accion y fallaba por la FK de ir_cron.
    """
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    Data = env["ir.model.data"].sudo()
    stale = Data.search(
        [
            ("module", "=", "la_recaida_pos_admin"),
            ("name", "=", "cron_lr_auto_86_ir_actions_server"),
        ]
    )
    if not stale:
        return
    target = Data.search(
        [
            ("module", "=", "la_recaida_inventory"),
            ("name", "=", "cron_lr_auto_86_ir_actions_server"),
        ]
    )
    if target:
        stale.unlink()
    else:
        stale.write({"module": "la_recaida_inventory"})
