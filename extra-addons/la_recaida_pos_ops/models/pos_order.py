from datetime import timedelta

from odoo import api, fields, models


class PosOrder(models.Model):
    _inherit = "pos.order"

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
        if self.env.context.get("lr_skip_pos_write"):
            return super().write(vals)
        res = super().write(vals)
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
            covers = order.customer_count or 0
            root = self.search(
                [
                    ("config_id", "=", order.config_id.id),
                    ("table_id", "=", order.table_id.id),
                    ("state", "=", "draft"),
                    ("id", "<", order.id),
                ],
                order="id asc",
                limit=1,
            )
            if root:
                if (
                    not order.lr_is_split_child
                    or order.lr_split_root_id != root
                    or order.lr_split_parent_id != root
                    or order.customer_count
                ):
                    super(PosOrder, order).write(
                        {
                            "lr_split_root_id": root.id,
                            "lr_split_parent_id": root.id,
                            "lr_is_split_child": True,
                            "lr_check_label": order.lr_check_label
                            or order.floating_order_name
                            or f"{order.table_id.table_number}-{order.id}",
                            "customer_count": 0,
                        }
                    )
                if (root.customer_count or 0) < covers:
                    super(PosOrder, root).write({"customer_count": covers})
            order.with_context(lr_skip_pos_write=True)._compute_prices()
        return res

    def unlink(self):
        reservations = self.env["lr.table.reservation"].search(
            [("order_id", "in", self.ids), ("state", "=", "seated")]
        )
        for reservation in reservations:
            reservation.sudo().write({"state": "cancelled"})
        return super().unlink()

    @api.model_create_multi
    def create(self, vals_list):
        orders = super().create(vals_list)
        for order in orders:
            if not order.table_id or order.state != "draft":
                continue
            now = fields.Datetime.now()
            # Misma ventana que _compute_lr_reservation: no sentar reservas
            # de otros días ni de dentro de una semana.
            reservation = self.env["lr.table.reservation"].search(
                [
                    ("table_id", "=", order.table_id.id),
                    ("state", "=", "reserved"),
                    ("order_id", "=", False),
                    ("start_at", "<=", now + timedelta(hours=12)),
                    ("end_at", ">=", now - timedelta(hours=1)),
                ],
                order="start_at, id",
                limit=1,
            )
            if not reservation:
                continue
            if not order.customer_count:
                order.customer_count = reservation.party_size
            if reservation.company_id and reservation.company_id != order.company_id:
                continue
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
        # POS sync may receive the split child before the root. Reconcile all
        # open checks of each table by creation order; the oldest is the root.
        logged = set()
        for config, table in {(order.config_id, order.table_id) for order in orders if order.table_id}:
            drafts = self.search(
                [
                    ("config_id", "=", config.id),
                    ("table_id", "=", table.id),
                    ("state", "=", "draft"),
                ],
                order="id asc",
            )
            if len(drafts) < 2:
                continue
            root = drafts[0]
            for child in drafts[1:]:
                covers = child.customer_count or 0
                child.write(
                    {
                        "lr_split_root_id": root.id,
                        "lr_split_parent_id": root.id,
                        "lr_is_split_child": True,
                        "lr_check_label": child.lr_check_label
                        or child.floating_order_name
                        or f"{table.table_number}-{child.id}",
                        "customer_count": 0,
                    }
                )
                if (root.customer_count or 0) < covers:
                    root.customer_count = covers
                if child.id not in logged:
                    logged.add(child.id)
                    self.env["lr.pos.operation"].log(
                        "split_check",
                        source_order_id=root.id,
                        target_order_id=child.id,
                        payload=child.lr_check_label or "",
                    )
        return orders
