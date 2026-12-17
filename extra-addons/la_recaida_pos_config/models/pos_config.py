from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

# Campos de configuracion administrativa que solo un encargado puede modificar.
# El grupo viewer implica point_of_sale.group_pos_user, que en Odoo 20 tiene
# lectura y escritura sobre pos.config; este write cierra esa brecha.
_LR_CONFIG_ADMIN_FIELDS = (
    # Apariencia y operación de la consola
    "lr_theme",
    "lr_floor_view",
    "lr_menu_filter",
    "lr_auto_86",
    "lr_cash_float_amount",
    "lr_drawer_require_note",
    "lr_drawer_deposit_required",
    "lr_drawer_block_clocked_in",
    "lr_require_open_drawer",
    # Propina: cambiarla no puede quedar al alcance de un cajero
    "iface_tipproduct",
    "tip_product_id",
    "set_tip_after_payment",
    # Política de auditoría
    "lr_audit_void_max_pct",
    "lr_audit_comp_max_pct",
    "lr_audit_review_required",
    "lr_audit_retention_years",
    # Roles y estándar del POS
    "manager_employee_ids",
    "cashier_employee_ids",
    "supervised_employee_ids",
    "restrictive_employee_ids",
    "lr_standard_id",
    "lr_split_enabled",
    # Inventario y carta
    "lr_inventory_enabled",
    "lr_bar_location_id",
    "lr_kitchen_location_id",
    "lr_shortage_policy",
    # Configuración del core que se administra desde la consola
    "iface_tax_included",
    "session_closing_mode",
    "session_closing_daily_hour",
    "iface_print_auto",
    "iface_printbill",
    "use_download_invoice",
    "show_product_images",
    "iface_big_scrollbars",
    "limit_categories",
    "restrict_price_control",
    "module_pos_hr",
    "use_pricelist",
    "pricelist_id",
    "payment_method_ids",
    "floor_ids",
    "journal_id",
    "closing_journal_id",
    "receipt_header",
    "receipt_footer",
    "use_header_or_footer",
    "use_custom_receipt_info",
    "basic_receipt",
    "custom_phone",
    "custom_email",
    "custom_website",
    "custom_receipt_address",
    "custom_logo",
    "custom_logo_name",
    # Caja: tolerancias de cierre y redondeo no las fija un cajero
    "amount_authorized_diff",
    "set_maximum_difference",
    "rounding_method",
    "cash_rounding",
    "only_round_cash_method",
    "default_bill_ids",
    # Margenes y costos: solo encargados
    "is_margins_costs_accessible_to_every_user",
    # Tokens y confianza entre terminales
    "access_token",
    "trusted_config_ids",
    # Quien es "encargado"/usuario ante el core (restrict_price_control)
    "group_pos_manager_id",
    "group_pos_user_id",
    # Fiscalidad del POS
    "fiscal_position_ids",
    "default_fiscal_position_id",
    "tax_regime_selection",
    "default_partner_id",
    # Ruteo de impresion y dispositivos
    "preparation_printer_ids",
    "receipt_printer_ids",
    "use_order_printer",
    "other_devices",
    "preparation_devices",
    "customer_display_bg_img",
    "customer_display_bg_img_name",
    # Descuentos, presets y validacion de pagos
    "manual_discount",
    "use_presets",
    "default_preset_id",
    "available_preset_ids",
    "auto_validate_electronic_payment",
    # Propina: porcentajes por defecto
    "tip_percentage_1",
    "tip_percentage_2",
    "tip_percentage_3",
    # Catalogo: categorias y listas disponibles
    "iface_available_categ_ids",
    "iface_group_by_categ",
    "show_category_images",
    "available_pricelist_ids",
    # Toggles de modulo del POS
    "module_pos_restaurant",
    "module_pos_avatax",
    "module_pos_discount",
    "module_pos_appointment",
    "module_pos_sms",
    # Desactivar el POS es decision de un encargado
    "active",
)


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

    @api.constrains("iface_tax_included")
    def _check_lr_iface_tax_included(self):
        for config in self:
            if config.iface_tax_included != "total":
                raise ValidationError(
                    self.env._(
                        "El POS debe mostrar precios con IVA incluido (total)."
                    )
                )

    @api.constrains("iface_tipproduct", "tip_product_id")
    def _check_lr_tip_product(self):
        for config in self:
            if not config.iface_tipproduct:
                continue
            tip = config.tip_product_id
            if not tip:
                raise ValidationError(
                    self.env._(
                        "Activa la propina solo con un producto de propina."
                    )
                )
            if tip.taxes_id:
                raise ValidationError(
                    self.env._(
                        "El producto de propina no debe tener impuestos."
                    )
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

    def _lr_pos_is_viewer(self):
        return super()._lr_pos_is_viewer() or self.env.user.has_group(
            "la_recaida_pos_config.group_lr_config_viewer"
        )

    def write(self, vals):
        # A-3: rechazar escritura de campos administrativos de pos.config a
        # viewers que no sean encargados. El grupo viewer implica
        # point_of_sale.group_pos_user, que en Odoo 20 tiene lectura y
        # escritura sobre pos.config; este write cierra esa brecha.
        admin_fields = set(vals) & set(_LR_CONFIG_ADMIN_FIELDS)
        if admin_fields:
            if not self.env.user.lr_is_pos_manager():
                raise AccessError(
                    self.env._(
                        "Solo un encargado puede modificar la configuracion del POS."
                    )
                )
        return super().write(vals)
