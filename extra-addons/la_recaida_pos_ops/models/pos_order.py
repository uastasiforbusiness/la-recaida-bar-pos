from odoo import api, models


class PosOrder(models.Model):
    _inherit = "pos.order"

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
        return orders
