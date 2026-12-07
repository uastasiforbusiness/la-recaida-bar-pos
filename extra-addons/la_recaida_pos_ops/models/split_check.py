from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError


class PosConfig(models.Model):
    _inherit = "pos.config"

    lr_split_enabled = fields.Boolean(string="Split check habilitado", default=False)

    def _lr_split_config(self, config_id):
        config = self.browse(int(config_id or 0)).exists()
        if not config or config.company_id not in self.env.companies:
            raise UserError(self.env._("El punto de venta no es válido."))
        return config

    def _lr_split_manager(self):
        return self.env.user.has_group("point_of_sale.group_pos_manager") or self.env.user.has_group("base.group_system")

    def _lr_split_require_manager(self):
        if not self._lr_split_manager():
            raise AccessError(self.env._("Necesitas permisos de encargado para esta operación."))

    def _lr_split_validate(self, order, config):
        if order.config_id != config:
            raise UserError(self.env._("La cuenta no pertenece a este punto de venta."))
        if order.state != "draft":
            raise UserError(self.env._("Solo se pueden modificar cuentas abiertas."))
        if order.payment_ids:
            raise UserError(self.env._("No puedes modificar una cuenta con pagos aplicados."))
        if order.session_id.state != "opened":
            raise UserError(self.env._("La sesión de caja no está abierta."))

    def _lr_split_recompute(self, *orders):
        for order in orders:
            if order:
                order._compute_prices()

    @api.model
    def lr_checks_data(self, config_id):
        config = self._lr_split_config(config_id)
        self._lr_split_require_manager()
        orders = self.env["pos.order"].search(
            [
                ("config_id", "=", config.id),
                ("session_id.state", "=", "opened"),
                ("state", "=", "draft"),
            ],
            order="table_id, id",
        )
        root_ids = set(orders.filtered("lr_is_split_child").mapped("lr_split_root_id").ids)
        rows = []
        for order in orders:
            root = order.lr_split_root_id or order
            rows.append(
                {
                    "id": order.id,
                    "table_id": order.table_id.id,
                    "table": f"Mesa {order.table_id.table_number}" if order.table_id else "Barra",
                    "label": order.lr_check_label or order.floating_order_name or order.name or f"#{order.id}",
                    "total": order.amount_total,
                    "lines": len(order.lines),
                    "is_child": bool(order.lr_is_split_child),
                    "root_id": root.id,
                    "parent_id": order.lr_split_parent_id.id,
                    "can_combine": bool(order.lr_is_split_child and not order.payment_ids),
                    "has_children": order.id in root_ids,
                }
            )
        return rows

    @api.model
    def lr_checks_combine(self, config_id, source_order_id, target_order_id, operation_uuid=None):
        config = self._lr_split_config(config_id)
        self._lr_split_require_manager()
        source = self.env["pos.order"].browse(int(source_order_id or 0)).exists()
        target = self.env["pos.order"].browse(int(target_order_id or 0)).exists()
        if not source or not target or source == target:
            raise UserError(self.env._("Selecciona dos cuentas distintas."))
        self._lr_split_validate(source, config)
        self._lr_split_validate(target, config)
        if source.table_id != target.table_id:
            raise UserError(self.env._("Las cuentas deben ser de la misma mesa."))
        if not source.lr_is_split_child:
            raise UserError(self.env._("Solo puedes combinar una cuenta hija en su cuenta raíz."))
        lines = source.lines
        if not lines:
            raise UserError(self.env._("La cuenta no tiene productos."))
        lines.write({"order_id": target.id})
        source.write({"state": "cancel"})
        self._lr_split_recompute(source, target)
        self.env["lr.pos.operation"].log(
            "combine_check",
            source_order_id=source.id,
            target_order_id=target.id,
            payload=operation_uuid or "",
        )
        return {"source": source.id, "target": target.id, "moved": len(lines)}

    @api.model
    def lr_checks_undo(self, config_id, root_order_id, operation_uuid=None):
        config = self._lr_split_config(config_id)
        self._lr_split_require_manager()
        root = self.env["pos.order"].browse(int(root_order_id or 0)).exists()
        if not root or root.config_id != config:
            raise UserError(self.env._("La cuenta raíz no existe."))
        self._lr_split_validate(root, config)
        if root.lr_is_split_child:
            raise UserError(self.env._("Selecciona la cuenta raíz, no una cuenta hija."))
        children = self.env["pos.order"].search(
            [("lr_split_root_id", "=", root.id), ("state", "=", "draft")]
        )
        if not children:
            raise UserError(self.env._("No hay cuentas hijas para deshacer."))
        for child in children:
            if child.payment_ids:
                raise UserError(
                    self.env._("No puedes deshacer: la cuenta %s tiene pagos aplicados.", child.lr_check_label or child.id)
                )
        moved = 0
        for child in children:
            lines = child.lines
            if lines:
                lines.write({"order_id": root.id})
                moved += len(lines)
            child.write({"state": "cancel"})
        self._lr_split_recompute(root, *children)
        self.env["lr.pos.operation"].log(
            "undo_split",
            target_order_id=root.id,
            payload=operation_uuid or "",
            qty=float(moved),
        )
        return {"root": root.id, "moved": moved, "children": children.ids}
