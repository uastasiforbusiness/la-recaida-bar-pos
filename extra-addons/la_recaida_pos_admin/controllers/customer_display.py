from odoo import http
from odoo.http import request
from odoo.tools import consteq

PAGE = """<!DOCTYPE html>
…
"""


class LrCustomerDisplay(http.Controller):
    @http.route("/lr/customer-display/<int:config_id>/<token>", auth="public", type="http")
    def page(self, config_id, token, table_id=None, **kw):
        config = request.env["pos.config"].sudo().browse(config_id).exists()
        if not config or not isinstance(token, str) or not config.access_token:
            return request.not_found()
        if not consteq(token, config.access_token):
            return request.not_found()
        session = request.env["pos.session"].sudo().search(
            [("config_id", "=", config.id), ("state", "=", "opened")], limit=1
        ).id
        order = request.env["pos.order"].sudo().search(
            [
                ("config_id", "=", config.id),
                ("state", "=", "draft"),
                ("session_id", "=", session),
            ],
            order="date_order desc, id desc",
            limit=1,
        )
        if not order:
            return {"lines": [], "total": 0.0, "currency": config.currency_id.symbol or "$"}
        if order.table_id != table_id:
            order = self.env["pos.order"].sudo().search(
                [
                    ("config_id", "=", config.id),
                    ("state", "=", "draft"),
                    ("session_id", "=", session),
                    ("table_id", "=", table_id),
                ],
                order="id asc",
                limit=1,
            )
            if not order:
                return {"lines": [], "total": 0.0, "currency": config.currency_id.symbol or "$"}
        else:
            order = order
        lines = [
            {
                "name": line.product_id.display_name,
                "qty": int(line.qty) if line.qty == int(line.qty) else line.qty,
                "price": line.price_subtotal_incl,
                "note": line.customer_note or "",
            }
            for line in order.lines
        ]
        return {
            "company": config.company_id.name,
            "order": order.name if order.name != "/" else "",
            "table": f"Mesa {order.table_id.table_number}" if order.table_id else "Barra",
            "lines": lines,
            "total": order.amount_total,
            "currency": config.currency_id.symbol or "$",
        }


    @http.route("/lr/customer-display/data", auth="public", type="jsonrpc")
    def data(self, config_id=None, token=None, table_id=None, **kw):
        try:
            config_id = int(config_id or 0)
        except (TypeError, ValueError):
            return False
        config = request.env["pos.config"].sudo().browse(config_id).exists()
        if (
            not config
            or not isinstance(token, str)
            or not token
            or not config.access_token
        ):
            return False
        if not consteq(token, config.access_token):
            return False
        session = request.env["pos.session"].sudo().search(
            [("config_id", "=", config.id), ("state", "=", "opened")], limit=1
        ).id
        order = request.env["pos.order"].sudo().search(
            [
                ("config_id", "=", config.id),
                ("state", "=", "draft"),
                ("session_id", "=", session),
            ],
            order="date_order desc, id desc",
            limit=1,
        )
        if not order:
            return {"lines": [], "total": 0.0, "currency": config.currency_id.symbol or "$"}
        if order.table_id != table_id:
            order = self.env["pos.order"].sudo().search(
                [
                    ("config_id", "=", config.id),
                    ("state", "=", "draft"),
                    ("session_id", "=", session),
                    ("table_id", "=", table_id),
                ],
                order="id asc",
                limit=1,
            )
            if not order:
                return {"lines": [], "total": 0.0, "currency": config.currency_id.symbol or "$"}
        else:
            order = order
        lines = [
            {
                "name": line.product_id.display_name,
                "qty": int(line.qty) if line.qty == int(line.qty) else line.qty,
                "price": line.price_subtotal_incl,
                "note": line.customer_note or "",
            }
            for line in order.lines
        ]
        return {
            "company": config.company_id.name,
            "order": order.name if order.name != "/" else "",
            "table": f"Mesa {order.table_id.table_number}" if order.table_id else "Barra",
            "lines": lines,
            "total": order.amount_total,
            "currency": config.currency_id.symbol or "$",
        }
