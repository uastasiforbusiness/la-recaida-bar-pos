from odoo import api, models
from odoo.exceptions import ValidationError

ROLE_FIELDS = (
    "supervised_employee_ids",
    "restrictive_employee_ids",
    "cashier_employee_ids",
    "manager_employee_ids",
)


class PosConfig(models.Model):
    _inherit = "pos.config"

    @api.constrains(*ROLE_FIELDS)
    def _lr_check_role_lists_disjoint(self):
        # Unico escritor efectivo: la_recaida_employees via save. Este
        # constraint detecta solapamientos de cualquier otra via (consola,
        # ajustes) en vez de silenciarlos.
        for config in self:
            seen = set()
            for field in ROLE_FIELDS:
                ids = set(config[field].ids)
                overlap = seen & ids
                if overlap:
                    raise ValidationError(
                        self.env._(
                            "Un empleado no puede estar en dos listas de rol "
                            "del POS a la vez. Asigna un solo rol desde Personal."
                        )
                    )
                seen |= ids

    @api.model
    def _load_pos_data_fields(self, config):
        # Solo en pos.config no hay lista propia: si el core devuelve vacia
        # ("todos los campos") no se toca. Las capacidades viajan en
        # hr.employee (ver HrEmployee._load_pos_data_fields).
        return super()._load_pos_data_fields(config)
