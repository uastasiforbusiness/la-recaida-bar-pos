from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.la_recaida_employees.models._security import (
    lr_skip_capacity_context,
)


@tagged("post_install", "-at_install")
class TestPosAuthorization(TransactionCase):
    """Asistencia abierta obligatoria para operar en el POS."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        journal = cls.env["account.journal"].search(
            [("company_id", "=", cls.company.id), ("type", "=", "sale")], limit=1
        )
        if not journal:
            journal = cls.env["account.journal"].create(
                {
                    "name": "Auth POS Ventas",
                    "code": "AUTHPOS",
                    "type": "sale",
                    "company_id": cls.company.id,
                }
            )
        cls.config = cls.env["pos.config"].create(
            {
                "name": "Auth POS",
                "closing_journal_id": journal.id,
                "module_pos_hr": True,
            }
        )
        cls.employee = cls.env["hr.employee"].create({"name": "Auth Cajero"})
        cls.other = cls.env["hr.employee"].create({"name": "Auth Mesero"})
        cls.manager = cls.env["hr.employee"].create(
            {"name": "Auth Encargado", "pin": "4826"}
        )
        for employee, role in (
            (cls.employee, "cashier"),
            (cls.other, "supervised"),
            (cls.manager, "manager"),
        ):
            cls.env["hr.employee"].lr_pos_employee_save(
                cls.config.id,
                employee.id,
                {"name": employee.name, "role": role},
            )
        cls.session = cls.env["pos.session"].create({"config_id": cls.config.id})
        cls.session.write(
            {
                "state": "opened",
                "employee_id": cls.employee.id,
                "logged_employee_ids": [
                    (6, 0, [cls.employee.id, cls.other.id, cls.manager.id])
                ],
            }
        )
        cls.attendances = {}
        for employee in (cls.employee, cls.other, cls.manager):
            cls.attendances[employee.id] = cls.env["hr.attendance"].create(
                {"employee_id": employee.id}
            )
        cls.product = cls.env["product.product"].create(
            {
                "name": "Auth Cerveza",
                "list_price": 50.0,
                "available_in_pos": True,
                "taxes_id": [(6, 0, [])],
            }
        )

    def _close_attendance(self, employee):
        attendance = self.attendances.get(employee.id)
        if attendance and not attendance.check_out:
            attendance.write({"check_out": fields.Datetime.now()})
        else:
            open_att = self.env["hr.attendance"].search(
                [("employee_id", "=", employee.id), ("check_out", "=", False)]
            )
            open_att.write({"check_out": fields.Datetime.now()})

    def _order_vals(self, employee=None, with_line=True):
        vals = {
            "session_id": self.session.id,
            "config_id": self.config.id,
            "amount_tax": 0,
            "amount_total": 0,
            "amount_paid": 0,
            "amount_return": 0,
            "state": "draft",
        }
        if employee:
            vals["employee_id"] = employee.id
        if with_line:
            vals["lines"] = [
                (
                    0,
                    0,
                    {
                        "product_id": self.product.id,
                        "name": "Auth Cerveza",
                        "qty": 1.0,
                        "price_unit": 50.0,
                        "price_subtotal": 50.0,
                        "price_subtotal_incl": 50.0,
                        "tax_ids": [(6, 0, [])],
                    },
                )
            ]
        return vals

    def _new_employee(self, name, role="supervised"):
        employee = self.env["hr.employee"].create({"name": name})
        self.env["hr.employee"].lr_pos_employee_save(
            self.config.id, employee.id, {"name": employee.name, "role": role}
        )
        self.session.write({"logged_employee_ids": [(4, employee.id)]})
        return employee

    def test_no_attendance_blocks_order_with_lines(self):
        self._close_attendance(self.employee)
        with self.assertRaises(AccessError):
            self.env["pos.order"].with_context(
                current_cashier_id=self.employee.id
            ).create(self._order_vals(self.employee))

    def test_no_attendance_blocks_line_create_and_write(self):
        self._close_attendance(self.employee)
        created = (
            self.env["pos.order"]
            .with_context(**lr_skip_capacity_context())
            .create(self._order_vals(self.employee, with_line=True))
        )
        order = self.env["pos.order"].browse(created.id)
        with self.assertRaises(AccessError):
            self.env["pos.order.line"].with_context(
                current_cashier_id=self.employee.id
            ).create(
                {
                    "order_id": order.id,
                    "product_id": self.product.id,
                    "name": "Auth Cerveza",
                    "qty": 1.0,
                    "price_unit": 50.0,
                    "price_subtotal": 50.0,
                    "price_subtotal_incl": 50.0,
                    "tax_ids": [(6, 0, [])],
                }
            )
        line = order.lines[:1]
        with self.assertRaises(AccessError):
            order.with_context(
                current_cashier_id=self.employee.id
            ).write({"lines": [(4, line.id)]})

    def test_no_attendance_blocks_payment(self):
        self._close_attendance(self.employee)
        created = (
            self.env["pos.order"]
            .with_context(**lr_skip_capacity_context())
            .create(self._order_vals(self.employee, with_line=False))
        )
        order = self.env["pos.order"].browse(created.id)
        with self.assertRaises(AccessError):
            order.with_context(
                current_cashier_id=self.employee.id
            ).write({"payment_ids": [(4, 1)]})

    def test_open_attendance_allows_order_with_lines(self):
        order = self.env["pos.order"].with_context(
            current_cashier_id=self.employee.id
        ).create(self._order_vals(self.employee))
        self.assertTrue(order)
        self.assertEqual(len(order.lines), 1)

    def test_checkout_revokes_authorization(self):
        self.env["hr.employee"].lr_pos_employee_attendance(
            self.config.id, self.employee.id, "check_out"
        )
        self.assertFalse(
            self.env["hr.attendance"].search_count(
                [("employee_id", "=", self.employee.id), ("check_out", "=", False)]
            )
        )
        with self.assertRaises(AccessError):
            self.env["pos.order"].with_context(
                current_cashier_id=self.employee.id
            ).create(self._order_vals(self.employee))

    def test_checkin_without_confirmed_shift_needs_override_and_audits(self):
        employee = self._new_employee("Auth Sin Turno")
        context = {"current_cashier_id": employee.id}
        with self.assertRaises(AccessError):
            self.env["hr.employee"].with_context(**context).lr_pos_employee_attendance(
                self.config.id, employee.id, "check_in"
            )
        self.env["hr.employee"].with_context(
            current_cashier_id=employee.id,
            lr_approver_pin="4826",
            lr_approval_reason="Reemplazo urgente",
        ).lr_pos_employee_attendance(self.config.id, employee.id, "check_in")
        self.assertTrue(
            self.env["hr.attendance"].search_count(
                [("employee_id", "=", employee.id), ("check_out", "=", False)]
            )
        )
        operation = self.env["lr.pos.operation"].search(
            [
                ("operation_type", "=", "shift_override"),
                ("config_id", "=", self.config.id),
            ]
        )
        self.assertEqual(len(operation), 1)
        self.assertEqual(operation.reason, "Reemplazo urgente")
        self.assertEqual(operation.requester_id, employee)
        self.assertEqual(operation.approver_id, self.manager)
        self.assertTrue(operation.is_approval)
        self.assertIn(f"solicitante={employee.id}", operation.payload)
        self.assertIn(f"aprobador={self.manager.id}", operation.payload)
        self.assertEqual(operation.session_id, self.session)
        self.assertEqual(operation.config_id, self.config)
        event = self.env["lr.audit.event"].search(
            [
                ("kind_id.code", "=", "shift_override"),
                ("config_id", "=", self.config.id),
            ]
        )
        self.assertEqual(len(event), 1)
        self.assertEqual(event.employee_id, employee)
        self.assertEqual(event.approver_id, self.manager)
        self.assertEqual(event.reason_note, "Reemplazo urgente")
        self.assertIn(f"solicitante={employee.id}", event.new_value)
        self.assertIn(f"aprobador={self.manager.id}", event.new_value)
        self.assertEqual(event.session_id, self.session)
        self.assertEqual(event.config_id, self.config)
        self.assertTrue(event.is_compliant)

    def test_checkin_with_confirmed_shift_needs_no_override(self):
        employee = self._new_employee("Auth Con Turno")
        now = fields.Datetime.now()
        turno = self.env["lr.turno.asignado"].create(
            {
                "employee_id": employee.id,
                "config_id": self.config.id,
                "check_in_planned": now,
                "check_out_planned": now.replace(hour=23, minute=59),
                "state": "published",
                "employee_confirmed": True,
            }
        )
        self.assertTrue(turno)
        self.env["hr.employee"].with_context(
            current_cashier_id=employee.id
        ).lr_pos_employee_attendance(self.config.id, employee.id, "check_in")
        self.assertFalse(
            self.env["lr.pos.operation"].search(
                [
                    ("operation_type", "=", "shift_override"),
                    ("config_id", "=", self.config.id),
                ]
            )
        )

    def test_duplicate_checkin_is_rejected(self):
        with self.assertRaises(UserError):
            self.env["hr.employee"].lr_pos_employee_attendance(
                self.config.id, self.employee.id, "check_in"
            )

    def test_checkout_blocks_open_order_and_allows_override(self):
        order = self.env["pos.order"].with_context(
            current_cashier_id=self.employee.id
        ).create(self._order_vals(self.employee))
        self.assertTrue(order.employee_id)
        with self.assertRaises(UserError):
            self.env["hr.employee"].with_context(
                current_cashier_id=self.employee.id
            ).lr_pos_employee_attendance(
                self.config.id, self.employee.id, "check_out"
            )
        self.env["hr.employee"].with_context(
            current_cashier_id=self.employee.id,
            lr_approver_pin="4826",
            lr_approval_reason="Cierre de emergencia",
        ).lr_pos_employee_attendance(self.config.id, self.employee.id, "check_out")
        self.assertFalse(
            self.env["hr.attendance"].search_count(
                [("employee_id", "=", self.employee.id), ("check_out", "=", False)]
            )
        )
        operation = self.env["lr.pos.operation"].search(
            [
                ("operation_type", "=", "shift_override"),
                ("config_id", "=", self.config.id),
            ]
        )
        self.assertEqual(len(operation), 1)
        self.assertEqual(operation.requester_id, self.employee)
        self.assertEqual(operation.approver_id, self.manager)
        self.assertEqual(operation.reason, "Cierre de emergencia")
        self.assertIn("pendientes=", operation.payload)
        self.assertEqual(operation.session_id, self.session)
        self.assertEqual(operation.config_id, self.config)
        event = self.env["lr.audit.event"].search(
            [
                ("kind_id.code", "=", "shift_override"),
                ("config_id", "=", self.config.id),
            ]
        )
        self.assertEqual(len(event), 1)
        self.assertEqual(event.employee_id, self.employee)
        self.assertEqual(event.approver_id, self.manager)
        self.assertEqual(event.reason_note, "Cierre de emergencia")
        self.assertIn("pendientes=", event.new_value)
        self.assertEqual(event.session_id, self.session)
        self.assertEqual(event.config_id, self.config)
        self.assertTrue(event.is_compliant)

    def test_checkout_without_open_attendance_raises(self):
        self._close_attendance(self.employee)
        with self.assertRaises(UserError):
            self.env["hr.employee"].lr_pos_employee_attendance(
                self.config.id, self.employee.id, "check_out"
            )

    def test_logged_in_other_pos_is_rejected(self):
        journal = self.config.closing_journal_id
        other_config = self.env["pos.config"].create(
            {
                "name": "Auth Otro POS",
                "closing_journal_id": journal.id,
                "module_pos_hr": True,
            }
        )
        self.assertRaises(
            AccessError,
            self.employee._lr_check_pos_authorization,
            other_config,
            "lr_can_take_orders",
        )

    def test_archived_employee_is_rejected(self):
        with self.assertRaises(AccessError):
            self.employee.sudo().write({"active": False})
            self.employee._lr_check_pos_authorization(
                self.config, "lr_can_take_orders"
            )

    def test_manager_cannot_attribute_to_employee_without_attendance(self):
        self._close_attendance(self.employee)
        actor = self.env["hr.employee"].with_context(
            current_cashier_id=self.employee.id
        )._lr_actor_employee(self.config)
        self.assertNotEqual(actor, self.employee)

    def test_offline_author_without_attendance_is_blocked(self):
        author = self._new_employee("Auth Offline")
        self.attendances[author.id] = self.env["hr.attendance"].create(
            {"employee_id": author.id}
        )
        self._close_attendance(author)
        with self.assertRaises(AccessError):
            self.env["pos.order"].with_context(
                current_cashier_id=self.employee.id
            ).create(self._order_vals(author))
        self.attendances[author.id] = self.env["hr.attendance"].create(
            {"employee_id": author.id}
        )
        order = self.env["pos.order"].with_context(
            current_cashier_id=self.employee.id
        ).create(self._order_vals(author))
        self.assertEqual(order.employee_id, author)

    def test_pos_terminal_without_actor_fails_closed(self):
        pos_user = new_test_user(
            self.env,
            login="qa_auth_pos_terminal",
            groups="base.group_user,point_of_sale.group_pos_user",
            company_id=self.company.id,
            company_ids=[(6, 0, [self.company.id])],
        )
        with self.assertRaises(AccessError):
            self.env["pos.order"].with_user(pos_user).create(
                self._order_vals(with_line=True)
            )

    def test_internal_skip_sentinel_still_works(self):
        self._close_attendance(self.employee)
        order = (
            self.env["pos.order"]
            .with_context(**lr_skip_capacity_context())
            .create(self._order_vals(self.employee))
        )
        self.assertEqual(len(order.lines), 1)

    def test_pos_status_reports_attendance_and_pending_shift(self):
        self._close_attendance(self.employee)
        status = self.env["hr.employee"].with_context(
            current_cashier_id=self.employee.id
        )._lr_pos_status(self.config.id)
        self.assertFalse(status["has_open_attendance"])
        self.assertFalse(status["can_operate"])
        self.assertEqual(status["employee_id"], self.employee.id)

    def test_pos_status_contract_matches_loaded_attendance_field(self):
        fields_list = self.env["hr.employee"]._load_pos_data_fields(self.config)
        self.assertIn("lr_has_open_attendance", fields_list)
        self.assertTrue(self.employee.lr_has_open_attendance)
        Employee = self.env["hr.employee"].with_context(
            current_cashier_id=self.employee.id
        )
        status = Employee._lr_pos_status(self.config.id)
        self.assertEqual(
            set(status),
            {
                "employee_id",
                "attendance_state",
                "check_in",
                "turno_pending",
                "has_open_attendance",
                "can_operate",
            },
        )
        self.assertEqual(status["attendance_state"], "checked_in")
        self.assertTrue(status["has_open_attendance"])
        self.assertTrue(status["can_operate"])
        self.assertEqual(
            status["has_open_attendance"], self.employee.lr_has_open_attendance
        )
        self._close_attendance(self.employee)
        self.employee.invalidate_recordset(["lr_has_open_attendance"])
        self.assertFalse(self.employee.lr_has_open_attendance)
        closed = Employee._lr_pos_status(self.config.id)
        self.assertEqual(closed["attendance_state"], "checked_out")
        self.assertFalse(closed["has_open_attendance"])
        self.assertFalse(closed["can_operate"])
        self.assertEqual(
            closed["has_open_attendance"], self.employee.lr_has_open_attendance
        )

    def test_pos_status_manager_entering_other_employee(self):
        manager_user = new_test_user(
            self.env,
            login="qa_auth_manager_other",
            groups="base.group_user,point_of_sale.group_pos_manager",
            company_id=self.company.id,
            company_ids=[(6, 0, [self.company.id])],
        )
        self.manager.write({"user_id": manager_user.id})
        Employee = self.env["hr.employee"].with_user(manager_user)
        # El otro empleado esta logueado y con asistencia abierta.
        actor = Employee.with_context(
            current_cashier_id=self.other.id
        )._lr_actor_employee(self.config)
        self.assertEqual(actor, self.other)
        status = Employee.with_context(
            current_cashier_id=self.other.id
        )._lr_pos_status(self.config.id)
        self.assertEqual(status["employee_id"], self.other.id)
        self.assertTrue(status["has_open_attendance"])
        self.assertTrue(status["can_operate"])
        # Sin asistencia del otro empleado, el backend no le atribuye la
        # operacion: el actor vuelve al encargado. La pantalla de turno sigue
        # mostrando al empleado seleccionado para que pueda fichar.
        self._close_attendance(self.other)
        self.assertNotEqual(
            Employee.with_context(
                current_cashier_id=self.other.id
            )._lr_actor_employee(self.config),
            self.other,
        )
        self.assertEqual(
            Employee.with_context(
                current_cashier_id=self.other.id
            )._lr_actor_employee(self.config),
            self.manager,
        )
        status_closed = Employee.with_context(
            current_cashier_id=self.other.id
        )._lr_pos_status(self.config.id)
        self.assertEqual(status_closed["employee_id"], self.other.id)
        self.assertFalse(status_closed["has_open_attendance"])
        self.assertFalse(status_closed["can_operate"])
        own_status = Employee._lr_pos_status(self.config.id)
        self.assertEqual(own_status["employee_id"], self.manager.id)
        self.assertTrue(own_status["has_open_attendance"])

    def test_pos_status_non_manager_cannot_query_other_employee(self):
        user = new_test_user(
            self.env,
            login="qa_auth_cashier_status",
            groups="base.group_user,point_of_sale.group_pos_user",
            company_id=self.company.id,
            company_ids=[(6, 0, [self.company.id])],
        )
        self.employee.write({"user_id": user.id})
        Employee = self.env["hr.employee"].with_user(user)
        status = Employee.with_context(
            current_cashier_id=self.other.id
        )._lr_pos_status(self.config.id)
        self.assertEqual(status["employee_id"], self.employee.id)
        self.assertNotEqual(status["employee_id"], self.other.id)

    def test_pos_status_terminal_without_employee(self):
        journal = self.config.closing_journal_id
        config = self.env["pos.config"].create(
            {
                "name": "Auth Terminal POS",
                "closing_journal_id": journal.id,
                "module_pos_hr": True,
            }
        )
        employee = self.env["hr.employee"].create(
            {"name": "Auth Terminal Cajero"}
        )
        self.env["hr.employee"].lr_pos_employee_save(
            config.id,
            employee.id,
            {"name": employee.name, "role": "cashier"},
        )
        session = self.env["pos.session"].create({"config_id": config.id})
        session.write(
            {
                "state": "opened",
                "employee_id": employee.id,
                "logged_employee_ids": [(6, 0, [employee.id])],
            }
        )
        self.attendances[employee.id] = self.env["hr.attendance"].create(
            {"employee_id": employee.id}
        )
        terminal_user = new_test_user(
            self.env,
            login="qa_auth_pos_terminal_status",
            groups="base.group_user,point_of_sale.group_pos_user",
            company_id=self.company.id,
            company_ids=[(6, 0, [self.company.id])],
        )
        self.assertFalse(terminal_user.employee_id)
        Employee = self.env["hr.employee"].with_user(terminal_user)
        # Unico empleado logueado en la sesion abierta del POS.
        status = Employee._lr_pos_status(config.id)
        self.assertEqual(status["employee_id"], employee.id)
        self.assertTrue(status["has_open_attendance"])
        self.assertTrue(status["can_operate"])
        # Con contexto del cajero seleccionado por PIN.
        status_ctx = Employee.with_context(
            current_cashier_id=employee.id
        )._lr_pos_status(config.id)
        self.assertEqual(status_ctx["employee_id"], employee.id)
        self.assertTrue(status_ctx["has_open_attendance"])
        # Sin asistencia abierta la pantalla debe bloquear.
        self._close_attendance(employee)
        status_closed = Employee.with_context(
            current_cashier_id=employee.id
        )._lr_pos_status(config.id)
        self.assertEqual(status_closed["employee_id"], employee.id)
        self.assertFalse(status_closed["has_open_attendance"])
        self.assertFalse(status_closed["can_operate"])
        # Empleado fuera de la sesion abierta: fail-closed.
        session.write({"logged_employee_ids": [(6, 0, [])]})
        empty = Employee.with_context(
            current_cashier_id=employee.id
        )._lr_pos_status(config.id)
        self.assertFalse(empty["employee_id"])
        self.assertFalse(empty["has_open_attendance"])
        self.assertFalse(empty["can_operate"])
        # Varios logueados sin contexto: el terminal no adivina.
        other = self.env["hr.employee"].create(
            {"name": "Auth Terminal Otro"}
        )
        self.env["hr.employee"].lr_pos_employee_save(
            config.id, other.id, {"name": other.name, "role": "supervised"}
        )
        session.write(
            {"logged_employee_ids": [(6, 0, [employee.id, other.id])]}
        )
        multi = Employee._lr_pos_status(config.id)
        self.assertFalse(multi["employee_id"])
        self.assertFalse(multi["has_open_attendance"])
        # El contexto del cajero seleccionado si resuelve su estado.
        ctx_multi = Employee.with_context(
            current_cashier_id=employee.id
        )._lr_pos_status(config.id)
        self.assertEqual(ctx_multi["employee_id"], employee.id)

    def test_open_attendance_helper_rejects_archived_and_other_company(self):
        archived = self._new_employee("Auth Archivado")
        self.env["hr.attendance"].create({"employee_id": archived.id})
        archived.sudo().write({"active": False})
        with self.assertRaises(AccessError):
            archived._lr_has_open_attendance()
        other_company = self.env["res.company"].create(
            {"name": "Auth Otra Compania"}
        )
        foreign = self.env["hr.employee"].sudo().create(
            {
                "name": "Auth Empleado Otra Compania",
                "company_id": other_company.id,
            }
        )
        limited_user = new_test_user(
            self.env,
            login="qa_auth_limited_company",
            groups="base.group_user,point_of_sale.group_pos_user",
            company_id=self.company.id,
            company_ids=[(6, 0, [self.company.id])],
        )
        with self.assertRaises(AccessError):
            foreign.with_user(limited_user)._lr_has_open_attendance()

    def test_manager_checkin_other_employee_without_shift_audits_override(self):
        manager_user = new_test_user(
            self.env,
            login="qa_auth_manager_checkin",
            groups="base.group_user,point_of_sale.group_pos_manager",
            company_id=self.company.id,
            company_ids=[(6, 0, [self.company.id])],
        )
        self.manager.write({"user_id": manager_user.id})
        employee = self._new_employee("Auth Encargado Ficha")
        self.env["hr.employee"].with_user(manager_user).with_context(
            current_cashier_id=employee.id,
            lr_approval_reason="Cubre descanso",
        ).lr_pos_employee_attendance(self.config.id, employee.id, "check_in")
        self.assertTrue(
            self.env["hr.attendance"].search_count(
                [("employee_id", "=", employee.id), ("check_out", "=", False)]
            )
        )
        operation = self.env["lr.pos.operation"].search(
            [
                ("operation_type", "=", "shift_override"),
                ("config_id", "=", self.config.id),
            ]
        )
        self.assertEqual(len(operation), 1)
        self.assertEqual(operation.requester_id, employee)
        self.assertEqual(operation.approver_id, self.manager)
        self.assertEqual(operation.reason, "Cubre descanso")
        event = self.env["lr.audit.event"].search(
            [
                ("kind_id.code", "=", "shift_override"),
                ("config_id", "=", self.config.id),
            ]
        )
        self.assertEqual(len(event), 1)
        self.assertEqual(event.employee_id, employee)
        self.assertEqual(event.approver_id, self.manager)
        self.assertEqual(event.reason_note, "Cubre descanso")
        self.assertEqual(event.config_id, self.config)
        self.assertTrue(event.is_compliant)

    def test_pos_status_public_rpc_delegates_to_internal(self):
        status = self.employee.with_context(
            current_cashier_id=self.employee.id
        ).lr_pos_status(self.config.id)
        self.assertEqual(status["employee_id"], self.employee.id)
        self.assertTrue(status["has_open_attendance"])

    def test_pos_load_data_reads_open_attendance_for_pos_user(self):
        pos_user = new_test_user(
            self.env,
            login="qa_auth_pos_load",
            groups="base.group_user,point_of_sale.group_pos_user",
            company_id=self.company.id,
            company_ids=[(6, 0, [self.company.id])],
        )
        Employee = self.env["hr.employee"].with_user(pos_user)
        records = Employee.search([("id", "=", self.employee.id)])
        self.assertTrue(records)
        loaded = Employee._load_pos_data_read(records, self.config)
        row = next(row for row in loaded if row["id"] == self.employee.id)
        self.assertTrue(row["lr_has_open_attendance"])
