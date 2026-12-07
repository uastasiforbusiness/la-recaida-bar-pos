import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class PosOrderLine(models.Model):
    _inherit = "pos.order.line"

    kds_station = fields.Selection(
        [("bar", "Barra"), ("kitchen", "Cocina")],
        string="Estación",
        compute="_compute_kds_station",
        store=True,
        index=True,
    )
    kds_state = fields.Selection(
        [("new", "Por preparar"), ("preparing", "En preparación"), ("ready", "Listo"), ("done", "Entregado")],
        string="Estado KDS",
        default="new",
        index=True,
        copy=False,
    )
    kds_sent_at = fields.Datetime(string="Enviado a estación", copy=False)

    @api.depends("product_id.pos_categ_ids.kds_station")
    def _compute_kds_station(self):
        for line in self:
            stations = line.product_id.pos_categ_ids.mapped("kds_station")
            if "kitchen" in stations:
                line.kds_station = "kitchen"
            elif "bar" in stations:
                line.kds_station = "bar"
            else:
                line.kds_station = False

    @api.private
    def kds_set_state(self, state):
        for line in self:
            line.kds_state = state
        return True

    @api.model_create_multi
    def create(self, vals_list):
        """Marca la comanda como enviada cuando la línea pertenece a una mesa.

        En Odoo 20 las órdenes de restaurante llegan al backend al pulsar
        "Enviar"/cobrar; con esto la comanda aparece de inmediato en el KDS
        sin depender de la impresión.
        """
        now = fields.Datetime.now()
        for vals in vals_list:
            if vals.get("kds_sent_at"):
                continue
            order_id = vals.get("order_id")
            order = self.env["pos.order"].browse(order_id) if order_id else None
            if order and order.table_id:
                vals["kds_sent_at"] = now
        lines = super().create(vals_list)

        # Impresión automática en impresoras LAN configuradas (opcional).
        try:
            pending = lines.filtered(
                lambda l: l.kds_sent_at and l.kds_station and l.order_id.table_id
            )
            groups = {}
            for line in pending:
                groups.setdefault((line.order_id, line.kds_station), self.browse())
                groups[(line.order_id, line.kds_station)] |= line
            for (order, station), group in groups.items():
                self.env["kds.printer"]._queue_ticket(order, station, group)
        except Exception:  # nunca romper la creación de la orden
            _logger.exception("KDS: fallo al imprimir comanda")
        return lines
