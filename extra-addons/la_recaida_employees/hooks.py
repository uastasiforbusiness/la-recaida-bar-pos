import logging

_logger = logging.getLogger(__name__)


def post_init_hook(env):
    """Aplica presets de capacidades a empleados ya asignados a un rol POS.

    Solo se ejecuta al instalar/actualizar el modulo. Es idempotente: si el
    preset ya coincide, no escribe. Nunca bloquea la instalacion si falla en
    un config concreto (se registra y se continua).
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
