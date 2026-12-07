# Plan profesional: llevar todas las funcionalidades del POS La Recaída al frontend

Fecha: 2026-12-07
Alcance: `extra-addons/la_recaida_*`, POS Odoo 20, base `odoo_pos`
Objetivo: que cajero, supervisor y encargado operen el POS **sin salir a la interfaz de Odoo**, salvo descargas de archivos.

## Estado de implementación

- **Fase 0 — Preparación:** hecha (backup, rama, staging).
- **Fase 1 — Consola base:** hecha e instalada en producción.
- **Fase 2 — Personal:** hecha e instalada en producción (directorio, alta/edición, PIN, roles, asistencia, archivar/reactivar, foto).
- **Fase 3 — Carta:** hecha e instalada en producción (impuesto por defecto, multi-categoría, costo, barcode, imagen, archivar con bloqueo de orden abierta, permisos de encargado).
- **Fase 4 — Impresión/KDS:** hecha e instalada en producción (CRUD de impresoras, probar, auto-impresión, estación KDS por categoría, recall y tiempos en KDS).
- **Fase 5 — Inventario/86:** hecha e instalada en producción (ajuste por ubicación, stock mínimo por producto, 86 manual y 86 automático con cron cada 5 min, permiso de lectura para cajero).
- **Fase 6 — Caja/Reportes:** hecha e instalada en producción (periodos hoy/7 días/mes, totales, impuestos, formas de pago, empleados, top productos, ventas por hora, turnos y corte Z imprimible).
- **Fase 7 — Configuración completa:** hecha e instalada en producción (8 secciones dentro del POS, guardado validado, checklist, exportar/importar JSON).
- **Fase 8 — Sistema/auditoría:** hecha e instalada en producción (versión/base, turno, última venta, auditoría reciente filtrable, estado de respaldo y script `scripts/backup_odoo.sh`).
- **Fase 9 — QA final:** hecha; ver `docs/qa-final.md`.

> Nota fase 3: IVA corregido a **16 % incluido en el precio** (`price_include_override = tax_included`). Se aplicó a los 23 productos del POS; el precio de carta no cambia (ej. $145 = $125 base + $20 IVA). El impuesto 15 % quedó archivado y el 16 % es el default de la compañía.

---

## 1. Definición de “terminado”

El plan termina cuando:

1. Las **18 funciones operativas/administrativas** identificadas tienen pantalla propia dentro del POS.
2. **Ningún botón del rail abre `/odoo/...`**; solo se permite abrir una pestaña para descargar PDF/CSV.
3. Cada acción de escritura tiene **validación en servidor** y permiso por grupo.
4. Existen pruebas de permisos, validación, flujo de venta y regresión del KDS.
5. Una tablet de cajero no puede ver ni ejecutar configuración, empleados, impuestos ni respaldos.

### Fuera de alcance (con decisión explícita)

| Función | Decisión | Motivo |
|---|---|---|
| Respaldos | Fuera del POS; cron `pg_dump` en el host + tarjeta de estado | El POS no debe ejecutar `pg_dump`; riesgo de acceso al host |
| Auditoría | Solo lectura en consola de encargado | `auditlog` ya registra; no se edita desde POS |
| CFDI / timbrado SAT | Fase separada con proveedor | `l10n_mx` no timbra; requiere PAC o módulo enterprise |
| Autopedido QR / pago online | Fase separada | `pos_self_order` instalado pero apagado; no es parte del POS de mostrador |

**Resultado:** 18 funciones dentro del POS; 4 resueltas fuera o en proyecto aparte.

---

## 2. Inventario real de huecos

