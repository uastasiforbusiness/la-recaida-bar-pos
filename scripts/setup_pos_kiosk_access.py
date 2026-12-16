"""Deja una sola cuenta POS-only y protege las contraseñas.

- admin queda activo con contraseña admin/protegida.
- pos_terminal es la única cuenta POS-only para el terminal.
- Las demás cuentas internas activas se desactivan, se les quita el acceso
  y se les borra la contraseña, conservando el historial.
- Los empleados con PIN no se tocan: siguen entrando por la pantalla de PIN.

Idempotente. Requiere CONFIRM_DESTRUCTIVE=1 para escribir.
Uso:
  docker compose run --rm -T odoo odoo shell -d odoo_pos --no-http \
    < scripts/setup_pos_kiosk_access.py
"""

import os
import secrets
import time
from typing import Any, cast

from odoo import Command

env = cast(Any, globals().get("env"))

COMPANY_ID = 1
ADMIN_LOGIN = "admin"
ADMIN_PASSWORD = "admin"
TERMINAL_LOGIN = "pos_terminal"
CONFIRM = os.environ.get("CONFIRM_DESTRUCTIVE") == "1"


def _hash_matches(user, password):
    env.cr.execute(
        "SELECT COALESCE(password, '') FROM res_users WHERE id = %s",
        [user.id],
    )
    row = env.cr.fetchone()
    hashed = row[0] if row else ""
    return bool(hashed) and user._crypt_context().verify(password, hashed)


def _group_ids(user):
    return sorted(user.group_ids.get_external_id().values())


Users = env["res.users"].sudo().with_context(active_test=False)
admin = Users.search([("login", "=", ADMIN_LOGIN)], limit=1)
if not admin:
    raise SystemExit("No existe el usuario admin")

company = env["res.company"].sudo().browse(COMPANY_ID).exists()
if not company:
    raise SystemExit("No existe la compania %s" % COMPANY_ID)

terminal = Users.search([("login", "=", TERMINAL_LOGIN)], limit=1)
pos_group = env.ref("base.group_user")
pos_user_group = env.ref("point_of_sale.group_pos_user")
def target_groups():
    return [Command.set([pos_group.id, pos_user_group.id])]

other_users = Users.search(
    [
        ("active", "=", True),
        ("share", "=", False),
        ("login", "not in", [ADMIN_LOGIN, TERMINAL_LOGIN]),
        ("login", "not like", "__deleted_user_%"),
    ]
)

print("ANTES admin=%s grupos=%s" % (admin.login, _group_ids(admin)))
print(
    "ANTES terminal=%s existe=%s grupos=%s"
    % (
        TERMINAL_LOGIN,
        bool(terminal),
        _group_ids(terminal) if terminal else [],
    )
)
print("ANTES otras cuentas activas=%s" % sorted(other_users.mapped("login")))

if not CONFIRM:
    print("DRY_RUN: usa CONFIRM_DESTRUCTIVE=1 para aplicar")
else:
    if not admin.active:
        admin.write({"active": True})
    if not _hash_matches(admin, ADMIN_PASSWORD):
        admin.with_context(lr_allow_password_change=True).write(
            {"password": ADMIN_PASSWORD}
        )
    if not terminal:
        terminal = Users.with_context(
            lr_allow_password_change=True
        ).create(
            {
                "name": "POS Terminal",
                "login": TERMINAL_LOGIN,
                "company_id": company.id,
                "company_ids": [Command.set([company.id])],
                "group_ids": target_groups(),
                "password": secrets.token_urlsafe(32),
            }
        )
    else:
        terminal.write({"active": True})
        terminal.write({"group_ids": target_groups()})
    for user in other_users:
        stamp = int(time.time())
        user.with_context(lr_allow_password_change=True).write(
            {
                "active": False,
                "login": "__deleted_user_%s_%s" % (user.id, stamp),
                "password": "",
                "group_ids": [Command.set([])],
            }
        )
        user.partner_id.action_archive()
    env.cr.commit()
    env.invalidate_all()
    print("APLICADO")

admin = Users.search([("login", "=", ADMIN_LOGIN)], limit=1)
terminal = Users.search([("login", "=", TERMINAL_LOGIN)], limit=1)
print("DESPUES admin=%s activo=%s grupos=%s" % (
    admin.login, admin.active, _group_ids(admin)
))
print("DESPUES terminal=%s activo=%s grupos=%s" % (
    terminal.login, terminal.active, _group_ids(terminal)
))
print("DESPUES cuentas activas=%s" % sorted(
    Users.search(
        [("active", "=", True), ("share", "=", False)]
    ).mapped("login")
))
