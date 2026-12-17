import base64
import errno
import struct
from contextlib import ExitStack
from unittest import mock

from odoo import Command, api
from odoo.exceptions import UserError, ValidationError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from odoo.addons.la_recaida_base.models import lr_print_transport
from odoo.addons.la_recaida_base.models.lr_print_transport import lr_send_escpos


def _status_ioctl(value):
    def _ioctl(_fd, _request, buf):
        buf[:] = struct.pack("I", value)
        return 0

    return _ioctl


@tagged("post_install", "-at_install")
class TestLrPrintTransport(TransactionCase):
    def _patched_write(self, status=0x18, ioctl=None):
        payload = b"ticket"
        stack = ExitStack()
        stack.enter_context(
            mock.patch.object(lr_print_transport.os, "open", return_value=10)
        )
        write = mock.Mock(return_value=len(payload))
        stack.enter_context(
            mock.patch.object(lr_print_transport.os, "write", write)
        )
        stack.enter_context(
            mock.patch.object(lr_print_transport.os, "fsync")
        )
        stack.enter_context(mock.patch.object(lr_print_transport.os, "close"))
        stack.enter_context(
            mock.patch.object(
                lr_print_transport.select, "select", return_value=([], [10], [])
            )
        )
        ioctl = ioctl or _status_ioctl(status)
        stack.enter_context(
            mock.patch.object(lr_print_transport.fcntl, "ioctl", side_effect=ioctl)
        )
        return stack, write

    def test_invalid_path_rejected(self):
        result = lr_send_escpos("/etc/passwd", b"x")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "ruta USB inválida")
        self.assertIsNone(result["status"])

    def test_paper_out_is_error_and_does_not_write(self):
        stack, write = self._patched_write(status=0x38)
        with stack:
            result = lr_send_escpos("/dev/usb/lp0", b"ticket")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "papel agotado")
        self.assertEqual(result["status"], 0x38)
        write.assert_not_called()

    def test_printer_error_status_rejected(self):
        # LP_PERRORP (0x08) activo bajo: 0 significa error de impresora.
        stack, write = self._patched_write(status=0x10)
        with stack:
            result = lr_send_escpos("/dev/usb/lp0", b"ticket")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "impresora en error")
        write.assert_not_called()

    def test_offline_printer_rejected(self):
        stack, write = self._patched_write(status=0x08)
        with stack:
            result = lr_send_escpos("/dev/usb/lp0", b"ticket")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "impresora fuera de línea")
        write.assert_not_called()

    def test_permission_denied_is_translated(self):
        with mock.patch.object(
            lr_print_transport.os,
            "open",
            side_effect=PermissionError(errno.EACCES, "Permission denied"),
        ):
            result = lr_send_escpos("/dev/usb/lp0", b"ticket")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "permiso denegado")

    def test_write_complete_with_healthy_status(self):
        stack, write = self._patched_write(status=0x18)
        with stack:
            result = lr_send_escpos("/dev/usb/lp0", b"ticket")
        self.assertTrue(result["ok"])
        self.assertEqual(result["error"], "")
        self.assertEqual(result["status"], 0x18)
        write.assert_called_once_with(10, b"ticket")

    def test_enotty_ioctl_allows_write(self):
        stack, write = self._patched_write(
            ioctl=mock.Mock(side_effect=OSError(errno.ENOTTY, "not a tty"))
        )
        with stack:
            result = lr_send_escpos("/dev/usb/lp0", b"ticket")
        self.assertTrue(result["ok"])
        self.assertIsNone(result["status"])
        write.assert_called_once()


