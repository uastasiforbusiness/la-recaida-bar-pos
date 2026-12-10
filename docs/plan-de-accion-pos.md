# Plan de acción POS La Recaída — correcciones y mejoras

Base: `docs/auditoria-pos-2026-12-09.md` (código línea por línea + BD config 2 + UI).
Reglas duras: `AGENTS.md` § Dominio POS restaurante, invariantes `docs/pos-invariantes.md` (I1–I20),
Odoo 20 verificado en `reference/odoo-20.0/`. Nada de este plan toca producción sin prueba previa en staging o tests.

Orden de ejecución dentro de cada fase: **test que reproduce → fix mínimo → test verde →
`ruff`/`ty`/`oxlint` → commit `[FIX]/[IMP] la_recaida_<modulo>: …` → QA en contenedor.**
Verificación global al cierre de cada fase:
`docker compose exec odoo odoo -d odoo_pos --test-tags /<modulo> --stop-after-init`.
Prohibido: reiniciar contenedores, `psql` para mutar, tocar terceros, editar el core.

---

## FASE 0 — Decisiones del dueño (sin esto, no se programa el resto)

| # | Decisión | Bloquea | Notas |
|---|---|---|---|
| D1 | Matriz de roles: quién cobra / cancela / descuenta / hace recall / arqueo, y topes | A1, A2, M7, M10 | Hoy solo documentados admin/mesero. Define si `supervised` jamás cobra (recomendado: sí, jamás). |
| D2 | ¿Presets por tipo de orden? (mostrador, para llevar con nombre, domicilio con tel./dirección) | U4, M9 | Es configuración (`use_presets`, `identification`). Recomendado: activar 3 presets. |
| D3 | ¿Modificadores/cursos reales? (atributos obligatorios/opcionales, hold-fire por curso) | M6 | Hoy 0 atributos/cursos/combos en BD. El popup nativo ya funciona si hay dato. |
| D4 | Contabilización de la propina (cuenta destino) y capacitación de uso | M1 | El producto Tips ya es sin impuesto y está activo; faltan 0 usos reales. |
| D5 | Política de disponibilidad: 86 manual, umbral automático, restablecimiento y responsables | A6, U6, 4.10 | Los productos son almacenables; nadie fijó mínimos. Separar agotado manual, agotado por stock y archivado. El automático no debe revertir una decisión manual. |
| D6 | ¿Impresora térmica física por estación o solo KDS en pantalla? ¿IP/puerto reales? | A5, M4, U11 | Hoy 0 impresoras en BD: el papel no existe. |
| D7 | ¿Split se enciende en prod tras endurecerlo, o se queda apagado? | M2, M3, U5 | Recomendado: endurecer primero (Fase 2), encender después. |
| D8 | ¿KDS propio se queda o se migra a `pos.prep.*`/`pos.printer` nativos? | M4 | Decisión de arquitectura; mínimo documentarla en el manifest. |
| D9 | ¿Se requieren precios por horario/canal (por ejemplo, happy hour) desde el primer corte? | 5.4.3 | Si sí, verificar el comportamiento real de listas de precio en POS 2 antes de comprometer activación automática por horario; mantener precio base como fuente única. |

**Aceptación:** D1–D8 quedan escritos antes de la Fase 3; D9 se decide antes de ejecutar 5.4.3.

---

## FASE 1 — Seguridad y dinero (bloqueante para operar con terceros)

### 1.1 Auto-login sin PIN → fuera o acotado [A1]
- **Archivo:** `la_recaida_pos_ops/static/src/js/auto_login.js:28-89`.
- **Fix:** no persistir `employee._pin` en `localStorage`. Opciones en orden: (a) eliminar el módulo
  JS del manifest de `la_recaida_pos_ops`; (b) recordar solo el id con TTL y re-pedir PIN siempre al
  reabrir/recargar, nunca a managers. La opción (a) es la más segura y la más chica.
- **Test:** tour/unit JS: guardar recuerdo, recargar → exige PIN; empleado sin PIN no entra solo;
  lock (🔒) sigue pidiendo PIN. Si se elimina: verificar que `point_of_sale._assets_pos` ya no lo carga.
- **Aceptación:** ningún `localStorage` contiene hashes de PIN; I17 (empleado en toda orden pagada) verificable por SQL.

