{
    "name": "La Recaída Catálogo",
    "version": "20.0.1.1.0",
    "website": "https://github.com/uastasiforbusiness/la-recaida-bar-pos",
    "category": "Point of Sale",
    "author": "La Recaída Bar",
    "summary": "Carta POS, precios y disponibilidad de productos",
    "depends": [
        "point_of_sale",
        "product",
        "account",
        "la_recaida_base",
        "la_recaida_branding",
    ],
    "assets": {
        "point_of_sale._assets_pos": [
            "la_recaida_catalog/static/src/css/catalog_screen.css",
            "la_recaida_catalog/static/src/xml/catalog_screen.xml",
            "la_recaida_catalog/static/src/js/catalog_screen.js",
        ],
    },
    "installable": True,
    "application": False,
    "license": "LGPL-3",
}
