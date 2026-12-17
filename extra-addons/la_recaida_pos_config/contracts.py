CHECK_PARAMS = {
    "lr_check_printers": "la_recaida.pos_config.check.printers",
    "lr_check_test_sale": "la_recaida.pos_config.check.test_sale",
    "lr_check_pins": "la_recaida.pos_config.check.pins",
    "lr_check_reports": "la_recaida.pos_config.check.reports",
}


def lr_check_params_by_key():
    """Mapa público lr_check_<key> -> parámetro del checklist."""
    return {
        field.removeprefix("lr_check_"): param
        for field, param in CHECK_PARAMS.items()
    }
