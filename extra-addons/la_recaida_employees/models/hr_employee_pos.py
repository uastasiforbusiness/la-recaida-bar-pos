from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from .hr_employee_roles import POS_MANAGER_GROUP, ROLE_FIELDS
from .pos_authorization import MSG_NEEDS_OVERRIDE


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    @api.model
    def lr_pos_employee_directory(self, config_id, archived=False):
        self._lr_check_viewer()
        config = self.env["pos.config"]._lr_pos_config(config_id)
        archived = bool(archived)
        if archived and not self._lr_is_manager():
            raise AccessError(
                self.env._("Solo un encargado puede consultar empleados archivados.")
            )
        employees = (
            self.sudo()
            .search(
                [
                    ("company_id", "in", (config.company_id.id, False)),
                    ("active", "=", not archived),
                ],
                order="name, id",
                limit=300,
            )
        )
        images = {
            row["id"]: row["image_128"]
            for row in employees.read(["image_128"])
        }
        roles = self._lr_role_map(config, employees)
        cap_fields = [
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
        cap_rows = {} if not employees else {
            row["id"]: {f: row[f] for f in cap_fields}
            for row in employees.sudo().read(cap_fields, load=False)
        }
        attendance = self._lr_attendance_data(employees)
        sales = self._lr_sales_data(config, employees)
        week_summaries = {employee.id: employee.lr_week_summary() for employee in employees}
        manager = self._lr_is_manager()
        rows = []
        for employee in employees:
            attendance_values = attendance.get(
                employee.id,
                {"hours_today": 0.0, "check_in": False, "state": "checked_out"},
            )
            is_pos_manager = bool(
                employee.user_id and employee.user_id.has_group(POS_MANAGER_GROUP)
            )
            rows.append(
                {
                    "id": employee.id,
                    "name": employee.name,
                    "job": employee.job_id.name or "",
                    "job_id": employee.job_id.id or 0,
                    "department": employee.department_id.name or "",
                    "department_id": employee.department_id.id or 0,
                    # L3: phone y email son PII de contacto; solo salen para
                    # encargados o para el propio empleado. El resto ve vacio.
                    "phone": (
                        employee.work_phone or ""
                        if manager
                        or self.env.user.employee_id
                        and self.env.user.employee_id.id == employee.id
                        else ""
                    ),
                    "email": (
                        employee.work_email or ""
                        if manager
                        or self.env.user.employee_id
                        and self.env.user.employee_id.id == employee.id
                        else ""
                    ),
                    # El barcode inicia sesión en el POS: es una credencial y
                    # solo sale para encargados; lo mismo con la PII de contacto.
                    "barcode": employee.barcode if manager else "",
                    "image": self._lr_image_payload(images.get(employee.id)),
                    "role": roles.get(employee.id, "none"),
                    "role_locked": is_pos_manager,
                    # Capacidades visibles al propio empleado y al encargado;
                    # al resto solo el preset del rol (sin crear fuga).
                    "capabilities": (
                        cap_rows.get(employee.id, {})
                        if manager
                        or self.env.user.employee_id
                        and self.env.user.employee_id.id == employee.id
                        else self._lr_role_preset(roles.get(employee.id, "none"))
                    ),
                    "role_preset": self._lr_role_preset(roles.get(employee.id, "none")),
                    "active": employee.active,
                    "attendance_state": attendance_values["state"],
                    "check_in": attendance_values["check_in"]
                    and fields.Datetime.to_string(attendance_values["check_in"]),
                    "hours_today": attendance_values["hours_today"],
                    "sales_today": sales.get(employee.id, {}).get("sales", 0.0),
                    "tips_today": sales.get(employee.id, {}).get("tips", 0.0),
                    "weekly_ordinary_hours": week_summaries[employee.id][
                        "ordinary_hours"
                    ],
                    "week_worked_hours": week_summaries[employee.id]["worked_hours"],
                    "week_overtime_hours": week_summaries[employee.id][
                        "overtime_hours"
                    ],
                    "week_double_hours": week_summaries[employee.id]["double_hours"],
                    "week_triple_hours": week_summaries[employee.id]["triple_hours"],
                    "emergency_contact_name": (
                        employee.lr_emergency_contact_name or "" if manager else ""
                    ),
                    "emergency_contact_phone": (
                        employee.lr_emergency_contact_phone or "" if manager else ""
                    ),
                }
            )
        return {
            "employees": rows,
            "options": self._lr_employee_options(config),
            "can_edit": manager,
            "tips_today_total": sum(row["tips"] for row in sales.values()),
            "currency": config.currency_id.symbol or "$",
            "company": config.company_id.name,
            "archived": archived,
        }

    @api.model
    def lr_pos_employee_save(self, config_id, employee_id, vals, archived=False):
        self._lr_check_manager()
        config = self.env["pos.config"]._lr_pos_config(config_id)
        if not isinstance(vals, dict):
            raise UserError(self.env._("Los datos del empleado no son validos."))
        role = vals.get("role")
        if role not in (None, "", "none", *ROLE_FIELDS):
            raise ValidationError(self.env._("El rol POS no es valido."))
        employee = self.sudo()
        if employee_id:
            try:
                employee_id = int(employee_id)
            except (TypeError, ValueError):
                raise UserError(self.env._("El empleado no es valido."))
            employee = self.sudo().browse(employee_id).exists()
            if not employee or employee.company_id != config.company_id:
                raise UserError(self.env._("El empleado no pertenece a esta compania."))
        clean = self._lr_clean_employee_vals(config, vals, employee or None)
        if employee:
            employee.write(clean)
        else:
            clean["company_id"] = config.company_id.id
            employee = self.sudo().create(clean)
        if role not in (None, ""):
            self._lr_apply_pos_role(config, employee, role)
            caps = vals.get("capabilities")
            if isinstance(caps, dict):
                self._lr_apply_capability_overrides(employee, caps)
        return self.lr_pos_employee_directory(config.id, archived=bool(archived))

    @api.model
    def _lr_apply_capability_overrides(self, employee, caps):
        """Override manual de capacidades (solo encargado, ya validado)."""
        allowed = {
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
        }
        updates = {}
        for key, value in caps.items():
            if key not in allowed:
                continue
            if key == "lr_discount_limit_pct":
                try:
                    pct = float(value or 0.0)
                except (TypeError, ValueError):
                    pct = 0.0
                if pct < 0:
                    pct = 0.0
                updates[key] = pct
            else:
                updates[key] = bool(value)
        if updates:
            employee.sudo().write(updates)

    @api.model
    def lr_pos_employee_attendance(self, config_id, employee_id, action, archived=False):
        self._lr_check_viewer()
        config = self.env["pos.config"]._lr_pos_config(config_id)
        if action not in ("check_in", "check_out"):
            raise UserError(self.env._("La accion de asistencia no es valida."))
        try:
            employee_id = int(employee_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("El empleado no es valido."))
        employee = self.env["hr.employee"].browse(employee_id).exists()
        if not employee or (
            employee.company_id and employee.company_id != config.company_id
        ):
            raise UserError(self.env._("El empleado no pertenece a esta compania."))
        if not employee.active:
            raise UserError(self.env._("El empleado esta archivado."))
        actor = self.env["hr.employee"]._lr_actor_employee(config)
        is_manager = self._lr_is_manager()
        if not is_manager and employee != actor:
            raise AccessError(
                self.env._("Solo un encargado puede fichar a otro empleado.")
            )
        if not is_manager:
            logged = self.env["pos.session"].search(
                [
                    ("config_id", "=", config.id),
                    ("state", "=", "opened"),
                    ("logged_employee_ids", "in", employee.id),
                ],
                limit=1,
            )
            if not logged:
                raise AccessError(
                    self.env._("Solo un encargado puede fichar a otro empleado.")
                )
        session = self.env["pos.session"].search(
            [("config_id", "=", config.id), ("state", "=", "opened")],
            order="id desc",
            limit=1,
        )
        Attendance = self.env["hr.attendance"].sudo()
        open_attendance = Attendance.search(
            [("employee_id", "=", employee.id), ("check_out", "=", False)],
            order="check_in desc",
        )
        if action == "check_in":
            if open_attendance:
                raise UserError(
                    self.env._("El empleado ya tiene un turno iniciado.")
                )
            approver = self.env["hr.employee"].browse()
            reason = ""
            if not employee._lr_has_confirmed_shift(config):
                if employee != actor:
                    approver = actor
                    reason = (
                        self.env.context.get("lr_approval_reason")
                        or "Fichaje por encargado"
                    ).strip()
                if not approver:
                    approver, reason = self.env[
                        "hr.employee"
                    ]._lr_approver_from_context("lr_can_take_orders", config)
                if not approver and (
                    employee == actor or config.module_pos_hr
                ):
                    raise AccessError(self.env._(MSG_NEEDS_OVERRIDE))
            Attendance.create(
                {"employee_id": employee.id, "check_in": fields.Datetime.now()}
            )
            if approver and approver != employee:
                self.env["hr.employee"]._lr_log_approval(
                    "shift_override",
                    employee,
                    approver,
                    reason,
                    session=session if session else None,
                    payload=f"check_in employee={employee.id}",
                )
            return self.lr_pos_employee_directory(config.id, archived=bool(archived))
        # check_out
        if not open_attendance:
            raise UserError(self.env._("El empleado no tiene un turno iniciado."))
        pending = []
        open_orders = self.env["pos.order"].sudo().search_count(
            [
                ("employee_id", "=", employee.id),
                ("config_id", "=", config.id),
                ("state", "=", "draft"),
            ]
        )
        if open_orders:
            pending.append("%s orden(es) abierta(s)" % open_orders)
        if "lr.pos.cash.drawer" in self.env:
            drawers = self.env["lr.pos.cash.drawer"].sudo().search(
                [
                    ("employee_id", "=", employee.id),
                    ("state", "in", ("open", "paused")),
                ]
            )
            if drawers:
                pending.append("gaveta abierta")
        if pending:
            approver = self.env["hr.employee"].browse()
            reason = ""
            if is_manager and actor and actor != employee:
                approver = actor
                reason = (
                    self.env.context.get("lr_approval_reason")
                    or "Salida por encargado"
                ).strip()
            else:
                approver, reason = self.env[
                    "hr.employee"
                ]._lr_approver_from_context("lr_can_take_orders", config)
            if not approver:
                raise UserError(
                    self.env._(
                        "No puedes cerrar turno: tienes %s. "
                        "Resuelvelos o pide autorizacion a un encargado."
                    )
                    % ", ".join(pending)
                )
            self.env["hr.employee"]._lr_log_approval(
                "shift_override",
                employee,
                approver,
                reason,
                session=session if session else None,
                payload="check_out pendientes=%s" % "; ".join(pending),
            )
        open_attendance[0].write({"check_out": fields.Datetime.now()})
        return self.lr_pos_employee_directory(config.id, archived=bool(archived))

    @api.model
    def lr_pos_employee_archive(self, config_id, employee_id, archive=True, archived=False):
        self._lr_check_manager()
        config = self.env["pos.config"]._lr_pos_config(config_id)
        try:
            employee_id = int(employee_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("El empleado no es valido."))
        employee = self.sudo().browse(employee_id).exists()
        if not employee or employee.company_id != config.company_id:
            raise UserError(self.env._("El empleado no pertenece a esta compania."))
        archive = bool(archive)
        if archive:
            if self.env["hr.attendance"].sudo().search_count(
                [("employee_id", "=", employee.id), ("check_out", "=", False)]
            ):
                raise UserError(
                    self.env._("Cierra el turno del empleado antes de archivarlo.")
                )
            open_session = self.env["pos.session"].search(
                [
                    ("state", "=", "opened"),
                    ("logged_employee_ids", "in", employee.id),
                ],
                limit=1,
            )
            if open_session:
                raise UserError(
                    self.env._(
                        "El empleado tiene una sesion de caja abierta. "
                        "Cierra la sesion antes de archivarlo."
                    )
                )
            self._lr_remove_pos_roles(config, employee)
            # B4: el hook de write(active=False) revoca roles y capacidades
            # en todo POS, sin importar desde donde se archive.
            employee.sudo().write({"active": False})
        else:
            employee.sudo().write({"active": True})
        return self.lr_pos_employee_directory(config.id, archived=bool(archived))
