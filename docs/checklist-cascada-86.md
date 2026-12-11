# Checklist de QA — cascada de 86 por ingrediente

Verificación manual del diálogo que ofrece marcar 86 los platillos que usan un
ingrediente agotado. Complementa los tests automáticos: éstos cubren el backend,
el checklist cubre lo que sólo se ve en pantalla.

- **Módulo:** `la_recaida_inventory` (backend) + `la_recaida_pos_admin` (UI).
- **Dónde:** POS → Inventario (requiere `point_of_sale.group_pos_manager`).
- **Configuración:** POS id 2, La Recaída Bar.
- **Estado esperado del sistema:** esquema alineado (0 columnas faltantes).

## Precondiciones

1. Recetas **publicadas** (sólo éstas cuentan): Chelada Litro, Chelada Medio,
   Hamburguesa, Quesadilla, Salmón.
2. Platillos dependientes con `available_in_pos = true`. Si ya están 86, el
   diálogo no aparece y eso es correcto, no un fallo.
3. La lista de productos del POS es un snapshot de la carga: un 86 recién hecho
   deja de mostrarse en cajas abiertas hasta que recargan.

Mapa real de dependencias del catálogo actual:

| Ingrediente | Platillos que se caen |
|---|---|
| Carne molida | Hamburguesa |
| Cerveza de barril | Chelada Litro, Chelada Medio |
| Limón | Chelada Litro, Chelada Medio, Salmón |
| Queso | Hamburguesa, Quesadilla |
| Tortilla | Quesadilla |
| Pan de hamburguesa | Hamburguesa |
| Salmón (ingrediente) | Salmón |

## Caso 1 — Un dependiente, cancelar

Inventario → **Carne molida** → interruptor 86.

- [ ] Toast `Producto marcado como 86.`
- [ ] Diálogo con título `Marcar platillos relacionados`.
- [ ] Cuerpo: `Carne molida se usa en: Hamburguesa. ¿Marcarlos también como 86?`
- [ ] Botón de confirmación `Marcar 86`.
- [ ] Al cancelar: **Hamburguesa sigue disponible**; sólo Carne molida quedó 86.
- [ ] La lista se recargó y Carne molida aparece como 86.

Es la prueba recomendada en horario de servicio: valida la detección sin tumbar
ningún platillo.

## Caso 2 — Varios dependientes (dos categorías)

Inventario → **Limón** → 86.

- [ ] Cuerpo: `Limón se usa en: Chelada Litro, Chelada Medio, Salmón. ¿Marcarlos también como 86?`
- [ ] Los tres nombres aparecen separados por coma, en ese orden.

El caso de Limón es el que justifica la función: un insumo, tres platillos, dos
categorías distintas.

## Caso 3 — Confirmar la cascada

En el diálogo del caso 2, pulsar `Marcar 86`.

- [ ] Toast `3 platillo(s) marcados como 86.`
- [ ] Los tres platillos salen de la lista de productos disponibles.
- [ ] Cada uno quedó con `available_in_pos = false`, `lr_86_manual = true` y
      `lr_86_reason = "86 por ingrediente: Limón"`.

Verificación de sólo lectura:

```sql
select pt.name->>'en_US', pp.available_in_pos, pp.lr_86_manual, pp.lr_86_reason
from product_product pp
join product_template pt on pt.id = pp.product_tmpl_id
where pt.name->>'en_US' in ('Chelada Litro','Chelada Medio','Salmón');
```

## Caso 4 — Negativos: el diálogo no debe aparecer

- [ ] **Caguama**: no es ingrediente de ninguna receta publicada → sin diálogo.
- [ ] **T-Bone**: ídem.
- [ ] **Cualquier cóctel** (Cantarito, Clericot, Gin, Mojitos, Paloma): ídem.
- [ ] **Carne molida con Hamburguesa ya 86** → sin diálogo (no hay pendientes).
- [ ] Receta existente pero en **borrador** → sin diálogo.

## Caso 5 — Idempotencia

Repetir el 86 del mismo ingrediente cuando sus dependientes ya están 86.

- [ ] No se duplica ninguna marca.
- [ ] El backend reporta `updated: 0` y ningún cambio en la BD.

## Caso 6 — El 86 automático no revierte el manual

Con la cascada aplicada, dejar que el stock del ingrediente suba por encima del
mínimo y correr el recálculo de 86 automático.

- [ ] Los platillos marcados por cascada **siguen** 86 (los protege `lr_86_manual`).
- [ ] Reactivarlos exige quitarlos a mano desde Inventario.

## Caso 7 — Giro inverso: reactivar el insumo

Con un platillo marcado por cascada (por ejemplo Hamburguesa por Carne molida),
reactivar el insumo desde Inventario.

- [ ] Toast `Producto reactivado.`
- [ ] Diálogo con título `Reactivar platillos relacionados`.
- [ ] Cuerpo: `Carne molida vuelve a estar disponible y estos platillos siguen 86: Hamburguesa. ¿Reactivarlos también?`
- [ ] Botón de confirmación `Reactivar`.
- [ ] Al cancelar: Hamburguesa **sigue** en 86.
- [ ] Al confirmar: toast `1 platillo(s) reactivados.` y Hamburguesa vuelve a la lista con `available_in_pos = true`, `lr_86_manual = false`, `lr_86_reason = false`.

