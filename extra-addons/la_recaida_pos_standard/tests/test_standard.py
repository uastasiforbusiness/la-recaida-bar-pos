from odoo.exceptions import AccessError, UserError
from odoo.tools import mute_logger
from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.tests import new_test_user, tagged


@tagged("post_install", "-at_install")
class TestPosStandard(CommonPosTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.pos_config_usd
        cls.config.open_ui()
        cls.config.current_session_id.set_opening_control(0, None)
        cls.standard = cls.env["lr.pos.standard"].create(
            {"name": "QA estandar", "tips": False}
        )
        # Asignar el estandar aplica el mapeo; tips queda apagado para no
        # depender del producto TIPS en el resto de las pruebas.
        cls.config.lr_standard_id = cls.standard
        category = cls.env["pos.category"].create(
            {"name": "QA estandar barra", "kds_station": "bar"}
        )
        template = cls.env["product.template"].create(
            {
                "name": "QA estandar cerveza",
                "available_in_pos": True,
                "list_price": 10.0,
                "pos_categ_ids": [(6, 0, [category.id])],
            }
        )
        cls.product = template.product_variant_id

    def _order(self):
        order, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.config,
                "line_data": [
                    {
                        "product_id": self.product.id,
                        "qty": 1,
                        "price_unit": 10.0,
                        "price_subtotal": 10.0,
                        "price_subtotal_incl": 10.0,
                    }
                ],
            }
        )
        return order

    def test_toggles_reach_config(self):
        self.standard.write(
            {"split_bill": True, "inventory_86": True, "theme": "light"}
        )
        self.assertTrue(self.config.lr_split_enabled)
        self.assertTrue(self.config.lr_auto_86)
        self.assertEqual(self.config.lr_theme, "light")

        self.standard.write({"split_bill": False, "inventory_86": False})
        self.assertFalse(self.config.lr_split_enabled)
        self.assertFalse(self.config.lr_auto_86)

    def test_kds_disabled_stops_sending(self):
        self.standard.kds_enabled = False
        order = self._order()
        self.assertFalse(order.lines.kds_sent_at)
        self.assertFalse(self.env["pos.order.line"]._kds_board_lines("bar"))

        self.standard.kds_enabled = True
        order = self._order()
        self.assertTrue(order.lines.kds_sent_at)
        self.assertIn(order.lines, self.env["pos.order.line"]._kds_board_lines("bar"))

    def test_reservations_disabled_blocks_pos(self):
        self.standard.reservations = False
        with self.assertRaises(UserError):
            self.config.lr_reservation_create(self.config.id, 1, {})

    def test_tips_maps_product(self):
        # Aislar de cualquier producto TIPS activo de la base (demo u otros
        # tests): la resolucion prefiere el de menor id y podria ganar otro.
        self._clear_active_tips_products()
        template = self.env["product.template"].create(
            {
                "name": "Propina QA",
                "default_code": "TIPS",
                "available_in_pos": True,
                "list_price": 0.0,
                "company_id": self.config.company_id.id,
                "taxes_id": [(6, 0, [])],
            }
        )
        self.standard.tips = True
        self.assertTrue(self.config.iface_tipproduct)
        self.assertEqual(self.config.tip_product_id, template.product_variant_id)

        self.standard.tips = False
        self.assertFalse(self.config.iface_tipproduct)

    def _clear_active_tips_products(self):
        company = self.config.company_id
        products = self.env["product.template"].search(
            [
                ("active", "=", True),
                ("company_id", "in", [company.id, False]),
                "|",
                ("default_code", "=", "TIPS"),
                ("name", "ilike", "Tips"),
            ]
        )
        products.write({"active": False})

    def _create_tips_product(self, name, taxed=False):
        vals = {
            "name": name,
            "default_code": "TIPS",
            "available_in_pos": True,
            "list_price": 0.0,
            "company_id": self.config.company_id.id,
            "taxes_id": [(6, 0, [self.tax_fiften_incl.id])]
            if taxed
            else [(6, 0, [])],
        }
        return self.env["product.template"].create(vals)

    def test_tips_resolution_skips_taxed_products(self):
        self._clear_active_tips_products()
        taxed = self._create_tips_product("Propina QA gravada", taxed=True)
        clean = self._create_tips_product("Propina QA limpia")
        self.standard.tips = True
        self.assertTrue(self.config.iface_tipproduct)
        self.assertEqual(self.config.tip_product_id, clean.product_variant_id)
        self.assertNotEqual(self.config.tip_product_id, taxed.product_variant_id)

    def test_standard_turns_tips_off_without_clean_tip_product(self):
        self._clear_active_tips_products()
        self._create_tips_product("Propina QA gravada", taxed=True)
        with mute_logger("odoo.addons.la_recaida_pos_standard.models.pos_config"):
            self.standard.tips = True
        self.assertFalse(self.config.iface_tipproduct)

    def test_config_without_standard_keeps_native_behavior(self):
        self.config.lr_standard_id = False
        self.assertTrue(self.config._lr_standard_flag("kds_enabled"))
        order = self._order()
        self.assertTrue(order.lines.kds_sent_at)

    def test_tips_resolution_prefers_company_specific_then_lowest_id(self):
        shared = self.env["product.template"].create(
            {
                "name": "Propina compartida QA",
                "default_code": "TIPS",
                "available_in_pos": True,
                "list_price": 0.0,
                "company_id": self.config.company_id.id,
                "taxes_id": [(6, 0, [])],
            }
        )
        shared.write({"company_id": False})
        specific = self.env["product.template"].create(
            {
                "name": "Propina empresa QA",
                "default_code": "TIPS",
                "available_in_pos": True,
                "list_price": 0.0,
                "company_id": self.config.company_id.id,
                "taxes_id": [(6, 0, [])],
            }
        )
        name_only = self.env["product.template"].create(
            {
                "name": "Tips",
                "available_in_pos": True,
                "list_price": 0.0,
                "company_id": self.config.company_id.id,
                "taxes_id": [(6, 0, [])],
            }
        )
        self.standard.tips = True
        self.assertEqual(self.config.tip_product_id, specific.product_variant_id)
        specific.active = False
        self.standard.tips = False
        self.standard.tips = True
        # Misma prioridad que scripts/tip_product_utils.py: la específica de
        # la compañía gana sobre la compartida aunque no tenga default_code.
        self.assertEqual(self.config.tip_product_id, name_only.product_variant_id)
        name_only.active = False
        self.standard.tips = False
        self.standard.tips = True
        self.assertEqual(self.config.tip_product_id, shared.product_variant_id)

    def test_kds_hook_follows_standard_flag(self):
        self.standard.kds_enabled = False
        self.assertFalse(self.config._lr_kds_allowed())
        self.standard.kds_enabled = True
        self.assertTrue(self.config._lr_kds_allowed())

    def test_pos_cashier_reads_standard_without_write(self):
        company = self.standard.company_id
        user = new_test_user(
            self.env,
            login="qa_standard_cashier",
            groups="base.group_user,point_of_sale.group_pos_user",
            company_id=company.id,
            company_ids=[(6, 0, [company.id])],
        )
        self.env.invalidate_all()
        standard = self.standard.with_user(user)
        self.assertEqual(standard.name, self.standard.name)
        with self.assertRaises(AccessError):
            standard.write({"kds_enabled": False})
