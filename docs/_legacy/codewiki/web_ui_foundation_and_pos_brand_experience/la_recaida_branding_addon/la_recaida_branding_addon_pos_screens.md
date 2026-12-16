# POS Screens — Catálogo (`LrCatalogScreen`) y Módulos de Datos (`LrToolsScreen`)

Pantallas OWL del POS de La Recaída que **no venden**: una administra la carta y sus precios sin
salir de la sesión de caja, y la otra pinta listas de datos (existencias, personal) dentro del
mismo shell. Ambas sustituyen al antiguo comportamiento de "abrir el backend en otra pestaña".

| Pantalla | Archivo | Ruta registrada en `pos_pages` | Origen en el rail |
| --- | --- | --- | --- |
| `LrCatalogScreen` | `extra-addons/la_recaida_branding/static/src/js/catalog_screen.js` | `/pos/ui/{config_id}/catalog` | módulo `carta` |
| `LrToolsScreen` | `extra-addons/la_recaida_branding/static/src/js/tools_screen.js` | `/pos/ui/{config_id}/module/{string:module}` | módulos `inventario` / `personal` (fallback) |

Contexto de módulo: [la_recaida_branding_addon](../la_recaida_branding_addon.md) ·
padre temático: [web_ui_foundation_and_pos_brand_experience](../../web_ui_foundation_and_pos_brand_experience.md)

---

## 1. Propósito y principios de diseño

1. **Nada de salir del POS.** Toda la información de apoyo (stock, personal, carta) se consulta en
   pantallas propias del punto de venta; se pierde el contexto de sesión/caja si se abre el backend.
2. **El servidor decide los permisos, la UI solo los refleja.** `LrCatalogScreen` acepta
   `can_edit` del backend y deshabilita los controles; `LrToolsScreen` usa `searchRead` bajo el
   ACL del usuario actual del POS.
3. **Fallback degradable.** `LrToolsScreen` es la red de seguridad cuando los addons
   `la_recaida_inventory` / `la_recaida_employees` no están instalados (sus pantallas ricas
   `LrInventoryScreen` / `LrEmployeeScreen` no existen en el router), de modo que el rail nunca
   queda con un botón muerto.
4. **Los cambios de carta se reflejan en memoria.** Tras guardar, la pantalla sincroniza el
   registro en `pos.models["product.template"]` para que la grilla de venta muestre el nombre,
   precio y disponibilidad sin recargar el POS.
5. **Tokens, no literales.** Las hojas de estilo de estas pantallas solo pueden usar variables
   `--lr-*` declaradas en `tokens.css` (lo verifica `scripts/ui_check.sh`).

---

## 2. Arquitectura de componentes

```mermaid
flowchart TB
    subgraph Shell["Shell del POS (pos_shell.js + pos_sidebar.js)"]
        Chrome["Chrome / Navbar parcheados"]
        Sidebar["LrSidebar<br/>rail de módulos"]
    end

    Registry["registry.category('pos_pages')"]

    subgraph Screens["Pantallas de este módulo"]
        Catalog["LrCatalogScreen"]
        Tools["LrToolsScreen<br/>+ LR_TOOL_SOURCES"]
    end

    subgraph Other["Pantallas ricas de otros addons"]
        Inv["LrInventoryScreen"]
        Emp["LrEmployeeScreen"]
        Admin["LrAdminScreen"]
        Split["LrSplitScreen"]
    end

    Utils["utils.js<br/>errorMessage / initial / toInt"]
    Glyph["components.xml<br/>la_recaida_branding.LrGlyph"]

    ORM["this.pos.data.orm"]
    PosConfig["pos.config<br/>lr_catalog_data / _save / _archive"]
    Generic["searchRead generico<br/>stock.quant · hr.employee.public"]

    Sidebar -->|"go('carta')"| Catalog
    Sidebar -->|"go('inventario' / 'personal')"| Inv
    Sidebar -->|"go('inventario' / 'personal')"| Emp
    Sidebar -->|"fallback si no hay pantalla rica"| Tools
    Sidebar -->|"go('configuracion')"| Admin
    Sidebar -.->|"importa LR_TOOL_SOURCES"| Tools

    Catalog --> Registry
    Tools --> Registry
    Inv --> Registry
    Emp --> Registry
    Admin --> Registry
    Split --> Registry

    Catalog --> Utils
    Tools --> Utils
    Catalog --> Glyph
    Tools --> Glyph

    Catalog --> ORM
    Tools --> ORM
    ORM --> PosConfig
    ORM --> Generic

    Catalog -->|"this.pos.navigate('FloorScreen')"| Chrome
    Tools -->|"this.pos.navigate('FloorScreen')"| Chrome
```

