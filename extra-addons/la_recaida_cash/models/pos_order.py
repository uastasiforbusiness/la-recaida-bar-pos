from odoo import api, models
from odoo.exceptions import AccessError

from odoo.addons.la_recaida_employees.models._security import lr_is_skip_capacity
from odoo.addons.la_recaida_employees.models.pos_authorization import MSG_NO_SHIFT


class PosOrder(models.Model):
    _inherit = "pos.order"

    def _lr_check_open_drawer(self, config, session, payments):
        """Require an open drawer for cash only when the POS opts in."""
        if not config or not config.lr_require_open_drawer or not payments:
            return
        if config.module_pos_hr:
            actor = self.env["hr.employee"]._lr_actor_employee(config)
            if not actor:
                raise AccessError(
                    self.env._("El cobro se hace en Punto de venta con un cajero.")
                )
            if not actor._lr_has_open_attendance():
                raise AccessError(self.env._(MSG_NO_SHIFT))
        method_ids = [
            command[2].get("payment_method_id")
            for command in payments
            if command[0] in (0, 1) and isinstance(command[2], dict)
        ]
        methods = self.env["pos.payment.method"].browse(
            [method_id for method_id in method_ids if method_id]
        )
        if not methods.filtered(lambda method: method.type == "cash"):
            return
        drawer = self.env["lr.pos.cash.drawer"]._lr_active_for_session(session)
        if not drawer or drawer.state != "open":
            raise AccessError(
                self.env._("Abre la gaveta antes de cobrar en efectivo.")
            )

    def _lr_cash_implicated_method_ids(self, payments):
        """Métodos de pago que un `payment_ids` puede afectar.

        (0, 1) traen el método en el dict; (4) y (6) enlazan pagos
        existentes; (5) vacía los actuales de la orden.
        """
        method_ids = []
        payment_ids = []
        for command in payments or []:
            if not isinstance(command, (list, tuple)) or not command:
                continue
            op = command[0]
            if op in (0, 1):
                if len(command) > 2 and isinstance(command[2], dict):
                    method_ids.append(command[2].get("payment_method_id"))
            elif op == 4:
                if len(command) > 1:
                    payment_ids.append(command[1])
            elif op == 5:
                method_ids.extend(self.mapped("payment_ids.payment_method_id").ids)
            elif op == 6:
                if len(command) > 2 and isinstance(command[2], (list, tuple)):
                    payment_ids.extend(command[2])
        if payment_ids:
            method_ids.extend(
                self.env["pos.payment"].browse(payment_ids).exists().mapped(
                    "payment_method_id"
                ).ids
            )
        return [method_id for method_id in method_ids if method_id]

    def _lr_check_cash_pay_capability(self, vals):
        if lr_is_skip_capacity(self.env.context):
            return
        payments = vals.get("payment_ids")
        if not payments or not any(
            isinstance(command, (list, tuple))
            and command
            and command[0] in (0, 1, 4, 5, 6)
            for command in payments
        ):
            return
        cash_methods = self.env["pos.payment.method"].browse(
            self._lr_cash_implicated_method_ids(payments)
        )
        if not cash_methods.filtered(lambda method: method.type == "cash"):
            return
        config = self.mapped("config_id")[:1]
        actor = self.env["hr.employee"]._lr_actor_employee(config)
        if not actor:
            if config and config.module_pos_hr:
                raise AccessError(
                    self.env._("El cobro se hace en Punto de venta con un cajero.")
                )
            return
        if not actor._lr_has_open_attendance():
            raise AccessError(self.env._(MSG_NO_SHIFT))
        session = self.mapped("session_id")[:1]
        drawer = self.env["lr.pos.cash.drawer"]._lr_active_for_session(session)
        if config and config.lr_require_open_drawer and not (
            drawer and drawer.state == "open"
        ):
            raise AccessError(self.env._("Abre la gaveta antes de cobrar en efectivo."))
        if drawer and drawer.state == "open" and actor != drawer.employee_id:
            drawer._lr_check_owner_or_manager("lr_can_pay")

    @api.model_create_multi
    def create(self, vals_list):
        # Guarda ANTES de super(): si un cobro en efectivo no tiene gaveta
        # abierta, la orden nunca se crea (mismo patrón que los guards de
        # `la_recaida_employees`). Antes corría post-create y dejaba la orden
        # persistida hasta el rollback explícito del llamante.
        if not lr_is_skip_capacity(self.env.context):
            for vals in vals_list:
                config = self.env["pos.config"].browse(vals.get("config_id"))
                session = self.env["pos.session"].browse(vals.get("session_id"))
                if not config and session:
                    config = session.config_id
                self._lr_check_open_drawer(
                    config,
                    session,
                    vals.get("payment_ids"),
                )
        return super().create(vals_list)

    def write(self, vals):
        # Pre-guards: sin gaveta abierta ni capability, el pago no se aplica.
        if vals.get("payment_ids"):
            for order in self:
                self._lr_check_open_drawer(
                    order.config_id, order.session_id, vals["payment_ids"]
                )
        self._lr_check_cash_pay_capability(vals)
        return super().write(vals)
