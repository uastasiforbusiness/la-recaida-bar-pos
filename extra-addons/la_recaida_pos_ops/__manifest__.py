{
    "name": "La Recaída POS Ops",
    "version": "20.0.1.0.0",
    "category": "Point of Sale",
    "author": "La Recaída Bar",
    "summary": "Reservas simples, estado de mesa y operaciones de cuentas",
    "depends": [
        "point_of_sale",
        "pos_restaurant",
        "la_recaida_branding",
        "la_recaida_kds",
        "la_recaida_pos_config",
    ],
    "data": [
        "security/la_recaida_pos_ops_security.xml",
        "security/ir.access.csv",
    ],
    "assets": {
        "point_of_sale._assets_pos": [
            "la_recaida_pos_ops/static/src/js/floor_reservation.js",
            "la_recaida_pos_ops/static/src/js/guest_count.js",
            "la_recaida_pos_ops/static/src/js/auto_login.js",
                "la_recaida_pos_ops/static/src/xml/split_screen.xml",
                "la_recaida_pos_ops/static/src/js/split_screen.js",
                "la_recaida_pos_ops/static/src/css/split_screen.css",
                "la_recaida_pos_ops/static/src/js/split_lineage.js",
        ],
    },
    "installable": True,
    "license": "LGPL-3",
}
