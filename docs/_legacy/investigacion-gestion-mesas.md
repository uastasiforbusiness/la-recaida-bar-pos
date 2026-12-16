# Gestión de mesas en POS de restaurante — investigación y comparación con La Recaída

**Fecha:** 2026-12-09 · **Alcance:** POS Restaurante de Odoo 20 (Community) + capas propias del bar.
**Método:** lectura del fuente de Odoo 20 (`reference/odoo-20.0/addons/pos_restaurant`), documentación oficial 20.0, documentación de Toast/Square y guías operativas de sala, y revisión estática del código de `la_recaida_branding`, `la_recaida_pos_ops` y `la_recaida_pos_admin`.
**Límite:** no se ejecutó la UI ni se consultó la BD. Las conclusiones de comportamiento en pantalla son inferencias de código y están marcadas como tales.

---

## 0. Veredicto en una página

El proyecto **no reimplementa el plano de mesas**: hereda el `FloorScreen`/`FloorPlan` de `pos_restaurant` y construye encima tres capas propias:

1. **Reservas simples** (`lr.table.reservation`) con solape, no-show y sentado automático.
2. **Comensales al abrir mesa** y permanencia en Salón (el comandero nunca cobra).
3. **Split check server-first** con cuentas hijas etiquetadas, combinar y deshacer.

En comparación con Odoo 20 nativo, el proyecto está **por encima** en:

- Tarjeta de mesa: estado, total, número de cuentas, comensales y tiempo de ocupación en una sola vista.
- Reservas operativas: estado `reservada/sentada/cancelada/no-show`, agenda del día y consola de encargado.
- División de cuenta: cantidades parciales, etiqueta por cuenta, combinar hija con raíz, deshacer e idempotencia por `operation_uuid`.
- Separación de puestos: comandero en Salón vs. cajero en Punto de venta.
- Un shell táctil con rail, carrito lateral y tema propio.

Está **por debajo** de un POS de mesa maduro (Toast/Square/Lightspeed) en:

- Ciclo de vida de mesa: `Disponible / Reservada / Ocupada` más los estados manuales `cuenta pedida`, `por limpiar` y `bloqueada` (con auditoría). Faltan `ordenada` y `servida` derivados de KDS.
- Asignación de mesero/sección y rotación por covers.
- Waitlist de walk-ins y reservas online (Google/web), multi-mesa para grupos grandes, depósitos y recordatorios.
- Turn time objetivo, alertas de mesa lista y analítica por mesa (rotación, covers, venta por asiento).
- Operación offline de reservas y split.

**Dos hallazgos que cambian la operación:**

- **Unir y transferir mesas:** se bloquearon el 2026-12-09 y se **reabrieron el 2026-12-11** con el flujo nativo de Odoo 20 («Transfer / Merge» y arrastre en vista de plano). Ver §5.4 y `AGENTS.md` regla 11 (invariante I7).
- **Ventana de reservas (corregido el 2026-12-09).** Antes el auto-sentado y la tarjeta usaban 12 h de anticipación: abrir una mesa a las 10:00 sentaba la reserva de las 21:00. Ahora la reserva solo cuenta como “en curso” desde 60 min antes de su inicio hasta su hora de fin (`LR_RESERVATION_WINDOW`), tanto para pintar la tarjeta como para auto-sentar.

---

## 1. Modelo de referencia: qué debe tener “gestión de mesas”

La industria coincide en ocho bloques. Sirven de vara de medir, no de lista de deseos.

| Bloque | Pregunta que responde | Mínimo operativo | POS maduro |
|---|---|---|---|
| **Plano** | ¿Dónde está cada mesa? | Pisos, mesas, capacidad, editor visual | Editor drag-and-drop, decoración, secciones, zoom, multi-dispositivo |
| **Ciclo de mesa** | ¿Qué está pasando en esta mesa? | Libre / ocupada / reservada | Libre, reservada, sentada, ordenada, servida, cuenta pedida, pagada, sucia, bloqueada |
| **Sentar** | ¿Cuántos vienen y quién los atiende? | Abrir mesa y contar comensales | Asignación de mesero/sección, rotación por covers, waitlist |
| **Mover** | ¿Y si se cambian de mesa? | Transferir cuenta | Transferir, unir mesas, mover ítems, separar mesas automáticamente al pagar |
| **Cuentas** | ¿Cómo pagan? | Una cuenta por mesa | Split por ítem, por asiento, igualitario; pagos mixtos; propina |
| **Reservas** | ¿Cómo se llena la sala? | Libro de reservas | Online/Google, waitlist, depósitos, recordatorios, no-show, multi-mesa, pacing |
| **Servicio** | ¿Qué sale y cuándo? | Comanda a cocina/barra | Cursos, fire/hold, KDS, tiempos por estación |
| **Medición** | ¿Cómo se mejora? | Ventas | Ocupación, rotación, covers, venta por mesa, tiempo de servicio |

