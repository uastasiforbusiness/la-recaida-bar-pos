{
    "name": "La Recaída KDS",
    "version": "20.0.1.7.0",
    "category": "Point of Sale",
    "author": "La Recaída Bar",
    "summary": "Pantalla de comandas para Barra y Cocina (KDS) sin costo",
    "depends": ["point_of_sale", "pos_restaurant", "la_recaida_branding"],
    "data": [
        "security/la_recaida_kds_security.xml",
        "security/ir.access.csv",
        "views/pos_category_views.xml",
        "views/kds_views.xml",
        "views/kds_printer_views.xml",
        "views/kds_print_job_views.xml",
        "data/ir_cron_data.xml",
    ],
    "installable": True,
    "license": "LGPL-3",
}
