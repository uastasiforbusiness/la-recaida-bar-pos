# UI del POS: cómo organizar la operación con la carta como pantalla inicial

**Fecha:** 2026-12-10 · **Alcance:** POS Restaurante de Odoo 20 (Community, config 2 «La Recaída Bar»,
base `odoo_pos`) + capas propias `la_recaida_*`.
**Pedido:** investigar en la web cómo se organiza la funcionalidad de un POS de restaurante y
proponer una arquitectura de información para este bar, con la **carta como primera pantalla**,
**barra y para llevar como cuentas sin mesa** y el **salón reducido a sus mesas**.

**Estado (2026-12-11):** E1+E2+E3 implementadas. `default_screen = register`, presets renombrados
a Salón / Barra / Para llevar (con nombre fijo en todos los idiomas), rail con «Punto de venta»
→ carta y «Cuentas» → lista, popup de preset nativo silenciado al crear la orden y gate de tipo
bloqueante en Punto de venta (Salón abre el plano; Barra/Para llevar piden el nombre antes de
agregar productos) y guard estrecho de sentado en `floor_reservation.js`. E3: sin destino (mesa o nombre real) no se envía
ni se cobra —el nombre automático al sincronizar no cuenta— y el tipo se bloquea tras enviar a
estación (detección por `kds_sent_at` cargado al frontend + marca local), salvo override de
encargado con motivo registrado en `lr.pos.operation`. E4: badge «Enviada» en Cuentas. E5:
revertida por decisión del dueño — el menú se queda en el Salón. Con una mesa abierta, carta y
carrito ocupan toda la pantalla y el plano se oculta; se vuelve a él con «← Mesas» o al enviar la
comanda. E6: lint + suites en verde;
pendiente solo la QA manual/tour en un entorno con navegador (el contenedor no trae
`websocket-client`).

**Método:** (1) documentación oficial y guías operativas de Toast, Square for Restaurants,
Lightspeed Restaurant (K-series), TouchBistro y Clover; (2) lectura del fuente de Odoo 20 en
`reference/odoo-20.0/`; (3) consulta ORM de **solo lectura** a la config 2 para medir el estado
real. **No se ejecutó la UI ni se modificó la base.** Las conclusiones sobre lo que se ve en
pantalla son lectura de código y están marcadas como tales; lo que no se pudo verificar se dice.

---

## 0. Veredicto en una página

1. La industria no tiene una sola respuesta: **unos abren en el plano y otros en la caja**, y casi
   todos dejan **elegir la pantalla de entrada**. Lightspeed lo pone explícito en Back Office
   (*Landing screen after login*), TouchBistro tiene un interruptor para no quedarse en el plano y
   Toast separa dos modos de operación con pantallas distintas (Quick Order vs Table Service).
   «Carta primero» no es una excepción: es una configuración legítima que corresponde a la
   operación de mostrador/barra.
2. Lo que sí es común en los cinco: **una sola pantalla de venta** (categorías + productos +
   cuenta) y **una lista de cuentas abiertas** separada del plano. El tipo de pedido se elige en esa
   pantalla cuando la venta es de mostrador, y al abrir la mesa cuando es servicio a mesa. El plano
   no es donde se vende: es donde se *ubica* la cuenta.
3. Odoo 20 ya tiene las tres piezas: `pos.config.default_screen` (`tables`/`register`), presets
   (`pos.preset`: identificación, lista de precios, posición fiscal, recargo, horario) y
   `TicketScreen` con filtros por preset. No hay que inventar un modelo nuevo.
4. Hoy La Recaída abre en **Salón** (`default_screen = tables`) y el módulo «Punto de venta» del
   rail lleva a **Cuentas**, no a la carta. Una cuenta de barra tarda 4–5 toques y dos pantallas.
5. La carta vive **dentro del Salón** con un carrito lateral: hay dos rejillas de productos que
   mantener y el carrito no tiene notas, cursos ni ficha de producto.
6. El camino nativo «capturar y luego asignar mesa» **está roto por nuestro propio candado de
   unir/transferir**: `setTableFromUi` sienta un ticket con líneas llamando a `transferOrder`, que
   interceptamos sin hacer nada (ficha F1). Si no se corrige, «carta primero» deja líneas huérfanas.
7. Propuesta: **una pantalla de venta (carta) + cuatro pantallas de contexto** (Salón, Cuentas,
   Caja, Consola), con tipo de pedido visible como chips y una regla dura: **no se envía ni se
   cobra una cuenta sin destino** (mesa o nombre). El cambio de entrada es **un campo de
   configuración** y es reversible.

---

## 1. La pregunta de diseño

Un POS de restaurante resuelve tres tareas distintas y las reparte en pantallas:

| Tarea | Pregunta del usuario | Frecuencia en un bar |
|---|---|---|
| **Vender** | «¿Qué le pongo a esta cuenta?» | Muy alta (cada ronda) |
| **Ubicar** | «¿En qué mesa o pestaña está esto?» | Media (al abrir y al cerrar) |
| **Cobrar** | «¿Cuánto y cómo paga?» | Media (al final) |

