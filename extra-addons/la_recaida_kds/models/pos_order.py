from odoo import models


class PosOrder(models.Model):
    _inherit = "pos.order"

    def write(self, vals):
        res = super().write(vals)
        # Al cobrar (paid/done/invoicing) las comandas pasan a "Entregado":
        # el tablero KDS no debe quedar con tickets "nuevos" de órdenes ya
        # pagadas. El recall manual desde el KDS (volver a "new") sigue
        # funcionando porque solo toca las líneas, no la orden.
        if vals.get("state") in ("paid", "done", "invoicing"):
            lines = self.mapped("lines").filtered(
                lambda l: l.kds_state and l.kds_state != "done"
            )
            if lines:
                lines.write({"kds_state": "done"})
        return res
