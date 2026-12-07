from markupsafe import escape

from odoo import fields, http
from odoo.http import request

STATIONS = {"bar": "Barra", "kitchen": "Cocina"}


def _int_list(value):
    """Convierte una lista de ids recibida por RPC; ids inválidos -> []."""
    try:
        return [int(i) for i in (value or [])]
    except (TypeError, ValueError):
        return []


def _int_or_none(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None

PAGE = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%(title)s — La Recaída Bar</title>
<link rel="stylesheet" href="/la_recaida_branding/static/src/css/fonts.css">
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{background:#0a0a0a;color:#fafafa;font-family:Geist,system-ui,sans-serif;min-height:100vh}
header{display:flex;justify-content:space-between;align-items:center;padding:16px 24px;border-bottom:1px solid rgba(255,255,255,.07);background:#121212}
.brand{display:flex;gap:12px;align-items:center}
.brand img{width:40px;height:40px;border-radius:999px;border:1px solid rgba(223,196,152,.3)}
h1{font-family:'Plus Jakarta Sans',sans-serif;font-size:20px;font-weight:600}
h1 small{display:block;font-family:Geist;font-size:11px;color:#8e8e93;font-weight:400;margin-top:2px}
#clock{font-family:'Geist Mono',monospace;font-size:24px;font-weight:600;letter-spacing:-.5px}
.board{display:grid;grid-template-columns:repeat(3,1fr);gap:16px;padding:20px 24px}
.col h2{font-family:Geist;font-size:12px;font-weight:500;letter-spacing:.4px;text-transform:uppercase;color:#8e8e93;margin-bottom:10px;display:flex;justify-content:space-between}
.col h2 span{background:#1e1e1e;border:1px solid rgba(255,255,255,.07);border-radius:999px;padding:1px 8px;color:#fafafa}
.card{background:#161616;border:1px solid rgba(255,255,255,.07);border-radius:12px;padding:14px;margin-bottom:10px}
.card.new{border-left:2px solid #e59a24}
.card.preparing{border-left:2px solid #dfc498}
.card.ready{border-left:2px solid #22c55e;opacity:.85}
.row{display:flex;justify-content:space-between;gap:8px;align-items:baseline}
.tbl{font-family:'Plus Jakarta Sans',sans-serif;font-size:15px;font-weight:600}
.mins{font-family:'Geist Mono',monospace;font-size:12px;color:#8e8e93}
.mins.late{color:#ff5449}
.item{display:flex;gap:8px;margin-top:8px;font-size:14px}
.qty{font-family:'Geist Mono',monospace;color:#dfc498;min-width:22px}
.note{color:#8e8e93;font-size:12px;margin-top:6px}
.note-inline{color:#8e8e93;font-style:normal;font-size:12px}
.actions{display:flex;gap:8px;margin-top:12px}
button{flex:1;border-radius:8px;border:1px solid rgba(255,255,255,.09);background:#1e1e1e;color:#fafafa;font-family:Geist;font-size:12px;font-weight:500;padding:9px 10px;cursor:pointer;transition:all .1s ease-out}
button:hover{background:#181818;border-color:rgba(229,154,36,.5)}
button.primary{background:#e59a24;border-color:#e59a24;color:#120a00;font-weight:600}
button.primary:hover{background:#dfc498;border-color:#dfc498}
.empty{color:#8e8e93;font-size:12px;padding:16px;border:1px dashed rgba(255,255,255,.09);border-radius:12px;text-align:center}
</style>
</head>
<body>
<header>
  <div class="brand">
    <img src="/la_recaida_branding/static/src/img/logo.png" alt="La Recaída Bar">
    <h1>%(title)s<small>Comandas en vivo</small></h1>
  </div>
  <div id="clock">--:--</div>
</header>
<div class="board">
  <div class="col" id="col-new"><h2>Por preparar <span id="n-new">0</span></h2><div id="list-new"></div></div>
  <div class="col" id="col-preparing"><h2>En preparación <span id="n-preparing">0</span></h2><div id="list-preparing"></div></div>
  <div class="col" id="col-ready"><h2>Listo <span id="n-ready">0</span></h2><div id="list-ready"></div></div>
</div>
<script>
const STATION = "%(station)s";
const H = { "new": "Por preparar", "preparing": "En preparación", "ready": "Listo" };
const NEXT = { "new": "preparing", "preparing": "ready", "ready": "done" };
const LABEL = { "new": "Empezar", "preparing": "Listo", "ready": "Entregar" };

function rpc(url, params) {
  return fetch(url, { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ jsonrpc: "2.0", method: "call", params: params || {} }) })
    .then(r => r.json()).then(j => j.result);
}

let lastNew = -1;
function beep() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const o = ctx.createOscillator(), g = ctx.createGain();
    o.connect(g); g.connect(ctx.destination);
    o.type = "sine"; o.frequency.value = 880;
    g.gain.setValueAtTime(0.001, ctx.currentTime);
    g.gain.exponentialRampToValueAtTime(0.18, ctx.currentTime + 0.02);
    g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.35);
    o.start(); o.stop(ctx.currentTime + 0.36);
  } catch (e) {}
}

function tick() {
  const d = new Date();
  document.getElementById("clock").textContent =
    String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
}
tick(); setInterval(tick, 1000);

function esc(s) {
  const d = document.createElement("div");
  d.textContent = String(s);
  return d.innerHTML;
}

function card(t) {
  const div = document.createElement("div");
  div.className = "card " + t.state;
  const late = t.minutes >= 10 ? " late" : "";
  let items = "";
  t.lines.forEach(l => {
    items += '<div class="item"><span class="qty">' + esc(l.qty) + "×</span><span>" +
      esc(l.product) + (l.note ? ' <em class="note-inline">(' + esc(l.note) + ")</em>" : "") + "</span></div>";
  });
  div.innerHTML =
    '<div class="row"><span class="tbl">' + esc(t.table) + '</span>' +
    '<span class="mins' + late + '">' + esc(t.minutes) + " min</span></div>" + items;
  const actions = document.createElement("div");
  actions.className = "actions";
  const b = document.createElement("button");
  b.className = t.state === "ready" ? "" : "primary";
  b.textContent = LABEL[t.state] + " (" + t.lines.length + ")";
  const ids = t.lines.map(l => l.id);
  b.onclick = async () => { await rpc("/kds/set", { line_ids: ids, state: NEXT[t.state] }); load(); };
  actions.appendChild(b);
  const p = document.createElement("button");
  p.textContent = "Imprimir";
  p.style.flex = "0 0 auto";
  p.onclick = () => window.open("/kds/ticket?order_id=" + t.order_id + "&station=" + STATION, "_blank", "width=380,height=640");
  actions.appendChild(p);
  const c = document.createElement("button");
  c.textContent = "Cuenta";
  c.style.flex = "0 0 auto";
  c.onclick = () => window.open("/kds/cuenta?order_id=" + t.order_id, "_blank", "width=380,height=640");
  actions.appendChild(c);
  div.appendChild(actions);
  return div;
}

async function load() {
  const data = await rpc("/kds/data", { station: STATION });
  if (!data) return;
  for (const state of ["new", "preparing", "ready"]) {
    const list = document.getElementById("list-" + state);
    const tickets = data.filter(t => t.state === state);
    document.getElementById("n-" + state).textContent = tickets.length;
    list.innerHTML = "";
    if (!tickets.length) {
      list.innerHTML = '<div class="empty">Sin comandas</div>';
      continue;
    }
    tickets.forEach(t => list.appendChild(card(t)));
    if (state === "new") {
      document.title = (tickets.length ? "(" + tickets.length + ") " : "") +
        "KDS " + (STATION === "bar" ? "Barra" : "Cocina");
      if (lastNew >= 0 && tickets.length > lastNew) beep();
      lastNew = tickets.length;
    }
  }
}
load();
setInterval(load, 5000);
</script>
</body></html>
"""


TICKET = """<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><title>Comanda</title>
<style>
@page { size: 80mm auto; margin: 2mm; }
* { box-sizing: border-box; }
body { width: 72mm; margin: 0; font-family: "DejaVu Sans Mono", monospace; font-size: 12px; color: #000; }
h1 { font-size: 16px; text-align: center; margin: 0 0 2mm; letter-spacing: 1px; }
.meta { display: flex; justify-content: space-between; font-size: 13px; font-weight: bold; }
hr { border: 0; border-top: 1px dashed #000; margin: 2mm 0; }
.item { display: flex; gap: 2mm; margin: 1.5mm 0; font-size: 14px; }
.qty { font-weight: bold; min-width: 8mm; }
.note { font-size: 11px; padding-left: 10mm; }
.foot { text-align: center; font-size: 10px; margin-top: 3mm; }
@media screen { body { background: #fff; margin: 10px auto; padding: 8px; border: 1px solid #ddd; } }
</style></head><body>
<h1>LA RECAIDA BAR</h1>
<div class="meta"><span>%(table)s</span><span>%(station)s</span></div>
<div class="meta"><span>%(time)s</span><span>%(order_name)s</span></div>
<hr/>
%(items)s
<hr/>
<div class="foot">%(footer)s</div>
<script>window.addEventListener("load", () => setTimeout(() => window.print(), 300));</script>
</body></html>"""


CUENTA = """<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><title>Cuenta</title>
<style>
@page { size: 80mm auto; margin: 2mm; }
body { width: 72mm; margin: 0; font-family: "DejaVu Sans Mono", monospace; font-size: 12px; color: #000; }
h1 { font-size: 16px; text-align: center; margin: 0 0 1mm; letter-spacing: 1px; }
.sub { text-align: center; font-size: 10px; margin-bottom: 2mm; }
.meta { display: flex; justify-content: space-between; font-size: 12px; }
hr { border: 0; border-top: 1px dashed #000; margin: 2mm 0; }
.item { display: flex; justify-content: space-between; gap: 2mm; margin: 1.5mm 0; font-size: 13px; }
.item .l { flex: 1; }
.item .r { text-align: right; white-space: nowrap; }
.note { font-size: 10px; padding-left: 6mm; }
.total { display: flex; justify-content: space-between; font-size: 17px; font-weight: bold; margin-top: 2mm; }
.foot { text-align: center; font-size: 10px; margin-top: 3mm; }
@media screen { body { background: #fff; margin: 10px auto; padding: 8px; border: 1px solid #ddd; } }
</style></head><body>
<h1>LA RECAIDA BAR</h1>
<div class="sub">CANTARITOS · CERVEZAS</div>
<div class="meta"><span>%(table)s</span><span>%(time)s</span></div>
<div class="meta"><span>%(order_name)s</span><span>%(waiter)s</span></div>
<hr/>
%(items)s
<hr/>
<div class="total"><span>TOTAL</span><span>$%(total)s</span></div>
<div class="foot">Precios con IVA incluido · ¡Gracias por su visita!</div>
<script>window.addEventListener("load", () => setTimeout(() => window.print(), 300));</script>
</body></html>"""


class KdsController(http.Controller):

    def _check(self):
        if not request.env.user.has_group("point_of_sale.group_pos_user"):
            raise request.not_found()

    @http.route("/kds", auth="user", type="http")
    def kds_page(self, station="bar", **kw):
        self._check()
        if station not in STATIONS:
            station = "bar"
        html = PAGE % {
            "title": "KDS " + STATIONS[station],
            "station": station,
        }
        return request.make_response(
            html, headers=[("Content-Type", "text/html; charset=utf-8")]
        )

    @http.route("/kds/data", auth="user", type="jsonrpc")
    def kds_data(self, station="bar", **kw):
        self._check()
        if station not in STATIONS:
            station = "bar"
        lines = request.env["pos.order.line"].search(
            [
                ("kds_station", "=", station),
                ("kds_state", "in", ["new", "preparing", "ready"]),
                ("order_id.state", "in", ["draft", "paid", "done"]),
                "|",
                ("kds_sent_at", "!=", False),
                ("order_id.state", "in", ["paid", "done"]),
            ],
            order="id asc",
            limit=120,
        )
        now = fields.Datetime.now()
        order_state = {"new": 0, "preparing": 1, "ready": 2}
        tickets = {}
        for line in lines:
            order = line.order_id
            ticket = tickets.setdefault(
                order.id,
                {
                    "order_id": order.id,
                    "table": ("Mesa %s" % order.table_id.table_number)
                    if order.table_id
                    else (order.name or "Barra"),
                    "state": "ready",
                    "minutes": 0,
                    "lines": [],
                },
            )
            sent = line.kds_sent_at or line.create_date
            minutes = int((now - sent).total_seconds() // 60) if sent else 0
            ticket["minutes"] = max(ticket["minutes"], minutes)
            if order_state[line.kds_state] < order_state[ticket["state"]]:
                ticket["state"] = line.kds_state
            ticket["lines"].append(
                {
                    "id": line.id,
                    "product": line.product_id.display_name,
                    "qty": int(line.qty) if line.qty == int(line.qty) else line.qty,
                    "note": line.customer_note or "",
                }
            )
        return sorted(tickets.values(), key=lambda t: (-t["minutes"]))

    @http.route("/kds/set", auth="user", type="jsonrpc")
    def kds_set(self, line_ids=None, state=None, **kw):
        self._check()
        if not line_ids or state not in ("new", "preparing", "ready", "done"):
            return False
        lines = request.env["pos.order.line"].browse(_int_list(line_ids)).exists()
        if not lines:
            return False
        values = {"kds_state": state}
        if state == "new":
            values["kds_sent_at"] = fields.Datetime.now()
        lines.write(values)
        return True

    @http.route("/kds/ticket", auth="user", type="http")
    def kds_ticket(self, order_id=None, station="bar", **kw):
        self._check()
        oid = _int_or_none(order_id)
        order = request.env["pos.order"].browse(oid or 0).exists()
        if not order:
            return request.not_found()
        station = station if station in STATIONS else "bar"
        lines = order.lines.filtered(
            lambda l: l.kds_station == station and l.kds_state != "done"
        )
        rows = []
        for line in lines:
            qty = int(line.qty) if line.qty == int(line.qty) else line.qty
            rows.append(
                '<div class="item"><span class="qty">%s</span><span>%s</span></div>'
                % (escape(qty), escape(line.product_id.display_name))
            )
            if line.customer_note:
                rows.append('<div class="note">%s</div>' % escape(line.customer_note))
        if not rows:
            rows = ['<div class="item">Sin articulos pendientes</div>']
        table = (
            "Mesa %s" % order.table_id.table_number
            if order.table_id
            else (order.name or "Barra")
        )
        html = TICKET % {
            "table": escape(table),
            "station": STATIONS[station],
            "time": fields.Datetime.context_timestamp(order, fields.Datetime.now()).strftime("%H:%M"),
            "order_name": escape(order.name or ""),
            "items": "".join(rows),
            "footer": escape("Comanda %s" % (order.name or "")),
        }
        return request.make_response(
            html, headers=[("Content-Type", "text/html; charset=utf-8")]
        )

    @http.route("/kds/cuenta", auth="user", type="http")
    def kds_cuenta(self, order_id=None, **kw):
        self._check()
        oid = _int_or_none(order_id)
        order = request.env["pos.order"].browse(oid or 0).exists()
        if not order:
            return request.not_found()
        rows = []
        total = 0.0
        for line in order.lines:
            qty = int(line.qty) if line.qty == int(line.qty) else line.qty
            price = line.price_subtotal_incl or line.price_subtotal
            total += price
            rows.append(
                '<div class="item"><span class="l">%sx %s</span>'
                '<span class="r">$%.2f</span></div>'
                % (escape(qty), escape(line.product_id.display_name), price)
            )
            if line.customer_note:
                rows.append('<div class="note">%s</div>' % escape(line.customer_note))
        table = (
            "Mesa %s" % order.table_id.table_number
            if order.table_id
            else "Barra"
        )
        html = CUENTA % {
            "table": escape(table),
            "time": fields.Datetime.context_timestamp(order, fields.Datetime.now()).strftime("%d/%m %H:%M"),
            "order_name": escape(order.name or ""),
            "waiter": escape((order.user_id.name or "")[:20]),
            "items": "".join(rows),
            "total": "%.2f" % total,
        }
        return request.make_response(
            html, headers=[("Content-Type", "text/html; charset=utf-8")]
        )
