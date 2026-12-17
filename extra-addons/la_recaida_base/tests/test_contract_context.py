import unittest

from odoo.addons.la_recaida_base.contracts.context import (
    lr_internal_context,
    lr_is_internal,
)


class TestInternalContextContract(unittest.TestCase):
    def test_valid_context_is_recognized(self):
        context = lr_internal_context("kds", request_id="abc")

        self.assertTrue(lr_is_internal(context, "kds"))
        self.assertEqual(context["request_id"], "abc")

    def test_context_kinds_are_not_interchangeable(self):
        context = lr_internal_context("capacity")

        self.assertTrue(lr_is_internal(context, "capacity"))
        self.assertFalse(lr_is_internal(context, "kds"))

    def test_rpc_values_cannot_forge_a_context(self):
        for value in (True, 1, "capacity", object(), None):
            with self.subTest(value=value):
                self.assertFalse(
                    lr_is_internal({"lr_internal_capacity": value}, "capacity")
                )

    def test_unknown_kind_is_rejected(self):
        with self.assertRaises(ValueError):
            lr_internal_context("unknown")

    def test_missing_context_is_rejected(self):
        self.assertFalse(lr_is_internal({}, "kds"))


if __name__ == "__main__":
    unittest.main()
