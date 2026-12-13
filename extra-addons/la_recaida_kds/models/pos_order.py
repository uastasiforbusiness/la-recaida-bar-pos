from odoo import models

from .pos_order_line import _LR_KDS_INTERNAL


class PosOrder(models.Model):
    _inherit = "pos.order"

    def write(self, vals):
        res = super().write(vals)
        if (
            vals.get("state") == "cancel"
            and self.env.context.get("lr_kds_internal") is not _LR_KDS_INTERNAL
        ):
            # La comanda cancelada no vuelve al tablero: queda marcada para
            # que la estacion confirme que no la prepara y para los reportes.
            self.lines.filtered(
                lambda line: line.kds_sent_at and line.kds_state != "done"
            ).with_context(lr_kds_internal=_LR_KDS_INTERNAL).write(
                {"lr_kds_event": "cancel"}
            )
        return res