| # | Función | Hoy | Destino |
|---|---|---|---|
| 1 | CRUD impresoras KDS | Backend | Consola > Impresión |
| 2 | Probar impresora | Backend | Consola > Impresión |
| 3 | Auto-impresión | Backend | Consola > Impresión |
| 4 | Estación KDS por categoría | Backend | Consola > Carta |
| 5 | Recall de comanda | Endpoint sin botón | KDS |
| 6 | Alta/edición empleado | Backend | Consola > Personal |
| 7 | PIN empleado | Backend | Consola > Personal |
| 8 | Roles/restricciones | Backend | Consola > Personal |
| 9 | Asistencia/turnos | Backend | Consola > Personal |
| 10 | Ajuste de inventario | Backend | Consola > Inventario |
| 11 | 86 por stock | No existe | Consola > Inventario |
| 12 | Stock mínimo/alertas | Backend | Consola > Inventario |
| 13 | Ventas y corte Z | Backend | Consola > Reportes |
| 14 | Reportes por empleado/producto | Backend | Consola > Reportes |
| 15 | Panel configuración 8 secciones | Backend | Consola > Ajustes |
| 16 | Exportar/importar configuración | Backend | Consola > Ajustes |
| 17 | Checklist de apertura | Backend | Consola > Ajustes |
| 18 | Tema/vista de mesas | Backend | Consola > Apariencia |

---

## 3. Arquitectura propuesta

### 3.1 Módulos

No se mete todo en `branding`. Se separa la consola de administración para no engordar el shell de venta.

```mermaid
flowchart LR
  B[la_recaida_branding<br/>shell de venta] --> A[la_recaida_pos_admin<br/>consola encargado]
  K[la_recaida_kds<br/>KDS + impresoras] --> A
  C[la_recaida_pos_config<br/>servicio de config] --> A
  E[la_recaida_employees<br/>API empleados] --> A
  A --> O[(Odoo 20 / Postgres)]
  B --> O
  K --> O
```

| Módulo | Responsabilidad |
|---|---|
| `la_recaida_branding` | Venta: mesas, comandas, carta, caja, login/PIN. Sin administración |
| `la_recaida_kds` | Tablero KDS, estados, impresión ESC/POS, estación por categoría |
| `la_recaida_pos_config` | Servicio de configuración, export/import, checklist |
| `la_recaida_employees` | API de personal ya escrita; falta UI |
| **`la_recaida_pos_admin`** (nuevo) | Consola de encargado: páginas, formularios, reportes y navegación |

`la_recaida_pos_admin` depende de los cuatro anteriores. No hay ciclos.

### 3.2 Navegación

```mermaid
flowchart TD
  R[Rail POS] --> M[Mesas]
  R --> C[Comandas]
  R --> CA[Carta]
  R --> I[Impresión]
  R --> CX[Caja]
  R --> IN[Inventario]
  R --> P[Personal]
  R --> G[Consola encargado]
  G --> G1[Resumen]
  G --> G2[Salón]
  G --> G3[Carta]
  G --> G4[Impresión/KDS]
  G --> G5[Cobros]
  G --> G6[Personal]
  G --> G7[Reportes]
  G --> G8[Ajustes]
  G --> G9[Sistema]
```

Regla UX:

- **Cajero:** rail de 7 módulos; sin engrane.
- **Supervisor:** rail + reportes de su turno; sin escritura de configuración.
- **Encargado:** rail + engrane; consola completa.
- Toda edición se hace en **drawer/modal** dentro del POS; no se navega al backend.

### 3.3 Rutas

| Ruta | Pantalla |
|---|---|
| `/pos/ui/{config}/admin` | Resumen |
| `/pos/ui/{config}/admin/{tab}` | Sección de consola (`salon`, `carta`, `impresion`, `cobros`, `personal`, `reportes`, `ajustes`, `sistema`) |
| `/pos/ui/{config}/catalog` | Carta (existente, se endurece) |
| `/pos/ui/{config}/module/{module}` | Herramientas (se conserva para compatibilidad) |
| `/kds?station=bar\|kitchen` | KDS (existente) |

### 3.4 Capa de datos

**Regla:** el frontend no escribe modelos sensibles por su cuenta. Todo pasa por métodos de servicio con permisos.

