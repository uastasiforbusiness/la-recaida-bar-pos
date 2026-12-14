from odoo import Command, api, models

from .hr_employee_roles import CAPABILITY_FIELDS, ROLE_FIELDS


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    @api.model
    def _lr_actor_employee(self, config=None):
        """Empleado actor de la peticion: vinculado al usuario autenticado.

        current_cashier_id del contexto solo se usa como pista cuando el
        usuario autenticado no tiene empleado asociado. Nunca se confia en el
        contexto como prueba de identidad: un RPC no puede suplantar a otro
        empleado salvo que sea manager. Con `config`, el empleado sin usuario
        debe estar logueado en una sesion abierta de ESE POS.
        """
        cashier_id = self.env.context.get("current_cashier_id")
        if cashier_id is False:
            return self.env["hr.employee"]
        employee = self.env["hr.employee"].browse(cashier_id).exists()
        if self.env.user.lr_is_pos_manager() and employee:
            return employee
        employee = self.env.user.employee_id
        if employee:
            return employee
        if not cashier_id:
            return self.env["hr.employee"]
        if not employee:
            return self.env["hr.employee"]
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

    @api.model
    def _lr_actor_open_session(self, actor, config=None):
        """Sesion abierta donde el actor esta logueado (B2/B6).

        Se consulta en sudo: es una verificacion de autoridad, no una
        lectura de datos para el usuario.
        """
        if not actor:
            return self.env["pos.session"]
        domain = [("state", "=", "opened"), ("logged_employee_ids", "in", actor.id)]
        if config:
            domain.append(("config_id", "=", config.id))
        return self.env["pos.session"].sudo().search(domain, limit=1)

    @api.model
    def _lr_effective_role(self, config, employee):
        if not employee:
            return "none"
        return self._lr_role_map(config, employee).get(employee.id, "none")

    def _lr_has_capability(self, capability, config=None):
        """Capacidad efectiva: activo + rol distinto de "none" + flag.

        B4: quitar el rol o archivar al empleado revoca TODA capacidad en
        servidor, aunque el flag booleano siguiera en True. `config` permite
        evaluar el rol en el POS de la orden; sin el se usa el primer POS con
        empleados activo (comportamiento anterior).
        """
        self.ensure_one()
        if not self or not self.active:
            return False
        if config is None:
            # Sin POS explicito se busca uno donde el empleado tenga rol por
            # lista; el primer config a secas puede ser de otra sucursal y
            # devolver "none" por error.
            config = self.env["pos.config"].search(
                [
                    ("module_pos_hr", "=", True),
                    "|",
                    "|",
                    "|",
                    ("supervised_employee_ids", "in", self.id),
                    ("restrictive_employee_ids", "in", self.id),
                    ("cashier_employee_ids", "in", self.id),
                    ("manager_employee_ids", "in", self.id),
                ],
                limit=1,
            )
            if not config:
                config = self.env["pos.config"].search(
                    [("module_pos_hr", "=", True)], limit=1
                )
        if not config:
            return False
        if self._lr_effective_role(config, self) == "none":
            return False
        return bool(self[capability])

    @api.model
    def _lr_remove_pos_roles(self, config, employee):
        sudo_config = config.sudo()
        values = {}
        for field_name in ROLE_FIELDS.values():
            values[field_name] = [Command.set((sudo_config[field_name] - employee).ids)]
        sudo_config.write(values)

    def _lr_revoke_pos_access(self):
        """B4: archivar por cualquier via (RPC o RRHH) revoca acceso POS."""
        domain = [
            ("module_pos_hr", "=", True),
            "|",
            "|",
            "|",
            ("supervised_employee_ids", "in", self.ids),
            ("restrictive_employee_ids", "in", self.ids),
            ("cashier_employee_ids", "in", self.ids),
            ("manager_employee_ids", "in", self.ids),
        ]
        configs = self.env["pos.config"].sudo().search(domain)
        empty_caps = {
            **{field: False for field in CAPABILITY_FIELDS},
            "lr_discount_limit_pct": 0.0,
        }
        for employee in self:
            for config in configs:
                self._lr_remove_pos_roles(config, employee)
            employee.sudo().write(empty_caps)

    def write(self, vals):
        res = super().write(vals)
        if vals.get("active") is False:
            self._lr_revoke_pos_access()
        return res
