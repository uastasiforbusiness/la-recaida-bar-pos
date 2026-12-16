import re

from odoo import api, models
from odoo.exceptions import ValidationError

PIN_RE = re.compile(r"[0-9]{4}")
PIN_ERROR = "El PIN debe tener exactamente 4 dígitos."
PIN_UNIQUE_ERROR = "El PIN ya está asignado a otro empleado."


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    _lr_pin_uniq = models.Constraint(
        "UNIQUE (pin)",
        PIN_UNIQUE_ERROR,
    )

    @api.model
    def _lr_normalize_pin(self, pin):
        value = str(pin or "").strip()
        if not value:
            return False
        if not PIN_RE.fullmatch(value):
            raise ValidationError(self.env._(PIN_ERROR))
        return value

    @api.model
    def _lr_check_pin_unique(self, pin, records=None):
        if not pin:
            return
        domain = [("pin", "=", pin)]
        if records:
            domain.append(("id", "not in", records.ids))
        duplicate = (
            self.sudo()
            .with_context(active_test=False)
            .search(domain, limit=1)
        )
        if duplicate:
            raise ValidationError(self.env._(PIN_UNIQUE_ERROR))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if "pin" in vals:
                pin = self._lr_normalize_pin(vals["pin"])
                self._lr_check_pin_unique(pin)
                vals["pin"] = pin
        return super().create(vals_list)

    def write(self, vals):
        if "pin" in vals:
            pin = self._lr_normalize_pin(vals["pin"])
            self._lr_check_pin_unique(pin, self)
            vals = {**vals, "pin": pin}
        return super().write(vals)