Se añaden métodos RPC a `pos.config` en `la_recaida_pos_config`:

| Método | Uso |
|---|---|
| `lr_admin_snapshot(section)` | Lectura agregada por sección |
| `lr_admin_save_section(section, vals)` | Validación + escritura de configuración |
| `lr_admin_catalog_save(vals)` | Alta/edición de producto con impuestos, costo, barcode, imagen, multi-categoría |
| `lr_admin_catalog_archive(product_id)` | Archivar, no borrar |
| `lr_admin_printer_save / delete / test` | CRUD y prueba de impresora |
| `lr_admin_set_station(category_id, station)` | Estación KDS |
| `lr_admin_stock_adjust(quant_id, qty, reason)` | Ajuste de inventario |
| `lr_admin_set_86(product_id, flag)` | Agotado manual |
| `lr_admin_reports(period)` | Ventas, ticket promedio, formas de pago, top productos, por empleado |
| `lr_admin_session_z(session_id)` | Corte Z |
| `lr_admin_export / import` | JSON de configuración |

Personal reutiliza la API existente:

- `hr.employee.lr_pos_employee_directory(config_id, archived)`
- `hr.employee.lr_pos_employee_save(config_id, employee_id, vals, archived)`
- `hr.employee.lr_pos_employee_archive(config_id, employee_id, archive, archived)`

Todas las escrituras validan grupo en servidor; el `sudo` solo se usa después de la comprobación y con IDs de la compañía.

### 3.5 Componentes nuevos

En `la_recaida_pos_admin/static/src/`:

| Componente | Función |
|---|---|
| `admin_screen.js` | Contenedor, tabs, guard de permisos |
| `admin_service.js` | Wrapper de `orm.call`; estados loading/error/toast |
| `components/data_table.js` | Tabla táctil, búsqueda, paginación |
| `components/drawer.js` | Edición lateral sin salir del POS |
| `components/field.js` | Inputs, select, money, switch, image upload |
| `components/confirm.js` | Confirmación para acciones destructivas |
| `sections/general.js` | Cierre, impuestos, precios |
| `sections/floor.js` | Salones, mesas, vista |
| `sections/catalog.js` | Categorías, estación KDS, productos |
| `sections/printing.js` | Impresoras KDS, probar, auto-print |
| `sections/payments.js` | Métodos, diarios, redondeo, propinas |
| `sections/staff.js` | Personal, PIN, roles, asistencia |
| `sections/reports.js` | Ventas, Z, empleado/producto |
| `sections/settings.js` | Checklist, export/import |
| `sections/system.js` | Estado de respaldo, auditoría lectura |

Se reutilizan estilos y tokens de `branding.css`; se añade `admin.css` sin duplicar variables.

---

## 4. Matriz de permisos

| Acción | Cajero | Supervisor | Encargado | Admin |
|---|---|---|---|---|
| Vender, mesas, comandas | Sí | Sí | Sí | Sí |
| Carta: leer | Sí | Sí | Sí | Sí |
| Carta: editar precio/disponibilidad | No | Sí | Sí | Sí |
| Carta: crear/archivar producto | No | No | Sí | Sí |
| Impresoras: CRUD/probar | No | No | Sí | Sí |
| Inventario: ajustar / 86 | No | Sí (86) | Sí | Sí |
| Personal: leer | Sí (directorio) | Sí | Sí | Sí |
| Personal: alta/edición/PIN/roles | No | No | Sí | Sí |
| Reportes de turno | No | Sí | Sí | Sí |
| Reportes globales / Z | No | No | Sí | Sí |
| Configuración general | No | No | Sí | Sí |
| Export/import configuración | No | No | No | Sí |
| Auditoría | No | No | Sí (lectura) | Sí |

Grupos:

- `point_of_sale.group_pos_user` — cajero.
- `point_of_sale.group_pos_manager` — encargado.
- `la_recaida_pos_config.group_lr_config_viewer` — lectura de consola.
- `la_recaida_pos_config.group_lr_config_manager` — escritura de consola.
- `la_recaida_employees.group_employee_viewer / manager` — personal.
- `base.group_system` — admin.

