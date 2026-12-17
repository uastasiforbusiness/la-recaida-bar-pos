from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.la_recaida_employees.models.pos_authorization import MSG_NO_SHIFT


class LrPosCashDrawer(models.Model):
    _name = "lr.pos.cash.drawer"
    _description = "Gaveta de efectivo por empleado"
    _order = "started_at desc, id desc"

    session_id = fields.Many2one(
        "pos.session", string="Sesion POS", required=True, ondelete="cascade", index=True
    )
    config_id = fields.Many2one(
        "pos.config", related="session_id.config_id", store=True, readonly=True
    )
    company_id = fields.Many2one(
        "res.company", related="session_id.company_id", store=True, readonly=True
    )
    currency_id = fields.Many2one(
        "res.currency", related="session_id.currency_id", store=True, readonly=True
    )
    employee_id = fields.Many2one(
        "hr.employee", string="Empleado", required=True, ondelete="restrict", index=True
    )
    state = fields.Selection(
        [
            ("open", "Abierta"),
            ("paused", "Por contar"),
            ("closed", "Cerrada"),
        ],
        string="Estado",
        required=True,
        default="open",
    )
    opening_amount = fields.Monetary(
        string="Fondo inicial", required=True, default=0.0, currency_field="currency_id"
    )
    expected_amount = fields.Monetary(
        string="Efectivo esperado", readonly=True, copy=False, currency_field="currency_id"
    )
    counted_amount = fields.Monetary(
        string="Efectivo contado", copy=False, currency_field="currency_id"
    )
    difference_amount = fields.Monetary(
        string="Diferencia (sobrante/faltante)",
        readonly=True,
        copy=False,
        currency_field="currency_id",
    )
    started_at = fields.Datetime(
        string="Apertura", required=True, default=lambda self: fields.Datetime.now()
    )
    paused_at = fields.Datetime(string="Pausa para conteo", readonly=True, copy=False)
    closed_at = fields.Datetime(string="Cierre", readonly=True, copy=False)
    counted_by_id = fields.Many2one(
        "hr.employee", string="Contada por", ondelete="set null", copy=False
    )
    note = fields.Text(string="Nota de conteo")

    @api.constrains("session_id", "state")
    def _lr_check_single_active_drawer(self):
        for drawer in self:
            if drawer.state not in ("open", "paused"):
                continue
            active = self.env["lr.pos.cash.drawer"].search(
                [
                    ("session_id", "=", drawer.session_id.id),
                    ("state", "in", ("open", "paused")),
                    ("id", "!=", drawer.id),
                ],
                limit=1,
            )
            if active:
                raise UserError(
                    self.env._(
                        "Ya hay una gaveta activa en esta sesion (%s). "
                        "Cierrala antes de abrir otra."
                    )
                    % active.employee_id.name
                )

    def write(self, vals):
        if any(drawer.state == "closed" for drawer in self):
            raise UserError(self.env._("Una gaveta cerrada no se modifica."))
        return super().write(vals)

    def unlink(self):
        if any(drawer.state == "closed" for drawer in self):
            raise UserError(self.env._("Una gaveta cerrada no se borra."))
        return super().unlink()

    @api.model
    def _lr_active_for_session(self, session):
        """Gaveta abierta o por contar de la sesion (vacia si no hay)."""
        if not session:
            return self.env["lr.pos.cash.drawer"]
        return self.search(
            [
                ("session_id", "=", session.id),
                ("state", "in", ("open", "paused")),
            ],
            limit=1,
        )

    def _lr_actor(self):
        return self.env["hr.employee"]._lr_actor_employee(self.config_id)

    def _lr_check_owner_or_manager(self, capability):
        """Dueno de la gaveta, encargado logueado o PIN de encargado."""
        actor = self._lr_actor()
        if actor and not actor._lr_has_open_attendance():
            raise AccessError(self.env._(MSG_NO_SHIFT))
        if self.employee_id and not self.employee_id._lr_has_open_attendance():
            raise AccessError(self.env._(MSG_NO_SHIFT))
        if actor and actor == self.employee_id:
            return actor
        config = self.config_id
        if (
            actor
            and actor._lr_effective_role(config, actor) == "manager"
            and actor._lr_has_capability(capability, config=config)
        ):
            return actor
        if self.env.context.get("lr_pos_manager_console") and (
            self.env.user.lr_is_pos_manager()
        ):
            return actor
        approver, reason = self.env["hr.employee"]._lr_approver_from_context(
            capability, config
        )
        if approver:
            if actor and actor != approver:
                self.env["hr.employee"]._lr_log_approval(
                    "cash_override",
                    actor,
                    approver,
                    reason,
                    session=self.session_id,
                    payload=f"drawer={self.id} employee={self.employee_id.id}",
                )
            return approver
        raise AccessError(
            self.env._(
                "Solo el dueno de la gaveta o un encargado puede operar esta gaveta."
            )
        )

    def _lr_expected_at(self, end_at):
        """Esperado segun la misma definicion del cierre del core.

        Ventas en efectivo de ordenes no facturadas entre apertura y
        `end_at`, mas entradas/salidas de efectivo de la sesion en la
        misma ventana, sobre el fondo inicial de la gaveta.
        """
        self.ensure_one()
        end_at = end_at or fields.Datetime.now()
        payments = self.env["pos.payment"].search(
            [
                ("session_id", "=", self.session_id.id),
                ("payment_method_id.type", "=", "cash"),
                ("payment_date", ">=", self.started_at),
                ("payment_date", "<=", end_at),
            ]
        )
        payments = payments.filtered(
            lambda payment: not payment.pos_order_id.is_singly_invoiced
            and not payment.pos_order_id.is_globally_invoiced
        )
        moves = self.session_id.bank_statement_line_ids.filtered(
            lambda line: self.started_at <= line.create_date <= end_at
        )
        total = (
            self.opening_amount
            + sum(payments.mapped("amount"))
            + sum(moves.mapped("amount"))
        )
        return self.currency_id.round(total)

    @api.model
    def lr_open_drawer(self, session_id, employee_id, opening_amount=None):
        """Abre la gaveta de un empleado en una sesion abierta."""
        session = self.env["pos.session"].browse(session_id).exists()
        employee = self.env["hr.employee"].browse(employee_id).exists()
        if not session or not employee:
            raise UserError(self.env._("La sesion o el empleado no son validos."))
        if session.state != "opened":
            raise UserError(self.env._("La sesion POS no esta abierta."))
        if employee.id not in session.sudo().logged_employee_ids.ids:
            raise AccessError(
                self.env._("El empleado no esta logueado en esta sesion de caja.")
            )
        if not employee._lr_has_open_attendance():
            raise AccessError(self.env._(MSG_NO_SHIFT))
        if not (
            employee._lr_has_capability(
                "lr_can_cash_in_out", config=session.config_id
            )
            or employee._lr_has_capability(
                "lr_can_close_session", config=session.config_id
            )
        ):
            raise AccessError(
                self.env._(
                    "Este empleado no puede operar la gaveta en este POS."
                )
            )
        active = self._lr_active_for_session(session)
        if active:
            raise UserError(
                self.env._(
                    "Ya hay una gaveta activa en esta sesion (%s). "
                    "Cierrala antes de abrir otra."
                )
                % active.employee_id.name
            )
        if opening_amount is None:
            previous = self.search(
                [("session_id", "=", session.id), ("state", "=", "closed")],
                order="started_at desc, id desc",
                limit=1,
            )
            if previous and previous.counted_amount is not False:
                opening_amount = previous.counted_amount
            else:
                opening_amount = session.config_id.lr_cash_float_amount or 0.0
        return self.create(
            {
                "session_id": session.id,
                "employee_id": employee.id,
                "opening_amount": opening_amount,
            }
        )

    def lr_pause(self):
        """Pasa la gaveta a por-contar y fija el esperado a este momento."""
        self.ensure_one()
        if self.state != "open":
            raise UserError(self.env._("Solo una gaveta abierta puede pausarse."))
        self._lr_check_owner_or_manager("lr_can_close_session")
        now = fields.Datetime.now()
        self.write(
            {
                "state": "paused",
                "paused_at": now,
                "expected_amount": self._lr_expected_at(now),
            }
        )
        return self

    def lr_close(self, counted_amount, note=False):
        """Cierra la gaveta con el conteo fisico; la diferencia queda registrada."""
        self.ensure_one()
        if self.state == "closed":
            raise UserError(self.env._("Esta gaveta ya esta cerrada."))
        if counted_amount is None or float(counted_amount) < 0:
            raise UserError(self.env._("El conteo no puede ser negativo."))
        actor = self._lr_check_owner_or_manager("lr_can_close_session")
        counted = self.currency_id.round(float(counted_amount))
        if self.state == "paused":
            expected = self.expected_amount
            paused_at = self.paused_at
        else:
            paused_at = self.paused_at
            expected = self._lr_expected_at(fields.Datetime.now())
        difference = self.currency_id.round(counted - expected)
        clean_note = (note or "").strip()
        if (
            self.config_id.lr_drawer_require_note
            and difference
            and len(clean_note) < 3
        ):
            raise UserError(
                self.env._(
                    "Hay diferencia de efectivo: escribe el motivo del conteo."
                )
            )
        self.write(
            {
                "state": "closed",
                "closed_at": fields.Datetime.now(),
                "paused_at": paused_at,
                "counted_amount": counted,
                "counted_by_id": actor.id if actor else self.employee_id.id,
                "expected_amount": expected,
                "difference_amount": difference,
                "note": clean_note or False,
            }
        )
        return self
