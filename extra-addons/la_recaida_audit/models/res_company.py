from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    # Cabeza de la cadena de hash. Se escribe al sellar cada evento; el
    # contador existe para que esa escritura bloquee la fila y ordene a los
    # que sellan a la vez, sin SQL propio (I20).
    lr_audit_head_hash = fields.Char(size=64, copy=False)
    lr_audit_seq = fields.Integer(default=0, copy=False)
