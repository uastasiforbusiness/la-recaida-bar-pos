"""Corrige roles POS de Mesero Prueba (6) y QA Verificación POS (112).

- Mesero Prueba: manager -> restrictive (aplica preset de capacidades).
- QA Verificación POS: se archiva (el hook revoca rol y capacidades).

Idempotente. Requiere CONFIRM_DESTRUCTIVE=1 para escribir.
Uso:
  docker compose run --rm -T odoo odoo shell -d odoo_pos --no-http \
    < scripts/fix_employee_roles_20261216.py
"""

import os
from typing import Any, cast

from odoo import Command

env = cast(Any, globals().get("env"))

CONFIG_ID = 2
MESERO_ID = 6
QA_ID = 112
MESERO_ROLE = "restrictive"
QA_USER_LOGIN = "qa_verif"
QA_MANAGER_GROUPS = (
    "point_of_sale.group_pos_manager",
    "la_recaida_pos_config.group_lr_config_manager",
)
CONFIRM = os.environ.get("CONFIRM_DESTRUCTIVE") == "1"

config = env["pos.config"].browse(CONFIG_ID).exists()
if not config:
    raise SystemExit("No existe pos.config id %s" % CONFIG_ID)
Employee = env["hr.employee"].sudo().with_context(active_test=False)
mesero = Employee.browse(MESERO_ID).exists()
qa = Employee.browse(QA_ID).exists()
if not mesero or mesero.name != "Mesero Prueba":
    raise SystemExit("El empleado %s no es Mesero Prueba" % MESERO_ID)
if not qa or qa.name != "QA Verificación POS":
    raise SystemExit("El empleado %s no es QA Verificación POS" % QA_ID)

roles = ["supervised", "restrictive", "cashier", "manager"]
print("ANTES config roles:", {
    r: selected.mapped("name") for r in roles
    for selected in [config[r + "_employee_ids"]]
})
print("ANTES Mesero activo=%s rol=%s" % (
    mesero.active, mesero._lr_role_map(config, mesero).get(mesero.id)
))
print("ANTES QA activo=%s rol=%s" % (
    qa.active, qa._lr_role_map(config, qa).get(qa.id)
))

if CONFIRM:
    if mesero.user_id and mesero.user_id.has_group("point_of_sale.group_pos_manager"):
        raise SystemExit(
            "Mesero Prueba es manager por su usuario de Odoo; "
            "quita el grupo point_of_sale.group_pos_manager primero."
        )
    Employee._lr_apply_pos_role(config, mesero, MESERO_ROLE)
    qa_user = env["res.users"].sudo().search(
        [("login", "=", QA_USER_LOGIN)], limit=1
    )
    if qa_user:
        groups = qa_user.group_ids
        for xmlid in QA_MANAGER_GROUPS:
            group = env.ref(xmlid, raise_if_not_found=False)
            if group:
                groups -= group
        qa_user.write({"group_ids": [Command.set(groups.ids)]})
    if qa.active:
        qa.write({"active": False})
    qa._lr_revoke_pos_access()
    env.cr.commit()
    env.invalidate_all()
    print("APLICADO")
else:
    print("DRY_RUN: usa CONFIRM_DESTRUCTIVE=1 para aplicar")

config = env["pos.config"].browse(CONFIG_ID)
print("DESPUES config roles:", {
    r: selected.mapped("name") for r in roles
    for selected in [config[r + "_employee_ids"]]
})
print("DESPUES Mesero activo=%s rol=%s capacidades=%s" % (
    mesero.active,
    mesero._lr_role_map(config, mesero).get(mesero.id),
    mesero.read([
        "lr_can_pay", "lr_can_discount", "lr_can_change_price",
        "lr_can_refund", "lr_can_cash_in_out", "lr_can_close_session",
        "lr_can_delete_order", "lr_can_take_orders",
    ])[0],
))
print("DESPUES QA activo=%s rol=%s" % (
    qa.active, qa._lr_role_map(config, qa).get(qa.id)
))
qa_user = env["res.users"].sudo().search(
    [("login", "=", QA_USER_LOGIN)], limit=1
)
print("DESPUES QA usuario=%s grupos=%s" % (
    qa_user.login, sorted(
        qa_user.group_ids.get_external_id().values()
    )
))
