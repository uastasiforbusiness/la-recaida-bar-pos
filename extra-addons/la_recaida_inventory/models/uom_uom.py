from odoo import models


class UomUom(models.Model):
    _inherit = "uom.uom"

    def _lr_category_root(self):
        """Raíz de la jerarquía de unidades, que en Odoo 20 hace de categoría.

        Dos unidades son convertibles solo si comparten la raíz de su árbol
        (`parent_path`). Se usa para validar recetas sin asumir el campo
        eliminado `category_id` de versiones anteriores.
        """
        self.ensure_one()
        return self.parent_path.split("/")[0] if self.parent_path else str(self.id)
