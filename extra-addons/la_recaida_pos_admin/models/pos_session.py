from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError


# Campos de depósito que solo un encargado puede modificar, y nunca sobre una
# sesión ya cerrada (inmutabilidad de cierre).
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
        # A-2: bloquear escritura de campos de deposito por no-encargados,
        # especialmente sobre sesiones cerradas (inmutabilidad de cierre).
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
        """Registra el deposito bancario de una sesion ya cerrada."""
        self.ensure_one()
        if not self.env.user.lr_is_pos_manager():
            raise AccessError(
                self.env._("Solo un encargado puede registrar el deposito.")
            )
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