### Cuándo el giro inverso no debe ofrecer nada

- [ ] El platillo **no está en 86** → sin diálogo.
- [ ] El platillo depende de **otro insumo todavía en 86** → no aparece en la
      lista, y si era el único candidato, no hay diálogo.
- [ ] El insumo no participa de ninguna receta publicada → sin diálogo.

La prueba con el catálogo real: se cae Hamburguesa por Carne molida, luego se
marca 86 Queso (que también usa) y se reactiva Carne molida → **no debe ofrecer
reactivar Hamburguesa**, porque sigue sin queso.

### Procedencia: por qué la oferta es precisa

Cada 86 deja una causa en `lr.inventory.86` (platillo, insumo, tipo, motivo,
usuario, fecha). La oferta sólo incluye platillos cuya causa abierta es el
insumo que se está reactivando y que no tienen ninguna otra causa vigente.

- [ ] Marcar a mano un platillo (`Marcado en el POS`) y luego reactivar un
      insumo suyo → **no** aparece en la oferta, porque la causa manual sigue abierta.
- [ ] Quitar el 86 a mano cierra **todas** las causas del platillo, incluidas
      las de insumos que siguen agotados.
- [ ] Las marcas anteriores al registro de causas (o las del 86 automático por
      stock) no tienen fila: se evalúan por descarte de insumos bloqueados.

Consulta de causas abiertas (sólo lectura):

```sql
SELECT c.product_tmpl_id, c.kind, c.source_tmpl_id, c.reason, c.marked_at
FROM lr_inventory_86 c WHERE c.released_at IS NULL ORDER BY c.marked_at DESC;
```

## Cómo revertir una prueba

Inventario → el platillo → interruptor 86 (reactivar) → toast
`Producto reactivado.`

Verificado en `la_recaida_pos_admin/models/pos_config.py` (`lr_inventory_save`):
reactivar deja `available_in_pos = true`, `lr_86_manual = false` y
`lr_86_reason = false`. El motivo anterior no se conserva en el producto; si se
necesita la traza, está en `auditlog`.

## Cobertura automática (backend)

`extra-addons/la_recaida_inventory/tests/test_86_cascade.py` — 9 casos, 0 fallos
(última corrida: 2026-12-11, `0 failed, 0 error(s) of 9 tests`):

- `test_impact_lists_sold_products_using_ingredient` — el impacto lista los
  productos vendidos que usan el ingrediente.
- `test_impact_is_empty_without_published_recipe` — sin receta publicada, 0.
- `test_cascade_marks_dependents_as_manual_86` — la cascada escribe los tres
  campos (`available_in_pos`, `lr_86_manual`, `lr_86_reason`).
- `test_cascade_does_not_touch_the_ingredient` — el ingrediente no se modifica
  por la cascada.
- `test_cascade_only_affects_products_that_use_the_ingredient` — no toca
  platillos ajenos.
- `test_cascade_is_idempotent` — segunda corrida no cambia nada.
- `test_cascade_ignores_archived_sold_product` — un vendido archivado no entra.
- `test_impact_requires_manager` — el impacto exige manager.
- `test_cascade_requires_manager` — la cascada exige manager.

Giro inverso — `extra-addons/la_recaida_inventory/tests/test_86_release.py`, 11
casos, 0 fallos:

- impacto lista el platillo que quedó en 86;
- impacto vacío si nada está en 86;
- impacto vacío sin receta publicada;
- impacto excluye el platillo bloqueado por otro insumo;
- reactivar limpia `lr_86_manual` y `lr_86_reason`;
- reactivar es idempotente;
- no reactiva platillos con otro insumo caído;
- no toca platillos ajenos al insumo;
- no reactiva el insumo;
- permiso de manager en impacto y en reactivación.

No cubierto automáticamente: el conteo de `pending` con dependientes ya en 86,
receta en borrador (se asume por la ausencia de versión publicada), el texto del
motivo por defecto, el aislamiento por compañía y el diálogo de la UI.

Comando:

```bash
docker compose exec -T odoo sh -c 'odoo -d odoo_pos -r "$USER" -w "$PASSWORD" \
  --test-tags /la_recaida_inventory:TestLr86Cascade --stop-after-init'
```

Nota: al correr sobre `odoo_pos` el proceso intenta abrir el puerto 8069, que ya
ocupa el contenedor; registra un `OSError: Address already in use` y continúa.
No es un fallo de los tests.

## Lo que ningún test cubre

- El texto del botón de cancelar: `ConfirmationDialog` es del addon `web`, que no
  está en `reference/odoo-20.0/`, así que su etiqueta por defecto no se pudo
  verificar en fuente.
- La apariencia del diálogo (ancho, tipografía, comportamiento táctil).
- Que el cajero vea desaparecer el platillo sin recargar la caja.
