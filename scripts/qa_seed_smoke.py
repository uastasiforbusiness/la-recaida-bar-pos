"""Deja una base staging lista para los specs de solo lectura de ``qa/``.

Se ejecuta después de ``qa_seed_staging.py``, ``la_recaida_setup.py``,
``la_recaida_setup_floors.py`` y ``setup_pos_kiosk_access.py``. Deja la
configuración POS id 2 con ``module_pos_hr``, la cuenta ``pos_terminal`` con
lectura de configuración y en español, el empleado ``Administrator`` con NIP
``1111``, rol de encargado, turno iniciado y una sesión de caja abierta para
que los specs puedan entrar al POS sin pedir apertura.

Solo actúa sobre ``odoo_pos_staging`` o ``odoo_pos_qa_writes`` y exige
``CONFIRM_DESTRUCTIVE=1``.

Uso dentro de odoo shell:
    CONFIRM_DESTRUCTIVE=1 odoo shell -d odoo_pos_staging --no-http \
        < scripts/qa_seed_smoke.py
"""
import os
from typing import Any, cast

from odoo import fields

env = cast(Any, globals().get("env"))

if os.environ.get("CONFIRM_DESTRUCTIVE") != "1":
    raise SystemExit("Requiere CONFIRM_DESTRUCTIVE=1 para sembrar la base de QA.")
if env.cr.dbname not in ("odoo_pos_staging", "odoo_pos_qa_writes"):
    raise SystemExit(
        "Este script solo puede ejecutarse sobre odoo_pos_staging o "
        f"odoo_pos_qa_writes (base actual: {env.cr.dbname})."
    )

company = env.company

# ----------------------------------------------------------- usuario y empleado
Users = env["res.users"].sudo().with_context(active_test=False)
admin = Users.search([("login", "=", "admin")], limit=1)
if not admin:
    raise SystemExit("No existe el usuario admin en staging.")
if not admin.active:
    admin.write({"active": True})
admin.with_context(lr_allow_password_change=True).write({"password": "admin"})

terminal = Users.search(
    [("login", "=", "pos_terminal"), ("active", "=", "True")], limit=1
)
if not terminal:
    raise SystemExit(
        "No existe la cuenta activa pos_terminal: ejecuta "
        "scripts/setup_pos_kiosk_access.py antes."
    )

# El POS y los specs usan la interfaz en español; pos_terminal se crea después
# de la_recaida_setup.py y nace con el idioma por defecto.
es_mx = env["res.lang"].sudo().with_context(active_test=False).search(
    [("code", "=", "es_MX")], limit=1
)
if es_mx:
    if not es_mx.active:
        es_mx.write({"active": True})
    admin.sudo().write({"lang": "es_MX"})
    terminal.sudo().write({"lang": "es_MX"})

# El spec de pantallas abre «Configuración»; el visor da lectura sin encargado.
config_viewer = env.ref(
    "la_recaida_pos_config.group_lr_config_viewer", raise_if_not_found=False
)
if config_viewer and not terminal.has_group(
    "la_recaida_pos_config.group_lr_config_viewer"
):
    terminal.sudo().write({"group_ids": [(4, config_viewer.id)]})

Employee = env["hr.employee"].with_user(admin).sudo().with_context(active_test=False)
employee = Employee.search(
    [("name", "=", "Administrator"), ("company_id", "=", company.id)], limit=1
) or Employee.search(
    [("user_id", "=", admin.id), ("company_id", "=", company.id)], limit=1
)
employee_vals = {
    "name": "Administrator",
    "company_id": company.id,
    "user_id": admin.id,
    "pin": "1111",
    "active": True,
}
if employee:
    employee.write(employee_vals)
else:
    employee = Employee.create(employee_vals)
employee = Employee.browse(employee.id)

# ----------------------------------------------------- configuración POS id 2
Config = env["pos.config"].with_user(admin).sudo()
config = Config.browse(2).exists()
if not config or config.name != "La Recaída Bar":
    raise SystemExit("No existe la configuración POS id 2 'La Recaída Bar'.")
if not config.module_pos_hr:
    config.write({"module_pos_hr": True})
config = Config.browse(2)

# ------------------------------------------------- rol, capacidades y asistencia
EmployeeModel = env["hr.employee"].with_user(admin).sudo()
EmployeeModel._lr_apply_pos_role(config, employee, "manager")
cap_values = {
    "lr_can_take_orders": True,
    "lr_can_pay": True,
    "lr_can_refund": True,
}
missing_caps = {key: value for key, value in cap_values.items() if not employee[key]}
if missing_caps:
    employee.write(missing_caps)

Attendance = env["hr.attendance"].with_user(admin).sudo()
open_attendances = Attendance.search(
    [("employee_id", "=", employee.id), ("check_out", "=", False)]
)
if len(open_attendances) > 1:
    raise SystemExit("El empleado de QA tiene más de una asistencia abierta.")
if not open_attendances:
    Attendance.create(
        {"employee_id": employee.id, "check_in": fields.Datetime.now()}
    )

# ------------------------------------------------------ sesión de caja abierta
Session = env["pos.session"].with_user(admin).sudo()
session = Session.search(
    [("config_id", "=", config.id), ("state", "!=", "closed")],
    order="id desc",
    limit=1,
)
if not session:
    session = Session.create(
        {"config_id": config.id, "user_id": admin.id, "employee_id": employee.id}
    )
else:
    session.write({"employee_id": employee.id})
if session.state == "opening_control":
    session.set_opening_control(0, "")
if session.state != "opened":
    raise SystemExit(
        f"La sesión POS {session.id} quedó en estado {session.state!r}, no 'opened'."
    )

active_tables = env["restaurant.table"].sudo().search_count(
    [("active", "=", True), ("floor_id.active", "=", True)]
)
if not active_tables:
    raise SystemExit("No hay mesas activas en el salón para los specs de QA.")

employee.invalidate_recordset()
if not employee.lr_has_open_attendance:
    raise SystemExit("El empleado de QA no quedó con asistencia abierta.")

env.cr.commit()
print(
    "qa-smoke listo: base "
    f"{env.cr.dbname}, config 2, terminal {terminal.id}, empleado "
    f"{employee.id} ({employee.name}), sesión {session.id} abierta, "
    f"mesas activas {active_tables}"
)
