from odoo.exceptions import UserError, ValidationError
from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestModifierLimits(CommonPosTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.attribute = cls.env["product.attribute"].create(
            {
                "name": "Mezcla QA",
                "create_variant": "no_variant",
                "value_ids": [
                    (0, 0, {"name": "Tónica"}),
                    (0, 0, {"name": "Soda"}),
                    (0, 0, {"name": "Agua"}),
                ],
            }
        )
        cls.mezcla_min1_max2 = cls.env["product.template.attribute.line"].create(
            {
                "product_tmpl_id": cls.env["product.template"]
                .create({"name": "Bebida QA", "available_in_pos": True})
                .id,
                "attribute_id": cls.attribute.id,
                "value_ids": [(6, 0, cls.attribute.value_ids.ids)],
                "lr_min_select": 1,
                "lr_max_select": 2,
            }
        )
        cls.template = cls.mezcla_min1_max2.product_tmpl_id
        cls.product = cls.template.product_variant_id
        cls.config = cls.pos_config_usd
        if not cls.config.current_session_id:
            cls.config.open_ui()
        cls.config.current_session_id.set_opening_control(0, None)
        cls.order = cls.env["pos.order"].create(
            {
                "company_id": cls.config.company_id.id,
                "session_id": cls.config.current_session_id.id,
                "amount_tax": 0,
                "amount_total": 10,
                "amount_paid": 0,
                "amount_return": 0,
            }
        )

    def _line(self, values):
        return self.env["pos.order.line"].create(
            {
                "order_id": self.order.id,
                "product_id": self.product.id,
                "qty": 1,
                "price_unit": 10.0,
                "price_subtotal": 10.0,
                "price_subtotal_incl": 10.0,
                "attribute_value_ids": [(6, 0, values.ids)],
            }
        )

    def test_requires_at_least_the_minimum(self):
        with self.assertRaises(UserError):
            self._line(self.env["product.template.attribute.value"])

    def test_rejects_more_than_the_maximum(self):
        values = self.mezcla_min1_max2.product_template_value_ids
        with self.assertRaises(UserError):
            self._line(values)

    def test_accepts_a_count_within_the_limits(self):
        values = self.mezcla_min1_max2.product_template_value_ids[:2]
        line = self._line(values)
        self.assertEqual(len(line.attribute_value_ids), 2)

    def test_min_cannot_exceed_max(self):
        with self.assertRaises(ValidationError):
            self.mezcla_min1_max2.write({"lr_min_select": 3})

    def test_products_without_limits_are_untouched(self):
        template = self.env["product.template"].create(
            {"name": "Sin límites QA", "available_in_pos": True}
        )
        line = self.env["pos.order.line"].create(
            {
                "order_id": self.order.id,
                "product_id": template.product_variant_id.id,
                "qty": 1,
                "price_unit": 10.0,
                "price_subtotal": 10.0,
                "price_subtotal_incl": 10.0,
            }
        )
        self.assertTrue(line)
