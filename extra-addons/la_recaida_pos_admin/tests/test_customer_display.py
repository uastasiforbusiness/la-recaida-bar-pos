from unittest import SkipTest

from odoo import Command
from odoo.tests import HttpCase, tagged


@tagged("post_install", "-at_install")
class TestCustomerDisplay(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.env["pos.config"].search([], limit=1)
        if not cls.config:
            raise SkipTest("No POS configuration available")
        cls.token = cls.config.access_token
        cls.session = cls.config.current_session_id
        if not cls.session or cls.session.state == "closed":
            cls.session = cls.env["pos.session"].create(
                {"config_id": cls.config.id, "user_id": cls.env.user.id}
            )
        if cls.session.state != "opened":
            cls.session.write({"state": "opened"})
        cls.product = cls.env["product.product"].search(
            [("active", "=", True)], limit=1
        )
        if not cls.product:
            raise SkipTest("No product available for display tests")
        cls.config.company_id.name = "La Recaída <b>&"
        # A second config without an open session.
        cls.other_config = cls.env["pos.config"].create(
            {
                "name": "No Session Config",
                "closing_journal_id": cls.config.closing_journal_id.id,
            }
        )

    def _create_order(self, session, lines=None, table=None):
        vals = {
            "session_id": session.id,
            "config_id": session.config_id.id,
            "amount_total": 0,
            "amount_paid": 0,
            "amount_tax": 0,
            "amount_return": 0,
        }
        order = self.env["pos.order"].create(vals)
        if table:
            order.table_id = table.id
        for qty in lines or []:
            self.env["pos.order.line"].create(
                {
                    "order_id": order.id,
                    "product_id": self.product.id,
                    "qty": qty,
                    "price_unit": 100.0,
                    "price_subtotal": 100.0 * qty,
                    "price_subtotal_incl": 100.0 * qty,
                    "customer_note": "sin hielo",
                }
            )
        order.amount_total = sum(order.lines.mapped("price_subtotal_incl"))
        return order

    def _data(self, config=None, token="present", table_id=None):
        target = config or self.config
        return self.make_jsonrpc_request(
            "/lr/customer-display/data",
            {
                "config_id": target.id,
                "token": (target.access_token if token == "present" else token),
                "table_id": table_id,
            },
        )

    # ------------------------------------------------------------ JSON route

    def test_data_bad_token(self):
        self.assertFalse(self._data(token="wrong-token"))

    def test_data_absent_token(self):
        self.assertFalse(self._data(token=""))

    def test_data_no_open_session(self):
        result = self._data(config=self.other_config)
        self.assertEqual(result["lines"], [])
        self.assertEqual(result["total"], 0.0)

    def test_data_no_matching_order(self):
        result = self._data(table_id=999999)
        self.assertEqual(result["lines"], [])
        self.assertEqual(result["total"], 0.0)

    def test_data_invalid_table_id(self):
        order = self._create_order(self.session, lines=[1])
        result = self._data(table_id="not-an-int")
        self.assertEqual(result["order"], order.name if order.name != "/" else "")
        self.assertEqual(len(result["lines"]), 1)

    def test_data_bar_order(self):
        order = self._create_order(self.session, lines=[2, 1.5])
        result = self._data()
        self.assertEqual(result["order"], order.name if order.name != "/" else "")
        self.assertEqual(result["table"], "Barra")
        self.assertEqual(result["company"], "La Recaída <b>&")
        self.assertEqual(len(result["lines"]), 2)
        self.assertEqual(result["lines"][0]["qty"], 2)
        self.assertEqual(result["lines"][0]["note"], "sin hielo")
        self.assertTrue(result["total"])

    def test_data_table_order_with_table_id(self):
        if "restaurant.table" not in self.env:
            raise SkipTest("pos_restaurant not installed")
        floor = self.env["restaurant.floor"].create(
            {"name": "Salón Test", "pos_config_ids": [(Command.link(self.config.id))]}
        )
        table = self.env["restaurant.table"].create(
            {"floor_id": floor.id, "table_number": 7, "seats": 4}
        )
        order = self._create_order(self.session, lines=[3], table=table)
        result = self._data(table_id=table.id)
        self.assertEqual(result["order"], order.name if order.name != "/" else "")
        self.assertEqual(result["table"], "Mesa 7")
        self.assertEqual(len(result["lines"]), 1)

    def test_data_table_id_filters_out_other_orders(self):
        if "restaurant.table" not in self.env:
            raise SkipTest("pos_restaurant not installed")
        floor = self.env["restaurant.floor"].create(
            {
                "name": "Salón Test 2",
                "pos_config_ids": [(Command.link(self.config.id))],
            }
        )
        table = self.env["restaurant.table"].create(
            {"floor_id": floor.id, "table_number": 8, "seats": 4}
        )
        self._create_order(self.session, lines=[1])
        result = self._data(table_id=table.id)
        self.assertEqual(result["lines"], [])

    # ------------------------------------------------------------ HTTP route

    def _page(self, url):
        return self.url_open(url)

    def test_page_valid_token(self):
        self._create_order(self.session, lines=[1])
        response = self._page(f"/lr/customer-display/{self.config.id}/{self.token}")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.headers["Content-Type"])
        body = response.text
        # Escaped, never raw markup from data.
        self.assertIn("La Recaída &lt;b&gt;&amp;", body)
        self.assertNotIn("<b>", body)
        self.assertIn("sin hielo", body)

    def test_page_wrong_token(self):
        response = self._page(f"/lr/customer-display/{self.config.id}/wrong-token")
        self.assertEqual(response.status_code, 404)

    def test_page_absent_token_config(self):
        response = self._page(f"/lr/customer-display/{self.config.id}/")
        self.assertEqual(response.status_code, 404)

    def test_page_unknown_config(self):
        response = self._page(f"/lr/customer-display/999999/{self.token}")
        self.assertEqual(response.status_code, 404)

    def test_page_invalid_table_id_does_not_raise(self):
        response = self._page(
            f"/lr/customer-display/{self.config.id}/{self.token}"
            "?table_id=not-an-int"
        )
        self.assertEqual(response.status_code, 200)
