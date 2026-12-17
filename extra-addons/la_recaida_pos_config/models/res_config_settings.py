import json

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.binary import BinaryBytes

CHECK_PARAMS = {
    "lr_check_printers": "la_recaida.pos_config.check.printers",
    "lr_check_test_sale": "la_recaida.pos_config.check.test_sale",
    "lr_check_pins": "la_recaida.pos_config.check.pins",
    "lr_check_reports": "la_recaida.pos_config.check.reports",
}


def lr_check_params_by_key():
    """Mapa publico lr_check_<key> -> parametro del checklist."""
    return {
        field.removeprefix("lr_check_"): param
        for field, param in CHECK_PARAMS.items()
    }

EXPORT_CONFIG_FIELDS = [
    "name",
    "iface_tax_included",
    "receipt_header",
    "receipt_footer",
    "basic_receipt",
    "session_closing_mode",
    "session_closing_daily_hour",
    "iface_print_auto",
    "iface_printbill",
    "use_download_invoice",
    "show_product_images",
    "iface_big_scrollbars",
    "iface_group_by_categ",
    "cash_control",
    "set_maximum_difference",
    "limit_categories",
    "restrict_price_control",
    "tax_regime_selection",
    "use_pricelist",
    "use_presets",
    "lr_theme",
    "lr_floor_view",
    "lr_menu_filter",
]

PRINTER_FIELDS = ["name", "station", "ip", "port", "auto_print", "active"]
CATEGORY_FIELDS = ["name", "kds_station"]


