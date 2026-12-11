from unittest import SkipTest

from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestAdminServices(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.env["pos.config"].search([], limit=1)
        if not cls.config:
            raise SkipTest("No POS configuration in the test database")
        cls.cashier = new_test_user(
            cls.env,
            login="qa_admin_f9",
            groups="base.group_user,point_of_sale.group_pos_user",
            company_id=cls.config.company_id.id,
            company_ids=[(6, 0, [cls.config.company_id.id])],
        )
        cls.manager = new_test_user(
            cls.env,
            login="qa_admin_manager_f9",
            groups="base.group_user,point_of_sale.group_pos_manager",
            company_id=cls.config.company_id.id,
            company_ids=[(6, 0, [cls.config.company_id.id])],
        )

    def test_read_surfaces(self):
        config = self.config
        self.assertTrue(config.lr_admin_snapshot(config.id)["config"]["id"])
        self.assertTrue(config.lr_catalog_data(config.id)["products"])
        self.assertTrue(config.lr_inventory_data(config.id)["products"])
        self.assertIn("totals", config.lr_reports_data(config.id, "today"))
        self.assertIn("system", config.lr_system_data(config.id))
        self.assertIn("values", config.lr_config_data(config.id))

    def test_cashier_denied_on_manager_methods(self):
        config = self.config.with_user(self.cashier)
        for method, args in (
            ("lr_admin_snapshot", (self.config.id,)),
            ("lr_catalog_save", (self.config.id, False, {"name": "X"})),
            ("lr_inventory_save", (self.config.id, 1, {"min_stock": 1})),
            ("lr_config_save", (self.config.id, {})),
            ("lr_receipt_printer_save", (self.config.id, 1, {})),
            ("lr_reports_data", (self.config.id, "today")),
            ("lr_system_data", (self.config.id,)),
        ):
            with self.assertRaises(AccessError, msg=method):
                getattr(config, method)(*args)

    def test_cashier_can_read_inventory(self):
        data = self.config.with_user(self.cashier).lr_inventory_data(self.config.id)
        self.assertIn("products", data)
        self.assertFalse(data["can_edit"])

    def test_cashier_can_read_catalog(self):
        data = self.config.with_user(self.cashier).lr_catalog_data(self.config.id)
        self.assertIn("products", data)

    def test_audit_rules_cover_sensitive_models(self):
        models = self.env["auditlog.rule"].search(
            [("state", "=", "confirmed")]
        ).mapped("model_id.model")
        for model_name in (
            "pos.config",
            "pos.order",
            "pos.session",
            "hr.employee",
            "kds.printer",
            "lr.table.reservation",
            "lr.pos.operation",
        ):
            self.assertIn(model_name, models)

    def test_pos_order_and_session_create_audit_entries(self):
        confirmed = self.env["auditlog.rule"].search(
            [("state", "=", "confirmed")]
        ).mapped("model_id.model")
        for model_name in ("pos.order", "pos.session"):
            if model_name not in confirmed:
                raise SkipTest(
                    "No confirmed auditlog rule for %s; update the module" % model_name
                )
        closing_journal = self.env["account.journal"].search(
            [("company_id", "=", self.env.company.id), ("type", "=", "sale")], limit=1
        )
        config = self.env["pos.config"].create(
            {
                "name": "Audit Test Config",
                "closing_journal_id": closing_journal.id,
            }
        )
        session = self.env["pos.session"].create({"config_id": config.id})
        order = self.env["pos.order"].create(
            {
                "session_id": session.id,
                "amount_total": 0,
                "amount_paid": 0,
                "amount_tax": 0,
                "amount_return": 0,
            }
        )
        order.internal_note = "Auditoria QA"
        # Same-value write: the auditlog hook logs every write call.
        session.write({"state": "opening_control"})
        logs = self.env["auditlog.log"].search(
            [
                ("model_model", "in", ["pos.order", "pos.session"]),
                ("res_id", "in", [order.id, session.id]),
            ]
        )
        logged = {(log.model_model, log.method) for log in logs}
        self.assertIn(("pos.session", "create"), logged)
        self.assertIn(("pos.order", "create"), logged)
        self.assertIn(("pos.order", "write"), logged)
        self.assertIn(("pos.session", "write"), logged)

    def test_pos_manager_can_edit_catalog_and_inventory(self):
        manager_config = self.config.with_user(self.manager)
        product_id = manager_config.lr_catalog_save(
            self.config.id,
            False,
            {"name": "QA manager product", "list_price": 10.0},
        )
        self.assertTrue(product_id)
        manager_config.lr_inventory_save(
            self.config.id, product_id, {"min_stock": 3.0, "is_86": False}
        )
        product = self.env["product.template"].browse(product_id)
        self.assertEqual(product.lr_min_stock, 3.0)
        self.assertTrue(product.available_in_pos)

    def test_pos_user_reads_employee_public_profile(self):
        employee = self.env["hr.employee"].search([], limit=1)
        self.assertTrue(employee)
        self.assertTrue(employee.with_user(self.cashier).name)

    def test_employee_directory_hides_credentials_from_cashier(self):
        employee = self.env["hr.employee"].search(
            [("company_id", "in", (self.config.company_id.id, False))], limit=1
        )
        if not employee:
            raise SkipTest("No employees")
        employee.barcode = "LR-SECRET-1"
        employee.lr_emergency_contact_name = "Contacto QA"
        employee.lr_emergency_contact_phone = "5512345678"
        self.env.invalidate_all()
        cashier_data = (
            self.env["hr.employee"]
            .with_user(self.cashier)
            .lr_pos_employee_directory(self.config.id)
        )
        cashier_row = next(
            row for row in cashier_data["employees"] if row["id"] == employee.id
        )
        self.assertEqual(cashier_row["barcode"], "")
        self.assertEqual(cashier_row["emergency_contact_name"], "")
        self.assertFalse(cashier_data["can_edit"])
        manager_data = (
            self.env["hr.employee"]
            .with_user(self.manager)
            .lr_pos_employee_directory(self.config.id)
        )
        manager_row = next(
            row for row in manager_data["employees"] if row["id"] == employee.id
        )
        self.assertEqual(manager_row["barcode"], "LR-SECRET-1")
        self.assertEqual(manager_row["emergency_contact_name"], "Contacto QA")

    def test_pos_manager_can_import_config(self):
        fields = (
            "iface_printbill",
            "use_download_invoice",
            "show_product_images",
            "iface_big_scrollbars",
        )
        self.config.write(dict.fromkeys(fields, True))
        payload = self.config.lr_config_export(self.config.id)
        self.config.write(dict.fromkeys(fields, False))
        self.assertTrue(
            self.config.with_user(self.manager).lr_config_import(self.config.id, payload)
        )
        for field_name in fields:
            self.assertTrue(self.config[field_name], field_name)

    def test_pos_manager_can_save_operational_display_options(self):
        fields = (
            "iface_printbill",
            "use_download_invoice",
            "show_product_images",
            "iface_big_scrollbars",
        )
        self.config.write(dict.fromkeys(fields, False))
        values = self.config.lr_config_data(self.config.id)["values"]
        for field_name in fields:
            self.assertIn(field_name, values)
            values[field_name] = True
        self.config.with_user(self.manager).lr_config_save(self.config.id, values)
        for field_name in fields:
            self.assertTrue(self.config[field_name], field_name)

    def test_spanish_config_labels(self):
        selections = self.config.lr_config_data(self.config.id)["selections"]
        self.assertEqual(
            {item["value"]: item["label"] for item in selections["session_closing_mode"]},
            {"daily": "Diario", "closing": "Al cierre"},
        )
        self.assertEqual(
            {item["value"]: item["label"] for item in selections["iface_tax_included"]},
            {"subtotal": "Precio sin impuestos", "total": "Precio con impuestos"},
        )

    def test_tax_16_included(self):
        tax = self.config.company_id.account_sale_tax_id
        self.assertEqual(tax.amount, 16.0)
        self.assertTrue(tax.price_include)
        computed = tax.compute_all(100.0, self.config.currency_id, 1)
        self.assertAlmostEqual(computed["total_included"], 100.0)
        self.assertAlmostEqual(computed["total_excluded"], 86.21, places=2)

    def test_report_exports(self):
        csv_data = self.config.lr_reports_csv(self.config.id, "today")
        self.assertIn("Reporte La Recaída", csv_data)
        pdf_data = self.config.lr_reports_pdf(self.config.id, "today")
        self.assertTrue(pdf_data.startswith("JVBERi0"))

    def test_customer_display_url_and_terminals(self):
        config_data = self.config.lr_config_data(self.config.id)
        self.assertTrue(config_data["values"]["customer_display_url"].startswith("/lr/customer-display/"))
        system = self.config.lr_system_data(self.config.id)
        self.assertIn("terminals", system)
        self.assertIn("manager", system["roles"])

    def test_invalid_printer_ip_rejected(self):
        with self.assertRaises(UserError):
            self.config.lr_admin_printer_save(
                False,
                {
                    "name": "QA printer",
                    "station": "bar",
                    "ip": "999.999.999.999",
                    "port": 9100,
                },
            )

    def test_receipt_printer_save_is_scoped_to_linked(self):
        common = {
            "printer_type": "epson_epos",
            "use_type": "receipt",
            "paper_size": "80",
            "timeout": 5000,
        }
        printer = self.env["pos.printer"].create(
            {**common, "name": "QA Caja", "printer_ip": "127.0.0.1:9103"}
        )
        unlinked = self.env["pos.printer"].create(
            {**common, "name": "QA Suelta", "printer_ip": "127.0.0.1:9105"}
        )
        self.config.receipt_printer_ids = [(6, 0, [printer.id])]
        saved = self.config.with_user(self.manager).lr_receipt_printer_save(
            self.config.id,
            printer.id,
            {
                "name": "QA Caja Nueva",
                "printer_ip": "127.0.0.1:9104",
                "use_lna": True,
                "use_cashdrawer": True,
                "paper_size": "80",
                "timeout": 7000,
            },
        )
        self.assertEqual(saved, printer.id)
        self.assertEqual(printer.name, "QA Caja Nueva")
        self.assertEqual(printer.printer_ip, "127.0.0.1:9104")
        self.assertTrue(printer.use_cashdrawer)
        self.assertEqual(printer.timeout, 7000)
        with self.assertRaises(UserError):
            self.config.with_user(self.manager).lr_receipt_printer_save(
                self.config.id, unlinked.id, {"name": "QA", "printer_ip": "127.0.0.1:9106"}
            )
        with self.assertRaises(UserError):
            self.config.with_user(self.manager).lr_receipt_printer_save(
                self.config.id, printer.id, {"name": "QA", "printer_ip": "bad host"}
            )
