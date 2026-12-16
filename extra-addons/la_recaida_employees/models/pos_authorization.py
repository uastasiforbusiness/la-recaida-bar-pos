from odoo import api, fields, models
from odoo.exceptions import AccessError

MSG_NO_SHIFT = (
    "No puedes tomar órdenes porque no tienes un turno iniciado. "
    "Registra tu entrada y vuelve a intentarlo."
)
MSG_NEEDS_OVERRIDE = (
    "Para iniciar turno sin turno confirmado necesitas autorización de un encargado."
)


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    lr_has_open_attendance = fields.Boolean(
        string="Asistencia abierta",
        compute="_compute_lr_has_open_attendance",
        groups="hr.group_hr_user,point_of_sale.group_pos_user",
        help="Verdadero si el empleado tiene una asistencia abierta (check_out vacio).",
    )

    def _compute_lr_has_open_attendance(self):
        Attendance = self.env["hr.attendance"].sudo()
        open_ids = set()
        if self.ids:
            open_ids = set(
                Attendance.search(
                    [
                        ("employee_id", "in", self.ids),
                        ("check_out", "=", False),
                    ]
                )
                .mapped("employee_id")
                .ids
            )
        for employee in self:
            employee.lr_has_open_attendance = employee.id in open_ids

    def _lr_open_attendance(self):
        """Asistencia abierta unica; falla si hay datos inconsistentes."""
        self.ensure_one()
        if not self.active:
            raise AccessError(self.env._("El empleado esta archivado."))
        if self.company_id and self.company_id not in self.env.companies:
            raise AccessError(
                self.env._("El empleado pertenece a otra compania.")
            )
        attendances = (
            self.env["hr.attendance"]
            .sudo()
            .search(
                [
                    ("employee_id", "=", self.id),
                    ("check_out", "=", False),
                ],
                order="check_in desc",
            )
        )
        if len(attendances) > 1:
            raise AccessError(
                self.env._(
                    "El empleado tiene mas de una asistencia abierta. "
                    "Avisa a un encargado."
                )
            )
        return attendances

    def _lr_has_open_attendance(self):
        return bool(self._lr_open_attendance())

    def _lr_has_confirmed_shift(self, config):
        self.ensure_one()
        if not config:
            return False
        now = fields.Datetime.now()
        return bool(
            self.env["lr.turno.asignado"]
            .sudo()
            .search_count(
                [
                    ("employee_id", "=", self.id),
                    ("config_id", "=", config.id),
                    ("state", "=", "published"),
                    ("employee_confirmed", "=", True),
                    ("active", "=", True),
                    ("check_in_planned", "<=", now),
                    ("check_out_planned", ">=", now),
                ]
            )
        )

    def _lr_check_pos_authorization(self, config, capability=None, require_shift=False):
        """Autorizacion central para operar en un POS (B2/B6 + asistencia)."""
        self.ensure_one()
        if not config:
            raise AccessError(self.env._("El punto de venta no es valido."))
        if not self.active:
            raise AccessError(self.env._("El empleado esta archivado."))
        if (
            self.company_id
            and config.company_id
            and self.company_id != config.company_id
        ):
            raise AccessError(
                self.env._("El empleado pertenece a otra compania.")
            )
        if not self._lr_actor_open_session(self, config):
            raise AccessError(
                self.env._("El empleado no esta logueado en esta sesion de caja.")
            )
        if self._lr_effective_role(config, self) == "none":
            raise AccessError(
                self.env._("Este empleado no puede tomar ordenes en este POS.")
            )
        if capability and not self._lr_has_capability(capability, config=config):
            raise AccessError(
                self.env._("Este empleado no puede tomar ordenes en este POS.")
            )
        if not self._lr_has_open_attendance():
            raise AccessError(self.env._(MSG_NO_SHIFT))
        if require_shift and not self._lr_has_confirmed_shift(config):
            raise AccessError(self.env._(MSG_NEEDS_OVERRIDE))
        return True

    @api.model
    def lr_pos_status(self, config_id):
        """RPC publico de solo lectura para la pantalla de inicio de turno.

        Odoo rechaza por RPC los metodos con guion bajo; el contrato y la
        logica viven en `_lr_pos_status` y se conserva para llamadas Python.
        """
        return self._lr_pos_status(config_id)

    @api.model
    def _lr_pos_status(self, config_id):
        """Estado de turno del empleado logueado para la pantalla de inicio."""
        try:
            config_id = int(config_id)
        except (TypeError, ValueError):
            raise AccessError(self.env._("El punto de venta no es valido."))
        config = self.env["pos.config"].browse(config_id).exists()
        if not config:
            raise AccessError(self.env._("El punto de venta no es valido."))
        if config.company_id not in self.env.companies:
            raise AccessError(
                self.env._("No tienes acceso a la compania de este POS.")
            )
        actor = self.env["hr.employee"]
        cashier_id = self.env.context.get("current_cashier_id")
        user_employee = self.env.user.employee_id
        if cashier_id:
            candidate = (
                self.env["hr.employee"].sudo().browse(cashier_id).exists()
            )
            if (
                candidate
                and candidate.active
                and candidate.company_id == config.company_id
                and self._lr_actor_open_session(candidate, config)
            ):
                # El terminal sin empleado y el encargado pueden consultar
                # al cajero seleccionado; un cajero normal solo el propio.
                allowed = self.env.user.lr_is_pos_manager() or (
                    candidate.id == user_employee.id
                    if user_employee
                    else (
                        not candidate.user_id
                        or candidate.user_id.id == self.env.uid
                    )
                )
                if allowed:
                    actor = candidate
            if not actor:
                # Un candidato rechazado (p. ej. cajero normal pidiendo a
                # otro empleado) no debe reentrar por el fallback: se ignora
                # el contexto y se resuelve el actor propio o el terminal.
                actor = (
                    self.env["hr.employee"]
                    .with_context(current_cashier_id=None)
                    ._lr_actor_employee(config)
                )
        else:
            actor = self._lr_actor_employee(config)
        empty = {
            "employee_id": False,
            "attendance_state": "checked_out",
            "check_in": False,
            "turno_pending": False,
            "has_open_attendance": False,
            "can_operate": False,
        }
        if not actor:
            return empty
        try:
            attendance = actor._lr_open_attendance()[:1]
        except AccessError:
            attendance = False
        has_open = bool(attendance)
        session = actor._lr_actor_open_session(actor, config)
        role_ok = actor._lr_effective_role(config, actor) != "none"
        can_operate = bool(
            has_open
            and session
            and role_ok
            and actor._lr_has_capability("lr_can_take_orders", config=config)
        )
        return {
            "employee_id": actor.id,
            "attendance_state": "checked_in" if has_open else "checked_out",
            "check_in": fields.Datetime.to_string(attendance.check_in)
            if attendance and attendance.check_in
            else False,
            "turno_pending": self._lr_pending_shift_dict(actor, config),
            "has_open_attendance": bool(has_open),
            "can_operate": can_operate,
        }

    @api.model
    def _lr_pending_shift_dict(self, actor, config):
        now = fields.Datetime.now()
        turno = (
            self.env["lr.turno.asignado"]
            .sudo()
            .search(
                [
                    ("employee_id", "=", actor.id),
                    ("config_id", "=", config.id),
                    ("state", "=", "published"),
                    ("employee_confirmed", "=", False),
                    ("active", "=", True),
                    ("check_out_planned", ">=", now),
                ],
                order="check_in_planned asc",
                limit=1,
            )
        )
        if not turno:
            return False
        return {
            "turno_id": turno.id,
            "check_in": fields.Datetime.to_string(turno.check_in_planned)[:16],
            "check_out": fields.Datetime.to_string(turno.check_out_planned)[:16],
            "confirmed": False,
        }
