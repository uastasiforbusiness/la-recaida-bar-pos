# Plan — catálogo y precios completo y eficiente (La Recaída)

| | |
|---|---|
| **Documento** | Plan de completitud y eficiencia de Carta y precios |
| **Fecha** | 2026-12-11 |
| **Alcance** | `la_recaida_branding` (pantalla Carta), `la_recaida_pos_config` (ajustes), `la_recaida_pos_admin` (consola de encargado), `product.template` / `pos.category` / `product.pricelist` |
| **Base verificada** | BD `odoo_pos` (consultas de solo lectura) + fuente Odoo 20.0 en `reference/odoo-20.0/` + código del repo |
| **Reglas** | `AGENTS.md` § Dominio POS restaurante, `docs/pos-invariantes.md`, skills `odoo-pos-20` y `pos-restaurante` |

---

## 1. Resumen ejecutivo

1. La pantalla **Carta** ya resuelve el alta y edición unidad por unidad: nombre, precio, costo, código de barras, impuestos, varias categorías POS, imagen, disponibilidad y archivo. Es una base sólida, no un prototipo.
2. Lo que falta para que sea **completa** no es “otra pantalla”: falta administrar **listas de precios**, **precios en bloque**, **categorías** (alta, orden, jerarquía) y decidir si se usan **modificadores, combos y productos opcionales**. Odoo 20 ya trae todo eso; el módulo propio solo lo expone parcialmente.
3. Lo que falta para que sea **eficiente** está localizado: `lr_catalog_data` carga hasta 500 productos con imagen y todos los impuestos, el filtrado es del lado del cliente y cada guardado recarga todo el catálogo. Con 23 productos no duele; con una carta de 150–500 sí.
4. Hay tres **riesgos de corrección** que deben cerrarse antes de agregar funciones:
   - archivar desde Carta **evade** la protección nativa de Odoo que impide archivar productos con una sesión POS abierta;
   - un producto nuevo **sin categoría** (o con una categoría no vinculada al POS) queda invisible porque `limit_categories = True`;
   - **no existe regla `auditlog` para `product.template`**, así que los cambios de precio, costo y disponibilidad no dejan rastro.
5. Odoo 20 **no tiene precios automáticos por hora**. Las listas de precios sí aceptan vigencia por fecha (`date_start` / `date_end`) y se cargan al abrir el POS, no en vivo. Un “happy hour” por hora exacta exige una decisión aparte; no debe prometerse como nativo.
6. Orden propuesto: **P0** corrección y trazabilidad → **P1** precios (bloque y listas) → **P2** riqueza de catálogo (categorías, orden, modificadores, etiquetas) → **P3** respaldo, reportes y escala. Combos y variantes al final, y solo después de cerrar sus dependencias en KDS, split e inventario.

---

## 2. Línea base verificada (2026-12-11)

### 2.1 Módulos relevantes

| Estado | Módulos | Consecuencia |
|---|---|---|
| **Instalados** | `point_of_sale`, `pos_restaurant`, `pos_hr`, `pos_stock`, `product`, `stock`, `pos_self_order` (apagado), `l10n_mx`, `auditlog` | Hay listas de precios, combos, atributos, etiquetas, productos opcionales, categorías jerárquicas y orden de productos **sin instalar nada nuevo**. |
| **No instalados** | `loyalty`, `pos_loyalty`, `sale`, `website_sale` | No hay motor de fidelización ni canal web. Las promociones básicas se cubren con listas de precios; no hace falta instalar loyalty para el alcance actual. |

### 2.2 Configuración viva del POS 2

Leída por SQL de solo lectura:

- `use_pricelist = false`, `pricelist_id = null`; existe **una** lista llamada `Default`, con **0 reglas**.
- `limit_categories = true` y las **4 categorías** existentes están vinculadas al POS.
- `restrict_price_control = true`; `iface_tax_included = total` (I1 se sostiene).
- `use_presets = true`, preset por defecto `Dine In`; `module_pos_restaurant = true`, `module_pos_hr = true`.
- `show_product_images = true`, `show_category_images = true`, `iface_group_by_categ = true`.
- `lr_auto_86 = true`, `lr_inventory_enabled = true`, `lr_split_enabled = true`, `iface_tipproduct = true`.

### 2.3 Datos

| Dato | Cantidad |
|---|---|
| Productos con `available_in_pos` y activos | **23** (22 de venta + propina tipo servicio) |
| Categorías POS | **4** planas: Cervezas, Medios Litros, Litros, Alimentos |
| Listas de precios / reglas | **1 / 0** |
| Atributos | **5 de demo** (Marca, Tamaño, Color, Material, Patrón), **0** usados en plantillas |
| Combos | **0** |
| Productos opcionales | **0** |
| Etiquetas de producto | **0** |
| Imágenes de producto | **0** adjuntas |
| Productos con `default_code` | **1** |
| Productos con `standard_price` (costo) | **0** de 23 |
| Recetas publicadas (`lr.recipe.version`) | **5** |
| Productos archivados que conservan `available_in_pos = true` | **193** |

