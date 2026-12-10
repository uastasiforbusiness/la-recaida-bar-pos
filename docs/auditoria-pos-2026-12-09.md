# Auditoría POS La Recaída — línea por línea (código propio + BD config 2)

Fecha: 2026-12-09. Método: lectura completa de todo el Python y JS de `extra-addons/la_recaida_*`,
seguridad CSV/XML, y contraste puntual contra `reference/odoo-20.0`. CSS revisado en los selectores
con `display:none` sobre botones nativos. Tests: inventario por nombre, no ejecución en esta pasada.

## Correcciones a la versión anterior de esta auditoría (errores míos)

1. **Inventario sí existe**: los 22 productos POS tienen `is_storable=True` (`la_recaida_branding/models/pos_config.py:273`
   crea `type="consu", is_storable=True`); hay 10 quants y 5 movimientos. Lo apagado es el 86:
   `lr_min_stock=0` en los 22 productos y `lr_auto_86=False` en config 2.
2. **Carrito de salón y modificadores**: `addProduct` (`pos_sidebar.js:407`) no pasa `configure`, pero el
   default nativo de `addLineToCurrentOrder(vals, opts, configure=true)` (core 20, `pos_store.js:1179`)
   es `true`: el popup de atributos obligatorios/opcionales **sí** aparece.
3. **Unlink de líneas pagadas** sí lo bloquea el core (`_unlink_except_order_state`, ondelete). Lo que no
   bloquea nadie es `write`/`create`/mover líneas (ver A3).
4. `hasEmployeeRole` devuelve `true` si `pos_hr` está apagado (nativo) — el patch de PaymentScreen no rompe ese caso.

## Verificado en BD (config 2)

IVA incluido `total` ✅ · propina activa, Tips sin impuestos ✅ · `pos_hr`+restaurante ✅ ·
`use_presets=False`, 0 presets ❌ · `lr_split_enabled=False` ❌ · `kds.printer=0`, `pos.printer=0` ❌ ·
0 atributos/combos/cursos ❌ · `lr_min_stock=0` en todo, `lr_auto_86=False` ❌ · 1 sesión abierta ✅ ·
0 órdenes con propina, 0 reembolsos · anomalías históricas: orden 15 viola I1, órdenes 14/15 sin empleado (I17),
3 drafts vacíos en mesas (I7).

---

## ALTAS — confirmadas en código

### A1. Auto-login guarda el hash del PIN y entra sin PIN
`la_recaida_pos_ops/static/src/js/auto_login.js:32-35` persiste `pin: employee._pin` (SHA1) en
`localStorage`, contra su comentario de líneas 9-10. `:48-52` acepta si `!employee._pin` o coincide el hash;
`:69-72` marca sesión iniciada y `setCashier` sin `checkPin`. Todo empleado logueado una vez queda
recordado en esa tablet, incluidos managers (`:75-80`). El core guarda su recuerdo en `sessionStorage`
y pide PIN al cambiar de cajero. Rompe I17: cobros y arqueo quedan a nombre del empleado anterior.

### A2. Rol de cobro fail-open y evadible al crear la orden
`la_recaida_branding/models/pos_order.py:15-24` retorna `"manager"` sin `current_cashier_id` o empleado
inexistente. `:36-53` solo vigila `write()` con comandos 0/1/4 de `payment_ids`. El core crea la orden ya
pagada en `create()` (`_process_order`, referencia `pos_order.py:104-107`), ruta que nunca pasa por ese
`write`: un `supervised` que sincroniza paga en la creación. Tampoco hay guardia sobre `pos.payment` directo
ni comandos 2/3/6.

### A3. Líneas de órdenes pagadas mutables (write/create/mover)
`la_recaida_pos_ops/models/pos_order_line.py:7-19`: `create`/`write` sin verificar `order.state`, y
recarga precios con `_compute_prices()`. El core bloquea `unlink` y revertir el estado, pero su `write`
de línea (`pos_order_line.py:140-153` nativo) solo anota `is_edited` al bajar cantidad. Cambiar
`qty/price_unit/discount/order_id` de una línea pagada (o moverla a un draft) deja Σlíneas ≠ Σ pagos;
la guarda nativa de pago insuficiente (`pos_order.py:605+`) solo actúa cuando entran `payment_ids` en un
`write` de la orden.

