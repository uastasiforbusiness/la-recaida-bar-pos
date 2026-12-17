from odoo import models
from odoo.exceptions import UserError

PROTECTED_LOGINS = ("admin", "pos_terminal")
PASSWORD_LOCK_ERROR = (
    "La contraseña de esta cuenta está protegida. "
    "Solo el dueño puede cambiarla con una autorización explícita."
)


class ResUsers(models.Model):
    _inherit = "res.users"

    def _lr_protected_password_users(self):
        return self.sudo().filtered(lambda user: user.login in PROTECTED_LOGINS)

    def _lr_check_password_change_allowed(self):
        # La bandera solo vale dentro de codigo de servidor (sudo). Un RPC
        # puede enviar contexto, pero no ejecutar con env.su=True.
        if self.env.su and self.env.context.get("lr_allow_password_change"):
            return
        if self._lr_protected_password_users():
            raise UserError(self.env._(PASSWORD_LOCK_ERROR))

    def write(self, vals):
        if {"password", "new_password"} & vals.keys():
            self._lr_check_password_change_allowed()
        return super().write(vals)

    def _set_password(self):
        self._lr_check_password_change_allowed()
        return super()._set_password()

    def _set_new_password(self):
        if any(user.new_password for user in self.sudo()):
            self._lr_check_password_change_allowed()
        return super()._set_new_password()

    def _change_password(self, new_passwd):
        self._lr_check_password_change_allowed()
        return super()._change_password(new_passwd)
