from odoo import fields, models
from odoo.exceptions import UserError


class PosConfig(models.Model):
    _inherit = "pos.config"

    lr_theme = fields.Selection(
        [("dark", "Oscuro"), ("light", "Claro")],
        string="Tema La Recaida",
        default="dark",
        help="Tema aplicado al shell del POS.",
    )
    lr_floor_view = fields.Selection(
        [("kanban", "Tarjetas (Kanban)"), ("grid", "Cuadricula")],
        string="Vista del salon",
        default="kanban",
        help="Formato en que se muestran las mesas del POS.",
    )
    lr_menu_filter = fields.Boolean(
        string="Filtrar la carta por menú vigente",
        default=False,
        help="Muestra solo las categorías de los menús vigentes. Si no hay "
        "ningún menú vigente, la carta completa sigue disponible.",
    )

    def _lr_pickup_action(self):
        """Acción que abre la pantalla de recogida con el token del POS."""
        config = self.browse(self.env.context.get("active_id") or 0).exists()
        if not config or not config.access_token:
            config = self.search(
                [
                    ("company_id", "=", self.env.company.id),
                    ("access_token", "!=", False),
                ],
                limit=1,
            )
        if not config:
            raise UserError(
                self.env._(
                    "No hay un POS con token de acceso. Abre la configuración "
                    "del POS para generarlo."
                )
            )
        return {
            "type": "ir.actions.act_url",
            "name": self.env._("Pantalla de recogida"),
            "url": "/lr/pickup/%s/%s" % (config.id, config.access_token),
            "target": "new",
        }
