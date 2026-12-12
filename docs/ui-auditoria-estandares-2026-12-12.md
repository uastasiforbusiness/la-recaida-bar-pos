# Estándares de UI aplicados a la auditoría del POS

Fecha: 2026-12-12 · Módulo: `la_recaida_audit` · Complementa `docs/investigacion-auditoria-ui.md`

Revisión de fuentes públicas y lo que se aplicó al panel *Auditoría* de la consola del
encargado.

## 1. Lo que hace la industria

| Producto | Entrada | Filtro de fecha | Drill-down | Export | Fuente |
|---|---|---|---|---|---|
| Toast (Cash & loss) | Pestañas por informe y tabla de detalle | Día/semana/mes/rango + *Update* | Clic en la fila abre la orden | XLS/CSV/PDF | [Excepciones](https://support.toasttab.com/en/article/Exceptions-Report-Overview?lang=en_US) |
| SpotOn (Audit Log) | Tabla plana, más reciente primero | Abre en **Hoy**, con presets y *Clear all* | Clic en la fila abre la orden | CSV, columnas visibles o todas | [Audit Log](https://help.spoton.com/space/SK/5611945988/Audit+Log+%7C+SpotOn+Dashboard) |
| TouchBistro (Audit) | Sub-informes con *Show Week / Show Day* + detalle | Semana/día/calendario | Cambia a vista detallada | CSV/XLSX/PDF | [Audit Reports](https://help.touchbistro.com/s/article/audit-reports?language=en_US) |
| Lightspeed K | Tabla plana por informe | Abre en **hoy** | Parcial | CSV + PDF | [Cancelaciones](https://k-series-support.lightspeedhq.com/hc/en-us/articles/4403189318043-Cancellations-and-Corrections-report) |
| Oracle Simphony | Grid con orden y filtro, más reciente arriba | Última hora hasta dos semanas | Sí | — | [Audit Trail](http://docs.oracle.com/en/industries/food-beverage/simphony/19.8/simcg/c_audit_trail_search_results.htm) |

Patrón repetido: **tabla plana primero**, filtro de fecha arriba a la derecha, más reciente
primero, columnas de motivo y aprobador, y clic en la fila para llegar a la cuenta. El umbral
de voids/comps se usa para **alertar**, no para bloquear: Oracle lo calcula como +50 % sobre
el promedio de 6 semanas previas ([Alerts](http://docs.oracle.com/en/industries/food-beverage/back-office/20.1/inmqr/c_alerts.htm)).

## 2. Reglas de accesibilidad y de tabla

- Encabezados con `<th scope="col">` y `<caption>`: WCAG 1.3.1
  ([Info and Relationships](https://www.w3.org/WAI/WCAG22/Understanding/info-and-relationships)).
- Contraste 4.5:1 en texto y 3:1 en bordes e indicadores: WCAG 1.4.3 y 1.4.11.
- El color no puede ser el único indicador de estado: WCAG 1.4.1
  ([Use of Color](https://www.w3.org/WAI/WCAG22/Understanding/use-of-color.html)). Carbon pide
  forma + color + etiqueta de texto ([status indicators](https://www.carbondesignsystem.com/building-blocks/core/patterns/status-indicators)).
- Foco visible y no limitado en el tiempo: WCAG 2.4.7.
- Objetivo táctil mínimo 24×24 px (WCAG 2.5.8); para uso cómodo con dedo, 44×44 px
  ([Material](https://m3.material.io/foundations/designing/structure), [NN/g](https://www.nngroup.com/articles/touch-target-size/)).
- Encabezado de tabla fijo al hacer scroll, sin tapar la fila con foco: NN/g
  ([Mobile Tables](https://www.nngroup.com/articles/mobile-tables)) y WCAG 2.4.11.
- Números a la derecha, misma precisión, cifras de ancho fijo
  ([Analysis Function](https://analysisfunction.civilservice.gov.uk/policy-store/data-visualisation-tables)).
- Estado vacío escrito y distinto del error: NN/g
  ([Empty States](https://www.nngroup.com/articles/empty-state-interface-design)).

## 3. Lo que se aplicó

| Cambio | Regla |
|---|---|
| Columna **Gravedad** con texto (Crítico / Advertencia / Informativo) además del color de la fila | WCAG 1.4.1 |
| Columna **Cuenta** para ver la orden sin salir del panel | Patrón Toast/SpotOn |
| Importe alineado a la derecha y con cifras tabulares | Tablas numéricas |
| `<caption>` oculto, `scope="col"` en cada encabezado | WCAG 1.3.1 |
| Encabezado fijo, alto máximo 55 vh con scroll | NN/g, WCAG 2.4.11 |
| Botones de periodo de 44 px de alto y 64 px de ancho, con `aria-pressed` | WCAG 2.5.8 |
| Anillo de foco de 2 px | WCAG 2.4.7 |
| Carga con `role="status"` y error con `role="alert"` | WCAG 4.1.3 |
| Estado vacío que nombra el periodo y sugiere qué revisar | NN/g |
| Motivo con salto de línea y ancho máximo; el resto sin salto | Legibilidad en 15" |

## 4. Pendiente

- Botones **CSV y PDF** dentro del panel del POS. Hoy el export vive en Odoo
  (*Auditoría La Recaída → Resumen de auditoría*). La industria los pone junto a la tabla y
  respetando los filtros aplicados.
- Formato de moneda con `Intl.NumberFormat('es-MX')`: hoy se usa el símbolo de la compañía.
- Orden por columna al tocar el encabezado (SpotOn y Oracle lo tienen).

## 5. Lo que no se pudo verificar

- Guías de estilo públicas de Toast, Square, Lightspeed, TouchBistro y SpotOn: no existen
  como documentación abierta. Solo Oracle Redwood está publicado.
- Material Design 3 no tiene especificación publicada de tablas; las cifras de fila vienen de
  Material 2.
