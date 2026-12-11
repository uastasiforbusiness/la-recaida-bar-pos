from odoo.tests import tagged

from .common import LrInventoryCommon


@tagged("post_install", "-at_install")
class TestLr86Provenance(LrInventoryCommon):
    """Cada 86 deja su causa; reactivar exige que no quede ninguna abierta."""

    def _impact(self, record):
        return self.env["pos.config"].lr_inventory_86_release_impact(
            self.pos_config_usd.id, record.product_tmpl_id.id
        )

    def _release(self, record):
        return self.env["pos.config"].lr_inventory_86_release(
            self.pos_config_usd.id, record.product_tmpl_id.id
        )

    def _cascade(self, record):
        return self.env["pos.config"].lr_inventory_86_cascade(
            self.pos_config_usd.id, record.product_tmpl_id.id
        )

    def _save(self, record, is_86):
        return self.env["pos.config"].lr_inventory_save(
            self.pos_config_usd.id, record.product_tmpl_id.id, {"is_86": is_86}
        )

    def _open_causes(self, record):
        return self.env["lr.inventory.86"]._lr_open_for(record.product_tmpl_id)

    def test_cascade_records_the_ingredient_as_source(self):
        self._create_recipe(self.food, [(self.beef, 150.0, self.g_uom, 0.0)])

        self._cascade(self.beef)

        causes = self._open_causes(self.food)
        self.assertEqual(len(causes), 1)
        self.assertEqual(causes.kind, "cascade")
        self.assertEqual(causes.source_tmpl_id, self.beef.product_tmpl_id)

    def test_cascade_twice_does_not_duplicate_the_cause(self):
        self._create_recipe(self.food, [(self.beef, 150.0, self.g_uom, 0.0)])
        self._cascade(self.beef)
        self._cascade(self.beef)

        self.assertEqual(len(self._open_causes(self.food)), 1)

    def test_release_closes_the_cause(self):
        self._create_recipe(self.food, [(self.beef, 150.0, self.g_uom, 0.0)])
        self._cascade(self.beef)

        self._release(self.beef)

        self.assertEqual(len(self._open_causes(self.food)), 0)
        self.assertTrue(self.food.product_tmpl_id.available_in_pos)

    def test_manual_cause_blocks_the_release(self):
        self._create_recipe(self.food, [(self.beef, 150.0, self.g_uom, 0.0)])
        self._cascade(self.beef)
        self._save(self.food, True)

        result = self._release(self.beef)

        self.assertEqual(result["updated"], 0)
        self.assertFalse(self.food.product_tmpl_id.available_in_pos)

    def test_manual_mark_is_recorded_once(self):
        self._save(self.food, True)
        self._save(self.food, True)

        causes = self._open_causes(self.food)
        self.assertEqual(len(causes), 1)
        self.assertEqual(causes.kind, "manual")
        self.assertFalse(causes.source_tmpl_id)

    def test_manual_release_closes_every_cause(self):
        self._create_recipe(self.food, [(self.beef, 150.0, self.g_uom, 0.0)])
        self._cascade(self.beef)
        self._save(self.food, True)

        self._save(self.food, False)

        self.assertEqual(len(self._open_causes(self.food)), 0)
        self.assertTrue(self.food.product_tmpl_id.available_in_pos)

    def test_impact_exposes_the_sources(self):
        self._create_recipe(self.food, [(self.beef, 150.0, self.g_uom, 0.0)])
        self._cascade(self.beef)

        impact = self._impact(self.beef)

        self.assertEqual(impact["count"], 1)
        self.assertEqual(impact["products"][0]["sources"], ["QA Carne molida"])
        self.assertFalse(impact["products"][0]["manual"])

    def test_legacy_mark_without_cause_still_releases(self):
        self._create_recipe(self.food, [(self.beef, 150.0, self.g_uom, 0.0)])
        # Marca previa al registro de procedencia: sin causa registrada.
        self.food.product_tmpl_id.write(
            {"available_in_pos": False, "lr_86_manual": True}
        )

        result = self._release(self.beef)

        self.assertEqual(result["updated"], 1)
        self.assertTrue(self.food.product_tmpl_id.available_in_pos)

    def test_legacy_mark_blocked_by_another_ingredient_does_not_release(self):
        cheese = self._create_ingredient("QA Queso 3", self.g_uom)
        self._create_recipe(
            self.food,
            [
                (self.beef, 150.0, self.g_uom, 0.0),
                (cheese, 30.0, self.g_uom, 0.0),
            ],
        )
        self.food.product_tmpl_id.write(
            {"available_in_pos": False, "lr_86_manual": True}
        )
        cheese.product_tmpl_id.write(
            {"available_in_pos": False, "lr_86_manual": True}
        )

        result = self._release(self.beef)

        self.assertEqual(result["updated"], 0)
        self.assertFalse(self.food.product_tmpl_id.available_in_pos)
