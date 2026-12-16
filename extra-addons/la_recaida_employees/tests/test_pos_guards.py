from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.la_recaida_employees.models._security import (
    lr_skip_capacity_context,
)


@tagged("post_install", "-at_install")
class TestPosCapabilityGuards(TransactionCase):
    """Pruebas P0 de B1-B6 (plan §4.1) sobre servidor, no UI."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        journal = cls.env["account.journal"].search(
            [("company_id", "=", cls.company.id), ("type", "=", "sale")],
            limit=1,
        )
        cls.config = cls.env["pos.config"].create(
            {
                "name": "Guard POS",
                "closing_journal_id": journal.id,
                "module_pos_hr": True,
            }
        )
        cls.cashier = cls.env["hr.employee"].create({"name": "Cajero Guard"})
        cls.supervisor = cls.env["hr.employee"].create({"name": "Supervisado Guard"})
        cls.manager = cls.env["hr.employee"].create({"name": "Encargado Guard"})
        cls.unlogged_manager = cls.env["hr.employee"].create(
            {"name": "Encargado sin sesion Guard"}
        )
        cls.spare = cls.env["hr.employee"].create({"name": "Archivable Guard"})
        cls._save_role(cls.cashier, "cashier")
        cls._save_role(cls.supervisor, "supervised")
        cls._save_role(cls.manager, "manager")
        cls._save_role(cls.unlogged_manager, "manager")
        cls._save_role(cls.spare, "cashier")
        cls.session = cls.env["pos.session"].create({"config_id": cls.config.id})
        cls.session.write(
            {
                "state": "opened",
                "employee_id": cls.cashier.id,
                "logged_employee_ids": [
                    (
                        6,
                        0,
                        [cls.cashier.id, cls.supervisor.id, cls.manager.id],
                    )
                ],
            }
        )
        for employee in (cls.cashier, cls.supervisor, cls.manager):
            cls.env["hr.attendance"].create({"employee_id": employee.id})
        cls.product = cls.env["product.product"].create(
            {
                "name": "Cerveza Guard",
                "list_price": 50.0,
                "available_in_pos": True,
                "taxes_id": [(6, 0, [])],
            }
        )
        cls.order = cls.env["pos.order"].create(
            {
                "session_id": cls.session.id,
                "config_id": cls.config.id,
                "amount_tax": 0,
                "amount_total": 0,
                "amount_paid": 0,
                "amount_return": 0,
                "state": "draft",
            }
        )

    @classmethod
    def _save_role(cls, employee, role):
        cls.env["hr.employee"].lr_pos_employee_save(
            cls.config.id, employee.id, {"name": employee.name, "role": role}
        )

    def _line_vals(self, **extra):
        vals = {
            "order_id": self.order.id,
            "product_id": self.product.id,
            "name": "Cerveza Guard",
            "qty": 1.0,
            "price_unit": 50.0,
            "price_subtotal": 50.0,
            "price_subtotal_incl": 50.0,
            "tax_ids": [(6, 0, [])],
        }
        vals.update(extra)
        return vals

    def _create_line(self, employee, **extra):
        return (
            self.env["pos.order.line"]
            .with_context(current_cashier_id=employee.id)
            .create(self._line_vals(**extra))
        )

    # B1: el sync crea líneas, no solo las escribe.

    def test_b1_cashier_discount_over_limit_on_create_is_blocked(self):
        with self.assertRaises(AccessError):
            self._create_line(self.cashier, discount=10.0)

    def test_b1_supervised_cannot_create_refund_line(self):
        with self.assertRaises(AccessError):
            self._create_line(self.supervisor, qty=-1.0)

    def test_b1_supervised_cannot_create_manual_price(self):
        with self.assertRaises(AccessError):
            self._create_line(
                self.supervisor, price_type="manual", price_unit=10.0
            )

    def test_b1_manager_can_create_manual_price(self):
        line = self._create_line(
            self.manager, price_type="manual", price_unit=10.0
        )
        self.assertEqual(line.price_unit, 10.0)

    def test_b1_skip_context_allows_structural_ops(self):
        line = (
            self.env["pos.order.line"]
            .with_context(
                current_cashier_id=self.supervisor.id,
                **lr_skip_capacity_context(),
            )
            .create(self._line_vals(qty=-1.0))
        )
        self.assertEqual(line.qty, -1.0)

    def test_b1_client_boolean_context_does_not_bypass(self):
        with self.assertRaises(AccessError):
            (
                self.env["pos.order.line"]
                .with_context(
                    current_cashier_id=self.supervisor.id,
                    lr_skip_capacity_check=True,
                )
                .create(self._line_vals(qty=-1.0))
            )

    # B5: price_type distingue promo/lista de precio manual.

    def test_b5_automatic_price_on_create_is_not_blocked(self):
        line = self._create_line(
            self.supervisor, price_type="automatic", price_unit=40.0
        )
        self.assertEqual(line.price_type, "automatic")

    def test_b5_automatic_price_on_write_is_not_blocked(self):
        line = self._create_line(self.supervisor)
        line.with_context(current_cashier_id=self.supervisor.id).write(
            {"price_unit": 45.0, "price_type": "automatic"}
        )
        self.assertEqual(line.price_unit, 45.0)

    def test_b5_manual_price_write_is_blocked(self):
        line = self._create_line(self.supervisor)
        with self.assertRaises(AccessError):
            line.with_context(current_cashier_id=self.supervisor.id).write(
                {"price_unit": 45.0, "price_type": "manual"}
            )

    # B3: take_orders no bloquea el cobro.

    def test_b3_payment_write_does_not_require_take_orders(self):
        self.cashier.sudo().write({"lr_can_take_orders": False})
        # Un write sin líneas (cobro, importes) no pasa por take_orders.
        self.order.with_context(current_cashier_id=self.cashier.id).write(
            {"amount_paid": 0}
        )
        self.assertFalse(
            self.cashier._lr_has_capability(
                "lr_can_take_orders", config=self.config
            )
        )

    def test_b3_line_write_still_requires_take_orders(self):
        self.cashier.sudo().write({"lr_can_take_orders": False})
        line = self._create_line(self.supervisor)
        with self.assertRaises(AccessError):
            self.order.with_context(current_cashier_id=self.cashier.id).write(
                {"lines": [(4, line.id)]}
            )

    def test_b3_order_create_requires_take_orders(self):
        self.cashier.sudo().write({"lr_can_take_orders": False})
        with self.assertRaises(AccessError):
            self.env["pos.order"].with_context(
                current_cashier_id=self.cashier.id
            ).create(
                {
                    "session_id": self.session.id,
                    "config_id": self.config.id,
                    "amount_tax": 0,
                    "amount_total": 0,
                    "amount_paid": 0,
                    "amount_return": 0,
                    "state": "draft",
                }
            )

    # B4: rol retirado o archivado revoca capacidades.

    def test_b4_archive_from_backend_revokes_roles(self):
        self.assertIn(self.spare, self.config.cashier_employee_ids)
        self.spare.sudo().write({"active": False})
        self.assertNotIn(self.spare, self.config.cashier_employee_ids)
        self.assertFalse(
            self.spare._lr_has_capability("lr_can_pay", config=self.config)
        )

    def test_archive_removes_employee_from_all_pos_role_lists(self):
        Employee = self.env["hr.employee"].sudo()
        config = self.config.with_context(active_test=False)
        for role in ("supervised", "restrictive", "cashier", "manager"):
            employee = Employee.create({"name": "Archivar %s" % role})
            self._save_role(employee, role)
            field = "%s_employee_ids" % role
            config.invalidate_recordset()
            self.assertIn(employee.id, config[field].ids, role)
            employee.write({"active": False})
            config.invalidate_recordset()
            self.assertNotIn(employee.id, config[field].ids, role)

    def test_b4_removing_role_revokes_capabilities(self):
        self.assertTrue(
            self.cashier._lr_has_capability("lr_can_discount", config=self.config)
        )
        self._save_role(self.cashier, "none")
        self.assertFalse(
            self.cashier._lr_has_capability("lr_can_discount", config=self.config)
        )
        with self.assertRaises(AccessError):
            self._create_line(self.cashier, discount=1.0)

    def test_b4_pay_capability_override_blocks_payment(self):
        self.cashier.sudo().write({"lr_can_pay": False})
        with self.assertRaises(AccessError):
            self.order.with_context(
                current_cashier_id=self.cashier.id
            )._lr_check_pay_capability({"payment_ids": [(4, 1)]})
        self.cashier.sudo().write({"lr_can_pay": True})
        self.order.with_context(
            current_cashier_id=self.cashier.id
        )._lr_check_pay_capability({"payment_ids": [(4, 1)]})

    def test_b4_pay_capability_blocks_clear_and_set_commands(self):
        # (5, 0, 0) vacia los pagos y (6, 0, [ids]) los reemplaza: ambos
        # alteran el cobro igual que (0, 1, 4) y deben pasar el mismo guard.
        self.cashier.sudo().write({"lr_can_pay": False})
        for payload in ([(5, 0, 0)], [(6, 0, [1])]):
            with self.assertRaises(AccessError, msg="Bypass con %r" % (payload,)):
                self.order.with_context(
                    current_cashier_id=self.cashier.id
                )._lr_check_pay_capability({"payment_ids": payload})
        self.cashier.sudo().write({"lr_can_pay": True})
        for payload in ([(5, 0, 0)], [(6, 0, [1])]):
            self.order.with_context(
                current_cashier_id=self.cashier.id
            )._lr_check_pay_capability({"payment_ids": payload})

    def test_b4_pay_without_actor_is_denied(self):
        # Sin empleado actor (usuario sin empleado y sin current_cashier_id)
        # el cobro se deniega: fail-closed. El centinela interno sigue
        # permitiendo operaciones de servidor (split, cierres).
        no_actor = new_test_user(
            self.env,
            login="qa_lr_pay_no_actor",
            groups="base.group_user,point_of_sale.group_pos_user",
            company_id=self.company.id,
            company_ids=[(6, 0, [self.company.id])],
        )
        with self.assertRaises(AccessError):
            self.order.with_user(no_actor)._lr_check_pay_role([(4, 1)])
        with self.assertRaises(AccessError):
            self.order.with_context(
                current_cashier_id=False
            )._lr_check_pay_capability({"payment_ids": [(4, 1)]})
        self.order.with_user(no_actor).with_context(
            **lr_skip_capacity_context()
        )._lr_check_pay_capability({"payment_ids": [(4, 1)]})
        self.order.with_user(no_actor).with_context(
            **lr_skip_capacity_context()
        )._lr_check_pay_role([(4, 1)])

    def test_create_with_payment_requires_pay_role_and_capability(self):
        # Al crear la orden el POS puede traer pagos (sync offline): el
        # guard debe resolverse contra el config del vals, no contra el
        # recordset vacio de create().
        payment_method = self.config.payment_method_ids[:1] or self.env[
            "pos.payment.method"
        ].search([], limit=1)
        self.assertTrue(payment_method)
        vals = {
            "session_id": self.session.id,
            "config_id": self.config.id,
            "amount_tax": 0,
            "amount_total": 50.0,
            "amount_paid": 50.0,
            "amount_return": 0,
            "state": "draft",
            "payment_ids": [
                (0, 0, {"payment_method_id": payment_method.id, "amount": 50.0})
            ],
        }
        with self.assertRaises(AccessError):
            self.env["pos.order"].with_context(
                current_cashier_id=self.supervisor.id
            ).create(dict(vals))
        self.cashier.sudo().write({"lr_can_pay": False})
        with self.assertRaises(AccessError):
            self.env["pos.order"].with_context(
                current_cashier_id=self.cashier.id
            ).create(dict(vals))
        self.cashier.sudo().write({"lr_can_pay": True})
        order = self.env["pos.order"].with_context(
            current_cashier_id=self.cashier.id
        ).create(dict(vals))
        self.assertTrue(order.payment_ids)

    def test_sync_pay_role_resolves_terminal_cashier(self):
        # Rol y capacidad deben resolver al mismo actor: el operador de la
        # terminal (`current_cashier_id` + sesion abierta), no el empleado
        # del usuario autenticado. Con `current_cashier_id=False` no hay
        # actor y el rol es "none" (fail-closed).
        user = new_test_user(
            self.env,
            login="qa_lr_sync_actor_user",
            groups="base.group_user,point_of_sale.group_pos_user",
            company_id=self.company.id,
            company_ids=[(6, 0, [self.company.id])],
        )
        self.supervisor.write({"user_id": user.id})
        order = self.order.with_user(user).with_context(
            current_cashier_id=self.cashier.id
        )
        self.assertEqual(order._lr_sync_pay_role(), "cashier")
        order_no_actor = self.order.with_user(user).with_context(
            current_cashier_id=False
        )
        self.assertEqual(order_no_actor._lr_sync_pay_role(), "none")
        with self.assertRaises(AccessError):
            order_no_actor._lr_check_pay_role([(4, 1)])

    def test_write_without_payment_ids_does_not_raise(self):
        # Regresion comanda: el sync del POS escribe la orden sin pagos
        # (p. ej. partner_id al sincronizar una orden en preparacion).
        # Ese write no debe tocar el guard de cobro ni fallar.
        result = self.order.with_context(
            current_cashier_id=self.supervisor.id
        ).write({"partner_id": False})
        self.assertTrue(result)

    def test_b4_supervised_role_cannot_write_payment_even_with_capability(self):
        # Defensa en profundidad: con lr_can_pay en True, el guard de rol
        # de branding sigue impidiendo cobrar a un supervised.
        self.supervisor.sudo().write({"lr_can_pay": True})
        with self.assertRaises(AccessError):
            self.order.with_context(
                current_cashier_id=self.supervisor.id
            ).write({"payment_ids": [(4, 1)]})

    def test_b4_archive_revokes_capabilities(self):
        self.env["hr.employee"].lr_pos_employee_archive(
            self.config.id, self.spare.id, archive=True
        )
        self.assertFalse(self.spare.active)
        self.assertFalse(
            self.spare._lr_has_capability("lr_can_pay", config=self.config)
        )
        with self.assertRaises(AccessError):
            self._create_line(self.spare, discount=1.0)

    # B6: cancelar desde la vista de órdenes lleva actor.

    def test_b6_cashier_cannot_cancel_from_orders(self):
        with self.assertRaises(AccessError):
            self.order.with_context(
                current_cashier_id=self.cashier.id,
                device_identifier="guard-device",
            ).cancel_order_from_pos()

    def test_b6_manager_can_cancel_from_orders(self):
        self.order.with_context(
            current_cashier_id=self.manager.id,
            device_identifier="guard-device",
        ).cancel_order_from_pos()
        self.assertEqual(self.order.state, "cancel")

    def test_b6_single_logged_employee_is_resolved(self):
        # Sin actor en contexto, la sesión con un solo empleado resuelve el
        # actor: el cajero no tiene lr_can_delete_order y se bloquea.
        with self.assertRaises(AccessError):
            self.order.with_context(
                device_identifier="guard-device"
            ).cancel_order_from_pos()

    # B2: caja para cajero con capacidad (decisión §4.2.1).

    def test_b2_cash_move_permission_uses_actor_capability(self):
        pos_user = new_test_user(
            self.env,
            login="qa_lr_guard_cash_move",
            groups="base.group_user,point_of_sale.group_pos_user",
        )
        user = self.env["res.users"].with_user(pos_user)
        user = user.browse(pos_user.id)
        self.assertFalse(user._has_cash_move_permission())
        self.assertTrue(
            user.with_context(
                current_cashier_id=self.cashier.id
            )._has_cash_move_permission()
        )
        # El supervisado no tiene la capacidad de caja.
        self.assertFalse(
            user.with_context(
                current_cashier_id=self.supervisor.id
            )._has_cash_move_permission()
        )

    def test_b2_cash_move_requires_logged_session(self):
        # Un encargado con capacidad pero sin sesión abierta no habilita el
        # permiso extendido; el core lo cubriría por grupo, aquí se prueba
        # la rama del actor.
        self.unlogged_manager.sudo().write({"lr_can_cash_in_out": True})
        self.assertTrue(
            self.unlogged_manager._lr_has_capability(
                "lr_can_cash_in_out", config=self.config
            )
        )
        self.assertFalse(
            self.env["hr.employee"]._lr_actor_open_session(self.unlogged_manager)
        )

    def test_b6_userless_actor_requires_logged_session(self):
        intruder = self.env["hr.employee"].create({"name": "Intruso Guard"})
        user = new_test_user(
            self.env, login="qa_lr_guard_intruder", groups="base.group_user"
        )
        Employee = self.env["hr.employee"].with_user(user)
        self.assertFalse(
            Employee.with_context(
                current_cashier_id=intruder.id
            )._lr_actor_employee()
        )
        self.session.write({"logged_employee_ids": [(4, intruder.id)]})
        self.assertEqual(
            Employee.with_context(
                current_cashier_id=intruder.id
            )._lr_actor_employee(self.config),
            intruder,
        )
        other_config = self.env["pos.config"].create(
            {
                "name": "Otro POS Guard",
                "closing_journal_id": self.config.closing_journal_id.id,
            }
        )
        self.assertFalse(
            Employee.with_context(
                current_cashier_id=intruder.id
            )._lr_actor_employee(other_config)
        )


