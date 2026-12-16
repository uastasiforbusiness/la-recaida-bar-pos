# La Recaída Caja

Dominios de gaveta individual, movimientos de efectivo, arqueo ciego, cierre de sesión y registro de depósitos bancarios.

## Responsabilidad

- Mantiene `lr.pos.cash.drawer` y los campos de configuración de caja del POS.
- Valida apertura, pausa, conteo y cierre de gaveta; conserva diferencias sin cuadrar movimientos.
- Registra depósitos de sesiones cerradas y protege sus campos contra edición posterior.
- Restringe el cierre ciego según la capacidad efectiva del empleado autenticado en la sesión.
- Expone las operaciones de caja en `pos.config`; `la_recaida_pos_admin` consume esas RPCs.

## Dependencias

Depende del core POS, `pos_hr`, `hr`, `hr_attendance`, `la_recaida_base` y `la_recaida_employees`.
No depende de la consola de administración ni de `la_recaida_audit`; auditoría extiende el modelo de gaveta desde su propio módulo.

Dependencia real con `pos_config`: `la_recaida_pos_config` depende de este módulo porque sus campos related de caja en `res_config_settings.py` (`lr_cash_float_amount`, `lr_drawer_*`, `lr_require_open_drawer`) y sus vistas leen campos definidos aquí. Desacoplarla exige mover esa sección de ajustes a `cash` en una tarea aparte.

## Datos y seguridad

`cash_drawer.py` define la gaveta; `pos_session.py` conserva campos y depósito de sesión; `pos_order.py` valida pagos en efectivo.
Las capacidades y el PIN se resuelven mediante los servicios de empleados.

Las ACL conservan los permisos de POS, encargado y RRHH, con límites por compañía.
Las vistas de back office mantienen las acciones y XMLIDs existentes de gaveta.

## Operación

La gaveta activa se deriva de la sesión abierta; solo una puede estar abierta o por contar.
El esperado toma pagos en efectivo y movimientos de caja dentro de la ventana de la gaveta.
El conteo registra sobrantes o faltantes; no altera líneas de pago ni movimientos del core.
Los depósitos se registran después del cierre y la sesión cerrada permanece inmutable.

La interfaz de arqueo ciego vive en los assets de este módulo.
El POS puede cobrar sin exigir gaveta abierta salvo que se active esa opción en la configuración.

## Verificación

Instala y actualiza en `odoo_pos_refactor`, no en producción local.
Ejecuta `/la_recaida_cash` para probar modelo, RPCs, cierre y permisos.
Los tours y pruebas de los módulos consumidores verifican el flujo de consola y pantallas.
