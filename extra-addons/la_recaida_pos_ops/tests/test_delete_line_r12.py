import hashlib

from odoo import fields
from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.addons.la_recaida_employees.models._security import (
    lr_skip_capacity_context,
)
from odoo.addons.la_recaida_kds.models.pos_order_line import lr_kds_internal_context
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestDeleteLineR12(CommonPosTest):
    """R12: borrar línea antes de KDS es libre; después exige encargado."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.pos_config_usd
        cls.config.open_ui()
        cls.session = cls.config.current_session_id
        cls.session.set_opening_control(0, None)
        cls.product = cls.ten_dollars_with_15_excl.product_variant_id
        # CommonPosTest corre como POS manager sin grupo de RRHH: crear un
        # empleado crea un resource.resource y exige ese grupo.
        Employee = cls.env["hr.employee"].sudo()
        cls.cashier = Employee.create({"name": "Cajero R12"})
        cls.supervisor = Employee.create({"name": "Supervisado R12"})
        cls.manager = Employee.create({"name": "Encargado R12"})
        for employee, role in (
            (cls.cashier, "cashier"),
            (cls.supervisor, "supervised"),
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

    def _mark_sent(self, line):
        line.with_context(**lr_kds_internal_context()).write(
            {"kds_sent_at": fields.Datetime.now()}
        )

    def _mark_unsent(self, line):
        # KDS marca `kds_sent_at` al crear la línea: para el caso "antes de
        # enviar" hay que devolverla a new/sin envío.
        line.with_context(**lr_kds_internal_context()).write(
            {"kds_sent_at": False, "kds_state": "new"}
        )

    def test_cashier_deletes_unsent_line(self):
        order = self._order()
        line = order.lines
        self._mark_unsent(line)
        line.with_context(current_cashier_id=self.cashier.id).unlink()
        self.assertFalse(line.exists())

    def test_supervised_deletes_unsent_line(self):
        order = self._order()
        line = order.lines
        self._mark_unsent(line)
        line.with_context(current_cashier_id=self.supervisor.id).unlink()
        self.assertFalse(line.exists())

    def test_cashier_cannot_delete_sent_line(self):
        order = self._order()
        line = order.lines
        self._mark_sent(line)
        with self.assertRaises(AccessError):
            line.with_context(current_cashier_id=self.cashier.id).unlink()
        self.assertTrue(line.exists())

    def test_manager_deletes_sent_line_and_logs_operation(self):
        order = self._order()
        line = order.lines
        self._mark_sent(line)
        line.with_context(
            current_cashier_id=self.manager.id,
            lr_delete_reason="Producto equivocado",
        ).unlink()
        self.assertFalse(line.exists())
        operation = self.env["lr.pos.operation"].search(
            [("operation_type", "=", "delete_sent_line")]
        )
        self.assertEqual(len(operation), 1)
        self.assertEqual(operation.source_order_id, order)
        self.assertEqual(operation.reason, "Producto equivocado")
        self.assertEqual(operation.qty, 1.0)
        self.assertIn("product=", operation.payload)
        self.assertEqual(operation.user_id, self.env.user)

    def test_manager_needs_reason_for_sent_line(self):
        order = self._order()
        line = order.lines
        self._mark_sent(line)
        with self.assertRaises(AccessError):
            line.with_context(current_cashier_id=self.manager.id).unlink()
        self.assertTrue(line.exists())

    def _pin_hash(self, pin):
        return hashlib.sha1(pin.encode()).hexdigest()

    def test_cashier_deletes_sent_line_with_manager_pin(self):
        self.manager.sudo().write({"pin": "4826"})
        order = self._order()
        line = order.lines
        self._mark_sent(line)
        self.env["pos.order.line"].with_context(
            current_cashier_id=self.cashier.id
        ).lr_delete_sent_line([line.id], "Producto equivocado", "4826")
        self.assertFalse(line.exists())
        operation = self.env["lr.pos.operation"].search(
            [
                ("operation_type", "=", "delete_sent_line"),
                ("reason", "=", "Producto equivocado"),
            ]
        )
        self.assertEqual(len(operation), 1)
        self.assertIn(f"solicitante={self.cashier.id}", operation.payload)
        self.assertIn(f"aprobador={self.manager.id}", operation.payload)
        self.assertEqual(operation.requester_id, self.cashier)
        self.assertEqual(operation.approver_id, self.manager)
        self.assertTrue(operation.is_approval)

    def test_wrong_manager_pin_keeps_line(self):
        self.manager.sudo().write({"pin": "4826"})
        order = self._order()
        line = order.lines
        self._mark_sent(line)
        with self.assertRaises(AccessError):
            self.env["pos.order.line"].with_context(
                current_cashier_id=self.cashier.id
            ).lr_delete_sent_line([line.id], "Producto equivocado", "0000")
        self.assertTrue(line.exists())

    def test_sha1_hash_is_not_a_valid_manager_pin(self):
        self.manager.sudo().write({"pin": "4826"})
        order = self._order()
        line = order.lines
        self._mark_sent(line)
        with self.assertRaises(AccessError):
            self.env["pos.order.line"].with_context(
                current_cashier_id=self.cashier.id
            ).lr_delete_sent_line(
                [line.id], "Producto equivocado", self._pin_hash("4826")
            )
        self.assertTrue(line.exists())

    def test_rpc_reason_is_mandatory(self):
        order = self._order()
        line = order.lines
        self._mark_sent(line)
        with self.assertRaises(ValidationError):
            self.env["pos.order.line"].with_context(
                current_cashier_id=self.cashier.id
            ).lr_delete_sent_line([line.id], "   ", False)
        self.assertTrue(line.exists())

    def test_manager_self_approves_with_reason(self):
        order = self._order()
        line = order.lines
        self._mark_sent(line)
        self.env["pos.order.line"].with_context(
            current_cashier_id=self.manager.id
        ).lr_delete_sent_line([line.id], "Producto equivocado")
        self.assertFalse(line.exists())
        operation = self.env["lr.pos.operation"].search(
            [("operation_type", "=", "delete_sent_line")]
        )
        self.assertEqual(len(operation), 1)
        self.assertIn(f"aprobador={self.manager.id}", operation.payload)

    def test_internal_caller_without_actor_deletes_sent_line(self):
        order = self._order()
        line = order.lines
        self._mark_sent(line)
        line.with_context(current_cashier_id=False).unlink()
        self.assertFalse(line.exists())

    def test_skip_context_allows_structural_delete(self):
        order = self._order()
        line = order.lines
        self._mark_sent(line)
        line.with_context(
            current_cashier_id=self.cashier.id,
            **lr_skip_capacity_context(),
        ).unlink()
        self.assertFalse(line.exists())

    def test_client_boolean_context_does_not_bypass_sent_delete(self):
        order = self._order()
        line = order.lines
        self._mark_sent(line)
        with self.assertRaises(AccessError):
            line.with_context(
                current_cashier_id=self.cashier.id,
                lr_skip_capacity_check=True,
            ).unlink()
        self.assertTrue(line.exists())
