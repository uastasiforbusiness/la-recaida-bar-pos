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
    kds_started_at = fields.Datetime(string="Inicio de preparación", copy=False)
    kds_ready_at = fields.Datetime(string="Listo a las", copy=False)
    kds_done_at = fields.Datetime(string="Entregado a las", copy=False)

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
        now = fields.Datetime.now()
        for line in self:
            line.kds_state = state
            if state == "preparing":
                line.kds_started_at = line.kds_started_at or now
            elif state == "ready":
                line.kds_ready_at = now
            elif state == "done":
                line.kds_done_at = now
            elif state == "new":
                line.kds_sent_at = now
                line.kds_started_at = False
                line.kds_ready_at = False
                line.kds_done_at = False
        return True

    def _kds_print(self):
        try:
            groups = {}
            for line in self:
                groups.setdefault((line.order_id, line.kds_station), self.browse())
                groups[(line.order_id, line.kds_station)] |= line
            for (order, station), group in groups.items():
                self.env["kds.printer"]._queue_ticket(order, station, group)
        except Exception:  # nunca romper la creación o el envío de la orden
            _logger.exception("KDS: fallo al imprimir comanda")

    @api.model_create_multi
    def create(self, vals_list):
        """Marca como enviada toda línea que tenga estación, con o sin mesa.

        En Odoo 20 las líneas llegan al backend al enviar o cobrar la orden.
        La comanda no depende del pago ni de que la orden tenga mesa: una
        barra de mostrador también se prepara.
        """
        for vals in vals_list:
            if not vals.get("name"):
                product = (
                    self.env["product.product"].browse(vals.get("product_id"))
                    if vals.get("product_id")
                    else self.env["product.product"]
                )
                vals["name"] = product.display_name or self.env._("Linea")
        lines = super().create(vals_list)
        now = fields.Datetime.now()
        pending = lines.filtered(
            lambda l: (
                not l.kds_sent_at
                and l.kds_station
                and l.qty > 0
                and not l.order_id.is_refund
            )
        )
        if pending:
            pending.write({"kds_sent_at": now})
        printable = lines.filtered(
            lambda l: l.kds_sent_at
            and l.kds_station
            and l.qty > 0
            and not l.order_id.is_refund
            and (not l.course_id or l.course_id.fired)
        )
        if not self.env.context.get("lr_skip_kds_print"):
            printable._kds_print()
        return lines
