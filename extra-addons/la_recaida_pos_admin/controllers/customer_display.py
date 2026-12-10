from odoo import http
from odoo.http import request
from odoo.tools import consteq, html_escape

PAGE_TEMPLATE = """<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="utf-8"/>
    <title>Pantalla de cliente</title>
    <meta name="viewport" content="width=device-width, initial-scale=1"/>
    <style>
        body {{ font-family: sans-serif; margin: 2rem; background: #111; color: #eee; }}
        h1, h2 {{ color: #f90; }}
        table {{ border-collapse: collapse; width: 100%; }}
        th, td {{ border-bottom: 1px solid #444; padding: 0.4rem 0.8rem; text-align: left; }}
        .total {{ font-size: 1.6rem; text-align: right; }}
        .empty {{ color: #888; }}
    </style>
</head>
<body>
    <div id="lr-customer-display" data-config-id="{config_id}" data-token="{token}" data-table-id="{table_id}">
        <h1><span id="company-name">{company}</span></h1>
        <h2>
            Orden <span id="order-name">{order}</span>
            &mdash; <span id="table-name">{table}</span>
        </h2>
        <table>
            <thead><tr><th>Producto</th><th>Cant.</th><th>Precio</th><th>Nota</th></tr></thead>
            <tbody id="lines-body">
{lines}
            </tbody>
        </table>
        <p class="total">
            Total: <span id="order-total">{total}</span> <span id="currency">{currency}</span>
        </p>
        <p id="empty-msg" class="empty"{empty_style}>Sin orden abierta.</p>
    </div>
    <script>
        (function () {{
            var root = document.getElementById("lr-customer-display");
            var configId = root.getAttribute("data-config-id");
            var token = root.getAttribute("data-token");
            var tableId = root.getAttribute("data-table-id");
            function setText(id, value) {{
                var node = document.getElementById(id);
                if (node) node.textContent = value;
            }}
            function update(payload) {{
                var body = document.getElementById("lines-body");
                if (!payload || !payload.lines || !payload.lines.length) {{
                    document.getElementById("empty-msg").hidden = false;
                    setText("order-total", "");
                    setText("order-name", "");
                    setText("table-name", "");
                    return;
                }}
                document.getElementById("empty-msg").hidden = true;
                setText("company-name", payload.company || "");
                setText("order-name", payload.order || "");
                setText("table-name", payload.table || "");
                setText("order-total", String(payload.total));
                setText("currency", payload.currency || "");
                body.textContent = "";
                payload.lines.forEach(function (line) {{
                    var tr = document.createElement("tr");
                    ["name", "qty", "price", "note"].forEach(function (key) {{
                        var td = document.createElement("td");
                        td.textContent = String(line[key] == null ? "" : line[key]);
                        tr.appendChild(td);
                    }});
                    body.appendChild(tr);
                }});
            }}
            function poll() {{
                fetch("/lr/customer-display/data", {{
                    method: "POST",
                    headers: {{"Content-Type": "application/json"}},
                    body: JSON.stringify({{
                        "jsonrpc": "2.0", "method": "call",
                        "params": {{
                            "config_id": parseInt(configId, 10),
                            "token": token,
                            "table_id": tableId || undefined,
                        }}
                    }})
                }}).then(function (response) {{
                    return response.json();
                }}).then(function (data) {{
                    update(data && data.result);
                }}).catch(function () {{}});
            }}
            poll();
            setInterval(poll, 5000);
        }})();
    </script>
</body>
</html>
"""

LINE_TEMPLATE = '<tr><td>{name}</td><td>{qty}</td><td>{price}</td><td>{note}</td></tr>'
EMPTY_LINE = '<tr><td colspan="4" class="empty">Sin orden abierta.</td></tr>'


class LrCustomerDisplay(http.Controller):
    @http.route("/lr/customer-display/<int:config_id>/<token>", auth="public", type="http")
    def page(self, config_id, token, table_id=None, **kw):
        config = self._lr_get_config(config_id, token)
        if not config:
            return request.not_found()
        payload = self._lr_order_payload(config, table_id)
        body = self._lr_render_page(config_id, token, table_id, payload)
        return request.make_response(
            body, headers=[("Content-Type", "text/html; charset=utf-8")]
        )

    @http.route("/lr/customer-display/data", auth="public", type="jsonrpc", csrf=False)
    def data(self, config_id=None, token=None, table_id=None, **kw):
        config = self._lr_get_config(config_id, token)
        if not config:
            return False
        return self._lr_order_payload(config, table_id)

    # ------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------

    def _lr_get_config(self, config_id, token):
        """Return the sudo config when the token matches, else False."""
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
        return config

    def _lr_order_payload(self, config, table_id=None):
        """Serialize the current draft order of the open session.

        ``table_id`` is coerced to an int; absent or invalid values must not
        raise. With a valid table id, only that table's draft order is
        returned; without one, the most recent draft order of the session.
        """
        table_int = None
        if table_id is not None:
            try:
                table_int = int(table_id)
            except (TypeError, ValueError):
                table_int = None
        session = request.env["pos.session"].sudo().search(
            [("config_id", "=", config.id), ("state", "=", "opened")], limit=1
        )
        order = request.env["pos.order"].sudo().search(
            [
                ("config_id", "=", config.id),
                ("state", "=", "draft"),
                ("session_id", "=", session.id),
            ],
            order="date_order desc, id desc",
            limit=1,
        )
        if order and table_int is not None and order.table_id.id != table_int:
            order = request.env["pos.order"].sudo().search(
                [
                    ("config_id", "=", config.id),
                    ("state", "=", "draft"),
                    ("session_id", "=", session.id),
                    ("table_id", "=", table_int),
                ],
                order="id asc",
                limit=1,
            )
        if not order:
            return {"lines": [], "total": 0.0, "currency": config.currency_id.symbol or "$"}
        return {
            "company": config.company_id.name,
            "order": order.name if order.name != "/" else "",
            "table": f"Mesa {order.table_id.table_number}" if order.table_id else "Barra",
            "lines": [
                {
                    "name": line.product_id.display_name,
                    "qty": int(line.qty) if line.qty == int(line.qty) else line.qty,
                    "price": line.price_subtotal_incl,
                    "note": line.customer_note or "",
                }
                for line in order.lines
            ],
            "total": order.amount_total,
            "currency": config.currency_id.symbol or "$",
        }

    def _lr_render_page(self, config_id, token, table_id, payload):
        """Render the HTML page, escaping every dynamic value."""
        if payload["lines"]:
            lines = "\n".join(
                LINE_TEMPLATE.format(
                    name=html_escape(str(line["name"])),
                    qty=html_escape(str(line["qty"])),
                    price=html_escape(str(line["price"])),
                    note=html_escape(str(line["note"])),
                )
                for line in payload["lines"]
            )
        else:
            lines = EMPTY_LINE
        return PAGE_TEMPLATE.format(
            config_id=int(config_id),
            token=html_escape(str(token)),
            table_id=html_escape(str(table_id if table_id is not None else "")),
            company=html_escape(str(payload.get("company") or "")),
            order=html_escape(str(payload.get("order") or "")),
            table=html_escape(str(payload.get("table") or "")),
            total=html_escape(str(payload.get("total"))),
            currency=html_escape(str(payload.get("currency") or "")),
            lines=lines,
            empty_style=' style="display:none"' if payload["lines"] else "",
        )
