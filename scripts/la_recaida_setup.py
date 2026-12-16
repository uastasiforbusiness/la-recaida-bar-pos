"""Configura Odoo como POS de restaurante-bar "La Recaída Bar".

Idempotente: se puede volver a ejecutar sin duplicar productos ni mesas.
Archiva (no borra) los datos demo para conservar el historial de órdenes.
"""
import base64
import os
import uuid
from typing import Any, cast

# `env` lo inyecta `odoo shell` antes de ejecutar el archivo.
env = cast(Any, globals().get("env"))

DRY_RUN = os.environ.get("DRY_RUN") == "1"
if not DRY_RUN and os.environ.get("CONFIRM_DESTRUCTIVE") != "1":
    raise SystemExit(
        "Este script reescribe la empresa, el catalogo, las sesiones y la "
        "configuracion POS. Ejecutalo con CONFIRM_DESTRUCTIVE=1; para solo "
        "ver el alcance usa DRY_RUN=1."
    )

COMPANY_NAME = "La Recaída Bar"
LOGO_PATH = "/tmp/la-recaida-logo.jpg"
LOGO_PATH_MODULE = (
    "/mnt/extra-addons/la_recaida_branding/static/src/img/logo.png"
)

MENU = {
    "Cervezas": [
        ("Cubeta 12 Medias", 399.0),
        ("Cubeta 5 Medias", 199.0),
        ("Caguama", 70.0),
        ("Cerveza Media", 40.0),
        ("Michelada 1 Litro", 110.0),
        ("Michelada Medio", 60.0),
        ("Chelada Litro", 95.0),
        ("Chelada Medio", 55.0),
    ],
    "Medios Litros": [
        ("Paloma 1/2 L", 95.0),
        ("Mojitos 1/2 L", 95.0),
        ("Cantarito 1/2 L", 95.0),
        ("Gin 1/2 L", 95.0),
        ("Clericot 1/2 L", 95.0),
    ],
    "Litros": [
        ("Paloma 1 L", 180.0),
        ("Mojitos 1 L", 180.0),
        ("Cantarito 1 L", 180.0),
        ("Gin 1 L", 180.0),
        ("Clericot 1 L", 180.0),
    ],
    "Alimentos": [
        ("Alitas", 145.0),
        ("Hamburguesa", 165.0),
        ("Quesadilla", 85.0),
        ("Salmón", 260.0),
        ("T-Bone", 320.0),
    ],
}

POS_CATEGORIES = [
    ("Cervezas", 1),
    ("Medios Litros", 2),
    ("Litros", 3),
    ("Alimentos", 4),
]

# ---------------------------------------------------------------- empresa/logo
company = env.company

if DRY_RUN:
    print("DRY RUN: no se escribe nada")
    print("  Empresa:", company.name)
    print(
        "  Sesiones abiertas:",
        env["pos.session"].search_count(
            [("state", "!=", "closed"), ("config_id.company_id", "=", company.id)]
        ),
    )
    print(
        "  Configuraciones POS:",
        env["pos.config"].search_count([("company_id", "=", company.id)]),
    )
    print(
        "  Productos activos de la compania:",
        env["product.template"].search_count(
            [("company_id", "in", (company.id, False))]
        ),
    )
    raise SystemExit(0)

target_config = env["pos.config"].search(
    [("name", "=", COMPANY_NAME), ("company_id", "=", company.id)], limit=1
)
if target_config:
    open_session = env["pos.session"].search(
        [("config_id", "=", target_config.id), ("state", "!=", "closed")], limit=1
    )
    if open_session:
        raise SystemExit(
            "Hay una sesion POS abierta en la configuracion %s. "
            "Cierrala en el POS antes de ejecutar este script." % target_config.name
        )

company.write({"name": COMPANY_NAME})
company.partner_id.write({"name": COMPANY_NAME})
mx = env["res.country"].search([("code", "=", "MX")], limit=1)
if mx:
    company.partner_id.write({"country_id": mx.id})

# ------------------------------------------- idioma español de México (es_MX)
es_mx = env["res.lang"].with_context(active_test=False).search(
    [("code", "=", "es_MX")], limit=1
)
if es_mx:
    if not es_mx.active:
        es_mx.write({"active": True})
    company.partner_id.write({"lang": "es_MX"})
    for user in env["res.users"].search([("company_ids", "in", company.id)]):
        user.write({"lang": "es_MX"})
else:
    print("AVISO: no se encontró el idioma es_MX; se omite el cambio de idioma")

