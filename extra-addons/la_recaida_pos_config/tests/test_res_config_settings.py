from unittest import SkipTest

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools.binary import BinaryBytes


@tagged("post_install", "-at_install")
class TestResConfigSettings(TransactionCase):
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
        cls.manager = new_test_user(
            cls.env,
            login="qa_lr_config_manager",
            groups="base.group_user,point_of_sale.group_pos_manager",
            **common,
        )
        cls.viewer = new_test_user(
            cls.env,
            login="qa_lr_config_viewer",
            groups="base.group_user,la_recaida_pos_config.group_lr_config_viewer",
            **common,
        )
        cls.pos_manager = new_test_user(
            cls.env,
            login="qa_lr_config_pos_manager",
            groups="base.group_user,point_of_sale.group_pos_manager",
            **common,
        )

    def _params(self):
        return self.env["ir.config_parameter"].sudo()

    def _check_key(self, suffix):
        return "la_recaida.pos_config.check.%s.%s" % (suffix, self.config.id)

    def test_write_single_check_preserves_others(self):
        # The settings save flow creates a real transient record first; the
        # inverses only run on persisted records, so create (not new/write).
        params = self._params()
        for suffix in ("printers", "test_sale", "pins", "reports"):
            params.set_bool(self._check_key(suffix), True)
        self.env.invalidate_all()
        self.env["res.config.settings"].with_user(self.manager).create(
            {"pos_config_id": self.config.id, "lr_check_printers": False}
        )
        self.assertFalse(params.get_bool(self._check_key("printers"), False))
        for suffix in ("test_sale", "pins", "reports"):
            self.assertTrue(
                params.get_bool(self._check_key(suffix), False),
                "writing one check cleared %s" % suffix,
            )

    def test_viewer_cannot_write_check(self):
        self.env.invalidate_all()
        with self.assertRaises(AccessError):
            self.env["res.config.settings"].with_user(self.viewer).create(
                {"pos_config_id": self.config.id, "lr_check_pins": True}
            )

    def test_export_payload_filters_params_by_config(self):
        params = self._params()
        params.set_bool(self._check_key("printers"), True)
        params.set_bool(
            "la_recaida.pos_config.check.pins.%s" % (self.config.id + 99999), True
        )
        params.set_str("la_recaida.other.secret", "do-not-export")
        settings = self.env["res.config.settings"].new(
            {"pos_config_id": self.config.id}
        )
        exported = settings.lr_build_config_payload()["ir.config_parameter"]
        self.assertIn(self._check_key("printers"), exported)
        self.assertNotIn(
            "la_recaida.pos_config.check.pins.%s" % (self.config.id + 99999), exported
        )
        self.assertNotIn("la_recaida.other.secret", exported)

    def test_pos_manager_can_create_import_wizard(self):
        self.env.invalidate_all()
        wizard = (
            self.env["lr.config.import"]
            .with_user(self.pos_manager)
            .create({"data": BinaryBytes(b"{}", filename="qa.json")})
        )
        self.assertTrue(wizard.id)

    def test_lr_fields_reach_pos_frontend_loading(self):
        records = self.env["pos.config"]._load_pos_data_read(self.config, self.config)
        self.assertIn("lr_theme", records[0])
        self.assertIn("lr_floor_view", records[0])

    def test_viewer_can_open_panel_and_cannot_save_new_fields(self):
        employees = self.env["hr.employee"].with_user(self.viewer).search([], limit=1)
        self.assertTrue(employees, "El viewer debe poder leer empleados del POS")
        actions = (
            self.env["ir.actions.act_window"]
            .with_user(self.viewer)
            .search([], limit=1)
        )
        self.assertTrue(actions, "El viewer debe poder leer acciones de ventana")
        view = self.env["res.config.settings"].with_user(self.viewer).get_view(
            view_type="form"
        )
        self.assertIn("pos_set_maximum_difference", view["arch"])
        self.assertIn("pos_iface_group_by_categ", view["arch"])
        for field_name, value in (
            ("pos_set_maximum_difference", True),
            ("pos_amount_authorized_diff", 12.5),
            ("pos_tip_percentage_1", 10.0),
            ("pos_available_pricelist_ids", [(6, 0, [])]),
            ("pos_iface_group_by_categ", False),
            ("pos_show_category_images", False),
        ):
            with self.assertRaises(
                AccessError, msg="El viewer pudo guardar %s" % field_name
            ):
                self.env["res.config.settings"].with_user(self.viewer).create(
                    {"pos_config_id": self.config.id, field_name: value}
                )

    def test_simple_panel_adds_core_fields_and_links(self):
        arch = self.env.ref(
            "la_recaida_pos_config.res_config_settings_view_form"
        ).arch
        for name in (
            "pos_set_maximum_difference",
            "pos_amount_authorized_diff",
            "pos_tip_percentage_1",
            "pos_tip_percentage_2",
            "pos_tip_percentage_3",
            "pos_available_pricelist_ids",
            "pos_fiscal_position_ids",
            "pos_iface_group_by_categ",
            "pos_show_category_images",
        ):
            self.assertIn(name, arch)
        self.assertIn("action_lr_open_pos_inventory", arch)
        self.assertIn("action_lr_open_pos_standard", arch)
        settings = self.env["res.config.settings"].with_user(self.viewer).new(
            {"pos_config_id": self.config.id}
        )
        inventory_action = settings.action_lr_open_pos_inventory()
        self.assertEqual(inventory_action["res_model"], "pos.config")
        self.assertEqual(inventory_action["res_id"], self.config.id)
        standard_action = settings.action_lr_open_pos_standard()
        self.assertEqual(standard_action["res_model"], "lr.pos.standard")
