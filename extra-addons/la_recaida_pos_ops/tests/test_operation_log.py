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
