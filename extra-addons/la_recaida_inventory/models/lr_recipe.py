from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

# Sentinel privado imposible de reproducir vía JSON-RPC. Solo las acciones
# internas del módulo (publicar/archivar) lo pasan por identidad.
_LR_RECIPE_TRANSITION = object()

# Campos de estado e historia de versiones: solo el módulo puede modificarlos.
_LR_RECIPE_STATE_FIELDS = ("state", "published_at")


class LrRecipe(models.Model):
    _name = "lr.recipe"
    _description = "Receta de producto vendido en el POS"
    _order = "name, id"

    name = fields.Char(required=True)
    product_id = fields.Many2one(
        "product.product",
        string="Producto vendido",
        required=True,
        ondelete="restrict",
        index=True,
        help="Variante que se vende en el POS y cuya receta define el consumo.",
    )
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, index=True
    )
    current_version_id = fields.Many2one(
        "lr.recipe.version",
        string="Versión vigente",
        compute="_compute_current_version_id",
    )
    version_ids = fields.One2many("lr.recipe.version", "recipe_id", string="Versiones")
    cost_estimated = fields.Float(
        string="Costo estimado por unidad",
        compute="_compute_cost_estimated",
        digits="Product Price",
        groups="point_of_sale.group_pos_manager",
        help="Costo de la versión publicada; no modifica el precio de carta.",
    )
    sale_price = fields.Float(
        string="Precio de carta",
        related="product_id.lst_price",
        digits="Product Price",
        groups="point_of_sale.group_pos_manager",
    )
    margin = fields.Float(
        string="Margen por unidad",
        compute="_compute_margin",
        digits="Product Price",
        groups="point_of_sale.group_pos_manager",
    )
    margin_pc = fields.Float(
        string="Margen (%)",
        compute="_compute_margin",
        digits=(12, 2),
        groups="point_of_sale.group_pos_manager",
    )
    note = fields.Text()

    @api.depends("version_ids.state", "version_ids.cost_estimated")
    def _compute_cost_estimated(self):
        for recipe in self:
            recipe.cost_estimated = recipe.current_version_id.cost_estimated

    @api.depends("cost_estimated", "sale_price", "product_id.lr_price_net")
    def _compute_margin(self):
        for recipe in self:
            price_net = recipe.product_id.lr_price_net
            recipe.margin = price_net - recipe.cost_estimated
            recipe.margin_pc = (
                recipe.margin / price_net * 100.0 if price_net else 0.0
            )

    @api.depends("version_ids.state")
    def _compute_current_version_id(self):
        for recipe in self:
            published = recipe.version_ids.filtered(
                lambda version: version.state == "published"
            )
            recipe.current_version_id = published[:1]

    @api.constrains("product_id", "company_id", "active")
    def _check_single_active_recipe(self):
        for recipe in self.filtered("active"):
            duplicate = self.search_count(
                [
                    ("id", "!=", recipe.id),
                    ("product_id", "=", recipe.product_id.id),
                    ("company_id", "=", recipe.company_id.id),
                    ("active", "=", True),
                ]
            )
            if duplicate:
                raise ValidationError(
                    self.env._(
                        "Ya existe una receta activa para %(product)s en esta compañía.",
                        product=recipe.product_id.display_name,
                    )
                )

    def _lr_published_version(self):
        """Versión publicada de la receta, o vacío si no hay receta vigente."""
        self.ensure_one()
        version = self.current_version_id
        return version if version.state == "published" else self.env["lr.recipe.version"]

    @api.model
    def _lr_published_version_for(self, product, company):
        """Receta publicada que aplica a un producto vendido, si existe."""
        if not product:
            return self.env["lr.recipe.version"]
        recipe = self.search(
            [
                ("product_id", "=", product.id),
                ("company_id", "=", company.id),
                ("active", "=", True),
            ],
            limit=1,
        )
        return recipe._lr_published_version() if recipe else self.env["lr.recipe.version"]