### 1.2 Rol de cobro fail-closed y en toda ruta de pago [A2]
- **Archivo:** `la_recaida_branding/models/pos_order.py:13-53`.
- **Fix:** `_lr_sync_pay_role` sin empleado/contexto → denegar (no `"manager"`). Guardia en `create`
  (órdenes que nacen con `payment_ids`, camino nativo `_process_order`) y en `write` para **todos**
  los comandos (0,1,2,3,4,6). Ideal: guardia central en `pos.payment.create/write` por `pos_order_id`.
- **Test:** `supervised` no puede pagar ni por `write` ni por `create` con pagos; sin cashier en
  contexto, el pago se rechaza; cashier/manager/restrictive siguen cobrando (regresión).
- **Aceptación:** test nuevo en `la_recaida_branding/tests/` + los existentes verdes.

### 1.3 Líneas de órdenes pagadas inmutables [A3]
- **Archivos:** `la_recaida_pos_ops/models/pos_order_line.py:7-26`.
- **Fix:** en `create`/`write` de `pos.order.line`, rechazar si la orden destino/origen no está en
  `draft` (o `cancel` según core). Mover línea: validar ambas órdenes. Excepción única: flujos
  internos de split/reembolso con contexto explícito.
- **Test:** escribir `qty`/`price_unit` en línea de orden `paid` → `UserError`; mover línea
  pagada→draft → `UserError`; el movimiento draft→draft actual sigue pasando
  (`tests/test_pos_order_line.py:25-37`).
- **Aceptación:** I1/I3 por SQL en 0 filas tras los tests; cero recomputos silenciosos sobre pagadas.

### 1.4 86 también para órdenes que nacen pagadas [A6]
- **Archivos:** `la_recaida_pos_admin/models/pos_order.py:7-16`.
- **Fix:** recalcular 86 en `create` cuando la orden nace `paid/done` (post-create con los mismos
  templates), además del `write` actual. Alternativa aceptable si se prefiere: dejarlo al cron de
  5 min y documentarlo en UI que el 86 tarda ≤5 min — pero el estándar de industria es inmediato.
- **Test:** orden creada ya pagada descuenta/marca 86 sin esperar cron, con `lr_auto_86=True`.
- **Aceptación:** sin regresión en `test_inventory_conflict.py`.

### 1.5 Candados de configuración fiscal [A7, M1]
- **Archivos:** `la_recaida_pos_admin/models/pos_config.py:969-983,1010-1028,1067`;
  `la_recaida_pos_config/models/lr_config_import.py:60-86,122-124,183-193`;
  `la_recaida_branding/models/pos_config.py:250-262` (impuestos a cualquier producto).
- **Fix:** `iface_tax_included` deja de ser editable desde la consola/import (fijo en `total` para
  config 2) o exige confirmación reforzada + guarda que impida `subtotal` en la config del bar.
  `tip_product_id`: solo productos sin impuestos de venta. Impuestos en Carta: prohibir asignar
  impuestos de venta a `default_code=TIPS`.
- **Test:** `lr_config_save` con `iface_tax_included=subtotal` → rechazado; tip gravable → rechazado.
- **Aceptación:** I2 e I5 se sostienen aunque un manager se equivoque en la UI.

### 1.6 Payload de configuración y token de pantalla cliente [M11, M12]
- **Archivos:** `la_recaida_pos_config/models/res_config_settings.py:137-161`;
  `la_recaida_pos_admin/controllers/customer_display.py:105-198`;
  `la_recaida_pos_admin/models/pos_config.py:886`.
- **Fix:** chequeo de encargado dentro de `lr_build_config_payload` (o renombrar a `_lr_…` y dejar
  solo wrappers). Token de pantalla cliente: entregarlo solo a managers; ligar la URL a una mesa
  (firmar `table_id` o un token por config+mesa); cabeceras `Cache-Control: private, no-store`.
- **Test:** RPC directo como viewer a `lr_build_config_payload` → denegado; token válido con
  `table_id` ajeno → sin datos de otra mesa.
- **Aceptación:** tests de `test_customer_display.py` extendidos (enumeración entre mesas).

