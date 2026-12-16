import werkzeug.exceptions
from odoo import models
from odoo.http import request
from odoo.http.session import SessionExpiredException

from odoo.addons.la_recaida_pos_admin.controllers.pos_kiosk import (
    is_pos_entry_path,
    login_terminal,
    terminal_user,
)


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    @classmethod
    def _lr_block_terminal_backend(cls, path):
        if path in ("/web", "/odoo") or path.startswith("/odoo/"):
            raise werkzeug.exceptions.Forbidden(
                "La cuenta del POS no puede entrar al backend."
            )

    @classmethod
    def _authenticate_explicit(cls, routing):
        path = request.httprequest.path if request else ""
        if request and request.session.uid:
            terminal = terminal_user(request.env)
            if terminal and request.session.uid == terminal.id:
                cls._lr_block_terminal_backend(path)
        if request and not request.session.uid and is_pos_entry_path(path):
            user = terminal_user(request.env)
            if not user:
                raise werkzeug.exceptions.ServiceUnavailable(
                    "No está configurada la cuenta POS."
                )
            login_terminal(request, request.env)
        try:
            super()._authenticate_explicit(routing)
        except SessionExpiredException:
            if request and is_pos_entry_path(path) and not request.session.uid:
                user = terminal_user(request.env)
                if user:
                    login_terminal(request, request.env)
                    return super()._authenticate_explicit(routing)
            raise
