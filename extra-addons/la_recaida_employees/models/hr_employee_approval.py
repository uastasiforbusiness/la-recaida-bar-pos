import json
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError
from odoo.tools import consteq


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    def _lr_pin_throttle_key(self, config):
        actor = self._lr_actor_employee()
        scope = f"e{actor.id}" if actor else f"u{self.env.user.id}"
        return f"la_recaida_employees.approval_failures.{config.id}.{scope}"

    def _lr_pin_throttle(self, config, failed=False, reset=False):
        """Limita los intentos fallidos de PIN sin agregar columnas."""
        params = self.env["ir.config_parameter"].sudo()
        key = self._lr_pin_throttle_key(config)
        if reset:
            if params.get_str(key, ""):
                params.set_str(key, None)
            return
        now = fields.Datetime.now()
        try:
            data = json.loads(params.get_str(key, "") or "{}")
            first = (
                fields.Datetime.to_datetime(data.get("first"))
                if data.get("first")
                else None
            )
            locked_until = (
                fields.Datetime.to_datetime(data.get("locked_until"))
                if data.get("locked_until")
                else None
            )
            count = int(data.get("count") or 0)
        except (TypeError, ValueError):
            first, locked_until, count = None, None, 0
        if locked_until and locked_until > now:
            raise AccessError(
                self.env._(
                    "Demasiados intentos de PIN. Espera unos minutos antes de reintentar."
                )
            )
        if first and now - first > timedelta(minutes=10):
            first, count = None, 0
        if not failed:
            return
        first = first or now
        count += 1
        lock = now + timedelta(minutes=5) if count >= 5 else None
        params.set_str(
            key,
            json.dumps(
                {
                    "count": count,
                    "first": fields.Datetime.to_string(first),
                    "locked_until": (
                        fields.Datetime.to_string(lock) if lock else False
                    ),
                }
            ),
        )

    @api.model
    def _lr_approver_from_pin(self, pin, capability, config=None):
        """R15: resuelve al encargado que autoriza con su PIN.

        El PIN viaja por TLS y se compara en el servidor con `consteq`. Un
        SHA-1 del PIN ya no es una credencial valida.
        """
        pin = str(pin or "").strip()
        if not pin or not config:
            return self.browse()
        self._lr_pin_throttle(config)
        managers = config.manager_employee_ids.filtered("active")
        approver = self.browse()
        for employee in managers:
            if not employee._lr_has_capability(capability, config=config):
                continue
            stored = str(employee.sudo().pin or "")
            if stored and consteq(pin, stored):
                approver = employee
        if approver:
            self._lr_pin_throttle(config, reset=True)
        else:
            self._lr_pin_throttle(config, failed=True)
        return approver

    @api.model
    def _lr_approver_from_context(self, capability, config=None):
        """R15: aprobación por PIN enviada en el contexto de la petición.

        Devuelve `(approver, reason)` solo si hay un encargado activo con la
        capacidad efectiva y un motivo de al menos 3 caracteres. Si no, el
        recordset vacío: el guard de cada acción decide el error.
        """
        reason = (self.env.context.get("lr_approval_reason") or "").strip()
        if len(reason) < 3:
            return self.browse(), reason
        approver = self._lr_approver_from_pin(
            self.env.context.get("lr_approver_pin"), capability, config
        )
        return approver, reason

    @api.model
    def _lr_log_approval(
        self, operation_type, requester, approver, reason, order=None, session=None, payload=""
    ):
        """R15: deja rastro de una acción autorizada por un encargado.

        Usa `lr.pos.operation` cuando está instalado (lo normal en el POS) y,
        si no, el chatter del documento. El PIN nunca se registra.
        """
        if not requester or not approver or requester == approver:
            return
        detail = (
            f"solicitante={requester.id}:{requester.name}; "
            f"aprobador={approver.id}:{approver.name}; {payload}"
        ).strip()
        if "lr.pos.operation" in self.env:
            operation_session = session or (order.session_id if order else False)
            self.env["lr.pos.operation"].log(
                operation_type,
                source_order_id=order.id if order else False,
                session_id=operation_session.id if operation_session else False,
                config_id=(
                    order.config_id.id
                    if order
                    else (
                        operation_session.config_id.id if operation_session else False
                    )
                ),
                requester_id=requester.id,
                approver_id=approver.id,
                reason=(reason or "")[:255],
                payload=detail,
            )
            return
        target = order or session
        if target and hasattr(target, "message_post"):
            target.message_post(
                body=self.env._(
                    "Acción autorizada por %(approver)s para %(requester)s: %(reason)s",
                    approver=approver.name,
                    requester=requester.name,
                    reason=reason,
                )
            )

    @api.model
    def _lr_sensitive_check(self, capability, employee=None):
        """Guard fail-closed: sin actor valido o sin capacidad, deniega."""
        actor = employee or self._lr_actor_employee()
        if not actor:
            raise AccessError(
                self.env._(
                    "Sin empleado valido en la sesion. Inicia sesion con tu PIN."
                )
            )
        if not actor._lr_has_capability(capability):
            raise AccessError(
                self.env._("No tienes este permiso. Pide apoyo a un encargado.")
            )