### A4. Delta de comanda: solo creación
`la_recaida_kds/models/pos_order_line.py:111-139` intercepta únicamente `create()`. No hay `write`/`unlink`
KDS en ningún módulo: editar cantidad/nota/atributos de una línea ya enviada, o borrarla, nunca emite
delta ni anulación a la estación en papel. El tablero HTML sí lee la BD en vivo (`controllers/kds.py:329`),
así que pantalla y papel divergen en silencio. Viola RULES.md:6 en su mitad «o modificadas».

### A5. Impresión ESC/POS sin reintento persistente
`la_recaida_kds/models/kds_printer.py:25-43,159`: socket timeout 3 s en hilo daemon postcommit; si falla,
solo warning línea 36. Sin cola, marca ni reintento; dos envíos rápidos lanzan dos hilos sin orden entre sí.
La segunda mitad de I15 («queda pendiente de reintento») no se cumple.

### A6. El hook 86 al pagar no corre en el camino común
`la_recaida_pos_admin/models/pos_order.py:7-16` recalcula 86 en `write()` a `paid/done`. La orden que nace
pagada por `create()` en `_process_order` (nativo) nunca pasa por ese `write` con `state`: el 86 depende
del cron de 5 min (`data/ir_cron.xml`), que además retorna temprano si `lr_auto_86=False` (línea 631-633).

### A7. Se puede voltear `iface_tax_included` a `subtotal` desde la consola/import
`la_recaida_pos_admin/models/pos_config.py:971` admite `"subtotal"` en `lr_config_save` y lo escribe en
`:1067`; el import exporta ese campo (`res_config_settings.py:16`) y su validador acepta la selección
(`lr_config_import.py:68-74,193`). Un manager puede dejar el precio de carta sin IVA incluido con dos clics,
sin advertencia — viola I2 en operación, no en código base.

## MEDIAS — confirmadas en código

- **M1. Producto de propina gravable por asignación**: `lr_config_save` acepta cualquier `tip_product_id`
  (`pos_admin/models/pos_config.py:1014,1023-1028`) sin exigirle cero impuestos. Asignar un producto con
  IVA como tip grava la propina (I5).
- **M2. Idempotencia de split no atómica**: `split_check.py:42-49` busca el uuid en `lr.pos.operation.payload`
  (Text sin única, `operation.py:37`) y lo escribe al final (`:370-376`); dos llamadas concurrentes duplican.
  En JS el uuid nace por montaje del componente (`split_screen.js:30`), no por intento persistido: remontar
  tras perder la respuesta genera otro uuid. Combine/undo ni consultan el uuid (`split_check.py:141-145,177-181`).
- **M3. Split parcial silencioso y sin combos**: `split_check.py:336-340` salta ítems inexistentes/de otra
  cuenta/`qty<=0` con `continue` y retorna éxito si algo se movió; clampea `qty` sin avisar (`:338`);
  no trata `combo_line_ids`. Ítem duplicado tras copia parcial puede mover de más (`:343-364`).
- **M4. Duplicación del pipeline nativo con bypass**: el shell envía con `{byPassPrint: true}`
  (`pos_sidebar.js:278,448`); lo propio usa `kds.printer`+`kds_state` y nunca crea `pos.prep.order`
  ni usa `pos.printer` preparation. Cursos sí reutiliza el nativo (`restaurant_order_course.py:7-22`).
- **M5. Estación default `bar`** (`pos_category.py:10`): categoría nueva imprime a barra por defecto;
  producto en dos estaciones → gana cocina (`pos_order_line.py:34-39`) y barra pierde la línea sin aviso.
- **M6. Combos invisibles en comanda**: `_line_modifiers` en `kds.py:35-41` y `kds_printer.py:120-126`
  ignora `combo_line_ids`; `_kds_prep_ready` (`pos_order_line.py:41-52`) no excluye hijas combo.
- **M7. Estados KDS libres**: `kds_set_state` (`pos_order_line.py:82-98`) acepta cualquier transición;
  recall a `new` reinicia `kds_sent_at` y timestamps sin reimprimir ni registrar autor.
  `/kds/set` (`kds.py:391-412`) solo filtra estación y orden no cancelada: cualquier `group_pos_user`
  fija cualquier estado desde cualquier estación pasada por parámetro.
- **M8. Tablero pierde líneas**: `_kds_board_lines` (`pos_order_line.py:72-80`) con `limit=300` ordenado
  por id ascendente — las nuevas quedan fuera sin señal; al cerrar la sesión las líneas vivas desaparecen
  (filtro `session_id.state=opened`) sin pasar a `done`. El polling (`kds.py:111-115,221-243`) no chequea
  `r.ok` ni `j.error` y no tiene `catch`: sin red el tablero envejece en silencio.
