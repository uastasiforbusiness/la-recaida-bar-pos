{
    "name": "La Recaída POS Admin",
    "version": "20.0.1.6.0",
    "category": "Point of Sale",
    "author": "La Recaída Bar",
    "summary": "Consola de encargado dentro del POS",
    "depends": [
        "point_of_sale",
        "stock",
        "pos_hr",
        "la_recaida_branding",
        "la_recaida_kds",
        "la_recaida_pos_config",
        "la_recaida_employees",
        "la_recaida_pos_ops",
        "auditlog",
    ],
    "data": [
        "data/ir_cron.xml",
        "data/auditlog_rules.xml",
    ],
    "assets": {
        "web.assets_tests": [
            "la_recaida_pos_admin/static/tests/tours/*",
        ],
        "point_of_sale._assets_pos": [
            "la_recaida_pos_admin/static/src/xml/admin_screen.xml",
            "la_recaida_pos_admin/static/src/xml/inventory_screen.xml",
            "la_recaida_pos_admin/static/src/js/admin_screen.js",
            "la_recaida_pos_admin/static/src/js/inventory_screen.js",
            "la_recaida_pos_admin/static/src/css/admin_screen.css",
            "la_recaida_pos_admin/static/src/css/inventory_screen.css",
        ],
    },
    "installable": True,
    "license": "LGPL-3",
    "post_init_hook": "post_init_hook",
}
