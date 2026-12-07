from odoo import fields, models


class LrConfigExport(models.TransientModel):
    _name = "lr.config.export"
    _description = "Exportacion de la configuracion del POS La Recaida"

    name = fields.Char(string="Nombre del archivo", readonly=True)
    data = fields.Binary(string="Archivo JSON", readonly=True)