# ------------------------------------------------- moneda peso mexicano (MXN)
mxn = env["res.currency"].with_context(active_test=False).search(
    [("name", "=", "MXN")], limit=1
)
if mxn:
    if not mxn.active:
        mxn.write({"active": True})
    company.write({"currency_id": mxn.id})
else:
    print("AVISO: no se encontró la moneda MXN; se omite el cambio de moneda")

logo_b64 = False
logo_name = None
for path, name in ((LOGO_PATH, "la-recaida-logo.jpg"), (LOGO_PATH_MODULE, "logo.png")):
    try:
        with open(path, "rb") as fh:
            # Odoo 20 espera el contenido binario como cadena base64.
            logo_b64 = base64.b64encode(fh.read()).decode("ascii")
            logo_name = name
            break
    except OSError:
        continue
if not logo_b64:
    print("AVISO: no se encontro logo ni en", LOGO_PATH, "ni en", LOGO_PATH_MODULE)

if logo_b64:
    company.write({"logo": logo_b64})
    company.partner_id.write({"image_1920": logo_b64})

# ------------------------------------------ cerrar sesiones demo abiertas
for session in env["pos.session"].search(
    [
        ("state", "!=", "closed"),
        ("config_id.company_id", "=", company.id),
        ("config_id.name", "!=", COMPANY_NAME),
    ]
):
    for order in session.order_ids.filtered(lambda o: o.state == "draft"):
        order.write({"state": "cancel"})
    try:
        session.close_session_from_ui({})
    except Exception as exc:
        # No forzar state='closed': dejaría la sesión sin asiento de cierre
        # ni facturación. Abortar deja la sesión como está.
        raise SystemExit(
            f"No se pudo cerrar la sesion POS {session.id} "
            f"({session.name}): {exc}\n"
            "Cierrala manualmente desde el POS y vuelve a ejecutar el script."
        )

# ------------------------------------------------- configuraciones POS demo
for cfg in env["pos.config"].search([("company_id", "=", company.id)]):
    if cfg.name != COMPANY_NAME:
        cfg.write({"active": False})

# ------------------------------------------------------ categorías del POS
pos_cats = {}
for name, sequence in POS_CATEGORIES:
    cat = env["pos.category"].search([("name", "=", name)], limit=1)
    if cat:
        cat.write({"sequence": sequence, "active": True})
    else:
        cat = env["pos.category"].create({"name": name, "sequence": sequence})
    pos_cats[name] = cat

for cat in env["pos.category"].search([]):
    if cat.name not in pos_cats:
        cat.write({"active": False})

# ----------------------------------------------------- categoría de producto
goods = env["product.category"].search([("name", "=", "Goods")], limit=1)
if not goods:
    goods = env["product.category"].search([], limit=1)
bebidas = env["product.category"].search([("name", "=", "Bebidas")], limit=1)
if not bebidas:
    bebidas = env["product.category"].create(
        {"name": "Bebidas", "parent_id": goods.id if goods else False}
    )

# ------------------------------------------- archivar catálogo demo (muebles)
tips = env["product.template"].search(
    [("name", "=", "Tips"), ("company_id", "in", (company.id, False))], limit=1
)
if not tips:
    tips = env["product.template"].create(
        {
            "name": "Tips",
            "type": "service",
            "sale_ok": False,
            "available_in_pos": False,
            "company_id": company.id,
        }
    )
# El campo tip_product_id referencia product.product: guardar la variante,
# nunca el id de la plantilla (distinto cuando hay varias).
tips.write(
    {
        "active": True,
        "available_in_pos": False,
        "taxes_id": [(6, 0, [])],
    }
)

for product in env["product.template"].search(
    [("company_id", "in", (company.id, False))]
):
    if product.id != tips.id:
        # No se toca available_in_pos: los productos demo pueden pertenecer a
        # combos y Odoo bloquea esa combinación. Archivado es suficiente para
        # que no aparezcan en el POS.
        product.write({"active": False})

# ------------------------------------------------------------ menú de bebidas
# IVA incluido: el precio de carta es el precio final. Los productos del menú
# llevan el impuesto de venta configurado en la empresa; Tips queda sin IVA.
sale_tax = company.account_sale_tax_id
if sale_tax and sale_tax.price_include_override != "tax_included":
    sale_tax.write({"price_include_override": "tax_included"})
