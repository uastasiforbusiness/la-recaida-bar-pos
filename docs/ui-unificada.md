# UI unificada del POS — estado 2026-12-11

Alcance: `extra-addons/la_recaida_branding` (capa compartida) y las pantallas de
`la_recaida_pos_admin`, `la_recaida_employees` y `la_recaida_pos_ops`.
Sin cambios de modelos, RPC, permisos ni flujos de dinero.

## Qué se unificó

| Pieza | Antes | Ahora |
|---|---|---|
| Colores y tamaños | `--lr-admin-*`, `--lr-inv-*`, `--lr-emp-*`, `--lr-floor-*` copiados en 4 hojas | Solo `static/src/css/tokens.css` |
| Cabecera de pantalla | 6 implementaciones con alturas 42/48 px | `components.css` define una vez `.lr-screen-head` y los alias `.lr-admin-head`, `.lr-inv-head`, `.lr-emp-head` |
| Pestañas y segmentos | Cada pantalla con su borde y relleno | `.lr-tabs` / `.lr-segment` + alias |
| Botones | 5 definiciones (9 px, 48 px, 11–14 px) | `.lr-btn` con variantes `--primary`, `--secondary`, `--danger`, `--icon`, `--small` |
| Tarjetas, KPI, tablas | Repetidas por pantalla | `.lr-card`, `.lr-kpi`, `.lr-table` + alias |
| Píldoras de estado | 6 verdes y 6 rojos distintos | `.lr-pill` con `--ok`, `--warn`, `--danger`, `--info`, `--muted` |
| Campos | Inputs de 34/36/40 px y selects nativos | `.lr-field`/`.lr-input`/`.lr-select` con altura 44 px y anillo de foco |
| Avisos | 6 canales | `.lr-banner` para error de página y `.lr-toast` para el aviso flotante |
| Salón | Paleta clara fija (`--lr-floor-*`) | Tokens semánticos: sigue el tema `lr_theme` |
| KDS | Colores y fuentes propios en el CSS embebido | `tokens.css` + `body class="lr-app"` |
| Rail | 7 iconos sin texto | Etiquetas, grupos Venta / Operación / Sistema, `aria-current`, preferencia en `localStorage` |
| Títulos | Repetidos en barra superior y en la pantalla | Solo en la pantalla; la barra superior muestra el puesto |

Foco: regla única `:focus-visible` (anillo ámbar de 2 px) para todo el POS y el KDS.
Iconos: `la_recaida_branding.LrGlyph` (SVG en línea) es el único juego de iconos;
lo usan las cabeceras y el rail. `LrIcon` se retiró por duplicado.

Las hojas de pantalla conservan solo su layout. Cabecera, pestañas, botones,
tarjetas, KPI, tablas, píldoras, campos, avisos, cajón y diálogo se definen una
vez en `components.css` y se reutilizan con alias.

## Cómo se aplica

Los assets nuevos (`components.css`, `components.xml`) están en
`point_of_sale._assets_pos` y en `point_of_sale.customer_display_assets`.
Para verlos hay que actualizar los módulos en la base `odoo_pos`:

```bash
docker compose exec odoo odoo -d odoo_pos -u la_recaida_branding --stop-after-init
```

Después, recargar el POS con caché limpia. No reiniciar contenedores.

## Verificación

```bash
./scripts/ui_check.sh                       # colores, variables locales, !important
ruff check extra-addons/la_recaida_* scripts
ty check extra-addons/la_recaida_* scripts
oxlint extra-addons/la_recaida_*/static/src/js
```

Tours: `navigation_tour`, `operational_options_tour`, `qa_tours` y el nuevo
`LrUnifiedUiSmokeTour` (`ui_smoke_tour.js`). El 2026-12-11 se ejecutaron el de
humo y el de navegación: pasan. El de opciones operativas falla en «Open
Register» porque su test activa `module_pos_hr` y el POS abre en el NIP.
Ganchos estables para pruebas: `data-lr-screen` (admin, inventory, employees,
catalog, tools, split) y `data-lr-module` en el rail.

## Pendiente

1. **`!important`**: sigue en 577. La mayoría pisa el POS nativo y no se retira
   sin revisar el resultado en pantalla, pantalla por pantalla.
2. **F6 · hub único**: la consola mantiene pestañas «Carta» y «Personal» que
   abren `LrCatalogScreen` y `LrEmployeeScreen`. Falta fundirlas y retirar
   `LrToolsScreen` (solo lectura de `stock.quant` y `hr.employee.public`).
3. **Componente `LrScreen`**: la cabecera quedó como una sola definición de
   estilos con alias, no como componente Owl. Un componente exige registrar el
   import entre módulos (`la_recaida_pos_admin` → `la_recaida_branding`), y eso
   no se pudo probar en navegador en esta sesión.
4. **QA visual**: no se abrió el navegador. Antes de desplegar hay que revisar
   Salón (tema oscuro y claro), las 8 pestañas de la consola, Inventario,
   Personal, Carta, Dividir cuenta y `/kds` en 1024×768, 1280×800 y 1440×900.
