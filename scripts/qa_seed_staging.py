"""Prepara la base staging ``odoo_pos_staging`` para los specs de ``qa/``.

Solo actúa sobre ``odoo_pos_staging`` (lectura) o ``odoo_pos_qa_writes``
(escritura) y exige ``CONFIRM_DESTRUCTIVE=1``.
Deja al usuario ``admin`` con contraseña ``admin`` (credenciales de la base
desechable de QA) y asegura que ``la_recaida_setup.py`` cree la configuración
POS con id 2, que es la que usan los specs.

Uso dentro de odoo shell:
    CONFIRM_DESTRUCTIVE=1 odoo shell -d odoo_pos_staging --no-http \
        < scripts/qa_seed_staging.py
"""
import os
from typing import Any, cast

env = cast(Any, globals().get("env"))

if os.environ.get("CONFIRM_DESTRUCTIVE") != "1":
    raise SystemExit("Requiere CONFIRM_DESTRUCTIVE=1 para preparar staging.")
if env.cr.dbname not in ("odoo_pos_staging", "odoo_pos_qa_writes"):
    raise SystemExit(
        "Este script solo puede ejecutarse sobre odoo_pos_staging o "
        f"odoo_pos_qa_writes (base actual: {env.cr.dbname})."
    )

Users = env["res.users"].sudo().with_context(active_test=False)
admin = Users.search([("login", "=", "admin")], limit=1)
if not admin:
    raise SystemExit("No existe el usuario admin en staging.")
if not admin.active:
    admin.write({"active": True})
admin.with_context(lr_allow_password_change=True).write({"password": "admin"})

# En una base limpia sin datos demo no hay pos.config: se crea un placeholder
# para que la configuración real del bar (la_recaida_setup.py) tome el id 2.
configs = env["pos.config"].with_context(active_test=False).search([], order="id")
if not configs:
    env["pos.config"].create({"name": "POS staging placeholder"})
    print("placeholder pos.config creado; la_recaida_setup.py creara el id 2")
elif not configs.filtered(lambda cfg: cfg.id == 2) and len(configs) != 1:
    raise SystemExit(
        "La base staging ya tiene configuraciones y ninguna es la id 2: "
        f"{[(cfg.id, cfg.name) for cfg in configs]}"
    )

env.cr.commit()
print(f"staging QA listo: admin/admin y base {env.cr.dbname}")