La discusión «plano primero vs carta primero» es en realidad **qué tarea ocupa la pantalla de
entrada**. Un salón de servicio a mesa abre en el plano porque su primera acción del turno es
sentar; un bar de barra abre en la caja porque su primera acción es despachar. La pregunta correcta
no es «cuál es mejor», sino **cuál es la tarea más frecuente en este negocio y a quién le tocó el
turno**.

Dato operativo del bar: además del salón de 6 mesas, la operación tiene **barra y para llevar como
servicios propios**, es decir, cuentas que no nacen de una mesa. Eso inclina la balanza hacia
vender primero y ubicar después (o ubicar dentro de la misma pantalla, con los chips de tipo de
pedido).

---

## 2. Cómo organizan la operación los POS de referencia

### 2.1 Comparativa de pantallas

| POS | Pantalla al abrir | Dónde se elige el tipo de pedido | Cómo se reabre una cuenta | Cómo se llega a la carta |
|---|---|---|---|---|
| **Toast — Quick Service** | Pantalla de orden (carta + check) | *Dining options* por ítem/check; `Open Item` al lado del buscador | Lista de checks abiertos (Orders) | Es la pantalla de entrada |
| **Toast — Table Service** | Pantalla de mesas (Table Service) | Al abrir la mesa; el check muestra mesa, mesero y comensales | Plano de mesas o lista de checks | Tocar mesa |
| **Square for Restaurants** | Pantalla de venta con *fulfillment method* precargado | Al crear la venta (for here / to go / pickup / delivery) | Pestaña Orders / mesas | Es la pantalla de entrada |
| **Lightspeed K-series** | Plano de mesas **si se configura como landing**; si no, se entra desde el menú inferior | Modo de servicio (Table Service) | Plano o lista de órdenes | Tocar mesa → Table Service |
| **TouchBistro** | Plano de mesas; opción «Automatically Proceed to Order Input Screen» salta directo a la carta al elegir mesa | Al elegir mesa (comensales) | Plano | Elegir mesa |
| **Clover** | **Register** = una pantalla (pestañas, rejilla de ítems, carrito); **Dining** = plano + cuentas | En la app: Register (mostrador) o Dining (mesa) | Pestañas laterales / plano | Es la pantalla de entrada en Register |
| **Odoo 20 nativo** | `default_screen`: `tables` (plano) o `register` (carta) | Preset al crear la orden sin mesa | `TicketScreen` (Orders) con filtro por preset | Es la pantalla de entrada en `register` |
| **La Recaída hoy** | Salón (plano en tarjetas) | Preset en un popup al crear orden sin mesa | «Punto de venta» → lista de cuentas | Salón → mesa, o Salón → Nueva orden |

### 2.2 Lo que comparten los cinco

1. **La carta y la cuenta comparten pantalla.** Categorías/productos a un lado, líneas y total al
   otro, sin navegación entre medias. Toast llama a esto el *order screen*; la documentación de un
   revendedor describe Clover Register como «pestañas a un lado, ítems en una rejilla, el carrito a
   la derecha».
2. **El tipo de pedido es un dato de la cuenta, no del ítem ni del menú.** Square: el *fulfillment
   method* «aparece en recibos, en los tickets de cocina y KDS, en el historial de ventas y en los
   reportes». Toast: la *dining option* viaja con el ítem y el check.
3. **Las cuentas abiertas son una lista, no un plano.** El plano sirve para mesas; las pestañas de
   barra y los pedidos para llevar viven en una lista con búsqueda (Toast «Orders», Square «Orders»,
   Clover «tabs down the side»).
4. **Enviar y esperar son acciones separadas.** Toast: **Send / Stay / Hold**. Enviar manda a
   cocina/barra; Stay manda y te deja en la pantalla; Hold retiene. No se confunde con cobrar.
5. **La pantalla de entrada se configura.** Lightspeed: «To set the Floor plan screen as your
   default landing page…»; TouchBistro: interruptor para permanecer en el plano o saltar a la
   carta. La decisión es del negocio, no del software.

### 2.3 Lo que cambia entre ellos y por qué

- **Servicio a mesa** (Toast Table Service, Lightspeed, TouchBistro, Clover Dining) pone el plano
  primero porque la mesa es la unidad de trabajo y el mesero necesita ver ocupación y tiempos.
- **Mostrador/barra** (Toast Quick, Clover Register, Square) pone la venta primero porque la mesa
  no existe: hay una pestaña, un nombre y una fila.
- **El híbrido** (Clover) lo resuelve con **dos apps sobre el mismo catálogo**: Register para
  mostrador, Dining para mesa. Odoo lo resuelve con un **campo** (`default_screen`) y con presets.

Conclusión para La Recaída: no hay que elegir «un POS de mesa» o «un POS de mostrador». Hay que
elegir **la tarea de entrada** (vender) y dejar el Salón como pantalla de contexto, exactamente lo
que hacen los modos de mostrador de la industria.

### 2.4 Evidencia textual (citas cortas)