### 2.4 Capacidades actuales de la pantalla Carta

- Lista con búsqueda local por nombre, precio o código; filtros Todos / Activos / Agotados / Archivados; pestañas por categoría.
- Edición de nombre, precio, costo (solo encargado), código de barras, impuestos, múltiples categorías, disponibilidad e imagen (máx. 2 MB).
- Alta rápida: crea siempre `type = consu`, `is_storable = True`, `sale_ok = True`, `available_in_pos = True`.
- Archivo/reactivación con bloqueo si el producto tiene líneas en órdenes `draft`.
- Permisos: lectura para `point_of_sale.group_pos_user`; escritura solo para `lr_is_pos_manager()`.

### 2.5 Huecos concretos (verificados en código)

| # | Hueco | Evidencia | Impacto |
|---|---|---|---|
| G1 | Sin edición masiva de precios ni vista previa | `lr_catalog_save` trabaja un producto a la vez | 150 cambios = 150 guardados; sin control de errores ni total afectado |
| G2 | Sin UI de listas de precios ni de sus reglas | Solo se elige `pricelist_id` en Ajustes; la lista `Default` está vacía | Promociones, precio por canal o por preset quedan sin operar |
| G3 | Sin alta/edición/orden de categorías desde el POS | Carta solo muestra pestañas; `lr_admin_set_station` solo cambia estación KDS | Agregar una categoría obliga al backend y a vincularla a mano |
| G4 | Sin orden de productos | No se edita `pos_sequence` desde Carta; el core sí permite arrastrar en la rejilla nativa | La carta se ordena por nombre, no por criterio comercial |
| G5 | Archivar evade la regla nativa de sesión abierta | `lr_catalog_archive` usa `sudo().write({"active": False})`; no llama `action_archive()` ni `_ensure_unused_in_pos()` | El POS puede quedarse con un producto que el backend considera archivado |
| G6 | Producto nuevo sin categoría queda invisible | `limit_categories = true`; el dominio POS exige `pos_categ_ids` dentro de las permitidas | Alta “exitosa” que nunca aparece en el POS |
| G7 | Sin auditoría de producto | `AUDIT_RULES` de `la_recaida_pos_admin` no incluye `product.template` | Sin rastro de quién cambió precio, costo, impuestos o disponibilidad |
| G8 | Sincronización parcial con la sesión abierta | `_syncPosMemory` solo actualiza nombre, precio y disponibilidad | Impuesto o categoría nuevos quedan obsoletos en la memoria del POS |
| G9 | Carga completa y filtrado local | `lr_catalog_data` limita a 500 y devuelve imágenes; tras guardar se llama `loadCatalog()` completo | Payload y tiempo crecen con la carta; trabajo repetido |
| G10 | Alta siempre almacenable | `is_storable = True` forzado al crear | Un producto de servicio o un platillo sin receta entra a inventario sin decidirlo |
| G11 | Sin respaldo de carta ni de listas | El JSON de configuración excluye explícitamente pricelist y sus reglas | Restaurar una base no reconstruye precios promocionales |
| G12 | El estado “archivado” del filtro es parcial | Solo muestra `lr_pos_archived = True`; lo archivado desde backend desaparece | Dos definiciones de “archivado” en la misma pantalla |
| G13 | Sin costo en 18 de 23 productos | `standard_price` nulo en los 23 vendibles; solo 5 tienen receta publicada | El margen no se puede calcular ni mostrar en la vista previa de precios |

---

## 3. Qué significa “completo” y “eficiente”

**Completo** (todas deben cumplirse):

1. Producto, categoría, impuesto, disponibilidad y precio se administran desde una sola pantalla del POS, con validación de servidor.
2. Todo cambio de precio se puede hacer en bloque, con vista previa que muestre el **margen resultante**, redondeo de moneda y registro de anterior/nuevo/usuario/fecha.
3. Las promociones usan el mecanismo nativo (lista de precios y reglas), sin duplicar productos ni precios en campos propios.
4. Las categorías se crean, ordenan, jerarquizan y vinculan al POS; un producto no puede quedar invisible por configuración.
5. Los tres estados de disponibilidad son distintos y consistentes: **archivado**, **86 manual** y **agotado por stock**.
6. El POS recibe el cambio sin quedar con datos viejos, o avisa claramente que requiere recarga. Un cambio se puede **preparar y programar** antes de entrar en vigor.
7. La carta y las listas de precios se pueden exportar/importar de forma idempotente.
8. Ningún cambio viola I1 (precio final con IVA incluido), I5 (propina separada) ni la inmutabilidad de órdenes pagadas.

