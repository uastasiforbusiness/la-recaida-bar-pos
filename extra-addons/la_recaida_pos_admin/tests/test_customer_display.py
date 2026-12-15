from unittest import SkipTest
from uuid import uuid4

from odoo import Command, api
from odoo.tests import HttpCase, tagged

from odoo.addons.la_recaida_pos_admin.controllers.customer_display import LrCustomerDisplay


@tagged("post_install", "-at_install")
class TestCustomerDisplay(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        template = cls.env["pos.config"].search([], limit=1)
        if not template:
            raise SkipTest("No POS configuration available")
        cls.product = cls.env["product.product"].search(
            [("active", "=", True)], limit=1
        )
        if not cls.product:
            raise SkipTest("No product available for display tests")
        with cls.registry.cursor() as cr:
            env = api.Environment(cr, 1, {})
            template = env["pos.config"].browse(template.id)
            config = template.copy(
                {
                    "name": "Customer Display Test",
                    "access_token": uuid4().hex[:16],
                }
            )
            other_config = template.copy(
                {
                    "name": "Customer Display No Session Test",
                    "access_token": uuid4().hex[:16],
                }
            )
            session = env["pos.session"].create(
                {"config_id": config.id, "user_id": cls.env.uid}
            )
            session.write({"state": "opened"})
            token = config.access_token
            other_token = other_config.access_token
            cr.commit()
        cls.config = cls.env["pos.config"].browse(config.id)
        cls.other_config = cls.env["pos.config"].browse(other_config.id)
        cls.token = token
        cls.other_token = other_token
        cls.session = cls.env["pos.session"].browse(session.id)

    @classmethod
    def tearDownClass(cls):
        with cls.registry.cursor() as cr:
            env = api.Environment(cr, 1, {})
            env["pos.order"].search([("config_id", "=", cls.config.id)]).unlink()
            session = env["pos.session"].browse(cls.session.id)
            session.write({"state": "closed"})
            session.unlink()
            env["restaurant.floor"].search(
                [("name", "in", ["Salón Test", "Salón Test 2"])]
            ).unlink()
            env["pos.config"].browse(
                [cls.config.id, cls.other_config.id]
            ).unlink()
            cr.commit()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        with self.registry.cursor() as cr:
            env = api.Environment(cr, 1, {})
            env["pos.order"].search(
                [("session_id", "=", self.session.id)]
            ).unlink()
            cr.commit()

    def _create_order(self, session, lines=None, table=None):
        with self.registry.cursor() as cr:
            env = api.Environment(cr, 1, {})
            order = env["pos.order"].create(
                {
                    "session_id": session.id,
                    "config_id": session.config_id.id,
                    "amount_total": 0,
                    "amount_paid": 0,
                    "amount_tax": 0,
                    "amount_return": 0,
                    "table_id": table.id if table else False,
                }
            )
            for qty in lines or []:
                env["pos.order.line"].create(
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
            order_id = order.id
            cr.commit()
        return self.env["pos.order"].browse(order_id)

    def _create_table(self, floor_name, number):
        with self.registry.cursor() as cr:
            env = api.Environment(cr, 1, {})
            floor = env["restaurant.floor"].create(
                {
                    "name": floor_name,
                    "pos_config_ids": [(Command.link(self.config.id))],
                }
            )
            table = env["restaurant.table"].create(
                {"floor_id": floor.id, "table_number": number, "seats": 4}
            )
            table_id = table.id
            cr.commit()
        return self.env["restaurant.table"].browse(table_id)

    def _data(self, config=None, token="present", table_id=None):
        target = config or self.config
        present_token = (
            self.token
            if target.id == self.config.id
            else self.other_token
        )
        return self.make_jsonrpc_request(
            "/lr/customer-display/data",
            {
                "config_id": target.id,
                "token": (present_token if token == "present" else token),
                "table_id": table_id,
            },
        )

    # ------------------------------------------------------------ JSON route

    def test_data_bad_token(self):
        self.assertFalse(self._data(token="wrong-token"))

    def test_data_absent_token(self):
        self.assertFalse(self._data(token=""))

    def test_data_no_open_session(self):
        if not self.other_config:
            raise SkipTest("No POS config with a token and no open session")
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
        self.assertEqual(len(result["lines"]), len(order.lines))

    def test_data_bar_order(self):
        order = self._create_order(self.session, lines=[2, 1.5])
        result = self._data()
        self.assertEqual(result["order"], order.name if order.name != "/" else "")
        expected_table = (
            f"Mesa {order.table_id.table_number}" if order.table_id else "Barra"
        )
        self.assertEqual(result["table"], expected_table)
        self.assertEqual(result["company"], self.config.company_id.name)
        self.assertEqual(len(result["lines"]), 2)
        self.assertEqual(result["lines"][0]["qty"], 2)
        self.assertEqual(result["lines"][0]["note"], "sin hielo")
        self.assertTrue(result["total"])

    def test_data_table_order_with_table_id(self):
        if "restaurant.table" not in self.env:
            raise SkipTest("pos_restaurant not installed")
        table = self._create_table("Salón Test", 7)
        order = self._create_order(self.session, lines=[3], table=table)
        result = self._data(table_id=table.id)
        self.assertEqual(result["order"], order.name if order.name != "/" else "")
        self.assertEqual(result["table"], "Mesa 7")
        self.assertEqual(len(result["lines"]), 1)

    def test_data_table_id_filters_out_other_orders(self):
        if "restaurant.table" not in self.env:
            raise SkipTest("pos_restaurant not installed")
        table = self._create_table("Salón Test 2", 8)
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
        self.assertIn("La Recaída Bar", body)
        self.assertNotIn("<b>", body)

    def test_page_renderer_escapes_dynamic_content(self):
        payload = {
            "company": "La Recaída <b>&",
            "order": "<script>",
            "table": "Mesa 4",
            "lines": [{"name": "<script>", "qty": 1, "price": 10, "note": "<img>"}],
            "total": 10,
            "currency": "$",
        }
        body = LrCustomerDisplay()._lr_render_page(1, "token", None, payload)
        self.assertIn("La Recaída &lt;b&gt;&amp;", body)
        self.assertIn("&lt;script&gt;", body)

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