Los estados de mesa que propone la operación real (F&Bos, Toast) son más ricos que los de Odoo:

- **Free / Available** → lista para sentar.
- **Reserved** → retenida para una reserva.
- **Seated** → sentados, aún sin comanda.
- **Ordered** → comanda enviada.
- **Served** → comida en mesa.
- **Bill requested** → pidieron la cuenta.
- **Paid** → pagada, pendiente de limpiar.
- **Dirty / Needs bussing** → por limpiar.
- **Blocked** → fuera de servicio.

Toast añade además un **borde de progreso con el turn time** y color del mesero asignado; el estado se actualiza automáticamente con la orden o manualmente (`Mark as Dirty`, `Block Table`).

---

## 2. Cómo lo hace Odoo 20 nativo

### 2.1 UI

- **Tres vistas:** `Tables` (plano), `Register` (caja) y `Orders`; con Booking aparece `Booking`.
- **Plano:** botones de piso, `New Order`, selector de mesa por número (`Jump`), editor de plano (`Edit Floor Plan`) y vista simplificada (`Switch Floor View`, kanban).
- **Editor:** mesas cuadradas/redondas/rectangulares/ovaladas, muros, imágenes, formas, capas, rotación, redimensionado, asientos, número, duplicar, borrar, deshacer/rehacer y fondo.
- **Estado en el tile:** ocupación (derivada de órdenes), temporizador de duración, contador de cambios pendientes y, con Booking, aviso de reserva (próxima, tarde, sentada).
- **Unir mesas:** mantener pulsada una mesa y arrastrarla sobre otra; se vinculan (`parent_id`/`parent_side`), comparten una orden y se separan solas al pagar.
- **Transferir/merge:** desde la caja, `Actions > Transfer/Merge`; mesa libre = transferir, mesa ocupada = fusionar.
- **Split:** `Actions > Split`, se eligen productos y se decide `Payment`, `Split Order` o `Transfer`; la suborden debe pagarse antes de volver a la principal.
- **Cursos:** manual o automático por categoría; `Fire` del siguiente curso; `Transfer course`.
- **Booking:** se habilita en ajustes e instala Citas (Appointments); las mesas son recursos, con etapas `Booked / Check-in / No-show`, agrupación para grupos grandes, reasignación manteniendo pulsada la reserva y sincronización con Google Reserve.

### 2.2 Lógica

- **La mesa no tiene estado almacenado.** `restaurant.table` solo guarda `floor_id`, `table_number`, `seats`, `parent_id`, `parent_side`, `active` y `floor_plan_layout`. La ocupación se deriva de `pos.order` abiertas (`table.getOrders()`), lo que evita estados fantasma pero impide representar “sucia” o “bloqueada” sin una orden.
- **Abrir mesa** crea una orden (`setTableFromUi`); si ya hay orden la abre, y navega a `ProductScreen`. La vista de plano se resetea al montar.
- **Unir mesas** mueve/mezcla órdenes (`mergeTableOrders`) y persiste el vínculo con `restaurant.table.set_parent_id` (con protección contra ciclos).
- **Asignación de mesero:** no existe a nivel de mesa; el empleado se guarda en la orden (`employee_id` de `pos_hr`). No hay secciones ni rotación.
- **Turn time:** solo se muestra la duración desde `create_date` de la orden; no hay objetivo, alerta ni predicción.
- **Offline:** la operación de mesa y caja funciona offline; Booking y datos de citas dependen del servidor.

### 2.3 Límites reconocidos

La propia documentación de Odoo y análisis independientes señalan que el plano estándar **no establece balanceo automático de secciones, rotación de meseros por covers, un proceso completo de limpieza ni tiempos estimados de mesa lista**. Tampoco hay waitlist nativa: el equivalente es Booking/Citas, pensado para reservas, no para fila de walk-ins.

---

## 3. Cómo lo hace este proyecto

### 3.1 Inventario de la gestión de mesas