class LrRecipeVersion(models.Model):
    _name = "lr.recipe.version"
    _description = "Versión congelable de una receta"
    _order = "recipe_id, id desc"

    recipe_id = fields.Many2one(
        "lr.recipe", required=True, ondelete="cascade", index=True
    )
    name = fields.Char(required=True, copy=False)
    state = fields.Selection(
        [("draft", "Borrador"), ("published", "Publicada"), ("archived", "Archivada")],
        default="draft",
        required=True,
        index=True,
        copy=False,
    )
    published_at = fields.Datetime(readonly=True, copy=False)
    line_ids = fields.One2many("lr.recipe.line", "version_id", string="Ingredientes")
    note = fields.Text()
    company_id = fields.Many2one(
        related="recipe_id.company_id", store=True, index=True
    )
    product_id = fields.Many2one(related="recipe_id.product_id", store=True)
    cost_estimated = fields.Float(
        string="Costo estimado por unidad",
        compute="_compute_cost_estimated",
        digits="Product Price",
        groups="point_of_sale.group_pos_manager",
        help="Estimado con el costo actual de los ingredientes; no es contabilidad.",
    )

    def _compute_cost_estimated(self):
        for version in self:
            version.cost_estimated = sum(version.line_ids.mapped("cost_estimated"))

    @api.constrains("recipe_id", "state")
    def _check_single_published(self):
        for version in self.filtered(lambda v: v.state == "published"):
            duplicate = self.search_count(
                [
                    ("id", "!=", version.id),
                    ("recipe_id", "=", version.recipe_id.id),
                    ("state", "=", "published"),
                ]
            )
            if duplicate:
                raise ValidationError(
                    self.env._("Una receta solo puede tener una versión publicada.")
                )

    @api.model_create_multi
    def create(self, vals_list):
        # INV-5: rechazar creación de versiones publicadas o con published_at
        # directamente por RPC. Solo el módulo puede establecer el estado.
        for vals in vals_list:
            if not isinstance(vals, dict):
                continue
            state_fields = set(vals) & set(_LR_RECIPE_STATE_FIELDS)
            if state_fields and not getattr(self.env, "su", False):
                if self.env.context.get("lr_recipe_transition") is not _LR_RECIPE_TRANSITION:
                    raise AccessError(
                        self.env._(
                            "Solo el módulo puede publicar o archivar una versión de receta."
                        )
                    )
            if not vals.get("name"):
                recipe = self.env["lr.recipe"].browse(vals.get("recipe_id"))
                vals["name"] = self.env._("v%(count)s", count=len(recipe.version_ids) + 1)
        return super().create(vals_list)

    def write(self, vals):
        # INV-5: rechazar cambios de estado o published_at fuera del módulo.
        state_fields = set(vals) & set(_LR_RECIPE_STATE_FIELDS)
        if state_fields and not getattr(self.env, "su", False):
            if self.env.context.get("lr_recipe_transition") is not _LR_RECIPE_TRANSITION:
                raise AccessError(
                    self.env._(
                        "Solo el módulo puede publicar o archivar una versión de receta."
                    )
                )
        # Solo las acciones del módulo pueden cambiar una versión no borrador;
        # cualquier otra edición se rechaza para conservar la historia.
        if (
            not state_fields
            and self.env.context.get("lr_recipe_transition")
            is not _LR_RECIPE_TRANSITION
            and any(version.state != "draft" for version in self)
        ):
            raise UserError(
                self.env._(
                    "Una versión publicada o archivada ya no se edita. "
                    "Crea una versión nueva para cambiar la receta."
                )
            )
        return super().write(vals)

    def unlink(self):
        if any(version.state != "draft" for version in self):
            raise UserError(self.env._("Solo se pueden borrar versiones en borrador."))
        return super().unlink()

    def action_publish(self):
        for version in self:
            if version.state == "published":
                continue
            if not version.line_ids:
                raise UserError(
                    self.env._("Una receta sin ingredientes no se puede publicar.")
                )
            if version.recipe_id.product_id.is_storable:
                # `pos_stock` ya descuenta los productos almacenables al
                # cobrar; publicar la receta duplicaría el descuento.
                raise UserError(
                    self.env._(
                        "%(product)s tiene seguimiento de inventario. "
                        "La receta es para productos preparados no almacenables.",
                        product=version.recipe_id.product_id.display_name,
                    )
                )
            version.recipe_id.version_ids.filtered(
                lambda other, version=version: other.state == "published"
                and other != version
            ).with_context(lr_recipe_transition=_LR_RECIPE_TRANSITION).write(
                {"state": "archived"}
            )
            version.with_context(lr_recipe_transition=_LR_RECIPE_TRANSITION).write(
                {
                    "state": "published",
                    "published_at": fields.Datetime.now(),
                }
            )
        return True

    def action_archive(self):
        self.filtered(lambda version: version.state == "published").with_context(
            lr_recipe_transition=_LR_RECIPE_TRANSITION
        ).write({"state": "archived"})
        return True


