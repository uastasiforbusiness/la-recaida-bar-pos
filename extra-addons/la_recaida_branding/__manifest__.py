{
    "name": "La Recaída Branding",
    "version": "20.0.2.14.0",
    "category": "Point of Sale",
    "author": "La Recaída Bar",
    "summary": "Identidad visual, shell de módulos y tema oscuro del POS",
    "depends": ["point_of_sale", "pos_restaurant", "pos_hr", "l10n_mx", "stock", "hr"],
    "data": [
        "views/lr_actions.xml",
        "views/pos_title_views.xml",
    ],
    "assets": {
        "web.assets_tests": [
            "la_recaida_branding/static/tests/tours/*",
        ],
        "web.assets_backend": [
            "la_recaida_branding/static/src/css/backend.css",
        ],
        "web.assets_frontend": [
            "la_recaida_branding/static/src/css/login.css",
        ],
        "point_of_sale._assets_pos": [
            "la_recaida_branding/static/src/css/tokens.css",
            "la_recaida_branding/static/src/css/notify.css",
            "la_recaida_branding/static/src/xml/notify.xml",
            "la_recaida_branding/static/src/xml/pos_shell.xml",
            "la_recaida_branding/static/src/xml/catalog_screen.xml",
            "la_recaida_branding/static/src/xml/tools_screen.xml",
            "la_recaida_branding/static/src/js/utils.js",
            "la_recaida_branding/static/src/js/notify.js",
            "la_recaida_branding/static/src/js/pos_sidebar.js",
            "la_recaida_branding/static/src/js/catalog_screen.js",
            "la_recaida_branding/static/src/js/tools_screen.js",
            "la_recaida_branding/static/src/js/pos_shell.js",
            "la_recaida_branding/static/src/js/login_pin.js",
            "la_recaida_branding/static/src/css/fonts.css",
            "la_recaida_branding/static/src/css/branding.css",
            "la_recaida_branding/static/src/css/pos_shell.css",
        ],
        "point_of_sale.customer_display_assets": [
            "la_recaida_branding/static/src/css/tokens.css",
            "la_recaida_branding/static/src/css/branding.css",
        ],
    },
    "installable": True,
    "license": "LGPL-3",
}
