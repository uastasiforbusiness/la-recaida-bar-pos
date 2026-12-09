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
