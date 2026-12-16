from odoo import api, models

# Tipo de operación del POS -> tipo de evento de auditoría.
KIND_BY_OPERATION = {
    "reservation_create": "reservation_create",
    "reservation_cancel": "reservation_cancel",
    "reservation_no_show": "reservation_no_show",
    "reservation_seat": "reservation_seat",
    "void": "void",
    "delete_sent_line": "line_deleted_sent",
    "discount_override": "discount_override",
    "comp": "comp",
    "price_override": "price_override",
    "refund_override": "refund_override",
    "cancel_override": "cancel_order",
    "cash_override": "cash_out",
    "preset_override": "preset_override",
    "shift_override": "shift_override",
    "transfer_table": "table_transfer",
    "split_check": "check_split",
    "combine_check": "check_merge",
    "undo_split": "undo_split",
    "move_item": "move_item",
    "split_item": "split_item",
    "transfer_server": "transfer_server",
    "fire_course": "fire_course",
    "table_check_requested": "table_check_requested",
    "table_cleaning": "table_cleaning",
    "table_blocked": "table_blocked",
    "table_state_clear": "table_state_clear",
    "table_abandoned": "abandoned_order",
    "inventory_split_rebalance": "inventory_split_rebalance",
    "inventory_reversal": "inventory_reversal",
    "inventory_count": "inventory_count",
}

PAID_STATES = ("paid", "done", "invoiced")


class LrPosOperation(models.Model):
    _inherit = "lr.pos.operation"

    @api.private
    @api.model
    def log(self, operation_type, **vals):
        operation = super().log(operation_type, **vals)
        self._lr_audit_from_operation(operation)
        return operation

    @api.model
    def _lr_audit_from_operation(self, operation):
        """Convierte la operación existente en evento de auditoría inmutable.

        No duplica la validación de permisos: `lr.pos.operation.log()` ya la
        hizo y aquí solo se conserva la evidencia con motivo y aprobador.
        """
        if not operation:
            return
        kind_code = KIND_BY_OPERATION.get(operation.operation_type)
        if not kind_code:
            return
        order = operation.source_order_id
        session = operation.session_id or (order.session_id if order else False)
        config = (
            operation.config_id
            or (order.config_id if order else False)
            or (session.config_id if session else False)
        )
        if kind_code == "void" and order and order.state in PAID_STATES:
            kind_code = "void_after_payment"
        amount = 0.0
        if operation.line_ids:
            if operation.operation_type == "comp":
                # La cortesía deja la línea en 0; el importe es el valor de
                # lista antes del descuento (precio x cantidad con impuestos).
                for line in operation.line_ids:
                    line_order = line.order_id
                    taxes = line_order.fiscal_position_id.map_tax(line.tax_ids)
                    computed = taxes.compute_all(
                        line.price_unit,
                        line_order.currency_id,
                        abs(line.qty),
                        product=line.product_id,
                        partner=line_order.partner_id,
                    )
                    amount += computed["total_included"]
            else:
                amount = sum(operation.line_ids.mapped("price_subtotal_incl"))
        self.env["lr.audit.event"]._lr_log(
            kind_code,
            occurred_at=operation.create_date,
            user_id=operation.user_id.id,
            employee_id=operation.requester_id.id,
            approver_id=operation.approver_id.id,
            session_id=session.id if session else False,
            config_id=config.id if config else False,
            order_id=order.id if order else False,
            line_id=operation.line_ids[:1].id if operation.line_ids else False,
            table_id=operation.table_id.id
            or (order.table_id.id if order else False),
            amount=amount,
            currency_id=operation.company_id.currency_id.id,
            reason_note=operation.reason,
            new_value=operation.payload,
            company_id=operation.company_id.id,
        )
