from odoo import api, models
from odoo.exceptions import AccessError


class PosOrder(models.Model):
    _inherit = "pos.order"

    # Roles POS que pueden mover dinero. El comandero (supervised) toma
    # órdenes y dispara comandas, pero no cobra: el cobro es del puesto de
    # Punto de venta.
    LR_PAY_ROLES = ("cashier", "manager", "restrictive")

    # Comandos de x2many que alteran la lista de pagos de una orden.
    _LR_PAY_WRITE_COMMANDS = (0, 1, 4, 5, 6)

    def _lr_actor_employee(self, config=None):
        """Empleado actor de la petición: vinculado al usuario autenticado.

        No se confia en `current_cashier_id` del contexto como prueba de
        identidad: ese valor procede del cliente y puede ser inyectado por
        RPC. Se usa solo como pista cuando el usuario autenticado no tiene
        empleado asociado y el contexto lo proporciona explícitamente. Con
        `config`, el empleado sin usuario debe estar logueado en ESE POS.
        """
        employee = self.env.user.employee_id
        if employee:
            return employee
        cashier_id = self.env.context.get("current_cashier_id")
        if not cashier_id:
            return self.env["hr.employee"]
        employee = self.env["hr.employee"].browse(cashier_id).exists()
        if not employee:
            return self.env["hr.employee"]
        if self.env.user.lr_is_pos_manager():
            return employee
        if employee.user_id:
            return (
                employee
                if employee.user_id.id == self.env.uid
                else self.env["hr.employee"]
            )
        domain = [
            ("state", "=", "opened"),
            ("logged_employee_ids", "in", employee.id),
        ]
        if config:
            domain.append(("config_id", "=", config.id))
        logged = self.env["pos.session"].sudo().search(domain, limit=1)
        return employee if logged else self.env["hr.employee"]

    def _lr_sync_pay_role(self):
        """Rol POS del empleado que paga, si pos_hr está activo.

        Vinculado al empleado del usuario autenticado, no al contexto del
        cliente. Sin contexto valido se deniega (fail-closed): nunca manager
        por defecto.
        """
        if not self.config_id.module_pos_hr:
            return "manager"
        employee = self._lr_actor_employee(self.config_id)
        if not employee:
            return "none"
        config = self.config_id.sudo()
        role_fields = {
            "cashier": config.cashier_employee_ids,
            "manager": config.manager_employee_ids,
            "restrictive": config.restrictive_employee_ids,
        }
        for role, employees in role_fields.items():
            if employee.id in employees.ids:
                return role
        return "supervised"

    def _lr_has_pay_write_commands(self, payments):
        """Devuelve True si hay algun comando de payment_ids que altere pagos."""
        if not payments:
            return False
        for command in payments:
            if not isinstance(command, (list, tuple)) or len(command) < 1:
                continue
            if command[0] in self._LR_PAY_WRITE_COMMANDS:
                return True
        return False

    def _lr_check_pay_role(self, payments):
        """Rechaza escritura de pagos si el rol POS del actor no puede cobrar.

        Nombre propio: la_recaida_employees define _lr_check_pay_capability
        (capacidad efectiva lr_can_pay, recibe el vals completo) sobre el
        mismo modelo. Reusar ese nombre sombrea este guard en el MRO y
        cambia el contrato del argumento (lista de comandos vs dict), lo
        que rompia todo write sin payment_ids. Ambos guards conviven: rol
        aqui, capacidad efectiva alla.
        """
        if not self._lr_has_pay_write_commands(payments):
            return
        if not self.config_id.module_pos_hr:
            return
        actor = self._lr_actor_employee(self.mapped("config_id")[:1])
        if not actor:
            return
        role = self._lr_sync_pay_role()
        if role not in self.LR_PAY_ROLES:
            raise AccessError(
                self.env._(
                    "El cobro se hace en Punto de venta con un cajero."
                )
            )

    @api.model_create_multi
    def create(self, vals_list):
        # B3/A-1: al alta de orden con pagos, el actor debe poder cobrar.
        for vals in vals_list:
            self._lr_check_pay_role(vals.get("payment_ids"))
        return super().create(vals_list)

    def write(self, vals):
        self._lr_check_pay_role(vals.get("payment_ids"))
        return super().write(vals)