**Eficiente** (medible, no asumido):

| Métrica | Objetivo | Cómo se mide |
|---|---|---|
| Carga inicial de Carta (500 productos) | p95 < 500 ms, payload < 300 KB sin imágenes completas | log de tiempos en `lr_catalog_data` antes/después |
| Búsqueda/filtro | p95 < 150 ms en servidor | prueba con 500 y 2 000 plantillas |
| Guardado de un producto | p95 < 400 ms | medición del RPC |
| Cambio masivo de 200 precios | < 2 s y una sola transacción | prueba de integración |
| Recargas completas tras guardar | 0 para ediciones de un producto | contador en JS/tour |
| Productos invisibles por categoría | 0 | consulta de control y test |

---

## 4. Funcionalidades de Odoo 20: activar o no

| Funcionalidad | Estado hoy | Decisión | Prerrequisito / límite |
|---|---|---|---|
| **Lista de precios + reglas** (`product.pricelist`, `product.pricelist.item`, `use_pricelist`) | Apagada; 1 lista vacía | **ACTIVAR en P1 si el dueño quiere promociones o precio por canal**. Usar la lista base como carta y reglas por producto/categoría con vigencia por fecha. | El POS carga las reglas al abrir sesión; una regla que empieza a mitad de sesión no se aplica hasta recargar. No hay precio por hora. |
| **Lista por preset** (`pos.preset.pricelist_id`) | Presets activos, sin lista | **USAR** para precio distinto por tipo de pedido (p. ej. domicilio). No crear un campo “tipo de precio”. | El preset se elige por orden; es manual, no automático por horario. |
| **Categorías jerárquicas / orden / color / imagen** (`pos.category`) | 4 planas, orden por sequence | **USAR en P1**: alta, edición, padre, sequence, color e imagen. | Archivar categoría con sesión abierta está protegido por el core; la UI debe mostrarlo, no saltarlo. |
| **Orden de productos** (`pos_sequence`, `set_pos_sequence`) | Sin uso | **USAR en P1**: flechas o arrastrar; guardar en una llamada. | El cambio se refleja al recargar el POS, salvo la rejilla nativa que ya lo actualiza localmente. |
| **Etiquetas de producto** (`product.tag`) | 0 | **USAR en P2** para “Nuevo”, “Picante”, “Sin alcohol”. Se muestran en la ficha nativa del producto. | Son informativas; no cambian precio ni disponibilidad. |
| **Productos opcionales** (`pos_optional_product_ids`) | 0 | **USAR en P2** como sugerencia de venta (cerveza → botana). | Aparece un popup nativo; no debe bloquear el cobro ni la comanda. |
| **Atributos / modificadores** (`product.attribute`, `create_variant = no_variant`) | 5 atributos demo sin usar | **USAR en P2 solo como modificadores** (término, extra limón, sin hielo) con precio extra. | Los atributos `create_variant = always` crean variantes y complican receta, 86 y reportes. No convertir los 22 productos actuales. |
| **Variantes reales** | 0 | **NO en este plan.** Evaluar aparte si algún producto lo justifica. | Requiere decidir receta por variante, 86 por variante y ajuste de stock por variante (`lr_inventory_save` hoy usa la primera variante). |
| **Combos** (`product.combo`, `product.combo.item`) | 0 | **DIFERIR a P2/P3**, solo después de corregir KDS y split. | Hoy la comanda ignora `combo_line_ids` y el split no las mueve (auditoría M3/M6). Activar combos antes es vender algo que cocina no ve. |
| **Producto a granel** (`to_weight`) | Sin uso | **NO** para bebidas por pieza; dejar el campo disponible si algún día se vende por peso. | Cambia la captura de cantidad en caja. |
| **Disponibilidad por hora de categoría** (`hour_after` / `hour_until`) | 0 | **NO usar para el POS.** El propio campo dice “online order and self order”; el registro del POS no lo evalúa. | No prometer happy hour con estos campos. |
| **`pos_self_order` / `self_order_available`** | Módulo instalado, apagado | **FUERA DE ALCANCE** hasta el proyecto de QR/autopedido. | No mezclar catálogo de mostrador con carta pública. |
| **`loyalty` / `pos_loyalty`** | No instalados | **NO instalar** para el alcance actual. | Las promociones simples se resuelven con listas de precios. |

---

## 5. Trabajo por prioridad