### 1.7 Escalación empleado→manager y PIN duplicado [M10, pin claro]
- **Archivos:** `la_recaida_employees/models/hr_employee.py:36-38,235-263,277-301,448-451`.
- **Fix:** `group_employee_manager` no puede tocar `pin`/`barcode`/rol de un empleado con rol POS
  manager, ni auto-asignarse manager; eso exige `group_pos_manager`/system. Al archivar, limpiar
  `pin`/`barcode`; al reactivar, revalidar unicidad. Constraint única parcial de PIN activo.
- **Test:** reset de PIN de manager por employee-manager → denegado; archivar→crear con mismo
  PIN→reactivar → sin duplicados activos.
- **Aceptación:** directorios y login por PIN sin credenciales compartidas.

---

## FASE 2 — Comandas e impresión (que lo que se cobra sea lo que se preparó)

### 2.1 Delta completo: write/unlink post-envío [A4]
- **Archivo:** `la_recaida_kds/models/pos_order_line.py` (hoy solo `create` en `:111-139`).
- **Fix:** interceptar `write` (qty/nota/atributos) y `unlink` de líneas con `kds_sent_at`:
  emitir ticket delta/anulación a la estación correcta; borrado = anulación visible, no desaparición.
- **Test:** tras enviar, bajar qty → 1 solo delta; borrar línea enviada → aviso de anulación;
  reintento/doble clic no duplica (I14).

### 2.2 Cola de impresión persistente con reintento [A5]
- **Archivos:** `la_recaida_kds/models/kds_printer.py:25-43,139-160`.
- **Fix:** modelo/cola por impresora con estado (pendiente/enviada/fallida), envío secuencial por
  impresora, reintento postcommit con backoff corto, y marca visible en tablero «impresión fallida».
  El cobro jamás espera al socket (se conserva el postcommit en hilo).
- **Test:** impresora que rechaza conexión → ticket queda `fallida` y se reintenta; impresora que
  vuelve → se imprime una sola vez; dos tickets rápidos llegan en orden.
- **Aceptación:** I15 completa (primera y segunda mitad).

### 2.3 Higiene de enrutado y tablero [M5–M9, U10]
- `kds_station` default `none` en vez de `bar` (`pos_category.py:10`); productos en dos estaciones:
  warning al guardar la categoría/producto (hoy cocina gana en silencio, `pos_order_line.py:34-39`).
- Expandir `combo_line_ids` en comanda e impresión (`kds.py:35-41`, `kds_printer.py:120-126`) y
  excluir hijas combo de `_kds_prep_ready` o imprimirlas indentadas (decidir con D3).
- Transiciones KDS permitidas explícitas + `bumped_by` (empleado) por línea; recall exige rol
  encargado (según D1) y reimprime/avisa (`pos_order_line.py:82-98`, `kds.py:391-412`).
- Tablero: quitar el `limit=300` silencioso o paginar con aviso «mostrando 300 de N»;
  al cerrar sesión, comandas vivas se cierran o se reportan, no desaparecen (`pos_order_line.py:72-80`).
- Tablero con banner offline + `catch` en `rpc()`/`load()` (`kds.py:111-115,221-243`).
- Ticket/pre-cuenta con cliente/teléfono/dirección cuando el preset lo pida (D2): `partner_id`
  en `_ticket_bytes` y en `/kds/cuenta`; pre-cuenta usa `order.amount_total` (no suma manual) y
  muestra `employee_id` como mesero, no `user_id` (`kds.py:499-521`).

### 2.4 Decisión nativo vs propio [M4, D8]
- Mínimo: documentar en `la_recaida_kds/__manifest__.py`/README que `pos.prep.*` y `pos.printer`
  (preparation) quedan fuera de uso por diseño, para que nadie los configure esperando efecto.
- Ideal (si D8=migrar): `pos.printer` preparation + prep lines nativos extendidos con `kds_state`;
  retirar `byPassPrint:true` del shell. Es el cambio más grande del plan: va en fase propia.

---

## FASE 3 — Split endurecido y encendido (solo tras Fase 1–2)

### 3.1 Idempotencia atómica y validación total [M2, M3, U5]
- **Archivos:** `la_recaida_pos_ops/models/split_check.py:42-49,279-377`, `models/operation.py:37`,
  `static/src/js/split_screen.js:28-30`.
