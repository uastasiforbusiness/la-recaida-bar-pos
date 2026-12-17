import json
import re

from markupsafe import Markup, escape
from odoo import fields, http
from odoo.http import request
from odoo.tools import consteq

STATIONS = {"bar": "Barra", "kitchen": "Cocina"}
_TEMPLATE_MARKER = re.compile(r"__LR_[A-Z_]+__")


def _render_template(template, values):
    return _TEMPLATE_MARKER.sub(lambda match: str(values[match.group(0)]), template)

# Gravedad de la variante de comanda cuando una tarjeta mezcla lineas.
EVENT_RANK = {"new": 0, "modified": 1, "partial_cancel": 2, "cancel": 3}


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


def _order_label(order):
    if order.table_id:
        return f"Mesa {order.table_id.table_number}"
    if order.floating_order_name:
        return order.floating_order_name
    if order.preset_id:
        return order.preset_id.name
    if order.name and order.name != "/":
        return order.name
    return "Mostrador"


def _lr_business_name(order):
    """Nombre del negocio para documentos impresos: la compañía del POS."""
    config = order.config_id
    return (config.company_id.name or config.name or "").strip()


def _lr_tax_legend(order):
    """Leyenda fiscal según cómo muestra impuestos la configuración."""
    if order.config_id.iface_tax_included == "subtotal":
        return "Precios sin IVA incluido · ¡Gracias por su visita!"
    return "Precios con IVA incluido · ¡Gracias por su visita!"


def _line_modifiers(line):
    names = line.attribute_value_ids.mapped("display_name")
    for custom in line.custom_attribute_value_ids:
        attr = custom.custom_product_template_attribute_value_id
        value = custom.custom_value
        names.append(f"{attr.display_name}: {value}" if value else attr.display_name)
    return names