- Toast, *Manage Orders With Toast POS*: los ítems se agrupan por menús/grupos; el check muestra
  mesa, nombre de pestaña, mesero, recargo, división, descuento y comensales; **Send, Stay y Hold**
  controlan cuándo llega el ítem a cocina o barra. La pantalla **Table Order** «se enfoca en las
  acciones de mesa» y difiere de Quick Order sobre todo en el detalle del check.
- Square, *Create and manage order fulfillment methods*: al crear una venta «seleccionarás un
  método de cumplimiento precargado (delivery, for here, pick up, to go)» y ese método aparece en
  recibos, tickets de cocina, KDS, historial y reportes.
- Lightspeed, *Understanding the Floor Plan screen*: el plano «muestra las mesas… disponibles u
  ocupadas, los empleados que atienden y el estado de cada orden»; para usarlo como pantalla de
  entrada se configura en Back Office → *Order settings* → **Landing screen after login**.
- TouchBistro, *Advanced Settings*: *Order Input* → **Automatically Proceed to Order Input
  Screen**: «Toggle off if you wish TouchBistro to remain on the floor plan screen after choosing
  the table's party size».
- Dev.Pro, *Designing a POS system: 10 UX tactics*: simplificar hasta el extremo, seguir el proceso
  paso a paso del empleado y usar consistencia para bajar la carga cognitiva. Es la justificación
  de que la pantalla de venta no cambie de estructura entre barra, mesa y para llevar.

> Nota de honestidad: la comparación Clover *Register vs Dining* proviene de documentación de un
> revendedor, no de Clover. Se usa solo como ilustración del patrón «dos apps, mismo catálogo»; la
> página oficial de Clover confirma el plan *Table Service* con plano y pedidos desde la mesa.

---

## 3. El tipo de pedido es el eje que ordena la UI

Los cinco productos modelan lo mismo con nombres distintos. La regla que se repite:

> **El tipo de pedido decide tres cosas: qué identificación se pide, a dónde se imprime/enruta y
> cómo se reporta.** Si no decide las tres, es decoración.

| Consecuencia | Toast (dining option) | Square (fulfillment) | Odoo 20 (preset) |
|---|---|---|---|
| Identificación | Nombre de pestaña / mesa | Nombre del cliente o número | `identification`: `none` / `name` / `address` |
| Enrutado e impresión | Ticket de cocina/barra con la opción | Ticket y KDS agrupados por método | `pos.order.preset_id` visible en ticket y carga al POS |
| Dinero | Recargo de servicio, propina | Impuestos y recibos | `pricelist_id`, `fiscal_position_id`, `service_fee_*` |
| Reporte | Ventas por dining option | Reportes y CSVs | Filtro por preset, `preset_id` en la orden |

**Traducción a La Recaída (ya existe, verificado en la config 2):**

| Preset | Identificación | Qué significa | ¿Ocupa mesa? |
|---|---|---|---|
| `Dine In` → renombrar **Salón** | `none` | Cuenta de mesa | Sí, al asignar mesa |
| `Barra` | `name` | Pestaña de barra | No |
| `Takeout` → renombrar **Para llevar** | `name` | Pedido para recoger | No |

Tres presets, un piso (`Salón Principal`, 6 mesas) y `use_presets = True` es exactamente el modelo
correcto. Lo que falta no es modelo: es **que la UI lo haga evidente y no pregunte de más**.

---

## 4. Qué permite Odoo 20 (verificado en el fuente)

### 4.1 Pantalla de entrada

- `pos.config.default_screen` es una selección de **dos valores**: `tables` (default) y `register`
  — `pos_restaurant/models/pos_config.py:11`.
- Con `tables`, `defaultPage` devuelve `FloorScreen`; con `register`, cae al `defaultPage` del core:
  `ProductScreen` con la orden abierta — `pos_restaurant/.../services/pos_store.js:42-49`,
  `point_of_sale/.../services/pos_store.js:400-407`.
- `default_screen` **no está** en `_get_forbidden_change_fields` (solo `module_pos_restaurant`,
  `active` y, por `pos_restaurant`, `floor_ids`) — `point_of_sale/models/pos_config.py:923-925` y
  `pos_restaurant/models/pos_config.py:17-20`. Se puede cambiar **con sesión abierta**; aplica al
  recargar el POS.

### 4.2 Qué es una «orden abierta» sin mesa

- `openOrder` en restaurante devuelve la orden `draft` que sea *direct sale* o crea una nueva —
  `pos_restaurant/.../pos_store.js:32-39`.
- *Direct sale* = restaurante + **sin mesa** + `draft` + no reembolso + **sin nombre flotante** —
  `pos_restaurant/.../models/pos_order.js:73-86`.
- Al sincronizar, una orden sin mesa y sin nombre **recibe nombre automático** (el
  `tracking_number`) — `pos_restaurant/.../pos_store.js:74-82`. Por eso una cuenta capturada y
  enviada sin destino deja de ser «venta directa» y aparece como pestaña con nombre opaco.

### 4.3 Presets

- Campos: `identification`, `pricelist_id`, `fiscal_position_id`, `is_return`, `color`,
  `service_fee_*`, `use_timing` — `point_of_sale/models/pos_preset.py:13-48`.