### P0 — Corrección y trazabilidad (2–3 días)

Objetivo: que lo que hoy se edita sea confiable y auditable antes de agregar volumen.

1. **Un solo modelo de disponibilidad.**
   - Carta debe leer y mostrar `available_in_pos`, `lr_86_manual`, `lr_86_reason`, `lr_auto_86` y `active`.
   - “Archivar” usa la vía nativa (`action_archive()` / `_ensure_unused_in_pos()`) o rechaza con un mensaje claro si hay sesión abierta; ofrecer “marcar 86” como alternativa.
   - “86 manual” y “agotado por stock” no se pisan: el automático no revierte una marca manual.
   - **Evidencia (2026-12-11):** 193 productos archivados conservan `available_in_pos = true`. El core, al archivar, solo pone `active = False`: **no limpia la disponibilidad**. El POS los ignora porque `_load_pos_data_domain` aplica el filtro implícito de `active`, pero cualquier consulta o reporte que use solo `available_in_pos` los resucita. El invariante “archivado ⇒ no disponible” hay que fijarlo en el módulo, no suponerlo.
   - **Aceptación:** archivar con sesión abierta falla con mensaje; marcar 86 no archiva; el filtro “Archivados” incluye lo archivado desde backend; archivar deja `available_in_pos = false`.

2. **Cascada de 86 por ingrediente.**
   - Hoy `_lr_recompute_86` (`la_recaida_pos_admin/models/pos_config.py`) mira el stock del **producto vendido** (`templates.product_variant_ids`), no el de sus ingredientes: si se acaba la carne, la hamburguesa sigue vendible.
   - El grafo ya existe: `lr.recipe` → `lr.recipe.version` publicada → `lr.recipe.line` (5 recetas publicadas). Al marcar 86 un ingrediente, listar las recetas publicadas que lo usan, los productos vendidos afectados y ofrecer marcarlos en bloque con el mismo motivo; cancelar no cambia nada.
   - Solo aplica a productos `is_storable`; nunca a servicios ni a la propina.
   - **Aceptación:** marcar 86 “Carne molida” propone Hamburguesa; aceptar la cascada deja los productos con `lr_86_manual` y `lr_86_reason` del ingrediente, sin tocar `active`.
   - **Verificado además:** `lr_auto_86 = true` pero **0 productos con `lr_min_stock > 0`**, así que el 86 automático hoy es inerte. La cascada manual es la que tiene efecto real; fijar umbrales por producto se decide aparte.

3. **Auditoría de producto.**
   - Agregar `product.template` a `AUDIT_RULES` de `la_recaida_pos_admin`, con `fields_to_exclude_ids` para `image_1920`, `image_128` y campos binarios equivalentes (evitar logs gigantes).
   - **Aceptación:** cambiar precio, costo, impuestos y disponibilidad genera una línea de auditoría con anterior/nuevo, usuario y fecha; cambiar solo la imagen no genera un log enorme.

4. **Categoría obligatoria y vinculada.**
   - Con `limit_categories = true`, al guardar un producto: exigir al menos una categoría y que todas estén en `iface_available_categ_ids`; si falta, vincularla o rechazar.
   - **Aceptación:** crear un producto sin categoría devuelve error de negocio; ninguna combinación guardada desde Carta queda fuera del dominio de carga del POS.

5. **Permiso “solo precio”.**
   - Hoy la escritura de Carta está detrás de un único interruptor (`lr_is_pos_manager()`): precio, alta, archivo y categorías comparten permiso.
   - Separar dos capacidades: **editar precio** (`list_price`, y `standard_price` si se decide) y **administrar carta** (alta, edición de campos, categorías, archivo, 86). Los RPC de precio validan el grupo específico; el resto sigue exigiendo encargado.
   - **Aceptación:** un usuario con solo “editar precio” cambia `list_price` pero es rechazado al archivar, crear producto o cambiar categoría; su cambio de precio queda en auditoría igual que el de un encargado.