def lr_is_manager(user):
    # Autoridad unica en branding; LR_MANAGER_GROUPS deja de decidir.
    return user.lr_is_pos_manager()


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    lr_theme = fields.Selection(related="pos_config_id.lr_theme", readonly=False)
    lr_floor_view = fields.Selection(related="pos_config_id.lr_floor_view", readonly=False)
    lr_menu_filter = fields.Boolean(
        related="pos_config_id.lr_menu_filter", readonly=False
    )
    company_currency_id = fields.Many2one(
        "res.currency",
        related="company_id.currency_id",
        string="Moneda de la compania",
        readonly=True,
    )
    lr_cash_float_amount = fields.Monetary(
        related="pos_config_id.lr_cash_float_amount",
        currency_field="company_currency_id",
        readonly=False,
    )
    lr_drawer_require_note = fields.Boolean(
        related="pos_config_id.lr_drawer_require_note", readonly=False
    )
    lr_drawer_deposit_required = fields.Boolean(
        related="pos_config_id.lr_drawer_deposit_required", readonly=False
    )
    lr_drawer_block_clocked_in = fields.Boolean(
        related="pos_config_id.lr_drawer_block_clocked_in", readonly=False
    )
    lr_require_open_drawer = fields.Boolean(
        related="pos_config_id.lr_require_open_drawer", readonly=False
    )

    lr_check_printers = fields.Boolean(
        string="Impresoras probadas",
        compute="_compute_lr_checks",
        inverse="_inverse_lr_check_printers",
    )
    lr_check_test_sale = fields.Boolean(
        string="Venta de prueba",
        compute="_compute_lr_checks",
        inverse="_inverse_lr_check_test_sale",
    )
    lr_check_pins = fields.Boolean(
        string="PINs asignados",
        compute="_compute_lr_checks",
        inverse="_inverse_lr_check_pins",
    )
    lr_check_reports = fields.Boolean(
        string="Informes revisados",
        compute="_compute_lr_checks",
        inverse="_inverse_lr_check_reports",
    )
    lr_can_manage = fields.Boolean(compute="_compute_lr_can_manage")

    # Resumen de solo lectura de la impresora de caja. No guarda nada y no se
    # puede editar: los valores viven en el `pos.printer` del core y se editan
    # desde el boton "Impresoras de recibos (caja)".
    lr_cash_printer_name = fields.Char(
        string="Impresora", compute="_compute_lr_cash_printer_summary"
    )
    lr_cash_printer_ip = fields.Char(
        string="IP / puerto", compute="_compute_lr_cash_printer_summary"
    )
    lr_cash_printer_lna = fields.Char(
        string="LNA (HTTP local)", compute="_compute_lr_cash_printer_summary"
    )
    lr_cash_printer_cashdrawer = fields.Char(
        string="Gaveta", compute="_compute_lr_cash_printer_summary"
    )
    lr_cash_printer_paper = fields.Char(
        string="Papel", compute="_compute_lr_cash_printer_summary"
    )
    lr_cash_printer_timeout = fields.Char(
        string="Timeout", compute="_compute_lr_cash_printer_summary"
    )

    @api.depends("pos_config_id")
    def _compute_lr_checks(self):
        keys = {
            "%s.%s" % (key, record.pos_config_id.id)
            for record in self
            if record.pos_config_id
            for key in CHECK_PARAMS.values()
        }
        values = {}
        if keys:
            params = self.env["ir.config_parameter"].sudo()
            rows = params.search([("key", "in", list(keys))]).read(["key", "value"])
            values = {row["key"]: row["value"] for row in rows}
        for record in self:
            config_id = record.pos_config_id.id
            for field_name, key in CHECK_PARAMS.items():
                record[field_name] = bool(config_id) and values.get(
                    "%s.%s" % (key, config_id), ""
                ) in ("True", "true", "1")

    @api.depends_context("uid")
    def _compute_lr_can_manage(self):
        for record in self:
            record.lr_can_manage = lr_is_manager(record.env.user)

    @api.depends("pos_receipt_printer_ids")
    def _compute_lr_cash_printer_summary(self):
        paper_labels = dict(
            self.env["pos.printer"]
            ._fields["paper_size"]
            ._description_selection(self.env)
        )
        for record in self:
            # Se toma la primera impresora de recibos de la terminal: es la que
            # cobra en caja. El resto de la lista se ve en el boton de impresoras.
            printer = record.pos_receipt_printer_ids.sudo()[:1]
            if not printer:
                record.lr_cash_printer_name = record.env._("Sin impresora de recibos")
                record.lr_cash_printer_ip = False
                record.lr_cash_printer_lna = False
                record.lr_cash_printer_cashdrawer = False
                record.lr_cash_printer_paper = False
                record.lr_cash_printer_timeout = False
                continue
            record.lr_cash_printer_name = printer.name
            record.lr_cash_printer_ip = printer.printer_ip or False
            record.lr_cash_printer_lna = record.env._("Si") if printer.use_lna else record.env._("No")
            record.lr_cash_printer_cashdrawer = (
                record.env._("Si") if printer.use_cashdrawer else record.env._("No")
            )
            record.lr_cash_printer_paper = paper_labels.get(printer.paper_size, printer.paper_size)
            record.lr_cash_printer_timeout = "%s ms" % printer.timeout

    def _lr_write_check(self, field_name):
        if not self._lr_is_manager():
            raise AccessError(
                self.env._("Necesitas permisos de encargado para marcar el checklist del POS.")
            )
        params = self.env["ir.config_parameter"].sudo()
        key = CHECK_PARAMS[field_name]
        for record in self:
            if record.pos_config_id:
                params.set_bool(
                    "%s.%s" % (key, record.pos_config_id.id), record[field_name]
                )

    def _inverse_lr_check_printers(self):
        self._lr_write_check("lr_check_printers")

    def _inverse_lr_check_test_sale(self):
        self._lr_write_check("lr_check_test_sale")

    def _inverse_lr_check_pins(self):
        self._lr_write_check("lr_check_pins")

    def _inverse_lr_check_reports(self):
        self._lr_write_check("lr_check_reports")

    def _lr_is_manager(self):
        return lr_is_manager(self.env.user)

    def _lr_check_manager(self):
        if not self._lr_is_manager():
            raise AccessError(
                self.env._("Necesitas permisos de encargado para gestionar la configuracion del POS.")
            )

    @api.private
    def lr_build_config_payload(self):
        """Build the v1 backup payload for ``pos_config_id`` (also used by the in-POS console)."""
        self.ensure_one()
        config = self.pos_config_id
        params = self.env["ir.config_parameter"].sudo()
        cfg_values = config.read(EXPORT_CONFIG_FIELDS, load=False)[0] if config else {}
        cfg_values["id"] = config.id
        suffix = ".%s" % config.id if config else ""
        check_params = {
            row["key"]: row["value"]
            for row in params.search(
                [("key", "like", "la_recaida.pos_config.check.%")]
            ).read(["key", "value"])
            if row["key"].startswith("la_recaida.pos_config.check.")
            and row["key"].endswith(suffix)
        }
        return {
            "format": "la_recaida_pos_config.v1",
            "pos.config": cfg_values,
            "kds.printer": self.env["kds.printer"]
            .search([("company_id", "in", (config.company_id.id, False))])
            .read(PRINTER_FIELDS, load=False),
            "pos.category": self.env["pos.category"].search([]).read(CATEGORY_FIELDS, load=False),
            "ir.config_parameter": check_params,
        }

    def action_lr_open_pos_inventory(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Inventario y recetas"),
            "res_model": "pos.config",
            "res_id": self.pos_config_id.id,
            "view_mode": "form",
        }

    def action_lr_open_pos_standard(self):
        self.ensure_one()
        # pos_standard depende de pos_config: declararlo aquí sería un ciclo.
        # Si no está instalado, el botón debe explicarlo, no reventar por xmlid.
        xmlid = "la_recaida_pos_standard.lr_pos_standard_action"
        if not self.env.ref(xmlid, raise_if_not_found=False):
            raise UserError(
                self.env._("El estándar operativo del POS no está instalado.")
            )
        return self.env["ir.actions.actions"]._for_xml_id(xmlid)

    def action_lr_export(self):
        self.ensure_one()
        self._lr_check_manager()
        payload = self.lr_build_config_payload()
        filename = "la_recaida_pos_config_%s.json" % (self.pos_config_id.id or 0)
        wizard = self.env["lr.config.export"].create(
            {
                "name": filename,
                "data": BinaryBytes(
                    json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"),
                    filename=filename,
                ),
            }
        )
        return {
            "type": "ir.actions.act_url",
            "url": "/web/content/lr.config.export/%s/data/%s?download=true"
            % (wizard.id, filename),
            "target": "self",
        }

    def action_lr_import(self):
        self._lr_check_manager()
        return {
            "type": "ir.actions.act_window",
            "res_model": "lr.config.import",
            "view_mode": "form",
            "target": "new",
            "name": self.env._("Importar configuracion POS"),
        }
