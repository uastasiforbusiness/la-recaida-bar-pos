from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import LrInventoryCommon


@tagged("post_install", "-at_install")
class TestLrInventoryCount(LrInventoryCommon):
    def _open_count(self):
        self._create_recipe(
            self.beer, [(self.beer_keg, 0.5, self.litre_uom, 0.0)]
        )
        self._set_on_hand(self.beer_keg, 750.0)
        return self.env["pos.config"].lr_count_open(
            self.pos_config_usd.id, self.bar_location.id
        )

    def _row(self, data, product):
        return next(
            row for row in data["lines"] if row["product_id"] == product.id
        )

    # T13 ----------------------------------------------------------------
    def test_t13_ingredients_appear_in_count_sheet(self):
        data = self._open_count()
        row = self._row(data, self.beer_keg)
        self.assertTrue(row["is_counted"] is False)
        self.assertAlmostEqual(row["expected_qty"], 750.0)
        self.assertTrue(row["name"])

    def test_count_apply_updates_quant(self):
        data = self._open_count()
        row = self._row(data, self.beer_keg)
        self.env["pos.config"].lr_count_save(
            self.pos_config_usd.id,
            data["id"],
            [{"line_id": row["id"], "counted_qty": 500.0, "reason": "QA conteo"}],
        )
        self.env["pos.config"].lr_count_apply(self.pos_config_usd.id, data["id"])
        count = self.env["lr.inventory.count"].browse(data["id"])
        self.assertEqual(count.state, "applied")
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, 500.0)

    def _quant_total(self, product):
        return sum(
            self.env["stock.quant"]
            .search(
                [
                    ("product_id", "=", product.id),
                    ("location_id", "=", self.bar_location.id),
                ]
            )
            .mapped("quantity")
        )

    # C4 ----------------------------------------------------------------
    def test_count_rejects_product_with_multiple_quants(self):
        self._create_recipe(
            self.beer, [(self.beer_keg, 0.5, self.litre_uom, 0.0)]
        )
        self._set_on_hand(self.beer_keg, 750.0)
        # Un segundo quant del mismo producto/ubicación (lote distinto):
        # la hoja solo guarda el total, así que no se puede aplicar.
        lot = self.env["stock.lot"].create(
            {
                "name": "QA lote B",
                "product_id": self.beer_keg.id,
                "company_id": self.company.id,
            }
        )
        self.env["stock.quant"]._update_available_quantity(
            self.beer_keg, self.bar_location, 250.0, lot_id=lot
        )
        quants = self.env["stock.quant"].search(
            [
                ("product_id", "=", self.beer_keg.id),
                ("location_id", "=", self.bar_location.id),
            ]
        )
        self.assertEqual(len(quants), 2)

        data = self.env["pos.config"].lr_count_open(
            self.pos_config_usd.id, self.bar_location.id
        )
        row = self._row(data, self.beer_keg)
        self.assertAlmostEqual(row["expected_qty"], 1000.0)
        self.env["pos.config"].lr_count_save(
            self.pos_config_usd.id,
            data["id"],
            [{"line_id": row["id"], "counted_qty": 1000.0}],
        )

        with self.assertRaises(UserError):
            self.env["pos.config"].lr_count_apply(
                self.pos_config_usd.id, data["id"]
            )
        # No se escribió en el quant equivocado: ambos quants siguen iguales.
        self.assertEqual(len(quants.exists()), 2)
        self.assertAlmostEqual(self._quant_total(self.beer_keg), 1000.0)
        self.assertEqual(
            self.env["lr.inventory.count"].browse(data["id"]).state, "draft"
        )

    # T12 ----------------------------------------------------------------
    def test_t12_stale_count_is_rejected(self):
        data = self._open_count()
        row = self._row(data, self.beer_keg)
        self.env["pos.config"].lr_count_save(
            self.pos_config_usd.id,
            data["id"],
            [{"line_id": row["id"], "counted_qty": 750.0}],
        )
        # El stock se mueve después de abrir la hoja: el conteo queda viejo.
        self.env["stock.quant"]._update_available_quantity(
            self.beer_keg, self.bar_location, 100.0
        )

        with self.assertRaises(UserError):
            self.env["pos.config"].lr_count_apply(
                self.pos_config_usd.id, data["id"]
            )
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, 850.0)
        self.assertEqual(
            self.env["lr.inventory.count"].browse(data["id"]).state, "draft"
        )
