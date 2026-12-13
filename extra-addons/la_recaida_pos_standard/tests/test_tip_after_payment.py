from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestTipAfterPayment(CommonPosTest):
    """Propina después del cobro (I5).

    El flujo nativo agrega una línea del producto TIPS a una orden ya pagada,
    sin impuestos, y marca ``is_tipped``/``tip_amount``. La venta original no
    se vuelve a cobrar: el pago cubre el consumo y la propina queda separada.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.pos_config_usd

        tip_template = cls.env["product.template"].search(
            [("default_code", "=", "TIPS")], limit=1
        )
        if not tip_template:
            tip_template = cls.env["product.template"].create(
                {
                    "name": "Propina QA",
                    "default_code": "TIPS",
                    "available_in_pos": True,
                    "list_price": 0.0,
                    "taxes_id": [(5, 0)],
                }
            )
        cls.tip_product = tip_template.product_variant_id

        cls.standard = cls.env["lr.pos.standard"].create(
            {
                "name": "QA propina después del pago",
                "tips": True,
                "split_bill": False,
                "kds_enabled": False,
            }
        )
        cls.config.lr_standard_id = cls.standard
        cls.config.set_tip_after_payment = True

        beer_template = cls.env["product.template"].create(
            {
                "name": "QA cerveza 95 IVA incluido",
                "available_in_pos": True,
                "list_price": 95.0,
                "taxes_id": [(6, 0, [cls.tax_fiften_incl.id])],
                "pos_categ_ids": [(6, 0, [cls.cat_tax_fiften_incl.id])],
            }
        )
        cls.beer = beer_template.product_variant_id

        cls.config.open_ui()
        cls.session = cls.config.current_session_id
        cls.session.set_opening_control(0, None)

    def _paid_beer(self):
        order, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.config,
                "line_data": [
                    {"product_id": self.beer.id, "qty": 1, "price_unit": 95.0}
                ],
                "payment_data": [
                    {
                        "payment_method_id": self.bank_payment_method.id,
                        "amount": 95.0,
                    }
                ],
            }
        )
        order.invalidate_recordset()
        return order

    def test_tip_after_payment_does_not_tax_or_recharge_the_sale(self):
        self.assertTrue(self.config.iface_tipproduct)
        self.assertEqual(self.config.tip_product_id, self.tip_product)

        order = self._paid_beer()
        self.assertEqual(order.state, "paid")
        tax_before = order.amount_tax
        paid_before = order.amount_paid

        tip_line = self.env["pos.order.line"].create(
            {
                "order_id": order.id,
                "product_id": self.tip_product.id,
                "qty": 1.0,
                "price_unit": 20.0,
                "price_subtotal": 20.0,
                "price_subtotal_incl": 20.0,
                "tax_ids": [(5, 0)],
            }
        )
        order.write({"is_tipped": True, "tip_amount": 20.0})
        order.invalidate_recordset()

        self.assertEqual(order.state, "paid")
        self.assertTrue(order.is_tipped)
        self.assertAlmostEqual(order.tip_amount, 20.0, places=2)
        self.assertAlmostEqual(order.amount_total, 115.0, places=2)
        self.assertAlmostEqual(order.amount_paid, paid_before, places=2)
        self.assertAlmostEqual(
            order.amount_paid + order.tip_amount, order.amount_total, places=2
        )
        self.assertAlmostEqual(order.amount_tax, tax_before, places=2)
        self.assertAlmostEqual(order.amount_tax, 95.0 - 95.0 / 1.15, places=2)

        self.assertFalse(tip_line.tax_ids)
        self.assertAlmostEqual(tip_line.price_subtotal_incl, 20.0, places=2)
        self.assertAlmostEqual(
            sum(order.payment_ids.mapped("amount")), paid_before, places=2
        )
        self.assertEqual(len(order.lines), 2)

        # Recalcular (otra sincronización o reimpresión) no duplica la propina.
        order._compute_prices()
        order.invalidate_recordset()
        self.assertAlmostEqual(order.amount_total, 115.0, places=2)
        self.assertAlmostEqual(order.tip_amount, 20.0, places=2)
        self.assertEqual(len(order.lines), 2)
