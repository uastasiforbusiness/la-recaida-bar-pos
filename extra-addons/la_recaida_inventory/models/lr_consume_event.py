import logging

from odoo import Command, api, fields, models
from odoo.exceptions import UserError
from psycopg2 import IntegrityError

_logger = logging.getLogger(__name__)

CONSUMING_KINDS = ("initial", "delta")


class LrConsumeEvent(models.Model):
    _name = "lr.consume.event"
    _description = "Evento de consumo de ingredientes"
    _order = "id desc"

    name = fields.Char(required=True, copy=False, default="/")
    kind = fields.Selection(
        [
            ("initial", "Consumo inicial"),
            ("delta", "Delta de cantidad"),
            ("reversal", "Reversión (recall)"),
            ("cancel_waste", "Merma por cancelación"),
        ],
        required=True,
        index=True,
    )
    seq = fields.Integer(
        default=0,
        help="Secuencia por línea y tipo. La clave única evita duplicados.",
    )
    state = fields.Selection(
        [
            ("pending", "Pendiente"),
            ("applied", "Aplicado"),
            ("error", "Error"),
            ("reverted", "Revertido"),
        ],
        default="pending",
        required=True,
        index=True,
    )
    order_id = fields.Many2one("pos.order", ondelete="set null", index=True)
    line_id = fields.Many2one("pos.order.line", ondelete="set null", index=True)
    line_uuid = fields.Char(
        required=True,
        index=True,
        help="Uuid de la línea POS; sobrevive a la división de cuenta.",
    )
    station = fields.Selection(
        [("bar", "Barra"), ("kitchen", "Cocina")], index=True
    )
    location_id = fields.Many2one(
        "stock.location", string="Ubicación de origen", ondelete="restrict"
    )
    location_dest_id = fields.Many2one(
        "stock.location",
        string="Ubicación de consumo",
        ondelete="restrict",
        help="Ubicación virtual de producción a la que salen los ingredientes.",
    )
    qty_signed = fields.Float(
        string="Cantidad POS del evento",
        digits="Product Unit",
        help="Delta de unidades vendidas que cubre el evento, con signo.",
    )
    consumed_after = fields.Float(
        string="Consumido acumulado",
        digits="Product Unit",
        help="lr_consumed_qty de la línea después de aplicar el evento.",
    )
    recipe_id = fields.Many2one("lr.recipe", ondelete="set null")
    recipe_version_id = fields.Many2one("lr.recipe.version", ondelete="set null")
    recipe_snapshot = fields.Json(
        help="Ingredientes congelados al crear el evento; no cambia si la receta cambia."
    )
    move_ids = fields.One2many(
        "stock.move", "lr_consume_event_id", string="Movimientos de stock"
    )
    waste_ids = fields.One2many("lr.waste", "event_id", string="Mermas")
    attempts = fields.Integer(default=0, copy=False)
    last_error = fields.Text(copy=False)
    employee_id = fields.Many2one("hr.employee", ondelete="set null")
    user_id = fields.Many2one(
        "res.users", default=lambda self: self.env.user, required=True
    )
    session_id = fields.Many2one("pos.session", ondelete="set null")
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, index=True
    )
    active = fields.Boolean(default=True)

    _lr_line_kind_seq_uniq = models.Constraint(
        "UNIQUE (line_uuid, kind, seq)",
        "Ya existe un evento de consumo para esta línea, tipo y secuencia.",
    )
    _lr_qty_signed_required = models.Constraint(
        "CHECK (qty_signed IS NOT NULL)",
        "El evento de consumo necesita una cantidad.",
    )

    # ------------------------------------------------------------------
    # Construcción del evento
    # ------------------------------------------------------------------
    @api.model
    def _lr_snapshot_from_version(self, version):
        """Congela los ingredientes de una versión para una unidad vendida."""
        snapshot = []
        for line in version.line_ids:
            if line.is_modifier:
                # Los modificadores dependen de atributos capturados en la
                # línea; el piloto no los consume automáticamente para no
                # descontar ingredientes que el cliente no pidió.
                continue
            ingredient = line.ingredient_id
            stock_qty = line._lr_stock_qty(1.0)
            if ingredient.uom_id.is_zero(stock_qty):
                continue
            snapshot.append(
                {
                    "ingredient_id": ingredient.id,
                    "qty": line.qty,
                    "uom_id": line.uom_id.id,
                    "waste_pc": line.waste_pc,
                    "stock_uom_id": ingredient.uom_id.id,
                    "stock_qty": stock_qty,
                }
            )
        return snapshot

    @api.model
    def _lr_snapshot_absolute(self, pairs):
        """Snapshot con cantidades absolutas ya consumidas.

        `pairs` es una lista de (ingrediente, cantidad en unidad de stock,
        ubicación de origen). Se usa para revertir o para registrar la merma
        de una cancelación con las cantidades reales, no con la receta actual.
        """
        snapshot = []
        for ingredient, qty, uom, location in pairs:
            if not qty or ingredient.uom_id.is_zero(qty):
                continue
            location_id = location.id if hasattr(location, "id") else location
            snapshot.append(
                {
                    "absolute": True,
                    "ingredient_id": ingredient.id,
                    "stock_uom_id": uom.id,
                    "stock_qty": qty,
                    "location_id": location_id or False,
                }
            )
        return snapshot

    @api.model
    def _lr_next_seq(self, line_uuid, kind):
        # La secuencia cuenta los eventos históricos de la línea (incluidos
        # los archivados): un recall deja el evento previo en `reverted` y al
        # volver a preparar se necesita una secuencia nueva sin chocar con la
        # restricción única. Un reintento concurrente calcula el mismo número
        # y el `IntegrityError` lo resuelve con el evento ya existente.
        return self.sudo().with_context(active_test=False).search_count(
            [("line_uuid", "=", line_uuid), ("kind", "=", kind)]
        )

    @api.model
    def _lr_register(
        self,
        line,
        kind,
        qty_signed,
        version=None,
        snapshot=None,
        seq=None,
        location=None,
        location_dest=None,
    ):
        """Crea (o recupera) el evento idempotente de una línea POS."""
        line.ensure_one()
        line_uuid = line.uuid
        if snapshot is None:
            snapshot = self._lr_snapshot_from_version(version) if version else []
        if seq is None:
            seq = self._lr_next_seq(line_uuid, kind)
        domain = [("line_uuid", "=", line_uuid), ("kind", "=", kind), ("seq", "=", seq)]
        existing = self.sudo().search(domain, limit=1)
        if existing:
            # Reintento de la misma transición: se reutiliza el evento.
            return existing
        config = line.order_id.config_id
        vals = {
            "name": self.env["ir.sequence"].sudo().next_by_code("lr.consume.event")
            or "/",
            "kind": kind,
            "seq": seq,
            "line_uuid": line_uuid,
            "order_id": line.order_id.id,
            "line_id": line.id,
            "station": line.kds_station,
            "location_id": location.id if location else False,
            "location_dest_id": location_dest.id if location_dest else False,
            "qty_signed": qty_signed,
            "recipe_id": version.recipe_id.id if version else False,
            "recipe_version_id": version.id if version else False,
            "recipe_snapshot": snapshot,
            "employee_id": line.order_id.employee_id.id or False,
            "user_id": self.env.user.id,
            "session_id": line.order_id.session_id.id or False,
            "company_id": config.company_id.id or self.env.company.id,
        }
        try:
            with self.env.cr.savepoint():
                return self.sudo().create(vals)
        except IntegrityError:
            # Otra tablet registró el mismo evento: se reutiliza el existente
            # en lugar de duplicar el consumo.
            return self.sudo().search(domain, limit=1)

    # ------------------------------------------------------------------
    # Aplicación
    # ------------------------------------------------------------------
    def _lr_apply(self):
        """Aplica los movimientos pendientes; nunca propaga el error al KDS."""
        for event in self:
            if event.state in ("applied", "reverted"):
                continue
            locked = event.try_lock_for_update()
            if not locked:
                # Otra petición lo está aplicando; el reintento lo verá applied.
                continue
            locked.invalidate_recordset()
            if locked.state in ("applied", "reverted"):
                continue
            try:
                with self.env.cr.savepoint():
                    moves = locked._lr_build_stock_moves()
                    locked._lr_apply_side_effects(moves)
                locked.write(
                    {
                        "state": "applied",
                        "attempts": locked.attempts + 1,
                        "last_error": False,
                    }
                )
            except Exception as error:  # el KDS y el cobro no se bloquean
                locked.write(
                    {
                        "state": "error",
                        "attempts": locked.attempts + 1,
                        "last_error": str(error)[:2000],
                    }
                )
                _logger.warning(
                    "Inventario: evento %s de la línea %s quedó en error: %s",
                    locked.id,
                    locked.line_uuid,
                    error,
                )
        return self.mapped("state")

    def _lr_snapshot_pairs(self):
        """(ingrediente, cantidad en unidad de stock) del evento."""
        self.ensure_one()
        pairs = []
        for entry in self.recipe_snapshot or []:
            product = self.env["product.product"].browse(entry.get("ingredient_id"))
            if not product.exists():
                continue
            uom = self.env["uom.uom"].browse(entry.get("stock_uom_id"))
            if not uom.exists():
                uom = product.uom_id
            if entry.get("absolute"):
                qty = entry.get("stock_qty") or 0.0
            else:
                qty = (entry.get("stock_qty") or 0.0) * abs(self.qty_signed)
            if uom.is_zero(qty):
                continue
            pairs.append((product, qty, uom, entry.get("location_id")))
        return pairs

    def _lr_build_stock_moves(self):
        """Un movimiento nativo por ingrediente, en una sola transacción."""
        self.ensure_one()
        pairs = self._lr_snapshot_pairs()
        if not pairs:
            return self.env["stock.move"]
        if self.kind == "cancel_waste":
            # El stock ya salió al consumir: la merma solo se documenta.
            self._lr_create_wastes(reason="cancel_after_prep", pairs=pairs)
            return self.env["stock.move"]
        if self.kind == "delta" and self.qty_signed < 0:
            # D6: no se devuelve a stock; se registra merma proporcional.
            self._lr_create_wastes(reason="prep", pairs=pairs)
            return self.env["stock.move"]
        if self.kind == "reversal":
            return self._lr_create_moves(
                pairs,
                source=self.location_id,
                dest_by_pair=True,
            )
        return self._lr_create_moves(
            pairs,
            source=self.location_id,
            dest=self.location_dest_id,
        )

    def _lr_create_moves(self, pairs, source, dest=None, dest_by_pair=False):
        self.ensure_one()
        location = source
        if not location:
            raise UserError(self.env._("El evento no tiene ubicación de origen."))
        vals_list = []
        for ingredient, qty, uom, entry_location in pairs:
            dest_location = (
                self.env["stock.location"].browse(entry_location)
                if dest_by_pair and entry_location
                else dest
            )
            if not dest_location:
                raise UserError(
                    self.env._("El evento no tiene ubicación de destino.")
                )
            vals_list.append(
                {
                    "product_id": ingredient.id,
                    "product_uom_qty": qty,
                    "uom_id": uom.id,
                    "location_id": location.id,
                    "location_dest_id": dest_location.id,
                    "company_id": self.company_id.id,
                    "origin": self.name,
                    "state": "confirmed",
                    "picked": True,
                    "lr_consume_event_id": self.id,
                    "move_line_ids": [
                        Command.create(
                            {
                                "product_id": ingredient.id,
                                "uom_id": uom.id,
                                "quantity": qty,
                                "picked": True,
                                "location_id": location.id,
                                "location_dest_id": dest_location.id,
                                "company_id": self.company_id.id,
                            }
                        )
                    ],
                }
            )
        if not vals_list:
            return self.env["stock.move"]
        moves = self.env["stock.move"].sudo().create(vals_list)
        moves._action_done()
        return moves

    def _lr_create_wastes(self, reason, pairs):
        self.ensure_one()
        waste_model = self.env["lr.waste"].sudo()
        for ingredient, qty, uom, entry_location in pairs:
            location = self.env["stock.location"].browse(entry_location) if entry_location else self.location_id
            if not location:
                continue
            waste_model.create(
                {
                    "product_id": ingredient.id,
                    "qty": qty,
                    "uom_id": uom.id,
                    "location_id": location.id,
                    "reason": reason,
                    "order_id": self.order_id.id,
                    "line_uuid": self.line_uuid,
                    "event_id": self.id,
                    "employee_id": self.employee_id.id or False,
                    "user_id": self.env.user.id,
                    "company_id": self.company_id.id,
                    "source": "consume",
                }
            )

    def _lr_apply_side_effects(self, moves):
        self.ensure_one()
        line = self.line_id
        if self.kind == "reversal":
            if line:
                line.sudo().write({"lr_consumed_qty": 0.0})
            self._lr_mark_reverted()
        elif self.kind == "cancel_waste":
            # La línea cancelada conserva su consumo: el stock ya salió y la
            # merma quedó documentada. No se puede volver a consumir.
            pass
        elif line:
            new_consumed = max(line.lr_consumed_qty + self.qty_signed, 0.0)
            line.sudo().write(
                {
                    "lr_consumed_qty": new_consumed,
                    "lr_last_consume_event_id": self.id,
                }
            )
            self.consumed_after = new_consumed
            # El write se hace en un entorno `sudo`; forzar el flush de ese
            # entorno garantiza que `lr_consumed_qty` quede en la base antes
            # de que otro entorno relea la línea o el evento se marque applied.
            line.sudo().flush_recordset()
            self._lr_refresh_86()
        if moves:
            _logger.info(
                "Inventario: evento %s aplicó %s movimientos para %s",
                self.name,
                len(moves),
                self.line_uuid,
            )

    def _lr_mark_reverted(self):
        originals = self.sudo().search(
            [
                ("line_uuid", "=", self.line_uuid),
                ("state", "=", "applied"),
                ("kind", "in", CONSUMING_KINDS),
            ]
        )
        originals.write({"state": "reverted"})

    def _lr_refresh_86(self):
        self.ensure_one()
        config = self.order_id.config_id
        if not config or not config.lr_auto_86:
            return
        templates = self.env["product.product"].browse(
            [entry.get("ingredient_id") for entry in (self.recipe_snapshot or [])]
        ).product_tmpl_id
        if templates:
            config._lr_recompute_86(templates)

    def action_retry(self):
        # INV-6: verificar acceso de escritura antes de reaplicar eventos.
        self.check_access("write")
        self.filtered(lambda event: event.state in ("pending", "error"))._lr_apply()
        return True

    @api.model
    def _lr_cron_retry(self, limit=50):
        """Reintenta eventos pendientes o en error sin bloquear nada."""
        events = self.search(
            [("state", "in", ("pending", "error"))], order="id asc", limit=limit
        )
        events._lr_apply()
        return True

    @api.model
    def _lr_cron_archive(self, days=180):
        """Archiva eventos aplicados viejos; nunca borra movimientos."""
        limit = fields.Datetime.subtract(fields.Datetime.now(), days=days)
        old = self.search(
            [("state", "in", ("applied", "reverted")), ("create_date", "<", limit)]
        )
        old.write({"active": False})
        return True
