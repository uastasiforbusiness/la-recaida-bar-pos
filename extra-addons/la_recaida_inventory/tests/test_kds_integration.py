from unittest import mock

from odoo.tests import tagged

from odoo.addons.la_recaida_employees.models._security import (
    lr_skip_capacity_context,
)
from odoo.addons.la_recaida_kds.models.pos_order_line import lr_kds_internal_context

from .common import LrInventoryCommon


@tagged("post_install", "-at_install")
class TestLrKdsIntegration(LrInventoryCommon):
    def _beer_recipe(self):
        return self._create_recipe(
            self.beer, [(self.beer_keg, 0.5, self.litre_uom, 0.0)]
        )

    # T6 -----------------------------------------------------------------
    def test_t06_cancel_before_preparing_does_not_consume(self):
        self._beer_recipe()
        self._set_on_hand(self.beer_keg, 5000.0)
        order = self._create_order(self.beer, 1)
        line = order.lines
        line.with_context(
            **lr_kds_internal_context(),
            **lr_skip_capacity_context(),
        ).write(
            {"lr_kds_event": "cancel"}
        )
        self.assertAlmostEqual(line.lr_consumed_qty, 0.0)
        self.assertFalse(self._events(line))
        self.assertFalse(self._wastes(line))
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, 5000.0)

    # T7 -----------------------------------------------------------------
    def test_t07_cancel_after_preparing_records_waste(self):
        self._beer_recipe()
        self._set_on_hand(self.beer_keg, 5000.0)
        _order, line = self._prepare(self.beer, 2)
        line.with_context(
            **lr_kds_internal_context(),
            **lr_skip_capacity_context(),
        ).write(
            {"lr_kds_event": "cancel"}
        )
        waste = self._wastes(line)
        self.assertEqual(len(waste), 1)
        self.assertEqual(waste.reason, "cancel_after_prep")
        self.assertEqual(waste.source, "consume")
        self.assertAlmostEqual(waste.qty, 1000.0)
        cancel_event = self._events(line, "cancel_waste")
        self.assertEqual(len(cancel_event), 1)
        self.assertEqual(cancel_event.state, "applied")
        self.assertFalse(cancel_event.move_ids)
        # El stock ya había salido al preparar: no se descuenta dos veces.
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, 4000.0)

    def test_t07_cancel_after_preparing_is_idempotent(self):
        self._beer_recipe()
        self._set_on_hand(self.beer_keg, 5000.0)
        _order, line = self._prepare(self.beer, 2)
        line.with_context(
            **lr_kds_internal_context(),
            **lr_skip_capacity_context(),
        ).write(
            {"lr_kds_event": "cancel"}
        )
        line.with_context(
            **lr_kds_internal_context(),
            **lr_skip_capacity_context(),
        ).write(
            {"lr_kds_event": "cancel"}
        )
        self.assertEqual(len(self._wastes(line)), 1)

    # T8 -----------------------------------------------------------------
    def test_t08_partial_cancel_records_proportional_waste(self):
        self._beer_recipe()
        self._set_on_hand(self.beer_keg, 5000.0)
        _order, line = self._prepare(self.beer, 4)
        line.with_context(
            **lr_kds_internal_context(),
            **lr_skip_capacity_context(),
        ).write(
            {"lr_kds_event": "partial_cancel", "qty": 2}
        )
        waste = self._wastes(line)
        self.assertEqual(len(waste), 1)
        self.assertEqual(waste.reason, "prep")
        self.assertAlmostEqual(waste.qty, 1000.0)
        self.assertAlmostEqual(line.lr_consumed_qty, 2.0)
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, 3000.0)

    # T9 -----------------------------------------------------------------
    def test_t09_recall_reverses_and_can_prepare_again(self):
        self._beer_recipe()
        self._set_on_hand(self.beer_keg, 5000.0)
        _order, line = self._prepare(self.beer, 2)
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, 4000.0)

        line.kds_set_state("new")
        self.assertAlmostEqual(line.lr_consumed_qty, 0.0)
        reversal = self._events(line, "reversal")
        self.assertEqual(len(reversal), 1)
        self.assertEqual(reversal.state, "applied")
        self.assertEqual(self._events(line, "initial").state, "reverted")
        for move in reversal.move_ids:
            self.assertEqual(move.location_id, self.consumption_location)
            self.assertEqual(move.location_dest_id, self.bar_location)
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, 5000.0)

        # Volver a preparar consume de nuevo con una secuencia nueva.
        line.kds_set_state("preparing")
        initials = self._events(line, "initial")
        self.assertEqual(len(initials), 2)
        self.assertEqual(sorted(initials.mapped("seq")), [0, 1])
        self.assertAlmostEqual(line.lr_consumed_qty, 2.0)
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, 4000.0)

    # Fase 3: inventario desacoplado del KDS ---------------------------------
    def _standard(self, kds_enabled):
        standard = self.env["lr.pos.standard"].create(
            {"name": f"QA KDS {'on' if kds_enabled else 'off'}", "kds_enabled": kds_enabled}
        )
        self.pos_config_usd.lr_standard_id = standard
        return standard

    def test_sale_consumes_with_kds_off(self):
        self._beer_recipe()
        self._set_on_hand(self.beer_keg, 5000.0)
        self._standard(False)
        order = self._create_order(self.beer, 1)
        line = order.lines
        self.assertFalse(line.kds_sent_at)
        order.write({"state": "paid"})
        line.invalidate_recordset()
        self.assertAlmostEqual(line.lr_consumed_qty, 1.0)
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, 4500.0)
        self.assertEqual(len(self._events(line, "initial")), 1)

    def test_kds_on_prepare_and_pay_does_not_double_consume(self):
        self._beer_recipe()
        self._set_on_hand(self.beer_keg, 5000.0)
        self._standard(True)
        order, line = self._prepare(self.beer, 1)
        self.env.flush_all()
        line.invalidate_recordset()
        self.assertAlmostEqual(line.lr_consumed_qty, 1.0)
        order.write({"state": "paid"})
        line.invalidate_recordset()
        self.assertAlmostEqual(line.lr_consumed_qty, 1.0)
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, 4500.0)
        self.assertEqual(len(self._events(line, "initial")), 1)

    def test_kds_set_rejected_when_kds_off_does_not_consume(self):
        from odoo.addons.la_recaida_kds.controllers.kds import KdsController

        self._beer_recipe()
        self._set_on_hand(self.beer_keg, 5000.0)
        self._standard(False)
        order = self._create_order(self.beer, 1)
        line = order.lines
        fake_request = mock.Mock()
        fake_request.env = self.env
        with mock.patch(
            "odoo.addons.la_recaida_kds.controllers.kds.request", fake_request
        ):
            allowed = KdsController().kds_set(
                line_ids=[line.id], state="preparing", station="bar"
            )
        self.assertFalse(allowed)
        line.invalidate_recordset()
        self.assertEqual(line.kds_state, "new")
        self.assertAlmostEqual(line.lr_consumed_qty, 0.0)
        self.assertFalse(self._events(line))
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, 5000.0)

    # T11 ----------------------------------------------------------------
    def test_t11_refund_does_not_restore_ingredients(self):
        self._beer_recipe()
        self._set_on_hand(self.beer_keg, 5000.0)
        order = self._create_order(self.beer, 1)
        action = order.refund()
        refund = self.env["pos.order"].browse(action["res_id"])
        self.assertTrue(refund.is_refund)
        refund.lines.kds_set_state("preparing")
        self.assertAlmostEqual(refund.lines.lr_consumed_qty, 0.0)
        self.assertFalse(self._events(refund.lines))
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, 5000.0)

    # T19 ----------------------------------------------------------------
    def test_t19_movement_failure_does_not_block_kds(self):
        self._beer_recipe()
        self._set_on_hand(self.beer_keg, 5000.0)
        order = self._create_order(self.beer, 1)
        line = order.lines
        event_model = type(self.env["lr.consume.event"])
        with mock.patch.object(
            event_model, "_lr_build_stock_moves", side_effect=RuntimeError("QA boom")
        ):
            line.kds_set_state("preparing")

        self.assertEqual(line.kds_state, "preparing")
        event = self._events(line, "initial")
        self.assertEqual(event.state, "error")
        self.assertIn("QA boom", event.last_error)
        self.assertAlmostEqual(line.lr_consumed_qty, 0.0)
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, 5000.0)

        # El cron o el botón reintentan sin duplicar el evento.
        event.action_retry()
        self.assertEqual(event.state, "applied")
        self.assertAlmostEqual(line.lr_consumed_qty, 1.0)
        self.assertAlmostEqual(self._quant(self.beer_keg).quantity, 4500.0)
