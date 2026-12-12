# Investigación — UI y configuración del módulo de auditoría

Fecha: 2026-12-12 · Complementa `docs/investigacion-auditoria-reportes.md`
Alcance: cómo se **navega**, **filtra**, **exporta** y **configura** un módulo de auditoría de
restaurante, según documentación oficial y comunidad. No repite el análisis de estándares ni
el inventario de Odoo 20.

---

## 1. Patrón de navegación que se repite

| Plataforma | Ruta en la UI | Estructura |
|---|---|---|
| Toast | **Reports → Cash and loss management** | Un grupo con pestañas superiores para cambiar entre Voided Orders, Cash Activity Audit, Drawer History, etc. Exportar con el icono de descarga junto a *Show/hide columns*. |
| SpotOn | **Reports → Accounting → Audit Log** | Una tabla única con rango de fechas arriba a la derecha, filtros apilables (Evento, Empleado) y *Clear all*; clic en la fila abre la orden relacionada. |
| TouchBistro | **Reports → Audit** | 10 sub-reportes (Bills, Outstanding balances, Server Gratuity, Tax Summary, Reopened Bills, Pay ins/outs…), cada uno con *Show Week / Show Day / Calendar* y *Sort By*. |
| SpotOn Enterprise | **Audit Actions Report** | Agregado por usuario de los últimos **180 días**: el horizonte está fijado por el producto, no por el usuario. |
| Odoo (nativo) | **Punto de venta → Reportes** | Listas y pivotes con filtros de fecha nativos, agrupación por empleado/método y exportación XLSX/CSV desde la barra de acciones. |

**Consecuencia de diseño:** el auditor entra por un **grupo de menú propio**, ve una **tabla
plana primero** (evento, fecha, empleado, aprobador, importe, motivo) y desde ahí baja a
**pivotes por empleado y tipo**. No se abre un dashboard como pantalla inicial: los dueños
entran a buscar una excepción concreta, no a mirar gráficas.

## 2. Controles que la industria considera obligatorios

1. **Rango de fechas visible arriba**, con atajos Hoy / Ayer / Esta semana / Este mes.
2. **Filtros apilables** y un botón para limpiarlos; el filtro por **empleado** y por
   **tipo de evento** son los dos primeros en todas las plataformas.
3. **Orden por columna**, con lo más reciente primero por defecto.
4. **Drill-down**: clic en la fila → la orden, la sesión o la gaveta relacionada. En Odoo se
   resuelve con un `button_box`/campos Many2one clicables en el formulario del evento.
5. **Exportación que respeta los filtros aplicados**, y elección entre *columnas visibles* y
   *todas las columnas* (SpotOn). Toast recalca que el cambio de columnas afecta también al
   archivo descargado.
6. **Columnas configurables** con opción de restaurar el diseño por defecto (Toast). En Odoo
   el equivalente nativo es `optional="show" / "hide"` en las listas.
7. **Búsqueda de texto** sobre folio, producto y motivo.
8. **Nada bloquea el cobro desde el reporte**: los reportes son de solo lectura.

## 3. Qué piden los operadores (comunidad)

- El gerente revisa **a diario**: ventas vs. pronóstico, mano de obra, **voids, comps y
  reembolsos**, top sellers y 86s; asigna un responsable a cada desviación y lo revisa al día
  siguiente (r/Restaurant_Managers, hilo *GMs - How are you using Toast?*).
- **Auditoría fiscal de alcohol**: Texas pide un reporte **mes a mes, con lista itemizada**
  de alcohol regalado/descontado, no solo el total; la solución de la comunidad fue bajar a
  detalle por producto (Toast Community, *TABC Monthly Report*).
- **Folios de tickets anulados**: en una auditoría de impuestos el revisor exige que el
  número de ticket **siga existiendo** aunque todos los ítems estén anulados; Toast borra el
  folio (Toast Community, *Missing Check Numbers*). Nuestro evento conserva `order_id` y
  `name` del evento.
- **Propinas**: el error de datos que más duele es descuadre de propinas contra nómina
  (r/ToastPOS, *Toast Reporting Errors… I am done*): el reporte debe dar propina **por
  empleado y por turno**, derivada de la línea `TIPS`.
- **Merma**: los dueños quieren capturarla al cierre y verla junto al costo teórico (Toast
  Community, *Keeping Track of Waste*). No se mezcla con voids: son eventos distintos.
- **Depósitos**: se pide un reporte de efectivo esperado vs. depositado por día para
  conciliar contra el banco (Toast Community, *Toast Reporting Features – The Basics*).

## 4. Configuración que la industria expone (y dónde vive)

| Ajuste | Dónde lo ponen | Cómo se traduce aquí |
|---|---|---|
| Quién ve el módulo | Permisos por rol, numerados en Toast (p. ej. 4.29 Check Audit) | Tres grupos: visor, gerente, auditor externo. No se reutiliza el grupo de caja. |
| Umbral de voids/comps | Ajustes por local; alertas, no bloqueos | `lr_audit_void_max_pct`, `lr_audit_comp_max_pct` en `pos.config` y en Ajustes → La Recaída. |
| Revisión diaria obligatoria | Checklist de cierre | `lr_audit_review_required`, solo recordatorio; nunca impide cerrar caja. |
| Retención | 180 días fijos en SpotOn Enterprise; 12 meses PCI | `lr_audit_retention_years` (mínimo 5 por CFF), sin cron de purga. |
| Columnas y vista por defecto | Guardadas por usuario en la nube | `optional` + vistas `list/pivot`; la selección la guarda Odoo por usuario. |
| Exportación | CSV/XLSX/PDF; en TouchBistro también correo | Exportación nativa + PDF/CSV del resumen de auditoría y paquete ZIP de evidencia. |

## 5. Decisiones de UI para `la_recaida_audit`

- Menú **Auditoría La Recaída** dentro de Punto de venta, no un módulo aparte.
- Entrada principal: **Eventos de auditoría** (lista plana, solo lectura, más reciente primero).
- Acciones derivadas con dominio fijo: Excepciones, Void después del cobro, Tasa por mesero
  (pivote), Arqueo, Propinas, Formas de pago, PMIX, KDS, Bitácora técnica (`auditlog`).
- Filtros de fecha nativos (`filter date=`) y grupaciones por empleado, aprobador, tipo y
  mesa; sin dominios con `context_today()` en XML (el cliente no lo evalúa).
- El evento muestra un `button_box` a orden, sesión y gaveta para el drill-down.
- Configuración en `pos.config` (pestaña Auditoría) y en Ajustes → La Recaída (bloque 9),
  con los mismos permisos que el resto del centro de control.
- Reportes de solo lectura; el único modelo escribible es el paquete de evidencia, y solo
  para el gerente.

## 6. Lo que no se pudo verificar

- Capturas de la UI de Toast/SpotOn (documentación con imágenes no accesibles como texto);
  los patrones descritos vienen de las instrucciones paso a paso, no de ver la pantalla.
- Métricas exactas de uso de cada reporte (Toast no publica analítica de producto).
- Hilos de LinkedIn/Facebook: requieren sesión; no se citan.
