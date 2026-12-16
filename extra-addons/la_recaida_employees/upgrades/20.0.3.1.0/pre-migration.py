import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, _version):
    """Limpia PIN duplicados antes de crear la restricción UNIQUE (pin)."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    Employee = env["hr.employee"].sudo().with_context(active_test=False)
    by_pin = {}
    for employee in Employee.search([("pin", "!=", False)]):
        pin = str(employee.pin or "").strip()
        if pin:
            by_pin[pin] = by_pin.get(pin, Employee.browse()) | employee
    for pin, employees in by_pin.items():
        if len(employees) < 2:
            continue
        keep = max(
            employees,
            key=lambda e: (bool(e.active), bool(e.user_id), -e.id),
        )
        for employee in employees - keep:
            _logger.warning(
                "la_recaida_employees: PIN duplicado %s en empleado %s; "
                "se conserva en el empleado %s y se limpia el otro.",
                pin,
                employee.id,
                keep.id,
            )
            employee.write({"pin": False})