- **M9. Tipos de orden colapsados en papel**: `_order_label` duplicada en `kds.py:23-32` y
  `kds_printer.py:93-102` resuelve mesa → floating name → preset → «Mostrador»; nunca imprime
  `partner_id`/teléfono/dirección que un preset `identification=address/name` sí captura.
- **M10. Escalación empleado→encargado**: `_lr_is_manager` de empleados es solo `group_employee_manager`
  o system (`hr_employee.py:36-38`), pero ese rol escribe `pin`/`barcode` de cualquier empleado —
  incluidos managers POS — vía sudo (`:235-263`) y se auto-asigna rol manager en la config (`:277-301,388-413`).
- **M11. `lr_build_config_payload` público sin gate**: `res_config_settings.py:137-161`, sin `_` ni chequeo
  de encargado (sí lo tienen `action_lr_export:163-166` y `lr_config_export`). El viewer tiene `cr` sobre
  `res.config.settings` (`security/ir.access.csv:2` de pos_config): puede crear el transient y llamarlo por RPC.
- **M12. Pantalla de cliente enumerable**: URL con token entregada a viewers (`pos_admin/models/pos_config.py:886`,
  gate viewer `:868`); el endpoint público acepta cualquier `table_id` y devuelve el borrador de esa mesa
  (`customer_display.py:152-180`). Token de 64 bits sin rotación ni rate-limit, sin `Cache-Control`.
- **M13. Auditlog incompleto en lo sensible**: reglas en `pos_admin/data/auditlog_rules.xml:4-59` cubren
  pos.config/order/session, hr.employee, kds.printer y lr.*; faltan `product.template` (`lr_min_stock`,
  86 manual — `pos_admin/models/product_template.py:7-17`), `stock.quant`, `pos.category` e
  `ir.config_parameter`. Ajustes de stock y toggles 86 por sudo quedan sin rastro (I6).
- **M14. 86 cuenta reservado y solo primera variante**: `_lr_quantities_by_product` suma `quantity`
  (`pos_config.py:405`), no libre; y `lr_inventory_save` ajusta solo `product_variant_ids[:1]` (`:537`)
  mientras el reporte suma todas las variantes (`:458-462`). Con variantes reales, ajusta la equivocada.
- **M15. Precedencia de rol inconsistente**: `la_recaida_branding/models/pos_order.py:26-34` resuelve
  cashier > manager > restrictive; `la_recaida_employees/models/hr_employee.py:148-155` resuelve
  supervised > cashier > restrictive > manager. Un empleado en dos listas se ve «Supervisado» en Personal
  pero el servidor lo deja cobrar como cajero.
- **M16. `write(cancel)` tragado en lote**: `la_recaida_pos_ops/models/pos_order.py:42-52` — si una orden
  del recordset está protegida, `vals.pop("state")` aplica a todo el lote y retorna éxito: las demás
  tampoco se cancelan y la mesa queda ocupada (I7).
- **M17. `lr_config_save` sin validar compañía** de diarios/pricelists/tip/M2M (`pos_admin/...:1010-1044`),
  solo existencia; y `lr_inventory_set_auto`/cron recorren templates de **todas** las compañías
  (`:601-604,634-642`) escribiendo con sudo.
- **M18. Carta no sincroniza impuestos/categorías a la memoria del POS**: `_syncPosMemory`
  (`catalog_screen.js:280-294`) solo copia nombre, precio y `available_in_pos`. Tras cambiar el impuesto
  en Carta, la sesión abierta sigue vendiendo con el impuesto viejo hasta recargar el POS.

## BAJAS / verificables con test

- Pre-cuenta suma floats línea a línea (`kds.py:499-521`) en vez de `amount_total`; y el «mesero» impreso
  es `order.user_id.name` (`:519`), no `employee_id`: la atribución en papel es la del usuario de la tablet.
- Reportes y corte Z suman `payment_ids` sin filtrar `payment_status` (`pos_admin/models/pos_config.py:680-686,803-809`),
  contra la definición I3 (confirmados).
- PDF de reportes: nombres de producto/pago van crudos a `Paragraph` (`:1303-1305`); un nombre con `&` o `<`
  rompe el XML de reportlab y el PDF no se genera.
