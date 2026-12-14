from odoo import api, fields, models
from odoo.exceptions import UserError


class PosConfig(models.Model):
    _inherit = "pos.config"

    def _lr_drawer_data(self, session):
        # False (no {}) para que el cliente no pinte "Gaveta: undefined":
        # un dict vacio es truthy en JS y `drawer.employee_name` no existe.
        if not session:
            return False
        drawer = self.env["lr.pos.cash.drawer"]._lr_active_for_session(session)
        if not drawer:
            return False
        expected = (
            drawer._lr_expected_at(fields.Datetime.now())
            if drawer.state == "open"
            else drawer.expected_amount
        )
        return {
            "id": drawer.id,
            "employee_id": drawer.employee_id.id,
            "employee_name": drawer.employee_id.name,
            "state": drawer.state,
            "opening_amount": drawer.opening_amount,
            "expected_amount": expected,
        }

    def _lr_close_checklist(self, config, session):
        """Pendientes al cierre de turno: solo avisan, no bloquean (salvo borradores)."""
        if not session:
            return [
                {
                    "key": "session",
                    "label": "Sesion abierta",
                    "severity": "error",
                    "count": 1,
                    "detail": "Sin sesion abierta",
                    "ok": False,
                }
            ]
        items = []

        def add(key, label, severity, count, detail=""):
            items.append(
                {
                    "key": key,
                    "label": label,
                    "severity": severity,
                    "count": count,
                    "detail": detail,
                    "ok": not count,
                }
            )

        drafts = self.env["pos.order"].search_count(
            [("session_id", "=", session.id), ("state", "=", "draft")]
        )
        add(
            "draft_orders",
            "Cuentas en borrador",
            "error",
            drafts,
            "El nucleo bloquea el cierre con borradores" if drafts else "",
        )
        drawer = self._lr_drawer_data(session)
        add(
            "drawer",
            "Gaveta por contar",
            "warning",
            1 if drawer else 0,
            (
                "%s (%s)"
                % (
                    drawer.get("employee_name", ""),
                    "Abierta" if drawer.get("state") == "open" else "Por contar",
                )
                if drawer
                else ""
            ),
        )
        logged_ids = session.sudo().logged_employee_ids.ids
        attendances = self.env["hr.attendance"].sudo().search(
            [
                ("employee_id", "in", logged_ids),
                ("check_out", "=", False),
            ]
        )
        add(
            "clocked_in",
            "Empleados sin registrar salida",
            "warning",
            len(attendances),
            ", ".join(attendances.employee_id.mapped("name")[:5]),
        )
        tipped = self.env["pos.order"].search_count(
            [
                ("session_id", "=", session.id),
                ("state", "=", "paid"),
                ("tip_amount", ">", 0),
            ]
        )
        add("tipped_paid", "Propinas por liquidar", "warning", tipped)
        paid = self.env["pos.order"].search_count(
            [("session_id", "=", session.id), ("state", "=", "paid")]
        )
        add(
            "paid_pending",
            "Pagadas por cerrarse con la sesion",
            "info",
            paid,
            "Se cierran al cerrar la sesion" if paid else "",
        )
        if session.state == "closed":
            required = config.lr_drawer_deposit_required
            add(
                "deposit",
                "Deposito al banco",
                "warning" if required else "info",
                1 if required and not session.lr_deposit_registered else 0,
                ""
                if session.lr_deposit_registered
                else ("Registralo en Reportes" if required else "No requerido"),
            )
        else:
            add(
                "deposit",
                "Deposito al banco",
                "warning",
                0,
                "Se registra al cerrar la sesion",
            )
        return items

    @api.model
    def lr_open_drawer_for_employee(self, config_id, employee_id):
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
        try:
            employee_id = int(employee_id or 0)
        except (TypeError, ValueError):
            employee_id = 0
        if not employee_id:
            raise UserError(self.env._("Selecciona un empleado para la gaveta."))
        session = self.env["pos.session"].search(
            [("config_id", "=", config.id), ("state", "=", "opened")], limit=1
        )
        if not session:
            raise UserError(self.env._("No hay sesion abierta en este POS."))
        self.env["lr.pos.cash.drawer"].lr_open_drawer(session.id, employee_id)
        return self._lr_drawer_data(session)

    @api.model
    def lr_close_drawer(self, config_id, drawer_id, counted_amount):
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
        try:
            drawer_id = int(drawer_id or 0)
            counted_amount = float(counted_amount)
        except (TypeError, ValueError):
            raise UserError(self.env._("Los datos de la gaveta no son validos."))
        drawer = self.env["lr.pos.cash.drawer"].browse(drawer_id).exists()
        if not drawer or drawer.config_id != config:
            raise UserError(self.env._("La gaveta no pertenece a este POS."))
        drawer.with_context(lr_pos_manager_console=True).lr_close(counted_amount)
        return {
            "id": drawer.id,
            "state": drawer.state,
            "expected_amount": drawer.expected_amount,
            "counted_amount": drawer.counted_amount,
            "difference_amount": drawer.difference_amount,
        }

    @api.model
    def lr_register_deposit(self, config_id, session_id, amount, note=False):
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
        try:
            session_id = int(session_id or 0)
            amount = float(amount)
        except (TypeError, ValueError):
            raise UserError(self.env._("Los datos del deposito no son validos."))
        session = self.env["pos.session"].browse(session_id).exists()
        if not session or session.config_id != config:
            raise UserError(self.env._("La sesion no pertenece a este POS."))
        session.lr_register_deposit(amount, note or False)
        return {
            "id": session.id,
            "deposit_amount": session.lr_deposit_amount,
            "deposit_registered": session.lr_deposit_registered,
            "deposit_date": fields.Datetime.to_string(session.lr_deposit_date)
            if session.lr_deposit_date
            else "",
            "day_complete": session.lr_day_complete,
        }
