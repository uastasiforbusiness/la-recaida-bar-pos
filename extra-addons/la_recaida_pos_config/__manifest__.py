{
    "name": "La Recaida POS Config",
    "version": "20.0.3.0.0",
    "website": "https://github.com/uastasiforbusiness/la-recaida-bar-pos",
    "category": "Point of Sale",
    "author": "La Recaida Bar",
    "summary": "Centro de control de la configuracion del POS La Recaida",
    "depends": [
        "point_of_sale",
        "pos_restaurant",
        "pos_hr",
        "l10n_mx",
        "la_recaida_kds",
        "la_recaida_branding",
        "la_recaida_base",
        "la_recaida_cash",
    ],
    "data": [
        "security/la_recaida_pos_config_security.xml",
        "security/ir.access.csv",
        "views/lr_config_export_views.xml",
        "views/lr_config_import_views.xml",
        "views/product_attribute_line_views.xml",
        # La acción de menús debe existir antes de que los ajustes la usen.
        "views/lr_pos_menu_views.xml",
        "views/res_config_settings_views.xml",
        "views/menu.xml",
    ],
    "assets": {
        "point_of_sale._assets_pos": [
            "la_recaida_pos_config/static/src/js/menu_model.js",
            "la_recaida_pos_config/static/src/js/menu_filter.js",
            "la_recaida_pos_config/static/src/xml/menu_filter.xml",
        ],
    },
    "installable": True,
    "application": True,
    "license": "LGPL-3",
}
