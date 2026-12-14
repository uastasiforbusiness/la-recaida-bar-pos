# Investigación de industria — catálogo y precios de bar/restaurante

| | |
|---|---|
| **Documento** | contraste del plan `docs/historico/plan-catalogo-precios.md` con prácticas de la industria |
| **Fecha** | 2026-12-11 |
| **Método** | Búsqueda web dirigida: prensa especializada (NRN, Restaurant Business, Food On Demand, QSR Media), asociaciones (National Restaurant Association, AHLEI), documentación de POS líderes (Toast, Square, TouchBistro, Lightspeed, NCR Aloha) y foros de operadores (r/restaurant, r/restaurantowners) |
| **Naturaleza** | Fuentes secundarias. No se verificó ninguna función de Odoo contra `reference/odoo-20.0/` en esta investigación; lo que depende de Odoo se remite al plan, que sí está verificado |

---

## 1. Qué se buscó

Cuatro preguntas concretas, porque son las que deciden si el plan está a la altura de la industria o solo es internamente coherente:

1. ¿Cómo decide la industria **qué precio cambiar**? (método, no intuición)
2. ¿Cómo se **ejecuta** un cambio de precio o de carta sin romper el servicio?
3. ¿Cómo se maneja la **disponibilidad** durante el turno?
4. ¿Qué **gobierno** (permisos, auditoría, aprobación) se espera?

---

## 2. Hallazgos

### 2.1 El método estándar es *menu engineering*, y el plan lo trata como reporte pasivo

La industria no discute precios producto por producto por intuición: clasifica cada artículo en una matriz de dos ejes y actúa por cuadrante. El método es consistente entre fuentes independientes:

- **Margen de contribución** (CM) = precio neto de impuestos − costo del plato.
- **Popularidad**: un artículo es popular si su participación en la categoría alcanza al menos el **70 % de la participación que le tocaría por igual** (con 8 platos en la categoría, el umbral es 8,75 %). Es la llamada *70 % rule*, del modelo original de Kasavana & Smith.
- **Cuadrantes**: *Stars* (popular y rentable → mantener, destacar, subir poco), *Plowhorses* (popular, poco margen → recostear o subir con cuidado), *Puzzles* (rentable, poco popular → reposicionar, describir, promover), *Dogs* (ni una ni otra → retirar o reformular).
- Se corre **por categoría**, con 4–8 semanas de mix del POS, y se **repite trimestralmente** o tras cambios de receta o precio.

