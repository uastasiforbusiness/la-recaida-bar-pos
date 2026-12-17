import json
import re

from odoo import fields, models
from odoo.exceptions import AccessError, UserError

from .res_config_settings import CHECK_PARAMS, EXPORT_CONFIG_FIELDS, PRINTER_FIELDS, lr_is_manager

_CHECK_SUFFIXES = "|".join(sorted({key.rsplit(".", 1)[-1] for key in CHECK_PARAMS.values()}))
CHECK_KEY_RE = re.compile(
    r"^la_recaida\.pos_config\.check\.(?:%s)\.(\d+)$" % _CHECK_SUFFIXES
)


def _is_int(value):
    return type(value) is int


class LrConfigImport(models.TransientModel):
    _name = "lr.config.import"
    _description = "Importacion de la configuracion del POS La Recaida"

    data = fields.Binary(string="Archivo JSON", required=True)
    filename = fields.Char(string="Nombre del archivo", readonly=True)

    def action_import(self):
        self.ensure_one()
        if not lr_is_manager(self.env.user):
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
        summary = self._lr_apply(payload)
        return {
            "type": "ir.actions.act_window_close",
            "effect": {
                "type": "success",
                "message": self.env._(
                    "Configuracion importada: %(config)s POS, %(printers)s impresoras, "
                    "%(categories)s categorias y %(params)s parametros.",
                    **summary,
                ),
                "fadeout": "slow",
            },
        }

    def _lr_invalid(self, detail):
        raise UserError(
            self.env._("El archivo no es valido para importar: %s.", detail)
        )

    def _lr_validate_config_values(self, config, values):
        for key, value in values.items():
            field = config._fields[key]
            valid = True
            if field.type == "boolean":
                valid = type(value) is bool
            elif field.type in ("char", "text"):
                valid = value is False or isinstance(value, str)
            elif field.type == "selection":
                options = (
                    [option[0] for option in field.selection]
                    if isinstance(field.selection, (list, tuple))
                    else []
                )
                valid = value is False or value in options
            elif field.type == "integer":
                valid = value is False or _is_int(value)
            elif field.type == "float":
                valid = value is False or (
                    isinstance(value, (int, float)) and not isinstance(value, bool)
                )
            else:
                valid = False
            if not valid:
                self._lr_invalid(
                    self.env._("valor no valido para %(field)s", field=key)
                )

    def _lr_validate_printer_values(self, values):
        for key, value in values.items():
            if key in ("name", "ip"):
                valid = isinstance(value, str) and bool(value)
            elif key == "station":
                valid = value in ("bar", "kitchen")
            elif key == "port":
                valid = _is_int(value) and 1 <= value <= 65535
            elif key in ("auto_print", "active"):
                valid = type(value) is bool
            else:
                valid = False
            if not valid:
                self._lr_invalid(
                    self.env._("valor no valido para %(field)s en una impresora", field=key)
                )

    def _lr_apply(self, payload):
        config_data = payload.get("pos.config")
        if not isinstance(config_data, dict) or not _is_int(config_data.get("id")):
            self._lr_invalid(
                self.env._("falta la seccion pos.config con un id valido")
            )
        config = self.env["pos.config"].browse(config_data["id"]).exists()
        if not config:
            self._lr_invalid(
                self.env._(
                    "la configuracion POS %(id)s del archivo no existe en esta base",
                    id=config_data["id"],
                )
            )
        if config.company_id not in self.env.companies:
            raise AccessError(self.env._("No tienes acceso a la compania de esta configuracion POS."))

        config_values = {
            key: value for key, value in config_data.items() if key in EXPORT_CONFIG_FIELDS
        }
        self._lr_validate_config_values(config, config_values)

        printers_plan = []
        printers_data = payload.get("kds.printer", [])
        if not isinstance(printers_data, list):
            self._lr_invalid(self.env._("la seccion kds.printer debe ser una lista"))
        for row in printers_data:
            if not isinstance(row, dict) or not _is_int(row.get("id")):
                self._lr_invalid(self.env._("impresora sin id valido en el archivo"))
            printer = self.env["kds.printer"].browse(row["id"]).exists()
            if not printer:
                self._lr_invalid(
                    self.env._(
                        "la impresora %(id)s del archivo no existe en esta base",
                        id=row["id"],
                    )
                )
            if not printer.company_id:
                raise AccessError(
                    self.env._(
                        "La impresora compartida no se puede cambiar desde la importacion."
                    )
                )
            if printer.company_id not in self.env.companies:
                raise AccessError(self.env._("La impresora pertenece a otra compania."))
            if printer.company_id != config.company_id:
                raise AccessError(
                    self.env._("La impresora no pertenece a este punto de venta.")
                )
            values = {key: value for key, value in row.items() if key in PRINTER_FIELDS}
            self._lr_validate_printer_values(values)
            printers_plan.append((printer, values))

        categories_plan = []
        categories_data = payload.get("pos.category", [])
        if not isinstance(categories_data, list):
            self._lr_invalid(self.env._("la seccion pos.category debe ser una lista"))
        station_field = self.env["pos.category"]._fields["kds_station"]
        station_options = [option[0] for option in station_field.selection]
        for row in categories_data:
            if not isinstance(row, dict) or not _is_int(row.get("id")):
                self._lr_invalid(self.env._("categoria sin id valido en el archivo"))
            if row.get("kds_station") not in station_options:
                self._lr_invalid(self.env._("estacion KDS no valida en una categoria"))
            category = self.env["pos.category"].browse(row["id"]).exists()
            if not category:
                self._lr_invalid(
                    self.env._(
                        "la categoria %(id)s del archivo no existe en esta base",
                        id=row["id"],
                    )
                )
            categories_plan.append((category, row["kds_station"]))

        params_plan = []
        params_data = payload.get("ir.config_parameter", {})
        if not isinstance(params_data, dict):
            self._lr_invalid(self.env._("la seccion ir.config_parameter debe ser un objeto"))
        for key, value in params_data.items():
            match = CHECK_KEY_RE.match(key) if isinstance(key, str) else None
            if not match or match.group(1) != str(config.id):
                continue
            if not isinstance(value, str):
                self._lr_invalid(
                    self.env._("valor no valido para el parametro %(key)s", key=key)
                )
            params_plan.append((key, value))

        if config_values:
            # Write only real changes: the core rejects non-admin writes that
            # merely contain receipt_header/footer keys, even when unchanged.
            current = config.read(list(config_values), load=False)[0]
            config_values = {
                key: value
                for key, value in config_values.items()
                if current.get(key) != value
            }
        if config_values:
            config.write(config_values)
        for printer, values in printers_plan:
            if values:
                printer.write(values)
        for category, station in categories_plan:
            category.write({"kds_station": station})
        if params_plan:
            params = self.env["ir.config_parameter"].sudo()
            for key, value in params_plan:
                params.set_str(key, value)
        return {
            "config": 1,
            "printers": len(printers_plan),
            "categories": len(categories_plan),
            "params": len(params_plan),
        }