- `_int_list` (`kds.py:8-13`) descarta la lista entera ante un id inválido, y `int(True)==1` / `int(1.9)==1`
  aparecen en varios helpers (`pos_admin/...:87,956`, `hr_employee.py:60,399`, `customer_display.py:130,155`).
- `float("nan")` pasa los chequeos `< 0` en precios/cantidades (`branding/.../pos_config.py:203-208`,
  `pos_admin/...:515-520`): el servidor no rechaza NaN donde el JS sí filtra finitos.
- `guest_count.js:39`: `parseInt(count,10)||1` acepta negativos y sin tope contra `seats`; el check-in de
  reserva (`pos_sidebar.js:571`) dispara además el popup de comensales de `guest_count.js:29-35`.
- Reservas: solape por `search_count`+create sin restricción en BD (`reservation.py:51-99`) y reclamo sin
  escritura condicional (`pos_order.py:120-140` en ops): dos terminales concurrentes pueden reservar lo mismo.
  `party_size` sin cota superior (`reservation.py:317` solo exige ≥1) mientras `duration` sí está acotada (`:310`).
- Patch de PaymentScreen (`pos_sidebar.js:610-624`): si el rol no puede pagar retorna sin `super.setup()`;
  comportamiento visual/OWL por verificar en navegador (NV).
- CSS oculta botones nativos de forma permanente: cambio de mesa en navbar (`.table-button`,
  `pos_shell.css:308`), selector de mesa y QR en el plano (`:922-929`), badge de cantidad en
  productos (`:1164`). Si un flujo depende de ellos, queda invisible sin mensaje.
- Directorio de empleados: `work_phone`/`work_email` salen para todo viewer (`hr_employee.py:356-357`) y
  el grupo viewer lo implica todo `group_pos_user` (`la_recaida_employees/security/...xml:15-17`):
  cualquier cuenta POS lee teléfonos/correos del personal. Barcode y contactos de emergencia sí están
  gated (líneas 360-375) ✅.
- PIN en claro (heredado del core) y archivar/reactivar sin limpiar `pin`/`barcode`
  (`hr_employee.py:448-451`): unicidad solo entre activos (`:241-251`), reactivar puede dejar dos
  empleados con el mismo PIN; sin constraint única en BD.
- Importador: `ip` solo exige string no vacío (`lr_config_import.py:90-91`) — una IP inválida se persiste
  y falla en silencio al imprimir; claves de `ir.config_parameter` de otra config se omiten sin error (`:175-176`).

## Correcto (verificado línea por línea, sin hallazgo)

- Sin cálculo manual de IVA en ningún módulo; el split recalcula con `_compute_amount_line_all` → `compute_all`
  del core (`split_check.py:363-364`). Sin `cr.execute` en módulos propios (I20) ✅.
- KDS: curso no disparado no se envía (`pos_order_line.py:51`), re-disparo de curso idempotente
  (`restaurant_order_course.py:7-22`), pago no marca entregado ni envía (sin hook de pago en kds; tests en
  `la_recaida_kds/tests/test_kds.py:124-150`), PC437 + wrap 48/24 (`kds_printer.py:16-22,106-136`),
  XSS escapado en tickets HTML y tablero (`kds.py:138-159,454-513`, `markupsafe.escape`).
- Split: valida draft/sin pagos/sesión abierta (`split_check.py:91-99`), combine solo hija→raíz (`:158-161`),
  undo rechaza hijas con pagos (`:195-199`), exige manager salvo apply/snapshot (`:109,143,179,382` vs `:219,282`).
- Import de configuración: whitelist, plan antes de escribir, límite 8 MB, `_is_int` estricto
  (`lr_config_import.py:105-208`) ✅. Catálogo: precio/imagen/barcode validados, costo solo manager
  (`branding/.../pos_config.py:171-279`). Empleados: directorio no expone `pin` (`hr_employee.py:348-376`) ✅.
- OWL: sin `t-raw` en templates propios; `t-out` escapa texto.
- Secretos fuera del repo (I19) ✅, terceros sin diff (I18) ✅, `ruff`/`ty`/`oxlint` limpios.

## UI — templates, CSS y capturas (`docs/capturas/`, 2026-12-07)

Alcance: los 7 templates OWL propios, tokens/CSS de los 6 módulos y las 11 capturas.
No hubo sesión autenticada en navegador en esta pasada (sin browser disponible; `curl` a
`/pos/ui/2` y `/kds` responde 303 al login, correcto).

### Funcional / flujo

