from odoo import api, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import html_escape


class PosOrderReceiptPrint(models.AbstractModel):
    """Grupo de encargado que el POS consulta sin exponer sus usuarios."""

    _name = "lr.pos.receipt.print"
    _description = "Permiso de reimpresión de cuentas"

    @api.model
    def lr_can_print_receipt(self):
        return self.env.user.has_group("point_of_sale.group_pos_manager")


class PosOrder(models.Model):
    _inherit = "pos.order"

    def _lr_receipt_name(self):
        self.ensure_one()
        number = self.table_id.table_number
        return " / ".join(
            label
            for label in (
                f"Mesa {number}" if number else "",
                self.floating_order_name or "",
                self.pos_reference or "",
            )
            if label
        )

    def lr_receipt(self):
        """Pre-cuenta (draft) o recibo fiscal (paid/done); cancelada no imprime."""
        self.ensure_one()
        order = self
        if order.state == "cancel":
            raise UserError(
                self.env._("La cuenta esta cancelada: no hay nada que imprimir.")
            )
        if order.state != "draft":
            if not self.env.user.lr_is_pos_manager():
                raise AccessError(
                    self.env._(
                        "Solo un encargado puede reimprimir una cuenta cobrada."
                    )
                )
            return order.action_pos_order_receipt()
        currency = order.currency_id
        lines = "".join(
            "<tr><td>%s</td><td>%s</td><td>%s</td></tr>"
            % (
                html_escape(line.full_product_name or line.product_id.display_name),
                html_escape(
                    str(int(line.qty)) if line.qty.is_integer() else str(line.qty)
                ),
                html_escape(currency.format(line.price_subtotal_incl)),
            )
            for line in order.lines
        )
        html = (
            "<div><h4>La Recaida Bar</h4><p>%s</p>"
            "<table><thead><tr><th>Producto</th><th>Cant</th><th>Importe</th></tr></thead>"
            "<tbody>%s</tbody></table><p><b>Total: %s</b></p>"
            "<p>Cuenta abierta: este documento no es una factura.</p></div>"
            % (
                html_escape(order._lr_receipt_name()),
                lines,
                html_escape(currency.format(order.amount_total)),
            )
        )
        return {"label": self.env._("Pre-cuenta"), "html": html}
