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

    def _order(self, qty=1):
        order, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.config,
                "line_data": [{"product_id": self.product.id, "qty": qty}],
            }
        )
        return order

    def _approval(self, reason="Cortesía autorizada"):
        return {
            "current_cashier_id": self.cashier.id,
            "lr_approver_pin_hash": hashlib.sha1(b"9876").hexdigest(),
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
        context["lr_approver_pin_hash"] = hashlib.sha1(b"0000").hexdigest()
        with self.assertRaises(AccessError):
            line.with_context(**context).write({"discount": 10})
        self.assertEqual(line.discount, 0)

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