# El grupo fiscal del COA generico puede venir como "Tax 15%"; en Mexico la
# tasa general es 16% y el recibo POS usa nombre/etiqueta del grupo.
tax_group = sale_tax.tax_group_id if sale_tax else False
if tax_group and sale_tax.amount == 16.0:
    for lang in ("en_US", "es_MX"):
        if tax_group.with_context(lang=lang).name != "IVA 16%":
            tax_group.with_context(lang=lang).write({"name": "IVA 16%"})
    if tax_group.pos_receipt_label != "IVA 16%":
        tax_group.write({"pos_receipt_label": "IVA 16%"})

sequence = 10
created_products = []
for cat_name, items in MENU.items():
    pos_cat = pos_cats[cat_name]
    for name, price in items:
        product = env["product.template"].search(
            [("name", "=", name), ("company_id", "in", (company.id, False))],
            limit=1,
        )
        values = {
            "name": name,
            "company_id": company.id,
            "list_price": price,
            "available_in_pos": True,
            "sale_ok": True,
            "purchase_ok": False,
            "type": "consu",
            # Almacenable: el 86 automático y los ajustes de inventario del POS
            # requieren quants (stock.quant rechaza consumibles no almacenables).
            "is_storable": True,
            "categ_id": bebidas.id,
            "taxes_id": [(6, 0, sale_tax.ids)],
            "supplier_taxes_id": [(6, 0, [])],
            "pos_categ_ids": [(6, 0, [pos_cat.id])],
            "pos_sequence": sequence,
            "active": True,
        }
        if product:
            product.write(values)
        else:
            product = env["product.template"].create(values)
        created_products.append(product)
        sequence += 10

# ------------------------------------------------------------ métodos de pago
cash = env["pos.payment.method"].search(
    [
        ("name", "in", ["Cash", "Efectivo"]),
        ("company_id", "=", company.id),
    ],
    limit=1,
) or env["pos.payment.method"].search(
    [("type", "=", "cash"), ("company_id", "=", company.id)], limit=1
)
card = env["pos.payment.method"].search(
    [
        ("name", "in", ["Card", "Tarjeta"]),
        ("company_id", "=", company.id),
    ],
    limit=1,
) or env["pos.payment.method"].search(
    [("type", "=", "bank"), ("company_id", "=", company.id)], limit=1
)

if cash:
    cash.write({"name": "Efectivo", "active": True})
    if cash.journal_id:
        cash.journal_id.write({"name": "Caja La Recaída"})
if card:
    card.write({"name": "Tarjeta", "active": True})

for method in env["pos.payment.method"].search(
    [("company_id", "=", company.id)]
):
    if method not in (cash | card):
        method.write({"active": False})

# --------------------------------------------------------------- POS config
# Renombrar solo diarios identificados con seguridad: por codigo (POSS/POSC)
# o creados por este script. Nunca un diario tomado por tipo.
journal = env["account.journal"].search(
    [("code", "=", "POSS"), ("company_id", "=", company.id)], limit=1
)
closing = env["account.journal"].search(
    [("code", "=", "POSC"), ("company_id", "=", company.id)], limit=1
)

if not journal:
    journal = env["account.journal"].create(
        {
            "name": "La Recaída Bar",
            "code": "POSS",
            "type": "bank",
            "company_id": company.id,
        }
    )
if not closing:
    closing = env["account.journal"].create(
        {
            "name": "La Recaída Bar - Cierre",
            "code": "POSC",
            "type": "bank",
            "company_id": company.id,
        }
    )

# Los diarios creados arriba ya nacen con el nombre correcto; los hallados
# por codigo se dejan con el nombre que la BD les dio (no se renombran a
# ciegas por ser el unico de su tipo).

# En Odoo 20 el asiento de venta/cierre exige journal de tipo "sale":
# asegurar que journal_id y closing_journal_id de la config sean de venta.
sale_journal = env["account.journal"].search(
    [("type", "=", "sale"), ("company_id", "=", company.id)], limit=1
)

if not cash:
    cash_journal = env["account.journal"].search(
        [("type", "=", "cash"), ("company_id", "=", company.id)], limit=1
    )
    if not cash_journal:
        cash_journal = env["account.journal"].create(
            {
                "name": "Caja La Recaída",
                "code": "CSH1",
                "type": "cash",
                "company_id": company.id,
            }
        )
    cash = env["pos.payment.method"].create(
        {
            "name": "Efectivo",
            "type": "cash",
            "journal_id": cash_journal.id,
            "company_id": company.id,
        }
    )
