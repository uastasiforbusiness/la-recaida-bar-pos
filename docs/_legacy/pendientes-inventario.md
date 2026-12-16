# Pendientes del módulo `la_recaida_inventory`

| | |
|---|---|
| **Documento** | Brechas y trabajo restante del inventario POS |
| **Fecha** | 2026-12-10 |
| **Estado del módulo** | `20.0.1.0.0`, instalado en producción (`odoo_pos`), inventario **activo con piloto cargado** |
| **Alcance cerrado** | Fases 1–5 del `BLUEPRINT_INVENTARIO_POS_LA_RECAIDA.md` |
| **Referencias** | `BLUEPRINT_INVENTARIO_POS_LA_RECAIDA.md` §16, `docs/pos-invariantes.md`, `skill://odoo-pos-20` |
| **Prioridad vigente** | [`docs/historico/plan-inventario-completo.md`](historico/plan-inventario-completo.md) (2026-12-11): ordena el trabajo por P0–P3 y decide qué módulos de Odoo activar |

---

## 1. Qué está entregado (fases 1–5)

- Recetas versionadas e inmutables (`lr.recipe`, `lr.recipe.version`, `lr.recipe.line`) con snapshot congelado por evento.
- Consumo idempotente al pasar a “En preparación” (`lr.consume.event`, clave única por línea/tipo/secuencia).
- Deltas positivos, merma proporcional en delta negativo, recall con reversión, cancelación después de preparar.
- Convivencia con división de cuenta, reembolsos y `pos_stock`; el inventario nunca bloquea KDS ni cobro.
- Mermas manuales y derivadas del consumo (`lr.waste`), conteos físicos (`lr.inventory.count`) con rechazo de hojas desactualizadas.
- Mínimos/86 recalculados al consumir y consola de encargado en el POS.
- Costo estimado y margen de receta (`cost_estimated`, `margin`, `margin_pc`) y menú “Costeo de barra” — esto pertenece a la **fase 2**, no a la fase 7.
- Suite Python: 54 pruebas (`/la_recaida_inventory`), 0 fallos, en `odoo_pos_staging`.

---

## 2. Fase 6 — Compras, lotes, transferencias y valoración

**Entregable del blueprint:** “Recepción → consumo trazable de punta a punta.”

### 2.1 Lo que existe hoy

- El consumo crea `stock.move` + `stock.move.line` desde la ubicación de barra/cocina hacia la ubicación virtual de consumo; no hay picking ni recepción.
- Las mermas manuales generan un movimiento a la ubicación de pérdida de inventario.
- La valoración de todas las categorías es `standard` / `periodic`: **ningún movimiento genera asiento contable**.
- El costo de receta usa solo `standard_price` del ingrediente.

### 2.2 Lo que falta

| Brecha | Detalle |
|---|---|
| Compras y recepciones | No hay órdenes de compra, recepciones ni costo de entrada. El blueprint excluye la facturación de proveedor; solo pide registrar la recepción. |
| Lotes y series | Las líneas de movimiento se crean sin `lot_id`. Un ingrediente con `tracking` distinto de `none` no se puede consumir correctamente hoy. |
| FIFO por lote | No hay selección de lote ni política FIFO/FEFO al consumir. El blueprint lo deja fuera del piloto, pero es requisito para trazabilidad real. |
| Transferencias internas | No hay traspaso barra ↔ cocina ↔ almacén; cada estación descuenta de su ubicación fija. |
| Valoración `real_time` | Sin FIFO/AVCO ni asientos por consumo (cuenta de consumo vs. valoración de stock). |
| Conteos con lote | `lr.inventory.count` asume un quant por producto/ubicación: `_lr_apply_lines` toma `quants[:1]`. Con lotes o paquetes el conteo debe ser por lote. |

### 2.3 Tareas propuestas

1. **Recepción básica:** picking de entrada con costo unitario; actualizar `standard_price` o iniciar capas FIFO según la decisión de valoración.
2. **Lotes:** activar `tracking` en los ingredientes que lo requieran; propagar `lot_id` desde la recepción al `stock.move.line` de consumo; definir política de selección (FIFO/FEFO/manual).
3. **Transferencias internas:** picking interno entre almacén, barra y cocina; el consumo sigue saliendo de la ubicación de estación.
4. **Valoración:** decidir `real_time` por categoría; verificar el volumen de asientos (~1,600 movimientos/día estimados) antes de activar; conciliar con el cierre de sesión (I11, I12 no se tocan).
5. **Conteos por lote:** agregar `lot_id` a `lr.inventory.count.line` y aplicar por quant exacto.
6. **Pruebas:** recepción → consumo → merma → conteo con lote, y conciliación de valoración.

### 2.4 Decisiones pendientes

- Método de valoración por categoría (mantener `standard` vs. `real_time`).
- Política de lote: FIFO automático, FEFO por caducidad o selección manual en recepción.
- Si el costo de receta debe pasar de `standard_price` a costo real por capa.

