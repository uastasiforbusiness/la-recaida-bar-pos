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
    """Retain old public XMLIDs and add the cash module namespace."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    data = env["ir.model.data"].sudo()
    legacy = data.search(
        [
            ("module", "=", "la_recaida_employees"),
            ("name", "in", CASH_XMLIDS),
        ]
    )
    existing_names = set(
        data.search(
            [
                ("module", "=", "la_recaida_cash"),
                ("name", "in", CASH_XMLIDS),
            ]
        ).mapped("name")
    )
    for xmlid in legacy:
        if xmlid.name in existing_names:
            continue
        data.create(
            {
                "module": "la_recaida_cash",
                "name": xmlid.name,
                "model": xmlid.model,
                "res_id": xmlid.res_id,
                "noupdate": xmlid.noupdate,
            }
        )
