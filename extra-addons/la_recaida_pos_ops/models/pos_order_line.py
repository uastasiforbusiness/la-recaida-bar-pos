from odoo import api, models
from odoo.exceptions import AccessError


class PosOrderLine(models.Model):
    _inherit = "pos.order.line"

    def _lr_check_sent_line_delete(self):
        """R12: borrar una linea ya enviada a estacion es de encargado.

        El permiso de linea no enviada lo valida `la_recaida_employees`; aqui
        se anade el caso post-KDS, que necesita `kds_sent_at`. La aprobacion
        v1 es el cambio de cajero nativo (R15 queda para el piloto posterior):
        el actor con `lr_can_delete_sent_line` es quien borra, y la operacion
        queda registrada con producto, cantidad y estado de KDS.
        """
        if self.env.context.get("lr_skip_capacity_check"):
            return
        sent = self.filtered("kds_sent_at")
        if not sent:
            return
        actor = self.env["hr.employee"]._lr_actor_employee()
        if not actor:
            # Consola, cron o split interno: sin actor no se gobierna aqui.
            return
        config = sent.mapped("order_id.config_id")[:1]
        if not actor._lr_has_capability("lr_can_delete_sent_line", config=config):
            raise AccessError(
                self.env._(
                    "Solo un encargado puede borrar una linea ya enviada a estacion."
                )
            )
        self._lr_log_sent_line_delete(sent)

    def _lr_log_sent_line_delete(self, lines):
        reason = (self.env.context.get("lr_delete_reason") or "").strip()
        payload = "; ".join(
            f"line={line.id} product={line.product_id.display_name} "
            f"qty={line.qty} kds={line.kds_state or 'new'}"
            for line in lines
        )
        self.env["lr.pos.operation"].log(
            "delete_sent_line",
            source_order_id=lines.mapped("order_id")[:1].id,
            qty=sum(lines.mapped("qty")),
            reason=reason[:255],
            payload=payload,
        )

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        for order in lines.order_id:
            order.with_context(lr_skip_pos_write=True)._compute_prices()
        return lines

    def write(self, vals):
        orders = self.order_id
        res = super().write(vals)
        for order in orders | self.order_id:
            order.with_context(lr_skip_pos_write=True)._compute_prices()
        return res

    def unlink(self):
        self._lr_check_sent_line_delete()
        orders = self.order_id
        res = super().unlink()
        for order in orders.exists():
            order.with_context(lr_skip_pos_write=True)._compute_prices()
        return res
