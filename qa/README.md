# QA E2E del POS — La Recaída Bar

Harness de Playwright para verificar el POS (Odoo 20 + Owl) por pantalla y el
flujo de cobro. No forma parte de Odoo: vive fuera de `extra-addons/` y no se
carga en el servidor.

## Requisitos

- Stack levantado: `docker compose up -d` y la instancia de desarrollo
  (`docker compose --profile dev up -d odoo-dev`) sirviendo `odoo_pos_staging`
  en `http://127.0.0.1:8070`.
- Node 20+ y Chromium de Playwright.

```bash
cd qa
npm install
npx playwright install chromium   # una sola vez
```

## Ejecutar

```bash
npm test                 # solo lectura: login + pantallas + KDS
npm run test:screens     # barrido de pantallas del POS
npm run test:kds         # tablero de barra y cocina
npm run test:inventario  # stock, mínimos y filtros
npm run test:personal    # empleados, turnos y propinas del día
npm run test:dividir     # divide una cuenta y crea la cuenta hija (escribe)
npm run test:reembolso   # cobra y devuelve la venta en efectivo (escribe)
QA_ALLOW_WRITES=1 npm test   # incluye cobro, división y reembolso (escribe en la base)
npm run report           # abre el reporte HTML de la última corrida
```

Cada corrida escribe `playwright-report/index.html` (reporte HTML con las
capturas de cada paso adjuntas) y `test-results/` con trazas de los fallos;
ambos están ignorados por git.

Variables de entorno (todas opcionales):

| Variable | Por defecto | Uso |
|---|---|---|
| `QA_BASE` | `http://127.0.0.1:8070` | URL del servidor |
| `QA_DB` | `odoo_pos_staging` | Base del login web |
| `QA_CONFIG` | `2` | Id de `pos.config` |
| `QA_USER` / `QA_PASSWORD` | `admin` / `admin` | Usuario del backend |
| `QA_PIN` | `1111` | NIP del empleado en el POS |
| `QA_CASHIER` | `Administrator` | Empleado a seleccionar |
| `QA_ALLOW_WRITES` | — | `1` habilita specs que crean pedidos y pagos |

## CI

El job `qa-writes` de `.github/workflows/ci.yml` levanta una base desechable
`odoo_pos_qa_writes` sembrada con `scripts/qa_seed_writes.py` y ejecuta
`npm run test:writes` con `QA_ALLOW_WRITES=1` (cobro, división y reembolso).
El job `qa-smoke` usa `odoo_pos_staging` limpia, sembrada con
`scripts/qa_seed_smoke.py`, y ejecuta solo los specs de lectura.

## Reglas

- Apunta a **staging** por defecto. Contra producción (`QA_BASE=https://127.0.0.1:8443`)
  corre solo `npm test` sin escrituras: el POS puede abrir o retomar una sesión de caja.
- El flujo de cobro crea pedidos reales, el de división crea cuentas hijas y
  el de reembolso crea una orden negativa. Verifica que la base objetivo no sea
  `odoo_pos` antes de usar `QA_ALLOW_WRITES=1`.
- La división exige 2+ unidades en la cuenta y `lr_split_enabled` en la config;
  el reembolso exige la capacidad `lr_can_refund` (o aprobación con PIN).
- El empleado necesita capacidades de caja en la base de pruebas
  (`lr_can_take_orders`, `lr_can_pay`). En staging se aplican con
  `scripts/backfill_employee_caps.py` o el preset de rol.

## Estructura

```
qa/
├── playwright.config.mjs   # baseURL, timeouts, trazas
├── lib/pos.mjs             # login, PIN, salón, carrito, cuentas, propina, capturas
└── specs/
    ├── login.spec.mjs      # login del backend
    ├── screens.spec.mjs    # salón, cuentas, catálogo, inventario, personal, consola
    ├── kds.spec.mjs        # tablero de comandas de barra y cocina
    ├── inventario.spec.mjs # stock, mínimos y filtros
    ├── personal.spec.mjs   # empleados, turnos y propinas del día
    ├── cobro.spec.mjs      # mesa → comanda → propina → efectivo → cambio (escritura)
    ├── dividir.spec.mjs    # divide la cuenta y crea la hija sin perder total (escritura)
    └── reembolso.spec.mjs  # cobra una venta y la devuelve desde Cuentas (escritura)
```

## Limitaciones conocidas

- La **propina** exige `iface_tipproduct` y `tip_product_id` en la config y una
  sesión POS **abierta después** de activarlos: el POS lee la config al abrir la
  sesión. Si la sesión es vieja, ciérrala y abre una nueva antes de correr
  `test:writes`.
- El producto de propina debe estar **activo** y con `default_code = TIPS`: el
  estándar del POS (`la_recaida_pos_standard`) reaplica la propina buscándolo
  por ese código, y si no lo encuentra la apaga (`iface_tipproduct = false`).
- La impresión de la comanda depende de las impresoras configuradas en la base;
  el harness verifica el envío lógico, no el papel.
- El **reembolso** crea una cuenta negativa a partir de la línea marcada en
  Cuentas y abre la pantalla de pago: un solo clic en la actionpad. Se apunta por
  clase (`.pay-order-button`) y no por texto, porque las filas de Cuentas de
  reembolsos ya cobrados también contienen «Reembolso» en su nombre.
- Cada corrida de **división** deja las dos cuentas de la mesa en borrador: la
  mesa queda ocupada. Si se agotan las mesas libres, borra esos borradores en
  staging antes de repetir la suite.
