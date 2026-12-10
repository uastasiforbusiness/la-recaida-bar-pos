from odoo import models


class PosOrder(models.Model):
    _inherit = "pos.order"

    def write(self, vals):
        res = super().write(vals)
        if vals.get("state") == "cancel":
            # La comanda cancelada no vuelve al tablero: queda marcada para
            # que la estacion confirme que no la prepara y para los reportes.
            self.lines.filtered(lambda line: line.kds_sent_at).write(
                {"lr_kds_event": "cancel"}
            )
        return res
