from types import SimpleNamespace
from unittest import mock

from odoo.addons.la_recaida_employees.models._security import (
    lr_skip_capacity_context,
)
from odoo.addons.la_recaida_kds.controllers.kds import KdsController, _lr_tax_legend
from odoo.addons.la_recaida_kds.models import kds_print_job, kds_printer
from odoo.addons.la_recaida_kds.models.kds_printer import KdsPrinter
from odoo.addons.la_recaida_kds.models.pos_order_line import lr_kds_internal_context
from odoo.addons.point_of_sale.tests.common import CommonPosTest
from odoo.tools.binary import BinaryBytes
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import new_test_user, tagged


@tagged("post_install", "-at_install")
class TestKdsComandas(CommonPosTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.kds_category = cls.env["pos.category"].create(
            {"name": "KDS Bar Test", "kds_station": "bar"}
        )
        template = cls.env["product.template"].create(
            {
                "name": "KDS Test Beer",
                "available_in_pos": True,
                "list_price": 10.0,
                "pos_categ_ids": [(6, 0, [cls.kds_category.id])],
            }
        )
        cls.kds_product = template.product_variant_id
        cls.pos_config_usd.open_ui()
        cls.pos_config_usd.current_session_id.set_opening_control(0, None)

    def test_kds_access_uses_dedicated_groups(self):
        """El grupo POS general no basta: KDS exige sus propios grupos."""
        company = self.env.company
        common = {
            "company_id": company.id,
            "company_ids": [(6, 0, [company.id])],
        }
        pos_only = new_test_user(
            self.env,
            login="qa_kds_pos_only",
            groups="base.group_user,point_of_sale.group_pos_user",
            **common,
        )
        kds_only = new_test_user(
            self.env,
            login="qa_kds_only",
            groups="base.group_user,la_recaida_kds.group_lr_kds_user",
            **common,
        )
        kds_user = new_test_user(
            self.env,
            login="qa_kds_user",
            groups="base.group_user,point_of_sale.group_pos_user,"
            "la_recaida_kds.group_lr_kds_user",
            **common,
        )
        kds_manager = new_test_user(
            self.env,
            login="qa_kds_manager",
            groups="base.group_user,point_of_sale.group_pos_user,"
            "la_recaida_kds.group_lr_kds_manager",
            **common,
        )
        pos_manager = new_test_user(
            self.env,
            login="qa_kds_pos_manager",
            groups="base.group_user,point_of_sale.group_pos_manager",
            **common,
        )
        self.assertFalse(pos_only._lr_can_use_kds())
        # El grupo KDS no sustituye las ACL del grupo POS base.
        self.assertFalse(kds_only._lr_can_use_kds())
        self.assertTrue(kds_user._lr_can_use_kds())
        self.assertFalse(kds_user._lr_can_manage_kds())
        self.assertTrue(kds_manager._lr_can_use_kds())
        self.assertTrue(kds_manager._lr_can_manage_kds())
        # El encargado POS conserva el KDS de gestión por herencia.
        self.assertTrue(pos_manager._lr_can_manage_kds())

    def test_kds_sent_at_loaded_to_pos(self):
        """El frontend bloquea el cambio de tipo tras enviar (E3): necesita
        ver `kds_sent_at`, así que debe viajar en la carga de datos del POS."""
        fields = self.env["pos.order.line"]._load_pos_data_fields(
            self.pos_config_usd
        )
        self.assertIn("kds_sent_at", fields)

    def _create_order(self):
        order, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.pos_config_usd,
                "line_data": [
                    {
                        "product_id": self.kds_product.id,
                        "qty": 2,
                        "price_unit": 10.0,
                        "price_subtotal": 20.0,
                        "price_subtotal_incl": 20.0,
                    }
                ],
            }
        )
        return order

    def _create_course(self, order, name="Fuerte", fired=False):
        return self.env["restaurant.order.course"].create(
            {"order_id": order.id, "name": name, "fired": fired}
        )

    def test_ticket_html_renders_and_escapes_notes(self):
        order = self._create_order()
        line = order.lines
        line.with_context(**lr_kds_internal_context()).write(
            {"customer_note": "<b>sin cebolla</b>"}
        )
        order.write({"general_customer_note": "<script>alert(1)</script>"})
        html = KdsController()._kds_ticket_html(order, "bar")
        self.assertIn(order.config_id.company_id.name, html)
        self.assertIn("&lt;b&gt;sin cebolla&lt;/b&gt;", html)
        self.assertNotIn("<b>sin cebolla</b>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertNotIn("<script>alert(1)</script>", html)

    def test_cuenta_html_escapes_notes(self):
        order = self._create_order()
        line = order.lines
        line.with_context(**lr_kds_internal_context()).write(
            {"customer_note": "<b>sin cebolla</b>"}
        )
        order.write({"general_customer_note": "<script>alert(1)</script>"})
        html = KdsController()._kds_cuenta_html(order)
        self.assertIn(order.config_id.company_id.name, html)
        self.assertIn("&lt;b&gt;sin cebolla&lt;/b&gt;", html)
        self.assertNotIn("<b>sin cebolla</b>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertNotIn("<script>alert(1)</script>", html)

    def test_printed_business_name_and_tax_legend_come_from_config(self):
        # Nombre y leyenda de IVA salen de la configuracion, no de literales:
        # otro negocio/impuestos en otra terminal no imprime datos del bar.
        order = self._create_order()
        config = order.config_id
        config.company_id.write({"name": "QA Negocio SA"})
        cuenta = KdsController()._kds_cuenta_html(order)
        self.assertIn("QA Negocio SA", cuenta)
        self.assertIn("Precios con IVA incluido", cuenta)
        self.assertNotIn("CANTARITOS", cuenta)

        subtotal_order = SimpleNamespace(
            config_id=SimpleNamespace(iface_tax_included="subtotal")
        )
        self.assertIn("Precios sin IVA incluido", _lr_tax_legend(subtotal_order))
        self.assertNotIn("Precios con IVA incluido", _lr_tax_legend(subtotal_order))

        ticket = KdsController()._kds_ticket_html(order, "bar")
        self.assertIn("QA Negocio SA", ticket)
        payload = self.env["kds.printer"]._ticket_bytes(
            order, "bar", order.lines
        )
        self.assertIn("QA Negocio SA", payload.decode("cp437"))

    def test_client_cannot_clear_kds_sent_at(self):
        line = self._create_order().lines
        with self.assertRaises(AccessError):
            line.write({"kds_sent_at": False})
        with self.assertRaises(AccessError):
            line.write({"kds_state": "done"})
        self.assertTrue(line.kds_sent_at)
        line.with_context(**lr_kds_internal_context()).write(
            {"kds_sent_at": False}
        )
        self.assertFalse(line.kds_sent_at)

    def _printer(self):
        return self.env["kds.printer"].create(
            {
                "name": "QA cola",
                "station": "bar",
                "ip": "192.168.1.50",
                "port": 9100,
            }
        )

    def _job(self, printer):
        return self.env["kds.print.job"].sudo().create(
            {
                "printer_id": printer.id,
                "station": "bar",
                "payload": BinaryBytes(b"ticket"),
            }
        )

    def test_print_job_marks_sent(self):
        job = self._job(self._printer())
        with mock.patch.object(
            kds_print_job, "_send_to_printer", return_value=True
        ) as send:
            job._send_once()
        self.assertEqual(send.call_count, 1)
        self.assertEqual(job.state, "sent")
        self.assertEqual(job.attempts, 1)
        self.assertTrue(job.sent_at)
 
    def test_print_job_updates_as_admin_user(self):
        # El cron no es miembro del grupo de gestión: la escritura del
        # resultado es interna y no puede depender de su ACL.
        job = self._job(self._printer())
        admin = self.env.ref("base.user_admin")
        with mock.patch.object(
            kds_print_job, "_send_to_printer", return_value=True
        ):
            job.with_user(admin)._send_once()
        self.assertEqual(job.state, "sent")
        self.assertEqual(job.attempts, 1)
 
    def test_print_job_keeps_pending_on_failure(self):
        job = self._job(self._printer())
        with mock.patch.object(
            kds_print_job, "_send_to_printer", return_value=False
        ):
            job._send_once()
        self.assertEqual(job.state, "pending")
        self.assertEqual(job.attempts, 1)
        self.assertTrue(job.next_attempt_at)
        self.assertTrue(job.last_error)

    def test_print_job_fails_after_max_attempts(self):
        job = self._job(self._printer())
        job.write({"attempts": 4})
        with mock.patch.object(
            kds_print_job, "_send_to_printer", return_value=False
        ):
            job._send_once()
        self.assertEqual(job.state, "failed")
        self.assertEqual(job.attempts, 5)

    def test_usb_printer_requires_device_node(self):
        with self.assertRaises(ValidationError):
            self.env["kds.printer"].create(
                {
                    "name": "USB mala",
                    "station": "bar",
                    "conn_type": "usb",
                    "usb_path": "/etc/hosts",
                }
            )
        printer = self.env["kds.printer"].create(
            {
                "name": "USB QA",
                "station": "bar",
                "conn_type": "usb",
                "usb_path": "/dev/usb/lp0",
            }
        )
        self.assertFalse(printer.ip)

    def test_send_to_printer_dispatches_by_conn_type(self):
        net = self._printer()
        usb = self.env["kds.printer"].create(
            {
                "name": "USB QA",
                "station": "bar",
                "conn_type": "usb",
                "usb_path": "/dev/usb/lp0",
            }
        )
        with (
            mock.patch.object(
                kds_printer, "_send_payload", return_value=True
            ) as send_net,
            mock.patch.object(
                kds_printer,
                "lr_send_escpos",
                return_value={"ok": True, "error": "", "status": 0x18},
            ) as send_usb,
        ):
            self.assertTrue(net._send_raw(b"x"))
            self.assertTrue(usb._send_raw(b"y"))
        send_net.assert_called_once_with("192.168.1.50", 9100, b"x")
        send_usb.assert_called_once_with("/dev/usb/lp0", b"y")

    def test_print_job_usb_uses_device_error(self):
        usb = self.env["kds.printer"].create(
            {
                "name": "USB QA error",
                "station": "bar",
                "conn_type": "usb",
                "usb_path": "/dev/usb/lp0",
            }
        )
        job = self._job(usb)
        with mock.patch.object(
            kds_printer,
            "lr_send_escpos",
            return_value={"ok": False, "error": "papel agotado", "status": 0x38},
        ):
            job._send_once()
        self.assertEqual(job.state, "pending")
        self.assertEqual(job.last_error, "papel agotado")
        self.assertEqual(job.attempts, 1)

        job.write({"attempts": 4})
        with mock.patch.object(
            kds_printer,
            "lr_send_escpos",
            return_value={"ok": False, "error": "papel agotado", "status": 0x38},
        ):
            job._send_once()
        self.assertEqual(job.state, "failed")
        self.assertEqual(job.attempts, 5)
        self.assertEqual(job.last_error, "papel agotado")

    def test_print_job_network_keeps_generic_error(self):
        job = self._job(self._printer())
        with mock.patch.object(kds_printer, "_send_payload", return_value=False):
            job._send_once()
        self.assertEqual(job.state, "pending")
        self.assertEqual(
            job.last_error, "No se pudo conectar con la impresora."
        )

    def test_queue_ticket_creates_persistent_job(self):
        printer = self._printer()
        order = self._create_order()
        with mock.patch.object(
            KdsPrinter, "_ticket_bytes", return_value=b"ticket"
        ):
            self.assertTrue(
                self.env["kds.printer"]._queue_ticket(
                    order, "bar", order.lines
                )
            )
        job = self.env["kds.print.job"].sudo().search(
            [("printer_id", "=", printer.id)], limit=1
        )
        self.assertTrue(job)
        self.assertEqual(job.state, "pending")
        self.assertEqual(job.order_id, order)

    def test_split_child_prints_root_note(self):
        if "lr_split_root_id" not in self.env["pos.order"]._fields:
            self.skipTest("split check no instalado")
        root = self._create_order()
        root.write({"general_customer_note": "SIN CEBOLLA QA"})
        child = self._create_order()
        child.write(
            {"lr_split_root_id": root.id, "lr_is_split_child": True}
        )
        payload = self.env["kds.printer"]._ticket_bytes(
            child, "bar", child.lines
        )
        self.assertIn("SIN CEBOLLA QA", payload.decode("cp437"))

    def test_cancel_does_not_mark_delivered_line(self):
        order = self._create_order()
        line = order.lines
        line.with_context(**lr_kds_internal_context()).write(
            {"kds_state": "done", "lr_kds_event": "modified"}
        )
        order.with_context(**lr_skip_capacity_context()).write(
            {"state": "cancel"}
        )
        self.assertEqual(line.lr_kds_event, "modified")

    def test_printer_rejects_non_private_targets(self):
        values = {"name": "QA printer", "station": "bar", "port": 9100}
        for ip in ("8.8.8.8", "127.0.0.1", "169.254.169.254", "not-an-ip"):
            with self.assertRaises(ValidationError):
                self.env["kds.printer"].create({**values, "ip": ip})
        with self.assertRaises(ValidationError):
            self.env["kds.printer"].create(
                {**values, "ip": "192.168.1.50", "port": 0}
            )
        printer = self.env["kds.printer"].create(
            {**values, "ip": "192.168.1.50"}
        )
        self.assertTrue(printer)

    def _create_course_line(self, order, course, qty=1):
        return self.env["pos.order.line"].create(
            {
                "order_id": order.id,
                "product_id": self.kds_product.id,
                "course_id": course.id,
                "qty": qty,
                "price_unit": 10.0,
                "price_subtotal": 10.0 * qty,
                "price_subtotal_incl": 10.0 * qty,
            }
        )

    def _board(self):
        return self.env["pos.order.line"]._kds_board_lines("bar")

    def test_general_customer_note_is_printed(self):
        order = self._create_order()
        order.write({"general_customer_note": "SIN CEBOLLA QA"})
        payload = self.env["kds.printer"]._ticket_bytes(
            order, "bar", order.lines
        )
        text = payload.decode("cp437")
        self.assertIn("NOTA CLIENTE", text)
        self.assertIn("SIN CEBOLLA QA", text)
        self.assertIn(order.config_id.company_id.name, text)

        from odoo.addons.la_recaida_kds.controllers.kds import KdsController

        html = KdsController()._kds_ticket_html(order, "bar")
        self.assertIn("SIN CEBOLLA QA", html)
        self.assertIn(order.config_id.company_id.name, html)

    def test_thermal_delta_prints_only_added_line(self):
        order = self._create_order()
        original = order.lines
        original.customer_note = "ORIGINAL"
        added = self.env["pos.order.line"].create(
            {
                "order_id": order.id,
                "product_id": self.kds_product.id,
                "qty": 1.0,
                "price_unit": 10.0,
                "price_subtotal": 10.0,
                "price_subtotal_incl": 10.0,
                "customer_note": "AGREGADA",
            }
        )
        payload = self.env["kds.printer"]._ticket_bytes(
            order,
            "bar",
            original | added,
            qty_by_line={added.id: 1.0},
        )
        text = payload.decode("cp437")
        self.assertIn("AGREGADA", text)
        self.assertIn("AGREGADO", text)
        self.assertNotIn("ORIGINAL", text)

    def test_mesa_ticket_reprint_includes_all_checks(self):
        floor = self.env["restaurant.floor"].create({"name": "QA KDS Mesa"})
        table = self.env["restaurant.table"].create(
            {"floor_id": floor.id, "table_number": 31, "seats": 4}
        )
        root, _refund = self.create_backend_pos_order(
            {
                "pos_config": self.pos_config_usd,
                "order_data": {"table_id": table.id},
                "line_data": [{"product_id": self.kds_product.id, "qty": 2}],
            }
        )
        child, _refund2 = self.create_backend_pos_order(
            {
                "pos_config": self.pos_config_usd,
                "order_data": {"table_id": table.id},
                "line_data": [{"product_id": self.kds_product.id, "qty": 1}],
            }
        )
        self.assertTrue(root.lines.kds_sent_at)
        self.assertTrue(child.lines.kds_sent_at)

        # La reimpresión con la primera cuenta debe traer las líneas de
        # todas las cuentas de la mesa: es un ticket mesa+curso. El HTML
        # lista las comandas incluidas en el pie.
        from odoo.addons.la_recaida_kds.controllers.kds import KdsController

        controller = KdsController()
        html = controller._kds_ticket_html(root, "bar")
        self.assertIn("Mesa 31", html)
        self.assertIn("2 cuentas", html)
        # Ambas cuentas entran: qty 2 de la raíz y qty 1 de la hija.
        self.assertEqual(html.count('<div class="item">'), 2)
        self.assertIn(">2</span>", html)
        self.assertIn(">1</span>", html)

    def test_bar_order_is_sent_without_table(self):
        order = self._create_order()
        self.assertFalse(order.table_id)
        line = order.lines
        self.assertEqual(line.kds_station, "bar")
        self.assertEqual(line.kds_state, "new")
        self.assertTrue(line.kds_sent_at)

    def test_line_without_name_gets_product_name(self):
        order = self._create_order()
        line = self.env["pos.order.line"].create(
            {
                "order_id": order.id,
                "product_id": self.kds_product.id,
                "qty": 1,
                "price_unit": 10.0,
                "price_subtotal": 10.0,
                "price_subtotal_incl": 10.0,
            }
        )
        self.assertEqual(line.name, self.kds_product.display_name)

    def test_payment_does_not_mark_served(self):
        order = self._create_order()
        line = order.lines
        line.kds_set_state("preparing")

        order.write({"state": "paid"})

        self.assertEqual(line.kds_state, "preparing")
        self.assertFalse(line.kds_done_at)
        self.assertIn(line, self._board())

        line.kds_set_state("done")
        self.assertEqual(line.kds_state, "done")
        self.assertTrue(line.kds_done_at)
        self.assertNotIn(line, self._board())

    def test_payment_does_not_send_unsent_line(self):
        order = self._create_order()
        line = order.lines
        line.with_context(**lr_kds_internal_context()).kds_sent_at = False
        self.assertNotIn(line, self._board())

        order.write({"state": "paid"})

        self.assertFalse(line.kds_sent_at)
        self.assertFalse(line.kds_done_at)
        self.assertNotIn(line, self._board())

    def test_qty_increase_on_sent_line_prints_only_delta(self):
        order = self._create_order()
        line = order.lines
        self.assertTrue(line.kds_sent_at)
        self.assertEqual(line.qty, 2)

        with mock.patch.object(KdsPrinter, "_queue_ticket", return_value=True) as queue:
            line.write({"qty": 3})
        queue.assert_called_once()
        _args, kwargs = queue.call_args
        self.assertEqual(kwargs["qty_by_line"], {line.id: 1})
        self.assertEqual(line.lr_kds_event, "modified")
        self.assertIn(line, self._board())

        # El ticket del delta trae solo lo agregado, no el total (3x).
        payload = self.env["kds.printer"]._ticket_bytes(
            order, "bar", line, qty_by_line={line.id: 1}
        )
        self.assertIn(b"AGREGADO", payload)
        self.assertIn(b"1x KDS Test Beer", payload)
        self.assertNotIn(b"3x KDS Test Beer", payload)

        # Reescribir la misma cantidad o bajarla no reimprime el delta.
        with mock.patch.object(KdsPrinter, "_queue_ticket", return_value=True) as queue:
            line.write({"qty": 3})
            line.write({"qty": 2})
        queue.assert_not_called()

    def test_qty_increase_on_unsent_line_does_not_print(self):
        line = self._create_order().lines
        line.with_context(**lr_kds_internal_context()).kds_sent_at = False
        with mock.patch.object(KdsPrinter, "_queue_ticket", return_value=True) as queue:
            line.write({"qty": 5})
        queue.assert_not_called()
        self.assertFalse(line.kds_sent_at)

    def test_state_timestamps_and_recall(self):
        line = self._create_order().lines
        line.kds_set_state("preparing")
        self.assertTrue(line.kds_started_at)
        self.assertFalse(line.kds_ready_at)
        line.kds_set_state("ready")
        self.assertTrue(line.kds_ready_at)
        line.kds_set_state("done")
        self.assertTrue(line.kds_done_at)
        sent_at = line.kds_sent_at
        line.with_context(**lr_kds_internal_context()).write(
            {
                "lr_kds_event": "partial_cancel",
                "lr_kds_confirmed_at": line.kds_done_at,
            }
        )
        line.kds_set_state("new")
        self.assertEqual(line.kds_state, "new")
        self.assertGreaterEqual(line.kds_sent_at, sent_at)
        self.assertFalse(line.kds_started_at)
        self.assertFalse(line.kds_ready_at)
        self.assertFalse(line.kds_done_at)
        self.assertEqual(line.lr_kds_event, "new")
        self.assertFalse(line.lr_kds_confirmed_at)

    def test_course_is_sent_only_when_fired(self):
        order = self._create_order()
        course = self._create_course(order)
        line = self._create_course_line(order, course)

        # Un curso sin disparar no envia su linea: no hay kds_sent_at, no
        # se ve en el tablero de /kds/data y no se imprime al crearse.
        self.assertFalse(course.fired)
        self.assertFalse(line.kds_sent_at)
        self.assertFalse(line._kds_visible())
        self.assertNotIn(line, self._board())
        with mock.patch.object(KdsPrinter, "_queue_ticket", return_value=True) as queue:
            course.write({"fired": True})
        self.assertTrue(course.fired)
        self.assertTrue(course.fired_date)
        self.assertTrue(line.kds_sent_at)
        self.assertTrue(line._kds_visible())
        self.assertIn(line, self._board())
        queue.assert_called_once()

    def test_repeated_fire_does_not_resend_or_reprint(self):
        order = self._create_order()
        course = self._create_course(order)
        line = self._create_course_line(order, course)
        with mock.patch.object(KdsPrinter, "_queue_ticket", return_value=True) as queue:
            course.write({"fired": True})
            sent_at = line.kds_sent_at
            self.assertEqual(queue.call_count, 1)
            # Repetir el disparo o sincronizar el curso no reenvia ni
            # reimprime: la tarjeta no se duplica.
            course.write({"fired": True})
            course.write({"index": 1})
        self.assertEqual(queue.call_count, 1)
        self.assertEqual(line.kds_sent_at, sent_at)
        self.assertEqual(len(course.line_ids._kds_visible_lines()), 1)
        self.assertIn(line, self._board())

    def test_unsent_course_line_split_fires_with_the_course(self):
        order = self._create_order()
        course = self._create_course(order)
        line = self._create_course_line(order, course)
        self.assertFalse(line.kds_sent_at)
        with mock.patch.object(KdsPrinter, "_queue_ticket", return_value=True) as queue:
            self._create_course_line(order, course)
        queue.assert_not_called()
        course.write({"fired": True})
        self.assertEqual(len(course.line_ids._kds_visible_lines()), 2)
