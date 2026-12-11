import logging

_logger = logging.getLogger(__name__)


def post_init_hook(env):
    """Asigna el estándar por defecto a los POS que aun no tienen uno.

    Reinstalar no duplica nada: solo actua sobre configuraciones con
    lr_standard_id vacio. El estandar es autoritativo sobre los campos que
    mapea (tema, split, 86, propina), asi que revisar los toggles antes de
    instalar en produccion.
    """
    standard = env.ref(
        "la_recaida_pos_standard.lr_pos_standard_default", raise_if_not_found=False
    )
    if not standard:
        _logger.warning(
            "la_recaida_pos_standard: no existe el estandar por defecto; "
            "crear uno en Configuracion La Recaida."
        )
        return
    configs = env["pos.config"].search([("lr_standard_id", "=", False)])
    if not configs:
        return
    configs.write({"lr_standard_id": standard.id})
    _logger.info(
        "la_recaida_pos_standard: estandar '%s' asignado a %s POS",
        standard.name,
        len(configs),
    )