| Archivo | Responsabilidad |
|---|---|
| `la_recaida_pos_ops/models/reservation.py` | Modelo `lr.table.reservation`, solape, estados, RPC `lr_reservations_data/create/cancel/no_show`, campos de reserva en `restaurant.table` |
| `la_recaida_pos_ops/models/pos_order.py` | Auto-sentado al crear orden, cancelación de reserva al cancelar/borrar orden, linaje de cuentas hijas |
| `la_recaida_pos_ops/static/src/js/floor_reservation.js` | Estado/meta de la tarjeta, lista de cuentas de la mesa, abrir cuenta en Salón |
| `la_recaida_pos_ops/static/src/js/guest_count.js` | Popup de comensales al abrir mesa vacía; permanencia en `FloorScreen` |
| `la_recaida_pos_ops/models/split_check.py` | Split server-first, combinar, deshacer, idempotencia, permisos |
| `la_recaida_pos_ops/static/src/js/split_screen.js` + XML | UI de división por cantidades y lista de cuentas |
| `la_recaida_branding/static/src/js/pos_sidebar.js` | Rail, carrito de Salón, agenda de reservas, bloqueo de cobro al comandero |
| `la_recaida_branding/static/src/js/pos_shell.js` + XML | Fuerza vista kanban/grid, cabecera de orden, parches de `FloorScreen` |
| `la_recaida_pos_admin/static/src/js/admin_screen.js` + XML | Consola de encargado: crear/cancelar/no-show reservas, estado del salón |
| `la_recaida_pos_config/models/pos_config.py` | Ajuste `lr_floor_view` (default `kanban`) |

### 3.2 Flujos propios

**Abrir mesa.** `guest_count.js` intercepta `setTableFromUi` solo cuando la mesa no tiene orden abierta y no se está transfiriendo. Pide comensales con `NumberPopup` (default: comensales de la reserva o asientos de la mesa), llama al flujo nativo y luego fija `customer_count` y `guestSetted`. Si el origen es Salón, vuelve a `FloorScreen` con la mesa abierta a pantalla completa: solo carta y carrito, sin plano. Se vuelve a las mesas con «← Mesas» del carrito o al enviar la comanda; el cobro queda bloqueado para el rol `supervised` (comandero).

**Tarjeta de mesa.** `floor_reservation.js` define:
- `lrTableStatus`: `Ocupada` si hay órdenes, `Reservada` si la reserva está en ventana, `Disponible` si no.
- `lrTableChecks`: lista ordenada de cuentas con etiqueta, total y estado (`Borrador/Pagada/Registrada/Cancelada`).
- `lrTableTotal`: total de la mesa o “Libre”.
- `lrTableMeta`: número de cuentas, comensales y duración de la orden.

La información se pinta solo en modo kanban (`pos_shell.xml`), que es la vista por defecto.

**Reservas.** El modelo guarda mesa, nombre, comensales, inicio/fin, teléfono, nota, estado, orden y compañía. Reglas:
- Solape rechazado para estados `reserved/seated` (`_lr_assert_slot_free` + constraint).
- No se reserva una mesa con cuenta abierta (`create`).
- Crear, cancelar y no-show exigen encargado; la agenda de Salón solo lista y hace check-in.
- La creación vive en la consola de encargado (`admin_screen.js`), no en Salón.
- Al crear una orden en una mesa con reserva próxima, la reserva pasa a `seated` y se vincula a la orden; al cancelar/borrar la orden, la reserva pasa a `cancelled`.
- La tarjeta muestra reserva si `start_at <= ahora + 60 min` y `end_at >= ahora`; el teléfono/nota solo se devuelven a encargados.

**Split.** `lr_split_apply` crea una orden hija en la misma mesa, mueve cantidades (o copia la línea si es parcial), conserva IVA y precios, registra la operación y devuelve la hija si se reintenta el mismo `operation_uuid`. `lr_checks_combine` devuelve una hija a la raíz; `lr_checks_undo` devuelve todas las hijas. Todo exige sesión abierta, sin pagos, config habilitada y, para combinar/deshacer, encargado. La UI recarga la página tras aplicar (`window.location.reload()`).

### 3.3 Diferencias de diseño frente a Odoo

- **Sí hay estado de reserva en la mesa** (`lr_reservation_state`, computado y cargado al POS), aunque la ocupación sigue derivándose de órdenes.
- **Sí hay múltiples cuentas visibles por mesa** con etiqueta propia, algo que Odoo nativo no muestra como tarjeta.
- **Sí hay reglas de negocio de reserva** (solape, no-show, auto-sentado), que en Odoo viven en Citas.
- **El flujo de Salón es propio:** Odoo navega a `ProductScreen` al tocar mesa; aquí se queda en `FloorScreen` y la mesa abierta ocupa toda la pantalla con carta + carrito (el plano se oculta hasta volver con «← Mesas» o enviar la comanda).

---

## 4. Matriz comparativa

Leyenda: ✅ cubierto · ⚠️ parcial o con salvedades · ❌ ausente.

