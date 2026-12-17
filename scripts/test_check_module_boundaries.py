import importlib.util
import ast
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).with_name("check_module_boundaries.py")


class TestModuleBoundaryChecker(unittest.TestCase):
    def test_private_import_map_contains_public_replacements(self):
        spec = importlib.util.spec_from_file_location("boundary_check", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        self.assertEqual(
            module.PRIVATE_IMPORTS[
                "odoo.addons.la_recaida_employees.models._security"
            ],
            "odoo.addons.la_recaida_employees.contracts",
        )

    def test_addon_name_is_derived_from_extra_addons_path(self):
        spec = importlib.util.spec_from_file_location("boundary_check", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        path = module.ADDONS / "la_recaida_cash" / "models" / "pos_order.py"
        self.assertEqual(module.addon_name(path), "la_recaida_cash")

    def test_phase_one_baseline_is_explicit(self):
        spec = importlib.util.spec_from_file_location("boundary_check", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        self.assertNotIn("la_recaida_cash/models/pos_order.py", module.BASELINE_IMPORTS)
        self.assertNotIn("la_recaida_pos_ops/models/split_check.py", module.BASELINE_IMPORTS)
        self.assertNotIn("la_recaida_cash/models/new_consumer.py", module.BASELINE_IMPORTS)

    def test_isolated_fixture_exposes_private_import(self):
        spec = importlib.util.spec_from_file_location("boundary_check", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        tree = ast.parse(
            "from odoo.addons.la_recaida_kds.models.pos_order_line import "
            "lr_kds_internal_context"
        )
        imports = list(module.import_targets(tree))
        self.assertEqual(
            imports[0][1], "odoo.addons.la_recaida_kds.models.pos_order_line"
        )
        self.assertIn(imports[0][1], module.PRIVATE_IMPORTS)


if __name__ == "__main__":
    unittest.main()
