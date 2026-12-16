import time

from odoo import api, fields, models
from odoo.exceptions import AccessError, LockError, UserError

TABLE_LOCK_RETRIES = 8
TABLE_LOCK_DELAY = 0.05

LR_TABLE_STATES = [
    ("check_requested", "Cuenta pedida"),
    ("cleaning", "Por limpiar"),
    ("blocked", "Bloqueada"),
    ("abandoned", "Se fue sin pagar"),
]

LR_TABLE_STATE_OPERATIONS = {
    "check_requested": "table_check_requested",
    "cleaning": "table_cleaning",
    "blocked": "table_blocked",
    "abandoned": "table_abandoned",
}


class RestaurantTable(models.Model):
    _inherit = "restaurant.table"

    lr_floor_state = fields.Selection(
        LR_TABLE_STATES, string="Estado de sala", index=True, copy=False
    )
    lr_floor_state_since = fields.Datetime(copy=False)
    lr_floor_state_user_id = fields.Many2one("res.users", copy=False)
    lr_floor_state_note = fields.Char(string="Motivo", copy=False)
    lr_attention_min = fields.Integer(
        string="Minutos de atencion",
        default=45,
        help="Minutos desde la apertura de la cuenta a partir de los cuales la "
        "mesa se marca como demorada en el plano.",
    )

    def _lr_clear_floor_state(self, payload_suffix=""):
        for table in self:
            if not table.lr_floor_state:
                continue
            table.sudo().write(
                {
                    "lr_floor_state": False,
                    "lr_floor_state_since": False,
                    "lr_floor_state_user_id": False,
                    "lr_floor_state_note": False,
                }
            )
            payload = f"Mesa {table.table_number}{payload_suffix}"
            self.env["lr.pos.operation"].log(
                "table_state_clear", table_id=table.id, payload=payload
            )

    def _lr_clear_check_requested(self):
        """La cuenta pedida deja de aplicar cuando la mesa ya no tiene cuentas
        abiertas (cobrada o cancelada)."""
        for table in self:
            if table.lr_floor_state != "check_requested":
                continue
            if self.env["pos.order"].search_count(
                [("table_id", "=", table.id), ("state", "=", "draft")]
            ):
                continue
            table._lr_clear_floor_state(" · cobrada")

    @api.model
    def _load_pos_data_fields(self, config):
        fields_list = super()._load_pos_data_fields(config)
        return fields_list + [
            "lr_floor_state",
            "lr_floor_state_since",
            "lr_floor_state_note",
            "lr_attention_min",
        ]