if not card:
    card_journal = env["account.journal"].search(
        [("type", "=", "bank"), ("company_id", "=", company.id)], limit=1
    )
    card = env["pos.payment.method"].create(
        {
            "name": "Tarjeta",
            "type": "bank",
            "journal_id": card_journal.id,
            "company_id": company.id,
        }
    )

for method in env["pos.payment.method"].search(
    [("company_id", "=", company.id)]
):
    if method not in (cash | card):
        method.write({"active": False})

device_seq = env["ir.sequence"].search([("code", "=", "pos.device")], limit=1)
if not device_seq:
    device_seq = env["ir.sequence"].create(
        {"name": "POS Device", "code": "pos.device", "prefix": "POS/"}
    )

config_values = {
    "name": COMPANY_NAME,
    "company_id": company.id,
    "currency_id": company.currency_id.id,
    "journal_id": sale_journal.id if sale_journal else journal.id,
    "closing_journal_id": sale_journal.id if sale_journal else closing.id,
    "payment_method_ids": [(6, 0, [m.id for m in (cash | card)])],
    "iface_tax_included": "total",
    "device_seq_id": device_seq.id,
    "module_pos_restaurant": True,
    "limit_categories": True,
    "iface_available_categ_ids": [(6, 0, [c.id for c in pos_cats.values()])],
    "iface_group_by_categ": True,
    "iface_tipproduct": True,
    "tip_product_id": tips.product_variant_id.id,
    "show_product_images": False,
    "receipt_header": "<div>LA RECAÍDA BAR</div><div>CANTARITOS • CERVEZAS</div>",
    "receipt_footer": "<div>¡Gracias por su visita!</div>",
    "custom_receipt_address": COMPANY_NAME,
    "active": True,
}
if logo_b64:
    config_values["custom_logo"] = logo_b64
    config_values["custom_logo_name"] = logo_name

pos_config = env["pos.config"].search(
    [("name", "=", COMPANY_NAME), ("company_id", "=", company.id)], limit=1
)
if pos_config:
    pos_config.write(config_values)
else:
    pos_config = env["pos.config"].create(config_values)

# ------------------------------------------------------- salón y mesas (bar)
floor = env["restaurant.floor"].search([("name", "=", "Salón Principal")], limit=1)
if floor:
    floor.write(
        {
            "active": True,
            "sequence": 1,
            "floor_plan_layout": {"bgColor": "texture-wood-v"},
        }
    )
else:
    floor = env["restaurant.floor"].create(
        {
            "name": "Salón Principal",
            "sequence": 1,
            "floor_plan_layout": {"bgColor": "texture-wood-v"},
        }
    )

for number in range(1, 7):
    table = env["restaurant.table"].search(
        [("floor_id", "=", floor.id), ("table_number", "=", number)], limit=1
    )
    layout = dict(table.floor_plan_layout or {}) if table else {}
    layout.update(
        {
            "uuid": layout.get("uuid") or uuid.uuid4().hex[:16],
            "color": layout.get("color") or "green",
            "shape": "square",
            "width": 90,
            "height": 90,
            "left": 100 + ((number - 1) % 3) * 180,
            "top": 100 + ((number - 1) // 3) * 180,
        }
    )
    values = {
        "floor_id": floor.id,
        "table_number": number,
        "seats": 4,
        "active": True,
        "floor_plan_layout": layout,
    }
    if table:
        table.write(values)
    else:
        env["restaurant.table"].create(values)

# Los pisos se administran en scripts/la_recaida_setup_floors.py (Barra + Salon).
# Aqui solo se asegura el Salon: archivar otros pisos dejaba el servicio de
# barra sin mesas (bug detectado en produccion).
active_floors = env["restaurant.floor"].search([("active", "=", True)])
pos_config.write({"floor_ids": [(6, 0, (active_floors | floor).ids)]})

env.cr.commit()

print("RESUMEN")
print("  Empresa:", company.name)
print("  POS config id:", pos_config.id, "-", pos_config.name)
print("  Categorías POS activas:", env["pos.category"].search_count([]))
print("  Productos POS activos:", env["product.template"].search_count([("available_in_pos", "=", True)]))
print("  Salón:", floor.name, "- mesas:", env["restaurant.table"].search_count([("floor_id", "=", floor.id)]))
print("  Logo cargado:", bool(logo_b64))
print("  Idioma empresa:", company.partner_id.lang)
print("  Moneda empresa:", company.currency_id.name, "-", company.currency_id.symbol)