**Seguridad:** los botones ocultos no son seguridad. Cada método repite la comprobación.

---

## 5. Fases, tareas y aceptación

### Fase 0 — Preparación (2 días)

- Backup de `odoo_pos` y filestore antes de tocar nada.
- Rama `feature/frontend-completo`.
- Copia de la base a staging.
- Congelar alcance de 18 funciones.
- Añadir `la_recaida_employees` al repo (hoy está ignorado por `.gitignore`).
- Completar los assets faltantes de `la_recaida_employees` (`employee_screen.js`, `.xml`, `.css`): el manifest los declara pero no existen.
- Instalar en staging y verificar que no rompe `pos_hr`.

**Aceptación:** módulo instala; `lr_pos_employee_directory` responde; POS sigue vendiendo.

### Fase 1 — Fundación de la consola (3 días)

- Crear `la_recaida_pos_admin`.
- Registrar `LrAdminScreen` en `pos_pages`.
- Guard de permisos y ruta; botón engrane solo para visores/encargados.
- `admin_service.js` con manejo uniforme de errores y toasts.
- Componentes base: tabla, drawer, campos, confirmación.
- Patrón de secciones y subrutas.

**Aceptación:** consola abre desde el POS; cajero no la ve; back del navegador funciona; sin recargar la página.

### Fase 2 — Personal (4 días)

- Reemplazar la pantalla `Personal` de solo lectura por el directorio completo.
- Lista con búsqueda, activos/archivados, rol, asistencia, ventas del día.
- Drawer de alta/edición: nombre, puesto, departamento, teléfono, email, contacto de emergencia, PIN, gafete, foto.
- Asignar rol (manager, cashier, supervised, restrictive).
- Archivar/reactivar con validaciones (turno abierto, sesión abierta).
- Mostrar estado de asistencia y horas; botón de entrada/salida si se habilita.

**Aceptación:** encargado crea empleado con PIN único; cajero no puede guardar; PIN inválido o duplicado devuelve error legible; archivar con sesión abierta se bloquea.

### Fase 3 — Carta endurecida (3 días)

- Corregir bug: producto nuevo con `taxes_id` vacío. Usar impuesto de venta por defecto de la compañía/config.
- Corregir bug: `pos_categ_ids` multi-categoría se sobrescribe con una sola. Preservar todas.
- Añadir costo (`standard_price`), código de barras, imagen, impuestos y multi-categoría.
- Archivar producto en vez de borrar; bloquear si está en orden abierta.
- Migrar escrituras de `catalog_screen.js` al servicio; el cliente solo lee.
- Validar nombre, precio >= 0, impuesto de la compañía, imagen <= 2 MB.

**Aceptación:** producto nuevo nace con IVA; producto en 2 categorías las conserva; cajero no puede escribir; errores visibles en el POS.

### Fase 4 — Impresión y KDS (3 días)

- CRUD de `kds.printer` desde la consola.
- Botón “Probar” con timeout y feedback.
- Toggle `auto_print`, estación, IP/puerto con validación.
- Asignar estación KDS por categoría desde Carta/consola.
- Añadir botón **Recall** en KDS (`ready`/`preparing` → `new`).
- Mostrar tiempos (`sent_at`, `started_at`, `ready_at`) en tooltip o detalle.
- Confirmar que el KDS sigue aguantando 5 s de refresco y no duplica comandas.

**Aceptación:** crear impresora, probarla con IP inválida no bloquea; recall reaparece en “Por preparar”; KDS no muestra comandas pagadas viejas.

### Fase 5 — Inventario y 86 (3 días)

