from odoo import api, models


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    @api.model
    def _lr_approver_from_pin(self, pin, capability, config=None):
        """Registra el PIN de autorización que no corresponde a ningún encargado.

        La validación real sigue viviendo en `la_recaida_employees`; aquí solo
        se deja la evidencia. Nunca se guarda el PIN.
        """
        approver = super()._lr_approver_from_pin(pin, capability, config)
        pin = str(pin or "")
        if not approver and pin and len(pin) <= 20 and config:
            actor = self._lr_actor_employee()
            self.env["lr.audit.event"]._lr_log(
                "pin_failed",
                employee_id=actor.id if actor else False,
                config_id=config.id,
                reason_note="PIN de autorización incorrecto",
                origin="pos",
                company_id=config.company_id.id,
            )
        return approver
