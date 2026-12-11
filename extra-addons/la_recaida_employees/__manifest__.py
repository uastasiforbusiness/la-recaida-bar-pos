{
    "name": "La Recaida Empleados",
    "version": "20.0.3.1.0",
    "category": "Point of Sale",
    "author": "La Recaida Bar",
    "summary": "Alta, edicion y control de empleados desde el POS",
    "depends": [
        "hr",
        "hr_attendance",
        "pos_hr",
        "point_of_sale",
        "la_recaida_branding",
    ],
    "data": [
        "security/la_recaida_employees_security.xml",
        "views/hr_employee_views.xml",
        "views/lr_employee_menus.xml",
    ],
    "assets": {
        "point_of_sale._assets_pos": [
            "la_recaida_employees/static/src/css/employee_screen.css",
            "la_recaida_employees/static/src/xml/employee_screen.xml",
            "la_recaida_employees/static/src/js/employee_screen.js",
            "la_recaida_employees/static/src/xml/login_screen.xml",
            "la_recaida_employees/static/src/js/login_screen.js",
            "la_recaida_employees/static/src/js/pos_actor_patches.js",
        ],
    },
    "installable": True,
    "license": "LGPL-3",
    "post_init_hook": "post_init_hook",
}
