from odoo import api, models
from odoo.exceptions import AccessError

from ._security import _LR_SKIP_CAPACITY


class PosOrder(models.Model):
    _inherit = "pos.order"

    # Roles POS que pueden mover dinero. El comandero (supervised) toma
    # órdenes y dispara comandas, pero no cobra: el cobro es del puesto de
    # Punto de venta.
    LR_PAY_ROLES = ("cashier", "manager", "restrictive")
    _LR_PAY_WRITE_COMMANDS = (0, 1, 4, 5, 6)

    def _lr_sync_pay_role(self, config=None):
        """Rol POS del empleado que paga, si pos_hr está activo."""
        config = config or self.config_id
        if not config.module_pos_hr:
            return "manager"
        employee = self.env["hr.employee"]._lr_actor_employee(config)
        if not employee:
            return "none"
        config = config.sudo()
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
        """Devuelve True si hay algún comando de payment_ids que altere pagos."""
        if not payments:
            return False
        for command in payments:
            if not isinstance(command, (list, tuple)) or len(command) < 1:
                continue
            if command[0] in self._LR_PAY_WRITE_COMMANDS:
                return True
        return False

    def _lr_check_pay_role(self, payments, config=None):
        """Rechaza escritura de pagos si el rol POS del actor no puede cobrar.

        Fail-closed: sin actor resoluble, `_lr_sync_pay_role` devuelve
        "none" y el cobro se deniega. Solo el centinela interno de
        servidor (split, cierres) salta este guard. `config` explicito
        para `create()`, donde el recordset viene vacio.
        """
        if not self._lr_has_pay_write_commands(payments):
            return
        if self.env.context.get("lr_skip_capacity_check") is _LR_SKIP_CAPACITY:
            return
        config = config or self.config_id
        if not config.module_pos_hr:
            return
        role = self._lr_sync_pay_role(config)
        if role not in self.LR_PAY_ROLES:
            raise AccessError(
                self.env._("El cobro se hace en Punto de venta con un cajero.")
            )
        actor = self.env["hr.employee"]._lr_actor_employee(config)
        if not actor:
            raise AccessError(
                self.env._("El cobro se hace en Punto de venta con un cajero.")
            )
        actor._lr_check_pos_authorization(config, "lr_can_pay")

    def _lr_check_order_actor(self, vals):
        """`lr_can_take_orders` gobierna el cambio de lineas (B3).

        El alta de orden se valida en `create` y el cobro (`payment_ids`) no
        se bloquea aqui: el cobro es de `lr_can_pay` (branding) y la
        cancelacion de `lr_can_delete_order`.
        """
        if self.env.context.get("lr_skip_capacity_check") is _LR_SKIP_CAPACITY:
            return
        if "lines" not in vals or not self:
            return
        for order in self:
            if not order.config_id.module_pos_hr:
                continue
            config = order.config_id
            actor = self.env["hr.employee"]._lr_actor_employee(config)
            owner = order.employee_id or actor
            if not owner:
                # Un usuario POS sin actor resoluble falla cerrado; el backend
                # interno (admin/crons) conserva su camino.  
                if self.env.user.has_group("point_of_sale.group_pos_user"):
                    raise AccessError(
                        self.env._(
                            "Sin empleado valido en la sesion. Inicia sesion con tu PIN."
                        )
                    )
                continue
            # Orden de otro empleado (p.ej. sync tardia u offline): la
            # autoridad es el autor, con rol, capacidad y asistencia.
            owner._lr_check_pos_authorization(config, "lr_can_take_orders")

    def _lr_check_cancel_actor(self):
        if self.env.context.get("lr_skip_capacity_check") is _LR_SKIP_CAPACITY:
            return
        config = self.mapped("config_id")[:1]
        actor = self.env["hr.employee"]._lr_actor_employee(config)
        if actor and not actor._lr_has_capability(
            "lr_can_delete_order", config=config
        ):
            approver, reason = self.env[
                "hr.employee"
            ]._lr_approver_from_context("lr_can_delete_order", config)
            if not approver:
                raise AccessError(
                    self.env._("Solo un encargado puede cancelar la orden.")
                )
            self.env["hr.employee"]._lr_log_approval(
                "cancel_override", actor, approver, reason, order=self
            )

    def _lr_check_pay_capability(self, vals, config=None):
        """B4: el cobro respeta la capacidad efectiva, no solo el rol.

        Fail-closed: sin actor resoluble o con `lr_can_pay=False` el cobro
        se deniega, aunque el rol este en la lista de pago.
        """
        if self.env.context.get("lr_skip_capacity_check") is _LR_SKIP_CAPACITY:
            return
        payments = vals.get("payment_ids")
        if not self._lr_has_pay_write_commands(payments):
            return
        config = config or self.mapped("config_id")[:1]
        if not (config and config.module_pos_hr):
            return
        actor = self.env["hr.employee"]._lr_actor_employee(config)
        if not actor or not actor._lr_has_capability("lr_can_pay", config=config):
            raise AccessError(
                self.env._("El cobro se hace en Punto de venta con un cajero.")
            )
        # La capacidad ya se validó arriba; la autorización exige además
        # asistencia abierta, sesión y rol.
        actor._lr_check_pos_authorization(config)

    @api.model_create_multi
    def create(self, vals_list):
        # B3/A-1: al alta con pagos, rol y capacidad de cobro contra el
        # config del vals (el recordset de create viene vacio); B3: el
        # actor debe poder tomar ordenes. El POS se toma del payload (no
        # del primer config de la BD), con respaldo en la sesion.
        skip = self.env.context.get("lr_skip_capacity_check") is _LR_SKIP_CAPACITY
        for vals in vals_list:
            config = (
                self.env["pos.config"].browse(vals.get("config_id") or 0).exists()
            )
            if not config and vals.get("session_id"):
                config = (
                    self.env["pos.session"]
                    .browse(vals["session_id"])
                    .exists()
                    .config_id
                )
            self._lr_check_pay_role(vals.get("payment_ids"), config=config)
            self._lr_check_pay_capability(vals, config=config)
            if skip:
                continue
            if config and config.module_pos_hr:
                has_content = bool(vals.get("lines") or vals.get("payment_ids"))
                author = (
                    self.env["hr.employee"]
                    .browse(vals.get("employee_id") or 0)
                    .exists()
                    if has_content
                    else self.env["hr.employee"]
                )
                actor = self.env["hr.employee"]._lr_actor_employee(config)
                target = author or actor
                if target:
                    target._lr_check_pos_authorization(
                        config, "lr_can_take_orders"
                    )
                elif has_content and self.env.user.has_group(
                    "point_of_sale.group_pos_user"
                ):
                    raise AccessError(
                        self.env._(
                            "Sin empleado valido en la sesion. Inicia sesion con tu PIN."
                        )
                    )

        return super().create(vals_list)

    def write(self, vals):
        self._lr_check_order_actor(vals)
        self._lr_check_pay_role(vals.get("payment_ids"))
        self._lr_check_pay_capability(vals)
        if vals.get("state") == "cancel":
            self._lr_check_cancel_actor()
        return super().write(vals)

    def cancel_order_from_pos(self):
        """B6: la vista de ordenes del core no manda `current_cashier_id`.

        Se resuelve el actor del contexto o, si la sesion tiene un solo
        empleado logueado, de `logged_employee_ids`; despues se reinyecta en
        el contexto para que el write interno de `state='cancel'` vea al
        mismo actor. Sin actor y con llamada del POS se deniega.
        """
        if self.env.context.get("lr_skip_capacity_check") is _LR_SKIP_CAPACITY:
            return super().cancel_order_from_pos()
        config = self.mapped("config_id")[:1]
        if not config or not config.module_pos_hr:
            return super().cancel_order_from_pos()
        actor = self.env["hr.employee"]._lr_actor_employee()
        if not actor:
            logged = self.mapped("session_id.logged_employee_ids")
            if len(logged) == 1:
                actor = logged
        if not actor:
            if self.env.context.get("device_identifier"):
                raise AccessError(
                    self.env._(
                        "Sin empleado valido en la sesion. Inicia sesion con tu PIN."
                    )
                )
            return super().cancel_order_from_pos()
        # La capacidad (o el PIN de encargado) se valida en el write de
        # `state='cancel'`, que pasa por `_lr_check_cancel_actor`.
        return super(
            PosOrder, self.with_context(current_cashier_id=actor.id)
        ).cancel_order_from_pos()

    def unlink(self):
        if self.env.context.get("lr_skip_capacity_check") is not _LR_SKIP_CAPACITY:
            actor = self.env["hr.employee"]._lr_actor_employee()
            config = self.mapped("config_id")[:1]
            if actor and not actor._lr_has_capability(
                "lr_can_delete_order", config=config
            ):
                raise AccessError(
                    self.env._("Solo un encargado puede borrar la orden.")
                )
        return super().unlink()