6. **Sincronización con la sesión abierta.**
   - Extender `_syncPosMemory` a los campos que Carta edita y que el POS usa al crear líneas: `name`, `list_price`, `available_in_pos`, `barcode`, `taxes_id`, `pos_categ_ids`, imagen.
   - **Verificado en `reference/odoo-20.0/`:** el precio de la línea se calcula **al crearla** (JS `getPrice` sobre la lista de precios en memoria; en backend `_onchange_product_id` → `order.pricelist_id._get_product_price`). La línea guarda `price_unit`, así que actualizar la memoria alcanza para que la línea siguiente use el precio nuevo, y las líneas ya capturadas no se reescriben.
   - **Límite real:** disponibilidad y conjunto de productos son un snapshot de carga (`_load_pos_data_domain`: `available_in_pos`, `sale_ok`, categorías permitidas). Un producto nuevo o un cambio de categoría **no** entra sin recarga; para eso existe `load_product_from_pos(config_id, domain, offset, limit)`.
   - En `models/pos_order.py` **no aparece ninguna comprobación de `available_in_pos`**: el servidor no revalida disponibilidad al sincronizar la orden. El control es cliente + RPC propios.
   - Si un cambio no se puede reflejar en caliente, avisar “se aplicará al recargar el POS” y no fingir que ya cambió.
   - **Aceptación:** un producto editado se ve actualizado en Carta y en la rejilla; una línea nueva después del cambio usa el impuesto vigente; no hay cambio silencioso de precios en líneas ya capturadas.

7. **Validaciones de dinero e imagen.**
   - Redondear con `currency.round()` en servidor; rechazar `NaN`/infinito/negativos; validar que el impuesto sea de venta y de la compañía (ya existe); validar dimensiones/tipo de imagen además del peso.
   - **Aceptación:** `1.005` no se guarda como `1.004999`; un archivo corrupto devuelve error sin escribir.

8. **Tests P0** en `la_recaida_branding/tests/` y `la_recaida_pos_admin/tests/`:
   - archivar con sesión abierta; producto sin categoría; cambio de precio con auditoría; sync de impuesto; permiso de no-encargado; “solo precio” rechazado al archivar; cascada de 86 desde un ingrediente.

### P1 — Precios y categorías (3–4 días)

Objetivo: operar la carta completa sin salir del POS.

1. **Vista previa y cambio masivo de precios, con margen.**
   - Endpoints nuevos en `pos.config`: `lr_catalog_price_preview(config_id, selection, mode, value)` y `lr_catalog_price_apply(...)`.
   - Selección por IDs o por filtro (categoría, búsqueda, disponibilidad), modos: precio fijo, incremento/decremento en pesos, incremento/decremento porcentual.
   - La vista previa devuelve por producto precio anterior, nuevo, diferencia, **margen anterior y margen nuevo**, y el agregado de la selección (margen total antes/después, unidades afectadas); el servidor repite la validación al aplicar (nunca confiar en el preview).
   - Costo: receta publicada (`lr.recipe.version` → `lr.recipe.line`) cuando exista; `standard_price` cuando no; si no hay ninguno, la fila va **sin margen y lo dice** (“sin costo cargado”), no lo estima. Hoy eso aplica a 18 de 23 productos (G13).
   - El margen se calcula con precio **sin IVA** menos costo (regla 3 de §6). Sin esto, un cambio porcentual se aplica a ciegas.
   - Una sola transacción, un `write` por producto solo si cambia, auditoría automática.
   - No recalcular ni tocar líneas de órdenes abiertas o pagadas.
   - **Aceptación:** 200 productos < 2 s; redondeo correcto; no se puede dejar precio negativo; no-encargado rechazado; cada cambio aparece en auditoría; la vista previa muestra margen cuando hay costo y “sin costo cargado” cuando no, sin inventar cifras.
   - **Prerrequisito de datos:** cargar costo en los 18 productos sin receta. Sin eso la columna de margen existe pero está vacía para la mayor parte de la carta.

2. **Borrador → publicado y publicación programada.**
   - Un cambio de carta se arma como **pendiente** (precio, visibilidad, categoría), se revisa en una lista de pendientes y se **publica explícitamente**. Guardar nunca publica.
   - Publicación programada con fecha y hora. Advertencia al acumular: un cambio nuevo se suma al pendiente ya programado (misma trampa que documentan Toast con sus *change sets* y TouchBistro con su *Schedule Publishing*).
   - **Mecanismo, resuelto contra el fuente:** como el precio se evalúa al crear la línea, publicar un cambio de precio o visibilidad **no exige recargar la sesión**: basta empujar el dato a memoria (`_syncPosMemory`). La recarga solo es obligatoria cuando el cambio altera el dominio de carga (producto nuevo, producto que cambia de categoría, categoría nueva); para esos casos usar `load_product_from_pos` y, si no alcanza, marcar “requiere recarga” en la UI.
   - Orden de aplicación: si hay sesión abierta, aplicar en caliente lo que se pueda y listar explícitamente lo que queda pendiente de recarga; nunca mostrar como aplicado algo que no lo está.
   - **Aceptación:** programar +8 % para el viernes 18:00 no cambia nada el jueves; a la hora indicada, una línea nueva usa el precio nuevo sin recargar el POS; un producto nuevo sí exige recarga y la UI lo dice; dos publicaciones seguidas no duplican el cambio de precio.
   - Depende de **D9**.

