from odoo import http
from odoo.http import request
from odoo.http.session import finalize
from werkzeug.exceptions import ServiceUnavailable

TERMINAL_LOGIN = "pos_terminal"
POS_CONFIG_ID = 2


def terminal_user(env):
    """Return the active POS-only device account, if it exists."""
    return (
        env["res.users"]
        .sudo()
        .with_context(active_test=False)
        .search(
            [("login", "=", TERMINAL_LOGIN), ("active", "=", True)],
            limit=1,
        )
    )


def is_pos_entry_path(path):
    path = path or ""
    return path in ("/pos", "/pos/ui", "/pos/web") or path.startswith(
        "/pos/ui/"
    )


def login_terminal(req, env):
    """Open a clean session for the POS-only device account."""
    user = terminal_user(env)
    if not user:
        raise ServiceUnavailable("No está configurada la cuenta POS.")
    req.session.db = req.db
    req.session["pre_login"] = user.login
    req.session["pre_uid"] = user.id
    env = env(user=user.id)
    finalize(req.session, env)
    req.update_env(user=user.id, context=req.session.context)
    return user


class PosKiosk(http.Controller):
    @http.route(["/", "/pos"], type="http", auth="none", methods=["GET"])
    def pos_entry(self, **kwargs):
        terminal = terminal_user(request.env)
        if request.session.uid:
            if terminal and request.session.uid == terminal.id:
                return request.redirect(f"/pos/ui/{POS_CONFIG_ID}", 303)
            if request.env.user and request.env.user._is_internal():
                return request.redirect("/odoo", 303)
        if not terminal:
            return request.make_response(
                "No está configurada la cuenta POS. Avisa al administrador.",
                headers=[("Content-Type", "text/plain; charset=utf-8")],
                status=503,
            )
        login_terminal(request, request.env)
        return request.redirect(f"/pos/ui/{POS_CONFIG_ID}", 303)
