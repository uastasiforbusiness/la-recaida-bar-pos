{
    "name": "La Recaída Base",
    "version": "20.0.3.0.0",
    "website": "https://github.com/uastasiforbusiness/la-recaida-bar-pos",
    "category": "Technical",
    "author": "La Recaída Bar",
    "summary": "Fechas, permisos POS y tokens CSS compartidos",
    "depends": ["point_of_sale"],
    "assets": {
        # tokens.css: el POS lo carga via point_of_sale._assets_pos; el backend
        # lo necesita para paginas standalones como el tablero KDS (.lr-app).
        "web.assets_backend": [
            "la_recaida_base/static/src/css/tokens.css",
        ],
        "point_of_sale._assets_pos": [
            "la_recaida_base/static/src/css/tokens.css",
            "la_recaida_base/static/src/js/utils.js",
        ],
    },
    "installable": True,
    "application": False,
    "license": "LGPL-3",
}
