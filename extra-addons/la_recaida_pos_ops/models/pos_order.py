from odoo import api, fields, models

from odoo.addons.la_recaida_pos_ops.models.reservation import LR_RESERVATION_WINDOW


class PosOrder(models.Model):
    _inherit = "pos.order"

    lr_order_type = fields.Selection(
        [("dine_in", "Mesa"), ("takeout", "Para llevar"), ("delivery", "Domicilio")],
        string="Tipo de pedido",
        default="dine_in",
        required=True,
        index=True,
        copy=False,
    )
    lr_opened_at = fields.Datetime(string="Abierta a las", copy=False)
    lr_abandoned = fields.Boolean(string="Se fue sin pagar", copy=False, index=True)
    lr_abandon_reason = fields.Char(string="Motivo del abandono", copy=False)
    lr_closed_at = fields.Datetime(string="Cerrada a las", copy=False, index=True)
    lr_service_minutes = fields.Float(
        string="Minutos de mesa",
        compute="_compute_lr_service_minutes",
        store=True,
    )

    @api.depends("lr_opened_at", "lr_closed_at")
    def _compute_lr_service_minutes(self):
        for order in self:
            if not order.lr_opened_at or not order.lr_closed_at:
                order.lr_service_minutes = 0
                continue
            seconds = (order.lr_closed_at - order.lr_opened_at).total_seconds()
            order.lr_service_minutes = max(0.0, seconds / 60)

    
    lr_split_root_id = fields.Many2one("pos.order", string="Cuenta raíz", index=True, ondelete="set null")
    lr_split_parent_id = fields.Many2one("pos.order", string="Cuenta origen", index=True, ondelete="set null")
    lr_check_label = fields.Char(string="Etiqueta de cuenta")
    lr_is_split_child = fields.Boolean(string="Cuenta hija")

    def _get_open_order(self, order):
        # The order uuid is authoritative. Resolve it before the native
        # same-table merge: otherwise syncing the root check would find the
        # newest split child (id desc) and overwrite it with the root's data.
        existing = self.search(
            [("uuid", "=", order.get("uuid"))], limit=1, order="id desc"
        )
        if existing:
            return existing
        if order.get("lr_is_split_child") or order.get("lr_split_parent_id"):
            # Las hijas solo nacen por lr_split_apply: un split del cliente
            # no puede crear cuentas por su cuenta (server-first).
            return self.env["pos.order"]
        # A new non-child order must not be merged into an existing split
        # child if its own uuid is not on the server yet.
        if order.get("table_id") and order.get("state") == "draft":
            has_split_child = self.search_count(
                [
                    ("table_id", "=", order["table_id"]),
                    ("state", "=", "draft"),
                    ("lr_split_root_id", "!=", False),
                ]
            )
            if has_split_child:
                return self.env["pos.order"]
        return super()._get_open_order(order)

    def write(self, vals):
        # El POS serializa todo campo sin valor como false, no como ausente
        # (serialization.js: undefined -> false). Con required=True ese false
        # llega a la columna NOT NULL y el write revienta; se restituye el
        # valor por defecto en su lugar.
        if "lr_order_type" in vals and not vals["lr_order_type"]:
            vals = dict(vals, lr_order_type="dine_in")
        if vals.get("state") == "cancel":
            protected = self.filtered(
                lambda order: not order.lr_is_split_child
                and order.lines
                and self.search_count(
                    [("lr_split_root_id", "=", order.id), ("state", "=", "draft")]
                )
            )
            if protected:
                vals = dict(vals)
                vals.pop("state", None)
        transfer_tables = (
            {order.id: order.table_id for order in self if order.state == "draft"}
            if "table_id" in vals
            and not self.env.context.get("lr_skip_pos_write")
            else {}
        )
        if self.env.context.get("lr_skip_pos_write"):
            return super().write(vals)
        res = super().write(vals)
        for order in self:
            if order.id not in transfer_tables:
                continue
            old_table = transfer_tables[order.id]
            new_table = order.table_id
            if old_table == new_table:
                continue
            old_label = (
                f"Mesa {old_table.table_number}" if old_table else "Barra"
            )
            new_label = (
                f"Mesa {new_table.table_number}" if new_table else "Barra"
            )
            self.env["lr.pos.operation"].log(
                "transfer_table",
                source_order_id=order.id,
                table_id=new_table.id if new_table else False,
                payload=f"{old_label} -> {new_label}",
            )
        if any(order.state in ("paid", "done", "cancel") for order in self):
            # La primera salida de borrador fija el cierre: un cobro o una
            # cancelacion posterior no reinicia el reloj de la mesa.
            now = fields.Datetime.now()
            for order in self.filtered(
                lambda record: not record.lr_closed_at
                and record.state in ("paid", "done", "cancel")
            ):
                order.write({"lr_closed_at": now})
        if vals.get("state") and vals["state"] != "draft":
            # La cuenta pedida caduca cuando la mesa se queda sin cuentas
            # abiertas (cobrada o cancelada).
            self.table_id._lr_clear_check_requested()
        if vals.get("state") == "cancel":
            reservations = self.env["lr.table.reservation"].search(
                [("order_id", "in", self.ids), ("state", "=", "seated")]
            )
            for reservation in reservations:
                # El cajero que sincroniza no puede escribir reservas; la
                # reserva ya quedó vinculada a esta orden al sentarla.
                reservation.sudo().write({"state": "cancelled"})
                self.env["lr.pos.operation"].log(
                    "reservation_cancel",
                    reservation_id=reservation.id,
                    source_order_id=reservation.order_id.id,
                    payload=f"Mesa {reservation.table_id.table_number}",
                )
        for order in self:
            if order.state != "draft" or not order.table_id:
                continue
            if not order.lr_is_split_child:
                # Server-first: un draft normal nunca se convierte en hija
                # por orden de id; la raíz de la mesa es la única cuenta.
                order.with_context(lr_skip_pos_write=True)._compute_prices()
                continue
            root = self.search(
                [
                    ("config_id", "=", order.config_id.id),
                    ("table_id", "=", order.table_id.id),
                    ("state", "=", "draft"),
                    ("lr_is_split_child", "=", False),
                ],
                order="id asc",
                limit=1,
            )
            if root and (
                order.lr_split_root_id != root or order.lr_split_parent_id != root
            ):
                super(PosOrder, order).write(
                    {
                        "lr_split_root_id": root.id,
                        "lr_split_parent_id": root.id,
                        "lr_check_label": order.lr_check_label
                        or order.floating_order_name
                        or f"{order.table_id.table_number}-{order.id}",
                    }
                )
            order.with_context(lr_skip_pos_write=True)._compute_prices()
        return res

    def unlink(self):
        tables = self.table_id
        reservations = self.env["lr.table.reservation"].search(
            [("order_id", "in", self.ids), ("state", "=", "seated")]
        )
        for reservation in reservations:
            reservation.sudo().write({"state": "cancelled"})
        res = super().unlink()
        tables._lr_clear_check_requested()
        return res

    @api.model_create_multi
    def create(self, vals_list):
        # El reloj de la mesa arranca con la cuenta, no con el primer pago ni
        # con el primer envio: es lo que mide la demora del cliente sentado.
        now = fields.Datetime.now()
        for vals in vals_list:
            # Ver write(): el payload del POS manda false en vez de omitir el
            # campo, y el default del ORM no aplica si la clave esta presente.
            if "lr_order_type" in vals and not vals["lr_order_type"]:
                vals["lr_order_type"] = "dine_in"
            if not vals.get("lr_opened_at"):
                vals["lr_opened_at"] = now
        orders = super().create(vals_list)
        for order in orders:
            if not order.table_id or order.state != "draft":
                continue
            now = fields.Datetime.now()
            # Misma ventana que _compute_lr_reservation: solo se sienta la
            # reserva en curso (desde una hora antes hasta su fin), no las
            # reservas de horas después.
            reservation = self.env["lr.table.reservation"].search(
                [
                    ("table_id", "=", order.table_id.id),
                    ("company_id", "=", order.company_id.id),
                    ("state", "=", "reserved"),
                    ("order_id", "=", False),
                    ("start_at", "<=", now + LR_RESERVATION_WINDOW),
                    ("end_at", ">=", now),
                ],
                order="start_at, id",
                limit=1,
            )
            if not reservation:
                continue
            if reservation.company_id and reservation.company_id != order.company_id:
                continue
            if not order.customer_count:
                order.customer_count = reservation.party_size
            # El cajero que sincroniza solo tiene lectura sobre reservas; el
            # asiento ya se validó contra la mesa y compañía de la orden, se
            # eleva únicamente esta escritura.
            reservation.sudo().write({"state": "seated", "order_id": order.id})
            self.env["lr.pos.operation"].log(
                "reservation_seat",
                reservation_id=reservation.id,
                source_order_id=order.id,
                payload=f"Mesa {order.table_id.table_number}",
            )
        # Server-first: las hijas solo las crea lr_split_apply. Si un split
        # propio llega a sincronizarse antes que su raíz, se reconcilia el
        # linaje; un draft nuevo sin marca nunca se convierte en hija.
        for order in orders.filtered(
            lambda o: o.table_id
            and o.state == "draft"
            and o.lr_is_split_child
            and not o.lr_split_root_id
        ):
            root = self.search(
                [
                    ("config_id", "=", order.config_id.id),
                    ("table_id", "=", order.table_id.id),
                    ("state", "=", "draft"),
                    ("lr_is_split_child", "=", False),
                ],
                order="id asc",
                limit=1,
            )
            if not root:
                continue
            order.write(
                {
                    "lr_split_root_id": root.id,
                    "lr_split_parent_id": root.id,
                    "lr_check_label": order.lr_check_label
                    or f"{order.table_id.table_number}-{order.id}",
                    "customer_count": 0,
                }
            )
            self.env["lr.pos.operation"].log(
                "split_check",
                source_order_id=root.id,
                target_order_id=order.id,
                payload=order.lr_check_label or "",
            )
        return orders