### 2.1 Dependencias internas

```mermaid
flowchart LR
    pos_sidebar["pos_sidebar.js (LrSidebar)"] --> tools_screen["tools_screen.js"]
    pos_sidebar --> comanda["comanda.js"]
    pos_sidebar --> notify["notify.js"]
    tools_screen --> utils["utils.js"]
    catalog_screen["catalog_screen.js"] --> utils
    pos_shell["pos_shell.js"] --> pos_sidebar
```

- `pos_sidebar.js` importa `LR_TOOL_SOURCES` de `tools_screen.js` **solo como referencia de
  metadatos** (títulos de los módulos del rail); no ejecuta la pantalla.
- `catalog_screen.js` importa `errorMessage` e `initial` de `utils.js`. `utils.js` también
  neutraliza el fallo de `navigator.serviceWorker.register()` (ver
  [errores legibles](la_recaida_branding_addon_readable_errors.md)), por lo que se carga **antes**
  que `main.js` del POS.
- Ninguno de los dos archivos crea dependencias nuevas de módulo: `la_recaida_branding` ya es
  dependencia declarada por quien las usa.

### 2.2 Empaquetado de assets

Ambos archivos, sus plantillas OWL y sus hojas de estilo se declaran en el bundle
`point_of_sale._assets_pos` dentro de `extra-addons/la_recaida_branding/__manifest__.py`:

- JS: `static/src/js/catalog_screen.js`, `static/src/js/tools_screen.js`, `static/src/js/utils.js`
- XML: `static/src/xml/catalog_screen.xml`, `static/src/xml/tools_screen.xml`,
  `static/src/xml/components.xml` (`LrGlyph`)
- CSS: `tokens.css`, `components.css`, `branding.css`, `pos_shell.css`

Añadir una pantalla nueva exige registrar los tres grupos en ese diccionario `assets`; para el
detalle del manifiesto y del resto del addon ver
[la_recaida_branding_addon](../la_recaida_branding_addon.md).

---

## 3. `LrCatalogScreen` — Carta y precios

Pantalla de dos columnas: **grilla de productos con filtros** (izquierda) y **editor de producto**
(derecha). `static storeOnOrder = false` indica que no se ancla al pedido actual del POS.

### 3.1 Estado reactivo

`this.state` es un `proxy` de Owl con una única fuente de verdad:

| Campo | Tipo | Uso |
| --- | --- | --- |
| `products` | array | filas devueltas por `lr_catalog_data` |
| `categories` / `taxes` | array | catálogos auxiliares para los checkboxes del editor |
| `defaultTaxIds` | array | impuesto por defecto de la compañía, precargado al crear |
| `currency` | string | símbolo mostrado por `formatPrice` |
| `canEdit` | bool | `can_edit` del servidor: habilita/deshabilita todo el editor |
| `selectedId` / `isNew` | int / bool | producto en edición y bandera de alta |
| `activeCategoryId` | int | `0` = "Todo" |
| `availFilter` | `all` \| `active` \| `out` \| `archived` | filtro de disponibilidad |
| `query` | string | búsqueda por nombre, precio redondeado o código de barras |
| `saving` / `loading` / `toast` | bool / bool / string | estados de UI |
| `draft` | objeto | borrador editable, inicializado por `blankDraft()` |

