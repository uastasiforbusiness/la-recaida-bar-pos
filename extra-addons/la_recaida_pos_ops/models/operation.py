from odoo import api, fields, models


class LrPosOperation(models.Model):
    _name = "lr.pos.operation"
    _description = "Operación POS auditada"
    _order = "create_date desc, id desc"

    operation_type = fields.Selection(
        [
            ("reservation_create", "Crear reserva"),
            ("reservation_cancel", "Cancelar reserva"),
            ("reservation_no_show", "No show"),
            ("reservation_seat", "Sentar reserva"),
            ("split_check", "Dividir cuenta"),
            ("combine_check", "Combinar cuentas"),
            ("undo_split", "Deshacer split"),
            ("split_check", "Dividir cuenta"),
            ("move_item", "Mover ítem"),
            ("split_item", "Dividir ítem"),
            ("combine", "Combinar cuentas"),
            ("undo", "Deshacer split"),
            ("transfer_table", "Transferir mesa"),
            ("transfer_server", "Transferir mesero"),
            ("fire_course", "Disparar curso"),
            ("void", "Anular"),
        ],
        required=True,
        index=True,
    )
    source_order_id = fields.Many2one("pos.order", ondelete="set null")
    target_order_id = fields.Many2one("pos.order", ondelete="set null")
    line_ids = fields.Many2many("pos.order.line", string="Líneas")
    qty = fields.Float()
    reservation_id = fields.Many2one("lr.table.reservation", ondelete="set null")
    user_id = fields.Many2one(
        "res.users", default=lambda self: self.env.user, required=True
    )
    reason = fields.Char()
    payload = fields.Text()
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, required=True
    )

    @api.model
    def log(self, operation_type, **vals):
        vals["operation_type"] = operation_type
        return self.sudo().create(vals)
