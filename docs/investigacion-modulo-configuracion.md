# Investigación: módulo de configuración central del POS La Recaída Bar

Fecha: 2026-12-07

Pedido: (1) investigar cómo organizar un módulo de configuración que gobierne **todas** las ajustes del POS; (2) con esa respuesta, buscar un módulo ya hecho que se acerque; (3) resumir ambos resultados.

---

## 1. Cómo organizar el módulo de configuración (investigación de la industria)

Fuentes: documentación Hyvä POS PRO → *Global Settings*; Silverware POS → *How multi-location restaurants keep POS data consistent*; GBT POS → *POS System Setup Checklist for Multi-Location Businesses*; hilos reales de r/restaurantowners y r/POS (menú/ajustes, Clover bar setup, periféricos); documentación Odoo 20 y libro Odoo 20 Community de Cybrosys (*Settings* y *Configuration Menu*); código fuente de Odoo 20 en el contenedor (`res_config_settings.py`, `res_config.py`).

### Hallazgos clave

- **Una sola entrada, con selector de Terminal/POS.** Odoo 20 ya lo hace: *Point of Sale → Configuration → Settings*, con un desplegable de configuración POS arriba; los bloques están agrupados por capacidad (Point of Sale, Self-Order & Kiosk, Payment, etc.) y los campos son `fields.*(related='pos_config_id.<campo>', readonly=False)` en `res.config.settings`. Si hay sesión abierta, Odoo avisa de que algunos cambios requieren cerrarla. El menú *Configuration* agrupa las listas pequeñas (métodos de pago, monedas, presets, impresoras, planos, categorías, etiquetas, cursos, notas).
- **Secciones por dominio operativo, no por modelo técnico.** Hyvä POS organiza sus ajustes globales en 5 secciones: *General, Terminal Defaults, Payments, Lock Settings, Advanced*. Las ubicaciones heredan los valores globales y pueden **sobrescribir campo por campo**. Los dispositivos reciben los cambios por *heartbeat* comparando un hash de configuración (5/15/30/60 min), incluyendo staff/PIN/roles.
- **Bloqueo de campos ("Lock Settings").** Cada valor global puede llegar al terminal como *sugerencia* o como *regla*: el campo bloqueado aparece deshabilitado y con insignia "gestionado". Es la forma correcta de evitar que un mesero cambie impuestos, impresoras o pagos desde la terminal.
- **Gobernanza multi-sede (Silverware, GBT).** Catálogo, precios e impuestos centralizados; inventario, empleados, hardware e informes por ubicación; cambios controlados y **validación después de cada cambio** (hacer una venta de prueba, revisar ticket/impuestos, probar login, impresoras y terminales). Errores típicos: bases de productos separadas, permisos de manager sin configurar, nombres de categoría inconsistentes, no probar informes.
- **Respaldo y exportación reales.** En r/restaurantowners un dueño cuenta que su POS "solo respalda los settings y eso es inútil si pasa algo": hubo que reconstruir el menú a mano durante 17 h. El módulo debe exportar/importar **toda** la configuración (POS config, categorías, productos, impuestos, impresoras, cuentas/PIN) no solo banderas.
- **Bar = rapidez.** En r/POS recomiendan organizar tipos de orden, categorías, modificadores y botones de acceso rápido; periféricos con IPs estáticas fuera del rango DHCP.

### Conclusión: diseño recomendado para nuestro módulo

**`la_recaida_pos_config`** — un panel único "Centro de control La Recaída":

| Sección | Qué gobierna (reutilizando modelos existentes) |
| --- | --- |
| General / Terminal | nombre del POS, moneda, IVA incluido, modo offline, horario, sesión |
| Salón y mesas | pisos, mesas, capacidad, vista kanban, ocupación |
| Carta y precios | categorías, productos, estación KDS, precios/happy hour, disponible/86 |
| Comandas e impresión | `pos.category.kds_station`, `kds.printer` (IP, puerto, auto-print), KDS |
| Cobros y facturación | métodos de pago, diarios, CFDI (`l10n_mx`), propinas, redondeo |
| Usuarios y turnos | empleados, PIN (`pos_hr`), permisos, bloqueo de terminal |
| Apariencia | logo, tema oscuro, rail, fuentes, marca de agua (ya en `la_recaida_branding`) |
| Operación y seguridad | backups, auditoría (`auditlog`), contraseña maestra, logs, modo demo |

Reglas de arquitectura extraídas de la investigación:

1. **Fuente única de datos**: extender `res.config.settings` con campos `related` a `pos.config` / compañía y campos propios en `ir.config_parameter` solo cuando no existan; **no duplicar** configuración en un modelo nuevo.
2. **Herencia global → terminal con override campo a campo**, y **bloqueo por campo** para valores críticos (patrón Hyvä).
3. **Propagación**: al guardar, avisar si hay sesión abierta y aplicar al iniciar nueva sesión / recargar la POS; opcionalmente un botón "Aplicar a terminales".
4. **Asistente de puesta en marcha** (checklist de GBT): impresoras → pagos → impuestos/ticket → PIN/empleados → venta de prueba e informes.
5. **Exportar/importar JSON** de toda la configuración + **traza de auditoría** con `auditlog` (ya instalado).
6. **Permisos por rol**: administrador (todo), encargado de bar (operación), mesero (solo ver); secretos (IPs, tokens, `admin_passwd`) restringidos a `base.group_system`.

