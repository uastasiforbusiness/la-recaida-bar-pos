from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError


class PosConfig(models.Model):
    _inherit = "pos.config"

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
        self._lr_pos_require_manager()
        config = self._lr_pos_config(config_id)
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
        self._lr_pos_require_manager()
        config = self._lr_pos_config(config_id)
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
            cause_model._lr_mark(
                dependent,
                "cascade",
                source=template,
                reason=note,
                company=config.company_id,
            )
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
            open_causes = cause_model._lr_open_for(product, company=config.company_id)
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
        self._lr_pos_require_manager()
        config = self._lr_pos_config(config_id)
        template = self._lr_inventory_template(config, template_id)
        cause_model = self.env["lr.inventory.86"]
        rows = []
        for product in self._lr_86_releasable(config, template):
            causes = cause_model._lr_open_for(product, company=config.company_id)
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
        self._lr_pos_require_manager()
        config = self._lr_pos_config(config_id)
        template = self._lr_inventory_template(config, template_id)
        releasable = self._lr_86_releasable(config, template)
        if not releasable:
            return {"updated": 0, "names": []}
        cause_model = self.env["lr.inventory.86"]
        released = self.env["product.template"]
        for product in releasable:
            causes = cause_model._lr_open_for(product, company=config.company_id)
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
            if not cause_model._lr_open_for(product, company=config.company_id):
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
        """Guarda inventario y registra la procedencia del 86 manual.

        Quitar el 86 a mano cierra *todas* las causas abiertas: es la decisión
        explícita del manager.
        """
        self._lr_pos_require_manager()
        if not isinstance(vals, dict):
            raise UserError(self.env._("Los datos de inventario no son válidos."))
        config = self._lr_pos_config(config_id)
        try:
            template_id = int(template_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("El producto no es válido."))
        # template writes (minimum stock / 86) are elevated after the manager
        # check: point_of_sale.group_pos_manager only has read on products.
        template = self.env["product.template"].sudo().browse(template_id).exists()
        if not template:
            raise UserError(self.env._("El producto no existe."))
        if template.company_id and template.company_id != config.company_id:
            raise AccessError(
                self.env._("El producto no pertenece a esta compañía.")
            )

        if "min_stock" in vals:
            try:
                min_stock = float(vals.get("min_stock") or 0.0)
            except (TypeError, ValueError):
                raise UserError(self.env._("El stock mínimo no es válido."))
            if min_stock < 0:
                raise UserError(self.env._("El stock mínimo no puede ser negativo."))
            template.lr_min_stock = min_stock

        if "location_id" in vals:
            try:
                location_id = int(vals.get("location_id") or 0)
                quantity = float(vals.get("quantity") or 0.0)
            except (TypeError, ValueError):
                raise UserError(self.env._("La ubicación o cantidad no es válida."))
            if quantity < 0:
                raise UserError(self.env._("La cantidad no puede ser negativa."))
            location = self.env["stock.location"].sudo().browse(location_id).exists()
            if not location or location.usage != "internal":
                raise UserError(self.env._("La ubicación no es válida."))
            if location.company_id and location.company_id != config.company_id:
                raise AccessError(
                    self.env._("La ubicación no pertenece a esta compañía.")
                )
            product = template.product_variant_ids[:1]
            if not product:
                raise UserError(self.env._("El producto no tiene variante."))
            if not product.is_storable:
                raise UserError(
                    self.env._(
                        "El producto no tiene seguimiento de inventario; no se puede ajustar existencias."
                    )
                )
            Quant = self.env["stock.quant"].sudo()
            quant = Quant.search(
                [("product_id", "=", product.id), ("location_id", "=", location.id)],
                limit=1,
            )
            if quant and quant.is_outdated:
                raise UserError(
                    self.env._(
                        "El inventario cambió desde el conteo. Actualiza la "
                        "cantidad y vuelve a intentar."
                    )
                )
            if quant:
                quant.write({"inventory_quantity": quantity})
            else:
                quant = Quant.with_context(inventory_mode=True).create(
                    {
                        "product_id": product.id,
                        "location_id": location.id,
                        "inventory_quantity": quantity,
                    }
                )
            # stock.quant.action_apply_inventory() devuelve el wizard
            # stock.inventory.conflict cuando el recuento quedó desactualizado
            # (el stock cambió desde el conteo); informar en lugar de fingir éxito.
            result = quant.action_apply_inventory()
            if isinstance(result, dict) and result.get("res_model") == "stock.inventory.conflict":
                raise UserError(
                    self.env._(
                        "El recuento está desactualizado: el stock cambió desde el último conteo."
                        " Actualiza la cantidad y vuelve a guardar, o resuelve el conflicto"
                        " en Inventario > Ajustes de inventario."
                    )
                )

        if "is_86" in vals:
            is_86 = bool(vals.get("is_86"))
            template.write(
                {
                    "available_in_pos": not is_86,
                    "lr_86_manual": is_86,
                    "lr_86_reason": self.env._("Marcado en el POS") if is_86 else False,
                }
            )

        if config.lr_auto_86 and not template.lr_86_manual:
            config._lr_recompute_86(template)

        if "is_86" in vals:
            cause_model = self.env["lr.inventory.86"]
            if vals.get("is_86"):
                cause_model._lr_mark(
                    template,
                    "manual",
                    reason=self.env._("Marcado en el POS"),
                    company=config.company_id,
                )
            else:
                open_causes = cause_model._lr_open_for(template, company=config.company_id)
                if open_causes:
                    open_causes.write({"released_at": fields.Datetime.now()})
        return True

    @api.model
    def _lr_quantities_by_product(self, product_ids):
        # Replicates product.product.qty_available (stock/models/product.py,
        # _compute_quantities_dict): one _read_group over the quants under the
        # warehouses of env.companies, inactive quants included, quantity (not
        # reserved), rounded per product UoM.
        if not product_ids:
            return {}
        location_ids = (
            self.env["stock.warehouse"]
            .sudo()
            .search([("company_id", "in", self.env.companies.ids)])
            .mapped("view_location_id")
            .ids
        )
        if not location_ids:
            return {}
        groups = (
            self.env["stock.quant"]
            .sudo()
            .with_context(active_test=False)
            ._read_group(
                [
                    ("product_id", "in", product_ids),
                    ("location_id", "child_of", location_ids),
                ],
                ["product_id"],
                ["quantity:sum"],
            )
        )
        return {product.id: product.uom_id.round(quantity) for product, quantity in groups}

    @api.model
    def lr_inventory_set_auto(self, config_id, enabled):
        self._lr_pos_require_manager()
        config = self._lr_pos_config(config_id)
        config.lr_auto_86 = bool(enabled)
        if config.lr_auto_86:
            templates = self.env["product.template"].search(
                [("active", "=", True), ("lr_min_stock", ">", 0)]
            )
            config._lr_recompute_86(templates)
        return True

    def _lr_recompute_86(self, templates, quantities=None):
        self.ensure_one()
        # Un producto no almacenable nunca tiene quants; contarlo como
        # agotado sacaría del POS todo lo que no tiene stock real.
        todo = templates.filtered(
            lambda template: template.is_storable
            and not template.lr_86_manual
            and template.lr_min_stock > 0
        )
        if not todo:
            return
        if quantities is None:
            quantities = self._lr_quantities_by_product(todo.product_variant_ids.ids)
        for template in todo:
            quantity = sum(
                quantities.get(variant.id, 0.0)
                for variant in template.product_variant_ids
            )
            should_be_available = quantity > template.lr_min_stock
            if template.available_in_pos != should_be_available:
                template.sudo().write({"available_in_pos": should_be_available})

    @api.model
    def _cron_lr_auto_86(self):
        configs = self.search([("lr_auto_86", "=", True)])
        if not configs:
            return
        templates = self.env["product.template"].search(
            [
                ("active", "=", True),
                ("lr_min_stock", ">", 0),
            ]
        )
        quantities = self._lr_quantities_by_product(templates.product_variant_ids.ids)
        for config in configs:
            config._lr_recompute_86(templates, quantities)
