import ast
import importlib.util
from pathlib import Path

import odoo.addons.la_recaida_pos_ops as pos_ops
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user


class TestOperationLog(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cashier = new_test_user(
            cls.env,
            login="lr_cashier_log",
            groups="base.group_user,point_of_sale.group_pos_user",
        )

    def test_log_attributes_operation_to_caller(self):
        admin = self.env.ref("base.user_admin")
        self.env.invalidate_all()
        log = (
            self.env["lr.pos.operation"]
            .with_user(self.cashier)
            .log("split_check", user_id=admin.id, payload="QA")
        )
        self.assertEqual(log.operation_type, "split_check")
        self.assertEqual(log.user_id, self.cashier)
        self.assertEqual(log.company_id, self.env.company)

    def _employees(self):
        Employee = self.env["hr.employee"].sudo()
        cashier = Employee.create({"name": "Cajero reporte"})
        manager = Employee.create({"name": "Encargado reporte"})
        return cashier, manager

    def test_approval_fields_and_report_domain(self):
        cashier, manager = self._employees()
        Operation = self.env["lr.pos.operation"]
        approval = Operation.log(
            "discount_override",
            requester_id=cashier.id,
            approver_id=manager.id,
            reason="Cortesía",
        )
        self.assertTrue(approval.is_approval)
        self.assertEqual(approval.requester_id, cashier)
        self.assertEqual(approval.approver_id, manager)
        own_action = Operation.log(
            "delete_sent_line",
            requester_id=manager.id,
            approver_id=manager.id,
        )
        self.assertFalse(own_action.is_approval)
        no_approver = Operation.log("split_check", requester_id=cashier.id)
        self.assertFalse(no_approver.is_approval)
        action = self.env.ref("la_recaida_pos_ops.action_lr_approvals_by_manager")
        self.assertEqual(action.res_model, "lr.pos.operation")
        self.assertIn(("is_approval", "=", True), ast.literal_eval(action.domain))

    def test_migration_backfills_approvers_from_payload(self):
        cashier, manager = self._employees()
        operation = self.env["lr.pos.operation"].log(
            "discount_override",
            reason="Cortesía",
            payload=(
                f"solicitante={cashier.id}:{cashier.name}; "
                f"aprobador={manager.id}:{manager.name}; discount=10"
            ),
        )
        self.assertFalse(operation.requester_id)
        self.assertFalse(operation.approver_id)
        path = (
            Path(pos_ops.__file__).parent
            / "migrations/20.0.2.0.2/backfill_approvers.py"
        )
        spec = importlib.util.spec_from_file_location(
            "backfill_approvers", path
        )
        assert spec is not None and spec.loader is not None
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        migration.migrate(self.env.cr, "20.0.2.0.1")
        self.env.invalidate_all()
        operation = operation.exists()
        self.assertEqual(operation.requester_id, cashier)
        self.assertEqual(operation.approver_id, manager)
        self.assertTrue(operation.is_approval)

    def test_preset_override_requires_manager(self):
        # El frontend ya filtra por grupo; el servidor repite la verificación
        # porque la UI no es una barrera (override de tipo tras enviar, E3).
        with self.assertRaises(AccessError):
            (
                self.env["lr.pos.operation"]
                .with_user(self.cashier)
                .lr_log_preset_override(999999, "Motivo válido")
            )

    def test_preset_override_requires_reason(self):
        manager = new_test_user(
            self.env,
            login="lr_manager_override",
            groups="base.group_user,point_of_sale.group_pos_manager",
        )
        self.env.invalidate_all()
        with self.assertRaises(ValidationError):
            (
                self.env["lr.pos.operation"]
                .with_user(manager)
                .lr_log_preset_override(999999, "   ")
            )
        # Con motivo, el siguiente filtro es la cuenta: no existe.
        with self.assertRaises(ValidationError):
            (
                self.env["lr.pos.operation"]
                .with_user(manager)
                .lr_log_preset_override(999999, "Cliente cambió a llevar")
            )