`blankDraft()` define la forma exacta que espera la plantilla y el payload de guardado:
`id, name, list_price, standard_price, barcode, available_in_pos, active, categoryIds, taxIds,
image, newImage`.

### 3.2 Ciclo de vida y carga del catálogo

`onMounted` dispara `loadCatalog()`; `onWillUnmount` cancela el temporizador del toast
(`this._toastTimer`) para no escribir en un estado desmontado.

```mermaid
sequenceDiagram
    participant U as Cajero / Encargado
    participant C as LrCatalogScreen
    participant ORM as pos.data.orm
    participant S as pos.config (backend)

    U->>C: monta la pantalla
    C->>ORM: call("pos.config", "lr_catalog_data", [config.id])
    ORM->>S: lr_catalog_data(config_id)
    S->>S: valida grupo pos_user, compañía y permisos de encargado
    S-->>ORM: productos + categorias + impuestos + can_edit + simbolo
    ORM-->>C: data
    C->>C: state.products / categories / taxes / canEdit
    C->>C: selecciona el producto vigente o el primero
    C-->>U: grilla + editor poblados
```

Detalles relevantes de la carga:

- Si `this.orm` es nulo (servicio de datos del POS no disponible) se muestra el toast
  "Servicio ORM no disponible." y no se intenta la llamada.
- La selección se **conserva** entre recargas: si `selectedId` sigue existiendo se reactoriza
  con `selectProduct`, y el flag `isNew` protege un alta en curso de ser sobrescrita.
- Cualquier error se traduce con `errorMessage(error, "No se pudo cargar la carta.")`.

### 3.3 Filtrado en cliente

`getFilteredProducts()` combina tres predicados, evaluados en cascada:

```mermaid
flowchart LR
    A["state.products"] --> B{"availFilter"}
    B -->|"archived"| B1["solo active = false"]
    B -->|"otro"| B2["excluye active = false"]
    B1 --> C{"matchAvailability"}
    B2 --> C
    C -->|"all"| C1["sin filtro"]
    C -->|"active"| C2["available_in_pos = true"]
    C -->|"out"| C3["available_in_pos = false"]
    C1 --> D{"matchCategory"}
    C2 --> D
    C3 --> D
    D -->|"activeCategoryId = 0"| E["matchQuery"]
    D -->|"categoria contenida en pos_categ_ids"| E
    E -->|"nombre / precio entero / barcode"| F["resultado"]
```

Nota: los productos archivados **sí** llegan a la pantalla porque el backend busca con
`active_test=False` y con una rama explícita de `lr_pos_archived = True`; es la única forma de
poder *reactivar* desde el POS. Ver la implementación en
[catalog_backoffice](la_recaida_branding_addon_catalog_backoffice.md).

### 3.4 Edición y captura

- `selectProduct(product)` copia el registro al borrador; el costo (`standard_price`) solo se lee
  si `canEdit` es verdadero (el backend ni siquiera envía el campo a un cajero no encargado).
- `startNewProduct()` precarga la categoría activa y `defaultTaxIds`, y activa `isNew`.
- Handlers de entrada (`onNameInput`, `onBarcodeInput`, `onPriceInput`, `onCostInput`) sanean a
  número finito y no negativo; `onCostInput` hace cortocircuito si no hay permiso.
- `adjustPrice(±5)` redondea a dos decimales y nunca baja de 0.
- `toggleCategory` / `toggleTax` trabajan sobre `Set` para evitar duplicados.
- `onImage(ev)` valida `MAX_IMAGE_BYTES = 2 MB` en cliente, lee el archivo con `FileReader` y
  guarda **solo la parte base64** en `draft.newImage`, dejando el data URL completo en
  `draft.image` para la vista previa.

### 3.5 Guardado

