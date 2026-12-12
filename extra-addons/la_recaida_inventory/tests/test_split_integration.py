from odoo.service.model import call_kw
from odoo.tests import tagged

from .common import LrInventoryCommon


@tagged("post_install", "-at_install")
class TestLrSplitIntegration(LrInventoryCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # El split exige una sesión de caja realmente abierta.
        cls.pos_config_usd.open_ui()
        cls.pos_config_usd.current_session_id.set_opening_control(0, None)

    def _beer_recipe(self):
        return self._create_recipe(
            self.beer, [(self.beer_keg, 0.5, self.litre_uom, 0.0)]
        )

    def _split(self, order, items):
        return call_kw(
            self.env["pos.config"],
            "lr_split_apply",
            [self.pos_config_usd.id, order.id, "QA split", items],
            {},
        )

    def _child(self, result):
        return self.env["pos.order"].browse(result["child_id"])

    # T10 parcial --------------------------------------------------------
    def test_t10_partial_split_rebalances_without_waste(self):
        self._beer_recipe()
        self._set_on_hand(self.beer_keg, 5000.0)
        order, line = self._prepare(self.beer, 4)
        self.assertAlmostEqual(line.lr_consumed_qty, 4.0)

        result = self._split(order, [{"line_id": line.id, "qty": 1}])
        self.assertFalse(result.get("replayed"))
        child = self._child(result)
        child_line = child.lines
        self.assertEqual(len(child_line), 1)
        self.assertAlmostEqual(child_line.qty, 1.0)
        self.assertAlmostEqual(child_line.lr_consumed_qty, 1.0)
        self.assertAlmostEqual(line.qty, 3.0)
        self.assertAlmostEqual(line.lr_consumed_qty, 3.0)
        # La reducción de la original no se interpreta como delta negativo.
        self.assertFalse(self._wastes(line))
        self.assertFalse(self._wastes(child_line))
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, 3000.0)

    def test_t10_partial_split_after_preparing_can_prepare_child(self):
        self._beer_recipe()
        self._set_on_hand(self.beer_keg, 5000.0)
        order, line = self._prepare(self.beer, 2)
        result = self._split(order, [{"line_id": line.id, "qty": 1}])
        child_line = self._child(result).lines
        # La copia parcial queda como comanda ya cubierta; prepararla de nuevo
        # no vuelve a consumir.
        child_line.kds_set_state("preparing")
        self.assertAlmostEqual(child_line.lr_consumed_qty, 1.0)
        self.assertFalse(self._wastes(child_line))

    # T10 total ----------------------------------------------------------
    def test_t10_total_split_keeps_events_and_consumption(self):
        self._beer_recipe()
        self._set_on_hand(self.beer_keg, 5000.0)
        order, line = self._prepare(self.beer, 2)
        line_uuid = line.uuid
        events = self._events(line)
        result = self._split(order, [{"line_id": line.id, "qty": 2}])
        child = self._child(result)
        child_line = child.lines
        self.assertEqual(child_line, line)
        self.assertEqual(child_line.uuid, line_uuid)
        self.assertAlmostEqual(child_line.lr_consumed_qty, 2.0)
        self.assertEqual(child_line.lr_consume_event_ids, events)
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, 4000.0)
        self.assertFalse(self._wastes(child_line))
