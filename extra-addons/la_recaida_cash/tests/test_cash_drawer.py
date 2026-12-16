from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.la_recaida_employees.models._security import (
    lr_skip_capacity_context,
)


@tagged("post_install", "-at_install")
class TestCashDrawer(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        journal = cls.env["account.journal"].create(
            {
                "name": "Caja Gaveta",
                "code": "CGVTA",
                "type": "cash",
                "company_id": cls.company.id,
            }
        )
        cls.cash_pm = cls.env["pos.payment.method"].create(
            {
                "name": "Efectivo Gaveta",
                "type": "cash",
                "journal_id": journal.id,
                "company_id": cls.company.id,
            }
        )
        cls.config = cls.env["pos.config"].create(
            {
                "name": "Drawer POS",
                "closing_journal_id": journal.id,
                "module_pos_hr": True,
                "payment_method_ids": [(6, 0, [cls.cash_pm.id])],
                "lr_cash_float_amount": 200.0,
            }
        )
        cls.cashier = cls.env["hr.employee"].create({"name": "Cajero Gaveta"})
        cls.other = cls.env["hr.employee"].create({"name": "Otro Cajero Gaveta"})
        cls.supervised = cls.env["hr.employee"].create({"name": "Mesero Gaveta"})
        cls.manager = cls.env["hr.employee"].create(
            {"name": "Encargado Gaveta", "pin": "4826"}
        )
        for employee, role in (
            (cls.cashier, "cashier"),
            (cls.other, "cashier"),
            (cls.supervised, "supervised"),
            (cls.manager, "manager"),
        ):
            cls.env["hr.employee"].lr_pos_employee_save(
                cls.config.id, employee.id, {"name": employee.name, "role": role}
            )
        cls.session = cls.env["pos.session"].create({"config_id": cls.config.id})
        cls.session.write(
            {
                "state": "opened",
                "employee_id": cls.cashier.id,
                "logged_employee_ids": [
                    (
                        6,
                        0,
                        [
                            cls.cashier.id,
                            cls.other.id,
                            cls.supervised.id,
                            cls.manager.id,
                        ],
                    )
                ],
            }
        )
        for employee in (cls.cashier, cls.other, cls.supervised, cls.manager):
            cls.env["hr.attendance"].create({"employee_id": employee.id})
        cls.order = cls.env["pos.order"].create(
            {
                "session_id": cls.session.id,
                "config_id": cls.config.id,
                "amount_tax": 0,
                "amount_total": 0,
                "amount_paid": 0,
                "amount_return": 0,
                "state": "draft",
            }
        )

    def _open(self, employee=None, **kwargs):
        return self.env["lr.pos.cash.drawer"].lr_open_drawer(
            self.session.id, (employee or self.cashier).id, **kwargs
        )

    def test_role_preset_close_session(self):
        preset = self.env["hr.employee"]._lr_role_preset
        self.assertTrue(preset("cashier")["lr_can_close_session"])
        self.assertTrue(preset("manager")["lr_can_close_session"])
        self.assertFalse(preset("supervised")["lr_can_close_session"])
        self.assertFalse(preset("restrictive")["lr_can_close_session"])

    def test_open_uses_float_and_blocks_second(self):
        drawer = self._open()
        self.assertEqual(drawer.opening_amount, 200.0)
        self.assertEqual(
            self.env["lr.pos.cash.drawer"]._lr_active_for_session(self.session),
            drawer,
        )
        with self.assertRaises(UserError):
            self._open(self.manager)

    def test_supervised_cannot_open(self):
        with self.assertRaises(AccessError):
            self._open(self.supervised)

    def test_expected_includes_cash_payment_and_move(self):
        drawer = self._open(opening_amount=200.0)
        self.env["pos.payment"].create(
            {
                "pos_order_id": self.order.id,
                "payment_method_id": self.cash_pm.id,
                "amount": 300.0,
                "payment_date": drawer.started_at,
            }
        )
        self.session.with_context(current_cashier_id=self.cashier.id).try_cash_in_out(
            "in", 50.0, "cambio", 0
        )
        expected = drawer._lr_expected_at(drawer.started_at)
        # Solo el pago (la ventana termina en la apertura): 200 + 300.
        self.assertEqual(expected, 500.0)

    def test_close_records_difference_and_locks(self):
        drawer = self._open(opening_amount=200.0)
        closed = drawer.with_context(
            current_cashier_id=self.cashier.id
        ).lr_close(180.0, note="faltante")
        self.assertEqual(closed.state, "closed")
        self.assertEqual(closed.counted_amount, 180.0)
        self.assertEqual(closed.difference_amount, -20.0)
        self.assertEqual(closed.counted_by_id, self.cashier)
        with self.assertRaises(UserError):
            closed.write({"opening_amount": 0.0})
        with self.assertRaises(UserError):
            closed.unlink()
        # La siguiente gaveta abre con el conteo anterior como fondo.
        following = self._open(self.manager)
        self.assertEqual(following.opening_amount, 180.0)

    def test_other_employee_blocked_from_cash_movement(self):
        self._open()
        with self.assertRaises(AccessError):
            self.session.with_context(
                current_cashier_id=self.other.id
            ).try_cash_in_out("in", 10.0, "prueba", 0)

    def test_manager_pin_override_allows_cash_movement(self):
        self._open()
        self.session.with_context(
            current_cashier_id=self.other.id,
            lr_approver_pin="4826",
            lr_approval_reason="cargo banco",
        ).try_cash_in_out("in", 10.0, "prueba", 0)
        operation = self.env["lr.pos.operation"].search(
            [("operation_type", "=", "cash_override")]
        )
        self.assertEqual(len(operation), 1)
        self.assertEqual(operation.requester_id, self.other)
        self.assertEqual(operation.approver_id, self.manager)
        self.assertEqual(operation.reason, "cargo banco")
        self.assertIn(f"solicitante={self.other.id}", operation.payload)
        self.assertIn(f"aprobador={self.manager.id}", operation.payload)
        self.assertEqual(operation.session_id, self.session)
        self.assertEqual(operation.config_id, self.config)
        event = self.env["lr.audit.event"].search(
            [
                ("kind_id.code", "=", "cash_out"),
                ("employee_id", "=", self.other.id),
            ]
        )
        self.assertTrue(event)
        self.assertEqual(event.approver_id, self.manager)
        self.assertEqual(event.reason_note, "cargo banco")
        self.assertIn(f"solicitante={self.other.id}", event.new_value)
        self.assertIn(f"aprobador={self.manager.id}", event.new_value)
        self.assertEqual(event.session_id, self.session)
        self.assertEqual(event.config_id, self.config)
        self.assertTrue(event.is_compliant)

    def test_close_requires_note_on_difference(self):
        drawer = self._open(opening_amount=200.0)
        with self.assertRaises(UserError):
            drawer.with_context(current_cashier_id=self.cashier.id).lr_close(180.0)
        closed = drawer.with_context(
            current_cashier_id=self.cashier.id
        ).lr_close(180.0, note="faltante de cambio")
        self.assertEqual(closed.difference_amount, -20.0)

    def test_block_clocked_in_toggle(self):
        attendance = self.env["hr.attendance"].search(
            [("employee_id", "=", self.cashier.id), ("check_out", "=", False)],
            limit=1,
        )
        self.assertTrue(attendance)
        self.config.lr_drawer_block_clocked_in = True
        with self.assertRaises(UserError):
            self.session.close_session_from_ui()
        self.config.lr_drawer_block_clocked_in = False
        result = self.session.close_session_from_ui()
        self.assertFalse(result["status"])
        self.assertEqual(result["type"], "draft_orders")
        attendance.write({"check_out": attendance.check_in})

    def test_cash_payment_requires_open_drawer_when_enabled(self):
        self.config.lr_require_open_drawer = True
        payload = {
            "payment_ids": [
                (0, 0, {"payment_method_id": self.cash_pm.id, "amount": 50.0})
            ]
        }
        with self.assertRaises(AccessError):
            self.order.with_context(
                current_cashier_id=self.cashier.id
            )._lr_check_cash_pay_capability(payload)
        self._open()
        self.order.with_context(
            current_cashier_id=self.cashier.id
        )._lr_check_cash_pay_capability(payload)

    def test_cash_payment_create_requires_open_drawer_when_enabled(self):
        self.config.lr_require_open_drawer = True
        vals = {
            "session_id": self.session.id,
            "config_id": self.config.id,
            "amount_tax": 0,
            "amount_total": 50.0,
            "amount_paid": 50.0,
            "amount_return": 0,
            "state": "draft",
            "payment_ids": [
                (0, 0, {"payment_method_id": self.cash_pm.id, "amount": 50.0})
            ],
        }
        before = self.env["pos.order"].search_count([])
        with self.assertRaises(AccessError):
            self.env["pos.order"].with_context(
                current_cashier_id=self.cashier.id
            ).create(dict(vals))
        # La guarda corre antes de super(): el rechazo no deja orden persistida.
        self.assertEqual(self.env["pos.order"].search_count([]), before)
        self.assertEqual(
            self.env["pos.payment"].search_count(
                [("payment_method_id", "=", self.cash_pm.id)]
            ),
            0,
        )
        self._open()
        order = self.env["pos.order"].with_context(
            current_cashier_id=self.cashier.id
        ).create(dict(vals))
        self.assertTrue(order)

    def test_cash_payment_lockdown(self):
        self._open()
        payload = {
            "payment_ids": [
                (0, 0, {"payment_method_id": self.cash_pm.id, "amount": 50.0})
            ]
        }
        with self.assertRaises(AccessError):
            self.order.with_context(
                current_cashier_id=self.other.id
            )._lr_check_cash_pay_capability(payload)
        self.order.with_context(
            current_cashier_id=self.cashier.id
        )._lr_check_cash_pay_capability(payload)

    def test_cash_clear_or_set_payment_requires_capability(self):
        # (5, 0, 0) y (6, 0, [ids]) sobre un pago en efectivo existente
        # tambien quedan bajo el guard de gaveta/capacidad.
        self._open()
        order = self.env["pos.order"].with_context(
            current_cashier_id=self.cashier.id
        ).create(
            {
                "session_id": self.session.id,
                "config_id": self.config.id,
                "amount_tax": 0,
                "amount_total": 50.0,
                "amount_paid": 50.0,
                "amount_return": 0,
                "state": "draft",
                "payment_ids": [
                    (0, 0, {"payment_method_id": self.cash_pm.id, "amount": 50.0})
                ],
            }
        )
        payment = order.payment_ids[0]
        for payload in ([(5, 0, 0)], [(6, 0, [payment.id])]):
            with self.assertRaises(AccessError, msg="Bypass con %r" % (payload,)):
                order.with_context(
                    current_cashier_id=self.other.id
                )._lr_check_cash_pay_capability({"payment_ids": payload})
            order.with_context(
                current_cashier_id=self.cashier.id
            )._lr_check_cash_pay_capability({"payment_ids": payload})

    def test_cash_payment_without_actor_is_denied(self):
        # Sin empleado actor, un pago en efectivo se deniega igual que en
        # employees; el centinela interno sigue pasando.
        self._open()
        payload = {
            "payment_ids": [
                (0, 0, {"payment_method_id": self.cash_pm.id, "amount": 50.0})
            ]
        }
        with self.assertRaises(AccessError):
            self.order.with_context(
                current_cashier_id=False
            )._lr_check_cash_pay_capability(payload)
        self.order.with_context(
            **lr_skip_capacity_context()
        )._lr_check_cash_pay_capability(payload)

    def test_write_payment_blocked_does_not_persist(self):
        # El guard de write corre antes de super(): sin capability, el pago
        # nunca llega a la orden ni queda en la transaccion.
        self._open()
        with self.assertRaises(AccessError):
            self.order.with_context(
                current_cashier_id=self.other.id
            ).write(
                {
                    "payment_ids": [
                        (0, 0, {"payment_method_id": self.cash_pm.id, "amount": 50.0})
                    ]
                }
            )
        self.assertFalse(self.order.payment_ids)
        self.assertEqual(
            self.env["pos.payment"].search_count(
                [("pos_order_id", "=", self.order.id)]
            ),
            0,
        )
