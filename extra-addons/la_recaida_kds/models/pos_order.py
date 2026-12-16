from odoo import models

from .pos_order_line import lr_is_kds_internal, lr_kds_internal_context


class PosOrder(models.Model):
    _inherit = "pos.order"

    def write(self, vals):
        res = super().write(vals)
        if (
            vals.get("state") == "cancel"
            and not lr_is_kds_internal(self.env.context)
        ):
            # La comanda cancelada no vuelve al tablero: queda marcada para
            # que la estacion confirme que no la prepara y para los reportes.
            self.lines.filtered(
                lambda line: line.kds_sent_at and line.kds_state != "done"
            ).with_context(**lr_kds_internal_context()).write(
                {"lr_kds_event": "cancel"}
            )
        return res
