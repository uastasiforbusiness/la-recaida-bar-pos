# Menu engineering inicial — La Recaída (datos reales del POS 2)

| | |
|---|---|
| **Fecha** | 2026-12-11 |
| **Fuente** | BD `odoo_pos`, solo `SELECT` (MCP/psql de lectura). Sin escrituras |
| **Método** | Kasavana & Smith: margen de contribución × popularidad, por categoría, regla del 70 % |
| **Estado** | **Parcial y no concluyente.** Se calcula lo que los datos permiten y se declara lo que falta |

---

## 1. Qué se pudo calcular y qué no

| Insumo | Requerido | Disponible | Consecuencia |
|---|---|---|---|
| Precio de carta | Los 23 | **23** | ✅ eje de precio completo |
| Costo por producto | Los 23 | **5** (por receta publicada) | ⚠️ margen solo en 5 |
| `standard_price` en el producto vendido | 23 | **0** | ❌ no hay costo directo |
| Recetas publicadas | — | **5** | sirven como costo, no como respaldo general |
| Ventas | ≥ 4 semanas | **6 órdenes `done`, 15 unidades, 3 días** | ❌ mix no representativo |

**Conclusión dura:** no se puede cerrar una matriz de menu engineering con estos datos. Lo que sigue es el cálculo exacto de lo que sí existe, para que el método quede montado y se rellene solo cuando haya costos y ventas.

---

## 2. Estructura de precios (verificada, 23 productos activos)

### Cervezas (8)

| Producto | Precio (IVA incl.) | Precio neto | Costo receta | Margen $ | Margen % |
|---|---|---|---|---|---|
| Cubeta 12 Medias | 399.00 | 343.97 | — | — | — |
| Cubeta 5 Medias | 199.00 | 171.55 | — | — | — |
| Michelada 1 Litro | 110.00 | 94.83 | — | — | — |
| Chelada Litro | 95.00 | 81.90 | 36.76 | **45.14** | **55.1 %** |
| Caguama | 70.00 | 60.34 | — | — | — |
| Michelada Medio | 60.00 | 51.72 | — | — | — |
| Chelada Medio | 55.00 | 47.41 | 18.46 | **28.95** | **61.1 %** |
| Cerveza Media | 40.00 | 34.48 | — | — | — |

### Alimentos (4 activos)

| Producto | Precio (IVA incl.) | Precio neto | Costo receta | Margen $ | Margen % |
|---|---|---|---|---|---|
| T-Bone | 320.00 | 275.86 | — | — | — |
| Salmón | 260.00 | 224.14 | 84.45 | **139.69** | **62.3 %** |
| Hamburguesa | 165.00 | 142.24 | 42.15 | **100.09** | **70.4 %** |
| Quesadilla | 85.00 | 73.28 | 15.50 | **57.78** | **78.8 %** |

### Litros y medios litros (10)

Cantarito, Clericot, Gin, Mojitos y Paloma: **1 L = 180.00**, **1/2 L = 95.00**. Sin costo ni receta.

### Fuera de categoría

`Propina` (1.00) — es producto de servicio, no artículo de carta (coherente con la regla 7 del plan).

---

## 3. Mix real (6 órdenes `done`, 2026-12-06 → 2026-12-09)

| Producto | Categoría | Unidades | Venta con IVA | % del mix de su categoría |
|---|---|---|---|---|
| Cerveza Media | Cervezas | 4 | 160.00 | 80 % |
| Hamburguesa | Alimentos | 3 | 495.00 | 30 % |
| Quesadilla | Alimentos | 3 | 255.00 | 30 % |
| Alitas | Alimentos | 2 | 290.00 | 20 % |
| T-Bone | Alimentos | 1 | 320.00 | 10 % |
| Salmón | Alimentos | 1 | 260.00 | 10 % |
| Cubeta 12 Medias | Cervezas | 1 | 399.00 | 20 % |

Totales: Alimentos 10 unidades (66.7 %), Cervezas 5 unidades (33.3 %). Litros y medios litros: **0 ventas**.

**Anomalía detectada:** `Alitas` se vendió 2 veces, pero hoy tiene `available_in_pos = false` y `active = true`; además existen dos copias archivadas (ids 240 y 263). Es un producto que salió de la carta sin registro de por qué, y que sigue apareciendo en el histórico de ventas. Es exactamente el caso que P0.1 del plan debe hacer visible.

---

## 4. Umbrales y clasificación

Regla de popularidad: `(100 / n.º de artículos de la categoría) × 70 %`.

| Categoría | Artículos | Umbral | Vendidos | Clasificables |
|---|---|---|---|---|
| Cervezas | 8 | **8.75 %** | 2 | 0 (sin costo en los vendidos) |
| Alimentos | 4 | **17.5 %** | 5 (uno fuera de carta) | 3 de 5 |
| Litros | 5 | 14 % | 0 | 0 |
| Medios litros | 5 | 14 % | 0 | 0 |

### Alimentos

