from odoo import models
from odoo.exceptions import AccessError, UserError


class PosSession(models.Model):
    _inherit = "pos.session"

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
        """R16: arqueo ciego sin permiso no revela el efectivo esperado.

        El dato se omite en servidor (no solo en la UI): sin `amount`,
        `opening` ni `payment_amount`, el cajero debe contar a ciegas y el
        dialogo no puede prellenar el conteo. `blind` avisa al frontend para
        ocultar las filas de diferencia hasta que haya un conteo tecleado.
        """
        data = super().get_closing_control_data()
        actor = self._lr_closing_actor()
        if not actor:
            return data
        if actor._lr_has_capability(
            "lr_blind_cash_close", config=self.config_id
        ):
            return data
        cash = data.get("default_cash_details")
        if cash:
            cash.pop("amount", None)
            cash.pop("opening", None)
            cash.pop("payment_amount", None)
            cash["blind"] = True
        return data

    def _lr_closing_actor(self):
        """Empleado que cierra caja: manda el cajero con PIN en ESTA sesion.

        El usuario de Odoo suele ser compartido (`res.users.employee_id`
        apunta a un encargado), asi que ese empleado no prueba quien cerro.
        Solo se acepta `current_cashier_id` si el empleado ya se autentico
        en la sesion: el contexto por si solo no puede suplantar a nadie.
        """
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

    def try_cash_in_out(self, _type, amount, reason, partner_id):
        # Decision §4.2.1 (opcion B): el cajero mueve efectivo con su PIN.
        # El core ya valida `_has_cash_move_permission` (extendido en
        # res_users); aqui se exige que el actor este logueado en ESTA sesion
        # y conserve la capacidad.
        actor = self.env["hr.employee"]._lr_actor_employee(self.config_id)
        if actor:
            if actor not in self.logged_employee_ids:
                raise AccessError(
                    self.env._(
                        "El empleado no esta logueado en esta sesion de caja."
                    )
                )
            if not actor._lr_has_capability(
                "lr_can_cash_in_out", config=self.config_id
            ):
                approver, approval_reason = self.env[
                    "hr.employee"
                ]._lr_approver_from_context("lr_can_cash_in_out", self.config_id)
                if not approver:
                    raise AccessError(
                        self.env._("Solo cajero o encargado puede mover efectivo.")
                    )
                self.env["hr.employee"]._lr_log_approval(
                    "cash_override",
                    actor,
                    approver,
                    approval_reason,
                    session=self,
                    payload=f"{_type} amount={amount}",
                )
            drawer = self.env["lr.pos.cash.drawer"]._lr_active_for_session(self)
            if drawer and drawer.state == "open" and actor != drawer.employee_id:
                drawer._lr_check_owner_or_manager("lr_can_cash_in_out")
        return super().try_cash_in_out(_type, amount, reason, partner_id)
