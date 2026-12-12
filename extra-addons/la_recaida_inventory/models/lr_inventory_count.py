from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

# Sentinel privado para marcar que un conteo se está aplicando vía action_apply.
_LR_COUNT_APPLY = object()

# Campos que solo action_apply puede modificar.
_LR_COUNT_APPLY_FIELDS = ("state", "applied_at", "applied_by_id")


class LrInventoryCount(models.Model):
    _name = "lr.inventory.count"
    _description = "Hoja de conteo físico"
    _order = "date desc, id desc"

    name = fields.Char(required=True, copy=False, default="/")
    date = fields.Datetime(default=fields.Datetime.now, required=True)
    location_id = fields.Many2one(
        "stock.location",
        string="Ubicación",
        required=True,
        ondelete="restrict",
    )
    employee_id = fields.Many2one("hr.employee", string="Responsable", ondelete="set null")
    state = fields.Selection(
        [("draft", "Borrador"), ("applied", "Aplicado")],
        default="draft",
        required=True,
        index=True,
    )
    applied_at = fields.Datetime(readonly=True, copy=False)
    applied_by_id = fields.Many2one("res.users", readonly=True, copy=False)
    line_ids = fields.One2many("lr.inventory.count.line", "count_id", string="Líneas")
    note = fields.Text()
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, index=True
    )

    @api.model_create_multi
    def create(self, vals_list):
        # INV-6: rechazar crear un conteo ya aplicado directamente por RPC.
        for vals in vals_list:
            if not isinstance(vals, dict):
                continue
            if (
                vals.get("state") == "applied"
                and self.env.context.get("lr_count_apply") is not _LR_COUNT_APPLY
            ):
                raise AccessError(
                    self.env._(
                        "Un conteo solo puede aplicarse mediante la acción de aplicar."
                    )
                )
        counts = super().create(vals_list)
        counts._lr_check_location()
        return counts

    @api.constrains("location_id")
    def _lr_check_location(self):
        for count in self:
            if count.location_id.usage != "internal":
                raise ValidationError(
                    self.env._("Solo se cuentan ubicaciones internas.")
                )
            if count.location_id.company_id and count.location_id.company_id != count.company_id:
                raise ValidationError(
                    self.env._("La ubicación no pertenece a la compañía del conteo.")
                )

    def write(self, vals):
        # INV-6: reservar state, applied_at y applied_by_id a action_apply.
        apply_fields = set(vals) & set(_LR_COUNT_APPLY_FIELDS)
        if apply_fields and not getattr(self.env, "su", False):
            if self.env.context.get("lr_count_apply") is not _LR_COUNT_APPLY:
                raise AccessError(
                    self.env._(
                        "Un conteo solo puede aplicarse mediante la acción de aplicar."
                    )
                )
        if any(count.state == "applied" for count in self):
            blocked = set(vals) - {"note"}
            if blocked:
                raise UserError(
                    self.env._("Un conteo aplicado ya no se modifica.")
                )
        return super().write(vals)

    def action_apply(self):
        for count in self:
            if count.state == "applied":
                continue
            count._lr_apply_lines()
            count.with_context(lr_count_apply=_LR_COUNT_APPLY).write(
                {
                    "state": "applied",
                    "applied_at": fields.Datetime.now(),
                    "applied_by_id": self.env.user.id,
                }
            )
        return True

    def _lr_apply_lines(self):
        """Aplica las diferencias con el mecanismo nativo de ajustes.

        Se reutiliza `stock.quant` en `inventory_mode` y
        `action_apply_inventory`, que devuelve el wizard
        `stock.inventory.conflict` cuando el conteo quedó desactualizado.
        """
        self.ensure_one()
        quant_model = self.env["stock.quant"].sudo()
        quants_by_line = {}
        split_lines = self.env["lr.inventory.count.line"]
        for line in self.line_ids.filtered("is_counted"):
            quants = quant_model.search(
                [
                    ("product_id", "=", line.product_id.id),
                    ("location_id", "=", self.location_id.id),
                ]
            )
            # La hoja guarda el stock esperado al abrirse. Si el inventario se
            # movió desde entonces, el conteo ya no sirve y se rechaza.
            current_qty = sum(quants.mapped("quantity"))
            if line.product_id.uom_id.compare(current_qty, line.expected_qty):
                raise UserError(
                    self.env._(
                        "El recuento está desactualizado: el stock cambió desde "
                        "que se abrió la hoja. Vuelve a contar y guarda de nuevo."
                    )
                )
            if len(quants) > 1:
                # Varios quants del mismo producto en la ubicación solo pueden
                # diferir por lote, paquete o propietario. La hoja guarda un
                # total por producto, así que no hay forma de repartirlo entre
                # ellos sin inventar el lote: se rechaza antes de escribir.
                split_lines |= line
                continue
            if quants and quants.is_outdated:
                raise UserError(
                    self.env._(
                        "El recuento está desactualizado: el stock cambió desde "
                        "el último conteo. Actualiza la cantidad y vuelve a guardar."
                    )
                )
            quants_by_line[line.id] = quants
        if split_lines:
            names = ", ".join(
                split_lines.product_id.mapped("display_name")[:5]
            )
            raise UserError(
                self.env._(
                    "Estos productos tienen varias existencias (lote, paquete o "
                    "propietario distinto) en la ubicación: %(products)s. "
                    "Ajusta cada lote desde Inventario > Ajustes de inventario.",
                    products=names,
                )
            )
        for line in self.line_ids.filtered("is_counted"):
            quant = quants_by_line.get(line.id)
            if quant:
                quant.write({"inventory_quantity": line.counted_qty})
            else:
                quant = quant_model.with_context(inventory_mode=True).create(
                    {
                        "product_id": line.product_id.id,
                        "location_id": self.location_id.id,
                        "inventory_quantity": line.counted_qty,
                    }
                )
            result = quant.action_apply_inventory()
            if isinstance(result, dict) and result.get("res_model") == "stock.inventory_conflict":
                raise UserError(
                    self.env._(
                        "El recuento está desactualizado: resuelve el conflicto "
                        "en Inventario > Ajustes de inventario."
                    )
                )
            line.applied_qty = line.counted_qty


