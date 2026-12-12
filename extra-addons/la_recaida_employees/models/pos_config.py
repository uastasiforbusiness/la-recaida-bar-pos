from odoo import api, fields, models
from odoo.exceptions import ValidationError

ROLE_FIELDS = (
    "supervised_employee_ids",
    "restrictive_employee_ids",
    "cashier_employee_ids",
    "manager_employee_ids",
)


class PosConfig(models.Model):
    _inherit = "pos.config"

    lr_cash_float_amount = fields.Monetary(
        string="Fondo fijo de gaveta",
        default=0.0,
        currency_field="currency_id",
        help="Efectivo inicial sugerido al abrir la gaveta de un empleado.",
    )
    lr_drawer_require_note = fields.Boolean(
        string="Exigir nota si hay diferencia en gaveta",
        default=True,
        help="Al contar hay sobrante o faltante, la nota del conteo es obligatoria.",
    )
    lr_drawer_deposit_required = fields.Boolean(
        string="Exigir deposito al banco al cerrar el dia",
        default=True,
        help="El checklist marca el deposito como pendiente hasta registrarlo.",
    )
    lr_drawer_block_clocked_in = fields.Boolean(
        string="Bloquear cierre con empleados sin salida",
        default=False,
        help="Si esta apagado, el checklist solo avisa (comportamiento normal).",
    )
    lr_require_open_drawer = fields.Boolean(
        string="Exigir gaveta abierta para cobrar efectivo",
        default=False,
        help="Si esta activo, un pago en efectivo exige una gaveta abierta "
        "en la sesion. Apagado por defecto para no bloquear el cobro.",
    )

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