Margen de contribución medio (ponderado por unidades vendidas, solo artículos con costo): **87.61**.

| Producto | Popularidad | ¿Popular? | MC | vs. media | Cuadrante |
|---|---|---|---|---|---|
| Hamburguesa | 30 % | Sí | 100.09 | +12.48 | **Estrella** |
| Quesadilla | 30 % | Sí | 57.78 | −29.83 | **Caballo de batalla** |
| Salmón | 10 % | No | 139.69 | +52.08 | **Enigma** |
| T-Bone | 10 % | No | — | — | sin clasificar (sin costo) |
| Alitas | 20 % | Sí | — | — | sin clasificar y **fuera de carta** |

### Cervezas

Ninguno de los dos vendidos tiene costo, así que no hay eje de margen. Solo se puede observar la estructura:

| Comparación | Precio | Costo | Margen $ | Margen por ml |
|---|---|---|---|---|
| Chelada 1 L (900 ml) | 95.00 | 36.76 | 45.14 | **0.0502 / ml** |
| Chelada 1/2 L (450 ml) | 55.00 | 18.46 | 28.95 | **0.0643 / ml** |

El medio litro deja **28 % más margen por mililitro** que el litro, aunque menos margen absoluto por venta. Es el tipo de decisión que el plan debería poner en la vista previa y que hoy no está en ninguna pantalla.

---

## 5. Hallazgos de precio que no necesitan costo

Estos salen de la lista de precios sola y son accionables hoy:

1. **`Cubeta 5 Medias` casi no descuenta.** 199.00 contra 5 × 40.00 = 200.00 → **−0.5 %**. La `Cubeta 12` descuenta **16.9 %** (399 vs. 480). O el precio de la cubeta de 5 está mal, o el descuento no es un descuento.
2. **La caguama es más barata que dos medias.** 70.00 contra 80.00 → **−12.5 %**. Si es intencional, está bien; si no, se está empujando al cliente al formato de menor ticket.
3. **El medio litro tiene recargo sistemático:** +5.6 % en cócteles (2 × 95 = 190 vs. 180), +15.8 % en chelada, +9.1 % en michelada. Es consistente, así que parece política y no error; conviene dejarlo escrito para que nadie lo “corrija” por accidente.
4. **Los 10 productos de litros/medios no tienen costo ni receta.** Su margen es una incógnita total, y son la mitad de la carta de bebidas preparadas.

---

## 6. Límites del cálculo

- **15 unidades en 6 órdenes** de 3 días. Cualquier conclusión de popularidad es ruido estadístico, no señal.
- **19 de 23 productos sin costo.** El eje de margen está vacío para el 83 % de la carta.
- El costo por receta se tomó de `lr.recipe.version` publicada, sumando `qty × (1 + merma%) × standard_price` del ingrediente, **sin conversión de unidad**: las 5 recetas usan la misma unidad que el costo del ingrediente (g, ml, Units), así que no hay distorsión aquí, pero el cálculo general sí necesita la conversión que hace el ORM.
- El costo por receta **no incluye** mano de obra, merma de servicio ni empaque. Es costo de insumos, no costo total.
- El margen de contribución medio de Alimentos se calculó solo con los 3 artículos que tienen costo y sus unidades; no es el promedio de los 5.

---

## 7. Qué falta para que esto sea un menu engineering de verdad

En orden de bloqueo:

1. **Cargar costo a los 18 productos sin receta.** Sin esto no hay matriz. Es la misma dependencia que la vista previa de margen del plan (§P1.1).
2. **Acumular 4–8 semanas de ventas reales.** El POS tiene 3 días de pruebas.
3. **Corregir o justificar la `Cubeta 5`.**
4. **Decidir qué pasa con `Alitas`** y cerrar la brecha entre “archivado”, “no disponible” y “fuera de carta”.
5. Repetir el cálculo por categoría, no global, en cuanto haya volumen.

---

## 8. Propuesta de precios de cervezas (Cubeta 5 y Caguama)

### 8.1 La escalera actual

| Formato | Precio | Neto | Por cerveza | Descuento vs. media |
|---|---|---|---|---|
| Cerveza Media (1) | 40.00 | 34.48 | 40.00 | — |
| Caguama | 70.00 | 60.34 | — | — |
| Cubeta 5 | 199.00 | 171.55 | 39.80 | **−0.5 %** |
| Cubeta 12 | 399.00 | 343.97 | 33.25 | **−16.9 %** |

Dos incoherencias, ambas verificables sin costo:

- **La cubeta de 5 no descuenta.** 199 contra 5 × 40 = 200 deja **1 peso** de ahorro. La de 12 deja 81 pesos. O está mal el precio o el cliente no tiene razón para llevarse la de 5.
- **La caguama es más barata que dos medias.** 70 contra 80, un −12.5 %. Si el formato es mayor, el precio debería serlo también, o el descuento debería ser explícito y no un accidente de redondeo.

### 8.2 Propuesta

