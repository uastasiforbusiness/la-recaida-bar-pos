from odoo.addons.point_of_sale.tests.common import CommonPosTest


class LrInventoryCommon(CommonPosTest):
    """Datos base del piloto: recetas, ingredientes y ubicaciones por estación."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.pos_config_usd.company_id
        cls.env.user.group_ids |= cls.env.ref(
            "la_recaida_inventory.group_lr_recipe_manager"
        )
        cls.warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.company.id)], limit=1
        )
        cls.stock_location = cls.warehouse.lot_stock_id
        cls.bar_location = cls.env["stock.location"].create(
            {
                "name": "QA Barra",
                "usage": "internal",
                "location_id": cls.stock_location.id,
                "company_id": cls.company.id,
            }
        )
        cls.kitchen_location = cls.env["stock.location"].create(
            {
                "name": "QA Cocina",
                "usage": "internal",
                "location_id": cls.stock_location.id,
                "company_id": cls.company.id,
            }
        )
        cls.consumption_location = cls.env.ref(
            "la_recaida_inventory.stock_location_consumption"
        )
        cls.pos_config_usd.write(
            {
                "lr_inventory_enabled": True,
                "lr_bar_location_id": cls.bar_location.id,
                "lr_kitchen_location_id": cls.kitchen_location.id,
                "lr_shortage_policy": "allow_warn",
                "lr_split_enabled": True,
            }
        )
        cls.bar_category = cls.env["pos.category"].create(
            {"name": "QA Barra", "kds_station": "bar"}
        )
        cls.kitchen_category = cls.env["pos.category"].create(
            {"name": "QA Cocina", "kds_station": "kitchen"}
        )
        cls.litre_uom = cls.env.ref("uom.product_uom_litre")
        cls.ml_uom = cls.env.ref("uom.product_uom_milliliter")
        cls.kg_uom = cls.env.ref("uom.product_uom_kgm")
        cls.g_uom = cls.env.ref("uom.product_uom_gram")
        cls.unit_uom = cls.env.ref("uom.product_uom_unit")
        cls.beer = cls._create_sale_product("QA Cerveza litro", cls.bar_category)
        cls.food = cls._create_sale_product("QA Hamburguesa", cls.kitchen_category)
        cls.beer_keg = cls._create_ingredient("QA Barril cerveza", cls.ml_uom)
        cls.beef = cls._create_ingredient("QA Carne molida", cls.g_uom)

    # ------------------------------------------------------------------
    # Constructores
    # ------------------------------------------------------------------
    @classmethod
    def _create_sale_product(cls, name, category, storable=False, list_price=100.0):
        template = cls.env["product.template"].create(
            {
                "name": name,
                "available_in_pos": True,
                "sale_ok": True,
                "type": "consu",
                "is_storable": storable,
                "list_price": list_price,
                "taxes_id": [(6, 0, [])],
                "pos_categ_ids": [(6, 0, [category.id])],
                "company_id": cls.company.id,
            }
        )
        return template.product_variant_id

    @classmethod
    def _create_ingredient(cls, name, uom):
        template = cls.env["product.template"].create(
            {
                "name": name,
                "type": "consu",
                "is_storable": True,
                "uom_id": uom.id,
                "company_id": cls.company.id,
                "purchase_ok": True,
                "sale_ok": False,
            }
        )
        return template.product_variant_id

    @classmethod
    def _set_on_hand(cls, product, qty, location=None):
        quant = (
            cls.env["stock.quant"]
            .with_context(inventory_mode=True)
            .create(
                {
                    "product_id": product.id,
                    "location_id": (location or cls.bar_location).id,
                    "inventory_quantity": qty,
                }
            )
        )
        quant.action_apply_inventory()
        return quant

    @classmethod
    def _quant(cls, product, location=None):
        return cls.env["stock.quant"].search(
            [
                ("product_id", "=", product.id),
                ("location_id", "=", (location or cls.bar_location).id),
            ],
            limit=1,
        )

    @classmethod
    def _create_recipe(cls, product, lines, name=None):
        recipe = cls.env["lr.recipe"].create(
            {
                "name": name or f"QA receta {product.display_name}",
                "product_id": product.id,
                "company_id": cls.company.id,
            }
        )
        version = cls.env["lr.recipe.version"].create({"recipe_id": recipe.id})
        for ingredient, qty, uom, waste in lines:
            cls.env["lr.recipe.line"].create(
                {
                    "version_id": version.id,
                    "ingredient_id": ingredient.id,
                    "qty": qty,
                    "uom_id": uom.id,
                    "waste_pc": waste,
                }
            )
        version.action_publish()
        return recipe, version

    def _create_order(self, product, qty=1):
        order, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.pos_config_usd,
                "line_data": [{"product_id": product.id, "qty": qty}],
            }
        )
        return order

    def _prepare(self, product, qty=1):
        order = self._create_order(product, qty)
        order.lines.kds_set_state("preparing")
        return order, order.lines

    def _events(self, line, kind=None):
        events = line.lr_consume_event_ids
        return events.filtered(lambda event: event.kind == kind) if kind else events

    def _wastes(self, line):
        return self.env["lr.waste"].search([("line_uuid", "=", line.uuid)])
