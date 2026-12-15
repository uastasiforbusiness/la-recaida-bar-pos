from odoo import SUPERUSER_ID, api


CASH_XMLIDS = (
    "access_lr_pos_cash_drawer_pos_user",
    "access_lr_pos_cash_drawer_manager",
    "access_lr_pos_cash_drawer_hr_manager",
    "access_lr_pos_cash_drawer_company",
    "access_lr_pos_cash_drawer_company_crud",
    "view_lr_pos_cash_drawer_list",
    "view_lr_pos_cash_drawer_form",
    "action_lr_pos_cash_drawer",
    "menu_lr_pos_cash_drawer",
)


def migrate(cr, _version):
    """Move cash drawer XMLIDs from `la_recaida_employees` to `la_recaida_cash`.

    Runs before data load so the cash records update in place instead of
    colliding with the legacy rows (e.g. `ir_act_window_path_unique`).
    Databases migrated earlier keep their alias rows untouched.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    data = env["ir.model.data"].sudo()
    legacy = data.search(
        [
            ("module", "=", "la_recaida_employees"),
            ("name", "in", CASH_XMLIDS),
        ]
    )
    for row in legacy:
        duplicate = data.search(
            [
                ("module", "=", "la_recaida_cash"),
                ("name", "=", row.name),
            ],
            limit=1,
        )
        if duplicate:
            # cash already owns the record: the legacy row is stale.
            row.unlink()
            continue
        row.write({"module": "la_recaida_cash"})