```mermaid
sequenceDiagram
    participant U as Encargado
    participant C as LrCatalogScreen
    participant ORM as orm
    participant S as pos.config.lr_catalog_save
    participant P as product.template

    U->>C: Guardar / Crear Producto
    C->>C: valida canEdit, nombre no vacio y saving = false
    C->>ORM: call("pos.config", "lr_catalog_save", [config, draft.id, vals])
    ORM->>S: lr_catalog_save(config_id, product_id, vals)
    S->>S: _lr_catalog_require_manager + _lr_catalog_config
    S->>P: write o create con sudo()
    P-->>S: id del product.template
    S-->>ORM: productId
    ORM-->>C: productId
    C->>C: loadCatalog()
    C->>C: _syncPosMemory(productId, vals)
    C-->>U: toast "Producto creado." o "Cambios guardados."
```

- El payload `vals` **omite** `standard_price` si `canEdit` es falso y solo envía `image_1920`
  cuando hay una imagen nueva (`draft.newImage`).
- `_syncPosMemory` escribe `name`, `list_price` y `available_in_pos` sobre el registro ya cargado
  en el modelo del POS, para que la pantalla de venta y la búsqueda de producto lo reflejen sin
  recargar la sesión.
- Las validaciones de negocio (código de barras duplicado, impuesto de otra compañía, imagen
  ilegible, producto global de otra compañía) viven **solo** en el servidor y llegan a la UI como
  `UserError`/`AccessError` traducidos por `errorMessage`.

### 3.6 Archivado y reactivación

`archiveProduct()` abre un `ConfirmationDialog` con textos distintos según la dirección
(archivar vs. reactivar) y, al confirmar:

1. Llama `lr_catalog_archive(config.id, productId, archiving)`.
2. Limpia `selectedId` y recarga el catálogo (el producto archivado desaparece del filtro por
   defecto y reaparece en el filtro "Archivados").
3. Sincroniza `available_in_pos` en memoria con `_syncPosMemory`.
4. Muestra el toast correspondiente.

El servidor rechaza el archivado si existe una línea de pedido POS en estado `draft` para ese
producto; el mensaje se propaga tal cual a la UI. Los productos con historial nunca se borran:
`active = False` + `available_in_pos = False` + `lr_pos_archived = True`.

### 3.7 Plantilla y estilos

`static/src/xml/catalog_screen.xml` (`t-name="la_recaida_branding.LrCatalogScreen"`):

- Raíz `.lr-catalog-screen[data-lr-screen="catalog"]`.
- Izquierda: `.lr-catalog-toolbar` (botón volver con `LrGlyph name='back'`, búsqueda, conmutador de
  disponibilidad), `.lr-catalog-tabs` (categorías), `.lr-catalog-grid` con tarjetas
  `.lr-catalog-card` (miniaturas, estado "Agotado"/"Archivado").
- Derecha: `.lr-catalog-editor` con encabezado, cuerpo de campos (foto, nombre, precio con
  stepper, costo, código, categorías, impuestos, disponibilidad) y `.lr-editor-actions`.
- Región `role="status" aria-live="polite"` para el toast.
- Todos los controles de escritura llevan `t-att-disabled` o `t-if="this.state.canEdit"`: un cajero
  con la pantalla de solo lectura ve "Solo lectura" y no puede ni enviar el formulario.

---

## 4. `LrToolsScreen` — Impresión, Inventario y Personal

Pantalla **genérica dirigida por datos**: la misma plantilla y el mismo componente sirven varios
módulos del rail cambiando únicamente la entrada de `LR_TOOL_SOURCES`.

### 4.1 Catálogo de fuentes (`LR_TOOL_SOURCES`)

| Clave | Título | Modelo | Columnas | Dominio / orden | Límite |
| --- | --- | --- | --- | --- | --- |
| `inventario` | Control de Stock | `stock.quant` | Producto · Ubicación · Cantidad · Reservado · Disponible | `product_id != false`, `location_id.usage = internal`, `id desc` | 300 |
| `personal` | Empleados | `hr.employee.public` | Empleado · Puesto · Departamento · Teléfono | orden `name` | 200 (default) |