@tagged("post_install", "-at_install")
class TestUsbPrinterModel(TransactionCase):
    def test_usb_path_is_validated(self):
        with self.assertRaises(ValidationError):
            self.env["pos.printer"].create(
                {
                    "name": "USB mala",
                    "printer_type": "lr_usb_escpos",
                    "usb_path": "/etc/hosts",
                    "use_type": "receipt",
                }
            )
        printer = self.env["pos.printer"].create(
            {
                "name": "USB buena",
                "printer_type": "lr_usb_escpos",
                "usb_path": "/dev/usb/lp0",
                "use_type": "receipt",
            }
        )
        self.assertIn(
            "usb_path", self.env["pos.printer"]._load_pos_data_fields(self.env["pos.config"])
        )
        self.assertEqual(printer.printer_type, "lr_usb_escpos")

    def test_receipt_test_reports_usb_error(self):
        company = self.env.company
        printer = self.env["pos.printer"].create(
            {
                "name": "USB prueba",
                "printer_type": "lr_usb_escpos",
                "usb_path": "/dev/usb/lp0",
                "use_type": "receipt",
            }
        )
        journal = self.env["account.journal"].create(
            {
                "name": "USB prueba Journal",
                "code": "USBT",
                "type": "sale",
                "company_id": company.id,
            }
        )
        config = self.env["pos.config"].create(
            {
                "name": "USB prueba POS",
                "closing_journal_id": journal.id,
                "receipt_printer_ids": [Command.link(printer.id)],
            }
        )
        manager = new_test_user(
            self.env,
            login="qa_usb_receipt_manager",
            groups="base.group_user,point_of_sale.group_pos_manager",
            company_id=company.id,
            company_ids=[(6, 0, [company.id])],
        )
        with mock.patch(
            "odoo.addons.la_recaida_cash.models.pos_printer.lr_send_escpos",
            return_value={"ok": False, "error": "papel agotado", "status": 0x38},
        ):
            with self.assertRaisesRegex(UserError, "papel agotado"):
                config.with_user(manager).lr_receipt_printer_test(
                    config.id, printer.id
                )
        saved = config.with_user(manager).lr_receipt_printer_save(
            config.id,
            printer.id,
            {
                "name": "USB prueba 2",
                "usb_path": "/dev/ttyUSB0",
                "use_cashdrawer": True,
                "paper_size": "80",
                "timeout": 5000,
            },
        )
        self.assertEqual(saved, printer.id)
        self.assertEqual(printer.usb_path, "/dev/ttyUSB0")
        self.assertFalse(printer.printer_ip)
        with self.assertRaises(UserError):
            config.with_user(manager).lr_receipt_printer_save(
                config.id,
                printer.id,
                {"name": "USB prueba 2", "usb_path": "/etc/passwd"},
            )


