from odoo import http
from odoo.http import request


class PosPrinterController(http.Controller):
    @http.route("/lr/pos/usb-receipt/print", type="jsonrpc", auth="user")
    def lr_usb_receipt_print(self, printer_id, payload_b64="", open_cashbox=False):
        return request.env["pos.printer"].lr_usb_receipt_print(
            printer_id, payload_b64, open_cashbox
        )