### 2.5 Riesgos

- Activar `real_time` sin revisar el volumen puede llenar `account.move` y degradar el cierre de sesión.
- El consumo actual no bloquea por lote: con `tracking` activo y sin este trabajo, el stock por lote queda inconsistente.

---

## 3. Fase 7 — Reportes

**Entregable del blueprint:** “Variación teórico vs. físico del piloto < umbral definido.”

### 3.1 Lo que existe hoy

- Costeo de barra: `cost_estimated`, `sale_price`, `margin`, `margin_pc` por receta.
- Listados operativos: eventos de consumo, mermas, conteos y consola de inventario con stock por ingrediente y estado 86.

### 3.2 Lo que falta

| Brecha | Detalle |
|---|---|
| Variación teórico vs. físico | No hay reporte que compare consumo teórico (recetas × ventas) contra conteo físico y merma del periodo. |
| Umbral de variación | No existe parámetro de tolerancia ni alerta cuando la variación lo supera. |
| Consumo y merma por periodo | Los listados son operativos; faltan agregados por día/semana/estación/ingrediente. |
| Costo real vs. estimado | No hay comparativo entre costo estimado de receta y costo real de consumo (depende de fase 6). |
| Exportación | Sin reporte imprimible/exportable para el corte del piloto. |

### 3.3 Tareas propuestas

1. **Reporte de variación:** vista SQL o script report con columnas: ingrediente, consumo teórico, consumo real (movimientos), merma, conteo físico, diferencia y porcentaje.
2. **Parámetro de umbral:** `ir.config_parameter` o campo en `pos.config` con el porcentaje aceptado; resaltar filas que lo excedan.
3. **Agregados:** filtros por rango de fechas, estación y categoría; totales por ingrediente y por receta.
4. **Costo:** margen por receta ya existe; agregar costo real cuando la fase 6 esté cerrada.
5. **Exportación:** PDF/XLSX del reporte de variación para el acta del piloto.

### 3.4 Decisiones pendientes

- Definir el umbral (por ingrediente o global) y el periodo de corte (diario/semanal).
- Fuente del “consumo real”: movimientos de `stock.move` o eventos `lr.consume.event` (recomendado: movimientos, para incluir mermas manuales).

---

## 4. Pendientes menores y deuda técnica

| Tema | Estado | Acción |
|---|---|---|
| T17 (tour JS mesa → KDS → cobro → cierre) | No cubierto en Python; el blueprint lo deja como tour de plantilla core | Agregar tour cuando se toque el frontend |
| Secuencias globales (`company_id = False`) | Decisión para una sola compañía | Si se opera multi-compañía, crear secuencias por compañía o incluir el código de compañía en el prefijo |
| Conteo con varios quants | Aplica a `quants[:1]` | Resolver junto con lotes (fase 6) |
| `is_current` en `lr.pos.menu` | Búsqueda en memoria | Optimizar solo si el catálogo de menús crece |
| Arreglos en `la_recaida_pos_config` (orden del manifest y `_search_is_current`) | En el árbol de trabajo, **sin commitear** (mezclados con el WIP del usuario) | Commitear con el WIP de configuración; sin ellos una instalación limpia falla |

---

## 5. Activación del piloto (configuración, no código)

**Estado: cargado en producción el 2026-12-10** con `scripts/la_recaida_inventory_pilot.py`.

- POS 2 (`La Recaída Bar`): `lr_inventory_enabled = True`, `lr_shortage_policy = allow_warn`.
- Ubicaciones: `WH/Stock/Barra` y `WH/Stock/Cocina` (internas, creadas por el script).
- Productos vendidos convertidos a no almacenables (D1): Chelada Litro, Chelada Medio, Hamburguesa, Quesadilla y Salmón.
- Recetas publicadas (v1): Chelada Litro, Chelada Medio, Hamburguesa (merma 5% en carne), Quesadilla y Salmón.
- Ingredientes creados con código `LR-PILOT-*` y costo estimado editable.

Pendiente de operación:

1. Cargar existencias iniciales de ingredientes en Barra/Cocina (conteo o recepción). Sin stock, el primer consumo deja negativo y `allow_warn` lo permite.
2. Correr un turno de prueba: preparar, dividir cuenta, recall, cancelar y contar; revisar eventos, mermas y 86.
3. Ajustar costos de ingredientes si cambian los proveedores.
4. Revisar con el dueño el umbral de variación antes de construir la fase 7.

Nota: el script es idempotente. Si una receta ya tiene versión publicada, no la reescribe; los cambios de receta se hacen creando una versión nueva desde la UI.

---

## 6. Orden sugerido

1. Cerrar el piloto de las fases 1–5 con datos reales.
2. Definir umbral y periodo de corte (fase 7) con esos datos.
3. Construir el reporte de variación (fase 7), que no toca flujos.
4. Decidir valoración y lotes; ejecutar fase 6 al final, porque cambia la contabilidad del consumo.
