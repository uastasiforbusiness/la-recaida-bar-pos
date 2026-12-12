from odoo import models


class PosSession(models.Model):
    _inherit = "pos.session"

    def close_session_from_ui(self, payment_method_closing=None):
        """R16/auditoría: deja evento por el sobrante o faltante del cierre.

        El arqueo del cierre asienta la diferencia en el extracto, pero antes
        no dejaba rastro en `lr.audit.event`. Aquí se registra el mismo monto
        (contado − esperado) como `drawer_difference`, sin tocar movimientos:
        el asiento lo sigue creando el núcleo.
        """
        self.ensure_one()
        payment_method_closing = payment_method_closing or {}
        cash_pm = self.config_id._get_cash_payment_method()
        expected = False
        if cash_pm:
            statement = self.bank_statement_id
            expected = (
                statement.balance_end
                if statement
                else self.config_id._get_opening_balance()
            )
        was_closed = self.state == "closed"
        result = super().close_session_from_ui(payment_method_closing)
        if (
            not cash_pm
            or was_closed
            or not result.get("status")
            or self.state != "closed"
        ):
            return result
        counted = payment_method_closing.get(
            str(cash_pm.id), payment_method_closing.get(cash_pm.id)
        )
        if counted is None:
            return result
        try:
            counted = float(counted)
        except (TypeError, ValueError):
            return result
        difference = self.currency_id.round(counted - float(expected or 0.0))
        if self.currency_id.is_zero(difference):
            return result
        Event = self.env["lr.audit.event"].sudo()
        # El cierre ocurre una sola vez; el guard evita duplicar si el POS
        # reintenta la llamada después de un corte de red.
        if Event.search_count(
            [
                ("session_id", "=", self.id),
                ("kind_id.code", "=", "drawer_difference"),
                ("origin", "=", "session_close"),
            ]
        ):
            return result
        actor = (
            self._lr_closing_actor()
            if hasattr(self, "_lr_closing_actor")
            else self.env["hr.employee"]._lr_actor_employee()
        )
        kind = "sobrante" if difference > 0 else "faltante"
        Event._lr_log(
            "drawer_difference",
            employee_id=actor.id if actor else False,
            session_id=self.id,
            config_id=self.config_id.id,
            amount=difference,
            currency_id=self.currency_id.id,
            reason_note=(
                f"Cierre de sesión con {kind} de efectivo. "
                "Sin una segunda persona que autorice el cierre."
            ),
            new_value=(
                f"esperado={self.currency_id.round(float(expected or 0.0))} "
                f"contado={self.currency_id.round(counted)}"
            ),
            origin="session_close",
            company_id=self.company_id.id,
        )
        return result
