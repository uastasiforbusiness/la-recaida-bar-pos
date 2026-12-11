from odoo import models


class PosOrderLine(models.Model):
    _inherit = "pos.order.line"

    def _kds_prep_ready(self):
        """Con el KDS apagado en el estandar no hay material de comanda.

        Se corta en el origen: no se escribe kds_sent_at, no se imprime y el
        tablero queda vacio, sin dejar lineas a medio enviar.
        """
        self.ensure_one()
        config = self.order_id.config_id
        if config and not config._lr_standard_flag("kds_enabled"):
            return False
        return super()._kds_prep_ready()
