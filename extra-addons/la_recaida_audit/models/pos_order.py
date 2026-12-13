import json
from datetime import datetime, timedelta
from typing import cast

from odoo import api, fields, models

PAID_STATES = ("paid", "done", "invoiced")
TIP_DEDUPE_SECONDS = 5
# Una cuenta que llega al servidor más de esto después de su hora de cobro pasó
# por la cola local del POS (sin red o en modo offline).
SYNC_LAG_THRESHOLD_MINUTES = 5.0
# Ventana del escaneo: más atrás la bitácora ya está sellada.
OFFLINE_SCAN_DAYS = 2


class PosOrder(models.Model):
    _inherit = "pos.order"

    lr_audit_sync_lag_minutes = fields.Float(
        string="Retraso de sincronía (min)",
        compute="_compute_lr_audit_offline",
        store=True,
        digits=(12, 1),
        help="Minutos entre la hora del dispositivo (date_order) y la llegada al "
        "servidor (create_date). Positivo = la cuenta esperó en la cola local.",
    )
    lr_audit_offline = fields.Boolean(
        string="Sincronizada tarde", compute="_compute_lr_audit_offline", store=True
    )
    lr_audit_clock_skew = fields.Boolean(
        string="Reloj adelantado",
        compute="_compute_lr_audit_clock_skew",
        help="La cuenta trae fecha de cobro en el futuro: el reloj del dispositivo "
        "iba adelantado. Un cobro posterior al alta (mesa que se cobra horas "
        "después) NO es desfase y no se marca.",
    )

    @api.depends("date_order", "create_date")
    def _compute_lr_audit_offline(self):
        for order in self:
            lag = 0.0
            if order.date_order and order.create_date:
                created = cast("datetime", order.create_date)
                ordered = cast("datetime", order.date_order)
                lag = (created - ordered).total_seconds() / 60.0
            order.lr_audit_sync_lag_minutes = lag if lag > 0 else 0.0
            order.lr_audit_offline = lag > SYNC_LAG_THRESHOLD_MINUTES

    @api.depends("date_order", "create_date")
    def _compute_lr_audit_clock_skew(self):
        now = fields.Datetime.now()
        for order in self:
            skew = False
            if order.date_order and order.create_date:
                ordered = cast("datetime", order.date_order)
                skew = ordered > now + timedelta(minutes=1)
            order.lr_audit_clock_skew = skew

    @api.model
    def _lr_audit_scan_offline(self):
        """Sella un evento por anomalía de sincronía en las cuentas recientes.

        Ventana corta y un evento por cuenta y tipo: el cron puede correr cada
        hora sin inflar la bitácora. El desfase se recalcula del dato crudo
        porque un campo almacenado puede venir de antes de fijar create_date.
        """
        since = fields.Datetime.subtract(fields.Datetime.now(), days=OFFLINE_SCAN_DAYS)
        orders = self.sudo().search([("create_date", ">=", since)])
        Event = self.env["lr.audit.event"].sudo()
        uuid_count = {}
        for order in orders:
            if order.uuid:
                uuid_count[order.uuid] = uuid_count.get(order.uuid, 0) + 1
        created = 0
        for order in orders:
            raw_lag = 0.0
            if order.date_order and order.create_date:
                raw_lag = (
                    cast("datetime", order.create_date)
                    - cast("datetime", order.date_order)
                ).total_seconds() / 60.0
            code = False
            note = ""
            if raw_lag > SYNC_LAG_THRESHOLD_MINUTES:
                code = "offline_sync_late"
                note = f"La cuenta llegó al servidor {raw_lag:.0f} min después de su cobro"
            elif cast("datetime", order.date_order) > fields.Datetime.now() + timedelta(
                minutes=1
            ):
                code = "offline_clock_skew"
                note = "El reloj del dispositivo iba adelantado: fecha de cobro futura"
            elif order.uuid and uuid_count.get(order.uuid, 0) > 1:
                code = "offline_duplicate"
                note = f"UUID repetido {uuid_count[order.uuid]} veces: posible doble cobro"
            if not code:
                continue
            if Event.search_count(
                [("order_id", "=", order.id), ("kind_id.code", "=", code)]
            ):
                continue
            Event._lr_log(
                code,
                employee_id=order.employee_id.id,
                session_id=order.session_id.id,
                config_id=order.config_id.id,
                order_id=order.id,
                amount=order.amount_total,
                currency_id=order.currency_id.id,
                reason_note=note,
                prev_value=json.dumps({"date_order": str(order.date_order)}),
                new_value=json.dumps(
                    {
                        "create_date": str(order.create_date),
                        "lag_minutes": round(raw_lag, 1),
                        "uuid": order.uuid,
                    }
                ),
                company_id=order.company_id.id,
            )
            created += 1
        return created

    def write(self, vals):
        tracked = "tip_amount" in vals
        before = (
            {order.id: (order.tip_amount, order.is_tipped) for order in self}
            if tracked
            else {}
        )
        result = super().write(vals)
        if tracked:
            for order in self:
                old_tip, was_tipped = before[order.id]
                if not was_tipped or order.state not in PAID_STATES:
                    continue
                delta = order.currency_id.round((order.tip_amount or 0.0) - (old_tip or 0.0))
                if not delta:
                    continue
                # La edición normal del POS escribe primero la línea y luego el
                # total: si la línea ya dejó su evento, no se duplica.
                recent = (
                    self.env["lr.audit.event"]
                    .sudo()
                    .search_count(
                        [
                            ("order_id", "=", order.id),
                            ("kind_id.code", "=", "tip_edited"),
                            (
                                "occurred_at",
                                ">=",
                                fields.Datetime.now()
                                - timedelta(seconds=TIP_DEDUPE_SECONDS),
                            ),
                        ]
                    )
                )
                if recent:
                    continue
                self.env["lr.audit.event"]._lr_log(
                    "tip_edited",
                    employee_id=order.employee_id.id,
                    session_id=order.session_id.id,
                    config_id=order.config_id.id,
                    order_id=order.id,
                    amount=delta,
                    currency_id=order.currency_id.id,
                    reason_note="Propina modificada después del cobro",
                    prev_value=json.dumps({"tip_amount": old_tip or 0.0}),
                    new_value=json.dumps({"tip_amount": order.tip_amount or 0.0}),
                    company_id=order.company_id.id,
                )
        return result