3. **Listas de precios nativas (decisión D1).**
   - Si se activan: `use_pricelist = true`, lista base “Carta” y listas alternas (p. ej. “Promoción”), reglas por producto/categoría con `date_start`/`date_end`.
   - UI mínima en Carta: elegir lista, ver reglas vigentes, crear/editar regla con producto/categoría, precio fijo o descuento y fechas.
   - Asignar lista a preset cuando el precio dependa del tipo de pedido.
   - Documentar en la UI cómo entra en vigor: una regla nueva se carga con la sesión; publicarla desde P1.2 la empuja a memoria sin recargar, y una regla que empieza o vence a mitad de sesión exige republicar (no hay evaluación por hora).
   - **Aceptación:** una regla vigente cambia el precio de una línea nueva; una regla vencida no se carga; el precio final sigue siendo IVA incluido; el ticket y el reporte muestran el precio cobrado.

4. **Categorías desde el POS.**
   - Alta, edición, padre, `sequence`, color, imagen, estación KDS y vínculo al POS.
   - No permitir archivar una categoría en uso por una sesión abierta; el core ya lo bloquea, la UI debe explicarlo.
   - Reordenar categorías y reflejar el orden en las pestañas de Carta y en la rejilla.
   - **Aceptación:** crear “Botanas”, vincularla, asignarle productos y verla en el POS tras recargar; no hay productos huérfanos.

5. **Orden de productos.**
   - Botones subir/bajar o arrastrar; guardar en lote con `set_pos_sequence`.
   - **Aceptación:** el orden se conserva al recargar y no se pierde al editar un producto.

6. **Historial de precios.**
   - Vista de solo lectura por producto con fecha, usuario, precio anterior y nuevo, tomada de `auditlog.log.line` (no crear un segundo modelo de historial).
   - **Aceptación:** el historial coincide con los cambios aplicados y no incluye imágenes.

### P2 — Riqueza de catálogo (2–3 días, condicionada)

1. **Campos de producto que faltan en Carta:** `default_code`, `description_sale`, `public_description`, `product_tag_ids`, `pos_optional_product_ids`, `to_weight`, `type` (servicio vs. bien), `uom_id`, `is_storable`.
   - El alta deja de forzar `is_storable = True`: el formulario pregunta “¿lleva inventario/receta?” y valida la consecuencia.
   - **Aceptación:** un producto de servicio no entra a inventario; un producto con receta sí; el POP de producto muestra etiquetas y descripción.

2. **Modificadores con atributos `no_variant`.**
   - Atributos de modificador (término, extras) con `create_variant = no_variant` y precio extra en los valores.
   - Verificar que la comanda KDS imprime atributo y extra, y que el split mueve la línea con su modificador.
   - **Aceptación:** popup de configuración, precio correcto, comanda legible; no se crean variantes nuevas.

3. **Combos, solo con prerrequisitos cerrados.**
   - Antes: KDS debe mostrar líneas hijas (`combo_line_ids`) y split debe moverlas (M3/M6 de la auditoría).
   - Después: alta de combo con `qty_free`, `qty_max`, `is_upsell` y productos incluidos; probar cobro, comanda y cancelación.
   - **Aceptación:** una línea de combo se prepara, se cobra y se divide sin perder hijos.

4. **Imágenes eficientes.**
   - Lista con miniatura (`image_128`) y carga diferida; imagen completa solo del producto seleccionado.
   - Servidor valida tipo, dimensiones y peso; sin data URI gigante en el payload de la lista.
   - **Aceptación:** 500 productos con imagen no superan el objetivo de payload/tiempo.

### P3 — Respaldo, reportes y escala (2 días)

1. **Exportar/importar carta y precios.**
   - JSON/CSV idempotente por `barcode` o `default_code`; incluye productos editables, categorías y reglas de lista de precios.
   - Modo dry-run con diferencias; validación de compañía y de impuestos; nunca sobrescribir IDs de otra base.
   - Extender el respaldo de configuración para incluir listas y reglas cuando `use_pricelist = true`.
   - **Aceptación:** exportar, borrar en staging e importar reconstruye la carta; dos importaciones seguidas no duplican.

2. **Rendimiento.**
   - Búsqueda y paginación en servidor (80–100 filas), índices en `available_in_pos`, `barcode` y la relación producto-categoría.
   - Medir con 500 y 2 000 productos antes/después; no afirmar mejora sin número.
   - **Aceptación:** se cumplen las métricas de §3 o se documenta el límite real.

