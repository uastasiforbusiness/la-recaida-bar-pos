import json

from odoo import fields, models
from odoo.exceptions import AccessError, UserError

from .res_config_settings import EXPORT_CONFIG_FIELDS, PRINTER_FIELDS


class LrConfigImport(models.TransientModel):
    _name = "lr.config.import"
    _description = "Importacion de la configuracion del POS La Recaida"

    data = fields.Binary(string="Archivo JSON", required=True)
    filename = fields.Char(string="Nombre del archivo", readonly=True)

    def action_import(self):
        self.ensure_one()
        if not (
            self.env.user.has_group("base.group_system")
            or self.env.user.has_group("la_recaida_pos_config.group_lr_config_manager")
            or self.env.user.has_group("point_of_sale.group_pos_manager")
        ):
            raise AccessError(
                self.env._("Necesitas permisos de encargado para importar la configuracion del POS.")
            )
        raw = self.data.content if self.data else b""
        if len(raw) > 8_000_000:
            raise UserError(self.env._("El archivo es demasiado grande."))
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise UserError(self.env._("El archivo no es un JSON valido: %s", exc)) from exc
        if not isinstance(payload, dict) or payload.get("format") != "la_recaida_pos_config.v1":
            raise UserError(self.env._("Formato de archivo no reconocido."))
        self._lr_apply(payload)
        return {
            "type": "ir.actions.act_window_close",
            "effect": {
                "type": "success",
                "message": self.env._("Configuracion importada correctamente."),
                "fadeout": "slow",
            },
        }

    def _lr_apply(self, payload):
        config_data = payload.get("pos.config")
        if isinstance(config_data, dict) and isinstance(config_data.get("id"), int):
            config = self.env["pos.config"].browse(config_data["id"]).exists()
            if not config or config.company_id not in self.env.companies:
                raise AccessError(self.env._("No tienes acceso a la compania de esta configuracion POS."))
            if config:
                config.write(
                    {
                        key: value
                        for key, value in config_data.items()
                        if key in EXPORT_CONFIG_FIELDS
                    }
                )
        printers = payload.get("kds.printer")
        if isinstance(printers, list):
            for row in printers:
                if not isinstance(row, dict) or not isinstance(row.get("id"), int):
                    continue
                printer = self.env["kds.printer"].browse(row["id"]).exists()
                if printer and printer.company_id and printer.company_id not in self.env.companies:
                    raise AccessError(self.env._("La impresora pertenece a otra compania."))
                if printer:
                    printer.write(
                        {key: value for key, value in row.items() if key in PRINTER_FIELDS}
                    )
        categories = payload.get("pos.category")
        if isinstance(categories, list):
            for row in categories:
                if not isinstance(row, dict) or not isinstance(row.get("id"), int):
                    continue
                category = self.env["pos.category"].browse(row["id"]).exists()
                if category and row.get("kds_station") in ("bar", "kitchen", "none"):
                    category.write({"kds_station": row["kds_station"]})
        params_data = payload.get("ir.config_parameter")
        if isinstance(params_data, dict):
            params = self.env["ir.config_parameter"].sudo()
            for key, value in params_data.items():
                if (
                    isinstance(key, str)
                    and key.startswith("la_recaida.")
                    and isinstance(value, str)
                ):
                    params.set_str(key, value)
