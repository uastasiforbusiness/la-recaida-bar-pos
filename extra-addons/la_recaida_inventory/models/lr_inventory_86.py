from odoo import api, fields, models


class LrInventory86(models.Model):
    """Causa abierta por la que un platillo está fuera de la carta.

    Cada marca deja su propia fila, así que un platillo puede estar caído por
    varios motivos a la vez (dos insumos agotados, un 86 manual) y reactivar uno
    no lo devuelve a la venta mientras quede otro abierto.

    Una fila abierta es la que tiene `released_at` vacío. Cerrarla no cambia el
    producto: eso lo decide `pos.config.lr_inventory_86_release`, que sólo lo
    reactiva cuando no queda ninguna causa abierta.
    """

    _name = "lr.inventory.86"
    _description = "Causas del 86 por producto"
    _order = "marked_at desc, id desc"
    _rec_name = "product_tmpl_id"

    product_tmpl_id = fields.Many2one(
        "product.template",
        string="Platillo",
        required=True,
        ondelete="cascade",
        index=True,
    )
    source_tmpl_id = fields.Many2one(
        "product.template",
        string="Insumo",
        ondelete="cascade",
        index=True,
        help="Insumo agotado que provocó el 86. Vacío en una marca manual.",
    )
    kind = fields.Selection(
        [
            ("manual", "Manual"),
            ("cascade", "Cascada por insumo"),
            ("stock", "Automático por stock"),
        ],
        string="Origen",
        required=True,
        default="manual",
    )
    reason = fields.Char(string="Motivo")
    company_id = fields.Many2one(
        "res.company",
        string="Compañía",
        required=True,
        index=True,
        default=lambda self: self.env.company,
    )
    user_id = fields.Many2one(
        "res.users",
        string="Usuario",
        default=lambda self: self.env.user,
    )
    marked_at = fields.Datetime(
        string="Marcado",
        required=True,
        default=fields.Datetime.now,
    )
    released_at = fields.Datetime(string="Reactivado", index=True)

    @api.model
    def _lr_open_for(self, template):
        """Causas abiertas de un platillo."""
        if not template:
            return self.browse()
        return self.sudo().search(
            [
                ("product_tmpl_id", "=", template.id),
                ("released_at", "=", False),
            ]
        )

    @api.model
    def _lr_open_causes(self, template, kind=None):
        causes = self._lr_open_for(template)
        return causes.filtered(lambda cause: cause.kind == kind) if kind else causes

    @api.model
    def _lr_mark(self, template, kind, source=None, reason=None):
        """Abre una causa. Idempotente por (platillo, tipo, insumo)."""
        self = self.sudo()
        domain = [
            ("product_tmpl_id", "=", template.id),
            ("kind", "=", kind),
            ("source_tmpl_id", "=", source.id if source else False),
            ("released_at", "=", False),
        ]
        existing = self.search(domain, limit=1)
        if existing:
            if reason and existing.reason != reason:
                existing.reason = reason
            return existing
        return self.create(
            {
                "product_tmpl_id": template.id,
                "source_tmpl_id": source.id if source else False,
                "kind": kind,
                "reason": reason,
                "company_id": template.company_id.id or self.env.company.id,
            }
        )
