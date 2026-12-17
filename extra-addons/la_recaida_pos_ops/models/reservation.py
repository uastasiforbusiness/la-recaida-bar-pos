import math
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

RESERVATION_STATES = [
    ("reserved", "Reservada"),
    ("seated", "Sentada"),
    ("cancelled", "Cancelada"),
    ("no_show", "No show"),
]

# Una reserva solo cuenta como "en curso" desde una hora antes de su inicio
# hasta su hora de fin. Antes de esa ventana la mesa no se pinta reservada ni
# la reserva se sienta al abrir la cuenta.
LR_RESERVATION_WINDOW = timedelta(hours=1)


def _lr_active_reservation(reservations, now=None):
    now = now or fields.Datetime.now()
    horizon = now + LR_RESERVATION_WINDOW
    return reservations.filtered(
        lambda item: item.state == "reserved"
        and item.start_at <= horizon
        and item.end_at >= now
    )[:1]


class LrTableReservation(models.Model):
    _name = "lr.table.reservation"
    _description = "Reserva simple de mesa"
    _order = "start_at, id"

    table_id = fields.Many2one(
        "restaurant.table", required=True, ondelete="cascade", index=True
    )
    partner_name = fields.Char(string="Nombre", required=True)
    party_size = fields.Integer(string="Comensales", default=2, required=True)
    start_at = fields.Datetime(required=True, index=True)
    end_at = fields.Datetime(required=True, index=True)
    phone = fields.Char()
    note = fields.Text()
    state = fields.Selection(RESERVATION_STATES, default="reserved", required=True)
    order_id = fields.Many2one("pos.order", ondelete="set null", copy=False)
    created_by = fields.Many2one(
        "res.users", default=lambda self: self.env.user, required=True
    )
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, required=True, index=True
    )

    def _lr_is_manager(self):
        return self.env.user.lr_is_pos_manager()

    def _lr_require_manager(self):
        if not self._lr_is_manager():
            raise AccessError(self.env._("Necesitas permisos de encargado."))

    @api.model
    def _lr_assert_slot_free(self, table_id, start_at, end_at, exclude_id=False):
        domain = [
            ("table_id", "=", table_id),
            ("state", "in", ("reserved", "seated")),
            ("start_at", "<", end_at),
            ("end_at", ">", start_at),
        ]
        if exclude_id:
            domain.append(("id", "!=", exclude_id))
        if self.search_count(domain):
            raise ValidationError(self.env._("Esa mesa ya tiene una reserva en ese horario."))

    @api.constrains("table_id", "start_at", "end_at", "state")
    def _check_overlap(self):
        for reservation in self.filtered(
            lambda item: item.state in ("reserved", "seated")
        ):
            if reservation.end_at <= reservation.start_at:
                raise ValidationError(
                    self.env._("La hora de fin debe ser posterior a la de inicio.")
                )
            self._lr_assert_slot_free(
                reservation.table_id.id,
                reservation.start_at,
                reservation.end_at,
                exclude_id=reservation.id,
            )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            company = self.env["res.company"].browse(
                vals.get("company_id") or self.env.company.id
            )
            if company not in self.env.companies:
                raise AccessError(self.env._("No tienes acceso a esa compañía."))
            if "company_id" in vals:
                vals["company_id"] = company.id
            table = self.env["restaurant.table"].browse(vals.get("table_id"))
            if not table.exists():
                raise UserError(self.env._("La mesa no existe."))
            if table.lr_floor_state == "blocked":
                raise UserError(
                    self.env._("La mesa está bloqueada; no admite reservas.")
                )
            open_order = self.env["pos.order"].search(
                [
                    ("table_id", "=", table.id),
                    ("state", "=", "draft"),
                    ("company_id", "=", company.id),
                ],
                limit=1,
            )
            if open_order:
                raise UserError(
                    self.env._("No puedes reservar una mesa con una cuenta abierta.")
                )
            self._lr_assert_slot_free(
                table.id, vals.get("start_at"), vals.get("end_at")
            )
        return super().create(vals_list)

    def action_cancel(self):
        self._lr_require_manager()
        for reservation in self:
            if reservation.state in ("cancelled", "no_show"):
                continue
            reservation.state = "cancelled"
            self.env["lr.pos.operation"].log(
                "reservation_cancel",
                reservation_id=reservation.id,
                payload=f"Mesa {reservation.table_id.table_number}",
            )

    def action_no_show(self):
        self._lr_require_manager()
        for reservation in self:
            if reservation.state in ("cancelled", "no_show"):
                continue
            reservation.state = "no_show"
            self.env["lr.pos.operation"].log(
                "reservation_no_show",
                reservation_id=reservation.id,
                payload=f"Mesa {reservation.table_id.table_number}",
            )


