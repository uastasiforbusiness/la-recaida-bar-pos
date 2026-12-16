from unittest import SkipTest

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.la_recaida_pos_config.models.pos_config import (
    _LR_CONFIG_ADMIN_FIELDS,
)

# Campos sensibles del core que un cajero no debe poder escribir por ORM:
# tolerancia de cierre, margenes, token de pickup, quien es "encargado"
# ante el core, fiscalidad, ruteo de impresion, descuentos/redondeo y
# toggles de modulos/dispositivos del POS.
EXPECTED_CORE_SENSITIVE_FIELDS = (
    "amount_authorized_diff",
    "set_maximum_difference",
    "is_margins_costs_accessible_to_every_user",
    "access_token",
    "group_pos_manager_id",
    "group_pos_user_id",
    "fiscal_position_ids",
    "default_fiscal_position_id",
    "trusted_config_ids",
    "preparation_printer_ids",
    "receipt_printer_ids",
    "use_order_printer",
    "default_partner_id",
    "iface_available_categ_ids",
    "iface_group_by_categ",
    "show_category_images",
    "customer_display_bg_img",
    "customer_display_bg_img_name",
    "active",
    "available_pricelist_ids",
    "tip_percentage_1",
    "tip_percentage_2",
    "tip_percentage_3",
    "default_bill_ids",
    "use_presets",
    "default_preset_id",
    "available_preset_ids",
    "tax_regime_selection",
    "module_pos_restaurant",
    "module_pos_avatax",
    "module_pos_discount",
    "module_pos_appointment",
    "module_pos_sms",
    "other_devices",
    "preparation_devices",
    "rounding_method",
    "cash_rounding",
    "only_round_cash_method",
    "manual_discount",
    "auto_validate_electronic_payment",
)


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

    def _dummy_for(self, field_name):
        field_type = self.config._fields[field_name].type
        if field_type.endswith("2many"):
            return [(6, 0, [])]
        if field_type == "integer":
            return 7
        if field_type == "float":
            return 1.0
        return False

    def test_cashier_cannot_change_sensitive_config_fields(self):
        for field_name in _LR_CONFIG_ADMIN_FIELDS:
            with self.assertRaises(
                AccessError, msg="No se bloqueo %s" % field_name
            ):
                self.config.with_user(self.cashier).write(
                    {field_name: self._dummy_for(field_name)}
                )

    def test_core_sensitive_fields_are_admin_fields(self):
        missing = set(EXPECTED_CORE_SENSITIVE_FIELDS) - set(_LR_CONFIG_ADMIN_FIELDS)
        self.assertFalse(missing, "Faltan en _LR_CONFIG_ADMIN_FIELDS: %s" % missing)
        for field_name in EXPECTED_CORE_SENSITIVE_FIELDS:
            with self.assertRaises(
                AccessError, msg="No se bloqueo %s" % field_name
            ):
                self.config.with_user(self.cashier).write(
                    {field_name: self._dummy_for(field_name)}
                )

    def test_manager_can_change_sensitive_config_fields(self):
        self.config.with_user(self.manager).write(
            {"lr_audit_void_max_pct": 7.5}
        )
        self.assertEqual(self.config.lr_audit_void_max_pct, 7.5)
