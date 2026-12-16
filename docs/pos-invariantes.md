# Invariantes del POS — La Recaída Bar (23)

Reglas que SIEMPRE deben cumplirse. Cada una: enunciado, riesgo de negocio y verificación
concreta. Al revisar un cambio del POS se recorre esta lista; una violación es un bug
aunque compile y pase lint.

Bases de verificación (2026-12-09): columnas de Odoo contrastadas contra `odoo/odoo` rama
20.0 commit `4585e0391b`; campos `kds_*` y `auditlog` contra el repo del bar en GitHub main
commit `63d57f5131`. La copia local puede diferir: si una columna no existe, confirma con
`SELECT name FROM ir_model_fields WHERE model = '<modelo>' ORDER BY name;` (MCP `odoo-db`,
solo lectura) antes de ejecutar. Ninguna consulta de este documento escribe.

## I1 — Total de orden = suma de líneas
- **Enunciado:** en toda orden, `amount_total` = Σ `price_subtotal_incl` de sus líneas (±0.01).
- **Riesgo:** cobrar de más o de menos; reportes e IVA que no cuadran con lo vendido.
- **Verificación (SQL, esperado 0 filas):**
  ```sql
  SELECT o.id, o.amount_total, SUM(l.price_subtotal_incl) AS suma_lineas
  FROM pos_order o JOIN pos_order_line l ON l.order_id = o.id
  GROUP BY o.id, o.amount_total
  HAVING ABS(o.amount_total - SUM(l.price_subtotal_incl)) > 0.01;
  ```
- **Nota (2026-12-14):** en órdenes `is_refund` el core guarda los subtotales de línea
  positivos (`abs`, `pos_order_line.py:180` *"Line prices are always positive"*) y aplica el
  signo en `amount_total` (`refund_factor`, `pos_order.py:526-530`). La verificación debe
  comparar `ABS(o.amount_total)` contra Σ líneas o excluir refunds; si no, marca falso
  descuadre (ver `docs/_legacy/historico/I1-I17-issues.md`).