class LrInventoryCountLine(models.Model):
    _name = "lr.inventory.count.line"
    _description = "Línea de conteo físico"
    _order = "count_id, product_id"

    count_id = fields.Many2one(
        "lr.inventory.count", required=True, ondelete="cascade", index=True
    )
    product_id = fields.Many2one(
        "product.product",
        string="Producto",
        required=True,
        ondelete="restrict",
        index=True,
        domain=[("is_storable", "=", True)],
    )
    uom_id = fields.Many2one(
        related="product_id.uom_id", store=True, readonly=True
    )
    expected_qty = fields.Float(
        string="Esperado",
        digits="Product Unit",
        readonly=True,
        help="Foto del stock del sistema al abrir la hoja.",
    )
    counted_qty = fields.Float(string="Contado", digits="Product Unit")
    is_counted = fields.Boolean(
        string="Con conteo",
        copy=False,
        help="Marca que la línea tiene un conteo real; sin ella no se aplica.",
    )
    applied_qty = fields.Float(
        string="Aplicado", digits="Product Unit", readonly=True, copy=False
    )
    difference = fields.Float(
        string="Diferencia", compute="_compute_difference", digits="Product Unit"
    )
    reason = fields.Char(string="Motivo de la diferencia")
    company_id = fields.Many2one(
        related="count_id.company_id", store=True, readonly=True
    )

    @api.depends("expected_qty", "counted_qty")
    def _compute_difference(self):
        for line in self:
            line.difference = line.counted_qty - line.expected_qty

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if "counted_qty" in vals and vals.get("counted_qty") is not None:
                vals["is_counted"] = True
        return super().create(vals_list)

    def write(self, vals):
        if "counted_qty" in vals and vals.get("counted_qty") is not None:
            vals["is_counted"] = True
        return super().write(vals)

    @api.constrains("counted_qty")
    def _check_counted(self):
        for line in self:
            if line.counted_qty < 0:
                raise ValidationError(
                    self.env._("La cantidad contada no puede ser negativa.")
                )