3. **Rentabilidad y popularidad (reporte periódico).**
   - El cálculo de margen por producto se adelantó a P1.1 (alimenta la vista previa). Aquí queda el **análisis periódico**: matriz de cuadrantes por categoría (regla del 70 %), mix desde `pos.order.line`, y evolución por periodo.
   - No sugerir ni aplicar precios automáticamente; es insumo para el dueño.
   - **Aceptación:** el margen usa precio sin IVA menos costo, nunca el precio final contra costo; el reporte declara qué productos no tienen costo en vez de excluirlos en silencio.
   - Base real y límites del primer cálculo: `docs/menu-engineering-inicial.md` (2026-12-11).

4. **Runbook.**
   - Quién puede cambiar precios, con qué motivo, respaldo previo a un cambio masivo y cómo revertir desde auditoría.

---

## 6. Reglas de negocio que el código debe sostener

1. `list_price` es el **precio final al público con IVA incluido** (I1). No guardar “precio antes de impuesto” en un campo propio.
2. Cualquier cálculo de impuesto usa `account.tax.compute_all`; nunca `precio * 1.16` a mano.
3. `standard_price` es costo **sin IVA**. El margen se calcula con `list_price` sin impuesto menos costo; comparar el precio final contra costo infla el margen.
4. Las listas de precios producen el precio final; no se suman impuestos encima ni se duplican descuentos.
5. Una orden pagada es inmutable: cambiar el catálogo no reescribe líneas pagadas. Las líneas abiertas conservan el precio con el que se capturaron salvo una acción explícita de recotización.
6. Disponibilidad: archivar ≠ 86 manual ≠ agotado por stock. El 86 automático no revierte el manual.
7. La propina no es un producto de carta editable desde Carta (hoy queda fuera porque es `type = service`); no asignarle impuestos.
8. Un producto debe pertenecer a al menos una categoría permitida por el POS cuando `limit_categories` está activo.
9. Toda escritura de catálogo se hace con el ORM y permisos de encargado; nada de SQL directo.
10. Los combos, modificadores y variantes no se activan si KDS, split o recetas no los entienden completos.

---

## 7. Decisiones que necesita el dueño

| # | Decisión | Opciones | Recomendación | Bloquea |
|---|---|---|---|---|
| D1 | ¿Promociones y precios especiales? | (a) no; (b) listas nativas con fechas; (c) happy hour por hora con desarrollo propio | (b) primero; (c) solo si hay ingreso medible | P1.3 |
| D2 | ¿Precio distinto por tipo de pedido? | no / sí, con lista por preset | Evaluar domicilio; usar `pos.preset.pricelist_id` | P1.3 |
| D3 | ¿Modificadores? | no / atributos `no_variant` con extra | Sí, empezar con 2–3 (término, extra limón) | P2.2 |
| D4 | ¿Combos? | no / sí | Diferir hasta corregir KDS y split | P2.3 |
| D5 | ¿Variantes reales? | no / sí para productos nuevos | No convertir los 22 actuales | P2 |
| D6 | Alta de producto: ¿inventario por defecto? | siempre / preguntar / solo si tiene receta | Preguntar y validar | P2.1 |
| D7 | ¿Motivo obligatorio en cambio masivo de precio? | no / sí | Sí para cambios > 10 productos | P1.1 |
| D8 | ¿Quién aprueba un cambio de precio? | encargado / encargado + dueño | Encargado; auditoría para revisión posterior | P0.3 |
| D9 | ¿Cómo entra en vigor un cambio programado con sesión abierta? | (a) empujar a memoria sin recargar; (b) exigir recarga de sesión; (c) mixto: en caliente lo que no altera el dominio de carga, recarga solo para producto/categoría nuevos | (c). El precio se evalúa al crear la línea, así que (a) es viable y no interrumpe el servicio | P1.2 |

---

## 8. Verificación por fase

Comandos y criterios, sin reiniciar contenedores:

```bash
ruff check extra-addons/la_recaida_branding extra-addons/la_recaida_pos_admin extra-addons/la_recaida_pos_config
ty check extra-addons/la_recaida_branding extra-addons/la_recaida_pos_admin extra-addons/la_recaida_pos_config
oxlint extra-addons/la_recaida_branding/static/src/js extra-addons/la_recaida_pos_admin/static/src/js
docker compose exec odoo odoo -d odoo_pos --test-tags /la_recaida_branding --stop-after-init
docker compose exec odoo odoo -d odoo_pos --test-tags /la_recaida_pos_admin --stop-after-init
docker compose exec odoo odoo -d odoo_pos --test-tags /la_recaida_pos_config --stop-after-init
```

Además:

- `lsp diagnostics` sobre cada archivo tocado.
- Prueba manual en staging con una sesión abierta y otra cerrada.
- Prueba de publicación programada con sesión abierta: cambio de precio en caliente y producto nuevo con recarga.
- Prueba de cascada de 86 desde un ingrediente con receta publicada.
- Medición de tiempos de `lr_catalog_data`, guardado y cambio masivo antes/después.
- Revisión contra `docs/pos-invariantes.md`: I1, I2, I5, I7 y las reglas de órdenes pagadas.

---

## 9. Fuera de alcance

- Carta pública / QR / autopedido (`pos_self_order`).
- Fidelización (`loyalty`, `pos_loyalty`).
- Canal web (`sale`, `website_sale`).
- Precios automáticos por hora sin decisión explícita.
- Conversión masiva de productos existentes a variantes.
- Sugerencias automáticas de precio por margen.

---

## 10. Orden de ejecución y esfuerzo

| Fase | Entregable | Esfuerzo | Depende de |
|---|---|---|---|
| P0 | Disponibilidad, cascada de 86, auditoría, categoría obligatoria, permiso “solo precio”, sync, validaciones | 2–3 días | D7/D8 |
| P1 | Precios en bloque con margen, borrador/publicación programada, listas nativas, categorías, orden, historial | 3–4 días | D1, D2, D9 |
| P2 | Campos de producto, modificadores, combos, imágenes | 2–3 días | D3, D4, D5, D6 y fixes KDS/split |
| P3 | Export/import, rendimiento, reporte de márgenes, runbook | 2 días | P1/P2 estables |

**Criterio de cierre:** la carta se administra completa desde el POS, todo cambio de precio es reversible por auditoría, ningún producto queda invisible por configuración y las promociones usan el mecanismo nativo sin romper KDS, split, recetas ni el IVA incluido.

---

## 11. Contraste con la industria (2026-12-11)

Investigación completa en `docs/investigacion-catalogo-precios-industria.md` (prensa especializada, asociaciones, documentación de Toast/Square/TouchBistro/Lightspeed/NCR y foros de operadores). Veredicto: **11 prácticas alineadas, 7 parciales, 5 ausentes, 2 divergentes conscientes** sobre 24 revisadas.

### 11.1 Incorporado a las fases (2026-12-11)

| Ajuste | Dónde quedó |
|---|---|
| Margen en la vista previa del cambio masivo | **P1.1** (margen anterior/nuevo por producto y agregado; “sin costo cargado” cuando falte). Nuevo hueco **G13** y prerrequisito de cargar costos |
| Borrador → publicado y publicación programada | **P1.2** + decisión **D9** |
| Cascada de 86 por ingrediente | **P0.2** (usa `lr.recipe.version` publicada; hoy `_lr_recompute_86` solo mira el stock del producto vendido) |
| Permiso “solo precio” | **P0.5** (separado de “administrar carta”) |

### 11.2 Decisión técnica resuelta

Verificado en `reference/odoo-20.0/`: el precio se calcula **al crear la línea** (JS `getPrice`; backend `_onchange_product_id` → `_get_product_price`) y se almacena en `price_unit`, así que publicar un cambio de precio **no requiere recargar la sesión**: basta actualizar la memoria del POS, que es lo que ya hace `_syncPosMemory`.

Lo que sí es un snapshot es el **conjunto de productos**: `_load_pos_data_domain` filtra por `available_in_pos`, `sale_ok` y categorías permitidas al cargar. Producto nuevo o cambio de categoría exige `load_product_from_pos` o recarga. El servidor tampoco revalida disponibilidad al sincronizar la orden.

Conclusión práctica: **evaluación en línea para precio y visibilidad; recarga (o carga incremental) solo cuando cambia el dominio de carga**. Es la opción (c) de D9.

### 11.3 Sigue pendiente

1. **Advertencia de cadencia** al aplicar cambios masivos (evidencia: solo 18 % de comensales ve justificados los aumentos en 2026). Barata y evita el error caro; no entra en esta ronda.
2. **Registro de retorno del 86** (quién y cuándo se reactivó) y aviso al equipo: la cascada de P0.2 cubre la propagación, no el ciclo completo.
3. **Reencuadrar happy hour**: no es nativo (confirmado), pero es estándar en el segmento; pasar de “NO usar” a “función propia con esfuerzo estimado, sujeta a D1”.
4. **Ventanas de disponibilidad por restricción legal** (horario de venta de alcohol) como requisito aparte de las promociones.
5. **Combos**: la condición de KDS/split se mantiene; la brecha es de KDS, no de catálogo.

Lo que el plan ya hace mejor que el promedio de la industria: auditoría de catálogo con anterior/nuevo/usuario, respeto de la protección de sesión abierta, tres estados de disponibilidad como invariante, export/import idempotente y métricas de rendimiento con objetivo numérico.
