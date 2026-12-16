from unittest import SkipTest

from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestPosConfigValidations(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.env["pos.config"].search([], limit=1)
        if not cls.config:
            raise SkipTest("No POS configuration in the test database")

    def _sale_tax(self):
        tax = self.env["account.tax"].search(
            [
                ("company_id", "=", self.config.company_id.id),
                ("type_tax_use", "=", "sale"),
            ],
            limit=1,
        )
        if not tax:
            tax = self.env["account.tax"].create(
                {
                    "name": "QA IVA propina",
                    "amount": 16.0,
                    "type_tax_use": "sale",
                    "company_id": self.config.company_id.id,
                }
            )
        return tax

    def _tip_template(self, name, tax=None):
        vals = {
            "name": name,
            "default_code": "TIPS",
            "available_in_pos": True,
            "list_price": 0.0,
            "company_id": self.config.company_id.id,
            "taxes_id": [(6, 0, [tax.id])] if tax else [(6, 0, [])],
        }
        return self.env["product.template"].create(vals)

    def test_iface_tax_included_total_allowed(self):
        self.config.write({"iface_tax_included": "total"})
        self.assertEqual(self.config.iface_tax_included, "total")

    def test_iface_tax_included_subtotal_rejected(self):
        self.config.write({"iface_tax_included": "total"})
        with self.assertRaises(ValidationError):
            self.config.write({"iface_tax_included": "subtotal"})
        self.assertEqual(self.config.iface_tax_included, "total")

    def test_tip_requires_product(self):
        with self.assertRaises(ValidationError):
            self.env["pos.config"].create(
                {
                    "name": "POS QA sin propina",
                    "company_id": self.config.company_id.id,
                    "journal_id": self.config.journal_id.id,
                    "closing_journal_id": self.config.closing_journal_id.id,
                    "iface_tipproduct": True,
                    "tip_product_id": False,
                }
            )

    def test_tip_product_with_tax_rejected(self):
        taxed = self._tip_template("Propina QA gravada", self._sale_tax())
        self.config.write({"iface_tipproduct": False})
        with self.assertRaises(ValidationError):
            self.config.write(
                {
                    "iface_tipproduct": True,
                    "tip_product_id": taxed.product_variant_id.id,
                }
            )

    def test_tip_product_without_tax_allowed(self):
        clean = self._tip_template("Propina QA limpia")
        self.config.write({"iface_tipproduct": False})
        self.config.write(
            {
                "iface_tipproduct": True,
                "tip_product_id": clean.product_variant_id.id,
            }
        )
        self.assertTrue(self.config.iface_tipproduct)
        self.assertEqual(self.config.tip_product_id, clean.product_variant_id)

    def test_inactive_tip_allows_taxed_product(self):
        taxed = self._tip_template("Propina QA gravada", self._sale_tax())
        self.config.write({"iface_tipproduct": False})
        self.config.write({"tip_product_id": taxed.product_variant_id.id})
        self.assertFalse(self.config.iface_tipproduct)
        self.assertEqual(self.config.tip_product_id, taxed.product_variant_id)
