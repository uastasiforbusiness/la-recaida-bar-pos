import hashlib

from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.exceptions import AccessError
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestApprovalsR15(CommonPosTest):
    """R15: el encargado autoriza con su PIN sin cambiar de cajero."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.pos_config_usd
        # Los guards de línea (employees) solo aplican en POS con personal.
        cls.config.write({"module_pos_hr": True})
        cls.config.open_ui()
        cls.session = cls.config.current_session_id
        cls.session.set_opening_control(0, None)
        cls.product = cls.ten_dollars_with_15_excl.product_variant_id
        Employee = cls.env["hr.employee"].sudo()
        cls.cashier = Employee.create({"name": "Cajero R15"})
        cls.manager = Employee.create({"name": "Encargado R15", "pin": "9876"})
        for employee, role in (
            (cls.cashier, "cashier"),
            (cls.manager, "manager"),
        ):
            cls.env["hr.employee"].lr_pos_employee_save(
                cls.config.id, employee.id, {"name": employee.name, "role": role}
            )
            cls.env["hr.attendance"].sudo().create({"employee_id": employee.id})
        cls.session.write(
            {
                "logged_employee_ids": [
                    (6, 0, [cls.cashier.id, cls.manager.id])
                ]
            }
        )
        # CommonPosTest aísla la compañía de la prueba; el catálogo de
        # auditoría se carga para la compañía principal. Copiamos el tipo de
        # salida de efectivo a la compañía de prueba para poder verificar el
        # evento real.
        Kind = cls.env["lr.audit.kind"].sudo()
        if not Kind.search_count(
            [("code", "=", "cash_out"), ("company_id", "=", cls.config.company_id.id)]
        ):
            source = Kind.search(
                [("code", "=", "cash_out"), ("company_id", "!=", cls.config.company_id.id)],
                limit=1,
            )
            if source:
                source.copy({"company_id": cls.config.company_id.id})

    def _order(self, qty=1):
        previous = self.env
        self.env = self.env(
            context={**self.env.context, "current_cashier_id": self.cashier.id}
        )
        try:
            order, _refund = self.create_backend_pos_order(
                {
                    "pos_config": self.config,
                    "order_data": {"employee_id": self.cashier.id},
                    "line_data": [{"product_id": self.product.id, "qty": qty}],
                }
            )
        finally:
            self.env = previous
        return order

    def _approval(self, reason="Cortesía autorizada"):
        return {
            "current_cashier_id": self.cashier.id,
            "lr_approver_pin": "9876",
            "lr_approval_reason": reason,
        }

    def _operations(self, operation_type):
        return self.env["lr.pos.operation"].search(
            [("operation_type", "=", operation_type)]
        )

    def test_cashier_discount_over_limit_needs_pin(self):
        order = self._order()
        line = order.lines
        with self.assertRaises(AccessError):
            line.with_context(current_cashier_id=self.cashier.id).write(
                {"discount": 10}
            )
        line.with_context(**self._approval()).write({"discount": 10})
        self.assertEqual(line.discount, 10)
        operation = self._operations("discount_override")
        self.assertEqual(len(operation), 1)
        self.assertEqual(operation.reason, "Cortesía autorizada")
        self.assertIn(f"solicitante={self.cashier.id}", operation.payload)
        self.assertIn(f"aprobador={self.manager.id}", operation.payload)
        self.assertEqual(operation.requester_id, self.cashier)
        self.assertEqual(operation.approver_id, self.manager)
        self.assertTrue(operation.is_approval)

    def test_cashier_discount_within_limit_needs_no_pin(self):
        order = self._order()
        line = order.lines
        line.with_context(current_cashier_id=self.cashier.id).write({"discount": 5})
        self.assertEqual(line.discount, 5)
        self.assertFalse(self._operations("discount_override"))

    def test_short_reason_does_not_approve(self):
        order = self._order()
        line = order.lines
        with self.assertRaises(AccessError):
            line.with_context(**self._approval(reason="no")).write({"discount": 10})
        self.assertEqual(line.discount, 0)

    def test_wrong_pin_does_not_approve(self):
        order = self._order()
        line = order.lines
        context = self._approval()
        context["lr_approver_pin"] = "0000"
        with self.assertRaises(AccessError):
            line.with_context(**context).write({"discount": 10})
        self.assertEqual(line.discount, 0)

    def _reset_pin_attempts(self):
        self.env["hr.employee"]._lr_pin_throttle(self.config, reset=True)

    def test_plain_pin_selects_the_approver(self):
        self._reset_pin_attempts()
        approver = self.env["hr.employee"]._lr_approver_from_pin(
            "9876", "lr_can_close_session", self.config
        )
        self.assertEqual(approver, self.manager)

    def test_sha1_hash_is_not_a_valid_approval(self):
        self._reset_pin_attempts()
        approver = self.env["hr.employee"]._lr_approver_from_pin(
            hashlib.sha1(b"9876").hexdigest(),
            "lr_can_close_session",
            self.config,
        )
        self.assertFalse(approver)

    def test_repeated_wrong_pins_lock_approval(self):
        self._reset_pin_attempts()
        for _attempt in range(5):
            approver = self.env["hr.employee"]._lr_approver_from_pin(
                "0000", "lr_can_close_session", self.config
            )
            self.assertFalse(approver)
        with self.assertRaises(AccessError):
            self.env["hr.employee"]._lr_approver_from_pin(
                "9876", "lr_can_close_session", self.config
            )

    def test_manager_discount_needs_no_pin(self):
        order = self._order()
        line = order.lines
        line.with_context(current_cashier_id=self.manager.id).write({"discount": 10})
        self.assertEqual(line.discount, 10)
        self.assertFalse(self._operations("discount_override"))

    def test_price_change_with_manager_pin(self):
        order = self._order()
        line = order.lines
        with self.assertRaises(AccessError):
            line.with_context(current_cashier_id=self.cashier.id).write(
                {"price_unit": 5.0, "price_type": "manual"}
            )
        line.with_context(**self._approval()).write(
            {"price_unit": 5.0, "price_type": "manual"}
        )
        self.assertAlmostEqual(line.price_unit, 5.0)
        self.assertEqual(len(self._operations("price_override")), 1)

    def test_refund_with_manager_pin(self):
        order = self._order()
        Line = self.env["pos.order.line"]
        with self.assertRaises(AccessError):
            Line.with_context(current_cashier_id=self.cashier.id).create(
                {
                    "order_id": order.id,
                    "product_id": self.product.id,
                    "qty": -1,
                    "price_unit": 10.0,
                }
            )
        Line.with_context(**self._approval()).create(
            {
                "order_id": order.id,
                "product_id": self.product.id,
                "qty": -1,
                "price_unit": 10.0,
                "tax_ids": [(6, 0, [])],
                "price_subtotal": -10.0,
                "price_subtotal_incl": -10.0,
            }
        )
        self.assertEqual(len(order.lines), 2)
        self.assertEqual(len(self._operations("refund_override")), 1)

    def test_cash_move_needs_manager_pin(self):
        # Un mesero (rol supervised) no mueve efectivo: el encargado lo
        # autoriza con su PIN desde la misma pantalla (R15 + opcion B).
        waiter = self.env["hr.employee"].sudo().create({"name": "Mesero R15"})
        self.env["hr.employee"].lr_pos_employee_save(
            self.config.id,
            waiter.id,
            {"name": waiter.name, "role": "supervised"},
        )
        self.env["hr.attendance"].sudo().create({"employee_id": waiter.id})
        # `logged_employee_ids` es un computado almacenado sin inversa:
        # se registra el login por `employee_id`, como en la caja real.
        self.session.write({"employee_id": waiter.id})
        self.assertIn(waiter, self.session.logged_employee_ids)
        context = {"current_cashier_id": waiter.id}
        with self.assertRaises(AccessError):
            self.session.with_context(**context).try_cash_in_out(
                "in", 10.0, "Cambio", False
            )
        self.assertIn(waiter, self.session.logged_employee_ids)
        # El contexto de aprobación no debe pisar al solicitante.
        approved = {**self._approval("Fondo autorizado"), **context}
        self.session.with_context(**approved).try_cash_in_out(
            "in", 10.0, "Cambio", False
        )
        operation = self._operations("cash_override")
        self.assertEqual(len(operation), 1)
        self.assertEqual(operation.reason, "Fondo autorizado")
        self.assertIn(f"solicitante={waiter.id}", operation.payload)
        self.assertIn(f"aprobador={self.manager.id}", operation.payload)
        self.assertIn("in amount=10", operation.payload)
        self.assertEqual(operation.requester_id, waiter)
        self.assertEqual(operation.approver_id, self.manager)
        self.assertTrue(operation.is_approval)
        self.assertEqual(operation.session_id, self.session)
        self.assertEqual(operation.config_id, self.config)
        event = self.env["lr.audit.event"].sudo().search(
            [
                ("kind_id.code", "=", "cash_out"),
                ("employee_id", "=", waiter.id),
            ]
        )
        self.assertEqual(len(event), 1)
        self.assertEqual(event.approver_id, self.manager)
        self.assertEqual(event.reason_note, "Fondo autorizado")
        self.assertIn(f"solicitante={waiter.id}", event.new_value)
        self.assertIn(f"aprobador={self.manager.id}", event.new_value)
        self.assertEqual(event.session_id, self.session)
        self.assertEqual(event.config_id, self.config)
        self.assertTrue(event.is_compliant)

    def test_cashier_moves_cash_without_pin(self):
        self.session.write({"employee_id": self.cashier.id})
        context = {"current_cashier_id": self.cashier.id}
        self.session.with_context(**context).try_cash_in_out(
            "out", 5.0, "Retiro", False
        )
        self.assertFalse(self._operations("cash_override"))

    def test_cancel_with_manager_pin(self):
        order = self._order()
        with self.assertRaises(AccessError):
            order.with_context(
                current_cashier_id=self.cashier.id,
                device_identifier="test",
            ).cancel_order_from_pos()
        self.assertNotEqual(order.state, "cancel")
        order.with_context(**self._approval()).cancel_order_from_pos()
        self.assertEqual(order.state, "cancel")
        operation = self._operations("cancel_override")
        self.assertEqual(len(operation), 1)
        self.assertEqual(operation.source_order_id, order)