- Al crear una orden: si `use_presets` y la orden no trae preset, se aplica
  `selectPreset(default_preset_id, order, shouldSelectPreset(order))` —
  `point_of_sale/.../services/pos_store.js:1636-1638`.
- `shouldSelectPreset` = *direct sale* **y más de un preset disponible** —
  `pos_restaurant/.../pos_store.js:71-73`. Con 3 presets, **cada orden sin mesa abre el popup
  «Select preset»**.
- Con `identification = name` y sin nombre, se abre el diálogo de nombre —
  `pos_restaurant/.../pos_store.js:633-646`.
- `order.setPreset()` aplica lista de precios, posición fiscal y el preset —
  `point_of_sale/.../models/pos_order.js:208-216`.

### 4.4 Asignar mesa después de capturar (nativo)

- Con una orden *direct sale*, el teclado de la pantalla de venta ofrece **Set Table** y **Set Tab**
  — `pos_restaurant/.../actionpad_widget.xml:64-78`.
- **Set Table** entra en modo mesa: se teclea el número y **Assign** llama a `searchOrder` →
  `setTableFromUi` — `pos_restaurant/.../screens/product_screen/product_screen.js:62-76`.
- `setTableFromUi`, si la orden actual es *direct sale* **con líneas**, delega en
  `transferOrder` — `pos_restaurant/.../pos_store.js:666-673`.
- `prepareOrderTransfer` **no fusiona** cuando la mesa destino está libre: solo reasigna
  `order.table_id` — `pos_restaurant/.../pos_store.js:833-849`. Si la mesa destino ya tiene
  cuentas, sí hay fusión.

### 4.5 Cuentas abiertas

- `TicketScreen` en restaurante muestra la etiqueta de mesa y busca por número de mesa —
  `pos_restaurant/.../ticket_screen/{ticket_screen.js,ticket_screen.xml}`.
- Con más de un preset muestra **chips de filtro por preset** (3 visibles + «More») y el badge de
  color del preset en cada fila — `point_of_sale/.../ticket_screen.xml:8-40` y `:69-70`.
- «New Order» en esa pantalla crea la orden **con el preset seleccionado** —
  `point_of_sale/.../ticket_screen.js:863-869`.
- En restaurante las pestañas nativas (`OrderTabs`) se ocultan; la orden actual se muestra como
  badge — `pos_restaurant/.../components/navbar/{navbar.js,navbar.xml}`.

### 4.6 Lo que Odoo 20 **no** tiene

- No hay campo «tipo de pedido» en `pos.order`: el tipo es `preset_id`. Agregar `lr_order_type`
  (como proponía `docs/modulo-estandar-pos.md` §6) **duplicaría la fuente de verdad**.
- No hay pantalla de «pestañas abiertas» pensada para barra: `TicketScreen` es la lista de órdenes
  y sirve, pero no distingue «pestaña abierta hace 40 min» de «orden de mesa».
- No hay bloqueo nativo de «cuenta sin destino»: se puede enviar y cobrar una orden sin mesa ni
  nombre (queda con nombre automático al sincronizar).

---

## 5. Cómo está hoy La Recaída (medido, no supuesto)

Config 2 leída por ORM (solo lectura): `module_pos_restaurant = True`, **`default_screen =
tables`**, `use_presets = True`, `default_preset = Dine In`, disponibles `Dine In`, `Takeout`,
`Barra`; pisos: `Salón Principal`.

| # | Hallazgo | Evidencia | Impacto |
|---|---|---|---|
| **F1** | ~~**«Capturar y asignar mesa» está roto.**~~ **Resuelto el 2026-12-11:** el bloqueo de unir/transferir se retiró, así que *Set Table* con líneas usa el `transferOrder` nativo | `la_recaida_pos_ops/.../floor_reservation.js` + `pos_restaurant/.../pos_store.js:666-673` | — |
| **F2** | Entrada en Salón; barra y para llevar obligan a pasar por el plano | `default_screen = tables`; rail `mesas` (`pos_sidebar.js:35`) | **Alta.** 2 pantallas y 4–5 toques para la primera cuenta de barra |
| **F3** | El módulo «Punto de venta» del rail abre **Cuentas** (`TicketScreen`), no la carta | `pos_sidebar.js:132` | **Media.** La etiqueta no coincide con el destino; la carta queda escondida |
| **F4** | La cabecera de la orden asume «Barra» para cualquier cuenta sin mesa | `pos_sidebar.js` (`tableName()`: `table ? 'Mesa N' : 'Barra'`) | **Media.** Barra y para llevar se ven idénticos |
| **F5** | Con 3 presets, **toda** orden sin mesa abre el popup «Select preset» | `shouldSelectPreset` (`pos_store.js:71-73`) | **Media.** Bloquea una entrada «carta primero» limpia |
| **F6** | La carta vive dos veces: rejilla propia en Salón (`LrSalonMenu`) y `ProductScreen` nativa | `pos_shell.xml:304-312`; `pos_sidebar.js` (`LrSalonMenu`, `LrSalonCart`) | **Media.** Doble mantenimiento y carrito sin notas, cursos ni ficha |
| **F7** | Nada impide enviar/cobrar una cuenta **sin destino**; al sincronizar toma nombre automático | `preSyncAllOrders` (`pos_store.js:74-82`) | **Baja–Media.** Pestañas fantasma, atribución y cobro sin mesa |
| **F8** | Los presets se llaman en inglés (`Dine In`, `Takeout`) en una UI en español | config 2 | **Baja.** Fricción de lectura y reportes |
| **F9** | `default_screen` se puede cambiar con sesión abierta; `floor_ids` no | `pos_config.py:923-925`, `pos_restaurant/models/pos_config.py:17-20` | Info. El cambio de entrada es de bajo riesgo y reversible |

