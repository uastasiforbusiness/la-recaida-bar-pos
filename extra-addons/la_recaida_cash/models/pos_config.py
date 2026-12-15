from odoo import api, fields, models
from odoo.exceptions import UserError


class PosConfig(models.Model):
    _inherit = "pos.config"

    lr_cash_float_amount = fields.Monetary(
        string="Fondo fijo de gaveta",
        default=0.0,
        currency_field="currency_id",
        help="Efectivo inicial sugerido al abrir la gaveta de un empleado.",
    )
    lr_drawer_require_note = fields.Boolean(
        string="Exigir nota si hay diferencia en gaveta",
        default=True,
        help="Al contar hay sobrante o faltante, la nota del conteo es obligatoria.",
    )
    lr_drawer_deposit_required = fields.Boolean(
        string="Exigir deposito al banco al cerrar el dia",
        default=True,
        help="El checklist marca el deposito como pendiente hasta registrarlo.",
    )
    lr_drawer_block_clocked_in = fields.Boolean(
        string="Bloquear cierre con empleados sin salida",
        default=False,
        help="Si esta apagado, el checklist solo avisa (comportamiento normal).",
    )
    lr_require_open_drawer = fields.Boolean(
        string="Exigir gaveta abierta para cobrar efectivo",
        default=False,
        help="Si esta activo, un pago en efectivo exige una gaveta abierta "
        "en la sesion. Apagado por defecto para no bloquear el cobro.",
    )

    def _lr_drawer_data(self, session):
        # False (no {}) evita que la UI pinte "Gaveta: undefined".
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

    @api.model
    def lr_open_drawer_for_employee(self, config_id, employee_id):
        self._lr_pos_require_manager()
        config = self._lr_pos_config(config_id)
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
        self._lr_pos_require_manager()
        config = self._lr_pos_config(config_id)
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
        self._lr_pos_require_manager()
        config = self._lr_pos_config(config_id)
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
