{
    "name": "La Recaída Branding",
    "version": "20.0.1.9.0",
    "category": "Point of Sale",
    "author": "La Recaída Bar",
    "summary": "Marca de agua de La Recaída Bar en el POS",
    "depends": ["point_of_sale", "pos_hr", "l10n_mx"],
    "assets": {
        "web.assets_backend": [
            "la_recaida_branding/static/src/css/backend.css",
        ],
        "web.assets_frontend": [
            "la_recaida_branding/static/src/css/login.css",
        ],
        "point_of_sale._assets_pos": [
            "la_recaida_branding/static/src/js/login_pin.js",
            "la_recaida_branding/static/src/css/fonts.css",
            "la_recaida_branding/static/src/css/branding.css",
        ],
        "point_of_sale.customer_display_assets": [
            "la_recaida_branding/static/src/css/branding.css",
        ],
    },
    "installable": True,
    "license": "LGPL-3",
}
