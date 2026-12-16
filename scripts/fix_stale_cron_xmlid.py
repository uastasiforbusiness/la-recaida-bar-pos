"""Limpia el XMLID viejo del cron 86 que quedó en la_recaida_pos_admin.

El cron 36 ya está registrado como la_recaida_inventory.cron_lr_auto_86.
Solo se borra el ir.model.data obsoleto; la acción y el cron no se tocan.
Idempotente. Requiere CONFIRM_DESTRUCTIVE=1 para escribir.
"""

import os
from typing import Any, cast

env = cast(Any, globals().get("env"))
CONFIRM = os.environ.get("CONFIRM_DESTRUCTIVE") == "1"

Data = env["ir.model.data"].sudo()
stale = Data.search(
    [
        ("module", "=", "la_recaida_pos_admin"),
        ("name", "=", "cron_lr_auto_86_ir_actions_server"),
    ]
)
owner = Data.search(
    [
        ("module", "=", "la_recaida_inventory"),
        ("name", "=", "cron_lr_auto_86"),
    ],
    limit=1,
)
print("ANTES stale=%s owner=%s" % (stale.ids, owner.ids))

if not stale:
    print("SIN_CAMBIOS")
elif not owner:
    raise SystemExit("No existe el XMLID dueno la_recaida_inventory.cron_lr_auto_86")
elif not CONFIRM:
    print("DRY_RUN: usa CONFIRM_DESTRUCTIVE=1 para aplicar")
else:
    for row in stale:
        if row.model != "ir.actions.server":
            raise SystemExit("El XMLID obsoleto no es de ir.actions.server")
    stale.unlink()
    env.cr.commit()
    env.invalidate_all()
    print("APLICADO")
