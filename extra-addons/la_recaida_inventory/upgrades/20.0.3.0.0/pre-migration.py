from odoo import SUPERUSER_ID, api


CRON_XMLIDS = ("cron_lr_auto_86",)


def migrate(cr, _version):
    """Move the auto-86 cron XMLID from `la_recaida_pos_admin` to its owner.

    Runs before data load so the upgraded XML updates the existing record
    instead of creating a duplicate cron.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    data = env["ir.model.data"].sudo()
    rows = data.search(
        [
            ("module", "=", "la_recaida_pos_admin"),
            ("name", "in", CRON_XMLIDS),
        ]
    )
    for row in rows:
        duplicate = data.search(
            [
                ("module", "=", "la_recaida_inventory"),
                ("name", "=", row.name),
            ],
            limit=1,
        )
        if duplicate:
            # The new namespace already owns a record: drop the stale one.
            row.unlink()
            continue
        row.write({"module": "la_recaida_inventory"})
