from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import LrInventoryCommon


@tagged("post_install", "-at_install")
class TestLrRecipe(LrInventoryCommon):
    def _draft_version(self, product):
        recipe = self.env["lr.recipe"].create(
            {
                "name": f"QA borrador {product.display_name}",
                "product_id": product.id,
                "company_id": self.company.id,
            }
        )
        version = self.env["lr.recipe.version"].create({"recipe_id": recipe.id})
        return recipe, version

    def _draft_line(self, version, ingredient, qty, uom, waste=0.0):
        return self.env["lr.recipe.line"].create(
            {
                "version_id": version.id,
                "ingredient_id": ingredient.id,
                "qty": qty,
                "uom_id": uom.id,
                "waste_pc": waste,
            }
        )

    # T5 -----------------------------------------------------------------
    def test_t05_snapshot_is_frozen(self):
        recipe, version = self._create_recipe(
            self.beer, [(self.beer_keg, 0.5, self.litre_uom, 0.0)]
        )
        _order, line = self._prepare(self.beer, 1)
        event = self._events(line, "initial")
        self.assertEqual(len(event), 1)
        snapshot = event.recipe_snapshot
        self.assertEqual(snapshot[0]["ingredient_id"], self.beer_keg.id)
        self.assertEqual(event.recipe_version_id, version)

        # Otra versión publicada con otro ingrediente: el evento no cambia.
        new_version = self.env["lr.recipe.version"].create({"recipe_id": recipe.id})
        self._draft_line(new_version, self.beef, 10.0, self.g_uom)
        new_version.action_publish()
        event.invalidate_recordset()
        self.assertEqual(event.recipe_snapshot, snapshot)
        self.assertEqual(event.recipe_version_id, version)
        self.assertEqual(version.state, "archived")

    # T14 ----------------------------------------------------------------
    def test_t14_volume_conversion_ml_to_litre(self):
        _recipe, version = self._draft_version(self.beer)
        line = self._draft_line(version, self.beer_keg, 0.5, self.litre_uom)
        self.assertAlmostEqual(line._lr_stock_qty(1.0), 500.0, places=2)

    def test_t14_weight_conversion_kg_to_gram(self):
        _recipe, version = self._draft_version(self.food)
        line = self._draft_line(version, self.beef, 0.2, self.kg_uom)
        self.assertAlmostEqual(line._lr_stock_qty(1.0), 200.0, places=2)

    def test_t14_waste_percentage_applies_to_quantity(self):
        _recipe, version = self._draft_version(self.food)
        line = self._draft_line(version, self.beef, 100.0, self.g_uom, waste=10.0)
        self.assertAlmostEqual(line._lr_stock_qty(1.0), 110.0, places=2)
        self.assertAlmostEqual(line._lr_stock_qty(2.0), 220.0, places=2)

    # Inmutabilidad de versiones publicadas ------------------------------
    def test_published_version_is_immutable(self):
        _recipe, version = self._create_recipe(
            self.beer, [(self.beer_keg, 0.5, self.litre_uom, 0.0)]
        )
        with self.assertRaises(UserError):
            version.write({"name": "Cambio prohibido"})
        with self.assertRaises(UserError):
            version.write({"state": "draft"})
        with self.assertRaises(UserError):
            version.line_ids.write({"qty": 9.0})
        with self.assertRaises(UserError):
            version.line_ids.unlink()

    def test_only_one_published_version(self):
        recipe, first = self._create_recipe(
            self.beer, [(self.beer_keg, 0.5, self.litre_uom, 0.0)]
        )
        second = self.env["lr.recipe.version"].create({"recipe_id": recipe.id})
        self._draft_line(second, self.beer_keg, 1.0, self.litre_uom)
        second.action_publish()
        self.assertEqual(first.state, "archived")
        self.assertEqual(second.state, "published")
        self.assertEqual(recipe.current_version_id, second)

    def test_publish_rejects_storable_sale_product(self):
        storable = self._create_sale_product(
            "QA producto almacenable", self.bar_category, storable=True
        )
        recipe = self.env["lr.recipe"].create(
            {
                "name": "QA receta almacenable",
                "product_id": storable.id,
                "company_id": self.company.id,
            }
        )
        version = self.env["lr.recipe.version"].create({"recipe_id": recipe.id})
        self._draft_line(version, self.beer_keg, 0.5, self.litre_uom)
        with self.assertRaises(UserError):
            version.action_publish()
        self.assertEqual(version.state, "draft")

    def test_recipe_requires_storable_ingredient(self):
        _recipe, version = self._draft_version(self.beer)
        with self.assertRaises(ValidationError):
            self._draft_line(version, self.beer, 1.0, self.unit_uom)
