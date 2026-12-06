from odoo import fields, http
from odoo.http import request

STATIONS = {"bar": "Barra", "kitchen": "Cocina"}

PAGE = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%(title)s — La Recaída Bar</title>
<link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@600;700&family=Geist:wght@400;500;600&family=Geist+Mono:wght@500;600&display=swap" rel="stylesheet">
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

function card(line) {
  const div = document.createElement("div");
  div.className = "card " + line.state;
  const late = line.minutes >= 10 ? " late" : "";
  div.innerHTML =
    '<div class="row"><span class="tbl">' + line.table + '</span>' +
    '<span class="mins' + late + '">' + line.minutes + " min</span></div>" +
    '<div class="item"><span class="qty">' + line.qty + "×</span><span>" + line.product + "</span></div>" +
    (line.note ? '<div class="note">' + line.note + "</div>" : "");
  const actions = document.createElement("div");
  actions.className = "actions";
  const b = document.createElement("button");
  b.className = line.state === "ready" ? "" : "primary";
  b.textContent = LABEL[line.state];
  b.onclick = async () => { await rpc("/kds/set", { line_id: line.id, state: NEXT[line.state] }); load(); };
  actions.appendChild(b);
  div.appendChild(actions);
  return div;
}

async function load() {
  const data = await rpc("/kds/data", { station: STATION });
  if (!data) return;
  for (const state of ["new", "preparing", "ready"]) {
    const list = document.getElementById("list-" + state);
    const items = data.filter(l => l.state === state);
    document.getElementById("n-" + state).textContent = items.length;
    list.innerHTML = "";
    if (!items.length) {
      list.innerHTML = '<div class="empty">Sin comandas</div>';
      continue;
    }
    items.forEach(l => list.appendChild(card(l)));

    if (state === "new") {
      document.title = (items.length ? "(" + items.length + ") " : "") + "KDS " + (STATION === "bar" ? "Barra" : "Cocina");
      if (lastNew >= 0 && items.length > lastNew) {
        beep();
      }
      lastNew = items.length;
    }
  }
}
load();
setInterval(load, 5000);
</script>
</body></html>
"""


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

    @http.route("/kds/data", auth="user", type="json")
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
            limit=60,
        )
        now = fields.Datetime.now()
        out = []
        for line in lines:
            sent = line.kds_sent_at or line.create_date
            minutes = int((now - sent).total_seconds() // 60) if sent else 0
            table = line.order_id.table_id.table_number
            out.append(
                {
                    "id": line.id,
                    "state": line.kds_state,
                    "product": line.product_id.display_name,
                    "qty": int(line.qty) if line.qty == int(line.qty) else line.qty,
                    "note": line.customer_note or "",
                    "table": ("Mesa %s" % table) if table else (line.order_id.name or "Barra"),
                    "minutes": minutes,
                }
            )
        return out

    @http.route("/kds/set", auth="user", type="json")
    def kds_set(self, line_id=None, state=None, **kw):
        self._check()
        if not line_id or state not in ("new", "preparing", "ready", "done"):
            return False
        line = request.env["pos.order.line"].browse(int(line_id))
        if not line.exists():
            return False
        values = {"kds_state": state}
        if state == "new":
            values["kds_sent_at"] = fields.Datetime.now()
        line.write(values)
        return True
