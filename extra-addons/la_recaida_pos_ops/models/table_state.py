from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

LR_TABLE_STATES = [
    ("check_requested", "Cuenta pedida"),
    ("cleaning", "Por limpiar"),
    ("blocked", "Bloqueada"),
]

LR_TABLE_STATE_OPERATIONS = {
    "check_requested": "table_check_requested",
    "cleaning": "table_cleaning",
    "blocked": "table_blocked",
}


class RestaurantTable(models.Model):
    _inherit = "restaurant.table"

    lr_floor_state = fields.Selection(
        LR_TABLE_STATES, string="Estado de sala", index=True, copy=False
    )
    lr_floor_state_since = fields.Datetime(copy=False)
    lr_floor_state_user_id = fields.Many2one("res.users", copy=False)
    lr_floor_state_note = fields.Char(string="Motivo", copy=False)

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
