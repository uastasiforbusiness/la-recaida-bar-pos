import ast

from odoo.tests import TransactionCase, new_test_user, tagged


def action_domain(action):
    """`ir.actions.act_window.domain` se guarda como texto; search() quiere lista."""
    return ast.literal_eval(action.domain) if isinstance(action.domain, str) else action.domain


@tagged("post_install", "-at_install")
class TestPrintingBlock(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.env["pos.config"].search([], limit=1)
        company = cls.config.company_id
        cls.manager = new_test_user(
            cls.env,
            login="qa_lr_print_manager",
            groups="base.group_user,point_of_sale.group_pos_manager",
            company_id=company.id,
            company_ids=[(6, 0, [company.id])],
        )

    def test_actions_filter_by_use_type(self):
        receipt = self.env.ref("la_recaida_pos_config.action_lr_pos_printer_receipt")
        preparation = self.env.ref(
            "la_recaida_pos_config.action_lr_pos_printer_preparation"
        )
        self.assertEqual(receipt.res_model, "pos.printer")
        self.assertEqual(action_domain(receipt), [("use_type", "=", "receipt")])
        self.assertEqual(action_domain(preparation), [("use_type", "=", "preparation")])

    def test_actions_only_return_their_use_type(self):
        printer = self.env["pos.printer"].create(
            {"name": "QA recibo", "use_type": "receipt", "printer_ip": "127.0.0.1:9200"}
        )
        receipt = self.env.ref("la_recaida_pos_config.action_lr_pos_printer_receipt")
        preparation = self.env.ref(
            "la_recaida_pos_config.action_lr_pos_printer_preparation"
        )
        self.assertIn(printer, self.env["pos.printer"].search(action_domain(receipt)))
        self.assertNotIn(
            printer, self.env["pos.printer"].search(action_domain(preparation))
        )

    def test_settings_view_reuses_core_fields(self):
        # Los campos de pre-cuenta y regalo son los del core (pos_iface_printbill,
        # pos_basic_receipt): el bloque 4 no define versiones propias.
        arch = self.env.ref(
            "la_recaida_pos_config.res_config_settings_view_form"
        ).arch
        for name in ("pos_iface_printbill", "pos_basic_receipt"):
            self.assertIn(name, arch)
        # Los botones llevan el id del action, no el xmlid.
        for xmlid in (
            "la_recaida_pos_config.action_lr_pos_printer_receipt",
            "la_recaida_pos_config.action_lr_pos_printer_preparation",
        ):
            action_id = str(self.env.ref(xmlid).id)
            self.assertIn(f'name="{action_id}"', arch)
        settings_fields = self.env["res.config.settings"]._fields
        self.assertIn("pos_iface_printbill", settings_fields)
        self.assertIn("pos_basic_receipt", settings_fields)
        printer_fields = self.env["pos.config"]._fields
        self.assertIn("iface_printbill", printer_fields)
        self.assertIn("basic_receipt", printer_fields)

    def test_cash_printer_summary_reads_the_core_printer(self):
        before = self.config.receipt_printer_ids
        printer = self.env["pos.printer"].create(
            {
                "name": "QA Caja USB",
                "use_type": "receipt",
                "printer_ip": "127.0.0.1:9200",
                "use_lna": True,
                "use_cashdrawer": True,
                "paper_size": "80",
                "timeout": 5000,
            }
        )
        try:
            self.config.write({"receipt_printer_ids": [(6, 0, printer.ids)]})
            settings = self.env["res.config.settings"].create(
                {"pos_config_id": self.config.id}
            )
            self.assertEqual(settings.lr_cash_printer_name, "QA Caja USB")
            self.assertEqual(settings.lr_cash_printer_ip, "127.0.0.1:9200")
            self.assertEqual(settings.lr_cash_printer_lna, "Si")
            self.assertEqual(settings.lr_cash_printer_cashdrawer, "Si")
            self.assertIn("80", settings.lr_cash_printer_paper)
            self.assertEqual(settings.lr_cash_printer_timeout, "5000 ms")
        finally:
            self.config.write({"receipt_printer_ids": [(6, 0, before.ids)]})
            printer.unlink()

    def test_cash_printer_summary_does_not_add_an_edit_path(self):
        # Solo lectura: campos calculados, sin inverse y sin campo nuevo en
        # pos.printer ni en pos.config (los valores son del core).
        settings = self.env["res.config.settings"]
        summary = (
            "lr_cash_printer_name",
            "lr_cash_printer_ip",
            "lr_cash_printer_lna",
            "lr_cash_printer_cashdrawer",
            "lr_cash_printer_paper",
            "lr_cash_printer_timeout",
        )
        fields_get = settings.fields_get(summary)
        for name in summary:
            field = settings._fields[name]
            self.assertTrue(field.compute, name)
            self.assertIsNone(getattr(field, "inverse", None), name)
            self.assertTrue(fields_get[name]["readonly"], name)
        for core_field in ("printer_ip", "use_lna", "use_cashdrawer", "paper_size", "timeout"):
            self.assertIn(core_field, self.env["pos.printer"]._fields)
        self.assertNotIn("lr_cash_printer_ip", self.env["pos.printer"]._fields)
        self.assertNotIn("lr_cash_printer_ip", self.env["pos.config"]._fields)
        arch = self.env.ref("la_recaida_pos_config.res_config_settings_view_form").arch
        self.assertIn("lr_cash_printer_ip", arch)
        self.assertIn('readonly="1"', arch)

    def test_cash_printer_summary_without_printer(self):
        before = self.config.receipt_printer_ids
        try:
            self.config.write({"receipt_printer_ids": [(5, 0, 0)]})
            settings = self.env["res.config.settings"].create(
                {"pos_config_id": self.config.id}
            )
            self.assertEqual(settings.lr_cash_printer_name, "Sin impresora de recibos")
            self.assertFalse(settings.lr_cash_printer_ip)
        finally:
            self.config.write({"receipt_printer_ids": [(6, 0, before.ids)]})

    def test_ticket_format_block_uses_core_fields_only(self):
        arch = self.env.ref("la_recaida_pos_config.res_config_settings_view_form").arch
        self.assertIn("Formato de ticket", arch)
        for name in (
            "pos_use_header_or_footer",
            "pos_receipt_header",
            "pos_receipt_footer",
            "pos_use_custom_receipt_info",
            "pos_custom_phone",
            "pos_custom_email",
            "pos_custom_website",
            "pos_custom_receipt_address",
            "pos_custom_logo",
        ):
            self.assertIn(name, arch)
            self.assertIn(name, self.env["res.config.settings"]._fields)
        # Un solo lugar para el logo: ya no se repite en Apariencia.
        self.assertEqual(arch.count('name="pos_custom_logo"'), 1)

    def test_toggle_writes_the_core_config_field(self):
        before = (self.config.iface_printbill, self.config.basic_receipt)
        self.env["res.config.settings"].with_user(self.manager).create(
            {
                "pos_config_id": self.config.id,
                "pos_iface_printbill": True,
                "pos_basic_receipt": True,
            }
        )
        self.assertTrue(self.config.iface_printbill)
        self.assertTrue(self.config.basic_receipt)
        # Deshacer para no dejar la config del POS cambiada.
        self.config.write(
            {"iface_printbill": before[0], "basic_receipt": before[1]}
        )
