# Módulo estándar de POS restaurante — consolidación

> **Snapshot 2026-12-14 (commit base `c856e96`).** Describe la consolidación previa a la
> separación modular; no es la arquitectura objetivo. Ver `docs/arquitectura-actual.md`.

Fecha: 2026-12-10
Alcance: `extra-addons/la_recaida_*`, POS Odoo 20, config 2, base `odoo_pos`
Referencias analizadas (GitHub, datos al 2026-12-10):

| # | Repo | Rol | Datos | Licencia |
|---|---|---|---|---|
| R1 | `alphabitech/erpnext-restaurant` | App Frappe/ERPNext | 209 ★, push ene-2026, 16 issues | GPL-3.0 |
| R2 | `ury-erp/pos` + `ury-erp/ury` | Apps Frappe/ERPNext | 106 ★ / 380 ★, push jul/oct-2026, uso en 10+ sucursales | AGPL-3.0 |
| R3 | `simurech/libre-bite` | Plugin WooCommerce | 0 ★, push dic-2026, v4.3.3 estable | GPL-2.0-or-later |

Este documento **no propone copiar código** (R1 y R2 son GPL/AGPL y otro stack; R3 es GPL y PHP).
Consolida **diseño de producto**: qué funcionalidad se adopta, cómo se comporta la UI y dónde
vive cada pieza en los módulos propios.

---

## 0. Resumen ejecutivo

1. El "módulo estándar" es un **núcleo delgado + toggles**: un solo punto de instalación
   (`la_recaida_pos_standard`) que activa y configura capacidades ya implementadas o nuevas,
   sin convertirse en un módulo dios que reescriba `branding`, `kds` o `pos_admin`.
2. Se adopta de **R1**: enrutado de comanda por sala y mesa (no solo por categoría), menús como
   entidad, reservas con bloqueo y receta/BOM para costeo.
3. Se adopta de **R2**: la pantalla única de toma de pedido, la mesa como tarjeta con estado y
   tiempo, y el ciclo de vida del KOT (nueva / modificada / cancelada parcial / cancelada).
4. Se adopta de **R3**: el tablero Kanban configurable, las pestañas abiertas con aviso de
   duplicado y el "se fue sin pagar", el display de recogida para TV y los toggles de módulo.
5. La UI se resuelve con **un** sistema: el design system existente (`tokens.css` + Stitch),
   con las cinco pantallas canónicas y reglas táctiles únicas. No se importa UI de terceros.
6. Unir mesas y transferir cuentas se **reabrieron el 2026-12-11** con el flujo nativo, sin romper
   I7: la mesa origen solo queda libre cuando no tiene órdenes abiertas.

---

## 1. Qué significa "estándar" en este repo

### 1.1 Regla de arquitectura

El estándar **no reimplementa** lo que ya funciona. Se compone así:

```mermaid
flowchart TD
  S[la_recaida_pos_standard<br/>activación + valores por defecto] --> B[branding: shell de venta]
  S --> K[kds: tablero + impresión]
  S --> C[pos_config: configuración]
  S --> O[pos_ops: mesas, reservas, cuentas]
  S --> E[employees: PIN y personal]
  S --> A[pos_admin: consola de encargado]
```

`la_recaida_pos_standard` solo contiene:

- `__manifest__.py` que depende de los seis módulos y los ordena;
- un modelo de ajustes (`lr.pos.standard`) con los toggles de §1.2;
- `data/` con los valores por defecto del bar (estaciones, tipos de pedido, impresoras);
- `hooks.py` idempotente que no crea duplicados al reinstalar.

