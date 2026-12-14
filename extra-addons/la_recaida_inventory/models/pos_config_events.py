import logging

from odoo import api, models
from odoo.exceptions import AccessError, UserError

from .pos_order_line import _LR_SKIP_CONSUME  # noqa: F401  (sentinel de servidor)

_logger = logging.getLogger(__name__)


class PosConfig(models.Model):
    _inherit = "pos.config"

    # ------------------------------------------------------------------
    # Reintento de eventos
    # ------------------------------------------------------------------
    @api.model
    def lr_event_retry(self, config_id, event_id):
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
        try:
            event_id = int(event_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("El evento no es válido."))
        event = self.env["lr.consume.event"].sudo().browse(event_id).exists()
        if not event:
            raise UserError(self.env._("El evento no existe."))
        if event.company_id != config.company_id:
            raise AccessError(self.env._("El evento no pertenece a la compañía."))
        if event.state not in ("pending", "error"):
            raise UserError(self.env._("Solo se reintentan eventos pendientes o en error."))
        event._lr_apply()
        return event.state

    # ------------------------------------------------------------------
    # División de cuenta
    # ------------------------------------------------------------------
    @api.model
    def lr_split_apply(self, config_id, source_order_id, label, items, operation_uuid=None):
        source = self.env["pos.order"]
        try:
            source = self.env["pos.order"].browse(int(source_order_id)).exists()
        except (TypeError, ValueError):
            source = self.env["pos.order"]
        before = {
            line.id: (line.qty, line.lr_consumed_qty) for line in source.lines
        }
        context_self = self.with_context(lr_skip_inventory_consume=_LR_SKIP_CONSUME)
        result = super(PosConfig, context_self).lr_split_apply(
            config_id, source_order_id, label, items, operation_uuid
        )
        if not isinstance(result, dict) or result.get("replayed"):
            return result
        child = (
            self.env["pos.order"].browse(result.get("child_id") or 0).exists()
            if result.get("child_id")
            else self.env["pos.order"]
        )
        if not child:
            return result
        self._lr_split_rebalance_consumption(before, items, child)
        return result

    def _lr_split_rebalance_consumption(self, before, items, child):
        """Reparte lo consumido entre la línea original y la copia hija.

        El split parcial reduce `qty` de la original y copia la línea con un
        uuid nuevo. Sin este rebalanceo, la reducción se leería como un delta
        negativo y generaría una merma falsa (T10).
        """
        if not isinstance(items, (list, tuple)):
            return
        line_model = self.env["pos.order.line"]
        used = set()
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                line_id = int(item.get("line_id") or 0)
                moved_qty = float(item.get("qty") or 0.0)
            except (TypeError, ValueError):
                continue
            source_line = line_model.browse(line_id).exists()
            if not source_line:
                continue
            if source_line.order_id == child:
                # Split total: la línea se movió con su consumo intacto.
                continue
            qty_before, consumed_before = before.get(line_id, (0.0, 0.0))
            moved_qty = min(moved_qty, qty_before)
            if moved_qty <= 0 or consumed_before <= 0:
                continue
            target = child.lines.filtered(
                lambda line, source_line=source_line, moved_qty=moved_qty: line.id
                not in used
                and line.product_id == source_line.product_id
                and line.lr_consumed_qty == 0
                and abs(line.qty - moved_qty) < 1e-6
            )[:1]
            if not target:
                _logger.warning(
                    "Inventario: no se encontró la copia del split para la línea %s",
                    line_id,
                )
                continue
            moved_consumed = min(moved_qty, consumed_before)
            consume_ctx = {"lr_skip_inventory_consume": _LR_SKIP_CONSUME}
            target.with_context(**consume_ctx).write(
                {"lr_consumed_qty": moved_consumed}
            )
            source_line.with_context(**consume_ctx).write(
                {"lr_consumed_qty": max(consumed_before - moved_consumed, 0.0)}
            )
            used.add(target.id)
            self.env["lr.pos.operation"].log(
                "inventory_split_rebalance",
                source_order_id=child.lr_split_parent_id.id or child.id,
                target_order_id=child.id,
                qty=moved_consumed,
            )
