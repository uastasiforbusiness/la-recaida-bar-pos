import base64
import binascii
import re
from datetime import timedelta

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.la_recaida_branding.models.lr_dates import lr_day_bounds

EMPLOYEE_MANAGER_GROUP = "la_recaida_employees.group_employee_manager"
EMPLOYEE_VIEWER_GROUP = "la_recaida_employees.group_employee_viewer"
POS_MANAGER_GROUP = "point_of_sale.group_pos_manager"

ROLE_FIELDS = {
    "supervised": "supervised_employee_ids",
    "restrictive": "restrictive_employee_ids",
    "cashier": "cashier_employee_ids",
    "manager": "manager_employee_ids",
}
# Capacidades booleanas: el preset de "sin rol" las apaga todas (B4).
CAPABILITY_FIELDS = (
    "lr_can_pay",
    "lr_can_discount",
    "lr_can_change_price",
    "lr_can_refund",
    "lr_can_cash_in_out",
    "lr_can_close_session",
    "lr_blind_cash_close",
    "lr_can_delete_line",
    "lr_can_delete_unsent_line",
    "lr_can_delete_sent_line",
    "lr_can_delete_order",
    "lr_can_take_orders",
)
MAX_IMAGE_BYTES = 2 * 1024 * 1024


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    # Campos sólo de hr.employee: deben llevar grupo RRHH para que el
    # fallback a hr.employee.public no intente prefetchearlos (Odoo 20).
    lr_emergency_contact_name = fields.Char(
        string="Contacto de emergencia", groups="hr.group_hr_user"
    )
    lr_emergency_contact_phone = fields.Char(
        string="Telefono de emergencia", groups="hr.group_hr_user"
    )

    # Capacidades por empleado (plan Fase 2). Defaults por rol en
    # _lr_apply_pos_role; override manual solo encargado. None = sin preset
    # aplicado todavia (empleado nuevo o sin rol): los guards lo tratan
    # como denegado salvo take_orders, que se deriva del rol.
    # El POS carga estos campos para todos los operadores: el grupo POS es
    # necesario además de RRHH para que la carga no se omita con AccessError.
    lr_can_pay = fields.Boolean(
        groups="hr.group_hr_user,point_of_sale.group_pos_user"
    )
    lr_can_discount = fields.Boolean(
        groups="hr.group_hr_user,point_of_sale.group_pos_user"
    )
    lr_discount_limit_pct = fields.Float(
        groups="hr.group_hr_user,point_of_sale.group_pos_user"
    )
    lr_can_change_price = fields.Boolean(
        groups="hr.group_hr_user,point_of_sale.group_pos_user"
    )
    lr_can_refund = fields.Boolean(
        groups="hr.group_hr_user,point_of_sale.group_pos_user"
    )
    lr_can_cash_in_out = fields.Boolean(
        groups="hr.group_hr_user,point_of_sale.group_pos_user"
    )
    # Obsoleto desde R12: se conserva una version (oculto en la vista) para
    # no romper datos; el borrado se gobierna con los dos permisos siguientes.
    lr_can_delete_line = fields.Boolean(
        string="Borrar linea (obsoleto)",
        groups="hr.group_hr_user,point_of_sale.group_pos_user",
    )
    lr_can_delete_unsent_line = fields.Boolean(
        string="Borrar linea antes de enviar",
        groups="hr.group_hr_user,point_of_sale.group_pos_user",
    )
    lr_can_delete_sent_line = fields.Boolean(
        string="Borrar linea enviada a estacion",
        groups="hr.group_hr_user,point_of_sale.group_pos_user",
    )
    lr_can_delete_order = fields.Boolean(
        groups="hr.group_hr_user,point_of_sale.group_pos_user"
    )
    lr_blind_cash_close = fields.Boolean(
        string="Puede ver el efectivo esperado al cerrar (sin arqueo ciego)",
        groups="hr.group_hr_user,point_of_sale.group_pos_user",
    )
    lr_can_close_session = fields.Boolean(
        string="Cerrar su gaveta de efectivo",
        groups="hr.group_hr_user,point_of_sale.group_pos_user",
    )
    lr_can_take_orders = fields.Boolean(
        groups="hr.group_hr_user,point_of_sale.group_pos_user"
    )

    def _lr_is_manager(self):
        # Autoridad unica en la_recaida_branding (res.users.lr_is_pos_manager).
        return self.env.user.lr_is_pos_manager()

    def _lr_check_manager(self):
        if not self._lr_is_manager():
            raise AccessError(
                self.env._("No tienes permisos para gestionar empleados.")
            )

    def _lr_check_viewer(self):
        user = self.env.user
        if not (
            self._lr_is_manager()
            or user.has_group(EMPLOYEE_VIEWER_GROUP)
            or user.has_group("base.group_system")
        ):
            raise AccessError(
                self.env._("No tienes permisos para consultar empleados.")
            )

    @api.model
    def _lr_pos_config(self, config_id):
        try:
            config_id = int(config_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("El punto de venta no es valido."))
        config = self.env["pos.config"].browse(config_id).exists()
        if not config:
            raise UserError(self.env._("El punto de venta no existe."))
        if not config.company_id or config.company_id not in self.env.companies:
            raise AccessError(
                self.env._("No tienes acceso a la compania de este punto de venta.")
            )
        return config

    @api.model
    def _lr_today_bounds(self):
        today = fields.Date.context_today(self)
        return lr_day_bounds(
            self.env.user.tz, today, today + timedelta(days=1)
        )

    @api.model
    def _lr_attendance_data(self, employees):
        if not employees:
            return {}
        now = fields.Datetime.now()
        start, end = self._lr_today_bounds()
        attendances = (
            self.env["hr.attendance"]
            .sudo()
            .search(
                [
                    ("employee_id", "in", employees.ids),
                    "|",
                    "|",
                    ("check_in", ">=", start),
                    ("check_out", "=", False),
                    ("check_out", ">=", start),
                ]
            )
        )
        data = {}
        for attendance in attendances:
            employee_id = attendance.employee_id.id
            values = data.setdefault(
                employee_id,
                {"hours_today": 0.0, "check_in": False, "state": "checked_out"},
            )
            segment_start = max(attendance.check_in, start)
            segment_end = min(attendance.check_out or now, end)
            if segment_end > segment_start:
                values["hours_today"] += (
                    segment_end - segment_start
                ).total_seconds() / 3600.0
            if not attendance.check_out:
                values["state"] = "checked_in"
                if not values["check_in"] or attendance.check_in > values["check_in"]:
                    values["check_in"] = attendance.check_in
            elif not values["check_in"] or attendance.check_in > values["check_in"]:
                values["check_in"] = attendance.check_in
        return data

    @api.model
    def _lr_sales_data(self, config, employees):
        if not employees:
            return {}
        start, end = self._lr_today_bounds()
        rows = self.env["pos.order"]._read_group(
            [
                ("employee_id", "in", employees.ids),
                ("config_id", "=", config.id),
                ("date_order", ">=", start),
                ("date_order", "<", end),
                ("state", "in", ("paid", "done")),
            ],
            ["employee_id"],
            ["amount_total:sum", "tip_amount:sum"],
        )
        return {
            employee.id: {"sales": amount or 0.0, "tips": tips or 0.0}
            for employee, amount, tips in rows
        }

    @staticmethod
    def _lr_role_for(employee, supervised, restrictive, cashier, manager):
        # Same precedence as pos_hr: POS manager group wins, then supervised,
        # cashier, restrictive, then listed manager. Restrictive before listed
        # manager matches core; exclusivity on write keeps this unreachable
        # for well-formed data, and tests pin the behavior.
        if employee.user_id and employee.user_id.has_group(POS_MANAGER_GROUP):
            return "manager"
        if employee.id in supervised:
            return "supervised"
        if employee.id in cashier:
            return "cashier"
        if employee.id in restrictive:
            return "restrictive"
        if employee.id in manager:
            return "manager"
        return "none"

    @api.model
    def _lr_role_map(self, config, employees):
        supervised = set(config.supervised_employee_ids.ids)
        restrictive = set(config.restrictive_employee_ids.ids)
        cashier = set(config.cashier_employee_ids.ids)
        manager = set(config.manager_employee_ids.ids)
        return {
            employee.id: self._lr_role_for(
                employee, supervised, restrictive, cashier, manager
            )
            for employee in employees
        }

    @api.model
    def _lr_image_payload(self, image):
        """Convierte el binario de `read()` en un data URI seguro para el POS."""
        if not image:
            return False
        content = image.get("content") if isinstance(image, dict) else image
        if not content:
            return False
        mime = "image/png"
        try:
            raw = base64.b64decode(content[:64])
        except (binascii.Error, ValueError, TypeError):
            raw = b""
        if raw.startswith((b"<?xml", b"<svg")):
            mime = "image/svg+xml"
        elif raw.startswith(b"\x89PNG"):
            mime = "image/png"
        elif raw.startswith(b"\xff\xd8"):
            mime = "image/jpeg"
        elif raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
            mime = "image/webp"
        return f"data:{mime};base64,{content}"

    @api.model
    def _lr_employee_options(self, config):
        domain = [("company_id", "in", (config.company_id.id, False))]
        jobs = (
            self.env["hr.job"]
            .sudo()
            .search_read(domain, ["name"], order="name, id", limit=500)
        )
        departments = (
            self.env["hr.department"]
            .sudo()
            .search_read(domain, ["name"], order="name, id", limit=500)
        )
        return {"jobs": jobs, "departments": departments}

    @api.model
    def _lr_clean_employee_vals(self, config, vals, employee=None):
        if not isinstance(vals, dict):
            raise UserError(self.env._("Los datos del empleado no son validos."))
        name = (vals.get("name") or "").strip()
        if not name:
            raise ValidationError(self.env._("El nombre del empleado es obligatorio."))
        clean = {"name": name}
        for field_name in (
            "work_phone",
            "work_email",
            "lr_emergency_contact_name",
            "lr_emergency_contact_phone",
        ):
            if field_name in vals:
                clean[field_name] = (vals.get(field_name) or "").strip()
        for field_name, model_name in (
            ("job_id", "hr.job"),
            ("department_id", "hr.department"),
        ):
            if field_name not in vals:
                continue
            value = vals.get(field_name)
            if value in (False, None, "", 0, "0"):
                clean[field_name] = False
                continue
            try:
                record = self.env[model_name].sudo().browse(int(value)).exists()
            except (TypeError, ValueError):
                record = self.env[model_name]
            if not record or (
                record.company_id and record.company_id != config.company_id
            ):
                raise ValidationError(
                    self.env._("El puesto o departamento no pertenece a la compania.")
                )
            clean[field_name] = record.id
        if vals.get("pin"):
            pin = str(vals["pin"]).strip()
            if not re.fullmatch(r"\d{4,6}", pin):
                raise ValidationError(
                    self.env._("El PIN debe tener entre 4 y 6 digitos.")
                )
            domain = [
                ("pin", "=", pin),
                ("active", "=", True),
                ("company_id", "=", config.company_id.id),
            ]
            if employee:
                domain.append(("id", "!=", employee.id))
            if self.sudo().search_count(domain):
                raise ValidationError(
                    self.env._("Ya existe un empleado activo con ese PIN.")
                )
            clean["pin"] = pin
        if "barcode" in vals:
            barcode = (vals.get("barcode") or "").strip()
            if barcode:
                domain = [("barcode", "=", barcode)]
                if employee:
                    domain.append(("id", "!=", employee.id))
                if self.sudo().search_count(domain):
                    raise ValidationError(
                        self.env._("Ya existe un empleado con ese gafete.")
                    )
            clean["barcode"] = barcode or False
        if vals.get("image_1920"):
            image = vals["image_1920"]
            try:
                raw_image = base64.b64decode(image, validate=True)
            except (binascii.Error, ValueError, TypeError):
                raise ValidationError(self.env._("La imagen no es valida."))
            if len(raw_image) > MAX_IMAGE_BYTES:
                raise ValidationError(
                    self.env._("La imagen no puede superar los 2 MB.")
                )
            clean["image_1920"] = image
        return clean

    @api.model
    def _lr_apply_pos_role(self, config, employee, role):
        if not employee.active:
            raise UserError(
                self.env._("Reactiva al empleado antes de asignarle un rol POS.")
            )
        is_pos_manager = bool(
            employee.user_id and employee.user_id.has_group(POS_MANAGER_GROUP)
        )
        if role != "manager" and is_pos_manager:
            raise UserError(
                self.env._(
                    "Este empleado es encargado por su usuario de Odoo y no puede "
                    "tener otro rol POS."
                )
            )
        sudo_config = config.sudo()
        values = {}
        for role_key, field_name in ROLE_FIELDS.items():
            current = sudo_config[field_name]
            if role_key == role:
                values[field_name] = [Command.set((current | employee).ids)]
            else:
                values[field_name] = [Command.set((current - employee).ids)]
        sudo_config.write(values)
        # B4: "sin rol" tambien aplica preset (vacio) para no dejar
        # capacidades residuales activas en servidor.
        self._lr_apply_role_preset(employee, role)

    @api.model
    def _lr_role_preset(self, role):
        """Defaults de capacidades por rol (matriz §3.1). 0 = sin tope."""
        presets = {
            "supervised": {
                "lr_can_take_orders": True,
                "lr_can_pay": False,
                "lr_can_discount": False,
                "lr_discount_limit_pct": 0.0,
                "lr_can_change_price": False,
                "lr_can_refund": False,
                "lr_can_cash_in_out": False,
                "lr_can_close_session": False,
                "lr_blind_cash_close": False,
                "lr_can_delete_line": False,
                "lr_can_delete_unsent_line": True,
                "lr_can_delete_sent_line": False,
                "lr_can_delete_order": False,
            },
            "restrictive": {
                "lr_can_take_orders": True,
                "lr_can_pay": True,
                "lr_can_discount": False,
                "lr_discount_limit_pct": 0.0,
                "lr_can_change_price": False,
                "lr_can_refund": False,
                "lr_can_cash_in_out": False,
                "lr_can_close_session": False,
                "lr_blind_cash_close": False,
                "lr_can_delete_line": False,
                "lr_can_delete_unsent_line": True,
                "lr_can_delete_sent_line": False,
                "lr_can_delete_order": False,
            },
            "cashier": {
                "lr_can_take_orders": True,
                "lr_can_pay": True,
                "lr_can_discount": True,
                "lr_discount_limit_pct": 5.0,
                "lr_can_change_price": False,
                "lr_can_refund": False,
                "lr_can_cash_in_out": True,
                "lr_can_close_session": True,
                "lr_blind_cash_close": False,
                "lr_can_delete_line": False,
                "lr_can_delete_unsent_line": True,
                "lr_can_delete_sent_line": False,
                "lr_can_delete_order": False,
            },
            "manager": {
                "lr_can_take_orders": True,
                "lr_can_pay": True,
                "lr_can_discount": True,
                "lr_discount_limit_pct": 0.0,
                "lr_can_change_price": True,
                "lr_can_refund": True,
                "lr_can_cash_in_out": True,
                "lr_can_close_session": True,
                "lr_blind_cash_close": True,
                "lr_can_delete_line": True,
                "lr_can_delete_unsent_line": True,
                "lr_can_delete_sent_line": True,
                "lr_can_delete_order": True,
            },
        }
        if role in presets:
            return presets[role]
        # Sin rol (o rol desconocido): sin capacidades residuales (B4).
        return {
            **{field: False for field in CAPABILITY_FIELDS},
            "lr_discount_limit_pct": 0.0,
        }

    @api.model
    def _lr_apply_role_preset(self, employee, role):
        preset = self._lr_role_preset(role)
        if preset:
            employee.sudo().write(preset)

    @api.model
    def _lr_backfill_role_presets(self, dry_run=False):
        """Aplica el preset del rol a empleados ya asignados en algun POS.

        Idempotente y por ORM. Solo toca empleados con rol efectivo distinto
        de "none" en al menos un config con module_pos_hr. Devuelve el
        detalle por empleado para dry-run/auditoria. Precedencia de rol:
        la misma que _lr_role_map (manager por grupo > supervised >
        cashier > restrictive > manager por lista).
        """
        configs = self.env["pos.config"].search([("module_pos_hr", "=", True)])
        detail = []
        for config in configs:
            employees = config.supervised_employee_ids | config.cashier_employee_ids | config.restrictive_employee_ids | config.manager_employee_ids
            role_map = self._lr_role_map(config, employees)
            for employee in employees:
                role = role_map.get(employee.id, "none")
                if role == "none":
                    continue
                preset = self._lr_role_preset(role)
                current = {k: employee[k] for k in preset}
                changed = {k: v for k, v in preset.items() if current.get(k) != v}
                detail.append(
                    {
                        "config_id": config.id,
                        "employee_id": employee.id,
                        "role": role,
                        "changed": sorted(changed),
                    }
                )
                if changed and not dry_run:
                    employee.sudo().write(changed)
        return detail

    @api.model
    def _load_pos_data_fields(self, config):
        fields_list = super()._load_pos_data_fields(config)
        return fields_list + [
            "lr_can_pay",
            "lr_can_discount",
            "lr_discount_limit_pct",
            "lr_can_change_price",
            "lr_can_refund",
            "lr_can_cash_in_out",
            "lr_can_close_session",
            "lr_blind_cash_close",
            "lr_can_delete_unsent_line",
            "lr_can_delete_sent_line",
            "lr_can_delete_order",
            "lr_can_take_orders",
        ]
