from odoo import api, fields, models

PAID_STATES = ("paid", "done")


class PosSession(models.Model):
    _inherit = "pos.session"

    lr_audit_order_total = fields.Monetary(
        string="Total de cuentas",
        compute="_compute_lr_audit_reconciliation",
        currency_field="currency_id",
        help="Suma de pos.order.amount_total de la sesión (IVA y propina incluidos).",
    )
    lr_audit_payment_total = fields.Monetary(
        string="Pagos cobrados",
        compute="_compute_lr_audit_reconciliation",
        currency_field="currency_id",
        help="Suma de los pagos, con el cambio como pago negativo.",
    )
    lr_audit_change_total = fields.Monetary(
        string="Cambio entregado",
        compute="_compute_lr_audit_reconciliation",
        currency_field="currency_id",
    )
    lr_audit_tax_total = fields.Monetary(
        string="IVA",
        compute="_compute_lr_audit_reconciliation",
        currency_field="currency_id",
    )
    lr_audit_tip_total = fields.Monetary(
        string="Propinas",
        compute="_compute_lr_audit_reconciliation",
        currency_field="currency_id",
    )
    lr_audit_difference = fields.Monetary(
        string="Diferencia pagos − cuentas",
        compute="_compute_lr_audit_reconciliation",
        currency_field="currency_id",
        help="Debe ser cero (I2: Σ pagos = total). Distinto de cero es un hallazgo.",
    )
    lr_audit_balanced = fields.Boolean(
        string="Cuadra",
        compute="_compute_lr_audit_reconciliation",
    )

    @api.depends(
        "order_ids.amount_total",
        "order_ids.amount_tax",
        "order_ids.payment_ids.amount",
    )
    def _compute_lr_audit_reconciliation(self):
        """Conciliación viva: el corte se recalcula desde cuentas y pagos.

        No se guarda en la sesión a propósito: un reporte de auditoría que se
        queda viejo es peor que uno lento, y aquí son dos consultas por lote.
        """
        if not self:
            return
        ids = self.ids
        Order = self.env["pos.order"].with_context(active_test=False)
        order_data = {}
        for session, total, tax in Order._read_group(
            [("session_id", "in", ids), ("state", "in", PAID_STATES)],
            ["session_id"],
            ["amount_total:sum", "amount_tax:sum"],
        ):
            order_data[session.id] = (total or 0.0, tax or 0.0)

        Payment = self.env["pos.payment"]
        payment_data = dict(
            (session.id, amount or 0.0)
            for session, amount in Payment._read_group(
                [("session_id", "in", ids)], ["session_id"], ["amount:sum"]
            )
        )
        change_data = dict(
            (session.id, -(amount or 0.0))
            for session, amount in Payment._read_group(
                [("session_id", "in", ids), ("amount", "<", 0)],
                ["session_id"],
                ["amount:sum"],
            )
        )
        tip_data = dict(
            (session.id, amount or 0.0)
            for session, amount in self.env["pos.order.line"]._read_group(
                [("lr_session_id", "in", ids), ("lr_is_tip", "=", True)],
                ["lr_session_id"],
                ["price_subtotal_incl:sum"],
            )
        )

        for session in self:
            currency = session.currency_id
            orders_total, tax_total = order_data.get(session.id, (0.0, 0.0))
            payments_total = payment_data.get(session.id, 0.0)
            session.lr_audit_order_total = currency.round(orders_total)
            session.lr_audit_tax_total = currency.round(tax_total)
            session.lr_audit_payment_total = currency.round(payments_total)
            session.lr_audit_change_total = currency.round(change_data.get(session.id, 0.0))
            session.lr_audit_tip_total = currency.round(tip_data.get(session.id, 0.0))
            difference = currency.round(payments_total - orders_total)
            session.lr_audit_difference = difference
            session.lr_audit_balanced = currency.is_zero(difference)

    @api.model
    def _search_lr_audit_difference(self, operator, value):
        """Filtro de la lista: pagos que no cuadran con las cuentas.

        La diferencia se calcula en vivo y no es columna de SQL, así que el
        dominio se resuelve en Python sobre las sesiones visibles.
        """
        if operator not in ("=", "!="):
            return NotImplemented
        want_zero = bool(value) if operator == "=" else not value
        matching = [
            session.id
            for session in self.search([])
            if bool(session.lr_audit_balanced) == want_zero
        ]
        return [("id", "in", matching)]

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
