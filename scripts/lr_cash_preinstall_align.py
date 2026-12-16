"""One-shot XMLID alignment for databases that never installed `la_recaida_cash`.

Moves the cash drawer records from `la_recaida_employees` to `la_recaida_cash`
so a fresh `-i la_recaida_cash` updates them in place instead of colliding with
`ir_act_window_path_unique`. Idempotent: run it twice and the second is a no-op.

Execution (the Odoo ``shell`` command injects ``env``)::

    docker compose exec -T odoo /odoo-entrypoint.sh odoo shell \\
        -d <base> --db-filter='^<base>$' --no-http < scripts/lr_cash_preinstall_align.py
"""

import os

CONFIRMED = os.environ.get("CONFIRM_DESTRUCTIVE") == "1"
DRY_RUN = os.environ.get("DRY_RUN") == "1"

if not (CONFIRMED or DRY_RUN):
    raise SystemExit(
        "Solo lectura: pasa CONFIRM_DESTRUCTIVE=1 para alinear, o DRY_RUN=1 para inspeccionar."
    )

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


def align(env, apply=True):
    data = env["ir.model.data"].sudo()
    legacy = data.search(
        [
            ("module", "=", "la_recaida_employees"),
            ("name", "in", CASH_XMLIDS),
        ]
    )
    moved = 0
    for row in legacy:
        duplicate = data.search(
            [
                ("module", "=", "la_recaida_cash"),
                ("name", "=", row.name),
            ],
            limit=1,
        )
        if apply:
            if duplicate:
                row.unlink()
            else:
                row.write({"module": "la_recaida_cash"})
        moved += 1
    return moved


env = env  # noqa: F821  # type: ignore  # noqa: PLW0127 (odoo shell inyecta `env`)
apply_changes = CONFIRMED and not DRY_RUN
count = align(env, apply=apply_changes)  # noqa: F821
print("LR_CASH_PREINSTALL_ALIGN moved=%s apply=%s" % (count, apply_changes))
if apply_changes:
    env.cr.commit()  # noqa: F821