- Ajuste de existencias por `stock.quant` (`inventory_quantity` + `action_apply_inventory`), solo encargado.
- Definir `lr_min_stock` por producto o umbral global de config.
- 86 manual por producto y 86 automático cuando cantidad <= umbral.
- Evitar que el 86 automático pise un 86 manual; guardar motivo/fecha.
- Mostrar ubicación, cantidad, reservado y disponible; filtros por categoría/agotados.
- Spikes: activar tracking en los 22 productos y cargar stock inicial (hoy hay 0 quant/movimientos).

**Aceptación:** ajustar cantidad genera movimiento; producto bajo mínimo se marca agotado en POS; reactivar manual funciona; cajero no ajusta.

### Fase 6 — Caja y reportes (4 días)

- Reportes: ventas del día/semana, tickets, ticket promedio, por forma de pago, top productos, ventas por empleado, por hora.
- Corte Z: totales de sesión, diferencias, pagos, cierre; botón imprimir.
- Filtros por fecha/config; límites y paginación.
- Solo lectura; no duplicar contabilidad.
- Cache corto en cliente (30 s) y `read_group` en servidor.

**Aceptación:** cifras coinciden con el backend para el mismo rango; consulta < 1.5 s en LAN con datos actuales; sin N+1.

### Fase 7 — Consola de configuración (5 días)

- 8 secciones: General, Salón, Carta, Impresión, Cobros, Usuarios, Apariencia, Operación.
- Reutilizar la semántica de `res.config.settings`, pero con servicio validado.
- Tema y vista de mesas con efecto inmediato en el shell.
- Checklist de apertura.
- Exportar/importar JSON con confirmación, validación de formato, compañía e IDs.
- Snapshot previo antes de importar; opción de descargar respaldo.

**Aceptación:** guardar cada sección persiste y se ve al recargar POS; importar un JSON inválido no cambia nada; no hay enlaces a `/odoo/` desde la consola.

### Fase 8 — Sistema y auditoría (2 días)

- Tarjeta de estado: última sesión, última venta, estado de respaldo (leído de un parámetro que escribe el cron del host).
- Visor de auditoría de solo lectura: modelo, usuario, fecha, cambios.
- No ejecutar respaldos desde el POS.

**Aceptación:** la tarjeta no miente si no hay respaldo; auditoría no permite edición.

### Fase 9 — Hardening y QA (4 días)

- Tests Python de servicios/permisos/validaciones.
- Tests de componentes críticos (Hoot) y E2E de flujos.
- Pruebas de tablet, teclado, lector de código de barras, PIN.
- Pruebas de regresión: venta completa, KDS, offline, cierre.
- Revisión de seguridad: IDOR, XSS en notas, uploads, import.
- Documentación de usuario y matriz de permisos.

**Aceptación:** suite verde; checklist de regresión firmado; demo con encargado.

---

## 6. Cambios de modelo

| Modelo | Campo | Tipo | Uso |
|---|---|---|---|
| `pos.config` | `lr_min_stock` | Float | Umbral global de 86 |
| `pos.config` | `lr_auto_86` | Boolean | Activar agotado automático |
| `pos.config` | `lr_default_tax_id` | Many2one `account.tax` | Impuesto para productos nuevos |
| `product.template` | `lr_min_stock` | Float | Umbral por producto |
| `product.template` | `lr_86_manual` | Boolean | Distinguir 86 manual |
| `product.template` | `lr_86_reason` | Char | Motivo/fecha |
| `ir.config_parameter` | `la_recaida.backup.last` | Char | Estado de respaldo |

No se toca `pos.order` ni `pos.session`; los reportes se leen, no se recalculan.

---

## 7. Pruebas mínimas

### Python

- Permisos: cajero no puede `lr_admin_save_section`, ni ajustar stock, ni editar empleado.
- Aislamiento por compañía y por `config_id`.
- PIN duplicado, PIN inválido, archivar con sesión abierta.
- Producto nuevo con impuesto; multi-categoría preservada.
- Ajuste de inventario genera movimiento y cantidad correcta.
- 86 automático respeta 86 manual.
- Export/import: formato inválido, IDs de otra compañía, payload gigante.
- Reportes: suma contra `pos.order` del mismo rango.

