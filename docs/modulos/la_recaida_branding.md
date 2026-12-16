# la_recaida_branding

Ficha derivada del código el 2026-12-16. No se usó la documentación anterior (`docs/_legacy/`).

## 1. Identidad

- Nombre: La Recaída Branding. Versión: `20.0.3.0.0` (`__manifest__.py:3`). Categoría: Point of Sale.
- `depends`: `point_of_sale`, `pos_restaurant`, `pos_hr`, `l10n_mx`, `stock`, `hr`, `la_recaida_base` (`:8`). Sin hook ni aplicación.
- Concern real: identidad visual, plantillas de UI, avisos legibles y utilidades de frontend del POS. No define modelos (`models/__init__.py:1`).

## 2. Modelos

Ninguno propio. Solo hereda a nivel de JavaScript (patches Owl), no de ORM.

## 3. Vistas, menús y datos

| Archivo | Contenido |
|---|---|
| `views/lr_actions.xml:5-17` | Dos `ir.actions.act_window`: Inventario (`stock.quant`) y Personal (`hr.employee.public`), con `path` `lr-inventario` y `lr-personal`. El comentario indica que el rail del POS ya no las usa. |
| `views/pos_receipt_views.xml:3-10` | Acción de servidor "Imprimir cuenta" ligada a `pos.order` que ejecuta `records[:1].lr_receipt()`. |
| `views/pos_title_views.xml:3-7` | Hereda `point_of_sale.index` y sustituye el título por "Uastasi POS". |

## 4. Frontend

### Assets (`__manifest__.py:14-46`)
- `web.assets_backend`: `backend.css`.
- `web.assets_frontend`: `fonts.css`, `login.css`.
- `point_of_sale._assets_pos`: 18 archivos (tokens propios sobre los de `base`, componentes, avisos, plantillas Owl, utilidades, comanda, feedback de pago, pantalla de herramientas, PIN y tipografías).
- `point_of_sale.customer_display_assets`: tokens de `base` y propios, componentes y branding.

### JavaScript
| Archivo | Contenido |
|---|---|
| `static/src/js/utils.js:17-40` | Envuelve `navigator.serviceWorker.register` para que un fallo de registro no muestre el diálogo de error antes del NIP; devuelve un registro inerte. |
| `static/src/js/notify.js` | Capa de avisos legibles: niveles (`:18-23`), clasificación de excepciones (`:25-34`), `setNoticeRecorder` (`:45-47`), `recordNotice` (`:49-58`), `cleanText` (`:60-64`), `lrErrorText` (`:67-87`), 11 reglas de traducción de errores a lenguaje de barra (`:93-170`), `lrExplainError` (`:176`), `lrNotify` (`:223`), `lrNotifyError` (`:251`), dos manejadores en `registry.category("error_handlers")` (`:283-316`, `:323-345`). El grabador de avisos se inyecta desde fuera: branding no depende del módulo que los persiste (`:38-47`). |
| `static/src/js/comanda.js:16-99` | Libro de líneas enviadas por dispositivo en `localStorage` (`lr_sent_order_lines`, tope 40 cuentas): `fillLegend`, `pendingLines`, `pendingQty`, `changedSinceSend`, `legendFromOrder`. Calcula deltas de comanda por UUID de línea; ignora líneas sin estación (`false`) y cursos sin disparar. |
| `static/src/js/payment_feedback.js:14-57` | Parchea `PaymentScreenStatus.lrAmountText` (saldo en positivo con `Math.abs`) y `FeedbackScreen.lrReceivedLines`/`lrChangeText` (pagos recibidos sin el cambio negativo y cambio devuelto). |
| `static/src/js/tools_screen.js:22-154` | `LR_TOOL_SOURCES` para `inventario` (`stock.quant` interno) y `personal` (`hr.employee.public`); componente `LrToolsScreen` (`:70-147`) registrado en `pos_pages` con ruta `/pos/ui/{config}/module/{module}` (`:149-154`). |
| `static/src/js/login_pin.js:46-105` | Parchea `LoginScreen.setup`: abre el PIN directo con `pos_hr`, añade envío por Enter y un botón táctil con `MutationObserver` acotado al contenedor del login. |

### Plantillas Owl (`static/src/xml/`)
- `components.xml:10-81`: `la_recaida_branding.LrGlyph`, set de iconos SVG inline (back, refresh, search, plus, close, check, chevron-down, receipt, beer, printer, cash, list, box, users, settings, lock, clock).
- `notify.xml:8-21`: extiende `web.NotificationWowl` para mostrar título + mensaje cuando la clase incluye `lr-notice`.
- `payment_feedback.xml:5-29`: extiende `point_of_sale.PaymentScreenStatus` (importe positivo) y `point_of_sale.FeedbackScreen` (efectivo recibido y cambio).
- `tools_screen.xml:6-80`: pantalla `LrToolsScreen` con búsqueda, refresco, conteo y tabla.

### CSS
`tokens.css` (refuerza la paleta de `base`), `components.css`, `branding.css`, `notify.css`, `fonts.css`, `login.css`, `backend.css`.

## 5. Seguridad

Sin grupos, ACL ni reglas propias. Las pantallas de herramientas leen con los derechos del cajero (`stock.quant`, `hr.employee.public`) desde el POS (`tools_screen.js:130-135`). El registro de avisos se delega a un grabador externo (`notify.js:43-47`).

## 6. Tests

Dos tours de UI (`post_install`, login `pos_admin`):
- `tests/test_navigation_tour.py:27-28`: tour `LrBrandingNavigationTour` con categoría y productos creados en `setUpClass`.
- `tests/test_ui_smoke_tour.py:9-10`: tour `LrUnifiedUiSmokeTour`.

## 7. Observaciones

1. Es un módulo puramente de frontend y vistas; no tiene modelos ni seguridad propios.
2. Aporta 18 entradas al bundle POS y 4 al de pantalla de cliente (`__manifest__.py:22-45`), pese a que su concern declarado sea identidad visual.
3. `login_pin.js` inyecta un botón real en el DOM del login y lo reinyecta con `MutationObserver` (`:77-103`).
4. `tools_screen.js` consulta modelos de backend desde el POS con permisos del cajero, sin RPC propio (`:130-135`).
5. El libro de líneas enviadas vive en `localStorage` del dispositivo (`comanda.js:16-19`): no se comparte entre terminales.
6. Las acciones de backend de `lr_actions.xml` siguen existiendo aunque el comentario diga que el rail ya no las usa (`:3-4`).
