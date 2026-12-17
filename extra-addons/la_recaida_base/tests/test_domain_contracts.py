import unittest

from odoo.addons.la_recaida_employees.contracts import (
    MSG_NO_SHIFT,
    lr_capacity_context,
    lr_is_capacity_context,
)
from odoo.addons.la_recaida_kds.contracts import (
    lr_is_kds_context,
    lr_kds_context,
)


class TestDomainContracts(unittest.TestCase):
    def test_capacity_contract_uses_the_shared_context(self):
        context = lr_capacity_context(operation="split")

        self.assertTrue(lr_is_capacity_context(context))
        self.assertFalse(lr_is_kds_context(context))
        self.assertEqual(context["operation"], "split")

    def test_kds_contract_is_distinct_from_capacity(self):
        context = lr_kds_context(operation="state_change")

        self.assertTrue(lr_is_kds_context(context))
        self.assertFalse(lr_is_capacity_context(context))

    def test_shift_message_is_preserved(self):
        self.assertEqual(
            MSG_NO_SHIFT,
            "No puedes tomar órdenes porque no tienes un turno iniciado. "
            "Registra tu entrada y vuelve a intentarlo.",
        )


if __name__ == "__main__":
    unittest.main()