class PosConfig(models.Model):
    _inherit = "pos.config"

    lr_can_manage_tables = fields.Boolean(compute="_compute_lr_can_manage_tables")

    def _compute_lr_can_manage_tables(self):
        can_manage = self._lr_reservation_manager()
        for config in self:
            config.lr_can_manage_tables = can_manage

    @api.model
    def _load_pos_data_fields(self, config):
        fields_list = super()._load_pos_data_fields(config)
        # pos.config no declara lista de campos: la lista vacía significa
        # "todos" y pos.load.mixin lee con read(fields). Si la rellenamos con
        # un solo campo, el core pierde sus claves (use_pricelist, ...) y el
        # POS no arranca. Con lista vacía lr_can_manage_tables ya viaja.
        if not fields_list:
            return fields_list
        return fields_list + ["lr_can_manage_tables"]

    @api.model
    def _lr_lock_table(self, table):
        """Serializa cambios de estado de una mesa y falla claro si sigue ocupada."""
        for attempt in range(TABLE_LOCK_RETRIES):
            try:
                table.lock_for_update()
                table.invalidate_recordset(
                    [
                        "lr_floor_state",
                        "lr_floor_state_since",
                        "lr_floor_state_user_id",
                        "lr_floor_state_note",
                        "active",
                        "floor_id",
                    ]
                )
                return
            except LockError:
                if attempt + 1 >= TABLE_LOCK_RETRIES:
                    raise UserError(
                        self.env._(
                            "La mesa está siendo modificada por otra operación. Intenta de nuevo."
                        )
                    ) from None
                time.sleep(TABLE_LOCK_DELAY)

    @api.model
    def lr_table_mark_abandoned(self, config_id, table_id, reason=False):
        """Cierra las cuentas de una mesa que se fue sin pagar.

        No borra nada: marca cada cuenta como abandonada, la cancela (para
        liberar la mesa y avisar a cocina) y deja la mesa en azul hasta que
        alguien la libere. Todo queda en lr.pos.operation.
        """
        config = self._lr_reservation_config(config_id)
        table_id = self._lr_reservation_id(table_id, "la mesa")
        table = self.env["restaurant.table"].browse(table_id).exists()
        if (
            not table
            or not table.active
            or not table.floor_id.active
            or table.floor_id not in config.floor_ids
        ):
            raise UserError(self.env._("La mesa no pertenece a este POS."))
        if not self._lr_reservation_manager():
            raise AccessError(
                self.env._(
                    "Necesitas permisos de encargado para cerrar una cuenta "
                    "como abandonada."
                )
            )
        self._lr_lock_table(table)
        orders = self.env["pos.order"].search(
            [("table_id", "=", table.id), ("state", "=", "draft")]
        )
        if not orders:
            if table.lr_floor_state == "abandoned":
                # Reintento o doble clic tras el primer abandono: ya no hay
                # cuentas que cancelar y no se duplica la operación.
                return True
            raise UserError(self.env._("La mesa no tiene cuentas abiertas."))
        note = (reason or "").strip() or "Se fue sin pagar"
        for order in orders:
            order.write(
                {
                    "lr_abandoned": True,
                    "lr_abandon_reason": note,
                    "state": "cancel",
                }
            )
            self.env["lr.pos.operation"].log(
                "table_abandoned",
                table_id=table.id,
                source_order_id=order.id,
                reason=note,
                payload=f"Mesa {table.table_number} · {note}",
            )
        table.sudo().write(
            {
                "lr_floor_state": "abandoned",
                "lr_floor_state_since": fields.Datetime.now(),
                "lr_floor_state_user_id": self.env.user.id,
                "lr_floor_state_note": note,
            }
        )
        return True

    @api.model
    def lr_log_table_transfer(self, config_id, source_table_id, dest_table_id, source_order_uuid=False):
        """Deja traza cuando el core transfiere una cuenta a otra mesa ocupada.

        El movimiento directo a mesa vacía lo registra `pos.order.write` al
        cambiar `table_id`; el merge lo hace el POS y avisa por aquí. Nunca
        bloquea la transferencia: el cliente ignora el error del RPC.
        """
        config = self._lr_reservation_config(config_id)
        if not (
            self.env.user.has_group("point_of_sale.group_pos_user")
            or self.env.user.lr_is_pos_manager()
        ):
            raise AccessError(self.env._("No tienes acceso al punto de venta."))
        source_id = self._lr_reservation_id(source_table_id, "la mesa origen")
        dest_id = self._lr_reservation_id(dest_table_id, "la mesa destino")
        if source_id == dest_id:
            return True
        Table = self.env["restaurant.table"]
        source = Table.browse(source_id).exists()
        dest = Table.browse(dest_id).exists()
        for table in (source, dest):
            if (
                not table
                or not table.active
                or not table.floor_id.active
                or table.floor_id not in config.floor_ids
            ):
                raise UserError(self.env._("La mesa no pertenece a este POS."))
        order = self.env["pos.order"]
        if isinstance(source_order_uuid, str) and source_order_uuid:
            order = order.search(
                [
                    ("uuid", "=", source_order_uuid),
                    ("config_id", "=", config.id),
                ],
                limit=1,
            )
        self.env["lr.pos.operation"].log(
            "transfer_table",
            source_order_id=order.id if order else False,
            table_id=dest.id,
            payload=f"Mesa {source.table_number} -> Mesa {dest.table_number}",
        )
        return True

    @api.model
    def lr_table_set_state(self, config_id, table_id, state, reason=False):
        config = self._lr_reservation_config(config_id)
        table_id = self._lr_reservation_id(table_id, "la mesa")
        table = self.env["restaurant.table"].browse(table_id).exists()
        if (
            not table
            or not table.active
            or not table.floor_id.active
            or table.floor_id not in config.floor_ids
        ):
            raise UserError(self.env._("La mesa no pertenece a este POS."))
        self._lr_lock_table(table)
        if (
            not table.active
            or not table.floor_id.active
            or table.floor_id not in config.floor_ids
        ):
            raise UserError(self.env._("La mesa no pertenece a este POS."))
        if state in (False, None, ""):
            state = False
        if state and state not in dict(LR_TABLE_STATES):
            raise UserError(self.env._("El estado de mesa no es válido."))
        is_manager = self._lr_reservation_manager()
        if (state == "blocked" or table.lr_floor_state == "blocked") and not is_manager:
            raise AccessError(
                self.env._(
                    "Necesitas permisos de encargado para bloquear o liberar una mesa."
                )
            )
        open_orders = self.env["pos.order"].search_count(
            [("table_id", "=", table.id), ("state", "=", "draft")]
        )
        if state in ("cleaning", "blocked") and open_orders:
            raise UserError(
                self.env._("La mesa tiene una cuenta abierta; ciérrala primero.")
            )
        if state == "check_requested" and not open_orders:
            raise UserError(self.env._("La mesa no tiene una cuenta abierta."))
        if state == "abandoned":
            # El abandono cancela cuentas: no es un simple cambio de color.
            raise UserError(
                self.env._(
                    "Marca la mesa con «Se fue sin pagar» desde el plano."
                )
            )
        if state == table.lr_floor_state:
            return True
        if not state:
            table._lr_clear_floor_state()
            return True
        table.sudo().write(
            {
                "lr_floor_state": state,
                "lr_floor_state_since": fields.Datetime.now(),
                "lr_floor_state_user_id": self.env.user.id,
                "lr_floor_state_note": (reason or "").strip() or False,
            }
        )
        payload = f"Mesa {table.table_number}"
        if reason:
            payload = f"{payload} · {reason}"
        self.env["lr.pos.operation"].log(
            LR_TABLE_STATE_OPERATIONS[state], table_id=table.id, payload=payload
        )
        return True