- **U1. Rail solo-icono por defecto, sin `aria-label` en los botones de módulo.**
  `.lr-sidebar` mide 76px y `.lr-nav-label {display:none}` hasta expandir (`pos_shell.css:84-101,232`);
  los botones llevan `title` (`pos_shell.xml:23-28`), que una tablet táctil no muestra. Primer uso =
  adivinar 8 iconos. Expandirlo es un toque en el logo, no está indicado salvo el `title`.
- **U2. El punto «en línea» del logo es decorativo y siempre verde** (`pos_shell.xml:14`, CSS
  `.lr-live-dot` sin variantes). No refleja el estado de red/sync: con la LAN caída la terminal
  sigue mostrando verde junto al logo (misma ceguera offline del tablero KDS, M8).
- **U3. Carrito de salón: quitar con «−» borra la línea sin confirmar** al bajar de 1 a 0
  (`pos_sidebar.js:417-428`, template `pos_shell.xml:227-236`), sin «deshacer» ni papel de anulación
  (relacionado con A4). Tampoco hay edición de notas por línea en el carrito.
- **U4. Todo lo que no tiene mesa se llama «Barra»** (`pos_sidebar.js:296-299`), y no existe en
  ninguna plantilla propia un selector de cliente/tipo de orden (mostrador/llevar/domicilio):
  el header de orden (`pos_shell.xml:111-132`) solo muestra mesa, etiqueta, comensales, Dividir
  y Enviar comanda. Coincide con `use_presets=False` en BD.
- **U5. Split sin vista previa de importes**: la pantalla no muestra cuánto se mueve ni cuánto
  queda en cada cuenta ni la conservación de centavos (`split_screen.xml:19-36`); el botón
  «Abrir / Cobrar» (`:42`) navega directo a PaymentScreen, donde el patch de rol rebota al
  comandero sin explicar desde el origen (rebotar en `PaymentScreen.setup` está además sin
  verificar en navegador).
- **U6. Inventario miente «Disponible» con existencia 0**: `stockState` solo marca bajo mínimo si
  `min_stock > 0` (`inventory_screen.js:108-116`), y en BD hoy todo producto tiene mínimo 0:
  la captura muestra «Disponible» con 0 unidades en casi toda la carta. El toggle 86 de fila
  (`inventory_screen.xml:76-79`) no pide confirmación.
- **U7. Filtros de Carta con semántica confusa**: «Activos» filtra `available_in_pos` (no `active`)
  y «Agotados» = no disponible; los archivados desaparecen de «Todos» (`catalog_screen.js:119-130`,
  `catalog_screen.xml:19-32`). Un encargado busca un producto archivado en «Todos» y concluye que se borró.
- **U8. Empleados: «Archivados» visible para quien el servidor rechaza.** El botón se renderiza
  siempre (`employee_screen.xml:30-31`) pero `lr_pos_employee_directory` exige manager para
  archivados (`hr_employee.py:316-319`): el viewer/cajero recibe error genérico
  «No se pudo cargar el personal». En la ficha, Archivar/Reactivar comparte footer con Guardar
  (`employee_screen.xml:189-201`) y el PIN nuevo no pide confirmación ni muestra el anterior
  estado (`:163-170`, placeholder «Dejar vacío para no cambiar» — correcto, pero sin re-escritura).
- **U9. Configuración en desktop widgets**: roles y métodos de pago se eligen con
  `<select multiple size="3/4">` (`admin_screen.xml:596-602,655-661,712-751`) — en tablet eso es
  Ctrl-clic imposible; se toca una opción y se pierde la selección múltiple. El encabezado/pie del
  ticket se editan como HTML crudo en `textarea` sin vista previa ni ayuda (`:636-647`; la captura
  muestra `<div>LA RECAÍDA BAR</div>` tal cual). Guardar mezcla cambios de 8 secciones en un solo
  botón: no hay «descartar» por sección ni aviso de que `iface_tax_included` (visible en `:558-567`)
  cambia el impuesto de toda la carta.
- **U10. KDS: 3 columnas fijas y 4 botones por tarjeta con el mismo peso.**
  `grid-template-columns:repeat(3,1fr)` (`kds.py:60`) en portrait de tablet deja tarjetas ilegibles;
  Recall, Imprimir y Cuenta compiten con el botón primario sin confirmación (`kds.py:183-216`).
  El timer es por ticket (máx. por línea) y solo se tiñe a los 10 min (`kds.py:164,357-361`):
  no hay ámbar intermedio. Cada poll de 5 s reconstruye las listas con `innerHTML=""` (`:228`),
  con parpadeo y pérdida de scroll si la columna crece.
