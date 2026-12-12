from odoo import api, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.la_recaida_employees.models._security import _LR_SKIP_CAPACITY


class PosOrderLine(models.Model):
    _inherit = "pos.order.line"

    def _lr_check_sent_line_delete(self):
        """R12: borrar una linea ya enviada a estacion es de encargado.

        El permiso de linea no enviada lo valida `la_recaida_employees`; aqui
        se anade el caso post-KDS, que necesita `kds_sent_at`. Desde R12 v2 el
        motivo es obligatorio en toda via, y R15 permite que un encargado
        autorice con su PIN sin cambiar de cajero (`lr_delete_sent_line`). La
        operacion queda registrada con producto, cantidad, estado de KDS,
        solicitante, aprobador y motivo.
        """
        if self.env.context.get("lr_skip_capacity_check") is _LR_SKIP_CAPACITY:
            return
        sent = self.filtered("kds_sent_at")
        if not sent:
            return
        actor = self.env["hr.employee"]._lr_actor_employee()
        if not actor:
            # Consola, cron o split interno: sin actor no se gobierna aqui.
            return
        config = sent.mapped("order_id.config_id")[:1]
        if not actor._lr_has_capability("lr_can_delete_sent_line", config=config):
            raise AccessError(
                self.env._(
                    "Solo un encargado puede borrar una linea ya enviada a estacion."
                )
            )
        reason = (self.env.context.get("lr_delete_reason") or "").strip()
        if not reason:
            raise AccessError(
                self.env._(
                    "Escribe el motivo antes de borrar una linea enviada a estacion."
                )
            )
        self._lr_log_sent_line_delete(sent)

    def _lr_log_sent_line_delete(self, lines):
        reason = (self.env.context.get("lr_delete_reason") or "").strip()
        actor = self.env["hr.employee"]._lr_actor_employee()
        requester = self.env["hr.employee"].browse(
            self.env.context.get("lr_requester_employee_id") or 0
        ).exists() or actor
        approver = self.env["hr.employee"].browse(
            self.env.context.get("lr_approver_employee_id") or 0
        ).exists() or requester
        payload = "; ".join(
            f"line={line.id} product={line.product_id.display_name} "
            f"qty={line.qty} kds={line.kds_state or 'new'}"
            for line in lines
        )
        if requester:
            payload += f"; solicitante={requester.id}:{requester.name}"
        if approver:
            payload += f"; aprobador={approver.id}:{approver.name}"
        self.env["lr.pos.operation"].log(
            "delete_sent_line",
            source_order_id=lines.mapped("order_id")[:1].id,
            qty=sum(lines.mapped("qty")),
            requester_id=requester.id if requester else False,
            approver_id=approver.id if approver else False,
            reason=reason[:255],
            payload=payload,
        )

    @api.model
    def lr_delete_sent_line(self, line_ids, reason, approver_pin=False):
        """R12 v2 + R15: borra lineas con motivo y aprobacion por PIN.

        Lo llama el POS al intentar borrar una linea ya enviada a estacion.
        El cajero escribe el motivo; si no tiene la capacidad, un encargado
        teclea su PIN en la misma pantalla y aqui se valida en el servidor,
        sin cambiar de cajero. Se registra solicitante, aprobador, motivo y
        hora en `lr.pos.operation` antes de borrar.
        """
        lines = self.browse(line_ids).exists()
        if not lines:
            raise ValidationError(self.env._("La linea ya no existe."))
        reason = (reason or "").strip()
        if not reason:
            raise ValidationError(
                self.env._("El motivo es obligatorio para borrar una linea.")
            )
        orders = lines.order_id
        if len(orders) != 1:
            raise ValidationError(
                self.env._("Solo se pueden borrar lineas de una misma cuenta.")
            )
        order = orders
        if order.state != "draft" or order.session_id.state != "opened":
            raise ValidationError(
                self.env._("La cuenta ya no se puede modificar.")
            )
        actor = self.env["hr.employee"]._lr_actor_employee()
        if not actor:
            raise AccessError(
                self.env._(
                    "Sin empleado valido en la sesion. Inicia sesion con tu PIN."
                )
            )
        config = order.config_id
        can_delete_sent = actor._lr_has_capability(
            "lr_can_delete_sent_line", config=config
        )
        if not can_delete_sent and not actor._lr_has_capability(
            "lr_can_delete_unsent_line", config=config
        ):
            raise AccessError(self.env._("Este empleado no puede borrar lineas."))
        sent = lines.filtered("kds_sent_at")
        approver = actor
        if sent and not can_delete_sent:
            approver = self.env["hr.employee"]._lr_approver_from_pin(
                approver_pin, "lr_can_delete_sent_line", config
            )
            if not approver:
                raise AccessError(
                    self.env._(
                        "PIN de encargado incorrecto o sin permiso para borrar "
                        "lineas enviadas."
                    )
                )
        context = {
            "lr_delete_reason": reason,
            "lr_requester_employee_id": actor.id,
            "lr_approver_employee_id": approver.id,
        }
        if sent:
            self.with_context(**context)._lr_log_sent_line_delete(sent)
        lines.with_context(
            **context, lr_skip_capacity_check=_LR_SKIP_CAPACITY
        ).unlink()
        return True

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        for order in lines.order_id:
            order.with_context(lr_skip_pos_write=True)._compute_prices()
        return lines

    def write(self, vals):
        orders = self.order_id
        res = super().write(vals)
        for order in orders | self.order_id:
            order.with_context(lr_skip_pos_write=True)._compute_prices()
        return res

    def unlink(self):
        self._lr_check_sent_line_delete()
        orders = self.order_id
        res = super().unlink()
        for order in orders.exists():
            order.with_context(lr_skip_pos_write=True)._compute_prices()
        return res
