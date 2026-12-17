{
    "name": "La Recaida Caja",
    "version": "20.0.3.1.0",
    "website": "https://github.com/uastasiforbusiness/la-recaida-bar-pos",
    "category": "Point of Sale",
    "author": "La Recaida Bar",
    "summary": "Gavetas, arqueo ciego y depósitos de caja",
    "depends": [
        "point_of_sale",
        "pos_hr",
        "hr",
        "hr_attendance",
        "la_recaida_base",
        "la_recaida_employees",
    ],
    "data": [
        "security/ir.access.csv",
        "views/cash_drawer_views.xml",
        "views/pos_printer_views.xml",
        "views/pos_receipt_views.xml",
    ],
    "assets": {
        "point_of_sale._assets_pos": [
            "la_recaida_cash/static/src/xml/pos_blind_close.xml",
            "la_recaida_cash/static/src/js/pos_blind_close.js",
            "la_recaida_cash/static/src/js/lr_raster_escpos.js",
            "la_recaida_cash/static/src/js/pos_receipt_data.js",
            "la_recaida_cash/static/src/js/usb_printer.js",
        ],
    },
    "installable": True,
    "application": False,
    "license": "LGPL-3",
}
