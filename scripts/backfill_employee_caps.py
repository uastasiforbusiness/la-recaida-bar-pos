"""Aplica el preset de capacidades del rol a empleados ya asignados en POS.

Idempotente y solo ORM (invariante I20). Pensado para correr dentro de
`odoo shell`. Es obligatorio tras un `-u`: el post_init_hook del modulo solo
se ejecuta al INSTALAR (Odoo 20 no lo llama en upgrades), asi que sin este
script los empleados con rol quedan con los flags en su default.

Uso:
    DRY_RUN=1 odoo shell -d odoo_pos_staging --no-http < scripts/backfill_employee_caps.py
    CONFIRM_DESTRUCTIVE=1 odoo shell -d odoo_pos_staging --no-http < scripts/backfill_employee_caps.py

Sin DRY_RUN=1 ni CONFIRM_DESTRUCTIVE=1 no muta nada. Aborta si hay sesion
POS abierta (config afectada) salvo ALLOW_OPEN_SESSION=1: aplicar presets
con sesion abierta no rompe datos, pero el criterio profesional es no tocar
produccion en horario de servicio; el hook de despliegue tampoco debe
correr a media sesion sin ventana de cierre.
"""

import os
from typing import Any, cast

env = cast(Any, globals().get("env"))

DRY_RUN = os.environ.get("DRY_RUN") == "1"
CONFIRMED = os.environ.get("CONFIRM_DESTRUCTIVE") == "1"
ALLOW_OPEN_SESSION = os.environ.get("ALLOW_OPEN_SESSION") == "1"

if not (DRY_RUN or CONFIRMED):
    raise SystemExit(
        "Solo lectura: pasa DRY_RUN=1 para auditar o "
        "CONFIRM_DESTRUCTIVE=1 para aplicar el backfill."
    )

Employee = env["hr.employee"]
configs = env["pos.config"].search([("module_pos_hr", "=", True)])
open_sessions = env["pos.session"].search(
    [("state", "=", "opened"), ("config_id", "in", configs.ids)]
)
if open_sessions and not ALLOW_OPEN_SESSION:
    names = ", ".join(open_sessions.mapped("name"))
    raise SystemExit(
        f"Cancelado: sesiones POS abiertas ({names}). "
        "Cierralas o pasa ALLOW_OPEN_SESSION=1 si aceptas el riesgo."
    )

detail = Employee._lr_backfill_role_presets(dry_run=DRY_RUN or not CONFIRMED)
for row in detail:
    flag = "AJUSTAR" if row["changed"] else "OK"
    print(
        f"{flag} config={row['config_id']} empleado={row['employee_id']} "
        f"rol={row['role']} campos={','.join(row['changed']) or '-'}"
    )
print(
    f"Total empleados con rol: {len(detail)}; "
    f"a ajustar: {sum(1 for d in detail if d['changed'])}"
)

if CONFIRMED and not DRY_RUN:
    env.cr.commit()
    print("Backfill aplicado y confirmado.")
else:
    print("DRY_RUN: no se escribio nada.")