| Producto | Hoy | Propuesto | Δ precio | Δ neto | Efecto en escalera |
|---|---|---|---|---|---|
| Cubeta 5 Medias | 199.00 | **185.00** | −14.00 | −12.07 | −7.5 % vs. media; la de 12 sigue siendo la mejor por cerveza |
| Caguama | 70.00 | **79.00** | +9.00 | +7.76 | Sigue por debajo de 2 medias (79 < 80), ahora con 12.9 % de recuperación |

**Por qué 185 y no 179:** el descuento tiene que crecer con el volumen. Con 185 queda 7.5 % (5) < 16.9 % (12), una escalera monótona. Con 179 (−10.5 %) la diferencia entre 5 y 12 se estrecha y se devalúa la cubeta grande. 179 queda como alternativa agresiva si se quiere empujar la rotación de la de 5.

**Por qué 79 y no 85:** 85 rompe la promesa “la caguama es más barata que dos medias” (85 > 80), que es la razón por la que el cliente la elige. 79 corrige la fuga sin cambiar la propuesta de valor. Si el objetivo es reposicionar la caguama como formato premium, el salto debe ser deliberado y comunicado, no un ajuste de 2 pesos.

### 8.3 Efecto en margen

El **cambio** de margen por unidad es exacto y no depende del costo: −14.00 en la cubeta de 5, +9.00 en la caguama (netos: −12.07 y +7.76). Lo que necesita costo es el **margen resultante**. Con el único costo documentado —cerveza de barril a **0.04 $/ml**— y volúmenes ilustrativos (media 355 ml; caguama 940 ml o 1.2 L):

| Producto | Costo supuesto | Margen hoy | Margen propuesto |
|---|---|---|---|
| Cerveza Media | 14.20 | 20.28 (58.8 %) | — |
| Cubeta 5 @ 199 → 185 | 71.00 | 100.55 (58.6 %) | **88.48 (55.5 %)** |
| Cubeta 12 | 170.40 | 173.57 (50.5 %) | — |
| Caguama @ 70 → 79 (940 ml) | 37.60 | 22.74 (37.7 %) | **30.50 (44.8 %)** |
| Caguama @ 70 → 79 (1.2 L) | 48.00 | 12.34 (20.5 %) | **20.10 (29.5 %)** |

La cubeta de 5 queda con **mejor margen porcentual que la de 12** (55.5 % vs. 50.5 %) incluso después de bajar el precio: el descuento adicional se paga con volumen, no con margen.

El hallazgo que no depende de la propuesta: **la caguama es el peor margen de la línea de cerveza** en cualquiera de los dos volúmenes razonables (20.5 %–37.7 %), muy por debajo de la media (58.8 %). A 70 pesos, con 1.2 L, deja 12 pesos por unidad. Si se decide dejarla como imán de volumen, debe ser una decisión escrita, no un precio heredado.

### 8.4 Cómo aplicarlo

1. Cargar el costo real de `Cerveza Media` y `Caguama` con `scripts/load_product_costs.py` (hoy ambos entran como `SIN DATO`). Sin eso, todo margen de esta sección es ilustrativo.
2. Verificar el volumen real de la caguama y de la media: es el dato que decide entre 79 y una corrección mayor.
3. Aplicar los dos cambios desde Carta, con motivo, para que queden en auditoría. El cambio masivo con vista previa de margen (P1.1) todavía no existe.

---

## 9. Reproducir el cálculo (solo lectura)

```sql
-- costo por receta publicada
select pt.name->>'en_US' vendido, pt.list_price,
       round((pt.list_price/1.16)::numeric,2) precio_neto,
       round(sum(l.qty*(1+coalesce(l.waste_pc,0)/100)
             *(ing.standard_price->>'1')::numeric)::numeric,2) costo_receta
from lr_recipe_line l
join lr_recipe_version rv on rv.id=l.version_id and rv.state='published'
join product_product sp on sp.id=rv.product_id
join product_template pt on pt.id=sp.product_tmpl_id
join product_product ing on ing.id=l.ingredient_id
group by pt.id, pt.name, pt.list_price;

-- mix por producto y categoría
select pt.name->>'en_US' producto,
       coalesce(pc.name->>'en_US','(sin categoria)') categoria,
       sum(pol.qty) unidades, sum(pol.price_subtotal_incl) venta
from pos_order_line pol
join pos_order po on po.id=pol.order_id and po.state='done'
join product_product pp on pp.id=pol.product_id
join product_template pt on pt.id=pp.product_tmpl_id
left join pos_category_product_template_rel r on r.product_template_id=pt.id
left join pos_category pc on pc.id=r.pos_category_id
where pol.product_id is not null
group by 1,2 order by 3 desc;
```

Notas de esquema verificadas en esta base: `standard_price` vive en `product_product` y es `jsonb` con la compañía como clave (`{"1": 0.04}`); `product_taxes_rel` usa `prod_id`; los nombres están en `{"en_US": ...}`; la relación de categorías es `pos_category_product_template_rel`.