| Capacidad | Odoo 20 nativo | La Recaída | Referencia industria |
|---|---|---|---|
| Plano visual editable | ✅ completo | ✅ heredado | ✅ |
| Vista de tarjetas táctil | ✅ `Switch Floor View` | ✅ kanban 3 columnas por config | ✅ |
| Pisos y selector de mesa | ✅ | ✅ heredado | ✅ |
| Estado de ocupación | ✅ derivado de órdenes | ✅ + reserva + cuentas | ✅ |
| Estados ordenada/servida/cuenta pedida | ❌ | ⚠️ cuenta pedida manual | ✅ |
| Estado sucia / bloqueada | ❌ | ✅ por limpiar / bloqueada manual | ✅ |
| Temporizador de mesa | ✅ duración | ✅ en meta de tarjeta | ✅ + turn time objetivo |
| Abrir mesa pidiendo comensales | ⚠️ solo con preset `use_guest` | ✅ siempre en mesa vacía | ✅ |
| Unir mesas | ✅ arrastre en canvas | ✅ nativo (reabierto 2026-12-11) | ✅ |
| Transferir cuenta | ✅ `Transfer/Merge` | ✅ nativo (reabierto 2026-12-11) | ✅ |
| Mover ítems entre mesas | ✅ split > Transfer | ❌ (split solo misma mesa) | ✅ |
| Split por producto/cantidad | ✅ | ✅ server-first | ✅ |
| Split igualitario / por asiento | ❌ | ❌ | ✅ |
| Combinar / deshacer split | ❌ | ✅ | ⚠️ variable |
| Etiqueta por cuenta | ⚠️ nombre de orden | ✅ | ✅ |
| Reserva con solape | ✅ Citas | ✅ constraint | ✅ |
| No-show | ✅ etapa | ✅ | ✅ |
| Reserva multi-mesa | ✅ recursos enlazados | ❌ | ✅ |
| Reserva online / Google | ✅ Citas/Google Reserve | ❌ | ✅ |
| Waitlist de walk-ins | ❌ | ❌ | ✅ |
| Depósitos / recordatorios | ⚠️ según Citas | ❌ | ✅ |
| Asignación mesero/sección | ❌ | ❌ | ✅ |
| Rotación por covers | ❌ | ❌ | ✅ |
| Cursos / fire | ✅ | ✅ nativo (no en carrito de Salón) | ✅ |
| KDS | ✅ | ✅ módulo propio | ✅ |
| Offline de mesa/caja | ✅ | ✅ | ✅ |
| Offline de reservas/split | ⚠️ reservas dependen del servidor | ❌ RPC obligatorio | ⚠️ variable |
| Sincronización multi-tablet | ✅ bus/órdenes | ⚠️ reservas por polling 120 s | ✅ |
| Permisos de reserva | ✅ | ✅ encargado | ✅ |
| Analítica por mesa | ❌ | ❌ | ✅ |
| Accesibilidad de estado | ⚠️ color/forma | ✅ punto + texto | ✅ |

---

## 5. Análisis por bloque

### 5.1 Plano y vista de operación

El proyecto acierta al no reescribir el editor: hereda formas, decoración, capas, rotación y fondo. La vista kanban de 3 columnas es excelente para tablet y para leer totales, pero **es incompatible con el arrastre nativo de unión**, porque `FloorPlan` solo renderiza `canvasRef` en modo plano (`floor_plan.xml:13-21`) y `initTableLinkDND` lo usa para calcular posiciones. En la práctica, el bar queda con una vista de tarjetas sin “unir mesas” salvo que cambie a vista de plano o se agregue una acción explícita.

Además, la tarjeta enriquecida (cuentas, total, comensales) solo se pinta si `isKanban`; al cambiar a vista de plano se pierde esa información y se vuelve al tile nativo.

### 5.2 Ciclo de vida de la mesa

Odoo solo distingue ocupación y reserva. El proyecto añade “Reservada” y, desde el 2026-12-09, tres estados manuales de sala: `cuenta pedida` (exige cuenta abierta y caduca al cobrar), `por limpiar` y `bloqueada` (esta última solo encargado; no admite reservas ni apertura de mesa). Cada cambio queda en `lr.pos.operation` con mesa, usuario y motivo. Sigue faltando el estado derivado de KDS (`ordenada`/`servida`).

La tarjeta tampoco refleja si la comanda ya salió a barra/cocina ni si el KDS la tiene lista; solo el contador nativo de cambios y el estado de la orden. Para el piso, “Ocupada” no distingue “pidiendo” de “esperando la cuenta” salvo por el estado manual.