Cada entrada declara además:

- `hint`: subtítulo bajo el encabezado.
- `fields`: proyección `searchRead` (subconjunto mínimo del modelo).
- `empty`: mensaje de estado vacío (la de inventario explica que hay que activar el seguimiento de
  existencias en el producto).
- `row(record) -> { id, tone, cells }`: función pura que traduce el registro a una fila pintable,
  con `tone = "ok" | "off"` usado para atenuar filas (cantidad ≤ 0, empleado inactivo).

Helpers de presentación del archivo: `num`, `qty` (entero sin decimales, resto con 2 decimals) y
`displayName` (desenvuelve many2one `[id, name]` a texto o `—`).

### 4.2 Comportamiento del componente

- `props = useProps({ module: t.string() })`: la clave del módulo llega por la ruta
  `/pos/ui/{config_id}/module/{string:module}`.
- `currentSource()` hace `LR_TOOL_SOURCES[props.module] || LR_TOOL_SOURCES.inventario`: una clave
  desconocida degrada a la vista de stock en lugar de romper.
- `keepLast = new KeepLast()` de `@web/core/utils/concurrency` cancela/descarta cargas obsoletas
  cuando el usuario cambia de módulo o pulsa "Actualizar" repetidamente.
- `onWillUpdateProps` reinicia `query` y `rows` y vuelve a cargar si cambia el módulo; la misma
  pantalla permanece montada mientras se navega entre `module/{clave}`.
- `visibleRows()` filtra en cliente concatenando `row.cells` y comparando en minúsculas.
- `back()` vuelve a `FloorScreen`; `refresh()` recarga desde cero.

```mermaid
stateDiagram-v2
    [*] --> Cargando
    Cargando --> ConFilas: searchRead OK y hay registros
    Cargando --> Vacio: searchRead OK sin registros (muestra source.empty)
    Cargando --> Error: searchRead lanza excepcion
    ConFilas --> Filtrado: query no vacia
    Filtrado --> ConFilas: query vacia
    Filtrado --> SinCoincidencias: ninguna fila coincide
    Error --> Cargando: Actualizar
    Vacio --> Cargando: Actualizar
    ConFilas --> Cargando: cambia props.module
```

Mensajes de error: si `this.orm` falta, `"El servicio de datos del punto de venta no está
disponible."`; si la llamada falla, se prefiere `error.data.message` y se cae a
`error.message` y luego a `"No se pudo cargar la información."`.

### 4.3 Plantilla

`static/src/xml/tools_screen.xml` (`t-name="la_recaida_branding.LrToolsScreen"`):

- Raíz `.lr-tools-screen[data-lr-screen="tools"]`.
- Cabecera `.lr-tools-head` con `currentSource().title` / `.hint` y acciones (Volver, búsqueda,
  Actualizar con icono SVG en línea).
- Contador `N de M registros` (solo cuando no se está cargando ni hay error).
- Cadena de estados excluyentes: cargando → error → lista vacía → sin coincidencias → tabla.
- Tabla CSS-grid: `--lr-cols` se inyecta por estilo inline desde `columns.length` / `row.cells.length`
  para que cabecera y filas compartan plantilla de columnas sin CSS específico por módulo.
- Filas con `tone === "off"` reciben la clase `.lr-tools-row-off`.

---

## 5. Navegación e integración con el rail

```mermaid
sequenceDiagram
    participant U as Operador
    participant SB as LrSidebar
    participant R as pos.router
    participant CS as LrCatalogScreen
    participant TS as LrToolsScreen

    U->>SB: clic en "Carta y precios"
    SB->>SB: _setModule("carta") en sessionStorage
    SB->>R: pos.navigate("LrCatalogScreen")
    R->>CS: monta componente en /pos/ui/{id}/catalog
    CS-->>SB: activeModule() = "carta" (rail resaltado)

    U->>SB: clic en "Inventario"
    SB->>R: registeredScreens().has("LrInventoryScreen")?
    alt addon de inventario instalado
        R->>R: navigate("LrInventoryScreen")
    else no instalado
        R->>TS: navigate("LrToolsScreen", { module: "inventario" })
    end
```

