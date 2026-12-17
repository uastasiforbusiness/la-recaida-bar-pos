import logging

_logger = logging.getLogger(__name__)


def post_init_hook(env):
    """Asigna el estándar por defecto a los POS que aun no tienen uno.

    Cada compañía recibe su propio estándar: si no existe uno para la
    compañía del POS, se crea una copia del estándar por defecto. Reinstalar
    no duplica nada: solo actua sobre configuraciones con lr_standard_id vacio.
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
    configs = env["pos.config"].sudo().search([("lr_standard_id", "=", False)])
    if not configs:
        return
    Standard = env["lr.pos.standard"].sudo()
    assigned = 0
    for company in configs.mapped("company_id"):
        company_configs = configs.filtered(
            lambda cfg, company=company: cfg.company_id == company
        )
        company_standard = Standard.search(
            [("company_id", "=", company.id)], order="sequence, id", limit=1
        )
        if not company_standard:
            company_standard = standard.sudo().copy(
                {
                    "company_id": company.id,
                    "name": standard.name,
                    "sequence": standard.sequence,
                }
            )
        company_configs.write({"lr_standard_id": company_standard.id})
        assigned += len(company_configs)
    _logger.info(
        "la_recaida_pos_standard: estandar '%s' asignado a %s POS",
        standard.name,
        assigned,
    )
