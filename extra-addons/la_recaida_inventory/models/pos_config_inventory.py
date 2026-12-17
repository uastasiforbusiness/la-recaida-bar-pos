from typing import Any

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError


class PosConfig(models.Model):
    _inherit = "pos.config"

    lr_inventory_enabled = fields.Boolean(
        string="Inventario por receta",
        default=False,
        help="Descuenta ingredientes de las recetas al pasar una línea a preparación.",
    )
    lr_bar_location_id = fields.Many2one(
        "stock.location",
        string="Ubicación de barra",
        ondelete="restrict",
        domain=[("usage", "=", "internal")],
    )
    lr_kitchen_location_id = fields.Many2one(
        "stock.location",
        string="Ubicación de cocina",
        ondelete="restrict",
        domain=[("usage", "=", "internal")],
    )
    lr_shortage_policy = fields.Selection(
        [
            ("allow_warn", "Permitir negativo con aviso"),
            ("block_prep", "Bloquear preparación sin stock"),
        ],
        string="Stock insuficiente",
        default="allow_warn",
        required=True,
    )

    # ------------------------------------------------------------------
    # Guardas de la consola
    # ------------------------------------------------------------------
    def _lr_inventory_require_recipe_manager(self):
        if not (
            self.env.user.has_group("la_recaida_inventory.group_lr_recipe_manager")
            or self.env.user.has_group("base.group_system")
        ):
            raise AccessError(
                self.env._("Necesitas permisos de recetas para esta acción.")
            )

    def _lr_inventory_location(self, config, location_id):
        try:
            location_id = int(location_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("La ubicación no es válida."))
        location = self.env["stock.location"].sudo().browse(location_id).exists()
        if not location or location.usage != "internal":
            raise UserError(self.env._("La ubicación debe ser interna."))
        if location.company_id and location.company_id != config.company_id:
            raise AccessError(
                self.env._("La ubicación no pertenece a la compañía del POS.")
            )
        return location

    def _lr_inventory_require_user(self):
        if not self.env.user.has_group("point_of_sale.group_pos_user"):
            raise AccessError(self.env._("No tienes acceso al inventario del POS."))

    # ------------------------------------------------------------------
    # Lectura para la pantalla de inventario
    # ------------------------------------------------------------------
    @api.model
    def lr_inventory_data(self, config_id):
        self._lr_inventory_require_user()
        config = self._lr_pos_config(config_id)
        templates = (
            self.env["product.template"]
            .with_context(active_test=False)
            .search(
                [
                    ("active", "=", True),
                    ("sale_ok", "=", True),
                    ("type", "!=", "service"),
                    ("is_storable", "=", True),
                    "|",
                    ("available_in_pos", "=", True),
                    ("pos_categ_ids", "!=", False),
                ],
                order="name, id",
                limit=500,
            )
        )
        product_ids = templates.product_variant_ids.ids
        quants = (
            self.env["stock.quant"]
            .sudo()
            .search_read(
                [
                    ("product_id", "in", product_ids),
                    ("location_id.usage", "=", "internal"),
                    ("location_id.company_id", "in", (config.company_id.id, False)),
                ],
                ["product_id", "location_id", "quantity", "reserved_quantity"],
                order="product_id, location_id",
                limit=2000,
            )
            if product_ids
            else []
        )
        locations = self.env["stock.location"].sudo().search_read(
            [
                ("usage", "=", "internal"),
                ("company_id", "in", (config.company_id.id, False)),
            ],
            ["name", "complete_name"],
            order="complete_name, id",
        )
        rows = []
        low_stock = 0
        qty_by_product = self._lr_quantities_by_product(product_ids)
        for template in templates:
            quantity = sum(
                qty_by_product.get(variant.id, 0.0)
                for variant in template.product_variant_ids
            )
            if template.lr_min_stock > 0 and quantity <= template.lr_min_stock:
                low_stock += 1
            rows.append(
                {
                    "id": template.id,
                    "product_id": template.product_variant_ids[:1].id or False,
                    "name": template.name,
                    "quantity": quantity,
                    "min_stock": template.lr_min_stock,
                    "available_in_pos": template.available_in_pos,
                    "manual_86": template.lr_86_manual,
                    "reason": template.lr_86_reason or "",
                    "uom": template.uom_id.name or "",
                    "tracking": template.tracking,
                }
            )
        data = {
            "products": rows,
            "quants": quants,
            "locations": locations,
            "auto_86": config.lr_auto_86,
            "can_edit": self.env.user.lr_is_pos_manager(),
            "counts": {
                "products": len(rows),
                "low_stock": low_stock,
                "out_of_stock": len([row for row in rows if not row["available_in_pos"]]),
                "locations": len(locations),
            },
        }
        data.update(
            {
                "events": self._lr_pending_events_data(config),
                "waste_reasons": [
                    {"value": value, "label": label}
                    for value, label in self.env["lr.waste"]._fields["reason"].selection
                ],
            }
        )
        ingredients = self._lr_inventory_ingredients(config)
        if not ingredients:
            return data
        product_ids = ingredients.ids
        templates = ingredients.product_tmpl_id
        existing = {row["id"] for row in data["products"]}
        quantities = self._lr_quantities_by_product(product_ids)
        rows: list[dict[str, Any]] = list(data["products"])
        for template in templates:
            quantity = sum(
                quantities.get(variant.id, 0.0)
                for variant in template.product_variant_ids
            )
            if template.id in existing:
                for row in rows:
                    if row["id"] == template.id:
                        row["is_ingredient"] = True
                continue
            rows.append(
                {
                    "id": template.id,
                    "product_id": template.product_variant_ids[:1].id or False,
                    "name": template.name,
                    "quantity": quantity,
                    "min_stock": template.lr_min_stock,
                    "available_in_pos": template.available_in_pos,
                    "manual_86": template.lr_86_manual,
                    "reason": template.lr_86_reason or "",
                    "uom": template.uom_id.name or "",
                    "tracking": template.tracking,
                    "is_ingredient": True,
                }
            )
        quants = list(data.get("quants") or [])
        known = {(quant["product_id"][0], quant["location_id"][0]) for quant in quants}
        extra_quants = (
            self.env["stock.quant"]
            .sudo()
            .search_read(
                [
                    ("product_id", "in", product_ids),
                    ("location_id.usage", "=", "internal"),
                    ("location_id.company_id", "in", (config.company_id.id, False)),
                ],
                ["product_id", "location_id", "quantity", "reserved_quantity"],
                order="product_id, location_id",
                limit=2000,
            )
        )
        for quant in extra_quants:
            key = (quant["product_id"][0], quant["location_id"][0])
            if key not in known:
                quants.append(quant)
                known.add(key)
        low_stock = sum(
            1
            for row in rows
            if row["min_stock"] > 0 and row["quantity"] <= row["min_stock"]
        )
        data.update(
            {
                "products": rows,
                "quants": quants,
                "counts": {
                    **(data.get("counts") or {}),
                    "products": len(rows),
                    "low_stock": low_stock,
                    "ingredients": len(templates),
                    "events": len(data.get("events") or []),
                },
            }
        )
        return data

    def _lr_pending_events_data(self, config):
        """Eventos de consumo que no se aplicaron; la consola los reintenta."""
        events = (
            self.env["lr.consume.event"]
            .sudo()
            .search(
                [
                    ("state", "in", ("pending", "error")),
                    ("company_id", "=", config.company_id.id),
                ],
                order="id asc",
                limit=50,
            )
        )
        kind_labels = dict(events._fields["kind"].selection)
        station_labels = dict(events._fields["station"].selection)
        return [
            {
                "id": event.id,
                "name": event.name,
                "kind": event.kind,
                "kind_label": kind_labels.get(event.kind, event.kind),
                "state": event.state,
                "station": station_labels.get(event.station, ""),
                "attempts": event.attempts,
                "last_error": (event.last_error or "")[:300],
                "order": event.order_id.name or "",
            }
            for event in events
        ]

    def _lr_inventory_ingredients(self, config):
        """Ingredientes con receta publicada de la compañía."""
        versions = self.env["lr.recipe.version"].search(
            [
                ("state", "=", "published"),
                ("recipe_id.company_id", "=", config.company_id.id),
            ]
        )
        return versions.line_ids.ingredient_id

    # ------------------------------------------------------------------
    # Mermas
    # ------------------------------------------------------------------
    @api.model
    def lr_waste_log(self, config_id, vals):
        self._lr_pos_require_manager()
        config = self._lr_pos_config(config_id)
        if not isinstance(vals, dict):
            raise UserError(self.env._("Los datos de la merma no son válidos."))
        try:
            product_id = int(vals.get("product_id") or 0)
            location_id = int(vals.get("location_id") or 0)
            qty = float(vals.get("qty") or 0.0)
            employee_id = int(vals.get("employee_id") or 0)
        except (TypeError, ValueError):
            raise UserError(self.env._("El producto, la ubicación o la cantidad no son válidos."))
        if employee_id:
            employee = self.env["hr.employee"].sudo().browse(employee_id).exists()
            if not employee:
                raise UserError(self.env._("El empleado no existe."))
            if employee.company_id and employee.company_id != config.company_id:
                raise AccessError(self.env._("El empleado pertenece a otra compañía."))
        if qty <= 0:
            raise UserError(self.env._("La cantidad de la merma debe ser mayor que cero."))
        product = self.env["product.product"].sudo().browse(product_id).exists()
        if not product:
            raise UserError(self.env._("El producto no existe."))
        if not product.is_storable:
            raise UserError(
                self.env._("El producto no tiene seguimiento de inventario.")
            )
        if product.company_id and product.company_id != config.company_id:
            raise AccessError(self.env._("El producto no pertenece a la compañía."))
        location = self._lr_inventory_location(config, location_id)
        reason = vals.get("reason")
        allowed = dict(
            self.env["lr.waste"]._fields["reason"].selection
        )
        if reason not in allowed:
            raise UserError(self.env._("El motivo de la merma no es válido."))
        if reason == "other" and not (vals.get("reason_text") or "").strip():
            raise UserError(self.env._("Describe el motivo de la merma."))
        waste = (
            self.env["lr.waste"]
            .sudo()
            .create(
                {
                    "product_id": product.id,
                    "qty": qty,
                    "location_id": location.id,
                    "reason": reason,
                    "reason_text": (vals.get("reason_text") or "").strip() or False,
                    "note": vals.get("note") or False,
                    "employee_id": employee_id or False,
                    "source": "manual",
                    "user_id": self.env.user.id,
                    "company_id": config.company_id.id,
                }
            )
        )
        return {"id": waste.id, "name": waste.name}

    @api.model
    def lr_tools_stock(self):
        """Lectura para la pantalla de herramientas del POS (solo su compañía)."""
        if not (
            self.env.user.has_group("point_of_sale.group_pos_user")
            or self.env.user.has_group("point_of_sale.group_pos_manager")
            or self.env.user.has_group("base.group_system")
        ):
            raise AccessError(self.env._("No tienes permisos para ver el inventario."))
        return self.env["stock.quant"].search_read(
            [
                ("product_id", "!=", False),
                ("location_id.usage", "=", "internal"),
                ("company_id", "in", self.env.companies.ids),
            ],
            ["product_id", "location_id", "quantity", "reserved_quantity"],
            order="id desc",
            limit=300,
        )

    # ------------------------------------------------------------------
    # Conteos
    # ------------------------------------------------------------------
    @api.model
    def _lr_count_data(self, count):
        return {
            "id": count.id,
            "name": count.name,
            "location_id": count.location_id.id,
            "state": count.state,
            "lines": [
                {
                    "id": line.id,
                    "product_id": line.product_id.id,
                    "name": line.product_id.display_name,
                    "uom": line.uom_id.name or "",
                    "expected_qty": line.expected_qty,
                    "counted_qty": line.counted_qty,
                    "difference": line.difference,
                    "reason": line.reason or "",
                    "is_counted": line.is_counted,
                }
                for line in count.line_ids
            ],
        }

    @api.model
    def lr_count_open(self, config_id, location_id):
        self._lr_pos_require_manager()
        config = self._lr_pos_config(config_id)
        location = self._lr_inventory_location(config, location_id)
        quant_model = self.env["stock.quant"].sudo()
        quants = quant_model.search(
            [("location_id", "=", location.id), ("product_id.is_storable", "=", True)]
        )
        products = quants.product_id
        ingredients = self._lr_inventory_ingredients(config)
        products |= ingredients
        products = products.filtered(lambda product: product.is_storable)
        counts = {}
        for quant in quants:
            counts[quant.product_id.id] = (
                counts.get(quant.product_id.id, 0.0) + quant.quantity
            )
        lines = [
            {
                "product_id": product.id,
                "expected_qty": product.uom_id.round(counts.get(product.id, 0.0)),
            }
            for product in products.sorted(lambda product: product.display_name)
        ]
        count = (
            self.env["lr.inventory.count"]
            .sudo()
            .create(
                {
                    "location_id": location.id,
                    "company_id": config.company_id.id,
                    "line_ids": [(0, 0, line) for line in lines],
                }
            )
        )
        return self._lr_count_data(count)

    @api.model
    def lr_count_save(self, config_id, count_id, lines):
        self._lr_pos_require_manager()
        config = self._lr_pos_config(config_id)
        count = self._lr_inventory_count(config, count_id)
        if not isinstance(lines, (list, tuple)):
            raise UserError(self.env._("Las líneas del conteo no son válidas."))
        by_id = {line.id: line for line in count.line_ids}
        for raw in lines:
            if not isinstance(raw, dict):
                raise UserError(self.env._("Las líneas del conteo no son válidas."))
            try:
                line_id = int(raw.get("line_id") or 0)
                counted = float(raw.get("counted_qty") or 0.0)
            except (TypeError, ValueError):
                raise UserError(self.env._("La cantidad contada no es válida."))
            line = by_id.get(line_id)
            if not line:
                raise UserError(self.env._("La línea no pertenece a este conteo."))
            if counted < 0:
                raise UserError(self.env._("La cantidad contada no puede ser negativa."))
            line.write(
                {
                    "counted_qty": counted,
                    "reason": (raw.get("reason") or "").strip() or False,
                }
            )
        return self._lr_count_data(count)

    @api.model
    def lr_count_apply(self, config_id, count_id):
        self._lr_pos_require_manager()
        config = self._lr_pos_config(config_id)
        count = self._lr_inventory_count(config, count_id)
        if count.state == "applied":
            return True
        count.action_apply()
        if config.lr_auto_86:
            config._lr_recompute_86(count.line_ids.product_id.product_tmpl_id)
        self.env["lr.pos.operation"].log(
            "inventory_count",
            reason=count.name,
        )
        return True

    def _lr_inventory_count(self, config, count_id):
        try:
            count_id = int(count_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("El conteo no es válido."))
        count = self.env["lr.inventory.count"].sudo().browse(count_id).exists()
        if not count:
            raise UserError(self.env._("El conteo no existe."))
        if count.company_id != config.company_id:
            raise AccessError(self.env._("El conteo no pertenece a la compañía."))
        return count