## I2 — IVA incluido en la config del bar
- **Enunciado:** la config POS 2 usa `iface_tax_included = 'total'; ningún flujo suma IVA encima del precio de carta.
- **Riesgo:** doble impuesto al cliente; precios de carta que no coinciden con el ticket.
- **Verificación (SQL + QA):**
  ```sql
  SELECT id, iface_tax_included FROM pos_config WHERE id = 2;  -- esperado: total
  ```
  QA: venta de prueba de un producto de $95 → ticket $95 con base e IVA desglosados por dentro.

## I3 — Conservación de pagos y cambio
- **Enunciado:** en órdenes pagadas, Σ pagos confirmados = `amount_total`; el cambio es un pago negativo y `amount_return` ≥ 0.
- **Riesgo:** efectivo fantasma en caja; conciliación de tarjeta imposible; cambio registrado como ingreso.
- **Verificación (SQL, esperado 0 filas en ambas):**
  ```sql
  SELECT o.id, o.amount_total, SUM(p.amount) AS pagado
  FROM pos_order o JOIN pos_payment p ON p.pos_order_id = o.id
  WHERE o.state IN ('paid','done')
    AND (p.payment_status IS NULL OR p.payment_status = 'done')
  GROUP BY o.id, o.amount_total
  HAVING ABS(o.amount_total - SUM(p.amount)) > 0.01;

  SELECT id FROM pos_order WHERE amount_return < 0;
  ```
- **Test (2026-12-12):** `TestCashChange` en `la_recaida_pos_standard/tests/test_payment_change.py` cobra $20 sobre una cuenta de $10, exige cambio negativo de $10, `amount_return` positivo y `Σ pagos = total`.
- **Nota propina después del pago:** si `is_tipped`, la consulta debe comparar `SUM(p.amount) + o.tip_amount = o.amount_total`. Odoo sube `amount_total` con la línea TIPS pero no crea un pago por la propina; sin este ajuste la consulta marca un falso descuadre. Ver `TestTipAfterPayment`.

## I4 — División de cuenta conserva centavos
- **Enunciado:** Σ partes = total original; el residuo de centavos se asigna a una sola parte; cada parte cumple I1 e I3.
- **Riesgo:** pérdida sistemática de centavos; cuentas que no suman; clientes cobrados de más.
- **Verificación (tour/QA + SQL):** orden de $260 dividida en 3 → 86.67 + 86.67 + 86.66; ejecutar I1/I3 sobre las órdenes resultantes. Tour JS con plantilla de `point_of_sale/static/tests/pos/tours/`.
- **[NECESITA VALIDACIÓN]** La división es lógica del frontend en 20 (no hay método `split` en los modelos). Falta confirmar que el shell propio del bar expone la acción nativa de dividir; probar en la UI antes de escribir una división propia.
- **Test (2026-12-12):** `TestSplitCheck.test_split_preserves_cents_across_three_checks` divide 3 × $86.67 en tres cuentas de $86.67 y exige que la suma siga siendo $260.01. Cubre cantidades enteras con precio en centavos; la división monetaria igualitaria ($260 / 3) sigue pendiente.

## I5 — Propina no gravada
- **Enunciado:** el producto de propina ("Tips", `default_code = TIPS`) no tiene impuestos de venta y la propina no aparece como venta gravada.
- **Riesgo:** IVA declarado de más; reporte de ventas inflado; propina tratada como ingreso del bar.
- **Verificación (SQL, esperado impuesto NULL):**
  ```sql
  SELECT pt.id, pt.name, t.name AS impuesto
  FROM product_template pt
  LEFT JOIN product_taxes_rel rel ON rel.prod_id = pt.id
  LEFT JOIN account_tax t ON t.id = rel.tax_id
  WHERE pt.name = 'Tips';

  SELECT iface_tipproduct, tip_product_id FROM pos_config WHERE id = 2;
  ```
- **Test (2026-12-12):** `TestTipAfterPayment` en `la_recaida_pos_standard/tests/test_tip_after_payment.py` cobra $95, agrega $20 de propina después del pago y exige que el IVA no cambie, que la propina no lleve impuesto y que `amount_paid + tip_amount = amount_total`.
- **Reportes (2026-12-16):** el cálculo canónico de `lr.audit.report` separa `total_cobrado` (con propina), `tips`, `revenue`/`sales` (venta sin propina), IVA y base. Dashboard, panel, resumen de consola y exportaciones CSV/PDF muestran propina aparte; el ticket promedio y el `%` de voids se calculan sobre venta sin propina.
- **[NECESITA VALIDACIÓN]** No puedo leer la BD local: falta confirmar si la config 2 tiene `iface_tipproduct` activo y a qué cuenta contable se registra la propina en este bar. El flujo nativo existe en 20 (ver skill `odoo-pos-20`); la decisión de activarlo y su contabilización son del dueño.

## I6 — Trazabilidad de órdenes y sesiones
- **Enunciado:** `auditlog` tiene reglas confirmadas sobre `pos.order` y `pos.session`; ninguna orden pagada se edita después del pago.
- **Riesgo:** fraude sin rastro; imposible auditar cancelaciones, descuentos o cambios de precio.
- **Verificación (SQL + QA):**
  ```sql
  SELECT model_name, state FROM auditlog_rule
  WHERE model_name IN ('pos.order','pos.session');  -- esperado: state = confirmed
  ```
  QA: intentar editar una orden pagada desde el backend → debe rechazarse o quedar registrada; reembolso siempre como orden negativa (`is_refund`) ligada a la original.

## I7 — Mesa ocupada ⇔ órdenes abiertas
- **Enunciado:** ninguna mesa libre con órdenes sin pagar, ni ocupada sin ellas; la ocupación se deriva de órdenes (la mesa no tiene estado de ocupación almacenado en 20).
- **Nota (2026-12-09):** `restaurant.table.lr_floor_state` es un estado operativo manual (`cuenta pedida`, `por limpiar`, `bloqueada`) y no sustituye la ocupación. `cuenta pedida` exige al menos una orden `draft` y caduca al cobrar la última; `por limpiar` y `bloqueada` exigen la mesa sin cuentas abiertas.
- **Permitido (decisión 2026-12-11, reabre la del 2026-12-09):** unir mesas y transferir cuentas entre mesas usan el flujo nativo de Odoo 20 (`startTransferOrder`/`transferOrder`/`mergeTableOrders` y arrastre en el plano). Sigue valiendo el invariante: la mesa origen solo queda libre cuando no le quedan órdenes abiertas, y mover o fusionar conserva líneas, notas e importes. Ver `docs/_legacy/investigacion-gestion-mesas.md` §5.4.
- **Riesgo:** mesas liberadas con deuda (pérdida directa) o mesas bloqueadas sin venta (menos rotación).
- **Verificación (SQL + QA):**
  ```sql
  SELECT table_id, COUNT(*) AS ordenes_abiertas
  FROM pos_order WHERE state = 'draft' AND table_id IS NOT NULL GROUP BY table_id;
  ```
  Cruzar con la pantalla de mesas. QA: dividir una cuenta y pagar una parte → la mesa sigue ocupada; pagar todo → se libera.
- **Concurrencia (2026-12-16):** `lr_table_set_state` y `lr_table_mark_abandoned` bloquean la fila de la mesa con `lock_for_update()` y reintentos; si el bloqueo no se obtiene, devuelven error de usuario claro. Reintentar el mismo estado es idempotente y registra un solo evento.

## I8 — Sin líneas huérfanas
- **Enunciado:** toda `pos.order.line` tiene orden existente.
- **Riesgo:** totales corruptos y reportes falsos tras escrituras fuera del ORM.
- **Verificación (SQL, esperado 0 filas):**
  ```sql
  SELECT l.id FROM pos_order_line l
  LEFT JOIN pos_order o ON o.id = l.order_id WHERE o.id IS NULL;
  ```
  Nota: `order_id` es required con `ondelete=cascade`, así que por ORM es estructuralmente imposible; esta consulta detecta escrituras SQL directas (ver I20).

## I9 — Navegación sin pérdida de líneas
- **Enunciado:** ir mesas → carta → cobro → mesas conserva líneas, cantidades y notas de la orden.
- **Riesgo:** artículos perdidos = venta no cobrada; comandas incompletas en barra/cocina.
- **Verificación (tour JS):** tour con plantilla de `point_of_sale/static/tests/pos/tours/`: agregar 2 bebidas + 1 alimento, nota en una línea, navegar entre pantallas y verificar que la orden llega intacta al cobro.

## I10 — Una sesión abierta por configuración
- **Enunciado:** como máximo una `pos.session` en estado `opened` por `pos.config`.
- **Riesgo:** caja dividida en dos sesiones; secuencias y arqueo que no cuadran.
- **Verificación (SQL, esperado 0 filas):**
  ```sql
  SELECT config_id, COUNT(*) FROM pos_session
  WHERE state = 'opened' GROUP BY config_id HAVING COUNT(*) > 1;
  ```

## I11 — Arqueo honesto
- **Enunciado:** el extracto de la sesión cerrada cumple `balance_end` ≈ `balance_start` + Σ movimientos; `balance_end_real` es el conteo físico y su diferencia contra lo esperado queda registrada, no eliminada.
- **Riesgo:** faltantes de caja ocultos (robo hormiga); corte que "siempre cuadra" y no detecta nada.
- **Verificación (SQL + test Odoo):**
  ```sql
  SELECT s.id AS sesion, b.balance_start, b.balance_end, b.balance_end_real,
         COALESCE(SUM(l.amount), 0) AS movimientos
  FROM pos_session s
  JOIN account_bank_statement b ON b.id = s.bank_statement_id
  LEFT JOIN account_bank_statement_line l ON l.statement_id = b.id
  WHERE s.state = 'closed' AND s.config_id = 2
  GROUP BY s.id, b.balance_start, b.balance_end, b.balance_end_real
  ORDER BY s.id DESC LIMIT 10;
  ```
  Test: cerrar sesión con faltante deliberado de $50 → la diferencia queda visible en el cierre y en el extracto; nadie la "corrige".

## I12 — Sesión cerrada inmutable
- **Enunciado:** ninguna orden se crea en una sesión después de su cierre (`stop_at`); la sesión cerrada no se reabre.
- **Riesgo:** historia contable alterada; asientos y reportes de un día que cambian retroactivamente.
- **Verificación (SQL, esperado 0 filas + auditlog):**
  ```sql
  SELECT o.id FROM pos_order o JOIN pos_session s ON s.id = o.session_id
  WHERE s.state = 'closed' AND o.create_date > s.stop_at;
  ```
  Revisar `auditlog` de `pos.session` (I6) ante cualquier write sobre sesiones cerradas.

## I13 — Pago y entrega son eventos independientes
- **Enunciado:** cobrar o cerrar una orden no envía comandas ni cambia su estado KDS. Una cuenta pagada puede conservar una comanda viva hasta que barra o cocina confirme la entrega; `kds_done_at` registra esa confirmación, nunca el cobro ni una copia administrativa al dividir.
- **Riesgo:** ocultar productos aún pendientes de preparar o entregar; confundir el estado contable de la cuenta con el estado operativo de la comanda.
- **Verificación (test Odoo + QA):** `test_payment_does_not_mark_served` crea una línea en preparación, cobra la orden y comprueba que sigue visible y sin `kds_done_at`; después confirma la entrega y comprueba que sale del tablero. `test_payment_does_not_send_unsent_line` comprueba que el pago tampoco sustituye el envío a estación. QA: cobrar antes de entregar una bebida → la tarjeta permanece hasta marcarla entregada.
- **Inventario desacoplado (2026-12-16):** al pasar a `paid`/`done`, las líneas con receta consumen el delta pendiente aunque el KDS esté apagado o la línea no haya pasado por `preparing`; no se cambia `kds_state`. El delta por `lr_consumed_qty` evita doble descuento cuando KDS ya consumió. Con `kds_enabled = False`, `/kds/set` se rechaza antes de tocar la línea y no consume.

## I14 — Envío a estación idempotente
- **Enunciado:** reintentos, doble clic o reconexión no duplican comandas; solo se envían líneas sin `kds_sent_at` o modificadas después del último envío.
- **Riesgo:** comandas duplicadas = producto regalado y cocina saturada; pérdida de confianza en el tablero.
- **Verificación (test Odoo + QA):** test al estilo de `extra-addons/la_recaida_kds/tests/test_kds.py`: enviar la misma orden dos veces → una sola tarjeta por orden y `kds_sent_at` escrito una vez. QA: doble clic rápido en "enviar" con la red lenta.
- **UI:** el botón no ofrece reenviar lo ya enviado. Salón y la cabecera muestran «Comanda enviada» deshabilitado cuando no queda nada nuevo; al sumar una unidad o agregar producto vuelve a «Enviar comanda» con el número de unidades pendientes (`static/src/js/comanda.js`, `pos_sidebar.js`).

## I15 — Impresora caída no bloquea el cobro
- **Enunciado:** una impresora sin respuesta (timeout 3 s) registra warning y el flujo de venta/cobro termina; el ticket queda pendiente de reintento.
- **Riesgo:** venta detenida en hora pico por hardware; fila de clientes y ventas perdidas.
- **Verificación (QA + código):** apagar la impresora de barra, completar una venta con pago en efectivo → el cobro termina y el log muestra el warning de `kds_printer` (`OSError` → `_logger.warning`, verificado en el módulo). Reconectar y reintentar la impresión.

## I16 — Ticket legible en 80 mm
- **Enunciado:** el ticket ESC/POS usa codepage PC437 (`ESC t 0`), envuelve a 48 columnas (24 en negrita) y no corta texto ni rompe acentos/ñ.
- **Riesgo:** comandas ilegibles en cocina = errores de preparación; tickets con caracteres basura.
- **Verificación (QA):** imprimir un producto de nombre largo (>48 caracteres) y una nota con "¿ñandú?" → texto envuelto, acentos correctos, sin truncamiento (constantes `COLS = 48` y `ESC t 0` verificadas en `kds_printer.py`).

## I17 — Atribución por empleado
- **Enunciado:** con `module_pos_hr` activo, toda orden pagada tiene `employee_id` (cajero con PIN).
- **Riesgo:** ventas sin responsable; imposible auditar quién canceló, descontó o cobró.
- **Verificación (SQL, esperado 0 filas en la segunda):**
  ```sql
  SELECT module_pos_hr FROM pos_config WHERE id = 2;  -- esperado: true

  SELECT id FROM pos_order
  WHERE state IN ('paid','done') AND employee_id IS NULL;
  ```

## I18 — Addons de terceros intactos
- **Enunciado:** ningún cambio local vive en addons vendorizados de terceros; todo cambio propio está en `extra-addons/la_recaida_*`.
- **Riesgo:** actualizaciones imposibles de aplicar; parches perdidos al subir de versión; comportamiento no reproducible.
- **Verificación (comando, esperado sin salida):**
  ```bash
  git diff --stat HEAD -- extra-addons/auditlog extra-addons/auto_backup \
    extra-addons/web_dark_mode extra-addons/web_responsive
  ```
  Revisar también que los commits propios no toquen esas rutas (`git log --oneline -- <ruta>`).

## I19 — Secretos fuera del repositorio
- **Enunciado:** `.env`, `config/odoo.conf` y certificados no están versionados; ningún secreto aparece en código, commits ni logs.
- **Riesgo:** credenciales de producción expuestas en GitHub; acceso externo a la BD del bar.
- **Verificación (comando, esperado solo `.env.example` o vacío):**
  ```bash
  git ls-files | grep -E '(^|/)\.env$|(^|/)config/odoo\.conf$|config/nginx/certs/'
  ```
  Revisar hits de `git grep -nE 'admin_passwd|MASTER_PASSWORD'` → solo nombres de variable en entrypoints/ejemplos, nunca valores reales.

## I20 — Escrituras solo por ORM o scripts autorizados
- **Enunciado:** ningún flujo nuevo escribe SQL directo; el MCP `odoo-db` sigue en solo lectura; las mutaciones pasan por ORM, `data/` o scripts idempotentes con `CONFIRM_DESTRUCTIVE=1`.
- **Riesgo:** corrupción de producción sin paso por validaciones ni auditoría; bypass de permisos.
- **Verificación (comandos + revisión):**
  ```bash
  grep -RInE 'cr\.execute|psql' extra-addons/la_recaida_* scripts
  grep -n 'readonly' .omp/dbhub.toml   # esperado: readonly = true
  ```
  Cada hit de `cr.execute` se revisa: solo se admite en scripts de operación idempotentes, nunca en módulos ni controladores.
  Los scripts operativos (`lr_cash_preinstall_align.py`, `fix_tip_product.py`, `close_pos_session.py`) exigen `CONFIRM_DESTRUCTIVE=1` para mutar y permiten `DRY_RUN=1` o solo lectura; `close_pos_session.py` usa `lr_skip_capacity_context()`, no un booleano en contexto.

## I21 — Cobrar, gaveta y cierre son acciones separadas
- **Enunciado:** cobrar ocurre solo desde una orden con productos; la gaveta es secuencial por empleado dentro de la única sesión (`lr.pos.cash.drawer`, una abierta o por contar por sesión) y solo su dueño cobra en efectivo en ella (override de encargado con PIN, registrado); el cierre de turno avisa pendientes sin bloquear (salvo borradores del core); el día solo está completo (`lr_day_complete`) con la sesión cerrada **y** el depósito registrado. La diferencia de gaveta ≠ 0 exige nota (`lr_drawer_require_note`).
- **Riesgo:** un solo botón que cobra o cierra según contexto; efectivo sin responsable; cierre "cuadrado" por decreto.
- **Verificación (tests Odoo):** `TestCashDrawer` (lockdown, override, nota obligatoria) y `TestAdminServices.test_close_checklist_and_drawer_from_console` (checklist, depósito obligatorio, `day_complete`). SQL: ninguna sesión cerrada con depósito registrado tiene `lr_deposit_date` nulo.

## I22 — 86 por ingrediente: oferta, nunca automática
- **Enunciado:** marcar 86 un insumo **nunca** tumba platillos por sí solo: el sistema los lista, el manager confirma y sólo entonces se marcan. El giro inverso tampoco es automático: al reactivar el insumo se ofrecen los platillos que siguen en 86, y sólo los que **no** dependen de otro insumo caído. La cascada directa únicamente agrega marcas; jamás reactiva. Reactivar un platillo por giro inverso exige que ningún otro insumo suyo esté agotado (86 manual o stock bajo mínimo).
- **Nota técnica:** un 86 se escribe como `available_in_pos = false` + `lr_86_manual = true` (el flag protege del 86 automático por stock). Los insumos que no se venden en el POS tienen `available_in_pos = false` **de origen**, así que ese campo por sí solo no significa 86: el bloqueo se decide por `lr_86_manual` o por `lr_min_stock > 0` con stock insuficiente.
- **Riesgo:** vender platillos que la cocina no puede servir (reactivar de más) o dejar platillos caídos para siempre porque nadie recuerda que cayeron por un insumo (reactivar de menos, que es el fallo más frecuente).
- **Verificación (tests Odoo + SQL + QA):** `TestLr86Cascade` (9 casos) y `TestLr86Release` (11 casos) en `la_recaida_inventory`:
  ```bash
  docker compose exec -T odoo sh -c 'odoo -d odoo_pos -r "$USER" -w "$PASSWORD" \
    --test-tags /la_recaida_inventory:TestLr86Cascade --stop-after-init'
  ```
  SQL de platillos caídos por cascada (esperado: cada fila con motivo de insumo):
  ```sql
  SELECT pt.id, pt.name->>'en_US', pt.lr_86_reason
  FROM product_template pt
  WHERE pt.available_in_pos = false AND pt.lr_86_manual
    AND pt.lr_86_reason LIKE '86 por ingrediente:%';
  ```
  QA manual: `docs/_legacy/checklist-cascada-86.md`. El caso que debe fallar si se rompe el invariante: Hamburguesa cae por Carne molida, Queso también está en 86, se reactiva Carne molida → **no** debe ofrecerse reactivar Hamburguesa.
- **Procedencia:** cada 86 deja una causa en `lr.inventory.86` (platillo, insumo, tipo `manual`/`cascada`/`stock`, motivo, usuario, fecha y `released_at`). Un platillo vuelve a la venta sólo cuando no le queda ninguna causa abierta, así que dos insumos agotados y un 86 manual conviven sin pisarse: `lr_86_reason` puede sobrescribirse, las causas no. Quitar el 86 a mano cierra todas las causas del platillo (decisión explícita del manager).
  ```sql
  -- causas abiertas por platillo (esperado: coherente con available_in_pos)
  SELECT c.product_tmpl_id, count(*), array_agg(DISTINCT c.kind)
  FROM lr_inventory_86 c WHERE c.released_at IS NULL GROUP BY 1;
  ```
- **Propiedad (2026-12-16):** los campos `lr_min_stock`, `lr_86_manual` y `lr_86_reason` y la lógica `_lr_recompute_86` viven en `la_recaida_inventory`; `la_recaida_pos_admin` ya no define campos de inventario y `la_recaida_pos_standard` depende de `inventory`.
- **[LÍMITE CONOCIDO]** El 86 automático por stock (`_lr_recompute_86`, en `la_recaida_inventory`) no registra causa en `lr.inventory.86`: esas marcas se evalúan por el criterio de descarte (insumo con `lr_86_manual` o con `lr_min_stock > 0` y stock insuficiente), que se aplica siempre, además de las causas. Las marcas hechas antes de existir `lr.inventory.86` tampoco tienen causa y caen en el mismo criterio.

## I23 — Auditoría inmutable con motivo y aprobador
- **Enunciado:** todo evento de auditoría (`lr.audit.event`) es append-only: no se edita ni se borra, tampoco con `sudo`; cada evento guarda tipo, fecha del hecho, usuario, empleado, motivo tipificado y aprobador cuando el tipo lo exige (`approver_id != employee_id`). La cadena SHA-256 por compañía se verifica antes de entregar evidencia y la retención mínima es de 5 años (`retention_until`); no existe cron de purga. Un catálogo incompleto no puede bloquear el cobro: si falta el tipo, el evento no se escribe y el flujo sigue.
- **Riesgo:** reescribir la historia para ocultar voids, cortesías o faltantes; entregar a un auditor un paquete que ya no coincide con la base; pérdida de evidencia por purgas o "correcciones".
- **Verificación (tests Odoo + SQL + UI):**
  ```bash
  docker compose exec -T odoo sh -c 'odoo -d odoo_pos -u la_recaida_audit \
    --test-tags /la_recaida_audit --stop-after-init --no-http'
  ```
  Cubren el invariante `test_cannot_be_edited_even_with_sudo`, `test_cannot_create_without_the_server_context`, `test_hash_chain_is_continuous`, `test_verification_detects_a_missing_event`, `test_self_approval_is_flagged`, `test_pack_generate_and_verify` y `test_wrong_approval_pin_is_recorded_server_side`.
  El sello se serializa por compañía con `lock_for_update()` y reintentos ante `LockError`; el número de evento es único por compañía (`UNIQUE(company_id, name)`). `_lr_log` crea y sella dentro de un savepoint: si falla, registra el error, revierte solo el evento y devuelve vacío sin detener el cobro, cierre ni cambio de mesa.
  ```sql
  -- eventos sin sello o con retención menor a 5 años (esperado 0 filas)
  SELECT id FROM lr_audit_event
  WHERE hash_self IS NULL OR hash_prev IS NULL
     OR retention_until < (occurred_at::date + interval '5 years');

  -- eventos con aprobador igual al ejecutor cuando el tipo lo exige (esperado 0 filas)
  SELECT e.id FROM lr_audit_event e
  JOIN lr_audit_kind k ON k.id = e.kind_id
  WHERE k.requires_approver
    AND (e.approver_id IS NULL OR e.approver_id = e.employee_id);
  ```
  QA: generar un paquete de evidencia en **Auditoría La Recaída > Paquetes de evidencia** y pulsar **Verificar cadena** → `verified`; alterar una copia del CSV no cambia la base, pero un evento faltante o modificado en Odoo deja el paquete en `failed`. La verificación de la cadena se hace en la app porque el payload canónico incluye campos que no están en la tabla por separado.
- **Procedencia:** decisión del dueño del 2026-12-12 (aprobación del I23 propuesto en `docs/_legacy/raiz/BLUEPRINT_AUDITORIA_REPORTES_LA_RECAIDA.md`), implementada en `extra-addons/la_recaida_audit`.

## Automatización prioritaria

Convertir en test fijo (Odoo `--test-tags` o tour JS): I1, I3, I4, I8, I10, I11, I13, I14, I21, I22
(I22 ya cuenta con `TestLr86Cascade` y `TestLr86Release`; falta el tour de UI. I23 ya está
cubierto por los tests de `la_recaida_audit`).
Las demás quedan como consulta programada de solo lectura o checklist de QA en
`docs/_legacy/historico/qa-final.md` antes de cada entrega.