**Lo que ya está bien y no se toca:** presets con identificación por nombre, piso único, órdenes
flotantes simultáneas, filtros por preset en `TicketScreen`, guard de cobro por rol, KDS y split.

---

## 6. Propuesta de arquitectura de información

### 6.1 Dos principios

- **P1 — La carta es la pantalla de venta; el Salón es una pantalla de contexto.** Se vende en un
  solo lugar, sin importar si la cuenta termina en mesa, barra o para llevar.
- **P2 — Una cuenta activa a la vez.** Las demás viven en **Cuentas**. Esto evita el error clásico
  de capturar en la pestaña equivocada y mantiene la pantalla de venta idéntica para todos los tipos.

### 6.2 Mapa de pantallas

```mermaid
flowchart LR
  V[Punto de venta<br/>carta + cuenta activa] -->|chips de tipo| V
  V -->|Salón: asignar mesa| S[Salón<br/>plano por tarjetas]
  V -->|Cuentas| C[Cuentas<br/>pestañas abiertas]
  V -->|Cobrar| P[Caja<br/>pago, propina, cambio]
  S -->|abrir cuenta| V
  C -->|abrir pestaña| V
  P -->|cerrada| V
  A[Consola de encargado] -.-> S
  A -.-> V
```

Regla de navegación: **toda ruta vuelve a la carta** después de cobrar, asignar o abrir una
pestaña. El Salón y Cuentas son «vistas de búsqueda», nunca el punto de partida del turno.