- **Fix:** constraint única sobre `(operation_type, payload)` cuando hay operation_uuid; el uuid
  se persiste en `sessionStorage` por orden+intento (no por montaje del componente); validate-all:
  cualquier ítem inválido/obsoleto **rechaza todo** (nada de `continue` silencioso); aserción
  `Σpartes == total original` en centavos antes de retornar éxito; tratar combos padre/hijo.
- **Test:** concurrencia con mismo uuid → una sola hija; ítem obsoleto → error sin mover nada;
  $260.00 en 3 con IVA incluido y descuento → partes suman exacto (I4); replay tras perder respuesta
  devuelve la hija previa.
- **Aceptación:** tours/test de `test_split_check.py` extendidos con centavos impares e IVA incluido
  (hoy los tests usan 15% excluido con precios redondos).

### 3.2 Cancelación en lote sin tragar el estado [M16]
- **Archivo:** `la_recaida_pos_ops/models/pos_order.py:41-55`. Procesar orden por orden: las no
  protegidas sí se cancelan; reportar cuáles quedaron protegidas en el resultado/log.
- **Test:** lote mixto (protegida + libre) → la libre queda `cancel`, la protegida sigue draft.

### 3.3 Reservas atómicas [reservas, M-race]
- **Archivos:** `la_recaida_pos_ops/models/reservation.py:51-99`, `models/pos_order.py:120-140`.
- **Fix:** escritura condicional al sentar (`write` con condición de estado en el mismo SQL vía
  `search`+`write` atómico o constraint de exclusión en BD) y `party_size` con cota superior
  (p. ej. ≤ 4× seats de la mesa). Doble prompt de comensales en check-in: suprimir el popup cuando
  la apertura viene de reserva (`guest_count.js:29-35` vs `pos_sidebar.js:571`).
- **Test:** dos altas concurrentes mismo slot → una sola; check-in no pregunta dos veces.

---

## FASE 4 — Configuración que la UI deja romper (chicos, alto valor)

| # | Fix | Archivo | Aceptación |
|---|---|---|---|
| 4.1 | Sincronizar impuestos/categorías/barcode a la memoria POS tras guardar en Carta | `catalog_screen.js:280-294` | Cambiar impuesto en Carta se refleja en la terminal sin recargar la página |
| 4.2 | `lr_config_save`: validar compañía de diarios/listas/tip/M2M; no aceptar IDs bool/float | `pos_admin/models/pos_config.py:1010-1044` | Asignación cross-company rechazada (test) |
| 4.3 | `_lr_recompute_86`/cron/`set_auto` solo templates de la compañía de la config | `pos_admin/models/pos_config.py:596-642` | Sin escrituras cross-company |
| 4.4 | Inventario: ajustar la variante correcta (no `[:1]` silencioso) y cantidad libre (quantity − reserved) para 86 | `pos_admin/models/pos_config.py:378-408,537` | Producto con variantes ajusta la elegida; reservado no cuenta como disponible |
| 4.5 | Rechazar `NaN`/`inf` en precios y cantidades en servidor | `branding/.../pos_config.py:203`, `pos_admin/...:515` | `float('nan')` → `UserError` (test) |
| 4.6 | PDF de reportes: escapar nombres para `Paragraph` | `pos_admin/models/pos_config.py:1279-1321` | Producto «A & B <Test>» no rompe el PDF |
| 4.7 | Reportes/Z: filtrar pagos por `payment_status` confirmado (definición I3) | `pos_admin/models/pos_config.py:680-686,803-809` | Pagos `waiting/cancelled` no suman |
| 4.8 | Precedencia de rol única y consistente entre módulos | `branding/.../pos_order.py:26-34` vs `employees/.../hr_employee.py:148-155` | Un solo orden de resolución documentado y testeado |
| 4.9 | Helper único de enteros estrictos (`type is int` o `str.isdigit`) en los 3 módulos | varios `_lr_*_int` | `True`/`1.9` ya no apuntan al registro 1 |
| 4.10 | Unificar la fuente de verdad de disponibilidad en Carta, Inventario y recálculo automático | `branding/static/src/js/catalog_screen.js`, `branding/models/pos_config.py`, `pos_admin/models/pos_config.py` | 86 manual persiste hasta que un encargado lo reactive; 86 automático sigue stock/umbral sin pisar la marca manual; archivar no equivale a agotar; registrar motivo y actor |

