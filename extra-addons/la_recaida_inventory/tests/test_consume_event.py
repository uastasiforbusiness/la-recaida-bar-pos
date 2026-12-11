from odoo.tests import tagged

from .common import LrInventoryCommon


@tagged("post_install", "-at_install")
class TestLrConsumeEvent(LrInventoryCommon):
    def _beer_recipe(self, qty=0.5, waste=0.0):
        return self._create_recipe(
            self.beer, [(self.beer_keg, qty, self.litre_uom, waste)]
        )

    # T1 -----------------------------------------------------------------
    def test_t01_retry_does_not_duplicate(self):
        self._beer_recipe()
        self._set_on_hand(self.beer_keg, 5000.0)
        _order, line = self._prepare(self.beer, 2)
        event = self._events(line, "initial")
        self.assertEqual(len(event), 1)
        moves_before = len(event.move_ids)

        # La misma transición repetida (reintento de red) no consume de nuevo.
        line.kds_set_state("preparing")
        self.assertEqual(len(self._events(line, "initial")), 1)
        self.assertEqual(len(event.move_ids), moves_before)
        self.assertAlmostEqual(line.lr_consumed_qty, 2.0)

    # T2 -----------------------------------------------------------------
    def test_t02_duplicate_event_returns_existing(self):
        _recipe, version = self._beer_recipe()
        self._set_on_hand(self.beer_keg, 5000.0)
        _order, line = self._prepare(self.beer, 1)
        event = self._events(line, "initial")
        duplicate = self.env["lr.consume.event"]._lr_register(
            line,
            "initial",
            1.0,
            version=version,
            seq=0,
            location=self.bar_location,
            location_dest=self.consumption_location,
        )
        self.assertEqual(duplicate, event)
        self.assertEqual(
            self.env["lr.consume.event"].search_count(
                [("line_uuid", "=", line.uuid), ("kind", "=", "initial")]
            ),
            1,
        )

    # T3 -----------------------------------------------------------------
    def test_t03_positive_delta_consumes_difference(self):
        self._beer_recipe()
        self._set_on_hand(self.beer_keg, 5000.0)
        _order, line = self._prepare(self.beer, 1)
        self.assertAlmostEqual(line.lr_consumed_qty, 1.0)

        line.write({"qty": 3})
        delta = self._events(line, "delta")
        self.assertEqual(len(delta), 1)
        self.assertAlmostEqual(delta.qty_signed, 2.0)
        self.assertAlmostEqual(line.lr_consumed_qty, 3.0)
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, 3500.0)

    # T4 -----------------------------------------------------------------
    def test_t04_negative_delta_records_waste_without_reversal(self):
        self._beer_recipe()
        self._set_on_hand(self.beer_keg, 5000.0)
        _order, line = self._prepare(self.beer, 3)
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, 3500.0)

        line.write({"qty": 1})
        self.assertAlmostEqual(line.lr_consumed_qty, 1.0)
        waste = self._wastes(line)
        self.assertEqual(len(waste), 1)
        self.assertEqual(waste.reason, "prep")
        self.assertEqual(waste.source, "consume")
        self.assertAlmostEqual(waste.qty, 1000.0)
        # D6: la merma solo se documenta; el stock no regresa ni se descuenta otra vez.
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, 3500.0)
        self.assertFalse(self._events(line, "reversal"))

    # T15 ----------------------------------------------------------------
    def test_t15_allow_warn_moves_negative_stock(self):
        self._beer_recipe()
        self._set_on_hand(self.beer_keg, 200.0)
        _order, line = self._prepare(self.beer, 1)
        event = self._events(line, "initial")
        self.assertEqual(event.state, "applied")
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, -300.0)
        self.assertAlmostEqual(line.lr_consumed_qty, 1.0)

    # T18 ----------------------------------------------------------------
    def test_t18_applied_event_is_not_reapplied(self):
        self._beer_recipe()
        self._set_on_hand(self.beer_keg, 5000.0)
        _order, line = self._prepare(self.beer, 1)
        event = self._events(line, "initial")
        moves_before = len(event.move_ids)
        on_hand_before = self._quant(self.beer_keg).quantity

        event.action_retry()
        self.assertEqual(event.state, "applied")
        self.assertEqual(len(event.move_ids), moves_before)
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, on_hand_before)

    def test_consumption_uses_station_location(self):
        self._create_recipe(
            self.food, [(self.beef, 100.0, self.g_uom, 0.0)]
        )
        self._set_on_hand(self.beef, 1000.0, location=self.kitchen_location)
        _order, line = self._prepare(self.food, 1)
        event = self._events(line, "initial")
        self.assertEqual(event.station, "kitchen")
        self.assertEqual(event.location_id, self.kitchen_location)
        self.assertEqual(event.location_dest_id, self.consumption_location)
        self.assertAlmostEqual(
            self._quant(self.beef, location=self.kitchen_location).quantity, 900.0
        )

    def test_modifier_ingredients_are_not_consumed(self):
        recipe = self.env["lr.recipe"].create(
            {
                "name": "QA receta con modificador",
                "product_id": self.beer.id,
                "company_id": self.company.id,
            }
        )
        version = self.env["lr.recipe.version"].create({"recipe_id": recipe.id})
        self.env["lr.recipe.line"].create(
            {
                "version_id": version.id,
                "ingredient_id": self.beer_keg.id,
                "qty": 0.5,
                "uom_id": self.litre_uom.id,
            }
        )
        self.env["lr.recipe.line"].create(
            {
                "version_id": version.id,
                "ingredient_id": self.beef.id,
                "qty": 10.0,
                "uom_id": self.g_uom.id,
                "is_modifier": True,
            }
        )
        version.action_publish()
        self._set_on_hand(self.beer_keg, 5000.0)
        _order, line = self._prepare(self.beer, 1)
        event = self._events(line, "initial")
        ingredient_ids = [row["ingredient_id"] for row in event.recipe_snapshot]
        self.assertEqual(ingredient_ids, [self.beer_keg.id])
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, 4500.0)
