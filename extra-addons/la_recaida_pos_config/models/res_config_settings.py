import json

from odoo import api, fields, models
from odoo.exceptions import AccessError
from odoo.tools.binary import BinaryBytes

CHECK_PARAMS = {
    "lr_check_printers": "la_recaida.pos_config.check.printers",
    "lr_check_test_sale": "la_recaida.pos_config.check.test_sale",
    "lr_check_pins": "la_recaida.pos_config.check.pins",
    "lr_check_reports": "la_recaida.pos_config.check.reports",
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
]

PRINTER_FIELDS = ["name", "station", "ip", "port", "auto_print", "active"]
CATEGORY_FIELDS = ["name", "kds_station"]


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    lr_theme = fields.Selection(related="pos_config_id.lr_theme", readonly=False)
    lr_floor_view = fields.Selection(related="pos_config_id.lr_floor_view", readonly=False)

    lr_check_printers = fields.Boolean(
        string="Impresoras probadas", compute="_compute_lr_checks", inverse="_inverse_lr_checks"
    )
    lr_check_test_sale = fields.Boolean(
        string="Venta de prueba", compute="_compute_lr_checks", inverse="_inverse_lr_checks"
    )
    lr_check_pins = fields.Boolean(
        string="PINs asignados", compute="_compute_lr_checks", inverse="_inverse_lr_checks"
    )
    lr_check_reports = fields.Boolean(
        string="Informes revisados", compute="_compute_lr_checks", inverse="_inverse_lr_checks"
    )

    @api.depends("pos_config_id")
    def _compute_lr_checks(self):
        params = self.env["ir.config_parameter"].sudo()
        for record in self:
            config_id = record.pos_config_id.id
            for field_name, key in CHECK_PARAMS.items():
                record[field_name] = bool(config_id) and params.get_bool(
                    "%s.%s" % (key, config_id), False
                )

    def _inverse_lr_checks(self):
        if not self._lr_is_manager():
            raise AccessError(
                self.env._("Necesitas permisos de encargado para marcar el checklist del POS.")
            )
        params = self.env["ir.config_parameter"].sudo()
        for record in self:
            if not record.pos_config_id:
                continue
            for field_name, key in CHECK_PARAMS.items():
                params.set_bool("%s.%s" % (key, record.pos_config_id.id), record[field_name])

    def _lr_is_manager(self):
        return self.env.user.has_group("base.group_system") or self.env.user.has_group(
            "la_recaida_pos_config.group_lr_config_manager"
        )

    def _lr_check_manager(self):
        if not self._lr_is_manager():
            raise AccessError(
                self.env._("Necesitas permisos de encargado para gestionar la configuracion del POS.")
            )

    def _lr_build_payload(self):
        self.ensure_one()
        config = self.pos_config_id
        params = self.env["ir.config_parameter"].sudo()
        cfg_values = config.read(EXPORT_CONFIG_FIELDS, load=False)[0] if config else {}
        cfg_values["id"] = config.id
        return {
            "format": "la_recaida_pos_config.v1",
            "pos.config": cfg_values,
            "kds.printer": self.env["kds.printer"]
            .search([("company_id", "in", (config.company_id.id, False))])
            .read(PRINTER_FIELDS, load=False),
            "pos.category": self.env["pos.category"].search([]).read(CATEGORY_FIELDS, load=False),
            "ir.config_parameter": {
                row["key"]: row["value"]
                for row in params.search([("key", "like", "la_recaida.%")]).read(["key", "value"])
            },
        }

    def action_lr_export(self):
        self._lr_check_manager()
        payload = self._lr_build_payload()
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