PAGE = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__LR_TITLE__ — La Recaída Bar</title>
<link rel="stylesheet" href="/la_recaida_base/static/src/css/tokens.css">
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--lr-bg);color:var(--lr-text);font-family:var(--lr-font-ui);min-height:100vh}
header{display:flex;justify-content:space-between;align-items:center;padding:16px 24px;border-bottom:1px solid rgba(255,255,255,.07);background:var(--lr-surface)}
.brand{display:flex;gap:12px;align-items:center}
h1{font-family:var(--lr-font-display);font-size:20px;font-weight:600}
h1 small{display:block;font-family:var(--lr-font-ui);font-size:11px;color:var(--lr-muted);font-weight:400;margin-top:2px}
#clock{font-family:var(--lr-font-mono);font-size:24px;font-weight:600;letter-spacing:-.5px}
.board{display:grid;grid-template-columns:repeat(3,1fr);gap:16px;padding:20px 24px}
.col h2{font-family:var(--lr-font-ui);font-size:12px;font-weight:500;letter-spacing:.4px;text-transform:uppercase;color:var(--lr-muted);margin-bottom:10px;display:flex;justify-content:space-between}
.col h2 span{background:var(--lr-interactive);border:1px solid rgba(255,255,255,.07);border-radius:999px;padding:1px 8px;color:var(--lr-text)}
.card{background:var(--lr-tile);border:1px solid rgba(255,255,255,.07);border-radius:12px;padding:14px;margin-bottom:10px}
.card.new{border-left:2px solid var(--lr-accent)}
.card.preparing{border-left:2px solid var(--lr-sand)}
.card.ready{border-left:2px solid var(--lr-ok);opacity:.85}
.card.ev-modified{border-left-color:var(--lr-warn)}
.card.ev-partial_cancel{border-left-color:var(--lr-danger)}
.card.ev-cancel{border-left-color:var(--lr-danger);opacity:.7}
.ev{font-family:var(--lr-font-ui);font-size:10px;border-radius:999px;padding:1px 6px;border:1px solid rgba(255,84,73,.5);color:var(--lr-danger);margin-left:6px;white-space:nowrap}
.row{display:flex;justify-content:space-between;gap:8px;align-items:baseline}
.tbl{font-family:var(--lr-font-display);font-size:15px;font-weight:600}
.mins{font-family:var(--lr-font-mono);font-size:12px;color:var(--lr-muted)}
.mins.late{color:var(--lr-danger)}
.item{display:flex;gap:8px;margin-top:6px;font-size:14px;width:100%;text-align:left;padding:6px 4px;border-radius:8px;background:transparent;border:0;color:inherit;align-items:flex-start}
.item:hover{background:var(--lr-interactive)}
.item-main{flex:1}
.item-state{font-family:var(--lr-font-ui);font-size:10px;color:var(--lr-muted);border:1px solid rgba(255,255,255,.09);border-radius:999px;padding:1px 6px;white-space:nowrap}
.item-new .item-state{color:var(--lr-accent);border-color:rgba(229,154,36,.4)}
.item-preparing .item-state{color:var(--lr-sand);border-color:rgba(223,196,152,.4)}
.item-ready .item-state{color:var(--lr-ok);border-color:rgba(34,197,94,.4)}
.mods{color:var(--lr-sand);font-size:11px;margin-top:2px}
.course{color:var(--lr-muted);font-size:11px;margin-left:6px;border:1px solid rgba(255,255,255,.09);border-radius:999px;padding:0 5px}
.paid{font-family:var(--lr-font-ui);font-size:10px;color:var(--lr-ok);border:1px solid rgba(34,197,94,.4);border-radius:999px;padding:1px 6px}
.order-note{color:var(--lr-sand);font-size:12px;margin-top:8px;border-top:1px solid rgba(255,255,255,.07);padding-top:6px}
.qty{font-family:var(--lr-font-mono);color:var(--lr-sand);min-width:22px}
.note{color:var(--lr-muted);font-size:12px;margin-top:4px}
.actions{display:flex;gap:8px;margin-top:12px}
button{flex:1;border-radius:8px;border:1px solid rgba(255,255,255,.09);background:var(--lr-interactive);color:var(--lr-text);font-family:var(--lr-font-ui);font-size:12px;font-weight:500;padding:9px 10px;cursor:pointer;transition:all .1s ease-out}
button:hover{background:var(--lr-elevated);border-color:rgba(229,154,36,.5)}
button.primary{background:var(--lr-accent);border-color:var(--lr-accent);color:var(--lr-on-accent);font-weight:600}
button.primary:hover{background:var(--lr-sand);border-color:var(--lr-sand)}
.empty{color:var(--lr-muted);font-size:12px;padding:16px;border:1px dashed rgba(255,255,255,.09);border-radius:12px;text-align:center}
</style>
</head>
<body class="lr-app">
<header>
  <div class="brand">
    <h1>__LR_TITLE__<small>Comandas en vivo</small></h1>
  </div>
  <div id="clock">--:--</div>
</header>
<div class="board">
  <div class="col" id="col-new"><h2>Por preparar <span id="n-new">0</span></h2><div id="list-new"></div></div>
  <div class="col" id="col-preparing"><h2>En preparación <span id="n-preparing">0</span></h2><div id="list-preparing"></div></div>
  <div class="col" id="col-ready"><h2>Listo <span id="n-ready">0</span></h2><div id="list-ready"></div></div>
</div>
<script>
const STATION = "__LR_STATION__";
const CAN_MANAGE = __LR_CAN_MANAGE__;
const H = { "new": "Por preparar", "preparing": "En preparación", "ready": "Listo" };
const NEXT = { "new": "preparing", "preparing": "ready", "ready": "done" };
const LABEL = { "new": "Empezar", "preparing": "Listo", "ready": "Entregar" };
const EV = { "new": "Nueva", "modified": "Modificada", "partial_cancel": "Cancelación parcial", "cancel": "Cancelada" };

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

