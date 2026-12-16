# la_recaida_catalog

Ficha derivada del código el 2026-12-16. No se usó la documentación anterior (`docs/_legacy/`).

## 1. Identidad

- Nombre: La Recaída Catálogo. Versión: `20.0.1.0.0` (`__manifest__.py:3`).
- `depends`: `point_of_sale`, `product`, `account`, `la_recaida_base` (`:8`). No es aplicación, sin hook, sin `data/`.
- Concern: carta del POS: consulta, alta/edición y archivado de productos desde una pantalla propia.

## 2. Modelos

### `product.template` (hereda)
`extra-addons/la_recaida_catalog/models/product_template.py:4-11`

- `lr_pos_archived` (Boolean, default `False`): marca el producto archivado desde la carta para poder listarlo y reactivarlo (`:7-11`).

### `pos.config` (hereda)
`extra-addons/la_recaida_catalog/models/pos_config.py:10-323`

#### Permisos y helpers

| Miembro | Contrato |
|---|---|
| `_lr_catalog_is_manager()` | Delega en `env.user.lr_is_pos_manager()` de `la_recaida_base` (`:16-17`). |
| `_lr_catalog_require_manager()` | `AccessError` si no es encargado (`:19-23`). |
| `_lr_catalog_require_user()` | `AccessError` si no tiene `point_of_sale.group_pos_user` (`:25-29`). |
| `_lr_catalog_config(config_id)` | Delega en `_lr_pos_config`: valida entero, existencia y compañía (`:31-33`). |
| `_lr_catalog_image(image)` | Convierte base64 en data URI; detecta SVG, PNG, JPEG o WEBP por los primeros 64 bytes decodificados (`:35-55`). |
| `_lr_catalog_int_ids(value)` | Exige lista/tupla de ids convertibles a entero; devuelve únicos ordenados; `UserError` si no (`:57-69`). |

#### Lectura: `lr_catalog_data(config_id)`
`:74-152`. Requiere usuario POS (`:76`) y configuración válida (`:77`). Busca hasta 500 `product.template` con `sale_ok`, no servicio y (activos disponibles en POS o con categoría POS) o `lr_pos_archived` (`:78-96`). Devuelve:

- `products[]` con `id`, `name`, `list_price`, `barcode`, `available_in_pos`, `active`, `lr_pos_archived`, `pos_categ_ids`, `taxes_id`, `image` y `standard_price` **solo si es encargado** (`:98-131`; el costo se inserta en `:109-110`).
- `categories` (`pos.category`), `taxes` (venta, de la compañía, activos), `default_tax_ids` (impuesto de venta de la compañía), `currency` y `can_edit` (`:132-152`).

#### Escritura: `lr_catalog_save(config_id, product_id, vals)`
`:157-272`. Requiere encargado (`:159`). Trabaja con `product.template.sudo()` porque el encargado POS no tiene escritura sobre producto; el comentario lo justifica (`:164-166`). Validaciones:

1. `vals` debe ser dict (`:161-162`).
2. Si el producto existe: id válido y existente; no global (sin compañía) y de la misma compañía del POS (`:167-184`).
3. Nombre obligatorio (`:186-188`).
4. `list_price` y `standard_price` numéricos y no negativos (`:190-200`).
5. Código de barras único entre productos (`:202-212`).
6. Imagen base64 válida y ≤ 2 MB (`MAX_IMAGE_BYTES`, `:7`, `:217-233`); vacía limpia la imagen de un producto existente.
7. Categorías POS existentes (`:235-240`).
8. Impuestos existentes, de venta y de la misma compañía (`:242-254`).

Luego escribe, o crea con `type: consu`, `is_storable: True`, `sale_ok: True`, disponible en POS y compañía del POS (`:256-271`). Devuelve el id.

#### Archivado: `lr_catalog_archive(config_id, product_id, archive=True)`
`:274-323`. Requiere encargado y producto de la compañía. Al archivar, rechaza si hay líneas de orden en borrador con ese producto (`:295-307`); escribe `active=False`, `available_in_pos=False`, `lr_pos_archived=True` (`:308-314`). Al desarchivar, `active=True`, `available_in_pos=True`, `lr_pos_archived=False` (`:315-322`).

## 3. Vistas, menús y datos

Sin vistas XML ni datos: la pantalla se inyecta en el POS por assets. El campo `lr_pos_archived` se muestra a través de la pantalla propia.

## 4. Frontend

- Assets en `point_of_sale._assets_pos`: CSS, XML y JS de la pantalla (`__manifest__.py:9-15`).
- Componente Owl `LrCatalogScreen` (`static/src/js/catalog_screen.js:20`) registrado en `registry.category("pos_pages").add("LrCatalogScreen", …)` (`:386`).
- Plantilla `la_recaida_catalog.LrCatalogScreen` (`static/src/xml/catalog_screen.xml:4`), que reutiliza `la_recaida_branding.LrGlyph` (`:11`).
- Métodos del componente (`catalog_screen.js`): `setup`, `blankDraft`, `loadCatalog`, `getCategoryName`, `getFilteredProducts`, `formatPrice`, `initial`, `hasCategory`, `hasTax`, `setAvailFilter`, `setCategory`, `onQueryInput`, `onNameInput`, `onBarcodeInput`, `onPriceInput`, `onCostInput`, `selectProduct`, `startNewProduct`, `toggleCategory`, `toggleTax`, `adjustPrice`, `toggleDraftAvailability`, `onImage`, `showToast`, `_syncPosMemory`, `saveDraft`, `back`, `archiveProduct`.
- RPC que consume: `lr_catalog_data` (`:72`), `lr_catalog_save` (`:329`), `lr_catalog_archive` (`:367`). `_syncPosMemory` (`:280-294`) actualiza la copia en memoria de `product.template` del POS.
- La imagen del cliente se limita a 2 MB en JS (`:18`), igual que en el servidor.

## 5. Seguridad

Sin grupos ni ACL propios. Usa grupos core POS y la autoridad de `la_recaida_base`. La escritura eleva privilegios con `sudo` **después** de validar compañía, precios, impuestos y categorías (`pos_config.py:166-254`). El costo (`standard_price`) no se devuelve ni se escribe para cajeros.

## 6. Tests

`extra-addons/la_recaida_catalog/tests/test_catalog_cost.py` (4 tests, `post_install`):

- `test_cashier_read_hides_cost`: cajero no puede editar y la fila no trae `standard_price`, sí `list_price` (`:41-47`).
- `test_manager_read_keeps_cost`: encargado ve `can_edit` y el costo real (`:49-54`).
- `test_cashier_cannot_write_cost`: guardar costo como cajero lanza `AccessError` y no cambia el producto (`:56-64`).
- `test_manager_can_write_cost`: el encargado cambia costo y precio (`:66-78`).

## 7. Observaciones

1. La lectura usa el entorno normal del usuario; la escritura usa `sudo` acotado por validaciones (`pos_config.py:78-96`, `:166`).
2. `lr_catalog_data` limita a 500 productos (`:94`): la carta completa no se pagina.
3. `_lr_catalog_image` solo infiere el MIME por los primeros bytes decodificados (`:43-55`); no valida que el contenido sea una imagen completa.
4. Al desarchivar se fuerza `available_in_pos=True` (`:316-320`), sin recordar la disponibilidad previa.
5. La creación de producto fija `is_storable: True` (`:265`), lo que lo vuelve inventariables aunque el servicio no lo pida.
6. El precio se guarda en `list_price` sin impuesto; el impuesto se resuelve aparte (`taxes_id`), consistente con el resto del POS.
