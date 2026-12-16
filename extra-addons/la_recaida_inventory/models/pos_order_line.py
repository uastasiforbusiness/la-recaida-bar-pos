import logging

from odoo import api, fields, models
from odoo.exceptions import AccessError

_logger = logging.getLogger(__name__)

# Sentinel privado imposible de reproducir vía JSON-RPC (solo tipos JSON
# básicos viajan por el contexto). Las llamadas internas del servidor lo
# pasan por identidad; un cliente que envíe `lr_skip_inventory_consume: true`
# recibe un bool, nunca este objeto.
_LR_SKIP_CONSUME = object()

# Campos técnicos de consumo: solo el servidor (vía sudo) puede escribirlos.
# Un cajero no debe poder fijar `lr_consumed_qty` a `qty` para evitar el
# descuento de ingredientes, ni alterar `lr_last_consume_event_id`.
_LR_TECHNICAL_FIELDS = (
    "lr_consumed_qty",
    "lr_last_consume_event_id",
)


class PosOrderLine(models.Model):
    _inherit = "pos.order.line"

    lr_consumed_qty = fields.Float(
        string="Consumido por receta",
        digits="Product Unit",
        copy=False,
        help="Unidades de esta línea cuyos ingredientes ya se descontaron.",
    )
    lr_consume_event_ids = fields.One2many(
        "lr.consume.event", "line_id", string="Eventos de consumo"
    )
    lr_last_consume_event_id = fields.Many2one(
        "lr.consume.event", string="Último evento", copy=False, ondelete="set null"
    )

    @api.model_create_multi
    def create(self, vals_list):
        # INV-1: rechazar inyección de campos técnicos de consumo desde RPC.
        # Los valores por defecto del contexto (`default_<field>`), `ir.default`
        # y `default_get` ya están resueltos en `vals` cuando llega aquí, por lo
        # que bastan con revisar las claves presentes.
        technical = set()
        for vals in vals_list:
            if isinstance(vals, dict):
                technical |= set(vals) & set(_LR_TECHNICAL_FIELDS)
        if technical and not getattr(self.env, "su", False):
            raise AccessError(
                self.env._(
                    "Los campos de consumo de receta solo pueden modificarse "
                    "internamente por el módulo de inventario."
                )
            )
        # `company_id` es un related almacenado que no siempre queda escrito
        # cuando la línea nace anidada en el `create` de la orden. Sin él, la
        # regla multi-compañía oculta la línea y un reintento de inventario no
        # puede releerla. Se fija explícitamente desde la orden.
        for vals in vals_list:
            if vals.get("company_id") or not vals.get("order_id"):
                continue
            order = self.env["pos.order"].browse(vals["order_id"])
            if order.exists() and order.company_id:
                vals["company_id"] = order.company_id.id
        return super().create(vals_list)

    # ------------------------------------------------------------------
    # Utilidades
    # ------------------------------------------------------------------
    def _lr_consume_config(self):
        self.ensure_one()
        config = self.order_id.config_id
        if not config or not config.lr_inventory_enabled:
            return self.env["pos.config"]
        return config

    def _lr_source_location(self, config):
        self.ensure_one()
        if self.kds_station == "bar":
            location = config.lr_bar_location_id
        elif self.kds_station == "kitchen":
            location = config.lr_kitchen_location_id
        else:
            location = self.env["stock.location"]
        # D5 permite mapear por estación; sin mapa se usa el origen del POS.
        return location or config.picking_type_id.default_location_src_id

    def _lr_consumption_location(self):
        return self.env.ref(
            "la_recaida_inventory.stock_location_consumption",
            raise_if_not_found=False,
        )

    def _lr_published_version(self):
        self.ensure_one()
        return self.env["lr.recipe"]._lr_published_version_for(
            self.product_id, self.order_id.company_id or self.env.company
        )

    def _lr_applied_events(self):
        self.ensure_one()
        return self.lr_consume_event_ids.filtered(
            lambda event: event.state == "applied"
            and event.kind in ("initial", "delta")
            and event.qty_signed > 0
        )

    # ------------------------------------------------------------------
    # Consumo
    # ------------------------------------------------------------------
    def _lr_consume_current_qty(self, reason="prep"):
        """Consume el delta entre la cantidad vendida y lo ya consumido.

        Positivo: descuenta ingredientes. Negativo: D6, registra merma
        proporcional sin devolver a stock. Nunca propaga el error.
        """
        for line in self:
            try:
                line._lr_consume_current_qty_one(reason)
            except Exception:
                _logger.exception(
                    "Inventario: fallo al consumir la línea %s (%s)",
                    line.id,
                    line.uuid,
                )
        return True

    def _lr_consume_current_qty_one(self, reason):
        self.ensure_one()
        config = self._lr_consume_config()
        if not config:
            return
        if reason == "prep" and not self.kds_station:
            return
        if self.order_id.is_refund or self.qty <= 0:
            # Un reembolso no repone ingredientes (I3): la línea de reembolso
            # nunca se prepara ni descuenta.
            return
        # Al preparar se exige la transición del KDS; al vender (paid/done)
        # la receta se consume aunque el KDS esté apagado. Una edición de
        # cantidad antes de preparar sigue sin descontar nada.
        if (
            reason != "sale"
            and self.kds_state not in ("preparing", "ready", "done")
            and not self.lr_consumed_qty
        ):
            return
        uom = self.product_id.uom_id
        delta = self.qty - self.lr_consumed_qty
        if uom.is_zero(delta):
            return
        events = self.env["lr.consume.event"]
        if delta > 0:
            version = self._lr_published_version()
            if not version:
                return
            source = self._lr_source_location(config)
            dest = self._lr_consumption_location()
            if not source or not dest:
                _logger.warning(
                    "Inventario: sin ubicación de origen/consumo para la línea %s",
                    self.id,
                )
                return
            kind = "initial" if uom.is_zero(self.lr_consumed_qty) else "delta"
            event = events._lr_register(
                self,
                kind,
                delta,
                version=version,
                location=source,
                location_dest=dest,
            )
            if event:
                event._lr_apply()
            return
        # Delta negativo: ya se consumió; se documenta la merma del delta.
        last = self.lr_last_consume_event_id
        if not last or last.state != "applied":
            applied = self._lr_applied_events().sorted("id", reverse=True)
            last = applied[:1]
        if not last:
            return
        event = events._lr_register(
            self,
            "delta",
            delta,
            version=last.recipe_version_id,
            snapshot=last.recipe_snapshot,
            location=last.location_id,
            location_dest=last.location_dest_id,
        )
        if event:
            event._lr_apply()

    def _lr_reverse_consumption(self):
        """Recall: devuelve ingredientes con movimientos compensatorios (D3)."""
        for line in self:
            try:
                line._lr_reverse_consumption_one()
            except Exception:
                _logger.exception(
                    "Inventario: fallo al revertir la línea %s (%s)",
                    line.id,
                    line.uuid,
                )
        return True

    def _lr_reverse_consumption_one(self):
        self.ensure_one()
        consumed = self.lr_consumed_qty
        applied = self._lr_applied_events()
        if consumed <= 0 and not applied:
            return
        pairs = []
        totals = {}
        for event in applied:
            for entry in event.recipe_snapshot or []:
                if entry.get("absolute"):
                    continue
                ingredient = self.env["product.product"].browse(entry.get("ingredient_id"))
                if not ingredient.exists():
                    continue
                uom = self.env["uom.uom"].browse(entry.get("stock_uom_id"))
                if not uom.exists():
                    uom = ingredient.uom_id
                qty = (entry.get("stock_qty") or 0.0) * event.qty_signed
                if uom.is_zero(qty):
                    continue
                key = (ingredient.id, uom.id, event.location_id.id)
                totals[key] = totals.get(key, 0.0) + qty
        for (ingredient_id, uom_id, location_id), qty in totals.items():
            pairs.append(
                (
                    self.env["product.product"].browse(ingredient_id),
                    qty,
                    self.env["uom.uom"].browse(uom_id),
                    location_id,
                )
            )
        if not pairs:
            # Sin movimientos que compensar: solo se corrige el contador.
            self.sudo().write({"lr_consumed_qty": 0.0})
            return
        source = self._lr_consumption_location()
        dest = self._lr_source_location(self.order_id.config_id)
        if not source or not dest:
            return
        event = self.env["lr.consume.event"]._lr_register(
            self,
            "reversal",
            -consumed,
            snapshot=self.env["lr.consume.event"]._lr_snapshot_absolute(pairs),
            location=source,
            location_dest=dest,
        )
        if event:
            event._lr_apply()

    def _lr_waste_cancelled(self):
        """Cancelación después de preparar: merma con las cantidades reales."""
        for line in self:
            try:
                line._lr_waste_cancelled_one()
            except Exception:
                _logger.exception(
                    "Inventario: fallo al registrar merma de la línea %s", line.id
                )
        return True

    def _lr_waste_cancelled_one(self):
        self.ensure_one()
        if self.lr_consumed_qty <= 0:
            return
        events = self.env["lr.consume.event"].sudo()
        if events.search_count(
            [("line_uuid", "=", self.uuid), ("kind", "=", "cancel_waste")]
        ):
            return
        applied = self._lr_applied_events()
        totals = {}
        for event in applied:
            for entry in event.recipe_snapshot or []:
                if entry.get("absolute"):
                    continue
                ingredient = self.env["product.product"].browse(entry.get("ingredient_id"))
                if not ingredient.exists():
                    continue
                uom = self.env["uom.uom"].browse(entry.get("stock_uom_id"))
                if not uom.exists():
                    uom = ingredient.uom_id
                qty = (entry.get("stock_qty") or 0.0) * event.qty_signed
                if uom.is_zero(qty):
                    continue
                key = (ingredient.id, uom.id, event.location_id.id)
                totals[key] = totals.get(key, 0.0) + qty
        pairs = [
            (
                self.env["product.product"].browse(ingredient_id),
                qty,
                self.env["uom.uom"].browse(uom_id),
                location_id,
            )
            for (ingredient_id, uom_id, location_id), qty in totals.items()
        ]
        if not pairs:
            return
        event = events._lr_register(
            self,
            "cancel_waste",
            -self.lr_consumed_qty,
            snapshot=events._lr_snapshot_absolute(pairs),
            location=applied[:1].location_id,
            location_dest=applied[:1].location_dest_id,
        )
        if event:
            event._lr_apply()

    # ------------------------------------------------------------------
    # Hooks del KDS y del POS
    # ------------------------------------------------------------------
    @api.private
    def kds_set_state(self, state):
        previous = {line.id: line.kds_state for line in self}
        result = super().kds_set_state(state)
        for line in self:
            try:
                if state == "preparing" and previous.get(line.id) != "preparing":
                    line._lr_consume_current_qty()
                elif state == "new" and previous.get(line.id) in ("preparing", "ready"):
                    line._lr_reverse_consumption()
            except Exception:  # nunca bloquea la transición del KDS (I13)
                _logger.exception(
                    "Inventario: el KDS siguió aunque falló la línea %s", line.id
                )
        return result

    def write(self, vals):
        skip = self.env.context.get("lr_skip_inventory_consume")
        # INV-1: campos técnicos solo por sudo o por el centinela interno.
        if isinstance(vals, dict):
            technical = set(vals) & set(_LR_TECHNICAL_FIELDS)
            if technical and not (
                getattr(self.env, "su", False) or skip is _LR_SKIP_CONSUME
            ):
                raise AccessError(
                    self.env._(
                        "Los campos de consumo de receta solo pueden modificarse "
                        "internamente por el módulo de inventario."
                    )
                )
        previous_qty = {line.id: line.qty for line in self} if "qty" in vals else {}
        result = super().write(vals)
        # INV-2: solo el servidor puede saltear el consumo mediante el sentinel
        # privado. Un cliente que envíe `lr_skip_inventory_consume: true` recibe
        # un bool, nunca este objeto, por lo que la comparación por identidad
        # es segura.
        if skip is _LR_SKIP_CONSUME:
            return result
        for line in self:
            try:
                if "qty" in vals and previous_qty.get(line.id) != line.qty:
                    line._lr_consume_current_qty()
                if vals.get("lr_kds_event") == "cancel":
                    line._lr_waste_cancelled()
            except Exception:
                _logger.exception(
                    "Inventario: fallo al procesar la escritura de la línea %s",
                    line.id,
                )
        return result

    def unlink(self):
        skip = self.env.context.get("lr_skip_inventory_consume")
        if skip is _LR_SKIP_CONSUME:
            return super().unlink()
        for line in self.filtered("lr_consumed_qty"):
            try:
                line._lr_waste_cancelled_one()
            except Exception:
                _logger.exception(
                    "Inventario: fallo al registrar merma antes de borrar %s",
                    line.id,
                )
        return super().unlink()
