import logging

_logger = logging.getLogger(__name__)


def post_init_hook(env):
    """Enlaza reglas de auditoria al instalar; en updates corre el <function> del XML."""
    try:
        env["auditlog.rule"].lr_ensure_pos_audit_rules()
    except Exception:  # noqa: BLE001 - nunca bloquear una actualizacion
        _logger.exception(
            "la_recaida_pos_admin: enlace de reglas auditlog fallo; "
            "correr scripts/fix_auditlog_rules.py"
        )