**Por qué así:** un módulo único de 5.000 líneas rompe I18 (todo cambio propio en
`la_recaida_*`) en la práctica, impide desactivar KDS o el personal, y obliga a duplicar
modelos que ya existen. El núcleo delgado da el mismo resultado de instalación ("un módulo que
enciendo") sin mover código probado en producción.

### 1.2 Toggles del estándar (tomado de R3)

R3 carga sus áreas funcionales solo si están activas. Se replica:

| Toggle | Por defecto | Efecto si se apaga | Estado |
|---|---|---|---|
| `kds_enabled` | sí | Sin tablero ni envío a estación; el cobro sigue funcionando | fase 1, aplicado |
| `reservations` | sí | El POS rechaza crear reservas; las existentes se conservan | fase 1, aplicado |
| `split_bill` | sí | Sin división de cuenta (nunca se oculta el cobro) | fase 1, aplicado |
| `tips` | sí | Sin producto de propina | fase 1, aplicado |
| `inventory_86` | sí | Sin 86 automático por stock | fase 1, aplicado |
| `theme` | `dark` | — | fase 1, aplicado |
| `guest_count` | sí | Sin número de comensales por cuenta | fase 2 |
| `kds_audio_alert` | sí | Sin sonido de comanda nueva | fase 5 |
| `pickup_display` | no | Sin pantalla de TV para recoger | fase 5 |
| `manager_console` | sí | Sin consola de encargado | pendiente |

Los seis de fase 1 ya existen en `extra-addons/la_recaida_pos_standard`; los demás no se
 declaran hasta que su fase les dé efecto real, para no tener toggles decorativos.

Un toggle **no puede** violar un invariante: apagar `split_bill` quita la acción, no cambia I4.

---

## 2. Matriz de funcionalidades

Leyenda: **R1/R2/R3** = referencia de origen · **tuyo** = ya existe en `la_recaida_*` ·
Prioridad **P0** (núcleo del estándar), **P1** (siguiente), **P2** (opcional).

### 2.1 Salón y mesas

| Capacidad | Origen | Estado | Decisión | P |
|---|---|---|---|---|
| Plano con formas y arrastrar/redimensionar mesas | R2, R3 | parcial (vista de mesas) | Añadir editor visual solo si el salón cambia seguido; no es requisito del estándar | P1 |
| Mesa como tarjeta con estado por color | R2, R3 | tuyo (`lr_floor_state`) | Adoptar la semántica de R3: libre / reservada / pedida (con tiempo) / servida sin pagar | P0 |
| Tiempo de mesa y aviso de "atención" por demora | R2 | no | Adoptar: reloj desde la primera comanda + umbral configurable (`lr_table_attention_min`) | P0 |
| Número de comensales | R2 | tuyo (`guest_count`) | Mantener | — |
| Reservas con bloqueo de mesa | R1, R3 | tuyo (reservas simples) | Adoptar el bloqueo de R1: reserva activa impide abrir cuenta nueva | P0 |
| Unir mesas / transferir cuentas | R2, R3 | nativo (reabierto 2026-12-11) | **Adoptar** el flujo de Odoo 20 sin tocar I7. Ver §3 | — |
| Llamado de mesero desde QR | R3 | no | **Descartar** (sin autopedido QR; ver `plan-frontend-pos.md` §Fuera de alcance) | — |

**Configuración vigente (dic-2026).** `scripts/la_recaida_setup_floors.py`
(idempotente) deja el sistema así:

- Piso **Salón Principal** (seq. 1): 6 mesas de 4 asientos. Único piso del POS.
- **Barra** y **para llevar**: sin piso ni mesa. El POS base las gestiona como
  *órdenes flotantes* (orden sin mesa con nombre) mediante los presets nativos
  **Barra** y **Para llevar**; permiten varias cuentas abiertas a la vez y quedan
  distinguibles por `pos.order.preset_id`.
- Preset predeterminado: **Salón** (mesa, sin identificación). En Punto de venta,
  una cuenta nueva sin destino abre un gate bloqueante con Salón / Barra /
  Para llevar: Salón navega al plano de mesas, y Barra/Para llevar piden el
  nombre del cliente antes de poder agregar productos.
- Pantalla de entrada: **la carta** (`default_screen = "register"`). El POS abre
  en la pantalla de venta. El **Salón ya no es un módulo del rail**: es una vista
  de Punto de venta que se abre desde el gate (tipo Salón) o con el botón «Mesas».
  Ver `docs/investigacion-ui-pos.md` (E1+E2 y fusión 2026-12-11).
- Pisos sobrantes: el temporal **"Barra"** y el viejo **"La Recaída Bar"** ya
  fueron eliminados. El script barre cualquier piso que no sea el Salón: lo
  borra si no tiene órdenes y lo archiva si las tiene; con sesión abierta lo
  reporta como pendiente.

`scripts/la_recaida_setup.py` solo asegura el Salón: ya no archiva los demás
pisos (archivarlos dejaba el servicio de barra sin mesas).

### 2.2 Toma de pedido y carta

| Capacidad | Origen | Estado | Decisión | P |
|---|---|---|---|---|
| Pantalla única: mesa → carta → cuenta sin cambiar de vista | R2 | parcial | Adoptar: una sola vista con panel de cuenta persistente | P0 |
| Buscador contextual en la cabecera | R2 | tuyo (catálogo) | Mantener el patrón: busca productos en carta, cuentas en comandas | P0 |
| Clic = agregar, doble clic = ficha del producto | R2 | no | Adoptar. En táctil: toque = agregar, toque largo (500 ms) = ficha | P0 |
| Cantidad editable con diálogo (+ nota por línea) | R2 | tuyo | Mantener; el diálogo debe permitir cantidad y nota en el mismo paso | P0 |
| Loseta con +/- visibles | R2, R1 | tuyo | Mantener | — |
| Sidebar de categorías / tiempos del menú | R2 | tuyo | Mantener | — |
| Menús como entidad (menú ≠ categoría) | R1 | no | Adoptar versión simple: menú = conjunto de categorías con vigencia (comida/cena) | P1 |
| Grupos de modificadores con mín/máx e incluidos | R3 | no | Adoptar para bebidas (hielo, mezcla, extra) | P1 |
| Etiquetas dietéticas / filtros | R1, R3 | no | Diferir: no aplica al menú actual | P2 |
| Receta/BOM por platillo para costo e inventario | R1 | no | Adoptar solo para descuento de insumos de barra | P1 |

### 2.3 Comandas y KDS

| Capacidad | Origen | Estado | Decisión | P |
|---|---|---|---|---|
| KDS con columnas y cambio de estado en un clic | R3, R1 | tuyo (tablero) | Adoptar Kanban con columnas configurables y arrastre | P0 |
| Producción/unidad de cocina con su propia pantalla y URL | R2 | parcial (estación por categoría) | Adoptar el modelo de R2: unidad de producción con impresora propia y URL dedicada | P1 |
| Enrutado por sala / lista de salas / lista de mesas | R1 | no | **Adoptar**: la mejor idea de R1. Complementa el filtro por categoría | P0 |
| Filtro por grupo de artículos (barra vs cocina) | R1, R2 | tuyo (estación por categoría) | Mantener y combinar con el enrutado por sala | P0 |
| Ciclo del KOT: nueva / modificada / cancelada parcial / cancelada | R2 | parcial (envío idempotente) | Adoptar las 4 variantes con color: blanca, azul, naranja, roja | P0 |
| Comentario por línea y por orden visibles en KDS | R2 | parcial | Adoptar | P0 |
| Tiempo de aviso y alerta sonora | R2 | tuyo (tiempos) | Añadir umbral + sonido configurable | P1 |
| Marcar servido / no servido | R2, R3 | tuyo (`kds_done_at`) | Mantener; el cobro **no** marca servido (I13) | — |
| Reimpresión de comanda | R2 | tuyo (recall) | Mantener como acción explícita, nunca automática | P0 |
| Display de recogida para TV (en preparación / listo) | R3 | no | Adoptar: vista de solo lectura, sin sesión de caja | P1 |
| Confirmar cancelación de comanda | R2 | no | Adoptar: una cancelación no desaparece hasta que cocina la confirma | P1 |

### 2.4 Cuentas y cobro

| Capacidad | Origen | Estado | Decisión | P |
|---|---|---|---|---|
| Pestañas abiertas (open tabs) por mesa y por cliente | R3 | tuyo (cuentas) | Mantener | — |
| Aviso de pestaña duplicada | R3 | no | Adoptar: dos cuentas abiertas en la misma mesa avisan antes de crear la segunda | P0 |
| División de cuenta por líneas y por partes iguales | R2, R3 | tuyo (`split_screen`) | Mantener, con el residuo de centavos de I4 | — |
| Pago mixto y cambio | R2, R3 | tuyo | Mantener (I3) | — |
| Propina separada y no gravada | R3 | tuyo (producto TIPS) | Mantener (I5); la UI debe mostrar propina fuera del total de venta | P0 |
| Cerrar cuenta como "se fue sin pagar" | R3 | no | Adoptar: estado explícito con motivo y rastro de auditoría, no un borrado | P1 |
| Redondeo configurable | R3 | no | **Diferir**: efectivo en MXN con centavos; solo si aparece fricción real | P2 |
| Tipo de pedido: mesa / para llevar / domicilio | R2, R3 | parcial | Adoptar como campo de la orden que gobierna KDS y reportes | P0 |

### 2.5 Administración y reportes

| Capacidad | Origen | Estado | Decisión | P |
|---|---|---|---|---|
| Consola de encargado dentro del POS | tuyo | tuyo | Mantener | — |
| Ajustes por módulos con wizard de primera configuración | R3 | parcial (checklist) | Adoptar el wizard: recorre cada toggle activo y pide lo mínimo | P1 |
| Permisos por perfil y por sala | R1 | tuyo (grupos) | Adoptar el alcance por sala en reportes y KDS | P1 |
| Corte X/Z imprimible | R2 | tuyo (corte Z) | Mantener | — |
| Reportes: ventas, empleado, producto, hora, canceladas | R2 | tuyo | Mantener | — |
| P&L diario con insumos y gastos fijos | R2 | no | **Descartar** en el estándar: es contabilidad, no POS | — |
| Exportar/importar configuración | tuyo | tuyo | Mantener | — |

---

## 3. Conflictos con invariantes (decisiones, no dudas)

| Función de las referencias | Invariante | Resolución |
|---|---|---|
| Unir mesas (R2) y mover mesa (R3) | I7: la ocupación se deriva de órdenes abiertas | **Permitido desde el 2026-12-11.** Se usa el flujo nativo; la mesa origen solo se libera sin cuentas abiertas |
| Transferir cuenta entre meseros (R2) | I17 (atribución) | **Prohibido** salvo que se registre el traspaso como evento auditado; hoy no existe, no se añade |
| KDS marca servido al cobrar (implícito en R2/R3) | I13: pago y entrega son independientes | **Prohibido.** El cobro nunca escribe `kds_done_at` |
| KOT duplicada al reenviar (patrón común) | I14: envío idempotente | Solo líneas sin `kds_sent_at` o modificadas |
| Impresión bloqueante | I15: timeout 3 s | La comanda se encola y el cobro continúa |
| Cierre de caja que "cuadra" ajustando | I11: arqueo honesto | La diferencia se registra, no se corrige |

Estas seis filas son la prueba de que el estándar se diseñó contra `docs/pos-invariantes.md`
y no solo contra las referencias.

---

## 4. UI estándar

### 4.1 Principios (los tres repos coinciden en esto)

1. **Un solo lienzo por tarea.** R2 eliminó el salto mesa → menú → carrito → cobro. Se adopta:
   la cuenta activa vive en un panel lateral fijo y nunca se pierde al navegar (I9).
2. **Estado visible sin abrir nada.** Color + tiempo + badge en la tarjeta de mesa; columnas en
   el KDS; nada de menús desplegables para saber qué está pendiente.
3. **Un clic para lo frecuente, dos para lo raro.** Agregar producto y marcar servido: un clic.
   Cancelar, dividir, reimprimir: confirmación explícita.
4. **Táctil primero.** Objetivo mínimo 48×48 px, sin hover como única señal, sin texto menor a
   14 px, contraste ≥ 4.5:1 sobre `--lr-tile`.
5. **Cero pantallas muertas.** Toda espera muestra estado (enviando, impreso, falló) y toda
   falla es recuperable sin recapturar.

### 4.2 Sistema visual

Se usa el existente, sin tokens nuevos salvo los cuatro marcados:

| Elemento | Valor | Origen |
|---|---|---|
| Fondo / superficie / panel | `--lr-bg` `--lr-surface` `--lr-panel` | `tokens.css` |
| Acento de acción | `--lr-accent` (#e59a24 oscuro, #b5700d claro) | `tokens.css` |
| Texto / secundario | `--lr-text` `--lr-muted` | `tokens.css` |
| Radio | `--lr-radius` 12 px | `tokens.css` |
| **Estado libre** | verde `#2e9e5b` | nuevo |
| **Estado pedida** | ámbar `#e59a24` | reutiliza acento |
| **Estado demorada** | rojo `#d94a3d` | nuevo |
| **Estado servida sin pagar** | azul `#3d7fd9` | nuevo |

Regla de color: el color **nunca** es la única señal; siempre va con texto o icono (daltonismo).

### 4.3 Las cinco pantallas canónicas

**1. Mesas (inicio de turno)**
- Rejilla de tarjetas por sala, con pestañas de sala arriba.
- Tarjeta: número, forma, estado, tiempo transcurrido, total acumulado, comensales.
- Acciones de tarjeta: abrir cuenta, ver cuenta, reservar (si `reservations`).
- Cabecera: turno abierto (obligatorio, como R2), reloj, botón de KDS y consola.

**2. Carta (toma de pedido)**
- Panel izquierdo: categorías con desplazamiento; buscador en cabecera.
- Panel central: losetas con nombre, precio, +/-; toque largo abre ficha.
- Panel derecho: cuenta activa —líneas con nota, subtotal, propina, total— fija mientras se
  navega; botones "Enviar a estación" y "Cobrar" siempre visibles.
- Encabezado de cuenta: mesa, comensales, tipo de pedido, mesero.

**3. Comandas (KDS)**
- Kanban: *Por preparar* · *En preparación* · *Listo* · *Entregado*.
- Tarjeta: mesa, hora, tipo (mesa/llevar/domicilio), líneas con cantidad y nota, mesero.
- Franja de color por tipo de KOT: nueva (blanca), modificada (naranja), cancelada (roja).
- Temporizador por tarjeta; al exceder el umbral, borde rojo + sonido.
- Un clic en la tarjeta la expande; "Servido" y "Confirmar cancelación" solo en la vista expandida.
- Arrastrar entre columnas equivale a cambiar de estado.

**4. Caja (cobro)**
- Resumen de cuenta, propina, botones de forma de pago con montos grandes.
- Pestañas abiertas visibles a un lado; aviso si se intenta abrir una segunda en la misma mesa.
- Resultado: cambio calculado en grande, opción de imprimir ticket y cerrar cuenta.
- Nunca mezcla estado contable con entrega: una cuenta cobrada con comanda viva lo indica.

**5. Consola de encargado**
- Siete secciones ya existentes (Salón, Carta, Impresión/KDS, Cobros, Personal, Reportes, Ajustes).
- Añade "Estándar": los toggles de §1.2 con su dependencia visible (apagar KDS deshabilita
  impresión de comandas y la pestaña de comandas).

### 4.4 Estados de interfaz obligatorios

| Situación | Qué ve el usuario |
|---|---|
| Envío a estación en curso | Loseta de línea en gris con "Enviando…" |
| Estación caída | Aviso no bloqueante + reintento manual; el cobro sigue (I15) |
| Comanda ya enviada | Marca de "enviada" con hora; reenviar pide confirmación |
| Cuenta dividida | Cada parte con su propio encabezado y total; el original muestra "dividida" |
| Sin conexión a impresora | Banner persistente hasta que se reintenta con éxito |
| Mesa demorada | Borde rojo + tiempo en negativo respecto al umbral |

---

## 5. Flujos canónicos

1. **Apertura:** turno → sala → mesas. Sin turno no hay cuentas (R2).
2. **Servicio:** mesa → carta → agregar/ajustar → enviar a estación (una sola comanda por
   estación, solo líneas nuevas) → cuenta abierta con tiempo corriendo.
3. **Reposición:** misma cuenta → nuevas líneas → enviar → KOT marcada como *modificada*.
4. **Cuenta:** cobrar todo, o dividir (partes iguales / por líneas, residuo a una parte) →
   propina opcional → pago mixto → cambio → ticket.
5. **Cierre de mesa:** liberar mesa solo cuando no quedan cuentas abiertas; estado "por limpiar".
6. **KDS:** nueva → en preparación → listo → entregado; cancelaciones confirmadas por cocina.
7. **Corte:** X durante el turno, Z al cerrar; la diferencia de caja queda registrada.

---

## 6. Modelo de datos a añadir (propuesta)

Todo en módulos propios; nada en `point_of_sale` ni `pos_restaurant`.

La comanda en este repo **no es una entidad propia**: es un grupo de `pos.order.line` por
`(order_id, kds_station)`, con `kds_state` (`new`/`preparing`/`ready`/`done`), `kds_sent_at` y
`kds_done_at`. `kds_station` se calcula desde `pos.category.kds_station`. Los campos nuevos se
cuelgan de esa estructura; no se crea un `kds.ticket`.

| Modelo | Campo | Tipo | Para qué | Módulo |
|---|---|---|---|---|
| `pos.order` | `lr_order_type` | selection: `dine_in`/`takeout`/`delivery` | Gobierna KDS y reportes | `pos_ops` |
| `pos.order` | `lr_opened_at` | datetime | Tiempo de mesa y aviso de demora | `pos_ops` |
| `pos.order` | `lr_abandoned` + `lr_abandon_reason` | boolean + char | "Se fue sin pagar" con rastro | `pos_ops` |
| `restaurant.table` | `lr_attention_min` | integer | Umbral de demora por mesa | `pos_ops` |
| `kds.printer` | `lr_floor_ids` | m2m `restaurant.floor` | Enrutado por sala (idea de R1): una impresora de estación atiende solo ciertas salas | `kds` |
| `kds.printer` | `lr_table_ids` | m2m `restaurant.table` | Enrutado por mesa (idea de R1) | `kds` |
| `pos.order.line` | `lr_kds_event` | selection: `new`/`modified`/`partial_cancel`/`cancel` | Franja de color del KDS | `kds` |
| `pos.order.line` | `lr_kds_confirmed_at` | datetime | Confirmar cancelación en cocina | `kds` |
| `lr.pos.standard` | toggles de §1.2 | boolean | Activación del estándar | `pos_standard` (nuevo) |
| `pos.config` | `lr_standard_id` | m2o `lr.pos.standard` | Qué perfil usa qué estándar | `pos_standard` (nuevo) |

El enrutado por sala/mesa convive con el filtro por categoría: la categoría decide **qué**
estación prepara la línea (`kds_station`), la sala/mesa decide **qué** impresora la recibe.

Antes de escribir cada campo: confirmar con `ir_model_fields` (MCP `odoo-db`, solo lectura) que
no exista ya, y revisar `skill://odoo-pos-20` para el nombre exacto del campo en 20.

---

## 7. Plan de consolidación

Estado al 2026-12-10: fases 0 a 5 escritas, probadas en base scratch y actualizadas en
`odoo_pos`. `la_recaida_pos_standard` quedó instalado tras respaldo
(`odoo_pos_20261210_163135`, BD + filestore) con `lr_standard_id = 1` en el POS 2, y
`la_recaida_pos_ops` / `la_recaida_kds` se actualizaron con un respaldo posterior
(`odoo_pos_20261210_164001`).

La instalación aplicó `lr_split_enabled = True` al POS 2. La propina quedó apagada porque no
existía producto TIPS; se creó `Propina` (`default_code = TIPS`, servicio, sin impuestos,
`available_in_pos`) y se reaplicó el estándar: POS 2 con `iface_tipproduct = True` y
`tip_product_id` apuntando a esa variante. Fase 2 (tiempo y semáforo de mesa, tipo de pedido),
fase 3 (enrutado por sala/mesa y cuatro variantes de comanda) y fase 4 (aviso de segunda
cuenta y "se fue sin pagar" con rastro en `lr.pos.operation`) ya están activas en producción.

Fase 5: pantalla de recogida para TV en `/lr/pickup/<config_id>/<access_token>` (pública por
token, solo nombres y cantidades, refresco cada 5 s) y límites mín/máx por grupo de
modificadores (`lr_min_select` / `lr_max_select` en `product.template.attribute.line`, validados
al crear o editar líneas del POS). Reporte de mesas: `pos.order.lr_closed_at`,
`lr_service_minutes` y los menús «Tiempos de mesa» (pivot por mesero) y «Cuentas abandonadas».
Respaldo previo a la actualización: `odoo_pos_20261210_172659`.

Fase 6: menús como entidad (`lr.pos.menu`) con categorías y vigencia por fecha, días y
horas (incluye rangos que cruzan medianoche). El POS los carga y, con `lr_menu_filter`
activo, limita la carta a las categorías vigentes; sin menú vigente no bloquea la venta.
En el POS 2 quedaron dos menús reales, ambos todos los días y sin fecha límite: «Comida»
(id 1, 13:00–18:00) y «Cena» (id 2, 18:00–02:00), con las categorías Cervezas, Medios
Litros, Litros y Alimentos (ids 5–8). La carta de Salón muestra «Menú vigente: Cena» y
filtra por el menú activo; se registró `lr.pos.menu` como modelo disponible del POS
(`menu_model.js`), porque sin ese registro los datos llegaban pero `pos.models` no los
exponía. La pantalla de recogida quedó en el menú de Odoo «Pantalla de recogida (TV)»,
que genera la URL con el token del POS elegido.

El costeo de barra vive en `la_recaida_inventory` sobre la versión publicada de la receta
(`cost_estimated`, `sale_price`, `margin`, `margin_pc`, reporte lista/pivot «Costeo de barra»)
y no modifica precios de carta. Revisión al 2026-12-11: hay 5 recetas publicadas (Chelada
Litro 36.76/95, Chelada Medio 18.46/55, Hamburguesa 42.15/165, Quesadilla 15.50/85 y
Salmón 84.45/260); sus ingredientes son productos piloto (`LR-PILOT-*`) con costos de
referencia, no precios reales de proveedor. De los 22 productos del menú, 17 no tienen
receta: 16 bebidas (cubetas, caguama, cerveza media, micheladas, palomas, mojitos,
cantaritos, gin, clericot) y T-Bone. El reporte abría con el margen multiplicado
por 100 (61.31% se veía como 6131%); se quitó el widget `percentage` de la vista lista.

Venta de prueba con propina y reversión en `odoo_pos_staging` (no en producción), sesión 10
del POS 2: Chelada Litro $95 + propina $20 = $115 pagados en efectivo (orden 297), y
reembolso total de -$115 con la misma forma de pago (orden 298). El neto de venta y
propina quedó en $0.00; no se movió stock porque el producto es consumible sin
existencias. Los pedidos 297/298 quedaron como evidencia en staging.

Verificación visual en POS con el usuario de prueba `qa_verif` (PIN 1234): semáforo rojo y
«Demorada» en mesa con 4 h, diálogo de «Se fue sin pagar» sin confirmar y modal de propina
en Caja. Se corrigieron dos defectos: `hr.employee` no era legible por operadores POS
(faltaban los espejos en `hr.employee.public`), y las cuentas anteriores a `lr_opened_at`
no encendían el semáforo (backfill + respaldo a `date_order`). También se quitó el tiempo
duplicado de la tarjeta y se evitó que «Demorada» se recortara.

El proceso principal de Odoo se reinició y el POS 2 abrió sin errores en `:8443`. Pendiente
operativo: la sesión POS abierta y las tablets deben recargar el POS (y el KDS recargar
`/kds`) para tomar los assets nuevos; un navegador con certificado no confiado debe aceptar
el certificado o el service worker del POS no se registra. Respaldo previo:
`odoo_pos_20261210_181002`. `la_recaida_inventory` quedó instalado con el consumo por receta
apagado (`lr_inventory_enabled = False`), por lo que el costeo está disponible sin mover stock.

| Fase | Contenido | Módulos tocados | Criterio de cierre |
|---|---|---|---|
| 0 | Documento aprobado; decidir `pos_standard` meta-módulo vs. toggles en `pos_config` | — | Decisión escrita |
| 1 | Toggles + wizard de primera configuración | `pos_standard` (nuevo), `pos_config` | Instalar en staging apaga y enciende KDS sin dejar datos huérfanos |
| 2 | Estado de mesa con tiempo y semáforo; tipo de pedido | `pos_ops`, `branding` | I7 sigue cumpliéndose; mesas demoradas visibles |
| 3 | Enrutado KOT por sala/mesa + las 4 variantes de comanda | `kds` | I14 pasa con doble envío; colores correctos en tablero |
| 4 | Aviso de pestaña duplicada y "se fue sin pagar" | `pos_ops`, `pos_admin` | Auditlog registra el cierre abandonado |
| 5 | Display de recogida y grupos de modificadores | `kds`, `pos_config` | Vista TV sin sesión de caja |
| 6 | Menús por vigencia y BOM de barra | `pos_config` | Costeo visible en reportes, sin tocar precios de carta |

Cada fase: `ruff`, `ty`, `oxlint`, `lsp diagnostics`, tests del módulo
(`--test-tags /la_recaida_<modulo>`), y recorrido de los invariantes afectados.

---

## 8. Criterios de aceptación del "estándar"

1. Se instala un solo módulo y el POS queda operativo con los valores del bar.
2. Apagar cualquier toggle deja el POS **funcionando**, nunca a medias (por ejemplo: sin KDS, el
   cobro y las mesas siguen).
3. Las cinco pantallas comparten tokens, tipografía y densidad; ninguna introduce su propia
   paleta.
4. Los 20 invariantes se cumplen con los toggles en cualquier combinación.
5. Ningún flujo nuevo escribe SQL directo (I20) ni toca addons de terceros (I18).

---

## 9. Riesgos y licencias

| Riesgo | Impacto | Mitigación |
|---|---|---|
| R2 es AGPL-3.0 | Copiar código obligaría a publicar el POS completo | Solo se toman **patrones y flujos**, no código |
| R1 es GPL-3.0 y poco mantenido | Código con deuda si se porta | No se porta; se rediseña sobre modelos de Odoo 20 |
| R3 es GPL-2.0 y de un solo autor | Sin garantía | Se toman ideas de UI, verificadas contra el fuente de Odoo |
| El estándar crece hasta ser un módulo dios | Rompe I18 y la mantenibilidad | Núcleo delgado; cada feature vive en el módulo que ya la posee |
| Toggles generan estados imposibles | Bugs difíciles de reproducir | Matriz de combinaciones probada en fase 1 |