class RestaurantTable(models.Model):
    _inherit = "restaurant.table"

    lr_reservation_ids = fields.One2many(
        "lr.table.reservation", "table_id", string="Reservas"
    )
    lr_reservation_state = fields.Selection(
        RESERVATION_STATES, compute="_compute_lr_reservation", string="Reserva"
    )
    lr_reservation_label = fields.Char(compute="_compute_lr_reservation")
    lr_reservation_party_size = fields.Integer(compute="_compute_lr_reservation")

    @api.depends(
        "lr_reservation_ids.state",
        "lr_reservation_ids.partner_name",
        "lr_reservation_ids.start_at",
        "lr_reservation_ids.party_size",
    )
    def _compute_lr_reservation(self):
        now = fields.Datetime.now()
        for table in self:
            reservation = _lr_active_reservation(table.lr_reservation_ids, now)
            table.lr_reservation_state = reservation.state or False
            table.lr_reservation_party_size = reservation.party_size if reservation else 0
            if reservation:
                local = fields.Datetime.context_timestamp(
                    table, reservation.start_at
                )
                table.lr_reservation_label = (
                    f"{local.strftime('%H:%M')} · {reservation.party_size}p · "
                    f"{reservation.partner_name}"
                )
            else:
                table.lr_reservation_label = False

    @api.model
    def _load_pos_data_fields(self, config):
        fields_list = super()._load_pos_data_fields(config)
        return fields_list + [
            "lr_reservation_state",
            "lr_reservation_label",
            "lr_reservation_party_size",
        ]


