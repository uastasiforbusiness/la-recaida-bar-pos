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
            groups="base.group_user,la_recaida_pos_config.group_lr_config_manager",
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