### 5.3 Sentar y comensales

El popup al abrir mesa es una mejora real sobre Odoo, que solo lo pide si hay preset con `use_guest`. El default desde reserva o asientos reduce errores. Dos problemas:

- **Doble pregunta en check-in:** `checkIn` llama `setTableFromUi`, que dispara el popup porque la mesa está vacía; después `checkIn` sobrescribe con `reservation.party_size`. El host confirma dos veces el mismo dato.
- **Sin cota de capacidad:** `lr_reservation_create` solo exige `party_size >= 1`; acepta 20 personas en una mesa de 4. La industria valida contra asientos y ofrece multi-mesa.

### 5.4 Unir y transferir — reabiertos (2026-12-11)

**Decisión vigente (2026-12-11):** el POS **sí une mesas y transfiere cuentas**, con el flujo
nativo de Odoo 20. Se retiraron los bloqueos de `la_recaida_pos_ops` (`startTransferOrder`,
`transferOrder`, `mergeTableOrders`, `FloorPlan.mergeOrder`) y se devolvió el botón
«Transfer / Merge» de `pos_restaurant.ControlButtons`. La regla 11 de `AGENTS.md` e I7 quedaron
actualizadas.

Conserva el invariante: la mesa origen solo se libera cuando no le quedan órdenes abiertas, y el
movimiento o la fusión conserva líneas, notas e importes. En la vista kanban el arrastre de unión
no funciona (el canvas solo existe en vista de plano); ahí la unión se hace con «Transfer / Merge».

**Histórico (decisión 2026-12-09, ya no vigente):** el POS del bar **no unía mesas ni transfería
cuentas**. No era un pendiente de UI: era una regla de operación.

Motivo histórico: la ocupación de la mesa se deriva de sus órdenes abiertas (I7). Unir o mover
cuentas desacopla la mesa física de la deuda si se hace mal: la mesa origen puede quedar
aparentemente libre con consumos vivos. Por eso la reapertura usa el flujo nativo, que mueve las
órdenes completas —la mesa origen se queda sin órdenes o no se libera— y no toca la deuda.

Cómo quedaba bloqueado (ya retirado, `la_recaida_pos_ops/static/src/js/floor_reservation.js`):

- `PosStore.startTransferOrder()` → aviso, sin modo transferencia.
- `PosStore.transferOrder()` → aviso (también rompía «capturar y asignar mesa», F1).
- `PosStore.mergeTableOrders()` y `FloorPlan.mergeOrder()` → aviso y `return false`.

La UI propia se retiró en esa misma etapa: botones **Unir mesa** / **Transferir** y su hint en el
carrito de Salón. La unión y la transferencia vuelven por el botón nativo «Transfer / Merge».

### 5.5 Cuentas y split

El split server-first es la pieza más madura del módulo:

- Mueve cantidades parciales, no solo líneas completas.
- Etiqueta cada cuenta (`12A`, `12B`, …).
- Permite combinar una hija con su raíz y deshacer todo el split.
- Es idempotente por `operation_uuid` y registra en `lr.pos.operation`.
- Valida sesión abierta, config habilitada, sin pagos y permisos de encargado para combinar/deshacer.

Brechas frente a la industria:

- **No hay split igualitario ni por asiento.** Todo es por producto/cantidad.
- **No se puede transferir una selección a otra mesa**, solo crear una hija en la misma mesa.
- **La UI recarga la página entera** tras aplicar; en tablet es lento y pierde contexto. No hay vista previa “se mueve $X / queda $Y”.
- **Requiere estar online**; no hay cola offline ni reconciliación si se cae la red, aunque la idempotencia protege el reintento.
- **No hay cobro parcial desde la pantalla de split**: “Abrir / Cobrar” navega a `PaymentScreen` de la hija, lo cual es correcto, pero no se ve el estado de pago en la lista.

### 5.6 Reservas

Fortalezas: solape, no-show, auto-sentado, agenda del día, etiqueta en la tarjeta y teléfono/nota ocultos a no encargados. Es un MVP coherente para un bar.

Brechas:

- ~~**Ventana de 12 h mal usada.**~~ Corregido: tarjeta y auto-sentado comparten una ventana de 60 min antes del inicio hasta el fin. Sigue pendiente separar “próxima reserva” (aviso de la reserva de la noche) de la ventana de sentado.
- **Una sola mesa por reserva.** No hay multi-mesa ni sugerencia de mesa que quepa.
- **Sin waitlist.** No hay fila de walk-ins ni tiempo estimado.
- **Sin reserva online, recordatorios ni depósitos.**
- **Sin buffer de limpieza:** una reserva puede terminar a las 20:00 y la siguiente empezar a las 20:00.
- **Creación solo en consola de encargado:** el host stand no puede tomar una reserva desde Salón; la agenda solo hace check-in.
- **Polling de 120 s:** otras tablets no ven la reserva nueva hasta el siguiente ciclo; no hay bus.
- **Cancelar la orden cancela la reserva sentada.** Un error de captura obliga a recrear la reserva y pierde la trazabilidad de no-show.
- **Carrera de concurrencia:** `_lr_assert_slot_free` y `create` no bloquean fila; dos altas simultáneas del mismo slot pueden pasar. Ya está documentado en `docs/historico/plan-mejoras-pos.md` (3.3).

### 5.7 Servicio, cursos y KDS

Odoo cubre cursos y fire; el proyecto tiene KDS propio. Pero el carrito de Salón solo añade, ajusta cantidades y envía; **no expone cursos, fire, notas de línea ni transferencia de curso**. El comandero tendría que usar `ProductScreen` para eso, lo que contradice el flujo “todo se hace en Salón”. La tarjeta tampoco muestra el estado del KDS.

### 5.8 Mesero, secciones y rotación

Ni Odoo ni el proyecto asignan mesas a meseros. Odoo guarda el empleado en la orden; el proyecto tiene roles de puesto (`supervised` = comandero, resto = cajero), pero no propiedad de mesa, secciones ni rotación por covers. Para un bar con varios meseros es la brecha estructural más grande después del ciclo de estados: no hay accountability por mesa ni balanceo de carga.

### 5.9 Offline y multi-terminal

La ocupación, comensales y comanda funcionan offline porque viven en el modelo POS. Reservas y split son RPC al servidor:

- Sin red, la agenda muestra “No se pudo cargar la agenda”.
- Sin red, no se puede dividir ni crear/cancelar reservas.
- La sincronización de reservas entre tablets es por polling, no por bus.
- El split recarga la página, lo que en un corte de red es especialmente frágil.

Para un bar, el split y la reserva son operaciones de piso; deberían tolerar un corte breve o al menos encolarse.

### 5.10 Permisos y datos

- Crear/cancelar/no-show exige encargado; correcto.
- El comandero no cobra ni por URL; correcto y verificado en código.
- **Posible fuga de teléfono/nota:** `lr_reservations_data` los oculta a no encargados, pero la ACL permite a cualquier usuario POS **leer** `lr.table.reservation`, y `restaurant.table.lr_reservation_ids` es un O2M legible. Si el cliente POS puede leer campos arbitrarios de `restaurant.table` por ORM, el filtrado es cosmético. Hay que probarlo con un usuario POS real antes de darlo por seguro. [Media, a validar]

### 5.11 Medición

No hay métricas por mesa: ocupación histórica, rotación, covers, tiempo medio de servicio, venta por asiento. La consola de encargado muestra conteos y reportes de venta, no comportamiento de sala. Sin eso no se puede ajustar turn time ni plantar mesas con datos.

### 5.12 Accesibilidad y táctil

El estado se comunica con punto de color **y texto** (“Disponible/Reservada/Ocupada”), lo que es mejor que el color solo. La cuadrícula de 3 columnas da blancos táctiles grandes. Pendiente: etiquetas del rail visibles por defecto o `aria-label`, y contraste del tema claro/oscuro en el plano.

---

## 6. Hallazgos concretos

