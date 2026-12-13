import logging

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from .pos_order_line import _LR_SKIP_CONSUME  # noqa: F401  (sentinel de servidor)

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

    # ------------------------------------------------------------------
    # 86 por ingrediente (cascada por recetas publicadas)
    # ------------------------------------------------------------------
    def _lr_86_dependents(self, template, config):
        """Productos vendidos cuya receta publicada usa `template` como ingrediente.

        Solo recetas vigentes y activas de la compañía del POS. Un producto
        archivado o de otra compañía no está en la carta y no se toca.
        """
        variants = template.product_variant_ids
        if not variants:
            return self.env["product.template"]
        lines = (
            self.env["lr.recipe.line"]
            .sudo()
            .search(
                [
                    ("version_id.state", "=", "published"),
                    ("version_id.company_id", "=", config.company_id.id),
                    ("ingredient_id", "in", variants.ids),
                ]
            )
        )
        recipes = lines.version_id.recipe_id.filtered("active")
        return recipes.product_id.product_tmpl_id.filtered(
            lambda product: product.id != template.id
            and product.active
            and (not product.company_id or product.company_id == config.company_id)
        )

    def _lr_inventory_template(self, config, template_id):
        try:
            template_id = int(template_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("El producto no es válido."))
        template = self.env["product.template"].sudo().browse(template_id).exists()
        if not template:
            raise UserError(self.env._("El producto no existe."))
        if template.company_id and template.company_id != config.company_id:
            raise AccessError(
                self.env._("El producto no pertenece a esta compañía.")
            )
        return template

    @api.model
    def lr_inventory_86_impact(self, config_id, template_id):
        """Qué platillos se caen si se agota este producto. Solo lectura."""
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
        template = self._lr_inventory_template(config, template_id)
        rows = [
            {
                "id": product.id,
                "name": product.name,
                "available_in_pos": product.available_in_pos,
            }
            for product in self._lr_86_dependents(template, config)
        ]
        return {
            "products": rows,
            "count": len(rows),
            "pending": len([row for row in rows if row["available_in_pos"]]),
        }

    @api.model
    def lr_inventory_86_cascade(self, config_id, template_id, reason=None):
        """Marca 86 los platillos que usan el producto agotado como ingrediente.

        No reactiva nada: solo agrega marcas. Es idempotente porque filtra los
        que ya están fuera de la carta.
        """
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
        template = self._lr_inventory_template(config, template_id)
        dependents = self._lr_86_dependents(template, config).filtered(
            "available_in_pos"
        )
        if not dependents:
            return {"updated": 0, "names": []}
        note = str(reason or "").strip() or self.env._(
            "86 por ingrediente: %(name)s", name=template.name
        )
        # Mismo par de campos que el 86 manual: `available_in_pos` es lo que
        # filtra el POS y `lr_86_manual` impide que el automático lo revierta.
        # sudo: point_of_sale.group_pos_manager solo tiene lectura en productos.
        dependents.sudo().write(
            {
                "available_in_pos": False,
                "lr_86_manual": True,
                "lr_86_reason": note,
            }
        )
        cause_model = self.env["lr.inventory.86"]
        for dependent in dependents:
            cause_model._lr_mark(dependent, "cascade", source=template, reason=note)
        return {"updated": len(dependents), "names": dependents.mapped("name")}

    # ------------------------------------------------------------------
    # Giro inverso: reactivar el insumo
    # ------------------------------------------------------------------
    def _lr_86_ingredients_of(self, product, config):
        """Insumos de las recetas publicadas que producen `product`."""
        versions = (
            self.env["lr.recipe.version"]
            .sudo()
            .search(
                [
                    ("state", "=", "published"),
                    ("recipe_id.company_id", "=", config.company_id.id),
                    ("recipe_id.active", "=", True),
                    ("recipe_id.product_id", "in", product.product_variant_ids.ids),
                ]
            )
        )
        return versions.line_ids.ingredient_id.product_tmpl_id

    def _lr_86_is_blocked(self, template):
        """El insumo está fuera de servicio: 86 manual o bajo el mínimo.

        No alcanza con `available_in_pos`: los insumos que nunca se venden en el
        POS lo tienen en False desde que se crean, y eso no es un 86.
        """
        if template.lr_86_manual:
            return True
        return template.lr_min_stock > 0 and not template.available_in_pos

    def _lr_86_releasable(self, config, template):
        """Platillos en 86 que este insumo puede devolver a la carta.

        Con procedencia registrada se decide por causas abiertas: el platillo
        vuelve sólo si no queda ninguna causa vigente (otro insumo agotado o un
        86 manual). Las marcas anteriores al registro no tienen causas y se
        resuelven por descarte de insumos bloqueados, como antes.
        """
        cause_model = self.env["lr.inventory.86"]
        candidates = self._lr_86_dependents(template, config).filtered(
            lambda product: not product.available_in_pos
        )
        releasable = self.env["product.template"]
        for product in candidates:
            # Primero el descarte por insumos: cubre las marcas hechas fuera de
            # este flujo (backend, automatización de stock) que no dejan causa.
            others = self._lr_86_ingredients_of(product, config).filtered(
                lambda ingredient: ingredient.id != template.id
                and self._lr_86_is_blocked(ingredient)
            )
            if others:
                continue
            open_causes = cause_model._lr_open_for(product)
            if not open_causes:
                releasable |= product
                continue
            own_causes = open_causes.filtered(
                lambda cause: cause.source_tmpl_id.id == template.id
            )
            if not own_causes:
                continue
            # Una causa sin insumo es manual; una con insumo sigue vigente
            # mientras ese insumo esté bloqueado.
            blocking = (open_causes - own_causes).filtered(
                lambda cause: not cause.source_tmpl_id
                or self._lr_86_is_blocked(cause.source_tmpl_id)
            )
            if not blocking:
                releasable |= product
        return releasable

    @api.model
    def lr_inventory_86_release_impact(self, config_id, template_id):
        """Qué platillos puede reactivar este insumo. Solo lectura."""
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
        template = self._lr_inventory_template(config, template_id)
        cause_model = self.env["lr.inventory.86"]
        rows = []
        for product in self._lr_86_releasable(config, template):
            causes = cause_model._lr_open_for(product)
            rows.append(
                {
                    "id": product.id,
                    "name": product.name,
                    "sources": [
                        cause.source_tmpl_id.name
                        for cause in causes
                        if cause.source_tmpl_id
                    ],
                    "manual": any(not cause.source_tmpl_id for cause in causes),
                }
            )
        return {"products": rows, "count": len(rows)}

    @api.model
    def lr_inventory_86_release(self, config_id, template_id):
        """Reactiva los platillos cuya única causa de 86 era este insumo.

        Nunca es automático: la pantalla lo ofrece y el manager confirma.
        Idempotente, porque la segunda corrida ya no encuentra platillos en 86.
        """
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
        template = self._lr_inventory_template(config, template_id)
        releasable = self._lr_86_releasable(config, template)
        if not releasable:
            return {"updated": 0, "names": []}
        cause_model = self.env["lr.inventory.86"]
        released = self.env["product.template"]
        for product in releasable:
            causes = cause_model._lr_open_for(product)
            closable = causes.filtered(
                lambda cause: cause.source_tmpl_id.id == template.id
                or (
                    cause.kind == "cascade"
                    and cause.source_tmpl_id
                    and not self._lr_86_is_blocked(cause.source_tmpl_id)
                )
            )
            if closable:
                closable.write({"released_at": fields.Datetime.now()})
            if not cause_model._lr_open_for(product):
                released |= product
        if not released:
            return {"updated": 0, "names": []}
        # sudo: point_of_sale.group_pos_manager solo tiene lectura en productos.
        released.sudo().write(
            {
                "available_in_pos": True,
                "lr_86_manual": False,
                "lr_86_reason": False,
            }
        )
        return {"updated": len(released), "names": released.mapped("name")}

    @api.model
    def lr_inventory_save(self, config_id, template_id, vals):
        """Registra la procedencia del 86 manual sin cambiar el flujo original.

        `lr_inventory_save` vive en `la_recaida_pos_admin`; este módulo lo
        extiende para dejar la causa. Quitar el 86 a mano cierra *todas* las
        causas abiertas: es la decisión explícita del manager.
        """
        result = super().lr_inventory_save(config_id, template_id, vals)
        if not isinstance(vals, dict) or "is_86" not in vals:
            return result
        config = self._lr_admin_config(config_id)
        template = self._lr_inventory_template(config, template_id)
        cause_model = self.env["lr.inventory.86"]
        if vals.get("is_86"):
            cause_model._lr_mark(
                template, "manual", reason=self.env._("Marcado en el POS")
            )
        else:
            open_causes = cause_model._lr_open_for(template)
            if open_causes:
                open_causes.write({"released_at": fields.Datetime.now()})
        return result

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
    @api.model
    def lr_split_apply(self, config_id, source_order_id, label, items, operation_uuid=None):
        source = self.env["pos.order"]
        try:
            source = self.env["pos.order"].browse(int(source_order_id)).exists()
        except (TypeError, ValueError):
            source = self.env["pos.order"]
        before = {
            line.id: (line.qty, line.lr_consumed_qty) for line in source.lines
        }
        context_self = self.with_context(lr_skip_inventory_consume=_LR_SKIP_CONSUME)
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
            consume_ctx = {"lr_skip_inventory_consume": _LR_SKIP_CONSUME}
            target.with_context(**consume_ctx).write(
                {"lr_consumed_qty": moved_consumed}
            )
            source_line.with_context(**consume_ctx).write(
                {"lr_consumed_qty": max(consumed_before - moved_consumed, 0.0)}
            )
            used.add(target.id)
            self.env["lr.pos.operation"].log(
                "inventory_split_rebalance",
                source_order_id=child.lr_split_parent_id.id or child.id,
                target_order_id=child.id,
                qty=moved_consumed,
            )