Fuentes: [AHLEI](https://ahlei.servsafebrands.com/resources-overview/news-and-insights/the-power-of-menu-engineering-part-two), [NetSuite](https://netsuite.com/portal/resource/articles/business-strategy/menu-engineering-your-way-to-restaurant-profitability.shtml), [Elegant Menu](https://elegant.menu/blog/menu-engineering/), [ChefOS](https://chefos.us/blog/restaurant-menu-engineering), [Controliza](https://controliza.com/blog/menu-engineering), [DirectOrders](https://www.directorders.com/blog/restaurant-menu-engineering), [Toast Data](https://pos.toasttab.com/blog/data/restaurant-menu-engineering).

**Contraste:** el plan pone esto en **P3.3**, como “rentabilidad y popularidad (solo lectura)” y añade explícitamente “no sugerir ni aplicar precios automáticamente”. La intención de no automatizar es correcta; el **orden** no. En la industria, ese cálculo es el *insumo* que justifica el cambio masivo de P1.1, no un anexo posterior. Además el plan **nunca menciona la regla del 70 %** ni la obligación de analizar por categoría: sin eso, un cambio masivo porcentual es exactamente el “fireman approach” que la NRA desaconseja.

### 2.2 La edición masiva de precios es línea base, no diferenciador

Todos los POS de referencia la tienen y con la misma forma: seleccionar varios artículos y aplicar precio, categoría, impuesto, disponibilidad o grupo de impresión de una vez, por monto fijo o porcentaje.

- Toast: *Price editor* + *Advanced properties* por lotes.
- TouchBistro: selección múltiple y “Edit → Price” con incremento/decremento por dólar o porcentaje.
- Square: edición múltiple desde el Dashboard.
- Bank of America / NCR Aloha: *Edit multiple items* cambia precio, categoría, impuesto, grupo de impresora, proveedor y disponibilidad.

Fuentes: [Toast](https://support.toasttab.com/en/article/Creating-Menu-Items-1492809350239), [TouchBistro](https://help.touchbistro.com/s/article/Menu-Management-How-to-Add-Menu-Items?language=en_US), [Square](https://squareup.com/help/us/en/article/6424-create-menus-with-square-for-restaurants), [Bank of America](https://merchanthelp.bankofamerica.com/Back_Office_Item_Setup_for_Restaurant_Solution).

**Contraste:** P1.1 está alineado y en varios puntos es superior (vista previa con anterior/nuevo/diferencia, transacción única, servidor revalidando). El plan no inventa nada raro aquí; simplemente llega tarde. Es el hueco más caro en operación: con 23 productos duele poco, con una carta de 150 la falta se siente cada trimestre.

### 2.3 Lo que sí falta: **publicar** y **programar**, dos conceptos distintos de “vigencia”

La industria separa tres estados que el plan mezcla en uno:

| Concepto | Qué es | Quién lo tiene |
|---|---|---|
| **Borrador / cambio pendiente** | Edito la carta pero no entra en vigor | TouchBistro (hay que publicar explícitamente), Toast (*change sets*) |
| **Publicación programada** | Fecha y hora exactas en que el cambio entra | Toast (solo precio y visibilidad), TouchBistro (*Schedule Publishing*), Lightspeed (programación de lista de precios) |
| **Vigencia por regla** | La regla trae `date_start`/`date_end` y se evalúa al cargar | Odoo (`product.pricelist.item`) |

Toast advierte además un detalle operativo real: si programas una publicación y después tocas otros artículos, esos cambios se acumulan en el mismo *change set*; publicar “lo de hoy” arrastra lo de la semana que viene. TouchBistro documenta lo mismo desde el otro lado: *“cualquier alta o edición no aparece sola en la carta; hay que publicar.”*

**Contraste:** el plan solo contempla la tercera fila. Su P1.2 dice “la regla se aplica al abrir el POS; si la sesión ya está abierta, recarga”, que es correcto pero **deja al operador sin forma de preparar el cambio de carta del viernes sin publicarlo el martes**. Para un bar que cambia precios por temporada esto es una carencia funcional, no un detalle. Es el hallazgo que más cambia el plan.

### 2.4 Precio por franja horaria: la industria lo da por hecho, Odoo no lo tiene

Toast tiene *time pricing* nativo (mismo artículo a $10 de 12 a 14 h y $12 el resto, con precio base de respaldo). Square permite horarios de menú para *dayparting* y especiales por hora. TouchBistro permite horarios por artículo y documenta un caso que aplica directo a un bar: restricción legal de venta de alcohol los domingos antes de la 1 pm. Lightspeed crea listas de precio porcentuales “para automatizar descuentos, por ejemplo en happy hour, o recargos en fin de semana y festivos”.

Fuentes: [Toast Platform Guide](https://doc.toasttab.com/doc/platformguide/platformMenuManagerWorkingWithMenuItems.html), [Square](https://squareup.com/help/us/en/article/6424-create-menus-with-square-for-restaurants), [TouchBistro](https://help.touchbistro.com/s/article/Menu-Management-How-to-Add-Menu-Items?language=en_US), [Lightspeed](https://o-series-support.lightspeedhq.com/hc/en-us/articles/31329476729371-Setting-up-Price-Lists).

**Contraste:** el plan acierta al no prometer happy hour nativo — en Odoo 20 el POS de mostrador no evalúa `pos.category.half_after/half_until` y las reglas de lista se cargan al abrir sesión. Pero la conclusión “NO usar” deja al bar por debajo de lo que cualquier POS de su segmento ofrece. La redacción correcta no es “fuera de alcance”: es **“no es nativo, es una función propia con costo estimado, y el dueño decide”**. Y hay un caso que el plan ni menciona y que en México sí importa: **ventanas de disponibilidad por restricción legal** (horario de venta de alcohol), que es distinto de un descuento y no debería depender de que un mesero se acuerde.

### 2.5 El 86 es un **protocolo con roles**, no un campo booleano

Las fuentes operativas coinciden en la secuencia y en quién la ejecuta:

1. Cocina detecta y **canta el 86 con cuenta regresiva** cuando puede (“quedan dos, luego 86”).
2. El **gerente de turno autoriza** la decisión y revisa compromisos ya adquiridos (tickets abiertos, reservas con pre-pedido).
3. Un **operador designado del POS** cambia la disponibilidad y revisa **todos los canales**.
4. Sala **repite y avisa** a meseros, hostess y a quien entre a mitad de turno.
5. Al cierre, la lista de 86 se convierte en la orden de compra y la prep del día siguiente.

Además: el **86 board** debe registrar estado, hora del cambio, quién lo autorizó y si se confirmó el retorno. Y un 86 de **ingrediente** debe arrastrar todos los platillos que dependen de él, no solo uno.

Fuentes: [Adatasol](https://adatasol.com/restaurant-pre-shift-briefing-86-board/), [mise](https://www.mise.ws/en/guides/86-list-restaurant.html), [DoorDash](http://merchants.doordash.com/en-us/blog/86d-meaning), [ingenieriademenu](https://ingenieriademenu.com/protocolo-86-en-servicio-como-actuar-si-se-termina-un-plato), [Zayos](https://zay-os.com/what-is-86ing-an-item), [7shifts](http://www.7shifts.com/blog/what-does-86-mean-hospitality).

**Contraste:** el plan acierta en el modelo de tres estados (archivado ≠ 86 manual ≠ agotado por stock), en no permitir que el automático revierta el manual, y en exigir motivo. Le falta lo que la industria considera el núcleo:

- **Cascada por ingrediente**: si se acaba el componente, qué platillos se caen. El repo tiene `lr_inventory` y `lr_auto_86`; sin cascada, el sistema marca un producto y deja vendibles otros cuatro que usan lo mismo.
- **Registro de retorno**: quién y cuándo volvió a disponible. El plan pide “motivo” del 86, no el cierre del ciclo.
- **Cuenta regresiva / umbral previo**: avisar “quedan 3” antes de caer a cero. Es lo que separa un 86 de una venta fallida.
- **Alcance multicanal**: hoy solo hay mostrador, así que es irrelevante; debe quedar escrito como condición para cuando entre QR/autopedido.

### 2.6 Gobierno: permisos separados y auditoría, con matices

Toast distingue *Edit Full Menu* de *Local Menu Edit* (este último solo precios de artículos y modificadores). Bank of America trata el borrado como **soft delete**: el artículo desaparece de la vista pero conserva historial y reportes. Toast advierte lo contrario en su propio modelo: **archivar saca el artículo de todos los grupos**, mientras que “quitar del grupo” solo lo quita de uno.

Fuentes: [Toast permisos](https://doc.toasttab.com/doc/platformguide/platformMenuManagerPermissions.html), [Toast archivar](https://support.toasttab.com/en/article/Creating-Menu-Items-1492809350239), [Bank of America](https://merchanthelp.bankofamerica.com/Back_Office_Menu_Item_Setup).

**Contraste:** el plan ya exige escritura solo de encargado (D8) y auditoría de `product.template` (P0.2), lo cual es **más estricto que el promedio** de los POS revisados, que en general no documentan auditoría de cambio de precio. Dos matices que conviene incorporar:

- Permiso **“solo precio”** separado de “carta completa”. Hoy el plan tiene un único nivel (encargado sí, resto no).
- La distinción **quitar de categoría ≠ archivar** debe estar explícita en la UI, porque es la causa clásica de producto que “desapareció” y nadie sabe por qué. Esto conecta directo con G6 del plan.

### 2.7 Ritmo y comunicación del aumento de precio

- National Restaurant Association: subir **3–5 % trimestral** en lugar de saltos grandes; evitar el aumento indiscriminado de pánico; conocer la competencia.
- Operadores (r/restaurant, r/restaurantowners): **dos veces al año** es la norma declarada; algunos prefieren **+$0,25 o $0,50 cada tres meses** a un +$1 de golpe; varios señalan que el aumento generalizado (“blanket”) es justo lo que se nota y molesta.
- Toast 2026: solo **18 %** de los comensales considera justificados los aumentos (era 41 % en 2024); **67 %** aceptaría mejor el cambio con una nota que lo explique; ante costos crecientes, los comensales **prefieren que suba el precio a que baje la porción**.
- Estudio RMS/Kimes 2025: señalar el aumento **no mejora** lealtad ni ingreso; lo que funciona es reforzar valor (paquetes, diseño de carta).
- QSR Asia 2026: la **frecuencia** de cambios erosiona confianza; la consistencia retiene.

Fuentes: [NRA](https://restaurant.org/education-and-resources/resource-library/menu-price-increases-require-a-strategic-approach), [r/restaurant](https://www.reddit.com/r/restaurant/comments/1vyy01b/be_honest_how_often_do_you_actually_change_your/), [r/restaurantowners](https://www.reddit.com/r/restaurantowners/comments/1abnzvp/how_do_you_handle_printed_menu_price_changes/), [Toast shrinkflation](https://pos.toasttab.com/blog/data/restaurant-shrinkflation), [RMS](https://www.revenuemanage.com/news/study-how-diners-respond-to-restaurant-price-increases), [QSR Media Asia](https://qsrmedia.asia/event-news/qsr-brands-double-down-consistency-price-increases-hit-limits-across-asia).

**Contraste:** el plan acierta al exigir motivo en cambios grandes (D7) y al no automatizar sugerencias. Le falta **una guarda de cadencia**: nada impide hoy aplicar tres aumentos del 10 % en una semana, que es el patrón que la industria identifica como el que más daña. Una advertencia no bloqueante (“ya hubo un cambio de precio en esta categoría hace 12 días”) al aplicar un cambio masivo es barata y evita el error caro. También falta que la vista previa muestre **margen resultante**, no solo diferencia de precio: sin margen, el operador decide a ciegas.

### 2.8 Costeo: la industria exige receta, no `standard_price`

Restaurant365, Craftable y los artículos de ingeniería de menú insisten en costo por receta (incluyendo guarniciones y condimentos) con precios de proveedor actualizados; sin eso, la matriz de menú está mal calculada. El plan dice “costo de receta cuando exista y `standard_price` cuando no”, lo cual es honesto, pero conviene declarar que **mientras no haya receta el margen es una aproximación** y no debe presentarse como definitivo.

Fuentes: [Baker Tilly](http://www.bakertilly.com/insights/menu-engineering), [Resy](https://blog.resy.com/for-restaurants/5-restaurant-experts-dish-on-menu-pricing-strategy).

---

## 3. Matriz de contraste

Veredicto por práctica: **Alineado** (el plan lo cubre bien), **Parcial** (está, pero incompleto o mal priorizado), **Ausente** (no está), **Divergente** (el plan decide distinto de la industria, con o sin razón).

| # | Práctica de industria | Dónde está en el plan | Veredicto |
|---|---|---|---|
| 1 | Clasificación por margen × popularidad (70 % rule), por categoría, trimestral | P3.3, como reporte de solo lectura | **Parcial** — existe, pero al final y sin el método |
| 2 | Usar esa clasificación como insumo del cambio de precio | No está | **Ausente** |
| 3 | Edición masiva por monto/porcentaje con selección múltiple | P1.1 | **Alineado** (y con vista previa superior) |
| 4 | Vista previa antes de aplicar, revalidación en servidor | P1.1 | **Alineado** |
| 5 | Borrador → publicar (cambio pendiente explícito) | No está | **Ausente** |
| 6 | Publicación programada por fecha y hora | Solo `date_start`/`date_end` de la regla | **Parcial** |
| 7 | Precio por franja horaria / happy hour | “NO usar”; D1 opción (c) | **Divergente** (justificado técnicamente, insuficiente como producto) |
| 8 | Disponibilidad por restricción legal (horario de alcohol) | No está | **Ausente** |
| 9 | 86 con roles, autorización y tablero | P0.1 (estados + motivo) | **Parcial** |
| 10 | Cascada de 86 por ingrediente | No está | **Ausente** |
| 11 | Registro de retorno a disponible | No está | **Ausente** |
| 12 | Auditoría de cambio de precio con anterior/nuevo/usuario | P0.2 | **Alineado** (mejor que el promedio) |
| 13 | Permiso separado “solo precio” vs “carta completa” | P0/P1: encargado único | **Parcial** |
| 14 | Quitar de categoría ≠ archivar, explícito | G6, G12 | **Alineado** (a nivel diagnóstico) |
| 15 | Archivar respeta protección de sesión abierta | G5, P0.1 | **Alineado** (mejor que el promedio) |
| 16 | Categorías: alta, orden, jerarquía, color | P1.3 | **Alineado** |
| 17 | Orden de productos por criterio comercial | P1.4 | **Alineado** |
| 18 | Modificadores con precio extra | P2.2 | **Alineado** |
| 19 | Combos con prerrequisitos de KDS/split | P2.3, condicionado | **Alineado** (más prudente que la industria, que asume que el KDS ya los entiende) |
| 20 | Menús por canal (mostrador, QR, delivery) | Fuera de alcance | **Divergente consciente** — aceptable hoy |
| 21 | Costo por receta como base del margen | P2/P3, aproximado | **Parcial** |
| 22 | Advertencia de cadencia de aumentos | No está | **Ausente** |
| 23 | Export/import idempotente | P3.1 | **Alineado** (pocos POS lo tienen; es ventaja) |
| 24 | Medición de rendimiento con objetivo numérico | §3 del plan | **Alineado** (la industria rara vez lo publica) |

**Lectura:** de 24 prácticas, 11 alineadas, 7 parciales, 5 ausentes, 2 divergentes conscientes. El plan es **sólido en corrección, auditoría y ejecución del cambio**; es **débil en el ciclo completo**: cómo se decide el cambio (menu engineering), cómo se prepara y publica (borrador/programación) y cómo se sostiene la disponibilidad durante el turno (cascada de 86).

---

## 4. Dónde la industria no aplica a este bar

No todo lo que dicen los POS grandes es exigible aquí, y conviene decirlo para no inflar el alcance:

- **Multi-local y multi-canal**: Toast, Square y NCR están diseñados para cadenas con precios por ubicación y canal. La Recaída tiene un POS (id 2) y 23 productos. Nada de eso debe entrar.
- **Precios por nivel** (*price levels*, *price groups*): es la forma de la industria para “precio de empleado / mayorista / domicilio”. Odoo ya lo resuelve con lista de precios y preset; no hace falta replicar la nomenclatura.
- **Ingeniería de menú completa cada trimestre**: con 23 productos y sin recetas confiables, el ejercicio es más simple que el método formal. Basta margen por producto y mix del último mes; no hace falta el umbral del 70 % calculado con precisión estadística.
- **Delivery y marketplaces**: fuera de alcance declarado.
- **IA de precios dinámicos**: las fuentes de 2026 la documentan con **rechazo del comensal** y riesgo reputacional (caso Wendy's). El plan hace bien en no tocarla.

---

## 5. Ajustes propuestos al plan

Cambios concretos, en el orden en que los pondría. Los esfuerzos son estimaciones, no mediciones.

### 5.1 Reordenar (cambia prioridad, no alcance)

- **Subir el cálculo de margen y mix de P3.3 a P1**, como *insumo* de la vista previa del cambio masivo, no como reporte final. En la vista previa, además de anterior/nuevo/diferencia: **margen anterior y margen nuevo** por producto y agregado de la selección. Sin eso, el operador aplica porcentajes a ciegas.
- Mantener la prohibición de sugerir precios automáticamente. La industria tampoco lo hace sin intervención humana.

### 5.2 Añadir a P1 (lo que más falta)

1. **Borrador / publicado.** Un cambio de carta se arma y se revisa antes de entrar en vigor. Mínimo viable: marcar el cambio como “pendiente”, verlo listado y publicarlo explícitamente; nunca publicar por el simple hecho de guardar.
2. **Publicación programada.** Fecha y hora de entrada en vigor, con la advertencia de Toast/TouchBistro: los cambios nuevos se acumulan al mismo pendiente. En Odoo esto no puede ser solo `date_start` de una regla, porque la regla se evalúa al abrir sesión y el requisito real es “entra en vigor a las 18:00 aunque la sesión lleve abierta desde las 12:00”. Requiere decisión técnica aparte (§5.5).
3. **Advertencia de cadencia.** Al aplicar un cambio masivo: si la misma categoría o producto tuvo cambio de precio en los últimos N días, avisar (no bloquear) y pedir confirmación adicional. Evidencia: 18 % de comensales ve justificados los aumentos; la frecuencia erosiona confianza.
4. **Permiso “solo precio”.** Separar el derecho de cambiar precio del de crear/archivar productos, siguiendo el modelo de Toast. Hoy es un solo interruptor.
5. **Motivo con insumo.** D7 pide motivo; añadir campo libre “qué insumo o costo lo justifica” (la NRA y los operadores coinciden en que el aumento atado a un costo concreto se comunica y se defiende mejor).

### 5.3 Añadir a P0 (barato y evita el error caro)

1. **Cascada de 86 por ingrediente.** Si el producto que se agota es un componente, listar los platillos afectados y ofrecer marcarlos en bloque. Hoy `lr_auto_86` mira stock por producto; la dependencia de receta no se propaga.
2. **Registro de retorno.** Guardar quién y cuándo se reactivó un 86, además del motivo de entrada. Es el otro extremo del ciclo y es lo que permite cerrar el turno.
3. **“Quitar de categoría” vs “archivar” en la UI**, con texto explícito. Es la confusión que produce el G6 y la que Toast documenta como causa de artículos que desaparecen de todos los grupos.

### 5.4 Reencuadrar (no eliminar)

- **Happy hour / precio por hora**: pasar de “NO usar” a “no es nativo; opción propia con esfuerzo estimado (≈2–3 días: ventana horaria evaluada al crear la línea, más su prueba de no afectar líneas ya capturadas), sujeta a D1”. Que el dueño decida con costo, no con un “no”.
- **Ventana de disponibilidad por restricción legal** (horario de venta de alcohol): entrada nueva en P2 o P3, separada de promociones. No es un descuento; es cumplimiento.
- **Combos**: el plan ya es más prudente que la industria, que asume KDS maduro. Mantener la condición, pero declarar que la industria los considera estándar y que la brecha es de KDS/split, no de catálogo.

### 5.5 Decisión técnica que la investigación destapa

La publicación programada y el precio por franja horaria chocan con el mismo hecho verificado: **el POS carga catálogo y reglas al abrir sesión**. Ninguna de las dos se resuelve con `date_start`/`date_end`. Hay dos caminos y hay que elegir uno antes de prometer la función:

- **A. Evaluar al crear la línea** (lo que hacen los POS de la industria): el precio y la disponibilidad salen de una función que consulta vigencia en el momento, no del snapshot de apertura. Es lo correcto, pero toca el flujo de captura y debe probarse contra I1, I2 y la inmutabilidad de líneas ya capturadas.
- **B. Publicar con recarga forzada**: el POS detecta un cambio pendiente y obliga a recargar antes de seguir cobrando. Más simple, interrumpe el servicio. Aceptable solo para cambios raros y planeados.

Recomendación: **A** para disponibilidad (86 y ventanas legales, porque un producto ilegal vendido es peor que un precio viejo) y **B** para precio programado, mientras se valide A con pruebas.

---

## 6. Lo que el plan tiene mejor que la industria

Para no solo señalar faltantes:

- **Auditoría de cambios de catálogo con anterior/nuevo/usuario.** Ninguno de los POS revisados lo documenta como función al nivel de detalle del plan; es requisito de este negocio (I4, I5, arqueo) y está bien puesto en P0.
- **Respetar la protección de sesión abierta al archivar.** Varios POS permiten archivar desde el back office sin considerar la sesión; el plan lo detecta como bug propio y lo corrige con la vía nativa.
- **Un solo modelo de disponibilidad con tres estados** y la regla de que el automático no revierte el manual. La industria lo describe en prosa (“el 86 board y el POS deben coincidir”); el plan lo convierte en invariante verificable.
- **Export/import idempotente de carta y precios.** La mayoría de POS ofrece exportación de reportes, no reconstrucción de la carta. Dado que `lr_inventory` y `lr_catalog` son código propio, es la única red de seguridad real.
- **Métricas de rendimiento con objetivo numérico y forma de medirlas.** La documentación de POS de la industria no publica objetivos de latencia; el plan sí, y con la regla de no afirmar mejora sin medición.

---

## 7. Veredicto

El plan **no está mal**: está **incompleto en el ciclo, no en las piezas**. Cubre con rigor la corrección (archivar, categoría, auditoría, sincronización), acierta en el mecanismo de precios (cambio masivo con vista previa, listas nativas) y es más prudente que la industria en combos y en automatización.

Lo que la industria revela como faltante son tres cosas, en este orden de impacto:

1. **El criterio de decisión** (menu engineering) está al final y desconectado del cambio masivo. Sin margen en la vista previa, el operador cambia precios sin saber qué gana.
2. **El ciclo de publicación** no existe: se puede guardar, no se puede preparar ni programar. Es la carencia funcional más visible frente a Toast, TouchBistro y Lightspeed.
3. **El 86 está modelado como estado, no como proceso**: sin cascada por ingrediente, sin registro de retorno y sin comunicación al equipo, cubre el dato y no la operación del turno.

Con los ajustes de §5, el plan pasa de “completo para 23 productos” a “completo para operar un bar con carta cambiante”, sin salir del alcance ni del stack de Odoo 20 que ya está verificado.