class PosConfig(models.Model):
    _inherit = "pos.config"

    def _lr_reservation_config(self, config_id):
        try:
            config_id = int(config_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("La configuración POS no es válida."))
        config = self.browse(config_id).exists()
        if not config or config.company_id not in self.env.companies:
            raise UserError(self.env._("La configuración POS no existe."))
        return config

    @api.model
    def _lr_reservation_manager(self):
        return self.env.user.lr_is_pos_manager()

    @api.model
    def _lr_reservation_int(self, value, description):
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

    @api.model
    def _lr_reservation_id(self, value, description):
        result = self._lr_reservation_int(value, description)
        if result <= 0:
            raise UserError(self.env._("El valor de %s no es válido.", description))
        return result

    @api.model
    def _lr_reservation_parse_start(self, value):
        if not value:
            local_now = fields.Datetime.context_timestamp(self, fields.Datetime.now())
            return local_now.replace(second=0, microsecond=0).astimezone(UTC).replace(tzinfo=None)
        value = str(value)
        # Preserve the explicit offset: Z is UTC, not the user timezone.
        if value.endswith(("Z", "z")):
            value = value[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(value)
        except (ValueError, OverflowError):
            raise UserError(self.env._("La hora de la reserva no es válida."))
        tz = ZoneInfo(self.env.user.tz or "UTC")
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=tz)
        return parsed.astimezone(UTC).replace(tzinfo=None)

    @api.model
    def lr_reservations_data(self, config_id):
        config = self._lr_reservation_config(config_id)
        can_manage = self._lr_reservation_manager()
        reservations = self.env["lr.table.reservation"].search(
            [
                ("company_id", "=", config.company_id.id),
                ("state", "in", ("reserved", "seated")),
                ("table_id.floor_id", "in", config.floor_ids.ids),
            ],
            order="start_at",
        )
        tables = []
        for floor in config.floor_ids.filtered(lambda item: item.active):
            for table in floor.table_ids.filtered(lambda item: item.active):
                tables.append(
                    {
                        "id": table.id,
                        "number": table.table_number,
                        "seats": table.seats,
                        "floor": floor.name,
                        "state": table.lr_reservation_state or False,
                        "label": table.lr_reservation_label or "",
                        "party_size": table.lr_reservation_party_size or 0,
                        "floor_state": table.lr_floor_state or False,
                        "floor_state_note": table.lr_floor_state_note or "",
                        "reservation_id": _lr_active_reservation(
                            table.lr_reservation_ids
                        ).id
                        or False,
                    }
                )
        rows = []
        for reservation in reservations:
            local = fields.Datetime.context_timestamp(
                reservation, reservation.start_at
            )
            rows.append(
                {
                    "id": reservation.id,
                    "table_id": reservation.table_id.id,
                    "table_number": reservation.table_id.table_number,
                    "name": reservation.partner_name,
                    "party_size": reservation.party_size,
                    "state": reservation.state,
                    "start": local.strftime("%Y-%m-%d %H:%M"),
                    "phone": (reservation.phone or "") if can_manage else "",
                    "note": (reservation.note or "") if can_manage else "",
                }
            )
        return {
            "tables": tables,
            "reservations": rows,
            "can_manage": can_manage,
        }

    @api.model
    def lr_reservation_create(self, config_id, table_id, vals):
        config = self._lr_reservation_config(config_id)
        if not self._lr_reservation_manager():
            raise AccessError(self.env._("Necesitas permisos de encargado."))
        table_id = self._lr_reservation_id(table_id, "la mesa")
        if not isinstance(vals, dict):
            raise UserError(self.env._("Los datos de la reserva no son válidos."))
        vals = dict(vals)
        table = self.env["restaurant.table"].browse(table_id).exists()
        if (
            not table
            or not table.active
            or not table.floor_id.active
            or table.floor_id not in config.floor_ids
        ):
            raise UserError(self.env._("La mesa no pertenece a este POS."))
        if table.lr_floor_state == "blocked":
            raise UserError(
                self.env._("La mesa está bloqueada; no admite reservas.")
            )
        start_at = self._lr_reservation_parse_start(vals.get("start_at"))
        raw_duration = vals.get("duration")
        duration = (
            90 if raw_duration is None
            else self._lr_reservation_int(raw_duration, "la duración")
        )
        if not 15 <= duration <= 720:
            raise UserError(self.env._("La duración debe estar entre 15 y 720 minutos."))
        raw_party_size = vals.get("party_size")
        party_size = (
            2 if raw_party_size is None
            else self._lr_reservation_int(raw_party_size, "los comensales")
        )
        if party_size < 1:
            raise UserError(self.env._("Los comensales deben ser mayores a cero."))
        self.env["lr.table.reservation"]._lr_assert_slot_free(
            table.id, start_at, start_at + timedelta(minutes=duration)
        )
        reservation = self.env["lr.table.reservation"].create(
            {
                "table_id": table.id,
                "partner_name": (vals.get("partner_name") or "").strip()
                or "Reserva",
                "party_size": party_size,
                "start_at": start_at,
                "end_at": start_at + timedelta(minutes=duration),
                "phone": vals.get("phone") or False,
                "note": vals.get("note") or False,
                "company_id": config.company_id.id,
            }
        )
        self.env["lr.pos.operation"].log(
            "reservation_create",
            reservation_id=reservation.id,
            payload=f"Mesa {table.table_number}",
        )
        return reservation.id

    @api.model
    def lr_reservation_cancel(self, config_id, reservation_id):
        config = self._lr_reservation_config(config_id)
        if not self._lr_reservation_manager():
            raise AccessError(self.env._("Necesitas permisos de encargado."))
        reservation = self.env["lr.table.reservation"].browse(
            self._lr_reservation_id(reservation_id, "la reserva")
        ).exists()
        if not reservation or reservation.company_id != config.company_id:
            raise UserError(self.env._("La reserva no existe."))
        reservation.action_cancel()
        return True

    @api.model
    def lr_reservation_no_show(self, config_id, reservation_id):
        config = self._lr_reservation_config(config_id)
        if not self._lr_reservation_manager():
            raise AccessError(self.env._("Necesitas permisos de encargado."))
        reservation = self.env["lr.table.reservation"].browse(
            self._lr_reservation_id(reservation_id, "la reserva")
        ).exists()
        if not reservation or reservation.company_id != config.company_id:
            raise UserError(self.env._("La reserva no existe."))
        reservation.action_no_show()
        return True
