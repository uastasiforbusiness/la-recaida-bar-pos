from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestTipRefund(CommonPosTest):
    """Venta con propina y su reversión completa en la misma sesión."""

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
                "name": "QA propina y reversa",
                "tips": True,
                "split_bill": False,
                "kds_enabled": False,
            }
        )
        cls.config.lr_standard_id = cls.standard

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

        if not cls.config.current_session_id:
            cls.config.open_ui()
        cls.session = cls.config.current_session_id
        cls.session.set_opening_control(0, None)

    def _pay(self, order):
        context = {"active_ids": order.ids, "active_id": order.id}
        wizard = (
            self.env["pos.make.payment"]
            .with_context(**context)
            .create({"payment_method_id": self.cash_payment_method.id})
        )
        wizard.with_context(**context).check()

    def test_tip_sale_and_full_refund_nets_to_zero(self):
        # El estándar mapea el producto de propina y enciende el cobro.
        self.assertTrue(self.config.iface_tipproduct)
        self.assertEqual(self.config.tip_product_id, self.tip_product)

        order, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.config,
                "line_data": [
                    {"product_id": self.beer.id, "qty": 1, "price_unit": 95.0},
                    {"product_id": self.tip_product.id, "qty": 1, "price_unit": 20.0},
                ],
            }
        )
        order.invalidate_recordset()
        beer_line = order.lines.filtered(lambda line: line.product_id == self.beer)
        tip_line = order.lines.filtered(
            lambda line: line.product_id == self.tip_product
        )
        self.assertEqual(len(order.lines), 2)
        self.assertAlmostEqual(beer_line.price_subtotal_incl, 95.0, places=2)
        self.assertAlmostEqual(tip_line.price_subtotal_incl, 20.0, places=2)
        self.assertFalse(tip_line.tax_ids)
        # IVA incluido solo sobre la cerveza; la propina no lleva impuesto.
        self.assertAlmostEqual(order.amount_total, 115.0, places=2)
        self.assertAlmostEqual(order.amount_tax, 95.0 - 95.0 / 1.15, places=2)

        self._pay(order)
        order.invalidate_recordset()
        self.assertEqual(order.state, "paid")
        self.assertAlmostEqual(order.amount_paid, 115.0, places=2)

        refund = self.env["pos.order"].browse(order.refund()["res_id"])
        refund.invalidate_recordset()
        self.assertEqual(refund.refunded_order_id, order)
        self.assertEqual(len(refund.lines), 2)
        refund_tip = refund.lines.filtered(
            lambda line: line.product_id == self.tip_product
        )
        # En Odoo el precio de la línea de reversa va positivo y el signo
        # se guarda en la cantidad.
        self.assertAlmostEqual(refund_tip.qty, -1.0, places=2)
        self.assertAlmostEqual(refund_tip.price_subtotal_incl, 20.0, places=2)
        self.assertFalse(refund_tip.tax_ids)
        self.assertAlmostEqual(refund.amount_total, -115.0, places=2)
        self.assertAlmostEqual(refund.amount_tax, -order.amount_tax, places=2)

        # El asistente propone devolver exactamente lo cobrado.
        self._pay(refund)
        refund.invalidate_recordset()
        self.assertEqual(refund.state, "paid")
        self.assertAlmostEqual(refund.amount_paid, -115.0, places=2)

        self.assertAlmostEqual(order.amount_total + refund.amount_total, 0.0, places=2)
        self.assertAlmostEqual(order.amount_tax + refund.amount_tax, 0.0, places=2)
        self.assertAlmostEqual(order.amount_paid + refund.amount_paid, 0.0, places=2)
