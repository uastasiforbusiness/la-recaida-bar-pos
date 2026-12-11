import logging

_logger = logging.getLogger(__name__)


def post_init_hook(env):
    """Aplica presets de capacidades a empleados ya asignados a un rol POS.

    Odoo 20 solo llama este hook al INSTALAR el modulo: un `-u` es un upgrade
    y no lo ejecuta (odoo/modules/loading.py, `update_operation == 'install'`).
    Tras un `-u` hay que correr scripts/backfill_employee_caps.py, o los
    empleados con rol se quedan con los flags en su default. Es idempotente:
    si el preset ya coincide, no escribe. Nunca bloquea la instalacion si
    falla en un config concreto (se registra y se continua).
    """
    Employee = env["hr.employee"]
    try:
        detail = Employee._lr_backfill_role_presets(dry_run=False)
    except Exception:  # noqa: BLE001 - no romper el -u por un preset
        _logger.exception(
            "la_recaida_employees: backfill de presets fallo; "
            "ejecutar scripts/backfill_employee_caps.py en su lugar."
        )
        return
    changed = [d for d in detail if d["changed"]]
    _logger.info(
        "la_recaida_employees: backfill presets OK (%d empleados, %d ajustados)",
        len(detail),
        len(changed),
    )