- **U11. Consola Resumen no avisa lo que falta**: con 0 impresoras configuradas (BD hoy) la tarjeta
  solo cuenta «Impresoras 0» sin señalar que las comandas no imprimirán en papel; «Turno Abierto»
  y «Efectivo en caja $0.00» no distinguen sesión sin fondo inicial de caja vacía tras ventas.

### Consistencia visual / accesibilidad

- **U12. Inputs de archivo sin ocultar en Carta y Personal** (visibles blancos en las capturas):
  `.lr-editor-file input {max-width:170px; font-size:10px}` (`pos_shell.css:2013-2017`) y análogo en
  empleados (`employee_screen.css:443-447`), mientras Importar JSON sí oculta bien su input
  (`admin_screen.css:647-658`). Tres patrones distintos para lo mismo.
- **U13. Toasts de dos sistemas**: las notificaciones nativas salen en blanco sobre el tema oscuro
  y el texto apenas se lee (captura de impresoras: «Impresora guardada» cortada arriba a la derecha),
  mientras Carta/Inventario/Personal usan toast propio oscuro (`.lr-catalog-toast`, `.lr-inv-toast`,
  `.lr-emp-toast`). El mismo evento se anuncia distinto según la pantalla.
- **U14. Texto chico en superficie de trabajo**: 41 declaraciones `font-size` ≤12px en
  `pos_shell.css`; metadatos en `--lr-muted #8e8e93` sobre `#0a0a0a`. Contraste aceptable en
  tamaño normal, justo en 10-11px con luz de bar. Los targets táctiles principales sí son grandes
  (teclas de producto ≥108px, nav 52px), pero botones chicos de tabla/admin quedan en ~32-38px.
- **U15. Foco visible irregular**: hay `:focus`/`focus-within` en inputs de búsqueda y campos de
  formulario (`pos_shell.css:879,1430,1657,1830`), pero los botones del rail, tarjetas de mesa y
  acciones de tabla dependen del outline por defecto del navegador. Modales de inventario/empleado
  son `<aside aria-label>` sin `role="dialog"` ni manejo de Escape en el código revisado
  (el de impresora/reserva sí lleva `role="dialog"`, `admin_screen.xml:926,981`).
- **U16. Duplicidad de superficies**: `LrToolsScreen` replica en modo lectura Impresión/Inventario/
  Personal (`tools_screen.js:23-89`) como fallback cuando falta la pantalla dedicada — dos formas
  de ver lo mismo con distinto detalle, y la de solo lectura no avisa que no edita.
- **U17. Tema claro solo cambia tokens de color** (`tokens.css:27-41`): sombras, imágenes y
  componentes que usan hex directos en `branding.css`/`pos_shell.css` no quedan cubiertos por
  variables; el tema claro es parcial por construcción (NV en navegador).

### Lo que la UI hace bien (verificado)

- Targets grandes en producto/mesa/enviar; estados `disabled` consistentes en envíos
  (`pos_shell.xml:124-129,243-248`; catálogo/inventario con `saving`).
- Las 9 pestañas de la consola se despliegan con scroll horizontal (`admin_screen.css:84-91`),
  no se cortan en tablet angosta; hay breakpoints a 1100/900/760/600 en los CSS.
- Sin `t-raw` en ningún template propio; todo texto de usuario pasa por `t-out` (escapado) o
  `textContent` (`customer_display`/`kds`).
- Ruta de impresora con botón «Probar» y confirmación al eliminar (`admin_screen.xml:280-294`,
  `admin_screen.js:738-759`); catálogo archivar/reactivar con confirmación (`catalog_screen.js:350-380`).

## Orden de corrección sugerido

1. A1/A2 (auto-login y rol de cobro fail-closed, incluida la ruta `create`).
2. A3 + A6 (inmutabilidad de líneas pagadas; 86 también para órdenes que nacen pagadas).
3. A4/A5 (delta por write/unlink + cola de impresión con reintento).
4. A7/M1 (candados de configuración: no voltear IVA incluido ni tip gravable).
5. M11/M12/M13 (payload RPC, token pantalla cliente, auditlog de inventario): cambios chicos.
6. Datos: al activar operación real — presets, modificadores, `lr_min_stock` y `lr_auto_86`,
   impresora física en `kds.printer`; split solo tras M2/M3.