## FASE 5 — UI táctil y honestidad de estados

### 5.1 Puntos críticos de flujo
- Rail: etiquetas visibles por defecto en tablet o `aria-label` en cada botón; el punto «en línea»
  refleja red real (`pos_shell.xml:14-48`, `pos_shell.css`). Bajar a 0 el adivinamiento de iconos.
- Carrito de salón: confirmar al quitar la última unidad (o botón «deshacer» 5 s); mostrar notas
  de línea y permitir editarlas (hoy solo +/- y nombre).
- Inventario: estado «Sin stock» cuando `quantity==0` aunque el mínimo sea 0; el 0 ya no se pinta
  «Disponible». Toggle 86 de fila con confirmación.
- Carta: renombrar filtros a lo que hacen («En carta» / «Agotados» / «Archivados») y que «Todos»
  incluya archivados marcados, o decirlo en el filtro. Stepper de precio con centavos.
- Carta: editor masivo de precio para encargados, con selección filtrada, ajuste fijo/por importe/porcentaje,
  vista previa de valores anterior y nuevo, cantidad de productos afectados y confirmación antes de aplicar.
  El cambio debe actualizar la sesión POS y registrar actor, fecha y valores anterior/nuevo en la auditoría
  existente; crear un historial propio solo si el `auditlog` no cubre esos datos.
- Personal: ocultar «Archivados» a quien no tiene el permiso (can_edit) en vez de dejar que truene;
  PIN nuevo con confirmación; Archivar fuera del footer principal o con patrón de peligro claro.
- Split: vista previa «se mueve $X · queda $Y en principal · suma $Z» antes de aplicar (U5).

### 5.2 Consistencia y táctil
- Un solo patrón de toast (oscuro, legible) en las 4 pantallas propias; la notificación nativa
  blanca sobre tema oscuro se tiñe por CSS o se sustituye en pantallas propias.
- Inputs de archivo ocultos con botón estilizado en Carta y Personal (como ya hace Importar JSON).
- `<select multiple>` de consola → checkboxes táctiles (roles, métodos de pago, salones).
- Textarea de encabezado/pie de ticket: ayuda de formato + vista previa en vivo (el ticket fiscal
  se rompe en blanco hoy).
- KDS en portrait: 1 columna <900px; timer por línea con ámbar a los 5 min y rojo a los 10;
  Recall con confirmación y menor peso visual; poll que no reconstruye si no hay cambios
  (comparar contra `write_date`/hash) para evitar parpadeo.
- Foco visible en botones de rail/tarjetas/tablas (`:focus-visible` global del tema POS) y
  `role="dialog"` + Escape en modales de inventario/empleado.
- Consola Resumen: tarjeta de salud operativa que avise «sin impresoras configuradas»,
  «86 desactivado», «split desactivado» con enlace a su sección (hoy solo cuenta números).

### 5.3 Accesibilidad mínima de piso
Contraste de `--lr-muted` verificado a 12px sobre `--lr-bg` en luz de bar; targets ≥44px en
botones de tabla/admin; los 41 textos ≤12px de `pos_shell.css` revisados (metadatos sí pueden ser
chicos, acciones no).

### 5.4 Hoja de ruta de Carta y precios (actualizada con investigación de industria)

Orden y alcance:

1. **Disponibilidad primero [P0, 4.10].** Mantener separados el estado archivado, la disponibilidad
   temporal («86 manual») y el agotado derivado de stock/umbral. El 86 manual requiere permiso de
   encargado, motivo y regla clara de restablecimiento; una rutina automática no puede reactivarlo
   por accidente. La edición rápida debe estar disponible desde Carta o Inventario.
2. **Precios en bloque [P1, 5.1].** Permitir seleccionar por búsqueda/filtros y aplicar precio fijo,
   incremento/decremento en pesos o porcentaje. Mostrar vista previa por producto y totales afectados;
   validar números finitos, no negativos y redondeo a centavos en servidor. Guardar en una sola acción
   y dejar historial consultable de quién cambió qué y cuándo, reutilizando `auditlog` si cubre los
   valores anterior/nuevo. El precio visible y capturado sigue
   siendo IVA incluido (I1); no cambiar el total de carta al calcular el impuesto.
