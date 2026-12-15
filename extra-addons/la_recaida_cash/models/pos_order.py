from odoo import api, models
from odoo.exceptions import AccessError

from odoo.addons.la_recaida_employees.models._security import _LR_SKIP_CAPACITY


class PosOrder(models.Model):
    _inherit = "pos.order"

    def _lr_check_open_drawer(self, config, session, payments):
        """Require an open drawer for cash only when the POS opts in."""
        if not config or not config.lr_require_open_drawer or not payments:
            return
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

    def _lr_check_cash_pay_capability(self, vals):
        if self.env.context.get("lr_skip_capacity_check") is _LR_SKIP_CAPACITY:
            return
        payments = vals.get("payment_ids")
        if not payments or not any(command[0] in (0, 1, 4) for command in payments):
            return
        method_ids = [
            command[2].get("payment_method_id")
            for command in payments
            if command[0] in (0, 1) and isinstance(command[2], dict)
        ]
        cash_methods = self.env["pos.payment.method"].browse(
            [method_id for method_id in method_ids if method_id]
        )
        if not cash_methods.filtered(lambda method: method.type == "cash"):
            return
        config = self.mapped("config_id")[:1]
        actor = self.env["hr.employee"]._lr_actor_employee(config)
        if not actor:
            return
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
        if self.env.context.get("lr_skip_capacity_check") is not _LR_SKIP_CAPACITY:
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