### 6.3 Anatomía de la pantalla de venta

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ La Recaída   Punto de venta   [Salón][Barra][Para llevar]   Mesa 4 · "Ana"    │
│                                                Cuentas  Salón  Caja  PIN     │
├────────────┬─────────────────────────────────────────────────┬───────────────┤
│ Cervezas   │  ⌕ buscar                        Menú: Cena      │  CUENTA       │
│ Medios     │  ┌──────┐┌──────┐┌──────┐┌──────┐┌──────┐        │  Barra · Ana  │
│ Litros     │  │ 95   ││ 55   ││ 45   ││ 60   ││ 70   │        │  2 Chelada 190│
│ Alimentos  │  └──────┘└──────┘└──────┘└──────┘└──────┘        │  1 Papas   85 │
│ ...        │  ┌──────┐┌──────┐┌──────┐                        │  ───────────  │
│            │  │ 85   ││ 260  ││ 120  │                        │  Total   275  │
│            │  └──────┘└──────┘└──────┘                        │ [Enviar]      │
│            │                                                  │ [Cobrar]      │
└────────────┴─────────────────────────────────────────────────┴───────────────┘
```

Zonas y por qué:

| Zona | Contenido | Regla |
|---|---|---|
| **Cabecera** | Tipo (chips), destino (mesa o nombre), operador | El destino es el dato más importante: va primero y en grande |
| **Rail de categorías** | Categorías del menú vigente | Vertical, desplazable, objetivo ≥ 48 px |
| **Rejilla** | Productos con precio final (IVA incluido) y estado 86 | Toque = agregar; toque largo = ficha/notas |
| **Cuenta** | Líneas, cantidades, notas, subtotal, propina, total | Fija; nunca se tapa con la rejilla |
| **Acciones** | Enviar, Cobrar | Siempre visibles; deshabilitadas con motivo explícito |

### 6.4 Estados de la cuenta y habilitación

| Estado | Qué se ve | Enviar | Cobrar | Tipo |
|---|---|---|---|---|
| **Vacía** (entrada) | Carta + cuenta vacía, destino «Sin asignar» | No | No | Editable |
| **Capturando** | Líneas con destino o sin él | Solo con destino | Solo con destino | Editable si no se ha enviado |
| **Enviada** | Marca «enviada» por línea/estación | Solo deltas | Sí | Bloqueado |
| **Por cobrar** | Total, propina | — | Sí | Bloqueado |
| **Pagada** | Recibo/cambio | — | — | Bloqueado |

**Regla dura (propuesta):** *sin destino no hay envío ni cobro*. El botón se deshabilita y muestra
«Falta mesa o nombre», con acceso directo a los chips. Esto cierra F7 y hace explícita la
atribución (I17) sin agregar un paso nuevo: el destino se elige una vez.

### 6.5 Chips de tipo de pedido

- Tres chips: **Salón** (default), **Barra**, **Para llevar**.
- **Salón** no pide nada; el destino se resuelve con «Asignar mesa» (número o plano).
- **Barra** y **Para llevar** piden **nombre** (teclado numérico o texto; el número de ticket sirve).
- Cambiar de tipo **limpia el nombre** y se permite **solo antes de enviar**; después, un encargado
  con motivo (auditlog). Evita re-etiquetar cuentas ya preparadas.
- El chip activo se refleja en **Cuentas** (badge de color del preset, ya nativo) y en el ticket.

### 6.6 Cuentas abiertas

- Es `TicketScreen` (**no** una pantalla nueva) con: filtros por preset (nativos), búsqueda por
  nombre/mesa/referencia, orden por hora y total visible.
- **Reabrir** una pestaña = un toque sobre la fila → vuelve a la carta con esa cuenta activa.
- Estados visibles: `abierta`, `enviada` (si tiene comandas), `con propina`, `esperando pago`.
- Acción «Nueva cuenta» respeta el filtro activo (nativo: crea con el preset seleccionado).

### 6.7 Qué queda en Salón

- Tarjetas con estado, tiempo, total, comensales y cuentas (ya existe).
- Reservas del día (ya existe).
- **Sentar** (abrir mesa con comensales) y **asignar** una cuenta capturada a una mesa libre.
- **Deja de vender**: la rejilla `LrSalonMenu` se retira o queda como acceso de solo lectura. El
  carrito lateral se conserva como **resumen + Enviar** mientras dure la transición (decisión D-UI3).

### 6.8 Caja

Sin cambios de estructura: pago mixto, propina separada, cambio, ticket. Sí cambia el **regreso**:
al cerrar, vuelve a la carta con cuenta nueva (no al plano).

### 6.9 Vacíos y errores que la pantalla debe decir

| Situación | Mensaje / comportamiento |
|---|---|
| Sin categorías | «El menú vigente no tiene categorías» (no una rejilla vacía) |
| Producto 86 | Tarjeta atenuada + «Agotado», no se agrega |
| Sin destino | «Falta mesa o nombre» junto a Enviar/Cobrar |
| Mesa ocupada al asignar | «La mesa 4 ya tiene una cuenta abierta» (sin fusionar) |
| Sin sesión | Pantalla de apertura de caja, no la carta |
| Sin red | Banner + la cuenta sigue capturándose (offline nativo) |

---

## 7. Flujos canónicos y costo en toques

| Flujo | Hoy | Propuesto |
|---|---|---|
| **Primera pestaña de barra** | Salón → Nueva orden → popup «Select preset» → Barra → nombre → producto = **4–5 toques, 2 pantallas** | Barra → nombre → producto = **3 toques, 0 cambios de pantalla** |
| **Reabrir pestaña de barra** | Salón → Punto de venta → buscar → abrir = **4** | Cuentas → filtro Barra → toque = **2–3** |
| **Mesa: sentar y pedir** | Salón → mesa → comensales → carta en carrito = **3–4** | Salón → mesa → comensales → (vuelve a carta con la mesa activa) = **3–4** |
| **Cuenta capturada y luego sentada** | Roto (F1) | Carta → productos → «Asignar mesa» → número = **2** |
| **Cobrar una mesa** | Salón → mesa → Cobrar = **3** | Cuentas → Mesa 4 → Cobrar = **3** (o 1 si es la cuenta activa) |
| **Para llevar** | Salón → Nueva orden → popup → Takeout → nombre → producto = **4–5** | Para llevar → nombre → producto = **3** |

Lo que se gana no es solo un toque menos: **se elimina el cambio de pantalla y la dependencia del
plano** para la venta más frecuente del bar. La primera pestaña no baja mucho en toques; la segunda
en adelante sí (una sola pantalla y una lista con filtro).

---

## 8. Correspondencia con el código (cambio mínimo)

| # | Cambio | Archivo | Tipo |
|---|---|---|---|
| 1 | `default_screen = 'register'` en la config 2 | `pos.config` (panel de configuración o script idempotente) | **Config, reversible** |
| 2 | Silenciar el popup de preset: `shouldSelectPreset() → false` (el preset manual sigue disponible) | `la_recaida_branding/static/src/js/` | Frontend |
| 3 | Rail: «Punto de venta» → `ProductScreen`; «Cuentas» → `TicketScreen`; conservar «Salón» | `pos_sidebar.js` (`go()`, `activeModule()`) | Frontend |
| 4 | Cabecera con chips de tipo + destino real (sin el «Barra» fijo) | `pos_sidebar.js` (`LrOrderHeader`), `pos_shell.xml` | Frontend |
| 5 | Candado de transferencia **estrecho**: permitir solo sentar una cuenta **sin mesa** en una mesa **libre**; seguir bloqueando mesa→mesa y fusión | `la_recaida_pos_ops/static/src/js/floor_reservation.js` | Guard + test |
| 6 | Regla «sin destino no se envía ni se cobra» | `LrOrderHeader` (Enviar) y guard de `pay()` | Frontend |
| 7 | Renombrar presets: `Salón`, `Barra`, `Para llevar` | `pos.preset` (datos) | Datos |
| 8 | Retirar la rejilla de productos duplicada del Salón (fase 5) | `pos_sidebar.js` (`LrSalonMenu`), `pos_shell.xml` | Frontend |

Riesgo técnico a vigilar en 5: `prepareOrderTransfer` **fusiona** si la mesa destino tiene órdenes.
El guard debe comprobar `!source.table_id` **y** `!tableHasOrders(destinationTable)`; en cualquier
otro caso, aviso y `return false`. Es la traducción exacta de I7 al nuevo flujo: la deuda no se
mueve entre mesas, pero una cuenta **que nunca tuvo mesa** sí puede sentarse.

---

## 9. Invariantes y riesgos

| Invariante | Cómo lo toca la propuesta | Verificación |
|---|---|---|
| **I1** precio final = IVA incluido | Los chips no tocan precios; la ficha y la rejilla muestran precio final | Tour: agregar producto y comparar con carta |
| **I2** IVA incluido en config | El preset no cambia `iface_tax_included`; los tres presets usan la misma config fiscal | Introspección de config tras cambiar tipo |
| **I3** pagos y cambio | La caja no cambia; solo cambia el regreso a la carta | Tour de pago mixto |
| **I5** propina no gravada | Sin cambios | Test existente |
| **I7** mesa ocupada ⇔ órdenes abiertas | Sentar una cuenta **sin mesa** en mesa libre no mueve deuda; fusionar sigue prohibido | SQL de I7 + test del guard |
| **I8** sin líneas huérfanas | F1 es exactamente este riesgo | Test: capturar → asignar mesa → líneas intactas |
| **I9** navegación sin pérdida de líneas | Núcleo de la propuesta | Tour JS completo |
| **I13** pago ≠ entrega | «Cobrar» no marca servido | Test KDS existente |
| **I14** envío idempotente | «Enviar» sigue enviando solo deltas | Test de doble envío |
| **I15** impresora caída no bloquea | «Enviar» no espera al socket | Test de impresora caída |
| **I17** atribución por empleado | El destino explícito refuerza la atribución | SQL de órdenes pagadas sin empleado |

| Riesgo | Impacto | Mitigación |
|---|---|---|
| Cuenta sin destino que se sincroniza y toma nombre automático | Pestañas fantasma | Regla «sin destino no hay envío» + nombre visible y editable |
| Chips de tipo cambiados después de enviar | Comanda en estación equivocada | Bloqueo tras envío; cambio solo con encargado y motivo |
| Retirar la rejilla del Salón antes de tiempo | El mesero pierde su flujo actual | Fase 5, con el carrito como resumen y tour de regresión |
| `default_screen = register` en una terminal de mesa | El mesero debe entrar a Salón a mano | El rail deja «Salón» a un toque; evaluar por terminal (hoy hay una sola config) |
| Popup de preset silenciado por error con otro preset | Tipo equivocado en la cuenta | Badge visible + chips + test de preset por defecto |

---

## 10. Plan por etapas

| Etapa | Contenido | Tamaño | Criterio de cierre |
|---|---|---|---|
| **E1** | Cambio de entrada (`default_screen`), popup de preset silenciado, rail (`Punto de venta` → carta, `Cuentas` → lista), presets en español | S | El POS abre en la carta con cuenta vacía; crear pestaña de barra en ≤ 3 toques; sin popup al entrar |
| **E2** | Guard estrecho de sentado + «Asignar mesa» funcionando desde la carta | S–M | Capturar 2 productos → asignar mesa libre → las líneas llegan a la mesa (I8/I9); mesa ocupada y mesa→mesa siguen bloqueadas |
| **E3** | Chips de tipo + destino en cabecera + regla «sin destino no se envía ni se cobra» + bloqueo tras envío | M | No se puede enviar/cobrar sin destino; cambiar tipo tras envío exige encargado |
| **E4** | Cuentas: filtros por preset, orden por hora, badge de enviada, reapertura en un toque | S–M | Reabrir pestaña en ≤ 3 toques; se distingue barra / para llevar / mesa |
| **E5** | Retirar la rejilla duplicada del Salón; carrito como resumen + Enviar | M | Salón sin venta; el mesero completa el flujo con carta + Salón sin perder líneas |
| **E6** | QA e invariantes: tour completo, roles (comandero/cajero), offline, rollback | S | `ruff`/`ty`/`oxlint`, tests del módulo, I1/I3/I7/I8/I9/I14/I17 verificados |

**Rollback de E1:** devolver `default_screen = 'tables'` en la config. No hay migración de datos ni
cambio de modelo. E2 en adelante sí requiere revisión de código.

### Decisiones abiertas (para el dueño)

| # | Decisión | Recomendación |
|---|---|---|
| **D-UI1** | ¿Tipo por defecto distinto por terminal? (barra vs tablet de mesero) | Hoy hay una sola config: usar «último tipo usado» por dispositivo; si se abre una segunda config, `default_preset_id` por config |
| **D-UI2** | ¿Se permite cobrar sin destino (venta anónima)? | No: barra y para llevar siempre con nombre; es lo que evita pestañas fantasma |
| **D-UI3** | ¿El Salón deja de vender? | Sí, pero en fase 5 y con el carrito como resumen durante la transición |
| **D-UI4** | ¿El comandero ve los chips o solo el cajero? | Todos: el tipo es dato de la cuenta, no permiso |
| **D-UI5** | ¿«Para llevar» pide teléfono? | Solo si se toma pedido por teléfono; hoy el preset es `identification = name` |

### Decisión del dueño: un solo módulo (2026-12-11)

- **Punto de venta es el módulo de referencia.** La carta nativa manda: notas, cursos, combos,
  descuentos y reembolsos se conservan.
- **El gate de tipo (Salón / Barra / Para llevar) se queda como está**: pantalla completa,
  bloqueante, antes de tocar la carta. Salón abre el plano; Barra y Para llevar piden el nombre.
- **Fusión hecha (2026-12-11):** el rail tiene una sola entrada de venta, «Punto de venta». El
  Salón es una vista interna: se abre desde el gate al elegir Salón o con el botón «Mesas» de la
  cabecera, y la vuelta es «← Mesas» o enviar la comanda. Se retiró el módulo `mesas`, su icono y
  el mapeo de pantallas del rail.
- **El PIN gobierna el cobro**: `pos_hr` identifica al empleado y `la_recaida_employees` le da rol
  y capacidades (`lr_can_pay`). Poner el PIN de un cajero habilita «Cobrar»; un comandero no lo ve.
  **Implementado:** con permiso, la cabecera muestra «Cobrar · total» y el botón nativo queda
  disponible; sin permiso, los botones nativos de cobro se ocultan (`body.lr-no-pay`) y aparece
  «Cobrar con PIN», que pide el PIN de un cajero, cambia la sesión a ese empleado y entra al cobro.

---

## 11. Fuentes

**Industria (consultadas 2026-12-10):**

- Toast, *Manage Orders With Toast POS*: <https://support.toasttab.com/en/article/New-POS-Experience-Ordering-Screens>
- Toast, *Manage Tables With Toast POS*: <https://support.toasttab.com/en/article/New-POS-Managing-Tables>
- Square, *Create and manage order fulfillment methods*: <https://squareup.com/help/us/en/article/8627-create-and-manage-order-fulfillment-methods-for-your-point-of-sale>
- Square, *Restaurant POS*: <https://squareup.com/us/en/point-of-sale/restaurants>
- Lightspeed, *Understanding the Floor Plan screen*: <https://k-series-support.lightspeedhq.com/hc/en-us/articles/360050328494-Understanding-the-Floor-Plan-screen>
- TouchBistro, *Advanced Settings* (Order Input): <https://help.touchbistro.com/s/article/advanced-settings>
- Clover, *Restaurant POS / Table Service*: <https://www.clover.com/ca/pos-solutions/restaurant>
- Clover *Dining vs Register* (fuente secundaria, revendedor): <https://cloud9payments.com/resources/docs/clover/dining-vs-register/>
- Dev.Pro, *Designing a POS system: 10 UX tactics*: <https://dev.pro/insights/designing-a-pos-system-ten-user-experience-tactics-that-improve-usability/>

**Odoo 20 (fuente local, `reference/odoo-20.0/`):**

- `addons/pos_restaurant/models/pos_config.py` (`default_screen`, `_get_forbidden_change_fields`).
- `addons/pos_restaurant/static/src/app/services/pos_store.js` (`openOrder`, `defaultPage`,
  `shouldSelectPreset`, `preSyncAllOrders`, `setTableFromUi`, `prepareOrderTransfer`,
  `handleSelectNamePreset`, `showDefault`).
- `addons/pos_restaurant/static/src/app/models/pos_order.js` (`isDirectSale`,
  `floating_order_name`).
- `addons/pos_restaurant/static/src/app/screens/product_screen/actionpad_widget/actionpad_widget.xml`
  y `.../product_screen/product_screen.js` (Set Table / Set Tab / Assign).
- `addons/pos_restaurant/static/src/app/components/navbar/{navbar.js,navbar.xml}`.
- `addons/point_of_sale/static/src/app/services/pos_store.js` (`defaultPage`, `createNewOrder`,
  `selectPreset`, `syncAllOrders`).
- `addons/point_of_sale/models/pos_preset.py` y `.../models/pos_config.py`
  (`_get_forbidden_change_fields`).
- `addons/point_of_sale/static/src/app/screens/ticket_screen/{ticket_screen.js,ticket_screen.xml}`
  (filtros por preset, «New Order» con preset).

**Proyecto:**

- `docs/modulo-estandar-pos.md` (modelo operativo y matriz de funcionalidades).
- `docs/historico/plan-frontend-pos.md` (rail y pantallas propias).
- `docs/investigacion-gestion-mesas.md` (plano, reservas, decisión de unir/transferir reabierta).
- `docs/pos-invariantes.md` (I1–I20).
- `extra-addons/la_recaida_branding/static/src/js/pos_sidebar.js`, `.../xml/pos_shell.xml`.
- `extra-addons/la_recaida_pos_ops/static/src/js/floor_reservation.js`.
- Config 2 medida por ORM de solo lectura (presets, piso y `default_screen`).