| ID | Severidad | Hallazgo | Evidencia | Impacto |
|---|---|---|---|---|
| M1 | Alta | ~~Unir mesas no disponible en la vista por defecto (kanban)~~ **Corregido el 2026-12-11**: flujo nativo «Transfer / Merge» desbloqueado | `floor_reservation.js`, `pos_shell.xml` | En kanban el arrastre no aplica; se usa «Transfer / Merge» |
| M2 | Alta | ~~Auto-sentado con ventana de 12 h~~ **Corregido**: ventana de 60 min antes del inicio hasta el fin (`LR_RESERVATION_WINDOW`) | `pos_order.py:120-131`; `reservation.py:18-31` | Reserva marcada sentada antes de tiempo; mesa bloqueada para walk-ins |
| M3 | Alta | ~~La tarjeta pinta “Reservada” hasta 12 h antes~~ **Corregido**: misma ventana de 60 min; falta el aviso de “próxima reserva” | `reservation.py:18-31,159-174`; `floor_reservation.js:64-73` | El host no sienta walk-ins en mesas libres que tienen reserva nocturna |
| M4 | Alta | Comensales sin cota de capacidad; reserva de N personas en mesa de 4 se acepta | `reservation.py:313-320` | Sobreventa de capacidad y mala asignación |
| M5 | Media | Doble prompt de comensales al hacer check-in de reserva | `guest_count.js:17-42`; `pos_sidebar.js:555-580` | Fricción y error de captura en el host stand |
| M6 | Media | Crear reserva solo desde consola de encargado; Salón solo hace check-in | `admin_screen.js:431-463`; `pos_shell.xml:150-179` | El host no puede tomar una reserva telefónica en el plano |
| M7 | Media | Reservas y split requieren servidor; agenda falla offline; sync por polling de 120 s | `pos_sidebar.js:490-520`; `split_check.py` RPC; `split_screen.js` | Operación de piso se detiene con red inestable; otras tablets ven datos viejos |
| M8 | Media | Split sin igualitario/por asiento ni transferencia a otra mesa; recarga completa de página | `split_check.py:280-377`; `split_screen.js:77-100` | No cubre “pagamos a medias” ni “pásalo a la 14”; UX lenta |
| M9 | Media | Cancelar o borrar la orden cancela la reserva sentada | `pos_order.py:56-68,103-109` | Se pierde la reserva y su no-show por un error de captura |
| M10 | Media | ~~Sin estados `cuenta pedida/por limpiar/bloqueada`~~ **Corregido**: estados manuales auditados en `table_state.py`; falta el estado derivado de KDS | `table_state.py`; `floor_reservation.js:64-140`; `pos_shell.xml:315-355` | El piso no distingue servicio de cobro ni mesa sucia |
| M11 | Media | Sin asignación de mesero/sección ni rotación por covers | Ausente en ambos módulos | Sin accountability ni balanceo de carga |
| M12 | Baja | Posible lectura de teléfono/nota de reservas por cualquier usuario POS vía O2M | `ir.access.csv:2`; `reservation.py:129-137` | Exposición de datos personales; validar con usuario POS |
| M13 | Baja | La reserva “próxima” de la tarjeta y el `reservation_id` de la consola usan ventanas distintas | `reservation.py:144-150` vs `reservation.py:238-270` | Chip de reserva puede marcar una mesa que la tarjeta ve libre |
| M14 | Baja | Carrera de concurrencia en alta de reservas (assert + create sin lock) | `reservation.py:51-99`, `288-330` | Doble reserva del mismo slot bajo concurrencia |
| M15 | Baja | Cursos/fire/notas no están en el carrito de Salón | `pos_sidebar.js` (LrSalonCart), `pos_shell.xml:192-280` | El comandero debe salir a Punto de venta para flujos de curso |
| M16 | Baja | La tarjeta enriquecida desaparece al usar vista de plano | `pos_shell.xml:315` (`t-if="this.isKanban"`) | Pérdida de información al cambiar de vista |

---

## 7. Recomendaciones priorizadas

### P0 — corrige operación hoy

1. ~~**Separar ventanas de reserva.**~~ Hecho: tarjeta y auto-sentado usan 60 min antes del inicio hasta el fin. Pendiente el aviso de “próxima reserva” (que la tarjeta muestre “Libre · 21:00”). (M2, M3)
2. ~~**Recuperar unir/transferir en la vista de operación.**~~ **Hecho el 2026-12-11:** se retiraron
   los bloqueos y vuelve el botón nativo «Transfer / Merge». Ver §5.4. (M1)
3. ~~**Estados de sala mínimos:** `cuenta pedida`, `por limpiar` y `bloqueada`, con override manual y auditoría.~~ Hecho: RPC `lr_table_set_state`, botones en la tarjeta y bitácora en `lr.pos.operation`. (M10)
4. **Cota de capacidad y multi-mesa en reservas.** Rechazar `party_size > seats` salvo override de encargado; permitir reservar varias mesas para grupos. (M4)
5. **Suprimir el popup de comensales cuando la apertura viene de una reserva.** (M5)

### P1 — cierra la brecha con un POS de mesa

6. **Waitlist de walk-ins** con nombre, tamaño, espera estimada y aviso; integrarla a la agenda.
7. **Asignación de mesero/sección** y transferencia de cuenta entre meseros; color por mesero en la tarjeta.
8. **Turn time objetivo** por piso/turno, alerta de mesa que excede y predicción de mesa lista; métricas de rotación y covers.
9. **Split sin recarga:** igualitario y por asiento, vista previa de totales y cola offline idempotente. Sin transferencia a otra mesa (fuera de alcance, §5.4). (M8)
10. **Reserva online/recordatorios** solo si el negocio lo pide; mientras tanto, permitir crear reserva desde Salón con permiso de encargado. (M6)
11. **Sincronización de reservas por bus** y reintento de agenda; no depender de polling de 2 min. (M7)
12. **Validar y cerrar la lectura de teléfono/nota** por usuarios POS; si se confirma, mover la reserva a un modelo con reglas o filtrar el O2M. (M12)
13. **No cancelar la reserva al cancelar la orden** o pedir confirmación explícita; conservar el registro para no-show. (M9)

