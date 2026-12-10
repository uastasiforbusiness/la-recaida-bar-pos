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
            ("move_item", "Mover ítem"),
            ("split_item", "Dividir ítem"),
            ("transfer_table", "Transferir mesa"),
            ("transfer_server", "Transferir mesero"),
            ("fire_course", "Disparar curso"),
            ("void", "Anular"),
            ("table_check_requested", "Pedir cuenta"),
            ("table_cleaning", "Marcar por limpiar"),
            ("table_blocked", "Bloquear mesa"),
            ("table_state_clear", "Liberar mesa"),
            ("table_abandoned", "Se fue sin pagar"),
        ],
        required=True,
        index=True,
    )
    source_order_id = fields.Many2one("pos.order", ondelete="set null")
    target_order_id = fields.Many2one("pos.order", ondelete="set null")
    line_ids = fields.Many2many("pos.order.line", string="Líneas")
    qty = fields.Float()
    reservation_id = fields.Many2one("lr.table.reservation", ondelete="set null")
    table_id = fields.Many2one("restaurant.table", ondelete="set null")
    user_id = fields.Many2one(
        "res.users", default=lambda self: self.env.user, required=True
    )
    reason = fields.Char()
    payload = fields.Text()
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, required=True
    )

    @api.private
    @api.model
    def log(self, operation_type, **vals):
        vals["operation_type"] = operation_type
        # El autor y la compañía son siempre el entorno actual: un llamador RPC
        # no puede atribuir la operación a otro usuario ni a otra compañía.
        vals["user_id"] = self.env.user.id
        vals["company_id"] = self.env.company.id
        return self.sudo().create(vals)
