from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestPosReceiptTemplate(TransactionCase):
    def _values(self, **overrides):
        values = {
            "image": {"logo": False, "invoice_qr_code": False},
            "config": {
                "name": "La Recaída Bar",
                "receipt_address": False,
                "phone": False,
                "receipt_footer": "¡Gracias por su visita!",
                "receipt_header": False,
            },
            "company": {},
            "order": {
                "tracking_number": "POS/1234",
                "pos_reference": "26POS/2-2-000123",
                "state": "paid",
            },
            "extra_data": {
                "formated_date_order": "16/12/2026 17:32",
                "cashier_name": "Administrator",
                "prices": {
                    "subtotal_amount": "$ 47.41",
                    "taxes": [
                        {
                            "name": "IVA 16%",
                            "label": "IVA 16%",
                            "amount": "$ 7.59",
                            "amount_base": "$ 47.41",
                        }
                    ],
                    "total_amount": "$ 55.00",
                    "discount_amount": False,
                    "rounding_amount": False,
                },
                "change_amount": False,
            },
            "lines": [
                {
                    "qty": 1,
                    "product_data": {"display_name": "Chelada Medio"},
                    "price_subtotal_incl": "$ 55.00",
                    "customer_note": False,
                    "combo_parent_id": False,
                }
            ],
            "payments": [
                {
                    "payment_method_data": {"name": "Efectivo"},
                    "amount": "$ 55.00",
                }
            ],
            "conditions": {"basic_receipt": False},
            "preset": {"name": "Para llevar"},
            "partner": False,
        }
        values.update(overrides)
        return values

    def _render(self, **overrides):
        html = self.env["ir.qweb"]._render(
            "point_of_sale.pos_order_receipt", values=self._values(**overrides)
        )
        return str(html)

    def test_clean_receipt_content(self):
        html = self._render()
        for expected in (
            "La Recaída Bar",
            "Folio:",
            "POS/1234",
            "16/12/2026 17:32",
            "Cajero:",
            "Administrator",
            "Servicio:",
            "Para llevar",
            "Chelada Medio",
            "Subtotal",
            "$ 47.41",
            "$ 7.59",
            "TOTAL",
            "$ 55.00",
            "Efectivo",
            "¡Gracias por su visita!",
        ):
            self.assertIn(expected, html)
        self.assertEqual(html.count("IVA 16%"), 1)
        for forbidden in (
            "Powered by Odoo",
            "Need an invoice?",
            "127.0.0.1",
            "Total Items",
            "Base IVA",
            "Units",
            "Served by",
            "Ticket 26POS",
            "&lt;div&gt;",
        ):
            self.assertNotIn(forbidden, html)

    def test_logo_keeps_address_and_phone_conditional(self):
        html = self._render(
            image={"logo": "data:image/png;base64,AAAA", "invoice_qr_code": False},
            config={
                "name": "La Recaída Bar",
                "receipt_address": "Av. Juárez 123, Centro",
                "phone": "4771234567",
                "receipt_footer": "¡Gracias por su visita!",
                "receipt_header": False,
            },
        )
        self.assertIn("<img", html)
        self.assertNotIn("La Recaída Bar", html)
        self.assertIn("Av. Juárez 123, Centro", html)
        self.assertIn("Cel: 4771234567", html)

    def test_footer_fallback_and_discount_change(self):
        html = self._render(
            config={
                "name": "La Recaída Bar",
                "receipt_address": False,
                "phone": False,
                "receipt_footer": False,
                "receipt_header": False,
            },
            extra_data={
                "formated_date_order": "16/12/2026 17:32",
                "cashier_name": "Administrator",
                "prices": {
                    "subtotal_amount": "$ 42.24",
                    "taxes": [
                        {
                            "name": "IVA 16%",
                            "label": "IVA 16%",
                            "amount": "$ 6.76",
                            "amount_base": "$ 42.24",
                        }
                    ],
                    "total_amount": "$ 49.00",
                    "discount_amount": "-$ 6.00",
                    "rounding_amount": False,
                },
                "change_amount": "$ 1.00",
            },
        )
        self.assertIn("Descuento", html)
        self.assertIn("-$ 6.00", html)
        self.assertIn("Cambio", html)
        self.assertIn("$ 1.00", html)
        self.assertIn("¡Gracias por su visita!", html)
