from unittest import SkipTest

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestPosConfigGuard(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.env["pos.config"].search([], limit=1)
        if not cls.config:
            raise SkipTest("No POS configuration in the test database")
        company = cls.config.company_id
        common = {
            "company_id": company.id,
            "company_ids": [(6, 0, [company.id])],
        }
        cls.cashier = new_test_user(
            cls.env,
            login="qa_lr_config_guard_cashier",
            groups="base.group_user,point_of_sale.group_pos_user",
            **common,
        )
        cls.manager = new_test_user(
            cls.env,
            login="qa_lr_config_guard_manager",
            groups="base.group_user,point_of_sale.group_pos_manager",
            **common,
        )

    def test_cashier_cannot_change_sensitive_config_fields(self):
        protected = (
            {"iface_tipproduct": False},
            {"tip_product_id": False},
            {"set_tip_after_payment": False},
            {"lr_audit_void_max_pct": 1.0},
            {"lr_audit_comp_max_pct": 1.0},
            {"lr_audit_review_required": False},
            {"lr_audit_retention_years": 6},
            {"supervised_employee_ids": [(6, 0, [])]},
            {"manager_employee_ids": [(6, 0, [])]},
            {"lr_standard_id": False},
            {"lr_split_enabled": False},
            {"lr_auto_86": False},
            {"lr_inventory_enabled": False},
            {"module_pos_hr": False},
            {"session_closing_mode": "closing"},
        )
        for vals in protected:
            with self.assertRaises(AccessError, msg="No se bloqueo %s" % vals):
                self.config.with_user(self.cashier).write(vals)

    def test_manager_can_change_sensitive_config_fields(self):
        self.config.with_user(self.manager).write(
            {"lr_audit_void_max_pct": 7.5}
        )
        self.assertEqual(self.config.lr_audit_void_max_pct, 7.5)
