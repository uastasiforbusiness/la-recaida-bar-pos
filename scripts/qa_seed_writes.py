"""Siembra la base desechable ``odoo_pos_qa_writes`` para los specs de escritura.

Se ejecuta después de ``qa_seed_staging.py``, ``la_recaida_setup.py`` y
``la_recaida_setup_floors.py``. Deja la configuración POS id 2 lista para
cobro, división y reembolso: estándar aplicado (split y propina), producto de
propina con ``default_code`` TIPS, stock de Caguama, empleado ``Administrator``
con NIP ``1111``, rol de encargado, turno iniciado y sesión de caja abierta.

Solo actúa sobre ``odoo_pos_qa_writes`` y exige ``CONFIRM_DESTRUCTIVE=1``.

Uso dentro de odoo shell:
    CONFIRM_DESTRUCTIVE=1 odoo shell -d odoo_pos_qa_writes --no-http \
        < scripts/qa_seed_writes.py
"""
import os
from typing import Any, cast

from odoo import fields

env = cast(Any, globals().get("env"))

if os.environ.get("CONFIRM_DESTRUCTIVE") != "1":
    raise SystemExit("Requiere CONFIRM_DESTRUCTIVE=1 para sembrar la base de QA.")
if env.cr.dbname != "odoo_pos_qa_writes":
    raise SystemExit(
        "Este script solo puede ejecutarse sobre odoo_pos_qa_writes "
        f"(base actual: {env.cr.dbname})."
    )

company = env.company

# ----------------------------------------------------------- usuario y empleado
Users = env["res.users"].sudo().with_context(active_test=False)
admin = Users.search([("login", "=", "admin")], limit=1)
if not admin:
    raise SystemExit("No existe el usuario admin en la base de QA.")
admin.with_context(lr_allow_password_change=True).write({"password": "admin"})

# El POS y los specs usan la interfaz en español; pos_terminal se crea después
# de la_recaida_setup.py y nace con el idioma por defecto.
es_mx = env["res.lang"].sudo().with_context(active_test=False).search(
    [("code", "=", "es_MX")], limit=1
)
if es_mx:
    if not es_mx.active:
        es_mx.write({"active": True})
    admin.sudo().write({"lang": "es_MX"})
    terminal = Users.search([("login", "=", "pos_terminal")], limit=1)
    if terminal:
        terminal.sudo().write({"lang": "es_MX"})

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

# ------------------------------------------ configuración POS id 2 y estándar
Config = env["pos.config"].with_user(admin).sudo()
config = Config.browse(2).exists()
if not config or config.name != "La Recaída Bar":
    raise SystemExit("No existe la configuración POS id 2 'La Recaída Bar'.")

if not config.module_pos_hr:
    config.write({"module_pos_hr": True})
# El core reemplaza device_seq_id al crear el POS; se restaura la secuencia
# "POS Device" (prefijo POS/) para que los recibos sean POS/... como en staging.
device_seq = env["ir.sequence"].sudo().with_user(admin).search(
    [("code", "=", "pos.device")], order="id", limit=1
)
if device_seq and config.device_seq_id != device_seq:
    config.write({"device_seq_id": device_seq.id})
config = Config.browse(2)

standard = config.lr_standard_id
if not standard:
    standard = env.ref(
        "la_recaida_pos_standard.lr_pos_standard_default", raise_if_not_found=False
    )
if not standard:
    standard = env["lr.pos.standard"].sudo().with_user(admin).search(
        [("company_id", "=", company.id)], order="sequence, id", limit=1
    )
if not standard:
    standard = env["lr.pos.standard"].sudo().with_user(admin).search(
        [], order="sequence, id", limit=1
    )
if not standard:
    raise SystemExit("No hay estándar POS para activar split y propina.")
standard_vals = {}
for field_name in ("split_bill", "tips", "inventory_86"):
    if not standard[field_name]:
        standard_vals[field_name] = True
if standard_vals:
    standard.with_user(admin).sudo().write(standard_vals)
if config.lr_standard_id != standard:
    config.write({"lr_standard_id": standard.id})
config = Config.browse(2)

# El producto de propina debe estar activo, sin impuestos y con default_code TIPS.
tip_product = config._lr_resolve_tip_product()
if not tip_product:
    raise SystemExit("No hay producto de propina activo y sin impuestos.")
tip_template = tip_product.product_tmpl_id
tip_vals = {}
if (tip_template.default_code or "").strip().upper() != "TIPS":
    tip_vals["default_code"] = "TIPS"
if tip_template.taxes_id:
    tip_vals["taxes_id"] = [(6, 0, [])]
if not tip_template.active:
    tip_vals["active"] = True
if tip_vals:
    tip_template.with_user(admin).sudo().write(tip_vals)
config._lr_apply_standard()
config = Config.browse(2)
if (
    not config.lr_split_enabled
    or not config.iface_tipproduct
    or not config.tip_product_id
    or not config.module_pos_hr
):
    raise SystemExit("La configuración POS no quedó con split, propina y pos_hr.")

# ------------------------------------------------------- productos y existencia
caguama = (
    env["product.template"]
    .with_user(admin)
    .sudo()
    .search(
        [
            ("name", "=", "Caguama"),
            ("company_id", "in", (company.id, False)),
            ("active", "=", True),
        ],
        limit=1,
    )
)
if not caguama or not caguama.available_in_pos:
    raise SystemExit("El producto Caguama no está disponible en el POS.")
if caguama.is_storable:
    variant = caguama.product_variant_id
    warehouse = (
        env["stock.warehouse"]
        .with_user(admin)
        .sudo()
        .search([("company_id", "=", company.id)], limit=1)
    )
    location = warehouse.lot_stock_id if warehouse else env.ref(
        "stock.stock_location_stock", raise_if_not_found=False
    )
    if not location:
        raise SystemExit("No hay ubicación de stock para sembrar Caguama.")
    Quant = env["stock.quant"].with_user(admin).sudo()
    quant = Quant.search(
        [("product_id", "=", variant.id), ("location_id", "=", location.id)], limit=1
    )
    if not quant or quant.quantity < 100.0:
        if quant:
            quant.with_context(inventory_mode=True).write(
                {"inventory_quantity": 100.0}
            )
        else:
            quant = Quant.with_context(inventory_mode=True).create(
                {
                    "product_id": variant.id,
                    "location_id": location.id,
                    "inventory_quantity": 100.0,
                }
            )
        quant.action_apply_inventory()

cash_method = config.payment_method_ids.filtered(lambda m: m.type == "cash")[:1]
if not cash_method:
    raise SystemExit("La configuración POS no tiene método de pago en efectivo.")
if cash_method.name != "Efectivo":
    cash_method.with_user(admin).sudo().write({"name": "Efectivo"})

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

# --------------------------------------------------------- sesión de caja abierta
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

# ------------------------------------------------------- datos del salón listos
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
    "QA writes listo: base odoo_pos_qa_writes, config 2, empleado "
    f"{employee.id} ({employee.name}), sesión {session.id} abierta, "
    f"producto propina {tip_template.id}, mesas activas {active_tables}"
)
