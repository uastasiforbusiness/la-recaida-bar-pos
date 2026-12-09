"""Tests puros (sin Odoo) para scripts/tip_product_utils.py."""

import importlib.util
import pathlib
import unittest

_spec = importlib.util.spec_from_file_location(
    "tip_product_utils", pathlib.Path(__file__).with_name("tip_product_utils.py")
)
assert _spec is not None and _spec.loader is not None
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)


class JsonbNamesMatch(unittest.TestCase):
    def test_dict_any_language(self):
        self.assertTrue(mod.jsonb_names_match({"en_US": "Tips"}, "Tips"))
        self.assertTrue(mod.jsonb_names_match({"en_US": "X", "es_MX": "Tips"}, "tips"))

    def test_plain_string(self):
        self.assertTrue(mod.jsonb_names_match("Tips", "Tips"))
        self.assertFalse(mod.jsonb_names_match("Propinas", "Tips"))

    def test_normalization(self):
        self.assertTrue(mod.jsonb_names_match({"en_US": "  TIPS  "}, "tips"))

    def test_none_and_other_types(self):
        self.assertFalse(mod.jsonb_names_match(None, "Tips"))
        self.assertFalse(mod.jsonb_names_match(3, "Tips"))


class PickTemplate(unittest.TestCase):
    def test_none_when_no_active_or_no_match(self):
        self.assertIsNone(mod.pick_template([]))
        self.assertIsNone(
            mod.pick_template(
                [{"id": 1, "active": True, "default_code": "SRV", "names": {"en_US": "Service"}}]
            )
        )
        self.assertIsNone(
            mod.pick_template(
                [{"id": 1, "active": False, "default_code": "TIPS", "names": {"en_US": "Tips"}}]
            )
        )

    def test_inactive_template_rejected(self):
        self.assertEqual(
            1,
            mod.pick_template(
                [
                    {"id": 22, "active": False, "default_code": "TIPS", "names": {"en_US": "Tips"}},
                    {"id": 1, "active": True, "default_code": None, "names": {"en_US": "Tips"}},
                ]
            ),
        )

    def test_company_specific_wins(self):
        self.assertEqual(
            1,
            mod.pick_template(
                [
                    {"id": 2, "active": True, "default_code": "TIPS", "names": {"en_US": "Tips"}, "company_id": False},
                    {"id": 1, "active": True, "default_code": "TIPS", "names": {"en_US": "Tips"}, "company_id": 1},
                ]
            ),
        )

    def test_default_code_beats_name_only(self):
        self.assertEqual(
            2,
            mod.pick_template(
                [
                    {"id": 1, "active": True, "default_code": None, "names": {"en_US": "Tips"}, "company_id": 1},
                    {"id": 2, "active": True, "default_code": "TIPS", "names": {"en_US": "Tips"}, "company_id": 1},
                ]
            ),
        )

    def test_multilingual_spanish_name_matches(self):
        self.assertEqual(
            7,
            mod.pick_template(
                [{"id": 7, "active": True, "default_code": None, "names": {"es_MX": "Propinas", "en_US": "Tips"}}]
            ),
        )

    def test_deterministic_on_tie(self):
        self.assertEqual(
            1,
            mod.pick_template(
                [
                    {"id": 2, "active": True, "default_code": None, "names": {"en_US": "Tips"}},
                    {"id": 1, "active": True, "default_code": None, "names": {"es_MX": "Tips"}},
                ]
            ),
        )


if __name__ == "__main__":
    unittest.main()
