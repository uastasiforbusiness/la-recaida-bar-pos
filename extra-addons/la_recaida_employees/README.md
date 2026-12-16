# La Recaída Employees

Gestión de personal, roles, capacidades, PIN y turnos vinculados con el POS.

## Dependencias

Requiere `hr`, `hr_attendance`, `pos_hr`, `point_of_sale` y `la_recaida_branding`.

## Configuración

Crea empleados en Recursos Humanos, configura su acceso POS/PIN y capacidades con los permisos apropiados. El empleado debe estar disponible en la sesión para que el flujo POS reconozca su identidad. El módulo es dueño de los guards de rol de cobro en servidor (`LR_PAY_ROLES`, `_lr_check_pay_role`) y del permiso visual de cobro (`pos_pay_permission.js`, `lrCanPay`/`lrApplyPayPermission`).

## Helpers públicos

`models/_security.py` expone `lr_skip_capacity_context()`, `lr_is_skip_capacity()` y el centinela privado por identidad para operaciones internas que omiten capacidades.

## Datos

`data/lr_overtime_thresholds.xml` proporciona umbrales iniciales de horas extra. ACL y grupos se declaran en `security/`; formularios y menús se cargan desde `views/`.

Parte del ecosistema La Recaída POS.