### P2 — pulido

14. Llevar cursos/fire/notas al carrito de Salón. (M15)
15. Mostrar estado KDS en la tarjeta y “cuenta pedida” al imprimir prefactura.
16. Unificar la fuente de verdad del chip de reserva entre tarjeta y consola. (M13)
17. Blindar la concurrencia de reservas con lock/constraint de exclusión. (M14)
18. Etiquetas/aria en el rail y contraste en ambos temas.

---

## 8. Fuentes

**Odoo (oficial y fuente 20.0):**

- Documentación Odoo 20 — Restaurant features: <https://www.odoo.com/documentation/20.0/applications/sales/point_of_sale/restaurant.html>
- Documentación Odoo 19 — Restaurant features (para comparar continuidad): <https://www.odoo.com/documentation/19.0/applications/sales/point_of_sale/restaurant.html>
- Página de producto POS Restaurant: <https://www.odoo.com/app/point-of-sale-restaurant>
- Fuente local: `reference/odoo-20.0/addons/pos_restaurant/` (`models/pos_restaurant.py`, `static/src/app/services/pos_store.js`, `screens/floor_screen/floor_plan/floor_plan.js`, `floor_plan.xml`, `models/restaurant_table.js`).

**Industria:**

- F&Bos — How to Manage Tables in a Restaurant POS: <https://fandbos.com/guides/restaurant-pos-table-management>
- DafaPOS — Restaurant POS Table Management Guide 2026: <https://dafapos.com/blog/restaurant-pos-table-management.html>
- Toast — Use Toast Tables (estados, turn time, asignación de meseros): <https://intercom.help/toast-central/en/articles/9326547-use-toast-tables>
- Toast — Manage Tables With Toast POS: <https://central.toasttab.com/s/article/New-POS-Managing-Tables>
- Toast — Transfer Items, Checks, and Payments: <https://support.toasttab.com/en/article/Transferring-Items-Checks-and-Payments>
- Square — Table Management System: <https://squareup.com/au/en/point-of-sale/restaurants/features/table-management-system>
- Square — Manage seats in your restaurant: <https://squareup.com/help/us/en/article/8583-manage-seats-in-your-restaurant>
- adatasol — Restaurant POS Floor Plan: Tables, Sections & Turn Time (límites del plano estándar de Odoo): <https://adatasol.com/restaurant-pos-floor-plan-design>

**Módulos de terceros consultados como referencia de mercado (no instalados):**

- Odoo Apps — POS Table Reservation (badges de reserva en el plano): <https://apps.odoo.com/apps/modules/20.0/pos_table_reservation_odh>
- Odoo Apps — POS Restaurant Waitlist, Reservations & Curbside: <https://apps.odoo.com/apps/modules/20.0/pos_restaurant_waitlist_codetrade>
- Odoo Apps — Restaurant KOT + Table Management (estados free/reserved/occupied/cleaning): <https://apps.odoo.com/apps/modules/20.0/restaurant_kot_codetrade>
- Odoo Apps — AAG Restaurant Management (cinco estados, waiter assignment, turn time): <https://apps.odoo.com/apps/modules/20.0/aag_restaurant_management>

**Código del proyecto revisado:**

- `extra-addons/la_recaida_pos_ops/models/reservation.py`
- `extra-addons/la_recaida_pos_ops/models/pos_order.py`
- `extra-addons/la_recaida_pos_ops/models/split_check.py`
- `extra-addons/la_recaida_pos_ops/static/src/js/floor_reservation.js`
- `extra-addons/la_recaida_pos_ops/static/src/js/guest_count.js`
- `extra-addons/la_recaida_pos_ops/static/src/js/split_screen.js`
- `extra-addons/la_recaida_branding/static/src/js/pos_shell.js`
- `extra-addons/la_recaida_branding/static/src/js/pos_sidebar.js`
- `extra-addons/la_recaida_branding/static/src/xml/pos_shell.xml`
- `extra-addons/la_recaida_pos_admin/static/src/js/admin_screen.js`
- `extra-addons/la_recaida_pos_config/models/pos_config.py`
- `docs/historico/plan-mejoras-pos.md` (3.3 reservas atómicas), `docs/pos-invariantes.md` (I7 mesa ocupada ⇔ órdenes abiertas)
