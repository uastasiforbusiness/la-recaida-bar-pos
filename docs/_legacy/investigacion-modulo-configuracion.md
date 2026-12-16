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

## 4. Deep dive 2026-12-10: fuente verificada, GitHub y comunidades

Pedido: profundizar en webs, redes/comunidades de expertos y GitHub para decidir cómo desarrollar el módulo de configuración de forma óptima en este proyecto. Método: código fuente de Odoo 20.0 (local `reference/odoo-20.0/` y GitHub), API de GitHub para OCA/pos, foro oficial de Odoo, libro Odoo 20 de Cybrosys y hilos de r/restaurantowners. Lo publicado en LinkedIn/X no es verificable de forma abierta; no se cite como evidencia.

### 4.1 Lo que confirma la fuente de Odoo 20 (no blogs)

- [`point_of_sale/models/res_config_settings.py`](https://github.com/odoo/odoo/blob/20.0/addons/point_of_sale/models/res_config_settings.py) define `pos_config_id` (por defecto, la config modificada más recientemente de la compañía activa) y decenas de campos `pos_*` como `fields.*(related='pos_config_id.<campo>', readonly=False)`.
- El `create()` de ese modelo **saca del `vals` los campos cuyo nombre empieza por `pos_` y los escribe de una sola vez en `pos.config` después de `super()`**, con contexto `from_settings_view=True`. Si el nombre `pos_<campo>` no existe en `pos.config`, Odoo solo registra un warning: no escribe en ningún lado. Los campos `related` sin ese prefijo se escriben uno por uno durante `super()`; el propio comentario del core avisa de que constraints multi-campo pueden no disparar bien.
- [`pos.config.write()`](https://github.com/odoo/odoo/blob/20.0/addons/point_of_sale/models/pos_config.py) normaliza propina, cabecera/pie, comandos x2many del panel, impide quitar métodos de pago con sesión abierta y bloquea `_get_forbidden_change_fields()` mientras haya sesión. Es el lugar correcto para poner invariantes: llegan tanto desde Settings como desde RPC/import.
- [`pos_load_mixin.py`](https://github.com/odoo/odoo/blob/20.0/addons/point_of_sale/models/pos_load_mixin.py): `_load_pos_data_fields()` decide qué se envía al POS; si está vacío, `read([])` devuelve todos los campos. `pos.config` fuerza carga completa, por eso `lr_theme`/`lr_floor_view` llegan solos al frontend (ver test `test_lr_fields_reach_pos_frontend_loading`). En cualquier modelo nuevo sí hay que declarar la lista.
- Los [tests nativos de ajustes](https://github.com/odoo/odoo/blob/20.0/addons/point_of_sale/tests/test_res_config_settings.py) usan `Form(self.env['res.config.settings'])`, simulan comandos x2many con `from_settings_view=True` y comprueban el valor final en `pos.config`. Es el patrón de test a copiar, no `new()` + `write()`.

### 4.2 GitHub y OCA

- La API de GitHub confirma que la rama `20.0` de [OCA/pos](https://github.com/OCA/pos/tree/20.0) tiene **un solo addon**: `pos_config_logo` (default branch del repo sigue siendo `19.0`; últimos commits de 20.0: 2026-11-27). No existe un módulo OCA central de configuración para 20.0 que podamos adoptar.
- [`pos_config_logo`](https://github.com/OCA/pos/blob/20.0/pos_config_logo/models/res_config_settings.py) es el ejemplo mínimo correcto: un campo `pos_config_logo` con prefijo `pos_`, `related` a `pos.config`, un boolean compute/inverse solo para ocultar/mostrar la imagen, y una [vista](https://github.com/OCA/pos/blob/20.0/pos_config_logo/views/res_config_settings_views.xml) que inyecta un `<setting>` dentro del bloque nativo `pos_interface_section`. Sin modelo nuevo, sin datos, sin duplicar el campo en `pos.config`.

### 4.3 Comunidades y expertos (lo útil, separado de lo conceptual)

- [Foro Odoo: `res.config.settings` documentation](https://www.odoo.com/forum/help-1/res-config-settings-documentation-173740): la receta comunitaria para valores globales es `config_parameter`; para lógica compleja, `get_values`/`set_values`. Para valores **por POS**, la fuente/OCA mandan usar `related` a `pos.config`, no un parámetro global.
- [Foro Odoo: multi-branch POS](https://www.odoo.com/forum/help-1/best-practices-for-pos-multi-branch-setup-and-shared-e-commerce-inventory-in-odoo-19-315982): cada POS necesita sus propios diarios/secuencias; los códigos de diario son únicos por compañía y un error común es crear la segunda config en el contexto de compañía equivocado. Aplica a nuestro importador: validar compañía de diarios, pricelist, producto de propina y métodos de pago (hallazgo M17).
- [Libro Odoo 20 Community de Cybrosys, *Settings*](https://www.cybrosys.com/odoo/odoo-books/v20-community-edition/point-of-sale-and-restaurant/settings/): selector de POS arriba, bloques por capacidad y menú *Configuration* para listas pequeñas. El panel de ocho bloques del bar ya sigue ese modelo.
- [Cybrosys, custom fields in settings (v19)](https://www.cybrosys.com/blog/how-to-add-custom-fields-to-configuration-settings-in-odoo-19): `config_parameter` es global y guardar un setting **no ejecuta nada por sí solo**; la propagación debe estar en código. En nuestro caso ya está resuelta por `pos.load.mixin` para campos de `pos.config`; el checklist necesita su propio camino.
- [r/restaurantowners, POS checklist](https://www.reddit.com/r/restaurantowners/comments/15mtk4f/wawio_pos_and_pos_checklist/): los dueños priorizan rapidez de entrenamiento (<30 min), costos COGS/mano de obra y no quedar atados al procesador de pagos. No es evidencia técnica de Odoo, pero justifica el checklist de apertura y la validación posterior a cada cambio.

### 4.4 Contraste con `la_recaida_pos_config` tal como está

Lo correcto ya implementado: panel único en `res.config.settings`, campos propios solo en `pos.config` (`lr_theme`, `lr_floor_view`), checklist por POS en `ir.config_parameter` con `get_bool`/`set_bool`, export/import v1 con whitelist, grupos lectura/edición, warning de sesión abierta y test de carga al POS.

Brechas que la investigación señala (ver `docs/historico/auditoria-pos-2026-12-09.md` A7, M1, M11, M13, M17):

1. Los campos del panel se llaman `lr_theme`/`lr_floor_view`, sin el prefijo `pos_`: no aprovechan la escritura atómica ni el contexto `from_settings_view` del core.
2. Las mismas opciones se escriben desde **tres superficies** (panel backend, importador JSON y consola in-POS); las invariantes viven en la UI, no en `pos.config`, así que `iface_tax_included=subtotal` y un producto de propina con impuestos siguen siendo posibles (I2/I5).
3. `lr_build_config_payload()` es público y el grupo viewer tiene `cr` sobre `res.config.settings`: un viewer puede construir el payload por RPC sin pasar por `action_lr_export` (M11).
4. `auditlog` ya cubre `pos.config` y `kds.printer`, pero no `ir.config_parameter` ni `pos.category`: el checklist y la estación de categorías cambian sin rastro.
5. El respaldo v1 solo incluye campos escalares + impresoras + estación + checklist; la industria coincide en que un backup de "settings" sin diarios, métodos de pago, pisos/mesas y catálogo no reconstruye el POS. Está documentado, pero conviene un v2.

### 4.5 Decisiones recomendadas (sin cambiar el modelo de datos aún)

| Prioridad | Acción | Por qué |
| --- | --- | --- |
| Alto | Centralizar la validación en `pos.config`: un `_lr_validate_config_vals(vals)` llamado desde `write()`/`create()` propios, que rechace `iface_tax_included != total` y `tip_product_id` con impuestos salvo autorización explícita. | Cubre panel, import y consola a la vez; los tres pasan por el ORM. |
| Alto | Proteger `lr_build_config_payload()` con `_lr_check_manager()` (o `@api.private`) y auditar `ir.config_parameter`/`pos.category`. | Cierra M11 y M13 sin quitar acceso de lectura al panel. |
| Alto | Renombrar los campos del panel a `pos_lr_theme` / `pos_lr_floor_view`, dejando `lr_theme`/`lr_floor_view` en `pos.config`; actualizar vista y tests. | Alinea con el patrón de Odoo/OCA y permite constraints multi-campo fiables. `pos_shell.js` no cambia porque sigue leyendo los campos de `pos.config`. |
| Medio | Añadir un constraint de compañía en los ajustes related (diarios, pricelist, producto de propina, métodos de pago) y validación de IP con `ipaddress` en el importador. | Cierra M17 y el hallazgo bajo del importador sin SQL ni sudo extra. |
| Medio | Tests con `Form(res.config.settings)`: escritura atómica, rechazo de IVA/tip inválido desde las tres superficies, viewer bloqueado para payload, sesión abierta, idempotencia de import. | Es el patrón que usa el core; los tests actuales no cubren estas rutas. |
| Medio | Diseñar formato v2 de respaldo con claves naturales (xmlid/nombre) en vez de ids numéricos, orden de dependencias y modo "solo plan"; mantener lectura v1. | Hace el respaldo portable y honesto sobre lo que restaura. |
| Bajo | No crear un modelo `lr.config` ni un `ir.config_parameter` por opción de POS. No copiar recetas de `config_parameter` global de v19 para ajustes por terminal. | Evita la duplicación de fuente de verdad. |

### 4.6 Verificación mínima antes de tocar código

`ruff check`, `ty check`, `oxlint`, `lsp diagnostics` y `docker compose exec odoo odoo -d odoo_pos --test-tags /la_recaida_pos_config --stop-after-init`, además de los invariantes I2, I5, I6, I17 y I20 de `docs/pos-invariantes.md`. No se ejecutó código ni se modificó la BD durante esta investigación.

## 5. Función del módulo de configuración en un POS de restaurante (web, 2026-12-10)

Fuentes: [Lightspeed Restaurant, *About POS configurations*](https://k-series-support.lightspeedhq.com/hc/en-us/articles/1260804658189-About-POS-configurations) y [*Managing and understanding POS configurations*](https://k-series-support.lightspeedhq.com/hc/en-us/articles/1260804606610-Managing-and-understanding-POS-configurations); [Toast developer guide](https://doc.toasttab.com/doc/devguide/apiToastApisAndTheEnterpriseModule.html) y [guía de publicación de Toast](https://doc.toasttab.com/doc/platformguide/platformPublishingOverview.html); [RSMFire, *New Restaurant Setup Checklist*](https://rsmfire.com/rsmfire-pos-documentation/new-restaurant-setup/); [Touch2Success, preparación multi-sede](https://touch2success.com/us/blogs/how-to-prepare-your-pos-for-multi-location-growth/); [documentación Odoo 20 de restaurante](https://www.odoo.com/documentation/20.0/applications/sales/point_of_sale/restaurant.html).

### 5.1 Idea central

Un POS maneja dos clases de datos: las **operaciones** (órdenes, pagos, sesiones, tickets, que cambian cada minuto) y las **reglas** que definen cómo se opera. El módulo de configuración es el lugar donde viven esas reglas; no es donde se vende.

Lightspeed lo define literalmente como “un conjunto de ajustes controlados desde el Back Office y aplicados a los dispositivos POS”: un dispositivo usa una configuración a la vez, se pueden crear varias y duplicarlas, y cada ajuste actúa como regla para todos los dispositivos que la usan. Toast dice lo mismo desde su guía de API: en Toast Web se definen menús, cocina, sala y tasas de impuesto, y luego esa configuración se publica a los dispositivos.

### 5.2 Qué gobierna

| Función | Ejemplos verificados en las fuentes |
| --- | --- |
| Modelo de servicio | mesa vs mostrador, tipos de orden, canales dine-in/to-go/delivery, pantalla inicial. |
| Salón | áreas (comedor, barra, terraza), mesas, asientos, etiquetas, plano y asignación de impresora por área. |
| Carta y dinero | categorías, precios, modificadores, horarios/dayparts, impuestos, propinas, redondeo, descuentos. |
| Comandas | qué categoría va a qué estación, formato del ticket de cocina/barra, cursos, reimpresiones. |
| Cobros | métodos aceptados, diarios, cajones, divisiones de cuenta, reembolsos, propina antes/después de pagar. |
| Personas | puestos, roles, PIN, quién puede anular, descontar, transferir mesa o cerrar caja. |
| Recibos y marca | cabecera/pie, logo, datos que aparecen, recibo digital, impresión automática. |
| Dispositivos y despliegue | qué terminal usa qué configuración, versión por sede, excepciones locales, publicación. |
| Arranque y control | hora de corte del día, bloqueo por inactividad, validación con venta de prueba, reportes y auditoría de cambios. |

### 5.3 Guardar no es lo mismo que aplicar

Toast es explícito: cambiar un precio o un menú y guardarlo **no** lo refleja en los dispositivos ni en la API hasta publicar; además no hay rollback de una publicación, hay que revertir a mano y volver a publicar. Lightspeed pide recargar el dispositivo después de cambiar de configuración. En Odoo 20 no hay botón de publicación: `pos.config` carga sus campos al abrir la sesión; el campo `last_data_change` se expone en el controlador, pero ningún JS del POS lo consume, así que un cambio en caliente no se refleja hasta recargar.

### 5.4 El checklist también es configuración

RSMFire organiza la puesta en marcha en 12 etapas: identidad legal, sala, impresoras (IP fija, failover, prueba), carta (categoría → estación), reglas de dinero, personas y PIN, propinas, procesador de pagos, integraciones, contabilidad, **probar todo** (cada categoría imprime bien, dividir, anular con PIN, cerrar día Z) y capacitar al equipo. Touch2Success agrega la regla de gobierno: crear una plantilla de tienda, decidir qué se controla en central y qué se decide localmente, y escribir quién puede cambiar cada ajuste. Por eso el checklist de apertura de `la_recaida_pos_config` no es decorativo: es la parte de la configuración que confirma que las reglas funcionan.

### 5.5 Traducción a La Recaída

El centro de control debe seguir siendo una **capa de presentación**: reúne en una sola pantalla reglas que ya viven en `pos.config`, `res.company`, `ir.config_parameter` y los modelos de KDS/empleados. Si crea su propia copia de la verdad, el POS y el panel divergen. Las dos consecuencias prácticas para nuestro módulo son: (1) avisar con precisión de que los cambios requieren recargar el POS, no solo cerrar caja; y (2) validar en el modelo las reglas críticas (IVA incluido y propina sin impuestos) porque las tres superficies de edición —panel, importador y consola in-POS— pasan por el ORM.