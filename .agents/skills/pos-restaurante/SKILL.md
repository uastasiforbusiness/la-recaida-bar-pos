---
name: pos-restaurante
description: Dominio de negocio de un POS de restaurante-bar en México (La Recaída Bar). Usar al tocar mesas, comandas, cuentas, división de cuenta, propinas, pagos mixtos, cambio, corte o arqueo de caja, sesiones POS, IVA incluido, descuentos, cancelaciones, reembolsos, KDS de barra/cocina, impresoras térmicas, permisos de meseros o inventario de bebidas.
---

# POS de restaurante-bar: reglas de negocio (México)

Contexto: bar con salón y mesas, carta de cervezas (medios litros / litros) y alimentos,
precios con IVA incluido, pagos Efectivo + Tarjeta, meseros con PIN (`pos_hr`), KDS propio
barra/cocina (`la_recaida_kds`) e impresión ESC/POS por Ethernet. Config POS id 2, base
`odoo_pos`. Lo técnico de Odoo 20 va en la skill `odoo-pos-20`; aquí va el negocio.

## 1. Ciclo de servicio (nunca se rompe)

Apertura de sesión con fondo fijo → mesa ocupada → comanda por mesa → envío a barra/cocina
(solo deltas) → pre-cuenta ("la cuenta") → cobro (mixto, propina, división si aplica) →
mesa liberada → cierre de sesión con arqueo.

- Una mesa acumula varias órdenes durante la estancia; la ocupación depende de órdenes
  abiertas, no de la última orden. En Odoo 20 la mesa no tiene estado almacenado: la
  ocupación se deriva de las órdenes (ver skill `odoo-pos-20`).
- La pre-cuenta no es factura ni pago: imprimirla no cambia el estado de la orden.
- Navegar mesas ↔ carta ↔ cobro jamás pierde líneas ni notas.
- Ticket fiscal, comanda de cocina y pre-cuenta son tres documentos distintos.

## 2. Dinero e IVA

- El precio de carta YA incluye IVA (`iface_tax_included = total`). Base = total / (1 + tasa).
  La tasa real se verifica en `account_tax` (16% general en México); no se asume en código.
- Nunca sumar IVA encima del precio de menú ni calcularlo a mano: motor de impuestos de Odoo.
- Importes con precisión de moneda (MXN, 2 decimales). El redondeo de efectivo solo aplica
  si está configurado; no altera el impuesto reportado.
- Conservación: total orden = Σ líneas con impuesto; Σ pagos = total. En Odoo 20 el cambio
  (vuelto) se registra como pago negativo: `amount_return` = −Σ pagos negativos. El cambio
  se devuelve al cliente, no es ingreso.
- Pago mixto: cada pago va a su diario (efectivo afecta arqueo; tarjeta no). Un pago de
  tarjeta fallido deja la orden cobrable por otro método, no "a medias" sin salida
  (`pos.payment.payment_status` distingue pagos confirmados).
- Descuento: por línea o por orden, con regla explícita si se apilan; el IVA se recalcula
  sobre el precio reducido (el impuesto está incluido en el precio con descuento).

## 3. Propina

- La propina es aparte de la venta gravada: no infla la base de IVA ni el reporte de ventas.
- Odoo 20 trae flujo nativo: producto "Tips" (`default_code = TIPS`) sin impuestos,
  `pos.config.iface_tipproduct` / `tip_product_id`, y `pos.order.is_tipped` / `tip_amount`.
  El script de setup del bar crea el producto "Tips" activo y fuera de la carta
  (`available_in_pos = False`).
- [NECESITA VALIDACIÓN] No puedo leer la BD local: falta confirmar si la config 2 tiene
  `iface_tipproduct` activo y a qué cuenta contable se registra la propina en este bar.
  Verificar con: `SELECT iface_tipproduct, tip_product_id FROM pos_config WHERE id = 2;`
  (MCP `odoo-db`, solo lectura). Hasta entonces, no implementar un flujo de propina propio.

## 4. División, transferencia y combinación de cuentas

- Dividir por líneas, por cantidad o en partes iguales; cada parte se cobra con ticket propio.
- Conservación de centavos: Σ partes = total original; el residuo se asigna a UNA parte.
  Ejemplo: $260 entre 3 → 86.67 + 86.67 + 86.66. Nunca repartir 86.6667 en las tres partes
  (sumaría 260.0001) ni perder un centavo.
- Las líneas de KDS no se duplican al dividir: la comida se preparó una vez.
- La mesa sigue ocupada hasta que TODAS las partes estén pagadas.
- Transferir mesa / mover líneas / combinar conserva importes, notas y empleado; la mesa
  origen se libera solo si quedó sin órdenes abiertas.
- [NECESITA VALIDACIÓN] La división en Odoo es lógica del frontend (no hay método `split`
  en los modelos del core 20). Falta confirmar que el shell propio del bar (módulos
  `la_recaida_*`) expone la acción nativa de dividir. Probar en la UI antes de construir
  una división propia.

