# Reglas duras — POS La Recaída (siempre activas, también para subagentes)

1. IVA incluido: el precio de carta es el precio final. Nunca sumes impuesto encima. Calcula impuestos con el motor de Odoo (`account.tax.compute_all`), jamás a mano.
2. Dinero: nada de floats crudos; usa el redondeo de la moneda. Total de orden = Σ líneas. Σ pagos = total. El cambio es un pago negativo, no un ingreso.
3. Propina: separada de la venta. Nunca como producto gravado con IVA ni inflando la base imponible.
4. Órdenes pagadas y sesiones cerradas son inmutables: reembolsos como orden negativa ligada línea a línea a la original; cancelaciones con motivo y `auditlog`.
5. Arqueo: la diferencia entre efectivo contado y esperado se registra como sobrante/faltante. Prohibido "cuadrar" alterando movimientos.
6. Comandas: envía solo líneas nuevas o modificadas (delta), idempotente ante reintentos y doble clic. Una impresora caída jamás bloquea el cobro: registra y reintenta.
7. Odoo 20: ningún modelo, campo, ruta o API se afirma de memoria ni se copia de 17/18/19. Verifica primero en `reference/odoo-20.0/` (fuente) o vía MCP `odoo-db` (`ir_model_fields`).
8. `odoo_pos` es producción: el MCP `odoo-db` es de solo lectura. Escrituras solo por ORM, `data/` o scripts idempotentes con `CONFIRM_DESTRUCTIVE=1`. Nunca `psql` para mutar.
9. Cambios destructivos (`setup.sh`, `docker compose down -v`, reiniciar contenedores, borrar/archivar datos masivamente) solo con petición explícita del usuario.
10. Core de Odoo y addons de terceros intactos: todo cambio vive en `extra-addons/la_recaida_*`. Secretos (`.env`, `odoo.conf`, certificados) nunca en código, commits ni logs.
11. Unir mesas y transferir cuentas entre mesas están **fuera de alcance**: no se implementan ni se reactivan. La ocupación se deriva de las órdenes abiertas de la mesa (I7); mover la deuda a otra mesa la deja libre con consumos vivos. Los bloqueos viven en `la_recaida_pos_ops/static/src/js/floor_reservation.js`.