class LrRecipeLine(models.Model):
    _name = "lr.recipe.line"
    _description = "Ingrediente de una versión de receta"
    _order = "version_id, sequence, id"

    version_id = fields.Many2one(
        "lr.recipe.version", required=True, ondelete="cascade", index=True
    )
    sequence = fields.Integer(default=10)
    ingredient_id = fields.Many2one(
        "product.product",
        string="Ingrediente",
        required=True,
        ondelete="restrict",
        index=True,
        domain=[("is_storable", "=", True)],
    )
    qty = fields.Float(
        string="Cantidad por unidad vendida",
        required=True,
        digits="Product Unit",
        default=1.0,
    )
    uom_id = fields.Many2one(
        "uom.uom", string="Unidad de receta", required=True, ondelete="restrict"
    )
    waste_pc = fields.Float(
        string="Merma de preparación (%)",
        digits=(12, 2),
        help="Porcentaje que se suma a la cantidad teórica por mermas de preparación.",
    )
    is_modifier = fields.Boolean(
        string="De modificador",
        help="El ingrediente solo aplica cuando la línea lleva el modificador.",
    )
    note = fields.Char()
    cost_estimated = fields.Float(
        string="Costo estimado",
        compute="_compute_cost_estimated",
        digits="Product Price",
        groups="point_of_sale.group_pos_manager",
    )

    @api.depends("qty", "waste_pc", "ingredient_id.standard_price", "uom_id")
    def _compute_cost_estimated(self):
        for line in self:
            product = line.ingredient_id
            if not product:
                line.cost_estimated = 0.0
                continue
            qty = line._lr_stock_qty(1.0)
            line.cost_estimated = qty * product.standard_price

    @api.constrains("qty")
    def _check_qty(self):
        for line in self:
            if line.qty <= 0:
                raise ValidationError(
                    self.env._("La cantidad del ingrediente debe ser mayor que cero.")
                )

    @api.constrains("waste_pc")
    def _check_waste(self):
        for line in self:
            if line.waste_pc < 0 or line.waste_pc > 100:
                raise ValidationError(
                    self.env._("La merma de preparación debe estar entre 0 y 100%.")
                )

    @api.constrains("ingredient_id")
    def _check_ingredient_storable(self):
        for line in self.filtered("ingredient_id"):
            if not line.ingredient_id.is_storable:
                raise ValidationError(
                    self.env._(
                        "%(product)s no tiene seguimiento de inventario; "
                        "no puede ser ingrediente de una receta.",
                        product=line.ingredient_id.display_name,
                    )
                )

    @api.constrains("uom_id", "ingredient_id")
    def _check_uom_category(self):
        for line in self:
            if not line.uom_id or not line.ingredient_id:
                continue
            if line.uom_id._lr_category_root() != line.ingredient_id.uom_id._lr_category_root():
                raise ValidationError(
                    self.env._(
                        "La unidad %(uom)s no es convertible a la unidad del "
                        "ingrediente %(product)s.",
                        uom=line.uom_id.name,
                        product=line.ingredient_id.display_name,
                    )
                )

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        return lines._lr_require_draft()

    def write(self, vals):
        self._lr_require_draft()
        return super().write(vals)

    def unlink(self):
        self._lr_require_draft()
        return super().unlink()

    def _lr_require_draft(self):
        if any(line.version_id.state != "draft" for line in self):
            raise UserError(
                self.env._(
                    "Los ingredientes de una versión publicada no se editan. "
                    "Crea una versión nueva."
                )
            )
        return self

    def _lr_stock_qty(self, sold_qty, apply_waste=True):
        """Cantidad del ingrediente en su unidad de stock para `sold_qty`.

        Incluye la merma de preparación y convierte de la unidad de receta a
        la unidad del ingrediente con el redondeo de la unidad de producto.
        """
        self.ensure_one()
        qty = self.qty * sold_qty
        if apply_waste:
            qty *= 1 + self.waste_pc / 100.0
        if self.uom_id != self.ingredient_id.uom_id:
            qty = self.uom_id._compute_quantity(
                qty, self.ingredient_id.uom_id, rounding_method="HALF-UP"
            )
        else:
            qty = self.ingredient_id.uom_id.round(qty)
        return qty
