from datetime import date, datetime

from odoo.exceptions import ValidationError
from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestPosMenu(CommonPosTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.pos_config_usd
        cls.category = cls.env["pos.category"].create({"name": "Comida QA"})
        cls.menu = cls.env["lr.pos.menu"].create(
            {
                "name": "Comida QA",
                "config_id": cls.config.id,
                "category_ids": [(6, 0, cls.category.ids)],
                "hour_from": 12.0,
                "hour_to": 16.0,
                "sunday": False,
            }
        )

    def test_is_current_inside_the_window(self):
        self.assertTrue(self.menu._lr_is_current(datetime(2026, 12, 10, 13, 0)))

    def test_is_not_current_outside_the_window(self):
        self.assertFalse(self.menu._lr_is_current(datetime(2026, 12, 10, 17, 0)))

    def test_is_not_current_on_a_disabled_weekday(self):
        self.assertFalse(self.menu._lr_is_current(datetime(2026, 12, 13, 13, 0)))

    def test_is_not_current_outside_the_date_range(self):
        self.menu.write({"date_from": date(2026, 12, 11), "date_to": date(2026, 12, 20)})
        self.assertFalse(self.menu._lr_is_current(datetime(2026, 12, 10, 13, 0)))
        self.assertTrue(self.menu._lr_is_current(datetime(2026, 12, 11, 13, 0)))

    def test_window_crossing_midnight(self):
        self.menu.write({"hour_from": 22.0, "hour_to": 2.0})
        self.assertTrue(self.menu._lr_is_current(datetime(2026, 12, 10, 23, 0)))
        self.assertTrue(self.menu._lr_is_current(datetime(2026, 12, 11, 1, 59)))
        self.assertFalse(self.menu._lr_is_current(datetime(2026, 12, 11, 3, 0)))

    def test_requires_at_least_one_weekday(self):
        with self.assertRaises(ValidationError):
            self.menu.write(
                {
                    "monday": False,
                    "tuesday": False,
                    "wednesday": False,
                    "thursday": False,
                    "friday": False,
                    "saturday": False,
                    "sunday": False,
                }
            )

    def test_rejects_an_inverted_date_range(self):
        with self.assertRaises(ValidationError):
            self.menu.write(
                {"date_from": date(2026, 12, 20), "date_to": date(2026, 12, 10)}
            )

    def test_pickup_action_uses_the_config_token(self):
        action = self.env["pos.config"].with_context(
            active_id=self.config.id
        )._lr_pickup_action()
        self.assertEqual(action["type"], "ir.actions.act_url")
        self.assertIn(
            "/lr/pickup/%s/%s" % (self.config.id, self.config.access_token),
            action["url"],
        )
