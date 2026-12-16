import json

from odoo import api, fields, models

PAID_STATES = ("paid", "done", "invoiced")


class PosOrderLine(models.Model):
    _inherit = "pos.order.line"

    lr_is_tip = fields.Boolean(
        string="Es propina",
        compute="_compute_lr_is_tip",
        store=True,
        index=True,
        help="La propina es una línea del producto configurado en el POS; "
        "no se toma de pos.order.tip_amount, que el core no llena.",
    )
    lr_employee_id = fields.Many2one(
        "hr.employee",
        string="Empleado de la cuenta",
        related="order_id.employee_id",
        store=True,
        index=True,
    )
    lr_order_date = fields.Datetime(
        string="Fecha de la cuenta",
        related="order_id.date_order",
        store=True,
        index=True,
        help="Fecha de la cuenta para filtrar líneas por periodo.",
    )
    lr_session_id = fields.Many2one(
        "pos.session",
        string="Sesión",
        related="order_id.session_id",
        store=True,
        index=True,
        help="Sesión de la cuenta; permite conciliar propinas y pagos por turno.",
    )
    lr_audit_kds_wait_minutes = fields.Float(
        string="Espera KDS (min)",
        compute="_compute_lr_audit_kds_minutes",
        store=True,
        digits=(10, 2),
        help="Minutos entre el envío a estación y el inicio de preparación.",
    )
    lr_audit_kds_prep_minutes = fields.Float(
        string="Preparación KDS (min)",
        compute="_compute_lr_audit_kds_minutes",
        store=True,
        digits=(10, 2),
        help="Minutos entre el inicio de preparación y el aviso de listo.",
    )
    lr_audit_kds_total_minutes = fields.Float(
        string="Total KDS (min)",
        compute="_compute_lr_audit_kds_minutes",
        store=True,
        digits=(10, 2),
        help="Minutos entre el envío a estación y la entrega.",
    )

    @api.depends("kds_sent_at", "kds_started_at", "kds_ready_at", "kds_done_at")
    def _compute_lr_audit_kds_minutes(self):
        for line in self:
            line.lr_audit_kds_wait_minutes = line._lr_minutes_between(
                line.kds_sent_at, line.kds_started_at
            )
            line.lr_audit_kds_prep_minutes = line._lr_minutes_between(
                line.kds_started_at, line.kds_ready_at
            )
            line.lr_audit_kds_total_minutes = line._lr_minutes_between(
                line.kds_sent_at, line.kds_done_at
            )

    @api.model
    def _lr_minutes_between(self, start, end):
        """Minutos entre dos marcas; 0 si falta alguna o el orden no cuadra."""
        if not start or not end or end < start:
            return 0.0
        return round((end - start).total_seconds() / 60.0, 2)

    # Solo depende del producto de la línea: el flag se fija al crear la línea
    # y no cambia cuando se modifica la config de propina del POS. Así una venta
    # histórica no se reclasifica al cambiar tip_product_id o iface_tipproduct.
    @api.depends("product_id")
    def _compute_lr_is_tip(self):
        for line in self:
            config = line.order_id.config_id
            line.lr_is_tip = bool(
                config.iface_tipproduct
                and config.tip_product_id
                and line.product_id == config.tip_product_id
            )

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        for line in lines:
            if (line.discount or 0.0) >= 100.0 - 1e-6:
                self._lr_log_comp(line)
        return lines

    def _lr_log_comp(self, line):
        """Registra una cortesía (descuento del 100 %)."""
        order = line.order_id
        config = order.config_id
        actor = self.env["hr.employee"]._lr_actor_employee(config)
        reason = (self.env.context.get("lr_approval_reason") or "").strip()
        approver = self.env["hr.employee"]
        pin = self.env.context.get("lr_approver_pin")
        if actor:
            if pin and reason:
                approver = self.env["hr.employee"]._lr_approver_from_pin(
                    str(pin), "lr_can_discount", config
                )
            if not approver and actor._lr_has_capability(
                "lr_can_discount", config=config
            ):
                approver = actor
        self.env["lr.pos.operation"].log(
            "comp",
            source_order_id=order.id,
            line_ids=[(6, 0, [line.id])],
            requester_id=actor.id if actor else False,
            approver_id=approver.id if approver else False,
            reason=(reason or "Cortesía")[:255],
            payload=(
                f"line={line.id} discount={line.discount} "
                f"product={line.product_id.display_name} qty={line.qty}"
            ),
        )

    def write(self, vals):
        tracked = bool({"price_unit", "qty"} & set(vals))
        discount_tracked = "discount" in vals
        discount_before = (
            {line.id: line.discount or 0.0 for line in self}
            if discount_tracked
            else {}
        )
        before = (
            {
                line.id: (
                    line.price_subtotal_incl,
                    line.qty,
                    line.price_unit,
                )
                for line in self
                if line.lr_is_tip
            }
            if tracked
            else {}
        )
        result = super().write(vals)
        if discount_tracked:
            for line in self:
                was = discount_before.get(line.id, 0.0)
                now = line.discount or 0.0
                if now >= 100.0 - 1e-6 and was < 100.0 - 1e-6:
                    self._lr_log_comp(line)
        if tracked:
            for line in self:
                values = before.get(line.id)
                if not values or not line.lr_is_tip:
                    continue
                order = line.order_id
                if order.state not in PAID_STATES or not order.is_tipped:
                    continue
                old_incl, old_qty, old_price = values
                delta = order.currency_id.round(
                    (line.price_subtotal_incl or 0.0) - (old_incl or 0.0)
                )
                if not delta:
                    continue
                self.env["lr.audit.event"]._lr_log(
                    "tip_edited",
                    employee_id=order.employee_id.id,
                    session_id=order.session_id.id,
                    config_id=order.config_id.id,
                    order_id=order.id,
                    line_id=line.id,
                    amount=delta,
                    currency_id=order.currency_id.id,
                    reason_note="Propina modificada después del cobro",
                    prev_value=json.dumps(
                        {"qty": old_qty, "price_unit": old_price, "total": old_incl}
                    ),
                    new_value=json.dumps(
                        {
                            "qty": line.qty,
                            "price_unit": line.price_unit,
                            "total": line.price_subtotal_incl,
                        }
                    ),
                    company_id=order.company_id.id,
                )
        return result

    def unlink(self):
        victims = {
            line.id: {
                "amount": line.price_subtotal_incl,
                "employee_id": line.order_id.employee_id.id,
                "session_id": line.order_id.session_id.id,
                "config_id": line.order_id.config_id.id,
                "order_id": line.order_id.id,
                "currency_id": line.order_id.currency_id.id,
                "company_id": line.order_id.company_id.id,
            }
            for line in self
            if line.lr_is_tip
            and line.order_id.state in PAID_STATES
            and line.order_id.is_tipped
            and line.order_id.exists()
        }
        result = super().unlink()
        for data in victims.values():
            self.env["lr.audit.event"]._lr_log(
                "tip_removed",
                employee_id=data["employee_id"],
                session_id=data["session_id"],
                config_id=data["config_id"],
                order_id=data["order_id"],
                amount=data["amount"],
                currency_id=data["currency_id"],
                reason_note="Propina eliminada de una cuenta cobrada",
                company_id=data["company_id"],
            )
        return result