## 5. Cancelaciones, descuentos y reembolsos

- Orden pagada: jamás se edita ni se borra. Reembolso = orden negativa (`is_refund`) ligada
  línea a línea a la original (`refunded_orderline_id` / `refunded_qty` en Odoo 20).
- Cancelar líneas ya enviadas a cocina: motivo obligatorio, autorización según rol, registro
  en `auditlog` y aviso a la estación (la línea se marca cancelada, no desaparece).
- [NECESITA VALIDACIÓN] Matriz de roles propuesta (mesero: vender/enviar; cajero: cobrar y
  entradas/salidas de caja; manager: descuentos fuertes, cancelaciones, arqueo). El bar hoy
  solo tiene documentados `admin` y `mesero`: falta que el dueño defina roles, topes de
  descuento y quién autoriza cancelaciones. No inventar permisos en código sin esa decisión.

## 6. Sesión y caja (corte)

- Una sola sesión abierta por configuración POS. Apertura con fondo fijo contado.
- Efectivo esperado = fondo inicial + ventas efectivo − reembolsos efectivo + entradas/salidas
  registradas. En Odoo 20 esto vive en el extracto bancario de la sesión
  (`account.bank.statement`: `balance_start`, `balance_end` calculado, `balance_end_real`
  contado; movimientos en `account.bank.statement.line`).
- El arqueo compara esperado contra conteo físico y REGISTRA la diferencia (sobrante/faltante).
  Nunca se "cuadra" borrando o alterando movimientos.
- Entradas/salidas de efectivo requieren motivo y empleado.
- Sesión cerrada: no se reabre ni recibe órdenes nuevas; los asientos contables se generan
  al cierre; las secuencias de tickets/facturas no se renumeran a mano.

## 7. Comandas, KDS e impresión

- Estados de línea en `la_recaida_kds`: `new` (Por preparar) → `preparing` (En preparación)
  → `ready` (Listo) → `done` (Entregado). Recall manual permitido.
- Decisión local verificada en el módulo: al pasar la orden a pagada, sus líneas con estación
  pasan a `done` (el tablero no acumula comandas de órdenes ya cobradas).
- Se envía a estación solo lo nuevo/modificado desde el último envío (`kds_sent_at`);
  reintentos, doble clic o reconexión no duplican comandas.
- Impresión ESC/POS 80 mm: 48 columnas (24 en negrita), codepage PC437 (`ESC t 0`) para
  ñ y acentos, impresoras Ethernet puerto 9100. Impresora caída: el módulo registra warning
  y sigue; el cobro NUNCA se bloquea por impresión. Reimpresiones marcadas "REIMPRESIÓN".
- El core 20 también trae `pos.printer` (usos preparation/receipt, IP, cajón, categorías):
  revisar alcance antes de duplicar funciones en `kds.printer`.

## 8. Resiliencia (LAN, tablets, offline)

- El POS debe seguir vendiendo si se cae la red o el servidor: el frontend carga los datos
  en el navegador (hay service worker en el core 20) y sincroniza al reconectar sin duplicar
  órdenes (ids únicos por registro).
- Tablets por HTTPS en la LAN con certificado autofirmado aceptado por dispositivo; cobrar
  no depende de Internet.
- Dos tablets sobre la misma mesa: la conciliación es por línea, no por orden completa; una
  escritura tardía no pisa líneas ajenas en silencio.

## 9. Personal

- Cada orden/pago queda atribuido al empleado que opera la caja (`pos.order.employee_id`,
  login por PIN con `pos_hr`). Cancelaciones y descuentos también se atribuyen.
- El cajón de efectivo solo se abre por cobro en efectivo, entrada/salida de caja o
  autorización de encargado.

## 10. Inventario de bar

- Hoy los productos del bar son `consu` (sin rastreo de stock), según el setup documentado.
- [NECESITA VALIDACIÓN] Si se pasa a `storable`: falta decisión del dueño sobre política de
  stock negativo (un bar no puede dejar de vender por un conteo atrasado), mermas y si se
  trackean insumos con recetas/BOM. Litro y medio litro son productos distintos en la carta
  actual; no unificar unidades sin esa decisión.

## 11. Errores básicos prohibidos

1. Sumar IVA a precios que ya lo incluyen.
2. Floats crudos para dinero; perder centavos al dividir.
3. Borrar/editar órdenes pagadas o sesiones cerradas en vez de reembolsar/auditar.
4. Propina como venta gravada.
5. Comandas duplicadas por reintento; reenviar toda la orden en cada cambio.
6. Bloquear el cobro porque la impresora no responde.
7. Mesa liberada con cuentas pendientes; líneas perdidas al navegar o dividir.
8. "Cuadrar" el arqueo alterando movimientos.
9. Duplicar funciones que el core 20 ya trae (cursos, preparación, presets, propinas).
10. Asumir nombres de modelos/campos de Odoo 17/18/19 en la 20 (skill `odoo-pos-20`).
