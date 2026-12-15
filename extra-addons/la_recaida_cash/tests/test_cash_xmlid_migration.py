from odoo.tests import TransactionCase, tagged


CASH_XMLIDS = (
    "access_lr_pos_cash_drawer_pos_user",
    "access_lr_pos_cash_drawer_manager",
    "access_lr_pos_cash_drawer_hr_manager",
    "access_lr_pos_cash_drawer_company",
    "access_lr_pos_cash_drawer_company_crud",
    "view_lr_pos_cash_drawer_list",
    "view_lr_pos_cash_drawer_form",
    "action_lr_pos_cash_drawer",
    "menu_lr_pos_cash_drawer",
)


@tagged("post_install", "-at_install")
class TestCashXmlidMigration(TransactionCase):
    def test_cash_ids_and_legacy_aliases_reference_the_same_records(self):
        data = self.env["ir.model.data"]
        for name in CASH_XMLIDS:
            current = self.env.ref(f"la_recaida_cash.{name}")
            legacy = data.search(
                [
                    ("module", "=", "la_recaida_employees"),
                    ("name", "=", name),
                ],
                limit=1,
            )
            if legacy:
                self.assertEqual(legacy.model, current._name)
                self.assertEqual(legacy.res_id, current.id)