---

## 2. Módulos ya hechos que se acercan (investigación de mercado)

Fuentes: repo `OCA/pos` rama 20.0 (README y API de GitHub), OCA Apps Store, búsqueda de repositorios de GitHub, Odoo Apps Store (categoría Point of Sale y búsqueda "pos settings"), DDG.

| Candidato | Resultado | Por qué no basta |
| --- | --- | --- |
| **Odoo 20 nativo** (`res.config.settings` + `pos.config`) | ✅ Base real y mantenida | Es la fundación correcta, pero reparte los ajustes entre *Settings*, *Configuration* y cada formulario; no hay un panel único para bar/KDS/marca |
| **OCA/pos 20.0**: `pos_config_logo` | 1 solo addon en la rama 20.0 | Cubre únicamente el logo por POS; no organiza el resto |
| **OCA versiones anteriores**: `pos_config_show_accounting`, `pos_analytic_by_config`, `pos_config_logo` | Existen en 11/13/14 | Muestran el patrón OCA: añadir un campo a la vista de `pos.config`; son parciales y no están en 20.0 |
| **GitHub** (`odoo pos settings`): `VigilantiaFR/Odoo17PoS-settingsddons`, `session_wise_discount` | 3 repos, 0 estrellas, sin mantenimiento | Proyectos personales / una sola función (descuento por sesión), para Odoo 17 |
| **Odoo Apps Store — "POS All in One Solution"** (Weblytic Labs, $99) | El más parecido: bundle con order types, stock, receipt themes, happy hour, propinas, dashboard, "POS Configuration/Settings" | Es un paquete de funcionalidades cerrado, no un organizador de ajustes; código no abierto, versión no verificada |
| **Otros apps del store**: "All in One POS Custom Branding" ($43.83), "POS Background" ($18), "POS Network Printer" ($99), "POS Manager Special Approval" ($28.89) | 50 apps para "pos settings" | Cada una resuelve **una** setting; no hay visión central ni herencia/bloqueo/exportación |
| **Hyvä POS PRO — Global Settings** (Magento, no Odoo) | El mejor modelo conceptual encontrado | No es un módulo Odoo; sirve de referencia de arquitectura (secciones, herencia, lock, heartbeat) |

### Conclusión de la segunda investigación

**No existe un módulo de Odoo 20 listo que centralice todas las impostaciones del POS con herencia, bloqueo, exportación y checklist.** Lo que sí existe es:

- el **mecanismo nativo correcto** (`res.config.settings` con campos `related` a `pos.config`), que es la forma recomendada por Odoo y por OCA de extender ajustes;
- módulos **puntuales** que podemos reutilizar como referencia o instalar (OCA `pos_config_logo` para logo por POS; apps de impresora/branding/aprobación para funciones específicas);
- y un **modelo de información probado** (Hyvä) para inspirar el diseño.

**Recomendación final:** construir un módulo propio delgado que extienda `res.config.settings` y reutilice los modelos que ya tenemos, en vez de comprar un bundle cerrado o migrar un addon abandonado. Coste bajo (una capa de presentación + related fields + export/import + checklist), cero duplicación de datos y compatibilidad garantizada con Odoo 20.

---

## 3. Implementación y comprobación (2026-12-07)

Se implementó **`extra-addons/la_recaida_pos_config`** con las ocho secciones, export/import JSON y checklist. Detalles que la verificación corrigió frente al plan inicial:

- La propagación al POS no usa `load_server_parameters` (no existe en Odoo 20). `pos.config` hereda `pos.load.mixin` y `load_pos_data_force_loading() = True`; `read([])` devuelve los 142 campos del modelo, así que los campos nuevos llegan solos al frontend al abrir sesión.
- `kds.printer` ya tenía `auto_print`, y `pos_hr` ya gestiona PIN/empleados. No se duplicaron esos campos.
- `lr_theme` y `lr_floor_view` son los dos únicos campos nuevos. `pos_shell.js` lee `lr_floor_view` en `FloorPlanStore.init()` y aplica `lr_theme` sobre `body.pos`.
- `ir.config_parameter` en Odoo 20 usa `get_bool`/`set_bool`/`set_str`, no `get_param`/`set_param`.
- El panel es accesible a no administradores solo si el grupo de lectura implica `point_of_sale.group_pos_user` y tiene lectura de `ir.asset` (lo exige el `default_get` de `res.config.settings`).
- Los flags `module_*` quedan fuera del respaldo: Odoo prohíbe cambiarlos con una sesión abierta.

Comprobado en la base `odoo_pos`: instalación limpia, vista con ocho bloques, login HTTP/HTTPS, exportación y descarga JSON, importación idempotente, rechazo de JSON inválido, permisos de lectura vs edición, y POS cargado en navegador con tema claro y vista `grid` aplicados desde el panel.
