import json
from unittest import SkipTest

from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools.binary import BinaryBytes

FORMAT = "la_recaida_pos_config.v1"


@tagged("post_install", "-at_install")
class TestLrConfigImport(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.env["pos.config"].search([], limit=1)
        if not cls.config:
            raise SkipTest("No POS configuration in the test database")
        company = cls.config.company_id
        cls.manager = new_test_user(
            cls.env,
            login="qa_lr_import_manager",
            groups="base.group_user,point_of_sale.group_pos_manager",
            company_id=company.id,
            company_ids=[(6, 0, [company.id])],
        )
        cls.printer = cls.env["kds.printer"].create(
            {
                "name": "QA Import Printer",
                # No se usa loopback: kds.printer solo acepta IP privada de red.
                "ip": "10.0.0.5",
                "company_id": company.id,
            }
        )

    def _wizard(self, payload):
        raw = json.dumps(payload).encode("utf-8")
        self.env.invalidate_all()
        return (
            self.env["lr.config.import"]
            .with_user(self.manager)
            .create({"data": BinaryBytes(raw, filename="qa_import.json")})
        )

    def _import(self, payload):
        return self._wizard(payload).action_import()

    def _base(self, **extra):
        payload = {"format": FORMAT, "pos.config": {"id": self.config.id}}
        payload.update(extra)
        return payload

    def test_missing_pos_config_section_is_rejected(self):
        with self.assertRaises(UserError):
            self._import({"format": FORMAT, "kds.printer": []})

    def test_boolean_config_id_is_rejected(self):
        payload = {"format": FORMAT, "pos.config": {"id": True, "name": "QA Bool"}}
        with self.assertRaises(UserError):
            self._import(payload)
        self.assertNotEqual(self.config.name, "QA Bool")

    def test_nonexistent_config_id_is_rejected(self):
        payload = {"format": FORMAT, "pos.config": {"id": 999999999}}
        with self.assertRaises(UserError):
            self._import(payload)

    def test_unchanged_receipt_header_does_not_block_manager_import(self):
        self.config.write({"receipt_header": "QA Header"})
        payload = {
            "format": FORMAT,
            "pos.config": {
                "id": self.config.id,
                "name": "QA Imported 2",
                "receipt_header": "QA Header",
                "receipt_footer": self.config.receipt_footer or False,
            },
        }
        self._import(payload)
        self.assertEqual(self.config.name, "QA Imported 2")
        self.assertEqual(self.config.receipt_header, "QA Header")

    def test_manager_cannot_change_receipt_header_via_import(self):
        payload = {
            "format": FORMAT,
            "pos.config": {"id": self.config.id, "receipt_header": "QA New"},
        }
        with self.assertRaises(AccessError):
            self._import(payload)

    def test_valid_config_change_is_applied(self):
        self._import(
            {"format": FORMAT, "pos.config": {"id": self.config.id, "name": "QA Imported"}}
        )
        self.assertEqual(self.config.name, "QA Imported")

    def test_invalid_printer_station_is_rejected_without_writes(self):
        payload = self._base(
            **{"kds.printer": [{"id": self.printer.id, "station": "roof"}]}
        )
        with self.assertRaises(UserError):
            self._import(payload)
        self.assertEqual(self.printer.station, "bar")

    def test_invalid_printer_port_is_rejected(self):
        for port in (0, 70000, "9100", True):
            with self.subTest(port=port):
                payload = self._base(
                    **{"kds.printer": [{"id": self.printer.id, "port": port}]}
                )
                with self.assertRaises(UserError):
                    self._import(payload)
                self.assertEqual(self.printer.port, 9100)

    def test_params_whitelist_applies_only_target_config_checks(self):
        params = self.env["ir.config_parameter"].sudo()
        target_key = "la_recaida.pos_config.check.pins.%s" % self.config.id
        other_key = "la_recaida.pos_config.check.pins.%s" % (self.config.id + 99999)
        payload = self._base(
            **{
                "ir.config_parameter": {
                    target_key: "true",
                    other_key: "true",
                    "la_recaida.other.secret": "x",
                }
            }
        )
        self._import(payload)
        self.assertTrue(params.get_bool(target_key, False))
        self.assertFalse(params.search([("key", "=", other_key)]))
        self.assertFalse(params.search([("key", "=", "la_recaida.other.secret")]))