function lineHtml(l) {
  const course = l.course ? '<span class="course">' + esc(l.course) + "</span>" : "";
  const mods = (l.modifiers || []).map(esc).join(" · ");
  const customerNote = l.customer_note ? '<div class="note">' + esc(l.customer_note) + "</div>" : "";
  const productNote = l.note && l.note !== l.customer_note ? '<div class="note">' + esc(l.note) + "</div>" : "";
  const times = [
    l.sent_at ? "Enviada: " + l.sent_at : "",
    l.started_at ? "Inicio: " + l.started_at : "",
    l.ready_at ? "Lista: " + l.ready_at : "",
  ].filter(Boolean).join(" · ");
  return '<button type="button" class="item item-' + esc(l.state) + '" data-line="' + esc(l.id) + '" title="' + esc(times) + '">' +
    '<span class="qty">' + esc(l.qty) + "×</span>" +
    '<span class="item-main"><span>' + esc(l.product) + course + "</span>" +
    (mods ? '<div class="mods">' + mods + "</div>" : "") + customerNote + productNote + "</span>" +
    '<span class="item-state">' + esc(H[l.state] || l.state) + "</span></button>";
}

function card(t) {
  const div = document.createElement("div");
  div.className = "card " + t.state + " ev-" + (t.event || "new");
  const late = t.minutes >= 10 ? " late" : "";
  const items = t.lines.map(lineHtml).join("");
  const checkCount = (t.order_ids || []).length;
  const checks = checkCount > 1 ? '<span class="course">' + esc(checkCount + " cuentas") + "</span>" : "";
  const event = t.event && t.event !== "new" ? '<span class="ev">' + esc(EV[t.event] || t.event) + "</span>" : "";
  const paid = t.paid ? '<span class="paid">Pagada</span>' : "";
  const orderNote = t.order_note ? '<div class="order-note">' + esc(t.order_note) + "</div>" : "";
  div.innerHTML =
    '<div class="row"><span class="tbl">' + esc(t.table) + checks + event + "</span>" +
    '<span class="row">' + paid + '<span class="mins' + late + '">' + esc(t.minutes) + " min</span></span></div>" +
    items + orderNote;
  div.querySelectorAll("button.item").forEach(btn => {
    btn.onclick = async () => {
      const id = Number(btn.dataset.line);
      const line = t.lines.find(x => x.id === id);
      if (!line) return;
      await rpc("/kds/set", { line_ids: [id], state: NEXT[line.state], station: STATION });
      load();
    };
  });
  const actions = document.createElement("div");
  actions.className = "actions";
  const b = document.createElement("button");
  b.className = t.state === "ready" ? "" : "primary";
  const ids = t.lines.filter(l => l.state === t.state).map(l => l.id);
  const same = ids.length === t.lines.length;
  b.textContent = (same ? LABEL[t.state] : "Avanzar " + H[t.state]) + " (" + ids.length + ")";
  b.onclick = async () => { await rpc("/kds/set", { line_ids: ids, state: NEXT[t.state], station: STATION }); load(); };
  actions.appendChild(b);
  const recall = document.createElement("button");
  recall.textContent = "Recall";
  recall.title = "Volver a Por preparar";
  recall.style.flex = "0 0 auto";
  recall.onclick = async () => {
    await rpc("/kds/set", {
      line_ids: t.lines.map((l) => l.id),
      state: "new",
      station: STATION,
    });
    load();
  };
  if (CAN_MANAGE) actions.appendChild(recall);
  const p = document.createElement("button");
  p.textContent = "Imprimir";
  p.style.flex = "0 0 auto";
  p.title = "Reimprime la comanda de la mesa y curso";
  p.onclick = () => window.open("/kds/ticket?order_id=" + t.order_id + "&station=" + STATION, "_blank", "width=380,height=640");
  if (CAN_MANAGE) actions.appendChild(p);
  const c = document.createElement("button");
  c.textContent = "Cuenta";
  c.style.flex = "0 0 auto";
  c.title = "Imprime la pre-cuenta";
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


PICKUP = """<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Pedidos — La Recaída Bar</title>
<link rel="stylesheet" href="/la_recaida_base/static/src/css/tokens.css">
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--lr-bg);color:var(--lr-text);font-family:var(--lr-font-ui);min-height:100vh;padding:24px}
header{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid rgba(255,255,255,.08);padding-bottom:14px;margin-bottom:20px}
h1{font-family:var(--lr-font-display);font-size:28px;font-weight:600}
#clock{font-family:var(--lr-font-mono);font-size:26px}
.board{display:grid;grid-template-columns:1fr 1fr;gap:24px}
.col h2{font-size:14px;letter-spacing:.6px;text-transform:uppercase;color:var(--lr-muted);margin-bottom:12px}
.card{background:var(--lr-tile);border:1px solid rgba(255,255,255,.08);border-radius:14px;padding:16px;margin-bottom:12px}
.card.ready{border-color:rgba(34,197,94,.55)}
.ticket{font-family:var(--lr-font-display);font-size:34px;font-weight:700;margin-bottom:8px}
.item{font-size:18px;color:var(--lr-sand);margin-top:4px}
.empty{color:var(--lr-muted);font-size:16px;padding:20px;border:1px dashed rgba(255,255,255,.1);border-radius:14px;text-align:center}
</style></head><body class="lr-app">
<header><h1>Pedidos · La Recaída Bar</h1><div id="clock">--:--</div></header>
<div class="board">
  <div class="col"><h2>En preparación</h2><div id="preparing"></div></div>
  <div class="col"><h2>Listo, pasa por tu pedido</h2><div id="ready"></div></div>
</div>
<script>
const CONFIG_ID = __LR_CONFIG_ID__;
const TOKEN = __LR_TOKEN__;

function esc(value) {
  const node = document.createElement("div");
  node.textContent = String(value == null ? "" : value);
  return node.innerHTML;
}

function render(id, list, isReady) {
  const node = document.getElementById(id);
  if (!list || !list.length) {
    node.innerHTML = '<div class="empty">Sin pedidos</div>';
    return;
  }
  node.innerHTML = list.map((ticket) =>
    '<div class="card' + (isReady ? " ready" : "") + '">' +
    '<div class="ticket">' + esc(ticket.label) + "</div>" +
    (ticket.items || []).map((item) =>
      '<div class="item">' + esc(item.qty) + "× " + esc(item.name) + "</div>"
    ).join("") + "</div>"
  ).join("");
}

async function load() {
  try {
    const response = await fetch("/lr/pickup/data", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ jsonrpc: "2.0", method: "call",
        params: { config_id: CONFIG_ID, token: TOKEN } }),
    });
    const payload = (await response.json()).result;
    if (!payload) return;
    render("preparing", payload.preparing, false);
    render("ready", payload.ready, true);
  } catch (error) {}
}

function tick() {
  const now = new Date();
  document.getElementById("clock").textContent =
    String(now.getHours()).padStart(2, "0") + ":" + String(now.getMinutes()).padStart(2, "0");
}
tick(); setInterval(tick, 1000);
load(); setInterval(load, 5000);
</script>
</body></html>"""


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
 .order-note { padding-left: 0; font-weight: bold; white-space: pre-wrap; }
 .foot { text-align: center; font-size: 10px; margin-top: 3mm; }
@media screen { body { background: #fff; margin: 10px auto; padding: 8px; border: 1px solid #ddd; } }
</style></head><body class="lr-app">
<h1>%(business)s</h1>
<div class="meta"><span>%(table)s</span><span>%(station)s</span></div>
 <div class="meta"><span>%(time)s</span><span>%(order_name)s</span></div>
 <hr/>
 %(note)s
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
.meta { display: flex; justify-content: space-between; font-size: 12px; }
hr { border: 0; border-top: 1px dashed #000; margin: 2mm 0; }
.item { display: flex; justify-content: space-between; gap: 2mm; margin: 1.5mm 0; font-size: 13px; }
.item .l { flex: 1; }
.item .r { text-align: right; white-space: nowrap; }
 .note { font-size: 10px; padding-left: 6mm; }
 .order-note { padding-left: 0; font-weight: bold; white-space: pre-wrap; }
 .total { display: flex; justify-content: space-between; font-size: 17px; font-weight: bold; margin-top: 2mm; }
.foot { text-align: center; font-size: 10px; margin-top: 3mm; }
@media screen { body { background: #fff; margin: 10px auto; padding: 8px; border: 1px solid #ddd; } }
</style></head><body class="lr-app">
<h1>__LR_BUSINESS__</h1>
<div class="meta"><span>__LR_TABLE__</span><span>__LR_TIME__</span></div>
 <div class="meta"><span>__LR_ORDER_NAME__</span><span>__LR_WAITER__</span></div>
 <hr/>
 __LR_NOTE__
 __LR_ITEMS__
<hr/>
<div class="total"><span>TOTAL</span><span>$__LR_TOTAL__</span></div>
<div class="foot">__LR_TAX_LEGEND__</div>
<script>window.addEventListener("load", () => setTimeout(() => window.print(), 300));</script>
</body></html>"""


class KdsController(http.Controller):

    def _check(self, manage=False):
        """Autoriza la ruta por grupo KDS, no por el grupo POS general.

        `manage` exige el grupo de gestion: recall y reimpresion cambian el
        flujo que barra/cocina ya trabajo.
        """
        user = request.env.user
        if not user._lr_can_use_kds():
            raise request.not_found()
        if manage and not user._lr_can_manage_kds():
            raise request.not_found()

    @http.route("/kds", auth="user", type="http")
    def kds_page(self, station="bar", **kw):
        self._check()
        if station not in STATIONS:
            station = "bar"
        html = _render_template(
            PAGE,
            {
                "__LR_TITLE__": escape("KDS " + STATIONS[station]),
                "__LR_STATION__": escape(station),
                "__LR_CAN_MANAGE__": (
                    "true" if request.env.user._lr_can_manage_kds() else "false"
                ),
            },
        )
        return request.make_response(
            html, headers=[("Content-Type", "text/html; charset=utf-8")]
        )

    @http.route("/kds/data", auth="user", type="jsonrpc")
    def kds_data(self, station="bar", **kw):
        self._check()
        if station not in STATIONS:
            station = "bar"
        lines = (
            request.env["pos.order.line"]
            ._kds_board_lines(station)
            .filtered(
                lambda line: line.order_id.config_id._lr_kds_allowed()
                and line.order_id.company_id in request.env.companies
            )
        )
        now = fields.Datetime.now()
        order_state = {"new": 0, "preparing": 1, "ready": 2}
        tickets = {}
        for line in lines:
            order = line.order_id
            # One kitchen ticket per table + course, regardless of how many checks
            # the table has. Bar tabs (no table) stay grouped by order.
            table_key = f"t{order.table_id.id}" if order.table_id else f"o{order.id}"
            ticket_key = (table_key, line.course_id.id or 0)
            ticket = tickets.setdefault(
                ticket_key,
                {
                    "order_id": order.id,
                    "order_ids": [],
                    "table": _order_label(order),
                    "state": "ready",
                    "event": "new",
                    "minutes": 0,
                    "paid": True,
                    "order_note": "",
                    "lines": [],
                },
            )
            if order.id not in ticket["order_ids"]:
                ticket["order_ids"].append(order.id)
            ticket["paid"] = ticket["paid"] and order.state in ("paid", "done")
            event = line.lr_kds_event or "new"
            if EVENT_RANK.get(event, 0) > EVENT_RANK.get(ticket["event"], 0):
                ticket["event"] = event
            if not ticket["order_note"] and order.general_customer_note:
                ticket["order_note"] = order.general_customer_note
            sent = line.kds_sent_at
            minutes = int((now - sent).total_seconds() // 60) if sent else 0
            ticket["minutes"] = max(ticket["minutes"], minutes)
            if order_state.get(line.kds_state, 0) < order_state.get(ticket["state"], 0):
                ticket["state"] = line.kds_state
            ticket["lines"].append(
                {
                    "id": line.id,
                    "product": line.product_id.display_name,
                    "qty": int(line.qty) if line.qty == int(line.qty) else line.qty,
                    "state": line.kds_state,
                    "course": line.course_id.name or "",
                    "event": event,
                    "modifiers": _line_modifiers(line),
                    "customer_note": line.customer_note or "",
                    "note": line.note or "",
                    "sent_at": (
                        fields.Datetime.to_string(line.kds_sent_at)
                        if line.kds_sent_at
                        else ""
                    ),
                    "started_at": (
                        fields.Datetime.to_string(line.kds_started_at)
                        if line.kds_started_at
                        else ""
                    ),
                    "ready_at": (
                        fields.Datetime.to_string(line.kds_ready_at)
                        if line.kds_ready_at
                        else ""
                    ),
                }
            )
        return sorted(tickets.values(), key=lambda t: (-t["minutes"]))

    # ------------------------------------------------------------------
    # Pantalla de recogida (TV de mostrador)
    # ------------------------------------------------------------------
    def _lr_pickup_config(self, config_id, token):
        """Config válida por token: la vista es pública pero no adivinable."""
        try:
            config_id = int(config_id)
        except (TypeError, ValueError):
            return False
        config = request.env["pos.config"].sudo().browse(config_id).exists()
        if not config or not token or not config.access_token:
            return False
        if not consteq(str(config.access_token), str(token)):
            return False
        return config

    @http.route("/lr/pickup/<int:config_id>/<token>", auth="public", type="http")
    def pickup_page(self, config_id, token, **kw):
        config = self._lr_pickup_config(config_id, token)
        if not config:
            raise request.not_found()
        # El token se incrusta en JavaScript: json.dumps lo entrecomilla y
        # escapa comillas o barras invertidas si el token se personalizó; "<"
        # y separadores de línea se neutralizan para no cerrar el bloque <script>.
        token_js = (
            json.dumps(token)
            .replace("<", "\\u003c")
            .replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029")
        )
        html = _render_template(
            PICKUP,
            {"__LR_CONFIG_ID__": int(config.id), "__LR_TOKEN__": token_js},
        )
        return request.make_response(
            html, headers=[("Content-Type", "text/html; charset=utf-8")]
        )

    @http.route("/lr/pickup/data", auth="public", type="jsonrpc", csrf=False)
    def pickup_data(self, config_id=None, token=None, **kw):
        config = self._lr_pickup_config(config_id, token)
        if not config:
            return False
        return (
            request.env["pos.order.line"]
            .sudo()
            ._kds_pickup_data(config=config)
        )

    @http.route("/kds/set", auth="user", type="jsonrpc")
    def kds_set(self, line_ids=None, state=None, station=None, **kw):
        self._check()
        if (
            station not in STATIONS
            or not line_ids
            or state not in ("new", "preparing", "ready", "done")
            or (state == "new" and not request.env.user._lr_can_manage_kds())
        ):
            return False
        lines = (
            request.env["pos.order.line"]
            .browse(_int_list(line_ids))
            .exists()
            .filtered(
                lambda line: line.kds_station == station
                and line.order_id.state != "cancel"
                and line.order_id.company_id in request.env.companies
                and line.order_id.config_id._lr_kds_allowed()
            )
        )
        if not lines:
            return False
        lines.kds_set_state(state)
        return True

    def _kds_ticket_orders(self, table, station):
        """Todas las cuentas con comanda pendiente en la mesa para la
        estación dada, el mismo conjunto que /kds/data agrupa en un ticket."""
        return table.env["pos.order"].search(
            [
                ("table_id", "=", table.id),
                ("session_id.state", "=", "opened"),
                ("state", "!=", "cancel"),
            ]
        ).filtered(
            lambda order: order.lines.filtered(
                lambda l: l.kds_station == station and l._kds_visible()
            )
        )

    @http.route("/kds/ticket", auth="user", type="http")
    def kds_ticket(self, order_id=None, station="bar", **kw):
        self._check(manage=True)
        oid = _int_or_none(order_id)
        order = request.env["pos.order"].browse(oid or 0).exists()
        if (
            not order
            or order.company_id not in request.env.companies
            or not order.has_access("read")
        ):
            return request.not_found()
        station = station if station in STATIONS else "bar"
        html = self._kds_ticket_html(order, station)
        return request.make_response(
            html, headers=[("Content-Type", "text/html; charset=utf-8")]
        )

    def _kds_ticket_html(self, order, station):
        # Un ticket de mesa agrupa todas las cuentas de la mesa con el mismo
        # curso: la reimpresión debe incluir cada cuenta, no solo la primera.
        ticket_orders = order
        if order.table_id:
            ticket_orders = self._kds_ticket_orders(order.table_id, station)
        if "lr_split_root_id" in order._fields:
            ticket_orders |= ticket_orders.mapped("lr_split_root_id")
        lines = ticket_orders.mapped("lines").filtered(
            lambda l: l.kds_station == station and l._kds_visible()
        )
        rows = []
        for line in lines:
            qty = int(line.qty) if line.qty == int(line.qty) else line.qty
            product = escape(line.product_id.display_name)
            if line.course_id:
                product += f' <span class="note">{escape(line.course_id.name)}</span>'
            rows.append(
                f'<div class="item"><span class="qty">{escape(qty)}</span>'
                f'<span>{product}</span></div>'
            )
            modifiers = _line_modifiers(line)
            if modifiers:
                rows.append(
                    f'<div class="note">{escape(", ".join(modifiers))}</div>'
                )
            note = line.customer_note or line.note
            if note:
                rows.append(f'<div class="note">{escape(note)}</div>')
        if not rows:
            rows = ['<div class="item">Sin articulos pendientes</div>']
        table = _order_label(order)
        notes = []
        for check in ticket_orders:
            note = (check.general_customer_note or "").strip()
            if note and note not in notes:
                notes.append(note)
        note_html = "".join(
            f'<div class="note order-note">NOTA CLIENTE: {escape(note)}</div>'
            for note in notes
        )
        checks = len(ticket_orders)
        check_names = ", ".join(
            name for name in ticket_orders.mapped("name") if name
        )
        return TICKET % {
            "business": escape(_lr_business_name(order)),
            "table": escape(table),
            "station": STATIONS[station],
            "time": fields.Datetime.context_timestamp(order, fields.Datetime.now()).strftime("%H:%M"),
            "order_name": escape(order.name or ""),
            "note": note_html,
            "items": "".join(rows),
            "footer": escape(
                "Comanda %s%s"
                % (
                    order.name or "",
                    f" · {checks} cuentas: {check_names}" if checks > 1 else "",
                )
            ),
        }

    @http.route("/kds/cuenta", auth="user", type="http")
    def kds_cuenta(self, order_id=None, **kw):
        self._check()
        oid = _int_or_none(order_id)
        order = request.env["pos.order"].browse(oid or 0).exists()
        if (
            not order
            or order.company_id not in request.env.companies
            or not order.has_access("read")
        ):
            return request.not_found()
        return request.make_response(
            self._kds_cuenta_html(order),
            headers=[("Content-Type", "text/html; charset=utf-8")],
        )

    def _kds_cuenta_html(self, order):
        rows = []
        total = 0.0
        for line in order.lines:
            qty = int(line.qty) if line.qty == int(line.qty) else line.qty
            price = line.price_subtotal_incl or line.price_subtotal
            total += price
            rows.append(
                Markup(
                    '<div class="item"><span class="l">{}x {}</span>'
                    '<span class="r">${}</span></div>'
                ).format(
                    escape(qty),
                    escape(line.product_id.display_name),
                    f"{price:.2f}",
                )
            )
            modifiers = _line_modifiers(line)
            if modifiers:
                rows.append(
                    Markup('<div class="note">{}</div>').format(
                        escape(", ".join(modifiers))
                    )
                )
            if line.customer_note:
                rows.append(
                    Markup('<div class="note">{}</div>').format(
                        escape(line.customer_note)
                    )
                )
        table = _order_label(order)
        general_note = (order.general_customer_note or "").strip()
        if not general_note and "lr_split_root_id" in order._fields:
            root = order.lr_split_root_id
            general_note = (root.general_customer_note or "").strip() if root else ""
        note_html = (
            Markup('<div class="note order-note">NOTA CLIENTE: {}</div>').format(
                escape(general_note)
            )
            if general_note
            else ""
        )
        return _render_template(
            CUENTA,
            {
                "__LR_BUSINESS__": escape(_lr_business_name(order)),
                "__LR_TAX_LEGEND__": escape(_lr_tax_legend(order)),
                "__LR_TABLE__": escape(table),
                "__LR_TIME__": fields.Datetime.context_timestamp(
                    order, fields.Datetime.now()
                ).strftime("%d/%m %H:%M"),
                "__LR_ORDER_NAME__": escape(order.name or ""),
                "__LR_WAITER__": escape((order.user_id.name or "")[:20]),
                "__LR_NOTE__": note_html,
                "__LR_ITEMS__": Markup("").join(rows),
                "__LR_TOTAL__": f"{total:.2f}",
            },
        )