@tagged("post_install", "-at_install")
class TestUsbReceiptRpc(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with cls.registry.cursor() as cr:
            env = api.Environment(cr, 1, {})
            company = env.company
            journal = env["account.journal"].create(
                {
                    "name": "USB RPC Journal",
                    "code": "USBJ",
                    "type": "sale",
                    "company_id": company.id,
                }
            )
            usb_printer = env["pos.printer"].create(
                {
                    "name": "QA Caja USB",
                    "printer_type": "lr_usb_escpos",
                    "usb_path": "/dev/usb/lp0",
                    "use_type": "receipt",
                    "paper_size": "80",
                }
            )
            unlinked_usb = env["pos.printer"].create(
                {
                    "name": "QA Caja USB Suelta",
                    "printer_type": "lr_usb_escpos",
                    "usb_path": "/dev/usb/lp0",
                    "use_type": "receipt",
                }
            )
            epos_printer = env["pos.printer"].create(
                {
                    "name": "QA Caja ePOS",
                    "printer_type": "epson_epos",
                    "printer_ip": "127.0.0.1:9103",
                    "use_type": "receipt",
                }
            )
            config = env["pos.config"].create(
                {
                    "name": "USB RPC POS",
                    "company_id": company.id,
                    "closing_journal_id": journal.id,
                    "receipt_printer_ids": [
                        Command.link(usb_printer.id),
                        Command.link(epos_printer.id),
                    ],
                }
            )
            new_test_user(
                env,
                login="lr_usb_cashier",
                password="lr_usb_cashier",
                groups="base.group_user,point_of_sale.group_pos_user",
                company_id=company.id,
                company_ids=[(6, 0, [company.id])],
            )
            new_test_user(
                env,
                login="lr_usb_plain",
                password="lr_usb_plain",
                groups="base.group_user",
                company_id=company.id,
                company_ids=[(6, 0, [company.id])],
            )
            cls.usb_printer_id = usb_printer.id
            cls.unlinked_id = unlinked_usb.id
            cls.epos_printer_id = epos_printer.id
            cls.config_id = config.id
            cr.commit()

    @classmethod
    def tearDownClass(cls):
        with cls.registry.cursor() as cr:
            env = api.Environment(cr, 1, {})
            if getattr(cls, "config_id", None):
                env["pos.config"].browse(cls.config_id).exists().unlink()
            printer_ids = [
                getattr(cls, "usb_printer_id", None),
                getattr(cls, "unlinked_id", None),
                getattr(cls, "epos_printer_id", None),
            ]
            env["pos.printer"].browse(
                [pid for pid in printer_ids if pid]
            ).exists().unlink()
            env["res.users"].with_context(active_test=False).search(
                [("login", "in", ["lr_usb_cashier", "lr_usb_plain"])]
            ).unlink()
            cr.commit()
        super().tearDownClass()

    def _route(self, printer_id, payload="", open_cashbox=False):
        return self.make_jsonrpc_request(
            "/lr/pos/usb-receipt/print",
            {
                "printer_id": printer_id,
                "payload_b64": payload,
                "open_cashbox": open_cashbox,
            },
        )

    def test_route_returns_device_status(self):
        self.authenticate("lr_usb_cashier", "lr_usb_cashier")
        payload = base64.b64encode(b"ticket").decode()
        with mock.patch(
            "odoo.addons.la_recaida_cash.models.pos_printer.lr_send_escpos",
            return_value={"ok": True, "error": "", "status": 0x18},
        ) as send:
            result = self._route(self.usb_printer_id, payload)
        self.assertEqual(result, {"ok": True, "error": "", "status": 0x18})
        send.assert_called_once_with("/dev/usb/lp0", b"ticket")

    def test_route_returns_ok_false_on_device_error(self):
        self.authenticate("lr_usb_cashier", "lr_usb_cashier")
        with mock.patch(
            "odoo.addons.la_recaida_cash.models.pos_printer.lr_send_escpos",
            return_value={"ok": False, "error": "papel agotado", "status": 0x38},
        ):
            result = self._route(self.usb_printer_id, base64.b64encode(b"x").decode())
        self.assertEqual(
            result, {"ok": False, "error": "papel agotado", "status": 0x38}
        )

    def test_route_open_cashbox_prepends_pulse(self):
        self.authenticate("lr_usb_cashier", "lr_usb_cashier")
        with mock.patch(
            "odoo.addons.la_recaida_cash.models.pos_printer.lr_send_escpos",
            return_value={"ok": True, "error": "", "status": 0x18},
        ) as send:
            result = self._route(self.usb_printer_id, "", True)
        self.assertTrue(result["ok"])
        send.assert_called_once_with("/dev/usb/lp0", b"\x1bp\x00\x19\xfa")

    def test_route_rejects_unlinked_printer(self):
        self.authenticate("lr_usb_cashier", "lr_usb_cashier")
        with self.assertRaises(JsonRpcException):
            self._route(self.unlinked_id, "")

    def test_route_rejects_non_pos_user(self):
        self.authenticate("lr_usb_plain", "lr_usb_plain")
        with self.assertRaises(JsonRpcException):
            self._route(self.usb_printer_id, "")

    def test_route_rejects_non_usb_printer(self):
        self.authenticate("lr_usb_cashier", "lr_usb_cashier")
        with self.assertRaises(JsonRpcException):
            self._route(self.epos_printer_id, "")

    def test_route_rejects_invalid_base64(self):
        self.authenticate("lr_usb_cashier", "lr_usb_cashier")
        with self.assertRaises(JsonRpcException):
            self._route(self.usb_printer_id, "no-base64!")

    def test_route_rejects_oversized_ticket(self):
        self.authenticate("lr_usb_cashier", "lr_usb_cashier")
        oversized = base64.b64encode(b"x" * (1024 * 1024 + 1)).decode()
        with self.assertRaises(JsonRpcException):
            self._route(self.usb_printer_id, oversized)
