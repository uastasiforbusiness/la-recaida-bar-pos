from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError


# Campos de depósito que solo un encargado puede modificar, nunca tras el cierre.
_LR_DEPOSIT_INTERNAL = object()
_LR_DEPOSIT_FIELDS = (
    "lr_deposit_amount",
    "lr_deposit_registered",
    "lr_deposit_date",
    "lr_deposit_by_id",
    "lr_deposit_note",
)


class PosSession(models.Model):
    _inherit = "pos.session"

    lr_deposit_amount = fields.Monetary(
        string="Deposito al banco", currency_field="currency_id", copy=False
    )
    lr_deposit_registered = fields.Boolean(
        string="Deposito registrado", default=False, copy=False
    )
    lr_deposit_date = fields.Datetime(
        string="Fecha de deposito", readonly=True, copy=False
    )
    lr_deposit_by_id = fields.Many2one(
        "res.users", string="Deposito registrado por", ondelete="set null", copy=False
    )
    lr_deposit_note = fields.Text(string="Nota de deposito", copy=False)
    lr_day_complete = fields.Boolean(
        string="Dia completo (cerrado con deposito)",
        compute="_compute_lr_day_complete",
        store=True,
    )

    @api.depends("state", "lr_deposit_registered")
    def _compute_lr_day_complete(self):
        for session in self:
            session.lr_day_complete = bool(
                session.state == "closed" and session.lr_deposit_registered
            )

    def write(self, vals):
        deposit_fields = set(vals) & set(_LR_DEPOSIT_FIELDS)
        if deposit_fields:
            if not self.env.user.lr_is_pos_manager():
                raise AccessError(
                    self.env._(
                        "Solo un encargado puede registrar o modificar el deposito de sesion."
                    )
                )
            closed = self.filtered(lambda session: session.state == "closed")
            if (
                closed
                and self.env.context.get("lr_deposit_internal")
                is not _LR_DEPOSIT_INTERNAL
            ):
                raise AccessError(
                    self.env._(
                        "No se puede modificar el deposito de una sesion ya cerrada."
                    )
                )
        return super().write(vals)

    def lr_register_deposit(self, amount, note=False):
        """Register the bank deposit for a closed POS session."""
        self.ensure_one()
        if not self.env.user.lr_is_pos_manager():
            raise AccessError(self.env._("Solo un encargado puede registrar el deposito."))
        if self.state != "closed":
            raise UserError(
                self.env._("El deposito se registra despues de cerrar la sesion.")
            )
        if amount is None or float(amount) < 0:
            raise UserError(self.env._("El deposito no puede ser negativo."))
        self.with_context(lr_deposit_internal=_LR_DEPOSIT_INTERNAL).write(
            {
                "lr_deposit_amount": self.currency_id.round(float(amount)),
                "lr_deposit_registered": True,
                "lr_deposit_date": fields.Datetime.now(),
                "lr_deposit_by_id": self.env.user.id,
                "lr_deposit_note": note or False,
            }
        )
        return True

    def close_session_from_ui(self, payment_method_closing=None):
        if payment_method_closing is None:
            payment_method_closing = {}
        if self.config_id and self.config_id.lr_drawer_block_clocked_in:
            logged_ids = self.sudo().logged_employee_ids.ids
            attendances = self.env["hr.attendance"].sudo().search(
                [
                    ("employee_id", "in", logged_ids),
                    ("check_out", "=", False),
                ]
            )
            if attendances:
                names = ", ".join(attendances.employee_id.mapped("name")[:5])
                raise UserError(
                    self.env._(
                        "Hay empleados sin registrar salida: %s. "
                        "Registra su salida o apaga el bloqueo en configuracion."
                    )
                    % names
                )
        return super().close_session_from_ui(payment_method_closing)

    def get_closing_control_data(self):
        """Redact expected cash unless the authenticated cashier can close blindly."""
        data = super().get_closing_control_data()
        actor = self._lr_closing_actor()
        if not actor or actor._lr_has_capability(
            "lr_blind_cash_close", config=self.config_id
        ):
            return data
        cash = data.get("default_cash_details")
        if cash:
            # `moves` se conserva: son los movimientos que el cajero ya
            # registró y la pantalla de cierre los necesita para operar.
            for key in (
                "amount",
                "opening",
                "payment_amount",
                "amount_per_employee",
                "moves_per_employee",
            ):
                cash.pop(key, None)
            cash["blind"] = True
        return data

    def _lr_closing_actor(self):
        """Resolve the cashier from this authenticated POS session."""
        cashier_id = self.env.context.get("current_cashier_id")
        try:
            cashier_id = int(cashier_id)
        except (TypeError, ValueError):
            cashier_id = False
        if cashier_id:
            cashier = self.env["hr.employee"].sudo().browse(cashier_id).exists()
            if cashier and cashier in self.sudo().logged_employee_ids:
                return cashier
        return self.env["hr.employee"]._lr_actor_employee(self.config_id)