- El rail mantiene el módulo activo en `sessionStorage` (`lr_active_module`) y lo **normaliza**:
  los módulos históricos `mesas`, `impresion` y `caja` se mapean a `comandas`.
- `activeModule()` traduce la pantalla actual a la clave del rail: `LrCatalogScreen` → `carta`,
  `LrAdminScreen` → `configuracion`, `LrEmployeeScreen` → `personal`,
  `LrInventoryScreen` → `inventario`, `TicketScreen` → `cuentas`, `FloorScreen`/`ProductScreen`
  → `comandas`. `LrToolsScreen` **no** tiene clave propia: cae al `state.module` guardado, que es
  exactamente lo que se pasó como prop.
- Ambas pantallas comparten el patrón de salida: `this.pos.navigate("FloorScreen")`.
- El botón "Configuración" del rail se filtra por permisos (`base.group_system`,
  `la_recaida_pos_config.group_lr_config_viewer`, `point_of_sale.group_pos_manager`); el acceso a la
  carta no se filtra en el rail porque la propia pantalla ofrece modo solo lectura. Para el detalle
  del shell ver [pos_shell](la_recaida_branding_addon_pos_shell.md).

---

## 6. Contrato con el backend

`LrCatalogScreen` no toca ORM de `product.template` directamente: todo pasa por tres métodos
`@api.model` de `pos.config` (definidos en `models/pos_config.py` de este mismo addon).

| Método | Permiso exigido | Devuelve / efecto |
| --- | --- | --- |
| `lr_catalog_data(config_id)` | `point_of_sale.group_pos_user` + compañía permitida | `products[]`, `categories[]`, `taxes[]`, `default_tax_ids[]`, `currency`, `can_edit` |
| `lr_catalog_save(config_id, product_id, vals)` | `env.user.lr_is_pos_manager()` | id de `product.template` creado o actualizado |
| `lr_catalog_archive(config_id, product_id, archive)` | `env.user.lr_is_pos_manager()` | `True`; escribe `active`, `available_in_pos`, `lr_pos_archived` |

Puntos clave del contrato que condicionan la UI:

- **`can_edit`** proviene de `_lr_catalog_is_manager()` y controla el campo `standard_price` en la
  lectura: si es falso, la clave ni siquiera llega al navegador.
- La lectura usa `active_test=False` y una rama explícita para `lr_pos_archived`, con
  `limit=500` — de ahí que la pantalla pueda listar archivados pero tenga un techo de tamaño.
- La escritura se hace con `sudo()` **después** de validar compañía y permisos: los encargados de
  POS no tienen ACL de escritura sobre `product.template` y no se amplían los permisos globales.
- La imagen se valida por firma de bytes en servidor (`_lr_catalog_image`) y por tamaño en ambos
  lados (2 MB).
- `lr_catalog_archive` bloquea el archivado cuando hay líneas en pedidos `draft`.

El detalle de validaciones, dominios y reglas de compañía está en
[catalog_backoffice](la_recaida_branding_addon_catalog_backoffice.md); la parte de permisos de
usuario (`lr_is_pos_manager`) en
[readable_errors / roles de usuario](la_recaida_branding_addon_readable_errors.md) y en
[la_recaida_branding_addon](../la_recaida_branding_addon.md).

### 6.1 `LrToolsScreen` y el ORM directo

`LrToolsScreen` es la única de las dos pantallas que consulta modelos de negocio directamente con
`orm.searchRead`, sin pasar por un método dedicado del `pos.config`. El dominio de `stock.quant`
está acotado a `location_id.usage = internal` y sin filtro explícito de compañía: el
multi-compañía queda delegado a las record rules estándar de Odoo.