### JS / E2E

- Cajero no ve engrane; encargado sí.
- Crear producto desde Carta con IVA y dos categorías.
- Crear impresora, probar con IP inválida, ver error.
- Recall en KDS.
- Ajustar stock y ver 86 en POS.
- Corte Z y reporte.
- Importar configuración y ver tema aplicado.
- Regresión: abrir sesión, mesa, comanda, enviar, cobrar, cerrar.

### Rendimiento

- Consola < 1.5 s en LAN.
- Reportes < 1.5 s con 10k órdenes.
- Sin más de 20 queries por pantalla.
- Listas limitadas a 300; paginación server-side.

---

## 8. Despliegue y rollback

1. Backup DB + filestore.
2. Instalar en staging; ejecutar migración de datos (impuestos, umbrales, tracking).
3. Prueba con una tablet y un encargado.
4. Ventana de mantenimiento; instalar `la_recaida_pos_admin` y actualizar módulos.
5. Activar por grupo; los cajeros no ven cambios hasta que se les asigne.
6. Rollback: desinstalar módulo nuevo, restaurar backup; los campos nuevos son compatibles y no rompen el POS.

---

## 9. Riesgos y mitigaciones

| Riesgo | Mitigación |
|---|---|
| Escrituras directas desde tablet | Servicio con permisos; cliente solo lectura |
| Empleado/PIN sensible | Solo encargado; PIN no se muestra; no se registra en logs |
| Importar configuración rota el POS | Validación, snapshot previo, confirmación, permisos admin |
| 86 automático pisa decisiones humanas | Campo manual + motivo; prioridad manual |
| Reportes lentos | `read_group`, fechas indexadas, límites, cache corto |
| Offline en admin | Deshabilitar escrituras sin conexión; mensaje claro; venta offline intacta |
| Exponer admin en tabletas | Guard por grupo, auto-lock, no enlace para cajero |
| Cambios de Odoo 20 | No parchear core; usar APIs públicas; tests de regresión |
| Alcance se come CFDI/autopedido | Fases separadas y aprobación explícita |

---

## 10. Estimación

| Fase | Días |
|---|---|
| 0 Preparación | 2 |
| 1 Fundación | 3 |
| 2 Personal | 4 |
| 3 Carta | 3 |
| 4 Impresión/KDS | 3 |
| 5 Inventario/86 | 3 |
| 6 Reportes | 4 |
| 7 Configuración | 5 |
| 8 Sistema/auditoría | 2 |
| 9 QA/hardening | 4 |
| **Total** | **33 días** |

Con buffer del 20 %: **~40 días de desarrollo** (8 semanas, un dev). Con QA en paralelo y diseño cerrado: **5-6 semanas**.

---

## 11. Orden recomendado de implementación

1. Fase 1 + 2 (consola y personal): mayor valor y ya existe el backend.
2. Fase 3 (Carta): corrige bugs que hoy afectan ventas.
3. Fase 4 (KDS/impresión): operación diaria.
4. Fase 5 (inventario/86): evita vender agotados.
5. Fase 6 (reportes/Z): control del turno.
6. Fase 7 (configuración): elimina la última salida al backend.
7. Fase 8-9 (sistema/QA): cierre.

---

## 12. Checklist de aceptación final

- [ ] 18 funciones con pantalla en el POS.
- [ ] 0 enlaces a `/odoo/` desde el rail o la consola.
- [ ] Cajero no ve ni ejecuta administración.
- [ ] Producto nuevo con IVA y multi-categoría.
- [ ] Impresora se crea, prueba y recibe comanda.
- [ ] Recall funciona en KDS.
- [ ] Ajuste de stock y 86 automático/manual.
- [ ] Reportes y Z cuadran contra backend.
- [ ] Export/import validado.
- [ ] Backup del host monitoreado (no ejecutado desde POS).
- [ ] Suite de pruebas verde y regresión de venta firmada.
