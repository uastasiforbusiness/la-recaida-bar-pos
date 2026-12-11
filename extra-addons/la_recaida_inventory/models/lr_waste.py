from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


class LrWaste(models.Model):
    _name = "lr.waste"
    _description = "Merma de inventario"
    _order = "date desc, id desc"

    name = fields.Char(required=True, copy=False, default="/")
    date = fields.Datetime(default=fields.Datetime.now, required=True)
    product_id = fields.Many2one(
        "product.product",
        string="Producto",
        required=True,
        ondelete="restrict",
        index=True,
    )
    qty = fields.Float(required=True, digits="Product Unit")
    uom_id = fields.Many2one(
        "uom.uom", string="Unidad", required=True, ondelete="restrict"
    )
    location_id = fields.Many2one(
        "stock.location",
        string="Ubicación",
        required=True,
        ondelete="restrict",
        help="Ubicación interna donde se detectó la merma.",
    )
    reason = fields.Selection(
        [
            ("expired", "Caducidad"),
            ("prep", "Preparación"),
            ("spill", "Derrame"),
            ("damage", "Daño"),
            ("overproduction", "Sobreproducción"),
            ("cancel_after_prep", "Cancelación después de preparar"),
            ("other", "Otro"),
        ],
        required=True,
        index=True,
    )
    reason_text = fields.Char(string="Detalle del motivo")
    note = fields.Text()
    source = fields.Selection(
        [
            ("manual", "Capturada por encargado"),
            ("consume", "Derivada del consumo"),
        ],
        default="manual",
        required=True,
        help="Una merma derivada del consumo ya descontó stock; solo se documenta.",
    )
    order_id = fields.Many2one("pos.order", ondelete="set null", index=True)
    line_uuid = fields.Char(index=True)
    event_id = fields.Many2one(
        "lr.consume.event", string="Evento de consumo", ondelete="set null", index=True
    )
    move_id = fields.Many2one(
        "stock.move",
        string="Movimiento de stock",
        ondelete="set null",
        copy=False,
        help="Solo las mermas manuales generan movimiento; las derivadas ya salieron.",
    )
    employee_id = fields.Many2one("hr.employee", ondelete="set null")
    user_id = fields.Many2one(
        "res.users", default=lambda self: self.env.user, required=True
    )
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, index=True
    )

    @api.constrains("qty")
    def _check_qty(self):
        for waste in self:
            if waste.qty <= 0:
                raise ValidationError(
                    self.env._("La cantidad de la merma debe ser mayor que cero.")
                )

    @api.constrains("reason", "reason_text")
    def _check_reason_text(self):
        for waste in self.filtered(lambda waste: waste.reason == "other"):
            if not waste.reason_text:
                raise ValidationError(
                    self.env._("Describe el motivo cuando eliges «Otro».")
                )

    @api.constrains("uom_id", "product_id")
    def _check_uom_category(self):
        for waste in self:
            if not waste.uom_id or not waste.product_id:
                continue
            if waste.uom_id._lr_category_root() != waste.product_id.uom_id._lr_category_root():
                raise ValidationError(
                    self.env._(
                        "La unidad de la merma no corresponde a la unidad del producto."
                    )
                )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("name") or vals.get("name") == "/":
                vals["name"] = (
                    self.env["ir.sequence"].sudo().next_by_code("lr.waste") or "/"
                )
            if not vals.get("uom_id") and vals.get("product_id"):
                product = self.env["product.product"].browse(vals["product_id"])
                vals["uom_id"] = product.uom_id.id
        wastes = super().create(vals_list)
        for waste in wastes.filtered(
            lambda waste: waste.source == "manual" and not waste.move_id
        ):
            waste._lr_create_stock_move()
        return wastes

    def write(self, vals):
        if any(waste.move_id for waste in self) and "qty" in vals:
            raise UserError(
                self.env._("Una merma con movimiento de stock no se puede editar.")
            )
        return super().write(vals)

    def unlink(self):
        if any(waste.move_id for waste in self):
            raise UserError(
                self.env._(
                    "Una merma que ya movió stock no se borra; registra el ajuste."
                )
            )
        return super().unlink()

    def _lr_loss_location(self):
        self.ensure_one()
        location = self.product_id.with_company(
            self.company_id
        ).property_stock_inventory
        if not location:
            raise UserError(
                self.env._(
                    "La compañía no tiene ubicación de pérdida de inventario."
                )
            )
        return location

    def _lr_create_stock_move(self):
        """Merma manual: saca el producto de la ubicación interna a pérdidas."""
        for waste in self:
            if waste.location_id.usage != "internal":
                raise UserError(
                    self.env._("La merma debe salir de una ubicación interna.")
                )
            if not waste.product_id.is_storable:
                raise UserError(
                    self.env._(
                        "El producto de la merma no tiene seguimiento de inventario."
                    )
                )
            qty = waste.uom_id._compute_quantity(
                waste.qty, waste.product_id.uom_id, rounding_method="HALF-UP"
            )
            if waste.product_id.uom_id.is_zero(qty):
                raise UserError(self.env._("La cantidad de la merma es cero."))
            move = (
                self.env["stock.move"]
                .sudo()
                .create(
                    {
                        "product_id": waste.product_id.id,
                        "product_uom_qty": qty,
                        "uom_id": waste.product_id.uom_id.id,
                        "location_id": waste.location_id.id,
                        "location_dest_id": waste._lr_loss_location().id,
                        "company_id": waste.company_id.id,
                        "origin": waste.name,
                        "state": "confirmed",
                        "picked": True,
                        "move_line_ids": [
                            (
                                0,
                                0,
                                {
                                    "product_id": waste.product_id.id,
                                    "uom_id": waste.product_id.uom_id.id,
                                    "quantity": qty,
                                    "picked": True,
                                    "location_id": waste.location_id.id,
                                    "location_dest_id": waste._lr_loss_location().id,
                                    "company_id": waste.company_id.id,
                                },
                            )
                        ],
                    }
                )
            )
            move._action_done()
            waste.move_id = move
        return True
