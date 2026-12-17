from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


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
            ("delete_sent_line", "Borrar línea enviada"),
            ("discount_override", "Descuento autorizado"),
            ("comp", "Cortesía"),
            ("refund_override", "Reembolso autorizado"),
            ("price_override", "Precio autorizado"),
            ("cancel_override", "Cancelación autorizada"),
            ("cash_override", "Movimiento de caja autorizado"),
            ("table_check_requested", "Pedir cuenta"),
            ("table_cleaning", "Marcar por limpiar"),
            ("table_blocked", "Bloquear mesa"),
            ("table_state_clear", "Liberar mesa"),
            ("table_abandoned", "Se fue sin pagar"),
            ("preset_override", "Cambio de tipo tras envío"),
            ("shift_override", "Inicio o cierre de turno autorizado"),
        ],
        required=True,
        index=True,
    )
    source_order_id = fields.Many2one("pos.order", ondelete="set null")
    target_order_id = fields.Many2one("pos.order", ondelete="set null")
    session_id = fields.Many2one(
        "pos.session", string="Sesion POS", ondelete="set null", index=True
    )
    config_id = fields.Many2one(
        "pos.config", string="Punto de venta", ondelete="set null", index=True
    )
    line_ids = fields.Many2many("pos.order.line", string="Líneas")
    qty = fields.Float()
    reservation_id = fields.Many2one("lr.table.reservation", ondelete="set null")
    table_id = fields.Many2one("restaurant.table", ondelete="set null")
    user_id = fields.Many2one(
        "res.users", default=lambda self: self.env.user, required=True
    )
    requester_id = fields.Many2one(
        "hr.employee", string="Solicitante", ondelete="set null", index=True
    )
    approver_id = fields.Many2one(
        "hr.employee",
        string="Encargado que autoriza",
        ondelete="set null",
        index=True,
    )
    is_approval = fields.Boolean(
        string="Es aprobación",
        compute="_compute_is_approval",
        store=True,
        index=True,
        help="Una operación cuenta como aprobación cuando la autoriza un "
        "encargado distinto de quien la solicita.",
    )
    reason = fields.Char()
    payload = fields.Text()
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, required=True
    )

    @api.depends("requester_id", "approver_id")
    def _compute_is_approval(self):
        for operation in self:
            operation.is_approval = bool(
                operation.approver_id
                and operation.requester_id != operation.approver_id
            )

    @api.model
    def lr_log_preset_override(self, order_id, reason):
        """Registra el cambio de tipo de una cuenta ya enviada a estación.

        Solo un encargado puede reetiquetar (Barra / Para llevar / Salón)
        una cuenta cuya comanda ya salió, y el motivo queda guardado aquí.
        Lo invoca el frontend del POS; el grupo se verifica también aquí
        porque la UI no es una barrera de seguridad. Devuelve el id de la
        operación registrada.
        """
        if not self.env.user.has_group("point_of_sale.group_pos_manager"):
            raise AccessError(
                _("Solo un encargado puede cambiar el tipo tras el envío.")
            )
        reason = (reason or "").strip()
        if not reason:
            raise ValidationError(_("El motivo es obligatorio."))
        order = self.env["pos.order"].browse(order_id).exists()
        if not order or order.state != "draft":
            raise ValidationError(_("La cuenta ya no existe o está cerrada."))
        if order.company_id not in self.env.companies:
            raise AccessError(_("No tienes acceso a la compañía de esta cuenta."))
        record = self.log(
            "preset_override",
            source_order_id=order.id,
            reason=reason,
            payload=f"preset anterior: {order.preset_id.name or '-'}",
            company_id=order.company_id.id,
        )
        return record.id

    @api.private
    @api.model
    def log(self, operation_type, **vals):
        vals["operation_type"] = operation_type
        # El autor y la compañía son siempre el entorno actual: un llamador RPC
        # no puede atribuir la operación a otro usuario ni a otra compañía.
        vals["user_id"] = self.env.user.id
        vals["company_id"] = vals.get("company_id") or self.env.company.id
        return self.sudo().create(vals)
