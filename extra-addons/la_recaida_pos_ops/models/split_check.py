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

    def _lr_split_require_user(self):
        if not self.env.user.has_group("point_of_sale.group_pos_user"):
            raise AccessError(self.env._("No tienes acceso al punto de venta."))

    def _lr_split_require_enabled(self, config):
        if not config.lr_split_enabled:
            raise UserError(
                self.env._("El split check está deshabilitado para este punto de venta.")
            )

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
        self._lr_split_require_enabled(config)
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
        self._lr_split_require_enabled(config)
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
        if target != source.lr_split_root_id:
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
        self._lr_split_require_enabled(config)
        root = self.env["pos.order"].browse(int(root_order_id or 0)).exists()
        if not root or root.config_id != config:
            raise UserError(self.env._("La cuenta raíz no existe."))
        self._lr_split_validate(root, config)
        if root.lr_is_split_child:
            raise UserError(self.env._("Selecciona la cuenta raíz, no una cuenta hija."))
        children = self.env["pos.order"].search(
            [("lr_split_root_id", "=", root.id), ("state", "!=", "cancel")]
        )
        if not children:
            raise UserError(self.env._("No hay cuentas hijas para deshacer."))
        for child in children:
            if child.state != "draft" or child.payment_ids:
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

    @api.model
    def lr_split_snapshot(self, config_id, order_uuid):
        config = self._lr_split_config(config_id)
        self._lr_split_require_user()
        self._lr_split_require_enabled(config)
        source = self.env["pos.order"].search(
            [("uuid", "=", order_uuid), ("config_id", "=", config.id)], limit=1
        )
        if not source:
            raise UserError(self.env._("La cuenta no existe en este POS."))
        root = source.lr_split_root_id or source
        checks = self.env["pos.order"].search(
            [
                ("config_id", "=", config.id),
                ("state", "=", "draft"),
                ("table_id", "=", source.table_id.id),
                "|",
                ("id", "=", root.id),
                ("lr_split_root_id", "=", root.id),
            ],
            order="id asc",
        )
        rows = []
        for check in checks:
            rows.append(
                {
                    "id": check.id,
                    "uuid": check.uuid,
                    "label": check.lr_check_label
                    or check.floating_order_name
                    or ("Principal" if check == root else f"#{check.id}"),
                    "total": check.amount_total,
                    "lines": len(check.lines),
                    "is_root": check == root,
                    "is_child": bool(check.lr_is_split_child),
                }
            )
        lines = [
            {
                "id": line.id,
                "product": line.product_id.display_name,
                "qty": line.qty,
                "price": line.price_unit,
                "total": line.price_subtotal_incl,
                "course": line.course_id.name or "",
            }
            for line in root.lines
        ]
        return {
            "root_id": root.id,
            "root_uuid": root.uuid,
            "table": f"Mesa {root.table_id.table_number}" if root.table_id else "Barra",
            "total": root.amount_total,
            "lines": lines,
            "checks": rows,
            "next_label": (
                f"{root.table_id.table_number}{chr(65 + min(len(rows), 25))}"
                if root.table_id
                else f"Barra-{len(rows) + 1}"
            ),
        }

    @api.model
    def lr_split_apply(self, config_id, source_order_id, label, items):
        config = self._lr_split_config(config_id)
        self._lr_split_require_user()
        self._lr_split_require_enabled(config)
        source = self.env["pos.order"].browse(int(source_order_id or 0)).exists()
        if not source or source.config_id != config:
            raise UserError(self.env._("La cuenta origen no existe."))
        self._lr_split_validate(source, config)
        if not items:
            raise UserError(self.env._("Selecciona al menos un producto."))
        root = source.lr_split_root_id or source
        child = self.env["pos.order"].create(
            {
                "session_id": source.session_id.id,
                "config_id": config.id,
                "company_id": source.company_id.id,
                "user_id": source.user_id.id,
                "employee_id": source.employee_id.id,
                "pricelist_id": source.pricelist_id.id,
                "fiscal_position_id": source.fiscal_position_id.id,
                "table_id": source.table_id.id,
                "customer_count": 0,
                "amount_tax": 0,
                "amount_total": 0,
                "amount_paid": 0,
                "amount_return": 0,
                "state": "draft",
                "lr_split_root_id": root.id,
                "lr_split_parent_id": source.id,
                "lr_is_split_child": True,
                "lr_check_label": (label or "").strip() or f"{source.id}B",
            }
        )
        moved = 0
        for item in items:
            line = source.lines.filtered(lambda ln, item=item: ln.id == int(item.get("line_id", 0)))
            qty = float(item.get("qty") or 0)
            if not line or qty <= 0:
                continue
            qty = min(qty, line.qty)
            if qty <= 0:
                continue
            if qty >= line.qty:
                line.write({"order_id": child.id})
            else:
                remaining = line.qty - qty
                kds_values = {
                    field_name: line[field_name]
                    for field_name in (
                        "kds_state",
                        "kds_sent_at",
                        "kds_started_at",
                        "kds_ready_at",
                        "kds_done_at",
                    )
                }
                new_line = line.with_context(lr_skip_kds_print=True).copy(
                    {"order_id": child.id, "qty": qty, **kds_values}
                )
                new_line.write(new_line._compute_amount_line_all(qty))
                line.write({"qty": remaining, **line._compute_amount_line_all(remaining)})
            moved += qty
        if not moved:
            child.unlink()
            raise UserError(self.env._("No se movió ningún producto."))
        self._lr_split_recompute(source, child)
        self.env["lr.pos.operation"].log(
            "split_check",
            source_order_id=source.id,
            target_order_id=child.id,
            payload=child.lr_check_label or "",
            qty=moved,
        )
        return {"child_id": child.id, "child_uuid": child.uuid}

    @api.model
    def lr_split_open_check(self, config_id, order_uuid):
        config = self._lr_split_config(config_id)
        self._lr_split_require_manager()
        self._lr_split_require_enabled(config)
        order = self.env["pos.order"].search(
            [("uuid", "=", order_uuid), ("config_id", "=", config.id)], limit=1
        )
        if not order:
            raise UserError(self.env._("La cuenta no existe."))
        return {"id": order.id, "uuid": order.uuid, "label": order.lr_check_label or order.name}
