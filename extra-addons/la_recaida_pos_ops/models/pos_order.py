from odoo import api, fields, models


class PosOrder(models.Model):
    _inherit = "pos.order"

    lr_split_root_id = fields.Many2one("pos.order", string="Cuenta raíz", index=True, ondelete="set null")
    lr_split_parent_id = fields.Many2one("pos.order", string="Cuenta origen", index=True, ondelete="set null")
    lr_check_label = fields.Char(string="Etiqueta de cuenta")
    lr_is_split_child = fields.Boolean(string="Cuenta hija")

    @api.model_create_multi
    def create(self, vals_list):
        orders = super().create(vals_list)
        for order in orders:
            if not order.table_id or order.state != "draft":
                continue
            reservation = self.env["lr.table.reservation"].search(
                [
                    ("table_id", "=", order.table_id.id),
                    ("state", "=", "reserved"),
                    ("order_id", "=", False),
                ],
                order="start_at, id",
                limit=1,
            )
            if not reservation:
                continue
            if not order.customer_count:
                order.customer_count = reservation.party_size
            reservation.write({"state": "seated", "order_id": order.id})
            self.env["lr.pos.operation"].log(
                "reservation_seat",
                reservation_id=reservation.id,
                source_order_id=order.id,
                payload=f"Mesa {order.table_id.table_number}",
            )
        for order in orders:
            if order.lr_split_parent_id:
                self.env["lr.pos.operation"].log(
                    "split_check",
                    source_order_id=order.lr_split_parent_id.id,
                    target_order_id=order.id,
                    payload=order.lr_check_label or "",
                )
        return orders
