import logging

from odoo import api, fields, models
from odoo.exceptions import AccessError

_logger = logging.getLogger(__name__)

_LR_KDS_INTERNAL = object()


def lr_kds_internal_context(**extra_context):
    """Contexto público para escrituras internas del KDS."""
    context = dict(extra_context)
    context["lr_kds_internal"] = _LR_KDS_INTERNAL
    return context


def lr_is_kds_internal(context):
    """True solo si el contexto trae el centinela interno del KDS."""
    return context.get("lr_kds_internal") is _LR_KDS_INTERNAL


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
    lr_kds_event = fields.Selection(
        [
            ("new", "Nueva"),
            ("modified", "Modificada"),
            ("partial_cancel", "Cancelación parcial"),
            ("cancel", "Cancelada"),
        ],
        string="Tipo de comanda",
        default="new",
        copy=False,
        index=True,
        help="Variante de la comanda para la estación: nueva, modificada, "
        "cancelación parcial o cancelada.",
    )
    lr_kds_confirmed_at = fields.Datetime(
        string="Cancelación confirmada", copy=False
    )
    kds_started_at = fields.Datetime(string="Inicio de preparación", copy=False)
    kds_ready_at = fields.Datetime(string="Listo a las", copy=False)
    kds_done_at = fields.Datetime(string="Entregado a las", copy=False)

    def _load_pos_data_fields(self, config):
        # El frontend bloquea el cambio de tipo de pedido cuando la cuenta
        # ya se envió a estación (E3) y decide si queda algo por mandar
        # (I14): necesita ver la estación y si la línea ya salió.
        return super()._load_pos_data_fields(config) + [
            "kds_sent_at",
            "kds_station",
        ]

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

    def _kds_prep_ready(self):
        """La línea es material de comanda: tiene orden y estación,
        cantidad positiva y su curso, si tiene, ya fue disparado."""
        self.ensure_one()
        order = self.order_id
        return bool(
            order
            and self.kds_station
            and self.qty > 0
            and not order.is_refund
            and (not self.course_id or self.course_id.fired)
        )

    def _kds_visible(self):
        """La línea vive en el tablero si fue enviada a estación y sigue
        pendiente de entrega. El pago no la envía ni la marca entregada."""
        self.ensure_one()
        order = self.order_id
        return bool(
            self._kds_prep_ready()
            and order.state != "cancel"
            and self.kds_state != "done"
            and self.kds_sent_at
        )

    def _kds_visible_lines(self):
        return self.filtered(lambda line: line._kds_visible())

    @api.model
    def _kds_board_lines(self, station):
        """Líneas que el tablero de una estación muestra ahora mismo."""
        return self.search(
            [
                ("kds_station", "=", station),
                ("kds_state", "in", ("new", "preparing", "ready")),
                ("order_id.session_id.state", "=", "opened"),
            ],
            order="id asc",
            limit=300,
        )._kds_visible_lines()

    @api.private
    def kds_set_state(self, state):
        now = fields.Datetime.now()
        internal = {"lr_kds_internal": _LR_KDS_INTERNAL}
        for line in self:
            line.with_context(**internal).write(
                {
                    "kds_state": state,
                    **(
                        {"kds_started_at": line.kds_started_at or now}
                        if state == "preparing"
                        else {}
                    ),
                    **({"kds_ready_at": now} if state == "ready" else {}),
                    **({"kds_done_at": now} if state == "done" else {}),
                    **(
                        {"lr_kds_confirmed_at": now}
                        if state == "done"
                        and line.lr_kds_event in ("partial_cancel", "cancel")
                        else {}
                    ),
                    **(
                        {
                            "kds_sent_at": now,
                            "kds_started_at": False,
                            "kds_ready_at": False,
                            "kds_done_at": False,
                            "lr_kds_event": "new",
                            "lr_kds_confirmed_at": False,
                        }
                        if state == "new"
                        else {}
                    ),
                }
            )
        return True

    def _kds_print(self, qty_by_line=None):
        try:
            groups = {}
            for line in self:
                groups.setdefault((line.order_id, line.kds_station), self.browse())
                groups[(line.order_id, line.kds_station)] |= line
            for (order, station), group in groups.items():
                queue = self.env["kds.printer"]._queue_ticket
                if qty_by_line:
                    queue(order, station, group, qty_by_line=qty_by_line)
                else:
                    queue(order, station, group)
        except Exception:  # nunca romper la creación o el envío de la orden
            _logger.exception("KDS: fallo al imprimir comanda")

    @api.model_create_multi
    def create(self, vals_list):
        """Marca como enviada toda línea visible para preparación, con o
        sin mesa.

        En Odoo 20 las líneas llegan al backend al enviar o cobrar la orden.
        La comanda no depende del pago ni de que la orden tenga mesa: una
        barra de mostrador también se prepara. Una línea de un curso sin
        disparar no se marca enviada al crearse: lo será cuando el curso
        se dispare.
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
            lambda l: not l.kds_sent_at and l._kds_prep_ready()
        )
        # Una linea agregada a una cuenta que ya tenia comanda enviada es una
        # comanda modificada, no una nueva: cocina debe saber que se suma a lo
        # que ya estaba preparando.
        for order in pending.order_id:
            order_pending = pending.filtered(lambda l, o=order: l.order_id == o)
            already_sent = bool(
                (order.lines - order_pending).filtered(lambda l: l.kds_sent_at)
            )
            order_pending.with_context(lr_kds_internal=_LR_KDS_INTERNAL).write(
                {
                    "kds_sent_at": now,
                    "lr_kds_event": "modified" if already_sent else "new",
                }
            )
        if not self.env.context.get("lr_skip_kds_print"):
            lines._kds_visible_lines()._kds_print()
        return lines

    @api.model
    def _kds_pickup_data(self, company=None, config=None):
        """Pantalla de recogida: que se esta preparando y que ya esta listo.

        Solo nombre y cantidad por producto: es una pantalla que ve el
        cliente, sin precios ni notas internas. Barra y cocina se agrupan
        por mesa (o por pedido) en una sola tarjeta.
        """
        buckets = {"preparing": {}, "ready": {}}
        for station in ("bar", "kitchen"):
            lines = self._kds_board_lines(station)
            if config is not None:
                lines = lines.filtered(
                    lambda line, cfg=config: line.order_id.config_id == cfg
                )
            elif company is not None:
                lines = lines.filtered(
                    lambda line, c=company: line.order_id.company_id == c
                )
            for line in lines:
                order = line.order_id
                bucket = "ready" if line.kds_state == "ready" else "preparing"
                key = order.table_id.id or order.id
                entry = buckets[bucket].setdefault(
                    key,
                    {
                        "label": (
                            f"Mesa {order.table_id.table_number}"
                            if order.table_id
                            else (
                                order.floating_order_name
                                or (order.name if order.name != "/" else "")
                                or "Mostrador"
                            )
                        ),
                        "items": [],
                    },
                )
                qty = int(line.qty) if line.qty == int(line.qty) else line.qty
                entry["items"].append(
                    {"name": line.product_id.display_name, "qty": qty}
                )
        return {
            "preparing": sorted(
                buckets["preparing"].values(), key=lambda item: item["label"]
            ),
            "ready": sorted(
                buckets["ready"].values(), key=lambda item: item["label"]
            ),
            "updated": fields.Datetime.now().isoformat(timespec="seconds"),
        }

    def _lr_check_kds_sent_write(self, vals):
        if "kds_sent_at" not in vals:
            return
        if (
            self.env.su
            or self.env.uid == 1
            or self.env.context.get("lr_kds_internal") is _LR_KDS_INTERNAL
        ):
            return
        new_value = (
            fields.Datetime.to_datetime(vals["kds_sent_at"])
            if vals["kds_sent_at"]
            else False
        )
        for line in self:
            if line.kds_sent_at != new_value:
                raise AccessError(
                    self.env._(
                        "El envio a estacion solo puede cambiarlo el servidor."
                    )
                )

    @api.model
    def _lr_flag_partial_cancel(self, order_id, station):
        """Marca las lineas vivas del ticket como cancelacion parcial.

        La linea borrada ya no existe: lo que cocina ve es el ticket que
        queda, en rojo, hasta que lo confirma.
        """
        if not order_id or not station:
            return False
        lines = self.search(
            [
                ("order_id", "=", order_id),
                ("kds_station", "=", station),
                ("kds_sent_at", "!=", False),
                ("kds_state", "!=", "done"),
            ]
        )
        lines.with_context(lr_kds_internal=_LR_KDS_INTERNAL).write(
            {"lr_kds_event": "partial_cancel"}
        )
        return True

    _LR_KDS_TECHNICAL = (
        "kds_state",
        "kds_started_at",
        "kds_ready_at",
        "kds_done_at",
        "lr_kds_event",
        "lr_kds_confirmed_at",
    )

    def _lr_check_kds_technical_write(self, vals):
        """El estado KDS solo lo cambia el servidor (estacion o flujo interno).

        El cliente ve los campos (tablero) pero no los escribe: un RPC no
        puede marcar `done` para sacar la comanda del tablero sin preparar.
        """
        if not any(field in vals for field in self._LR_KDS_TECHNICAL):
            return
        if (
            self.env.su
            or self.env.uid == 1
            or self.env.context.get("lr_kds_internal") is _LR_KDS_INTERNAL
        ):
            return
        # La pantalla KDS cambia el estado por `kds_set_state`, nunca por
        # write directo: cualquier escritura directa del cliente se rechaza.
        raise AccessError(
            self.env._("El estado de la comanda solo puede cambiarlo la estacion.")
        )

    def write(self, vals):
        self._lr_check_kds_sent_write(vals)
        self._lr_check_kds_technical_write(vals)
        previous_qty = {line.id: line.qty for line in self} if "qty" in vals else {}
        res = super().write(vals)
        if previous_qty:
            for line in self.filtered(
                lambda l: l.kds_sent_at and l.kds_state != "done"
            ):
                if line.qty < previous_qty.get(line.id, line.qty):
                    line._lr_flag_partial_cancel(line.order_id.id, line.kds_station)
            increased = self.filtered(
                lambda l: l._kds_visible()
                and l.qty > previous_qty.get(l.id, l.qty)
            )
            if increased:
                increased.with_context(
                    lr_kds_internal=_LR_KDS_INTERNAL
                ).write({"lr_kds_event": "modified"})
                if not self.env.context.get("lr_skip_kds_print"):
                    # Solo el delta: imprimir line.qty duplicaria lo ya enviado.
                    increased._kds_print(
                        qty_by_line={
                            line.id: line.qty - previous_qty[line.id]
                            for line in increased
                        }
                    )
        return res

    def unlink(self):
        tickets = {
            (line.order_id.id, line.kds_station)
            for line in self
            if line.kds_sent_at and line.kds_state != "done" and line.kds_station
        }
        res = super().unlink()
        for order_id, station in tickets:
            self._lr_flag_partial_cancel(order_id, station)
        return res
