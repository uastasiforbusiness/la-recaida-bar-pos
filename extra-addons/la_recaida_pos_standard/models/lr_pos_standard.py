from odoo import fields, models

STANDARD_TOGGLE_FIELDS = {
    "kds_enabled",
    "reservations",
    "split_bill",
    "tips",
    "inventory_86",
    "theme",
}


class LrPosStandard(models.Model):
    _name = "lr.pos.standard"
    _description = "Estandar de operacion del POS"
    _order = "sequence, id"

    name = fields.Char(required=True, default="Estandar La Recaida")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, required=True, index=True
    )
    config_ids = fields.One2many("pos.config", "lr_standard_id", string="POS")

    kds_enabled = fields.Boolean(
        string="KDS activo",
        default=True,
        help="Apagado: no se envian comandas a estacion ni se alimenta el tablero. "
        "El cobro y las mesas siguen funcionando.",
    )
    reservations = fields.Boolean(
        string="Reservas",
        default=True,
        help="Apagado: el POS rechaza crear reservas; las existentes se conservan.",
    )
    split_bill = fields.Boolean(
        string="Dividir cuenta",
        default=True,
        help="Mapea lr_split_enabled del POS.",
    )
    tips = fields.Boolean(
        string="Propina",
        default=True,
        help="Mapea iface_tipproduct del POS. Requiere el producto con "
        "default_code TIPS.",
    )
    inventory_86 = fields.Boolean(
        string="86 automatico",
        default=True,
        help="Mapea lr_auto_86 del POS.",
    )
    theme = fields.Selection(
        [("dark", "Oscuro"), ("light", "Claro")],
        default="dark",
        help="Mapea lr_theme del POS.",
    )

    def write(self, vals):
        res = super().write(vals)
        if STANDARD_TOGGLE_FIELDS & set(vals):
            # El estandar es autoritativo: al cambiarlo se reaplica a sus POS.
            self.config_ids._lr_apply_standard()
        return res
