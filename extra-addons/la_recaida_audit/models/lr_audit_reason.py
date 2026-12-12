from odoo import fields, models


class LrAuditReason(models.Model):
    _name = "lr.audit.reason"
    _description = "Motivo tipificado de auditoría"
    _order = "code, id"

    code = fields.Char(required=True, index=True)
    name = fields.Char(required=True, translate=True)
    kind_ids = fields.Many2many(
        "lr.audit.kind",
        "lr_audit_reason_kind_rel",
        "reason_id",
        "kind_id",
        string="Tipos que lo aceptan",
        help="Si se deja vacío, el motivo aplica a cualquier tipo de evento.",
    )
    requires_approver = fields.Boolean(
        default=True, help="El evento con este motivo exige un encargado distinto."
    )
    requires_note = fields.Boolean(
        default=False, help="Pide una nota libre además del motivo."
    )
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, required=True
    )

    _code_company_uniq = models.Constraint(
        "UNIQUE (code, company_id)",
        "El código del motivo ya existe en esta compañía.",
    )
