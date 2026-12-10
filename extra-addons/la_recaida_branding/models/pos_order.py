from odoo import models
from odoo.exceptions import AccessError


class PosOrder(models.Model):
    _inherit = "pos.order"

    # Roles POS que pueden mover dinero. El comandero (supervised) toma
    # órdenes y dispara comandas, pero no cobra: el cobro es del puesto de
    # Punto de venta.
    LR_PAY_ROLES = ("cashier", "manager", "restrictive")

    def _lr_sync_pay_role(self):
        """Rol POS del empleado que sincroniza, si pos_hr está activo.

        Sin contexto valido se deniega (fail-closed): nunca manager por
        defecto. El empleado que sincroniza es el actor; la autoria de la
        orden la gobierna employees._lr_check_order_actor.
        """
        if not self.config_id.module_pos_hr:
            return "manager"
        cashier_id = self.env.context.get("current_cashier_id")
        if not cashier_id:
            return "none"
        employee = self.env["hr.employee"].sudo().browse(cashier_id).exists()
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

    def write(self, vals):
        payments = vals.get("payment_ids")
        if payments:
            role = self._lr_sync_pay_role()
            if role not in self.LR_PAY_ROLES:
                # Un comandero nunca registra pagos ni cierra órdenes.
                new_payments = [
                    command
                    for command in payments
                    if command[0] in (0, 1, 4)
                ]
                if new_payments:
                    raise AccessError(
                        self.env._(
                            "El cobro se hace en Punto de venta con un cajero."
                        )
                    )
        return super().write(vals)