3. **Precios especiales [condicional, D9].** Reutilizar las listas de precios nativas de Odoo (`pos_use_pricelist`,
   `pos_pricelist_id`) para promociones por producto/categoría y vigencia. Antes de usar happy hour,
   validar en POS 2 si la activación por día/hora queda cubierta por Odoo 20; si no, mantener selección
   explícita y no prometer programación automática. No duplicar productos para simular listas distintas.
4. **Canales e integración [futuro, solo si se habilita QR/delivery].** Conservar referencias estables
   del producto y mapear cada artículo/modificador a los IDs externos. Sincronizar el 86 temporal con
   confirmación de resultado y probar una canasta con modificadores antes de publicar. Mantener un solo
   catálogo de origen; precios distintos por canal solo cuando exista una necesidad comercial definida.
5. **Rentabilidad [futuro].** Incorporar popularidad y margen de contribución cuando haya costo confiable
   por receta/porción e ingredientes. `standard_price` de un producto terminado no se debe presentar
   como costo real de receta. Priorizar un reporte de decisión antes de sugerir cambios automáticos de precio.

Criterios de aceptación del alcance P0/P1:

- Marcar manualmente una bebida como agotada y ejecutar el recálculo automático no la reactiva.
- Al reponer o reactivar con permiso, la disponibilidad cambia en Carta y en el POS sin recargar la pantalla.
- Un cambio masivo presenta todos los productos/valores afectados antes de confirmar, respeta IVA incluido
  y deja en `auditlog` (o en historial propio solo si hace falta) anterior/nuevo/usuario/fecha.
- La lista nativa y los precios finales se verifican en la configuración POS 2 antes de activar promociones.

Referencias de investigación:

- RTN, [Restaurant Menu Synchronization Specification](https://restauranttechnologynetwork.com/rtn-restaurant-menu-synchronization-specification).
- Toast, [Price Editor](https://support.toasttab.com/en/article/Price-Editor) y [Publishing Changes](https://support.toasttab.com/en/article/Global-Publishing-Experience-in-Toast-Back-End).
- Square, [bulk item editing](https://js.squareup.com/help/us/en/article/8228-bulk-edit-items-in-square-dashboard) y [item availability](https://squareup.com/help/us/en/article/8495-beta-item-availability).
- Odoo 20, [pricelists](https://www.odoo.com/documentation/20.0/applications/sales/sales/products_prices/prices/pricing.html).
- DoorDash, [item and modifier 86 status](https://developer.doordash.com/en-US/docs/marketplace/how_to/item_status/); Olo, [POS menu mapping and basket testing](https://olosupport.zendesk.com/hc/en-us/articles/360026137851-Menu-Mapping-Menu-Training-pt-2).
- Operadores Toast, [discusión sobre 86 por ingrediente y acciones agrupadas](https://www.reddit.com/r/ToastPOS/comments/1kz970n/strategies_for_updating86ing_menu_items_during/) (evidencia anecdótica).

---

## FASE 6 — Encender la operación (configuración + datos, tras D1–D9)

En este orden, cada paso con su propio QA manual en staging y luego en prod (sin reinicio; el
bundle POS se regenera solo al actualizar el módulo):

1. **Impresora física real** por estación en `kds.printer` (o migración nativa si D8 lo decide):
   probar comanda, pre-cuenta y reimpresión marcada «REIMPRESIÓN»; impresora apagada no bloquea cobro.
2. **Presets** (D2): mostrador / para llevar (nombre) / domicilio (tel. + dirección); verificar que
   ticket y KDS impriman cliente/teléfono/dirección (2.3) y que la mesa no se ocupa en llevar/domicilio.
3. **Modificadores y cursos** (D3): atributos por producto (término, extras, «sin cebolla» como nota),
   cursos con hold/fire donde aplique; la comanda muestra atributos+custom+combos.
4. **Propina** (D4): flujo nativo en PaymentScreen con Tips sin impuesto (ya activo en BD);
   verificar en ticket y en corte que la propina no infla ventas gravadas (I5); primer uso real
   acompañado (hoy 0 órdenes con propina).
5. **86 real** (D5): después de resolver 4.10, fijar `lr_min_stock` por producto en Inventario,
   encender `lr_auto_86`, verificar bajada de stock al vender y marca 86 inmediata (1.4), y comprobar
   que la marca manual sobreviva al recálculo y solo se revierta con la regla acordada.
6. **Split** (D7): encender `lr_split_enabled` solo con Fase 3 verde; tour completo:
   dividir $260 en 3 (86.67+86.67+86.66 si se habilita partes iguales; hoy es por línea/cantidad),
   pagar una parte, mesa sigue ocupada, pagar todo, mesa libre (I4/I7).
7. **Cuentas de propina/facturación**: confirmar con el contador la cuenta del producto Tips y
   que CFDI (l10n_mx ya instalado) no timbra la propina como ingreso.

---

## FASE 7 — Deuda, duplicación y red de seguridad permanente

1. **Decisión D8 ejecutada**: migrar a `pos.prep.*`/`pos.printer` o documentar exclusión en manifests.
   Retirar `byPassPrint:true` si se migra.
2. **Auditlog completo**: reglas `confirmed` para `product.template`, `stock.quant`, `pos.category`
   e `ir.config_parameter`; excluir `pin` del detalle auditado de `hr.employee`.
3. **Batería de invariantes como tests fijos** (I1, I3, I4, I8, I10, I11, I13, I14 ya están
   enunciados en `docs/pos-invariantes.md`): cobrar mixto con cambio, arqueo con faltante de $50
   visible y no «cuadrado», sesión cerrada inmutable, propina no gravada, doble envío de comanda.
   Tours JS mínimos: salón→pedido→comanda→cobro mixto→cierre (plantilla en el core 20).
4. **RPC real en tests de permisos**: hoy la denegación se prueba por ORM `with_user`; agregar
   llamadas vía endpoint para los métodos públicos expuestos (payload de config, printer test,
   inventario, reportes) — el hueco que dejó pasar M11.
5. **Datos históricos**: orden 15 (viola I1) y pagadas sin empleado (14/15), drafts vacíos en
   mesas 2/4/5 — saneamiento por ORM con `CONFIRM_DESTRUCTIVE=1` y nota del contador para el
   historial de IVA (no tocar documentos sin su OK, cf. `docs/plan-pendientes.md` #10).
6. **Offline visible**: cola de comandas por enviar en el shell (contador) y banner en KDS;
   al reconectar, reintento sin duplicar (depende de 2.2).
7. **QA final por entrega**: correr `docs/qa-final.md` actualizado con las 8 fases funcionales +
   checklist de esta auditoría (sesión, cash, presets, modificadores, KDS, mixto/propina, Z, respaldo).

---

## Orden global y estimaciones (T-shirt, por fase, 1 dev)

| Fase | Contenido | Tamaño | Riesgo si se salta |
|---|---|---|---|
| 0 | Decisiones D1–D9 | S (solo tiempo del dueño) | Se programa contra supuestos |
| 1 | Seguridad/dinero (1.1–1.7) | M | Atribución falsa, cobro sin permiso, pagadas mutables |
| 2 | Delta + cola de impresión + tablero | L | Papel y pantalla divergen; comandas perdidas |
| 3 | Split/reservas/cancel en lote | M | Centavos y duplicados al encender split |
| 4 | Candados de config secundarios + consistencia del 86 (4.10) | M | Errores silenciosos de operación y ventas de productos agotados |
| 5 | UI táctil, estado honesto y precios en bloque (5.4) | M–L | Lentitud y cambios de precio erróneos en hora pico |
| 6 | Encendido (datos/config) | S (config) + QA | Features existen pero no operan (estado actual) |
| 7 | Deuda + red de seguridad | M–L según D8 | Regresión silenciosa en la próxima entrega |

## Decisiones (rellenar en Fase 0)

- D1 Roles/topés: _
- D2 Presets: _
- D3 Modificadores/cursos: _
- D4 Propina contable: _
- D5 Stock mínimo/86: _
- D6 Impresoras físicas: _
- D7 Split en prod: _
- D8 Nativo vs propio (prep/printer): _
- D9 Precios por horario/canal en el primer corte: _
