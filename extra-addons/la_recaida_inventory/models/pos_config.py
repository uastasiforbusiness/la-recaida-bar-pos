import logging

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

_logger = logging.getLogger(__name__)


class LrPosOperation(models.Model):
    _inherit = "lr.pos.operation"

    operation_type = fields.Selection(
        selection_add=[
            ("inventory_split_rebalance", "Rebalanceo de consumo por split"),
            ("inventory_reversal", "Reversión de consumo"),
            ("inventory_count", "Conteo de inventario"),
        ],
        ondelete={
            "inventory_split_rebalance": "cascade",
            "inventory_reversal": "cascade",
            "inventory_count": "cascade",
        },
    )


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

    # ------------------------------------------------------------------
    # Lectura para la pantalla de inventario
    # ------------------------------------------------------------------
    @api.model
    def lr_inventory_data(self, config_id):
        data = super().lr_inventory_data(config_id)
        config = self._lr_admin_config(config_id)
        ingredients = self._lr_inventory_ingredients(config)
        if not ingredients:
            return data
        product_ids = ingredients.ids
        templates = ingredients.product_tmpl_id
        existing = {row["id"] for row in data["products"]}
        quantities = self._lr_quantities_by_product(product_ids)
        rows = list(data["products"])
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
                },
            }
        )
        return data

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
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
        if not isinstance(vals, dict):
            raise UserError(self.env._("Los datos de la merma no son válidos."))
        try:
            product_id = int(vals.get("product_id") or 0)
            location_id = int(vals.get("location_id") or 0)
            qty = float(vals.get("qty") or 0.0)
        except (TypeError, ValueError):
            raise UserError(self.env._("El producto, la ubicación o la cantidad no son válidos."))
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
                    "employee_id": int(vals["employee_id"]) if vals.get("employee_id") else False,
                    "source": "manual",
                    "user_id": self.env.user.id,
                    "company_id": config.company_id.id,
                }
            )
        )
        return {"id": waste.id, "name": waste.name}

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
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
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
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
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
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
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

    # ------------------------------------------------------------------
    # Reintento de eventos
    # ------------------------------------------------------------------
    @api.model
    def lr_event_retry(self, config_id, event_id):
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
        try:
            event_id = int(event_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("El evento no es válido."))
        event = self.env["lr.consume.event"].sudo().browse(event_id).exists()
        if not event:
            raise UserError(self.env._("El evento no existe."))
        if event.company_id != config.company_id:
            raise AccessError(self.env._("El evento no pertenece a la compañía."))
        if event.state not in ("pending", "error"):
            raise UserError(self.env._("Solo se reintentan eventos pendientes o en error."))
        event._lr_apply()
        return event.state

    # ------------------------------------------------------------------
    # División de cuenta
    # ------------------------------------------------------------------
    def lr_split_apply(self, config_id, source_order_id, label, items, operation_uuid=None):
        source = self.env["pos.order"]
        try:
            source = self.env["pos.order"].browse(int(source_order_id)).exists()
        except (TypeError, ValueError):
            source = self.env["pos.order"]
        before = {
            line.id: (line.qty, line.lr_consumed_qty) for line in source.lines
        }
        context_self = self.with_context(lr_skip_inventory_consume=True)
        result = super(PosConfig, context_self).lr_split_apply(
            config_id, source_order_id, label, items, operation_uuid
        )
        if not isinstance(result, dict) or result.get("replayed"):
            return result
        child = (
            self.env["pos.order"].browse(result.get("child_id") or 0).exists()
            if result.get("child_id")
            else self.env["pos.order"]
        )
        if not child:
            return result
        self._lr_split_rebalance_consumption(before, items, child)
        return result

    def _lr_split_rebalance_consumption(self, before, items, child):
        """Reparte lo consumido entre la línea original y la copia hija.

        El split parcial reduce `qty` de la original y copia la línea con un
        uuid nuevo. Sin este rebalanceo, la reducción se leería como un delta
        negativo y generaría una merma falsa (T10).
        """
        if not isinstance(items, (list, tuple)):
            return
        line_model = self.env["pos.order.line"]
        used = set()
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                line_id = int(item.get("line_id") or 0)
                moved_qty = float(item.get("qty") or 0.0)
            except (TypeError, ValueError):
                continue
            source_line = line_model.browse(line_id).exists()
            if not source_line:
                continue
            if source_line.order_id == child:
                # Split total: la línea se movió con su consumo intacto.
                continue
            qty_before, consumed_before = before.get(line_id, (0.0, 0.0))
            moved_qty = min(moved_qty, qty_before)
            if moved_qty <= 0 or consumed_before <= 0:
                continue
            target = child.lines.filtered(
                lambda line, source_line=source_line, moved_qty=moved_qty: line.id
                not in used
                and line.product_id == source_line.product_id
                and line.lr_consumed_qty == 0
                and abs(line.qty - moved_qty) < 1e-6
            )[:1]
            if not target:
                _logger.warning(
                    "Inventario: no se encontró la copia del split para la línea %s",
                    line_id,
                )
                continue
            moved_consumed = min(moved_qty, consumed_before)
            target.lr_consumed_qty = moved_consumed
            source_line.lr_consumed_qty = max(consumed_before - moved_consumed, 0.0)
            used.add(target.id)
            self.env["lr.pos.operation"].log(
                "inventory_split_rebalance",
                source_order_id=child.lr_split_parent_id.id or child.id,
                target_order_id=child.id,
                qty=moved_consumed,
            )
