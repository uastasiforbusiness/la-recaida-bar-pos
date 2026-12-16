from odoo import fields, models


class HrEmployeePublic(models.Model):
    _inherit = "hr.employee.public"

    # Odoo 20 lee hr.employee a través de hr.employee.public cuando el usuario
    # no tiene acceso a RRHH. Sin estos espejos, la carga del POS omite todo el
    # modelo por AccessError y el POS no abre.
    #
    # L1: compute_sudo=True es necesario porque pos_user no tiene acceso a
    # hr.employee. Los campos expuestos son booleans de capacidad (no PII
    # financiera ni secretos), por lo que la elevación no expone datos
    # sensibles. Cada campo ya tiene groups="hr.group_hr_user,
    # point_of_sale.group_pos_user" en el modelo origen, lo que restringe la
    # escritura; el related espeja el valor de lectura para el POS.
    lr_can_pay = fields.Boolean(related="employee_id.lr_can_pay", compute_sudo=True)
    lr_can_discount = fields.Boolean(
        related="employee_id.lr_can_discount", compute_sudo=True
    )
    lr_discount_limit_pct = fields.Float(
        related="employee_id.lr_discount_limit_pct", compute_sudo=True
    )
    lr_can_change_price = fields.Boolean(
        related="employee_id.lr_can_change_price", compute_sudo=True
    )
    lr_can_refund = fields.Boolean(
        related="employee_id.lr_can_refund", compute_sudo=True
    )
    lr_can_cash_in_out = fields.Boolean(
        related="employee_id.lr_can_cash_in_out", compute_sudo=True
    )
    lr_can_delete_line = fields.Boolean(
        related="employee_id.lr_can_delete_line", compute_sudo=True
    )
    lr_can_delete_unsent_line = fields.Boolean(
        related="employee_id.lr_can_delete_unsent_line", compute_sudo=True
    )
    lr_can_delete_sent_line = fields.Boolean(
        related="employee_id.lr_can_delete_sent_line", compute_sudo=True
    )
    lr_can_delete_order = fields.Boolean(
        related="employee_id.lr_can_delete_order", compute_sudo=True
    )
    lr_blind_cash_close = fields.Boolean(
        related="employee_id.lr_blind_cash_close", compute_sudo=True
    )
    lr_can_close_session = fields.Boolean(
        related="employee_id.lr_can_close_session", compute_sudo=True
    )
    lr_can_take_orders = fields.Boolean(
        related="employee_id.lr_can_take_orders", compute_sudo=True
    )
    lr_has_open_attendance = fields.Boolean(
        related="employee_id.lr_has_open_attendance", compute_sudo=True
    )
