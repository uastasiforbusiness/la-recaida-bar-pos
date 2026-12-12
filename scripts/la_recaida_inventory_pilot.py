"""Carga el piloto de inventario del POS en una base existente.

Se ejecuta dentro de `odoo shell`:

    CONFIRM_DESTRUCTIVE=1 odoo shell -d odoo_pos < scripts/la_recaida_inventory_pilot.py

Crea ubicaciones de barra/cocina e ingredientes, convierte los productos
vendidos del piloto a no almacenables (D1), publica sus recetas y activa el
inventario en el POS. Es idempotente: no reescribe recetas ya publicadas.
"""

import os
from typing import Any, cast

# `env` lo inyecta `odoo shell` antes de ejecutar el archivo.
env = cast(Any, globals().get("env"))

if os.environ.get("CONFIRM_DESTRUCTIVE") != "1":
    raise SystemExit(
        "Define CONFIRM_DESTRUCTIVE=1 para cargar el piloto de inventario."
    )

company = env.company
config = env["pos.config"].browse(2)
if not config.exists() or config.company_id != company:
    config = env["pos.config"].search([("company_id", "=", company.id)], limit=1)
if not config:
    raise SystemExit("No hay un POS configurado para la compañía.")

warehouse = config.warehouse_id or env["stock.warehouse"].search(
    [("company_id", "=", company.id)], limit=1
)
stock_location = warehouse.lot_stock_id
if not stock_location:
    raise SystemExit("El almacén no tiene ubicación de existencias.")

uom_ml = env.ref("uom.product_uom_milliliter")
uom_g = env.ref("uom.product_uom_gram")
uom_unit = env.ref("uom.product_uom_unit")


def ensure_location(name):
    location = env["stock.location"].search(
        [("name", "=", name), ("location_id", "=", stock_location.id)], limit=1
    )
    if location:
        return location
    return env["stock.location"].create(
        {
            "name": name,
            "usage": "internal",
            "location_id": stock_location.id,
            "company_id": company.id,
        }
    )


def ensure_ingredient(name, code, uom, cost):
    product = env["product.product"].search([("default_code", "=", code)], limit=1)
    if product:
        return product
    template = env["product.template"].create(
        {
            "name": name,
            "default_code": code,
            "type": "consu",
            "is_storable": True,
            "uom_id": uom.id,
            "standard_price": cost,
            "purchase_ok": True,
            "sale_ok": False,
            "available_in_pos": False,
            "company_id": company.id,
        }
    )
    return template.product_variant_id


def pilot_sale_product(name):
    product = env["product.product"].search(
        [("name", "=", name), ("available_in_pos", "=", True)], limit=1
    )
    if not product:
        raise SystemExit(f"No existe el producto vendible «{name}».")
    if product.is_storable:
        # D1: el producto vendido no se rastrea; se descuentan los ingredientes.
        product.product_tmpl_id.write({"is_storable": False})
    return product


def ensure_recipe(product, lines):
    recipe = env["lr.recipe"].search(
        [("product_id", "=", product.id), ("company_id", "=", company.id)], limit=1
    )
    if not recipe:
        recipe = env["lr.recipe"].create(
            {
                "name": f"Receta piloto {product.display_name}",
                "product_id": product.id,
                "company_id": company.id,
            }
        )
    published = recipe.version_ids.filtered(
        lambda version: version.state == "published"
    )
    if published:
        print(f"= {product.display_name}: publicada ({published.name})")
        return recipe
    version = recipe.version_ids.filtered(lambda version: version.state == "draft")[:1]
    if version:
        version.line_ids.unlink()
    else:
        version = env["lr.recipe.version"].create({"recipe_id": recipe.id})
    for ingredient, qty, uom, waste in lines:
        env["lr.recipe.line"].create(
            {
                "version_id": version.id,
                "ingredient_id": ingredient.id,
                "qty": qty,
                "uom_id": uom.id,
                "waste_pc": waste,
            }
        )
    version.action_publish()
    print(f"+ {product.display_name}: versión {version.name} publicada")
    return recipe


bar_location = ensure_location("Barra")
kitchen_location = ensure_location("Cocina")

ingredients = {
    "beer": ensure_ingredient("Cerveza de barril", "LR-PILOT-BEER", uom_ml, 0.04),
    "lime": ensure_ingredient("Limón", "LR-PILOT-LIME", uom_g, 0.03),
    "salt": ensure_ingredient("Sal", "LR-PILOT-SALT", uom_g, 0.005),
    "beef": ensure_ingredient("Carne molida", "LR-PILOT-BEEF", uom_g, 0.18),
    "bun": ensure_ingredient("Pan de hamburguesa", "LR-PILOT-BUN", uom_unit, 6.0),
    "cheese": ensure_ingredient("Queso", "LR-PILOT-CHEESE", uom_g, 0.25),
    "lettuce": ensure_ingredient("Lechuga", "LR-PILOT-LETTUCE", uom_g, 0.02),
    "tortilla": ensure_ingredient("Tortilla", "LR-PILOT-TORTILLA", uom_unit, 3.0),
    "salmon": ensure_ingredient("Salmón", "LR-PILOT-SALMON", uom_g, 0.45),
    "butter": ensure_ingredient("Mantequilla", "LR-PILOT-BUTTER", uom_g, 0.2),
}

pilot = [
    (
        "Chelada Litro",
        [
            (ingredients["beer"], 900.0, uom_ml, 0.0),
            (ingredients["lime"], 25.0, uom_g, 0.0),
            (ingredients["salt"], 2.0, uom_g, 0.0),
        ],
    ),
    (
        "Chelada Medio",
        [
            (ingredients["beer"], 450.0, uom_ml, 0.0),
            (ingredients["lime"], 15.0, uom_g, 0.0),
            (ingredients["salt"], 1.0, uom_g, 0.0),
        ],
    ),
    (
        "Hamburguesa",
        [
            (ingredients["beef"], 150.0, uom_g, 5.0),
            (ingredients["bun"], 1.0, uom_unit, 0.0),
            (ingredients["cheese"], 30.0, uom_g, 0.0),
            (ingredients["lettuce"], 15.0, uom_g, 0.0),
        ],
    ),
    (
        "Quesadilla",
        [
            (ingredients["tortilla"], 1.0, uom_unit, 0.0),
            (ingredients["cheese"], 50.0, uom_g, 0.0),
        ],
    ),
    (
        "Salmón",
        [
            (ingredients["salmon"], 180.0, uom_g, 0.0),
            (ingredients["lime"], 15.0, uom_g, 0.0),
            (ingredients["butter"], 15.0, uom_g, 0.0),
        ],
    ),
]

for product_name, lines in pilot:
    ensure_recipe(pilot_sale_product(product_name), lines)

config.write(
    {
        "lr_inventory_enabled": True,
        "lr_bar_location_id": bar_location.id,
        "lr_kitchen_location_id": kitchen_location.id,
        "lr_shortage_policy": "allow_warn",
    }
)
print(f"POS {config.name}: inventario activo (barra={bar_location.name}, cocina={kitchen_location.name})")

env.cr.commit()
print("Piloto de inventario cargado.")
