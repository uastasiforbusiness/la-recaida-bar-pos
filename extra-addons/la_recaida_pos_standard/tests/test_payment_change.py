from odoo import fields
from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.tests import tagged

from odoo.addons.la_recaida_employees.models._security import (
    lr_skip_capacity_context,
)


@tagged("post_install", "-at_install")
class TestCashChange(CommonPosTest):
    """Cobro en efectivo con cambio (I1, I2, I3).

    Reproduce el payload que manda el POS: un pago en efectivo mayor al total
    y ``amount_return`` negativo. El servidor debe crear el pago de cambio,
    guardar ``amount_return`` positivo y conservar:

    * Σ líneas = total (I1),
    * IVA incluido sin sumar impuesto encima (I2),
    * Σ pagos = total y cambio como pago negativo (I3).
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.pos_config_usd
        cls.config.open_ui()
        cls.pos_session = cls.config.current_session_id
        cls.pos_session.set_opening_control(0, None)
        cls.product = cls.ten_dollars_with_15_incl.product_variant_id

    def _draft_order(self, uuid):
        order, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.config,
                "order_data": {"uuid": uuid},
                "line_data": [{"product_id": self.product.id, "qty": 1}],
            }
        )
        return order

    def _pay_with_change(self, order, payment_amount, amount_return, payment_uuid):
        order_data = {
            "amount_paid": payment_amount,
            "amount_return": amount_return,
            "amount_tax": order.amount_tax,
            "amount_total": order.amount_total,
            "date_order": fields.Datetime.to_string(fields.Datetime.now()),
            "fiscal_position_id": order.fiscal_position_id.id,
            "pricelist_id": order.pricelist_id.id,
            "lines": [],
            "name": order.name,
            "session_id": order.session_id.id,
            "payment_ids": [
                [
                    0,
                    0,
                    {
                        "amount": payment_amount,
                        "name": fields.Datetime.to_string(fields.Datetime.now()),
                        "payment_method_id": self.cash_payment_method.id,
                        "uuid": payment_uuid,
                    },
                ]
            ],
            "uuid": order.uuid,
            "user_id": self.env.uid,
            "state": "paid",
        }
        self.env["pos.order"].with_context(
            **lr_skip_capacity_context()
        ).sync_from_ui([order_data])
        order.invalidate_recordset()
        return order

    def test_cash_payment_with_change_preserves_the_sale(self):
        order = self._draft_order("qa-change-0001")
        self._pay_with_change(order, 20.0, -10.0, "qa-change-pay-0001")

        self.assertEqual(order.state, "paid")
        self.assertAlmostEqual(order.amount_total, 10.0, places=2)
        self.assertAlmostEqual(order.amount_paid, 10.0, places=2)
        self.assertAlmostEqual(order.amount_return, 10.0, places=2)
        self.assertGreaterEqual(order.amount_return, 0.0)

        # El cambio es un pago negativo de efectivo, no un ingreso.
        change = order.payment_ids.filtered("is_change")
        self.assertEqual(len(change), 1)
        self.assertAlmostEqual(change.amount, -10.0, places=2)
        self.assertEqual(change.payment_method_id.type, "cash")

        self.assertAlmostEqual(
            sum(order.payment_ids.mapped("amount")), order.amount_total, places=2
        )
        self.assertAlmostEqual(
            sum(order.lines.mapped("price_subtotal_incl")),
            order.amount_total,
            places=2,
        )
        self.assertAlmostEqual(order.amount_difference, 0.0, places=2)

        # $10 con IVA 15 % incluido: el impuesto vive dentro del precio.
        self.assertAlmostEqual(order.amount_tax, 10.0 - 10.0 / 1.15, places=2)

    def test_exact_cash_has_no_change_payment(self):
        order = self._draft_order("qa-change-0002")
        self._pay_with_change(order, 10.0, 0.0, "qa-change-pay-0002")

        self.assertEqual(order.state, "paid")
        self.assertAlmostEqual(order.amount_total, 10.0, places=2)
        self.assertAlmostEqual(order.amount_paid, 10.0, places=2)
        self.assertAlmostEqual(order.amount_return, 0.0, places=2)
        self.assertFalse(order.payment_ids.filtered("is_change"))
        self.assertEqual(len(order.payment_ids), 1)
