from datetime import date, datetime, timedelta

from odoo import Command
from odoo.addons.base.tests.common import BaseCommon
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from odoo.addons.la_recaida_base.models.lr_dates import lr_day_bounds


@tagged("post_install", "-at_install")
class TestLrSharedHelpers(BaseCommon):
    def test_day_bounds_cover_local_day_across_dst(self):
        start, end = lr_day_bounds(
            "America/New_York", date(2026, 3, 8), date(2026, 3, 9)
        )

        self.assertEqual(start, datetime(2026, 3, 8, 5))
        self.assertEqual(end, datetime(2026, 3, 9, 4))
        self.assertEqual(end - start, timedelta(hours=23))

    def test_manager_authority_checks_the_requested_user(self):
        manager = self.env["res.users"].sudo().create(
            {
                "name": "LR Shared POS Manager",
                "login": "lr_shared_pos_manager",
                "group_ids": [
                    Command.set(
                        [
                            self.env.ref("base.group_user").id,
                            self.env.ref("point_of_sale.group_pos_manager").id,
                        ]
                    )
                ],
            }
        )

        self.assertTrue(manager.lr_is_pos_manager())
        self.assertFalse(self.env.ref("base.public_user").lr_is_pos_manager())
        self.assertTrue(self.env.user.lr_is_pos_manager(manager))

    def test_manager_guard_rejects_non_manager(self):
        pos_config = self.env["pos.config"]
        public_user = self.env.ref("base.public_user")

        with self.assertRaises(AccessError):
            pos_config.with_user(public_user)._lr_pos_require_manager()

    def test_config_helper_rejects_invalid_or_missing_ids(self):
        pos_config = self.env["pos.config"]

        for config_id in ("invalid", 0):
            with self.subTest(config_id=config_id), self.assertRaises(UserError):
                pos_config._lr_pos_config(config_id)
