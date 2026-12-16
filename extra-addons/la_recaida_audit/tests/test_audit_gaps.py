from unittest import mock

from odoo import fields
from odoo.exceptions import LockError
from odoo.addons.la_recaida_audit.models.lr_pos_operation import KIND_BY_OPERATION
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestAuditGaps(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        sale_journal = cls.env["account.journal"].create(
            {
                "name": "QA Auditoria Ventas",
                "code": "QASALE",
                "type": "sale",
                "company_id": cls.env.company.id,
            }
        )
        cash_journal = cls.env["account.journal"].create(
            {
                "name": "QA Auditoria Caja",
                "code": "QACASH",
                "type": "cash",
                "company_id": cls.env.company.id,
            }
        )
        cash_pm = cls.env["pos.payment.method"].create(
            {
                "name": "Efectivo QA auditoria",
                "type": "cash",
                "journal_id": cash_journal.id,
                "company_id": cls.env.company.id,
            }
        )
        cls.floor = cls.env["restaurant.floor"].create(
            {"name": "QA auditoria piso"}
        )
        cls.table_a = cls.env["restaurant.table"].create(
            {"floor_id": cls.floor.id, "table_number": 911, "seats": 4}
        )
        cls.table_b = cls.env["restaurant.table"].create(
            {"floor_id": cls.floor.id, "table_number": 912, "seats": 4}
        )
        cls.config = cls.env["pos.config"].create(
            {
                "name": "QA auditoria gaps",
                "journal_id": sale_journal.id,
                "closing_journal_id": sale_journal.id,
                "payment_method_ids": [(6, 0, [cash_pm.id])],
                "floor_ids": [(6, 0, [cls.floor.id])],
            }
        )
        cls.session = cls.env["pos.session"].create(
            {"config_id": cls.config.id}
        )
        cls.session.write({"state": "opened"})
        cls.employee = cls.env["hr.employee"].create({"name": "QA auditoria mesero"})
        cls.viewer = new_test_user(
            cls.env,
            login="qa_audit_gaps_viewer",
            groups="base.group_user,la_recaida_audit.group_lr_audit_viewer",
            company_id=cls.config.company_id.id,
            company_ids=[(6, 0, [cls.config.company_id.id])],
        )
        viewer_employee = cls.env["hr.employee"].create(
            {"name": "QA viewer dashboard", "user_id": cls.viewer.id}
        )
        cls.config.write({"cashier_employee_ids": [(4, viewer_employee.id)]})

    def _product(self, name, default_code=False):
        vals = {
            "name": name,
            "available_in_pos": True,
            "list_price": 10.0,
            "taxes_id": [(5, 0)],
        }
        if default_code:
            vals["default_code"] = default_code
        return self.env["product.template"].create(vals).product_variant_id

    def _order(self, product, table=False):
        vals = {
            "company_id": self.config.company_id.id,
            "session_id": self.session.id,
            "amount_tax": 0,
            "amount_total": 0,
            "amount_paid": 0,
            "amount_return": 0,
        }
        if table:
            vals["table_id"] = table.id
        order = self.env["pos.order"].create(vals)
        self.env["pos.order.line"].create(
            {
                "order_id": order.id,
                "product_id": product.id,
                "qty": 1.0,
                "price_unit": 10.0,
                "price_subtotal": 10.0,
                "price_subtotal_incl": 10.0,
                "tax_ids": [(5, 0)],
            }
        )
        order.invalidate_recordset()
        return order

    def test_tip_flag_is_frozen_after_line_creation(self):
        tip = self._product("Propina congelada", "TIPS_FREEZE")
        other = self._product("Otra propina congelada", "TIPS_FREEZE_2")
        self.config.write({"iface_tipproduct": True, "tip_product_id": tip.id})
        order = self._order(tip)
        line = order.lines
        self.assertTrue(line.lr_is_tip)

        self.config.write({"tip_product_id": other.id})
        line.invalidate_recordset()
        self.assertTrue(line.lr_is_tip)

        self.config.write({"iface_tipproduct": False})
        line.invalidate_recordset()
        self.assertTrue(line.lr_is_tip)

    def test_comp_discount_creates_courtesy_event(self):
        product = self._product("Producto cortesia")
        order = self._order(product)
        line = order.lines
        line.write({"discount": 100.0})
        operation = self.env["lr.pos.operation"].search(
            [
                ("operation_type", "=", "comp"),
                ("source_order_id", "=", order.id),
            ]
        )
        self.assertTrue(operation)
        event = self.env["lr.audit.event"].search(
            [("kind_id.code", "=", "comp"), ("order_id", "=", order.id)]
        )
        self.assertEqual(len(event), 1)
        self.assertAlmostEqual(event.amount, 10.0, places=2)

    def test_every_operation_type_has_an_audit_kind(self):
        selection = self.env["lr.pos.operation"]._fields["operation_type"].selection
        values = [value for value, _label in selection]
        missing = [value for value in values if value not in KIND_BY_OPERATION]
        self.assertFalse(missing)
        for code in set(KIND_BY_OPERATION.values()):
            self.assertTrue(
                self.env["lr.audit.event"].search_kind(code),
                "Falta el tipo de auditoria %s" % code,
            )

    def test_direct_table_transfer_creates_audit_event(self):
        product = self._product("Producto transferencia")
        order = self._order(product, table=self.table_a)
        order.write({"table_id": self.table_b.id})
        operation = self.env["lr.pos.operation"].search(
            [
                ("operation_type", "=", "transfer_table"),
                ("source_order_id", "=", order.id),
            ]
        )
        self.assertTrue(operation)
        self.assertEqual(operation.table_id, self.table_b)
        event = self.env["lr.audit.event"].search(
            [
                ("kind_id.code", "=", "table_transfer"),
                ("order_id", "=", order.id),
            ]
        )
        self.assertTrue(event)
        self.assertIn("Mesa 911", event.new_value)
        self.assertIn("Mesa 912", event.new_value)

    def test_merged_table_transfer_logs_operation(self):
        self.config.lr_log_table_transfer(
            self.config.id, self.table_a.id, self.table_b.id
        )
        event = self.env["lr.audit.event"].search(
            [("kind_id.code", "=", "table_transfer")], order="id desc", limit=1
        )
        self.assertTrue(event)
        self.assertEqual(event.table_id, self.table_b)
        self.assertIn("Mesa 911", event.new_value)

    # ------------------------------------------------------------------
    # Fase 1: sello, fallo aislado y numeración única
    # ------------------------------------------------------------------
    def test_event_numbers_are_unique_per_company(self):
        events = self.env["lr.audit.event"].browse(
            [
                self.env["lr.audit.event"]._lr_log("void", reason_note="qa").id
                for _index in range(4)
            ]
        )
        self.assertEqual(len(set(events.mapped("name"))), 4)

    def test_seal_lock_retries_and_advances_company_chain(self):
        company = self.env.company
        company.invalidate_recordset(["lr_audit_seq", "lr_audit_head_hash"])
        seq_before = company.lr_audit_seq or 0
        with mock.patch.object(
            type(company),
            "lock_for_update",
            side_effect=[LockError("ocupado"), True],
        ):
            event = self.env["lr.audit.event"]._lr_log(
                "void", reason_note="qa retry sello"
            )
        self.assertTrue(event)
        company.invalidate_recordset(["lr_audit_seq", "lr_audit_head_hash"])
        self.assertEqual(company.lr_audit_seq, seq_before + 1)
        self.assertEqual(company.lr_audit_head_hash, event.hash_self)

    def test_log_failure_is_isolated_by_savepoint(self):
        Event = self.env["lr.audit.event"]
        before = Event.search_count([])
        with mock.patch.object(
            type(Event), "_lr_seal", side_effect=RuntimeError("QA fallo sello")
        ):
            result = Event._lr_log("void", reason_note="qa fallo")
        self.assertFalse(result)
        self.assertEqual(Event.search_count([]), before)

    def test_collection_continues_when_audit_create_fails(self):
        Event = self.env["lr.audit.event"]
        product = self._product("Producto cobro con auditoria caida")
        order = self._order(product)
        events_before = Event.search_count([])
        with mock.patch.object(
            type(Event), "create", side_effect=RuntimeError("QA fallo crear")
        ):
            self.env["lr.pos.operation"].log(
                "void",
                source_order_id=order.id,
                requester_id=self.employee.id,
                reason="cobro QA",
            )
            order.write({"state": "paid"})
        self.assertEqual(order.state, "paid")
        self.assertEqual(Event.search_count([]), events_before)

    def test_collection_continues_with_incomplete_audit_catalog(self):
        Event = self.env["lr.audit.event"]
        product = self._product("Producto cobro sin catalogo")
        order = self._order(product)
        events_before = Event.search_count([])
        with mock.patch.object(
            type(Event), "search_kind", return_value=Event.browse()
        ):
            self.env["lr.pos.operation"].log(
                "void",
                source_order_id=order.id,
                requester_id=self.employee.id,
                reason="cobro sin catalogo QA",
            )
            order.write({"state": "paid"})
        self.assertEqual(order.state, "paid")
        self.assertEqual(Event.search_count([]), events_before)

    def test_canonical_split_keeps_tax_base_and_tip_separate(self):
        today = fields.Date.context_today(self.env.user)
        report = self.env["lr.audit.report"].create(
            {"date_from": today, "date_to": today}
        )
        row = {"total_cobrado": 116.0, "tips": 10.0, "tax": 16.0}
        report._lr_split_taxes(row)
        self.assertAlmostEqual(row["sales"], 106.0, places=2)
        self.assertAlmostEqual(row["revenue"], 106.0, places=2)
        self.assertAlmostEqual(row["base"], 90.0, places=2)

    # ------------------------------------------------------------------
    # Fase 2: venta sin propina en todos los reportes
    # ------------------------------------------------------------------
    def _order_with_tip(self):
        product = self._product("Producto canonico")
        tip = self._product("Propina canonica", "TIPS_CANON")
        self.config.write({"iface_tipproduct": True, "tip_product_id": tip.id})
        order = self._order(product)
        self.env["pos.order.line"].create(
            {
                "order_id": order.id,
                "product_id": tip.id,
                "qty": 1.0,
                "price_unit": 5.0,
                "price_subtotal": 5.0,
                "price_subtotal_incl": 5.0,
                "tax_ids": [(5, 0)],
            }
        )
        order.write(
            {
                "state": "paid",
                "employee_id": self.employee.id,
                "date_order": fields.Datetime.now(),
            }
        )
        order.invalidate_recordset()
        self.assertAlmostEqual(order.amount_total, 15.0, places=2)
        self.assertAlmostEqual(order.amount_tax, 0.0, places=2)
        self.assertTrue(order.lines.filtered("lr_is_tip"))
        return order

    def test_sales_without_tip_across_reports(self):
        today = fields.Date.context_today(self.env.user)
        self._order_with_tip()
        self.env["lr.audit.event"]._lr_log(
            "void",
            config_id=self.config.id,
            employee_id=self.employee.id,
            amount=1.0,
            reason_note="qa void",
        )

        report = self.env["lr.audit.report"].create(
            {
                "date_from": today,
                "date_to": today,
                "config_id": self.config.id,
            }
        )
        data = report._lr_data()
        totals = data["totals"]
        self.assertAlmostEqual(totals["tips"], 5.0, places=2)
        self.assertAlmostEqual(totals["revenue"], 10.0, places=2)
        self.assertAlmostEqual(totals["sales"], 10.0, places=2)
        self.assertAlmostEqual(totals["total_cobrado"], 15.0, places=2)
        self.assertAlmostEqual(totals["void_pct"], 10.0, places=2)

        action = report.action_export_csv()
        self.assertEqual(action["type"], "ir.actions.act_url")
        csv_text = bytes(report.csv_file).decode("utf-8-sig")
        self.assertIn("Venta sin propina (IVA incl.)", csv_text)
        self.assertIn("Total cobrado", csv_text)
        self.assertIn("15.00", csv_text)
        report.action_export_pdf()
        self.assertTrue(report.pdf_file)

        panel = self.config.lr_audit_panel(self.config.id, "today")
        self.assertAlmostEqual(panel["kpis"]["sales"], 10.0, places=2)
        self.assertAlmostEqual(panel["kpis"]["tips"], 5.0, places=2)
        self.assertAlmostEqual(panel["kpis"]["total_collected"], 15.0, places=2)

        reports = self.config.lr_reports_data(self.config.id, "today")
        rep_totals = reports["totals"]
        self.assertAlmostEqual(rep_totals["sales"], 10.0, places=2)
        self.assertAlmostEqual(rep_totals["tips"], 5.0, places=2)
        self.assertAlmostEqual(rep_totals["total_collected"], 15.0, places=2)
        self.assertAlmostEqual(rep_totals["average_ticket"], 10.0, places=2)

        snapshot = self.config.lr_admin_snapshot(self.config.id)["today"]
        self.assertAlmostEqual(snapshot["sales"], 10.0, places=2)
        self.assertAlmostEqual(snapshot["tips"], 5.0, places=2)
        self.assertAlmostEqual(snapshot["total_collected"], 15.0, places=2)
        self.assertAlmostEqual(snapshot["average_ticket"], 10.0, places=2)

        dashboard = (
            self.env["lr.audit.dashboard"]
            .with_user(self.viewer)
            .lr_dashboard("manager", "today")
        )
        kpis = dashboard["kpis"]
        self.assertAlmostEqual(
            kpis["sales"] + kpis["tips"], kpis["total_collected"], places=2
        )
        self.assertAlmostEqual(kpis["ticket"], kpis["sales"] / kpis["orders"], places=1)