---

## 7. Gestión de errores y traducción

- `errorMessage(error, fallback)` (`utils.js`) extrae `error.data.message` (nombre del error
  `UserError`/`AccessError` del servidor), luego `error.message`, luego el texto de reserva.
- `LrCatalogScreen` usa un **toast** no bloqueante (`this.state.toast` + temporizador de 3 s) para
  todos los fallos y confirmaciones: el operador no pierde el borrador ni el contexto de venta.
- `LrToolsScreen` usa un estado `error` persistente en lugar de toast, porque es una pantalla de
  solo lectura cuyo único camino de recuperación es "Actualizar".
- Los textos visibles están en español y sin `t-translation` en las plantillas (`t-translation="off"`):
  el POS de La Recaída se opera exclusivamente en español.
- El resto de los parches de mensajes legibles (PIN, notificaciones, feedback de pago) está en
  [readable_errors](la_recaida_branding_addon_readable_errors.md).

---

## 8. Extender las pantallas

### 8.1 Añadir un módulo de datos al rail

1. Inserta una entrada en `LR_TOOL_SOURCES` (`tools_screen.js`) con `title`, `hint`, `model`,
   `fields`, `domain`, `order`, `limit`, `empty`, `columns` y `row(record)`.
2. Añade el módulo a `MODULES` en `pos_sidebar.js` (clave, etiqueta, icono — debe existir en
   `components.xml` —, título y grupo).
3. Decide si la clave navega a `LrToolsScreen` directamente o si otro addon registra una pantalla
   rica con el patrón "si `registeredScreens().has('LrXScreen')` entonces rica, si no `LrToolsScreen`".
4. No hace falta tocar la plantilla: el número de columnas se inyecta por `--lr-cols`.

### 8.2 Añadir un campo a la carta

Hay que tocar cuatro puntos coordinados:

1. `fields` y el diccionario de cada fila en `PosConfig.lr_catalog_data`.
2. El dict `clean` y las validaciones de `PosConfig.lr_catalog_save`.
3. `blankDraft()`, `selectProduct()` y `saveDraft()` en `catalog_screen.js`.
4. La plantilla `catalog_screen.xml` y, si aplica, `_syncPosMemory` para reflejarlo en el POS.

El color y las clases nuevas deben usar tokens de `tokens.css`; cualquier hex literal o variable
`--lr-catalog-*` declarada fuera de `tokens.css` hace fallar
`scripts/ui_check.sh` (ver
[configuración de despliegue](../../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md)).

---

## 9. Referencias cruzadas

- [la_recaida_branding_addon](../la_recaida_branding_addon.md) — manifiesto, bundles de assets y visión general del addon.
- [catalog_backoffice](la_recaida_branding_addon_catalog_backoffice.md) — contrato servidor de `lr_catalog_*` y permisos de encargado.
- [pos_shell](la_recaida_branding_addon_pos_shell.md) — rail de módulos, topbar y navegación que abre estas pantallas.
- [readable_errors](la_recaida_branding_addon_readable_errors.md) — `utils.js`, `notify.js` y mensajes de error del POS.
- [order_pay_role_and_receipts](la_recaida_branding_addon_order_pay_role_and_receipts.md) — reglas de pedido/cobro y tickets.
- [pos_admin_frontend_screens](../../pos_administration_and_configuration/la_recaida_pos_admin_addon/pos_admin_frontend_screens.md) — pantallas ricas de administración que sustituyen al fallback.
- [employee_pos_frontend](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon/employee_pos_frontend.md) — `LrEmployeeScreen`, destino real del módulo `personal`.
- [pos_inventory_integration](../../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/pos_inventory_integration.md) — `LrInventoryScreen`, destino real del módulo `inventario`.
- [qa_and_audit](../../audit_compliance_and_quality_assurance/qa_and_audit.md) — pruebas de navegador sobre las pantallas del POS.
