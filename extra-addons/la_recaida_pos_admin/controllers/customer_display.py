from odoo import http
from odoo.http import request
from odoo.tools import consteq

PAGE = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>La Recaída · Pantalla cliente</title>
<style>
  :root { color-scheme: dark; }
  * { box-sizing: border-box; }
  body { margin: 0; min-height: 100vh; background: #0a0a0a; color: #fafafa;
         font-family: "Plus Jakarta Sans", system-ui, sans-serif; }
  .wrap { min-height: 100vh; display: flex; flex-direction: column; padding: 28px 36px; }
  header { display: flex; align-items: center; justify-content: space-between; gap: 16px;
           border-bottom: 1px solid rgba(255,255,255,.08); padding-bottom: 16px; }
  .brand { display: flex; align-items: center; gap: 12px; }
  .brand img { width: 44px; height: 44px; border-radius: 999px; }
  .brand strong { font-size: 20px; font-weight: 600; }
  .brand small { display: block; color: #8e8e93; font-size: 11px; }
  .meta { color: #dfc498; font-family: ui-monospace, monospace; font-size: 16px; }
  main { flex: 1; display: flex; flex-direction: column; justify-content: center; gap: 22px; }
  .empty { text-align: center; color: #8e8e93; font-size: 18px; padding: 60px 0; }
  .order-head { display: flex; align-items: baseline; justify-content: space-between; gap: 20px; }
  .order-head h1 { margin: 0; font-size: 30px; }
  .order-head span { color: #8e8e93; font-size: 14px; }
  table { width: 100%; border-collapse: collapse; font-size: 22px; }
  th { text-align: left; color: #8e8e93; font-size: 11px; text-transform: uppercase;
       letter-spacing: .6px; padding: 10px 0; border-bottom: 1px solid rgba(255,255,255,.1); }
  td { padding: 14px 0; border-bottom: 1px solid rgba(255,255,255,.07); }
  td.qty { width: 70px; color: #dfc498; font-family: ui-monospace, monospace; }
  td.price { text-align: right; font-family: ui-monospace, monospace; color: #dfc498; }
  .total { display: flex; justify-content: space-between; align-items: baseline;
           border-top: 1px solid rgba(229,154,36,.5); padding-top: 18px; }
  .total span { color: #8e8e93; font-size: 13px; text-transform: uppercase; letter-spacing: .6px; }
  .total strong { font-family: ui-monospace, monospace; font-size: 44px; color: #e59a24; }
  footer { color: #6f655b; font-size: 11px; text-align: center; padding-top: 16px; }
</style>
</head>
<body data-config="__CONFIG_ID__" data-token="__TOKEN__">
<div class="wrap">
  <header>
    <div class="brand">
      <img src="/la_recaida_branding/static/src/img/logo.png" alt=""/>
      <div><strong>La Recaída Bar</strong><small>Pantalla para cliente</small></div>
    </div>
    <div class="meta" id="clock">--:--</div>
  </header>
  <main id="content"><div class="empty">Esperando comanda...</div></main>
  <footer>Gracias por su visita</footer>
</div>
<script>
const configId = Number(document.body.dataset.config);
const token = document.body.dataset.token;
const content = document.getElementById("content");
const clock = document.getElementById("clock");

function tick() {
  const d = new Date();
  clock.textContent = String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
}
tick(); setInterval(tick, 1000);

function render(data) {
  if (!data || !data.lines || !data.lines.length) {
    content.innerHTML = '<div class="empty">Esperando comanda...</div>';
    return;
  }
  content.innerHTML = "";
  const head = document.createElement("div");
  head.className = "order-head";
  const title = document.createElement("h1");
  title.textContent = data.table || "Mostrador";
  const meta = document.createElement("span");
  meta.textContent = data.order || "";
  head.append(title, meta);

  const table = document.createElement("table");
  const thead = document.createElement("thead");
  thead.innerHTML = "<tr><th>Cant.</th><th>Producto</th><th style='text-align:right'>Importe</th></tr>";
  const tbody = document.createElement("tbody");
  for (const line of data.lines) {
    const tr = document.createElement("tr");
    const qty = document.createElement("td");
    qty.className = "qty"; qty.textContent = line.qty + "×";
    const name = document.createElement("td");
    name.textContent = line.name;
    if (line.note) {
      const note = document.createElement("div");
      note.style.color = "#8e8e93"; note.style.fontSize = "12px"; note.textContent = line.note;
      name.appendChild(note);
    }
    const price = document.createElement("td");
    price.className = "price"; price.textContent = data.currency + Number(line.price).toFixed(2);
    tr.append(qty, name, price); tbody.appendChild(tr);
  }
  table.append(thead, tbody);

  const total = document.createElement("div");
  total.className = "total";
  const label = document.createElement("span"); label.textContent = "Total";
  const amount = document.createElement("strong");
  amount.textContent = data.currency + Number(data.total).toFixed(2);
  total.append(label, amount);
  content.append(head, table, total);
}

async function load() {
  try {
    const response = await fetch("/lr/customer-display/data", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({jsonrpc: "2.0", method: "call", params: {config_id: configId, token}}),
    });
    const json = await response.json();
    render(json.result);
  } catch (e) {}
}
load(); setInterval(load, 2000);
</script>
</body>
</html>
"""


class LrCustomerDisplay(http.Controller):
    @http.route("/lr/customer-display/<int:config_id>/<token>", auth="public", type="http")
    def page(self, config_id, token, **kw):
        config = request.env["pos.config"].sudo().browse(config_id).exists()
        if not config or not consteq(token, config.access_token):
            return request.not_found()
        html = PAGE.replace("__CONFIG_ID__", str(config.id)).replace("__TOKEN__", token)
        return request.make_response(
            html,
            headers=[("Content-Type", "text/html; charset=utf-8")],
        )

    @http.route("/lr/customer-display/data", auth="public", type="jsonrpc")
    def data(self, config_id=None, token=None, **kw):
        try:
            config_id = int(config_id or 0)
        except (TypeError, ValueError):
            return False
        config = request.env["pos.config"].sudo().browse(config_id).exists()
        if not config or not consteq(token or "", config.access_token):
            return False
        session = request.env["pos.session"].sudo().search(
            [("config_id", "=", config.id), ("state", "=", "opened")], limit=1
        )
        order = request.env["pos.order"].sudo().search(
            [
                ("config_id", "=", config.id),
                ("session_id", "=", session.id),
                ("state", "=", "draft"),
            ],
            order="date_order desc, id desc",
            limit=1,
        )
        if not order:
            return {"lines": [], "total": 0.0, "currency": config.currency_id.symbol or "$"}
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
            "table": f"Mesa {order.table_id.table_number}" if order.table_id else "Mostrador",
            "lines": lines,
            "total": order.amount_total,
            "currency": config.currency_id.symbol or "$",
        }
