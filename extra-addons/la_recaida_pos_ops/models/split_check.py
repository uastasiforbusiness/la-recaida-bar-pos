import math
import time

from odoo import api, fields, models
from odoo.exceptions import AccessError, LockError, UserError

from odoo.addons.la_recaida_employees.contracts import lr_capacity_context
from odoo.addons.la_recaida_kds.contracts import lr_kds_context

SPLIT_LOCK_RETRIES = 8
SPLIT_LOCK_DELAY = 0.05


class PosConfig(models.Model):
    _inherit = "pos.config"

    lr_split_enabled = fields.Boolean(string="Split check habilitado", default=False)

    def _lr_split_int(self, value, description):
        if isinstance(value, bool) or value is None:
            raise UserError(self.env._("El valor de %s no es válido.", description))
        try:
            number = float(value)
            result = int(number)
        except (TypeError, ValueError, OverflowError):
            raise UserError(self.env._("El valor de %s no es válido.", description)) from None
        if not math.isfinite(number) or number != result:
            raise UserError(self.env._("El valor de %s no es válido.", description))
        return result

    def _lr_split_id(self, value, description):
        result = self._lr_split_int(value, description)
        if result <= 0:
            raise UserError(self.env._("El valor de %s no es válido.", description))
        return result

    def _lr_split_uuid(self, value):
        if not isinstance(value, str) or not value.strip() or len(value) > 256:
            raise UserError(self.env._("El identificador de la cuenta no es válido."))
        return value.strip()

    def _lr_split_operation_uuid(self, value):
        if value is None:
            return ""
        if not isinstance(value, str) or not value.strip() or len(value) > 256:
            raise UserError(self.env._("El identificador de la operación no es válido."))
        return value.strip()

    def _lr_operation_replay(self, operation_type, operation_uuid):
        if not operation_uuid:
            return self.env["lr.pos.operation"]
        return (
            self.env["lr.pos.operation"]
            .sudo()
            .search(
                [
                    ("operation_type", "=", operation_type),
                    ("payload", "=", operation_uuid),
                ],
                limit=1,
                order="id asc",
            )
        )

    def _lr_split_replay(self, operation_uuid):
        op = self._lr_operation_replay("split_check", operation_uuid)
        if not op:
            return False
        child = op.target_order_id
        if child and child.exists() and child.lr_is_split_child:
            return {
                "child_id": child.id,
                "child_uuid": child.uuid,
                "replayed": True,
            }
        return False

    def _lr_combine_replay(self, config, operation_uuid):
        op = self._lr_operation_replay("combine_check", operation_uuid)
        if not op:
            return False
        source = op.source_order_id
        target = op.target_order_id
        if (
            not source
            or not target
            or source.config_id != config
            or target.config_id != config
        ):
            return False
        return {
            "source": source.id,
            "target": target.id,
            "moved": int(op.qty or 0),
            "replayed": True,
        }

    def _lr_undo_replay(self, config, root, operation_uuid):
        op = self._lr_operation_replay("undo_split", operation_uuid)
        if not op:
            return False
        if op.target_order_id != root or root.config_id != config:
            return False
        children = self.env["pos.order"].search(
            [("lr_split_root_id", "=", root.id), ("state", "=", "cancel")]
        )
        return {
            "root": root.id,
            "moved": int(op.qty or 0),
            "children": children.ids,
            "replayed": True,
        }

    def _lr_lock_order(self, order):
        """Serializa operaciones sobre la misma cuenta origen.

        Sin el lock, dos requests leen las lineas antes de moverlas y ambos
        crean una hija con la misma cantidad. Se usa el bloqueo ORM de Odoo
        20 (`lock_for_update`) con reintentos cortos; si sigue ocupada se
        devuelve un error claro en lugar de SQL directo.
        """
        for attempt in range(SPLIT_LOCK_RETRIES):
            try:
                order.lock_for_update()
                order.invalidate_recordset()
                return
            except LockError:
                if attempt + 1 >= SPLIT_LOCK_RETRIES:
                    raise UserError(
                        self.env._(
                            "La cuenta está siendo modificada por otra operación. "
                            "Intenta de nuevo."
                        )
                    ) from None
                time.sleep(SPLIT_LOCK_DELAY)

    def _lr_lock_orders(self, *orders):
        """Bloquea varias cuentas en orden de id para evitar deadlocks."""
        unique_orders = self.env["pos.order"]
        for order in orders:
            if order and order not in unique_orders:
                unique_orders |= order
        for order in unique_orders.sorted(key=lambda record: record.id):
            self._lr_lock_order(order)

    def _lr_split_label(self, label, source):
        if label is not None and not isinstance(label, str):
            raise UserError(self.env._("El nombre de la cuenta no es válido."))
        return (label or "").strip() or f"{source.id}B"

    def _lr_split_qty(self, value):
        if isinstance(value, bool) or value is None:
            raise UserError(self.env._("La cantidad no es válida."))
        try:
            qty = float(value)
        except (TypeError, ValueError, OverflowError):
            raise UserError(self.env._("La cantidad no es válida.")) from None
        if not math.isfinite(qty):
            raise UserError(self.env._("La cantidad no es válida."))
        return qty

    def _lr_split_config(self, config_id):
        config_id = self._lr_split_id(config_id, "el punto de venta")
        config = self.browse(config_id).exists()
        if not config or not config.has_access("read"):
            raise UserError(self.env._("El punto de venta no es válido."))
        return config

    def _lr_split_manager(self):
        return self.env.user.lr_is_pos_manager()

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
        operation_uuid = self._lr_split_operation_uuid(operation_uuid)
        source = self.env["pos.order"].browse(
            self._lr_split_id(source_order_id, "la cuenta origen")
        ).exists()
        target = self.env["pos.order"].browse(
            self._lr_split_id(target_order_id, "la cuenta destino")
        ).exists()
        if not source or not target or source == target:
            raise UserError(self.env._("Selecciona dos cuentas distintas."))
        replay = self._lr_combine_replay(config, operation_uuid)
        if replay:
            return replay
        self._lr_lock_orders(source, target)
        # Otro request pudo completar la misma operación mientras esperaba
        # el lock: se devuelve su resultado en vez de repetir el movimiento.
        replay = self._lr_combine_replay(config, operation_uuid)
        if replay:
            return replay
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
        moved = len(lines)
        # Operación estructural ya autorizada por encargado: no debe chocar
        # con los guards de capacidad de employees (B1).
        lines.with_context(**lr_capacity_context()).write(
            {"order_id": target.id}
        )
        source.with_context(
            **lr_capacity_context(), **lr_kds_context()
        ).write({"state": "cancel"})
        self._lr_split_recompute(source, target)
        self.env["lr.pos.operation"].log(
            "combine_check",
            source_order_id=source.id,
            target_order_id=target.id,
            payload=operation_uuid or "",
            qty=float(moved),
        )
        return {"source": source.id, "target": target.id, "moved": moved}

    @api.model
    def lr_checks_undo(self, config_id, root_order_id, operation_uuid=None):
        config = self._lr_split_config(config_id)
        self._lr_split_require_manager()
        self._lr_split_require_enabled(config)
        operation_uuid = self._lr_split_operation_uuid(operation_uuid)
        root = self.env["pos.order"].browse(
            self._lr_split_id(root_order_id, "la cuenta raíz")
        ).exists()
        if not root or root.config_id != config:
            raise UserError(self.env._("La cuenta raíz no existe."))
        replay = self._lr_undo_replay(config, root, operation_uuid)
        if replay:
            return replay
        self._lr_lock_order(root)
        children = self.env["pos.order"].search(
            [("lr_split_root_id", "=", root.id), ("state", "!=", "cancel")]
        )
        self._lr_lock_orders(*children)
        # Otro request pudo completar el mismo deshacer mientras esperaba
        # el lock: se devuelve su resultado en vez de repetir el movimiento.
        replay = self._lr_undo_replay(config, root, operation_uuid)
        if replay:
            return replay
        self._lr_split_validate(root, config)
        if root.lr_is_split_child:
            raise UserError(self.env._("Selecciona la cuenta raíz, no una cuenta hija."))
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
                lines.with_context(**lr_capacity_context()).write(
                    {"order_id": root.id}
                )
                moved += len(lines)
            child.with_context(
                **lr_capacity_context(), **lr_kds_context()
            ).write({"state": "cancel"})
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
        order_uuid = self._lr_split_uuid(order_uuid)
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
    def lr_split_apply(self, config_id, source_order_id, label, items, operation_uuid=None):
        config = self._lr_split_config(config_id)
        self._lr_split_require_user()
        self._lr_split_require_enabled(config)
        operation_uuid = self._lr_split_operation_uuid(operation_uuid)
        replay = self._lr_split_replay(operation_uuid)
        if replay:
            return replay
        source = self.env["pos.order"].browse(
            self._lr_split_id(source_order_id, "la cuenta origen")
        ).exists()
        if not source or source.config_id != config:
            raise UserError(self.env._("La cuenta origen no existe."))
        self._lr_lock_order(source)
        # Otro request pudo completar la misma operación mientras esperaba
        # el lock: se devuelve su resultado en vez de dividir otra vez.
        replay = self._lr_split_replay(operation_uuid)
        if replay:
            return replay
        self._lr_split_validate(source, config)
        if not isinstance(items, (list, tuple)) or not items:
            raise UserError(self.env._("Selecciona al menos un producto."))
        items = list(items)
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
                "lr_check_label": self._lr_split_label(label, source),
            }
        )
        moved = 0
        for item in items:
            if not isinstance(item, dict):
                raise UserError(self.env._("Los productos seleccionados no son válidos."))
            line_id = self._lr_split_id(item.get("line_id") or 0, "la línea")
            raw_qty = item.get("qty")
            qty = self._lr_split_qty(0 if raw_qty is None else raw_qty)
            line = source.lines.filtered(lambda ln, line_id=line_id: ln.id == line_id)
            if not line or qty <= 0:
                continue
            qty = min(qty, line.qty)
            if qty <= 0:
                continue
            skip = lr_capacity_context()
            if qty >= line.qty:
                line.with_context(**skip).write({"order_id": child.id})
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
                        "lr_kds_event",
                        "lr_kds_confirmed_at",
                    )
                }
                if line.kds_sent_at or line.kds_state in ("preparing", "ready"):
                    # La copia reparte una comanda ya enviada, no crea otra
                    # tarea. Queda inactiva sin fabricar una entrega que la
                    # estación todavía no ha confirmado en la línea original.
                    kds_values["kds_state"] = "done"
                new_line = line.with_context(
                    lr_skip_kds_print=True,
                    **lr_kds_context(),
                    **skip,
                ).copy({"order_id": child.id, "qty": qty, **kds_values})
                new_line.with_context(**skip).write(
                    new_line._compute_amount_line_all(qty)
                )
                line.with_context(**skip).write(
                    {"qty": remaining, **line._compute_amount_line_all(remaining)}
                )
            moved += qty
        if not moved:
            child.with_context(**lr_capacity_context()).unlink()
            raise UserError(self.env._("No se movió ningún producto."))
        self._lr_split_recompute(source, child)
        self.env["lr.pos.operation"].log(
            "split_check",
            source_order_id=source.id,
            target_order_id=child.id,
            payload=operation_uuid or child.lr_check_label or "",
            qty=moved,
        )
        return {"child_id": child.id, "child_uuid": child.uuid, "operation_uuid": operation_uuid}

    @api.model
    def lr_split_open_check(self, config_id, order_uuid):
        config = self._lr_split_config(config_id)
        self._lr_split_require_manager()
        self._lr_split_require_enabled(config)
        order_uuid = self._lr_split_uuid(order_uuid)
        order = self.env["pos.order"].search(
            [("uuid", "=", order_uuid), ("config_id", "=", config.id)], limit=1
        )
        if not order:
            raise UserError(self.env._("La cuenta no existe."))
        return {"id": order.id, "uuid": order.uuid, "label": order.lr_check_label or order.name}
