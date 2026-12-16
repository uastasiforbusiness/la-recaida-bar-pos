# QA para POS de restaurante — industria, estándares, herramientas y flujo

**Fecha:** 2026-12-12 · **Alcance:** POS de restaurante/bar (Odoo 20 Community + capas propias).
**Método:** investigación de fuentes primarias de industria (Square, Toast, Stripe, NCR Voyix),
estándares (PCI SSC, EMVCo, OWASP, ISTQB/ISO), fuente de Odoo 20 (`reference/odoo-20.0/` y
GitHub 20.0), repositorios y comunidades. Revisión del QA actual del proyecto
(`QA-REPORT.md`, `docs/historico/qa-final.md`, `docs/pos-invariantes.md`, `tests/`).
**Límite:** no se ejecutaron pruebas ni se consultó la base de producción para este informe.
Las afirmaciones de terceros se citan como documentación del proveedor, no como benchmark
independiente. Los umbrales numéricos propuestos son puntos de partida, no garantías.

---

## 0. Veredicto en una página

Probar un POS no es probar una pantalla. La industria prueba **cuatro sistemas que fallan de
forma distinta**:

1. **Dinero** — precios, impuestos incluidos, propinas, descuentos, división de cuenta,
   redondeo, pagos mixtos, cambio, reembolsos y arqueo.
2. **Estado** — orden, línea, mesa, sesión, KDS y evento de auditoría. Un estado imposible
   (orden pagada que se edita, mesa libre con deuda, sesión duplicada) es un bug aunque la UI
   se vea bien.
3. **Tiempo real y recuperación** — offline, reconexión, cola idempotente, delta de comanda,
   impresora caída, terminal de pago lento o ausente.
4. **Seguridad y cumplimiento** — alcance PCI, PIN/roles, datos de tarjeta, auditoría
   inmutable y cadena de evidencia.

Lo que hacen los líderes:

- **Square** ejecuta ~6 000 pruebas de instrumentación Android en **cada pull request** sobre
  Firebase Test Lab para un POS de ~1.5 M de líneas; además instrumenta logcat, video, trazas
  y repetición de tests flaky (blog de ingeniería, 2020).
- **Toast** documenta el modo offline como un flujo de negocio completo: qué se puede cobrar,
  qué queda en cola, qué se reconcilia al volver y qué debe hacer el personal mientras tanto.
- **Stripe Terminal** permite probar el flujo de cobro con lector simulado y tarjetas de
  prueba, incluido el modo offline, sin hardware físico.
- **Odoo 20** separa pruebas Python (`TransactionCase`, `Form`), pruebas JS (Hoot) y **tours**
  de integración (`HttpCase.start_tour`), con utilidades propias del POS
  (`TestPointOfSaleHttpCommon`, `start_pos_tour`, `with_new_session`).

Conclusión para La Recaída: el proyecto ya tiene una base seria (**51 archivos de test, 360
métodos, 12 tours**), pero el QA reportado sigue dejando fuera los flujos que más dinero
mueven: **cobro validado, propina, cambio, comanda impresa, reembolso, cancelación y cierre
con arqueo**. Ese es el hueco P0, no la falta de herramientas.

La propuesta de este documento es un flujo de **6 capas y 8 compuertas**, con Odoo tours como
E2E nativo, Playwright para el shell propio, emuladores ESC/POS y Toxiproxy para hardware/red,
y las 23 invariantes como oráculo de negocio.

---

## 1. Fuentes líderes: quién dice qué y para qué sirve

### 1.1 Ingeniería de vendors (fuente primaria)

| Fuente | Qué aporta | Cómo usarla en este proyecto |
|---|---|---|
| **Square — Instrumenting Firebase Test Lab** (2020) | 6 000 tests Android por PR; listener de crashes, video con nombre de test, trazas, regla para repetir flaky tests | Modelo de CI para POS móvil: cada PR corre la suite; un fallo debe dejar evidencia (video/traza), no solo “falló” |
| **Square — Evolution of Developer Productivity, Part Four** | Inversión en reliability y test engineering; calidad como sistema, no como fase | Argumento para presupuesto: el coste está en el mantenimiento y la evidencia, no en comprar una herramienta |
| **Square Developer Forums — Test on real Square device** | El POS/hardware de Square no permite login de sandbox; se prueba en producción con una ubicación separada | Regla de oro: **el hardware real no se simula del todo**. Todo lo que toca lector, gaveta o impresora necesita una pasada física |
| **Toast — Offline mode / Offline payments / Admin offline** | Entrada a offline (~40 s sin red), pagos con tarjeta en segundo plano, una sola terminal operando offline, conservar recibos firmados, reconciliación al volver | Casos de prueba offline concretos: qué funciona, qué no, cuánto dura y cómo se concilia |
| **Toast — Best practices and available operations (offline)** | Reglas operativas: usar una sola terminal, conservar copias firmadas, comportamiento de KDS/online ordering | Checklist de aceptación offline para el bar |
| **Stripe Terminal — Testing** | Lector simulado, tarjetas de prueba, escenarios de decline, actualización de lector, modo offline | Si el bar usa terminal integrado o Stripe, automatizar el flujo sin hardware |
| **NCR Voyix — POS futuro / releases certificados** | Despliegue continuo y certificación por release en POS de retail | Recordatorio: en POS, “pasar tests” no equivale a “release certificado”; hay matriz de hardware/versión |

**Lectura crítica:** los blogs de vendors muestran su escala, no la de un bar. No se copia el
volumen; se copia la **disciplina**: suite por PR, evidencia por fallo, hardware en el bucle y
offline tratado como flujo de primera clase.

### 1.2 Estándares y marcos de referencia

| Norma / marco | Qué exige o aporta | Aplicación práctica |
|---|---|---|
| **PCI DSS v4.0.1** | Protección de datos de tarjeta; desde el 31-03-2025 son obligatorios requisitos futuros como inventario de componentes (6.3.2), gestión de scripts en página de pago (6.4.3) y detección de manipulación (11.6.1). Las cajas POS tienen una excepción práctica de MFA | Si el POS no almacena PAN y delega en terminal certificado, el alcance se reduce; documentarlo y probarlo (no loguear PAN, no persistir track data) |
| **PCI PTS POI** | Certificación de seguridad del dispositivo de pago (PIN entry, tamper) | No es responsabilidad del software propio, pero sí lo es **no degradar** el flujo: no capturar PIN, no interceptar track, no reenviar datos |
| **EMVCo L1/L2** | Nivel 1 (hardware/contactless) y nivel 2 (kernel de aplicación) | Si se integra un lector, exigir certificados vigentes y probar tarjetas reales de cada marca |
| **PCI CPoC / MPoC** | Pago contactless en móvil/tablet (SoftPOS) | Solo relevante si el bar cobra con el teléfono como terminal; hoy no es el caso |
| **OWASP MASVS / MASTG** | Estándar de seguridad de apps móviles (almacenamiento, red, auth, cripto, resiliencia) | Aplica al shell táctil si se empaqueta como app; en web, usar ASVS como referencia |
| **ISO/IEC 25010** | Modelo de calidad: idoneidad funcional, eficiencia, compatibilidad, usabilidad, fiabilidad, seguridad, mantenibilidad | Útil para nombrar el riesgo de cada prueba y no probar “todo contra todo” |
| **ISO/IEC/IEEE 29119** | Proceso y documentación de pruebas | Da estructura a plan, diseño, ejecución y reporte; no obliga a burocracia |
| **ISTQB — risk-based testing** | Priorizar por riesgo (probabilidad × impacto) | P0 dinero/estado; P1 offline/hardware; P2 cosmética |
| **WCAG 2.2 AA** | Contraste, tamaño de objetivo táctil, foco, errores | Un POS se usa de pie, con prisa y con guantes; el estándar web se queda corto, pero es el mínimo |

### 1.3 GitHub y código abierto (lo verificable)

**Odoo 20 — fuente local y GitHub**

- `addons/point_of_sale/tests/` separa: `test_point_of_sale_flow.py` (flujo de negocio),
  `test_frontend.py` (tours/UI), `test_pos_accounting.py` (contabilidad),
  `test_pos_cash_rounding.py`, `test_pos_products_with_tax.py`, `test_report_session.py`,
  `test_order_receipt.py`, `test_performances.py`, entre otros.
- `TestPointOfSaleHttpCommon` aporta `start_pos_tour`, `with_new_session` y
  `_get_url`; los tours viven en `static/tests/pos/tours/` con utilidades reutilizables.
- Tours existentes que sirven de plantilla directa: `payment_screen_tour.js`,
  `tip_after_payment_tour.js`, `synchronization_tour.js`, `order_receipt.js`,
  `pos_cash_rounding_tour.js`, `barcode_scanning_tour.js`, `pos_combo_tour.js`,
  `product_variants_tour.js`, `pos_performance_tour.js`, `ticket_screen_tour.js`.
- `test_performances.py` usa el tag `pos_performance` (opt-in) y un tour con 20 000
  productos; `test_frontend.py` prueba sincronización orden por orden
  (`test_sync_from_ui_one_by_one`) y órdenes draft que no sincronizan.
- La guía oficial `skills/odoo-guidelines/guidelines/tests.md` (rama 20.0) añade reglas que
  casi nadie aplica: importar el test desde `tests/__init__.py`, definir la clase en ese
  archivo, no heredar tests silenciosamente, usar `mock_datetime_and_now` cuando se prueba
  `create_date`, verificar JSON-RPC por `result` y no por HTTP 200, y dejar el tour en estado
  estable al final.
- **Contradicción útil:** la guía 20.0 dice que el tag por defecto es `standard` +
  `post_install`; la página de documentación todavía dice `at_install`. No confiar en la
  memoria: leer la línea final `... of N tests` y fijar explícitamente un solo tag.

**Herramientas open source que valen para POS**

| Repo / proyecto | Uso | Nota |
|---|---|---|
| `microsoft/playwright` | E2E web, trace viewer, screenshots, video, `toHaveScreenshot` | Ya hay MCP Playwright en el proyecto; el siguiente paso es el runner en CI |
| `mobile-dev-inc/maestro` | UI móvil declarativa (YAML) para Android/iOS | Útil si el POS se empaqueta como app o se prueba en tablet |
| `appium/appium` | Automatización móvil con WebDriver | Más control y más mantenimiento; Maestro suele ser más rápido de arrancar |
| `Shopify/toxiproxy` | Proxy TCP para latencia, timeout, reset, bandwidth | La forma más limpia de probar offline/reconexión sin apagar la red del host |
| `roydejong/EscPosEmulator` | Emulador de impresora ESC/POS por TCP | Verificar el ticket sin gastar papel |
| `FilipChalupa/virtual-thermal-printer` | Emulador web ESC/POS/EPOS | Inspección visual del recibo en navegador |
| `jflaflamme/escpresso` | Emulador ESC/POS con GUI y tests shell | Útil para snapshots de comandos |
| `iso8583.studio` / `bassrehab/ISO8583-Simulator` | Simuladores ISO 8583/EMV | Solo si se integra un switch/adquirente propio; no para el flujo estándar de Odoo |
| `pos-emu` (PyPI) | Simulador EMV/ISO 8583 con escenarios | Referencia para pruebas de terminal; revisar licencia y madurez antes de adoptar |
| `pytest` + Odoo `TransactionCase` / `Form` | Unitarias y de ORM | Base ya existente en el proyecto |
| `k6` / `Locust` | Carga HTTP/JSON-RPC | Para simular N terminales y picos de sincronización |
| `axe-core` / `Pa11y` | Accesibilidad automatizada | Complemento, no sustituto de la prueba manual |
| `pytest-html` / `Allure` | Reporte de ejecución | Evidencia legible para el dueño/encargado |
| `Pact` | Contract testing | Solo si aparecen integraciones externas (delivery, pagos, facturación) |

**Proyectos POS de referencia para leer diseño y tests**

- **Odoo `point_of_sale`** (20.0): la referencia más cercana; sus tours y tests de
  contabilidad/sesión son el mejor material de estudio.
- **FloreantPOS** (Java, archivado): POS de restaurante con tickets, split, merge, void,
  propinas y reportes; útil para comparar vocabulario y casos límite.
- **NexoPOS / UnicentaPOS**: POS de retail/restaurante; útiles para ver modelos de datos y
  reportes, no como estándar de calidad.

### 1.4 Comunidades y redes (radar de síntomas, no especificación)

- **r/POS** y **r/restaurantowners**: los hilos recurrentes son congelamientos en hora pico,
  doble cobro, KDS que se cae, pérdida de conectividad y terminales que “se desincronizan”.
  Sirven para priorizar escenarios de caos; no para copiar requisitos.
- **Square Developer Forums**: dudas reales de integración (sandbox vs producción, hardware,
  webhooks). Buen lugar para detectar casos borde de pagos.
- **Toast Central / support**: documentación operativa de offline, KDS y transferencias.
- **Odoo Forum**: problemas de tours POS, `HttpCase`, assets y sesiones; útil para depurar,
  con la advertencia de que muchas respuestas son de versiones antiguas.
- **GitHub Issues** de Odoo y de los emuladores: mejor fuente para bugs conocidos y
  limitaciones reales que la documentación comercial.

**Regla de uso:** una queja de Reddit no es un requisito; se convierte en hipótesis de riesgo.
Se valida con una prueba reproducible en staging y, si aplica, con una invariante.

---

## 2. Reglas duras de QA para un POS de restaurante

Estas reglas son independientes de Odoo. Se agrupan por sistema y cada una tiene una
verificación. Las que ya existen en el proyecto se mapean a `docs/pos-invariantes.md`.

### 2.1 Dinero

| ID | Regla | Verificación |
|---|---|---|
| D1 | El precio de carta es el precio final (IVA incluido). Nunca se suma impuesto encima. | Venta de $95 → ticket $95, base + IVA desglosados por dentro (I2) |
| D2 | Los totales se calculan con el motor fiscal (`account.tax.compute_all`), no a mano. | Test unitario con 0 %, 16 %, exento, descuento y propina |
| D3 | Σ líneas = total; Σ pagos = total; cambio = pago negativo; `amount_return ≥ 0`. | I1 e I3 en SQL + test de orden pagada |
| D4 | La división de cuenta conserva centavos: Σ partes = total y el residuo va a una sola parte. | I4: $260 / 3 → 86.67 + 86.67 + 86.66 |
| D5 | La propina no es venta gravada ni infla la base del IVA. | I5: producto TIPS sin impuestos; reporte separado |
| D6 | Descuentos y promociones se aplican una vez, en el orden definido, y quedan auditados. | Casos de descuento por línea, por orden, cupón y combinación |
| D7 | El redondeo de efectivo es explícito y configurable; no se “ajusta” el total a mano. | Test de redondeo a 0.05/0.10 y reporte de diferencia |
| D8 | Reembolso = orden negativa ligada línea a línea a la original; nunca edición de la pagada. | I6 + prueba de UI y de ORM |

### 2.2 Estado e inmutabilidad

| ID | Regla | Verificación |
|---|---|---|
| E1 | Orden pagada y sesión cerrada son inmutables; toda corrección es un documento nuevo. | Intento de escritura → error o evento de auditoría |
| E2 | Una sola sesión `opened` por configuración POS. | I10 en SQL |
| E3 | Mesa ocupada ⇔ órdenes abiertas; unir/transferir no pierde líneas. | I7 + tour de merge/transfer |
| E4 | No hay líneas huérfanas ni pagos huérfanos. | I8 e I3 |
| E5 | Toda operación sensible (cancelar, descontar, reabrir, ajustar) exige motivo y aprobador. | I23 / `lr.audit.event` |
| E6 | La cadena de auditoría es verificable y append-only; no se “corrige” un evento. | Verificación de hash + paquete de evidencia |

### 2.3 Tiempo real, offline y recuperación

| ID | Regla | Verificación |
|---|---|---|
| T1 | La venta puede completarse sin red; la cola es idempotente y se reconcilia al volver. | Toxiproxy: cortar, vender, reconectar; comparar totales y estados |
| T2 | El cliente nunca ve “cobrado” si el pago no quedó confirmado. | Estados `pending/authorized/captured/failed` y UI coherente |
| T3 | La comanda imprime solo líneas nuevas o modificadas (delta), sin duplicar. | Tour de comanda + inspección de texto ESC/POS |
| T4 | Impresora caída no bloquea el cobro; se encola o se marca para reintento. | Apagar emulador, cobrar, verificar cola y reintento |
| T5 | KDS y POS convergen: un cambio de estado se refleja una vez, sin bucles. | Tour KDS + evento de routing |

### 2.4 Hardware

| ID | Regla | Verificación |
|---|---|---|
| H1 | El ticket contiene los datos correctos y se corta/imprime una sola vez. | Emulador ESC/POS + snapshot de texto |
| H2 | La gaveta se abre solo en el cobro en efectivo (o con permiso), no en cada venta. | Prueba con emulador/serial y prueba física |
| H3 | El escáner acepta código válido, inválido y duplicado sin romper el carrito. | Tour de barcode + entrada manual |
| H4 | El terminal de pago maneja decline, timeout, cancelación y doble tap. | Lector simulado / tarjetas de prueba / terminal real |
| H5 | La pantalla de cliente y el KDS no muestran datos de tarjeta ni información sensible. | Revisión visual + inspección de payload |
| H6 | La impresora y la gaveta se recuperan tras un reinicio del equipo. | Prueba física de ciclo de energía |

### 2.5 Seguridad y privacidad

| ID | Regla | Verificación |
|---|---|---|
| S1 | El POS no almacena PAN, track data, PIN ni criptogramas. | Búsqueda en logs/DB + revisión de payloads |
| S2 | Roles y PIN: cajero no ejecuta acciones de encargado; PIN no se comparte. | Tests de permisos + revisión de datos |
| S3 | Secretos fuera del código, del repo y de los logs. | `git grep`, escaneo de secretos, revisión de `.env` |
| S4 | Acceso remoto y soporte siguen el mínimo privilegio y quedan auditados. | Checklist PCI + revisión de accesos |
| S5 | Dependencias y contenedores sin vulnerabilidades críticas conocidas. | `pip-audit`, `npm audit`, Trivy, Dependabot |
| S6 | La app móvil (si existe) cumple MASVS: almacenamiento, red, auth, cripto. | Checklist MASVS + análisis estático/dinámico |

### 2.6 Usabilidad operativa

| ID | Regla | Verificación |
|---|---|---|
| U1 | Objetivos táctiles ≥ 44×44 px y contraste AA en ambos temas. | axe + inspección manual a 1280×800 y tablet |
| U2 | Ninguna acción destructiva sin confirmación y sin salida. | Prueba de cancelar/reabrir/eliminar línea |
| U3 | El flujo principal se completa con una mano y sin teclado. | Prueba de tarea con un cajero real |
| U4 | El error dice qué pasó y qué hacer; no muestra `undefined` ni un código críptico. | Revisión de estados vacíos y errores (ya hubo un `Gaveta: undefined`) |
| U5 | El cambio de turno no deja cuentas huérfanas ni sesiones abiertas. | Tour de cierre + SQL de sesiones |

### 2.7 Reportes y operación

| ID | Regla | Verificación |
|---|---|---|
| R1 | El corte Z cuadra con pagos, propinas, descuentos y diferencias. | Comparar reporte vs SQL vs arqueo físico |
| R2 | El arqueo registra sobrante/faltante; no se “cuadra” alterando movimientos. | I11 + prueba de conteo ciego |
| R3 | El 86 se propaga a carta, POS y KDS, y se libera al reponer. | Tour de inventario/86 |
| R4 | Los reportes distinguen venta, propina, impuesto y propina gravada. | Revisión de columnas y totales |

---

## 3. Herramientas: matriz de decisión

| Capa | Herramienta recomendada | Para qué | ¿Encaja aquí? | Nota |
|---|---|---|---|---|
| Estático | `ruff`, `ty`, `oxlint`, Semgrep | Python, tipos, JS, patrones inseguros | **Sí, ya está** | Debe correr en pre-commit y PR |
| Unitarias/ORM | `pytest` + `TransactionCase`, `Form` | Reglas de negocio, impuestos, split, propina | **Sí, ya está** | Es la capa más barata y la que más bugs de dinero atrapa |
| API/permisos | `HttpCase.make_jsonrpc_request` | Rutas JSON-RPC, accesos, idempotencia | **Sí** | Verificar `result`/`error`, no solo HTTP 200 |
| E2E nativo | **Odoo tours** (`start_tour`, `start_pos_tour`) | Flujos reales POS/KDS con Python + JS | **Sí, prioridad** | Ya hay 12 tours; es el E2E con menos mantenimiento |
| E2E shell propio | **Playwright** (`@playwright/test`) | Rail, consola de encargado, responsive, visual | **Sí, siguiente** | Hoy solo se usa vía MCP; falta runner en repo/CI |
| Móvil/tablet | Maestro (si se empaqueta app) | Gestos, cámara, teclado | Parcial | No urge si el POS es web |
| Hardware impresión | Emulador ESC/POS + prueba física | Ticket, corte, gaveta | **Sí** | Emulador para CI; física antes de release |
| Pagos | Lector simulado / tarjetas de prueba / terminal real | Decline, timeout, offline | **Sí** | Depende del proveedor; documentar el modo |
| Red/chaos | **Toxiproxy** + `tc netem` | Offline, latencia, reset, reconexión | **Sí** | No apagar la red del host; aislar el proxy |
| Carga | `k6` o Locust | N terminales, pico de sync, login masivo | **Sí, noche** | Empezar con 5–10 terminales, no con 1 000 |
| Rendimiento ORM | `assertQueryCount` + tag `pos_performance` | Evitar N+1 al abrir sesión/cargar 20k productos | **Sí** | Solo en tests dedicados, no en negocio |
| Visual | Playwright `toHaveScreenshot` / Argos | Regresiones de layout | **Sí, selectivo** | Snapshot estable, no de toda la app |
| Accesibilidad | axe-core / Pa11y | Contraste, labels, foco | **Sí** | Complemento de la prueba manual |
| Seguridad | Semgrep, `pip-audit`, Trivy, ZAP | SAST, dependencias, DAST | **Sí** | ZAP solo en staging |
| Test management | Allure / pytest-html; TestRail/Xray si crece | Evidencia y trazabilidad | Parcial | Para un solo equipo, Allure basta |
| Observabilidad | Sentry + OpenTelemetry + logs Odoo | Error real, latencia, trazas | **Sí** | Un POS sin telemetría de producción es ciego |
| CI | GitHub Actions / GitLab CI + pre-commit | Ejecutar gates | **Sí** | Cachear dependencias y usar DB efímera |

**Descartes razonados:** no adoptar un framework E2E propietario “todo en uno” para un solo
POS; no usar Selenium para el shell Owl; no usar un simulador de pagos como sustituto de una
prueba física antes de release; no automatizar toda la UI con IA sin oráculos de negocio.

---

## 4. Flujo QA propuesto

### 4.1 Entornos

| Entorno | Datos | Uso | Regla |
|---|---|---|---|
| Local | Fixtures mínimas | Desarrollo y tours | Nunca copiar producción |
| CI efímero | `odoo_pos_test` creada por job | Unitarias, API, tours | Se destruye al terminar |
| Staging | Copia anonimizada + presets de rol | Rehearsal de flujos completos | Datos de empleados/PIN válidos, no los de producción |
| Producción | Real | Smoke de solo lectura + una venta controlada | Fuera de hora pico; con autorización |

**Hallazgo del proyecto:** staging tenía NIP duplicados y capacidades en falso
(`lr_can_take_orders = False`), lo que impidió validar cobro/comanda/cierre. Un staging que no
permite ejecutar el flujo no es un entorno de QA: es una maqueta. Hay que sembrarlo con un
script idempotente y verificar que un cajero de prueba puede cobrar.

### 4.2 Pirámide de 6 capas

```
L6  Producción: smoke + una venta controlada + auditoría SQL        (semanal / release)
L5  Hardware-in-the-loop: impresora, gaveta, escáner, terminal       (release)
L4  E2E: Odoo tours + Playwright del shell propio                    (PR / nightly)
L3  API/contrato: JSON-RPC, permisos, idempotencia, webhooks         (PR)
L2  Unitarias/ORM: dinero, impuestos, split, propina, estados        (cada commit)
L1  Estático: ruff, ty, oxlint, Semgrep, esquemas XML/JSON           (pre-commit)
```

Proporción sana para este proyecto: **L1/L2 70 %**, L3 15 %, L4 10 %, L5/L6 5 %. La tentación
es invertir en L4 porque “se ve”; el retorno está en L2/L3.

### 4.3 Las 8 compuertas

| Compuerta | Cuándo | Qué corre | Criterio de salida |
|---|---|---|---|
| G0 | Pre-commit | ruff, ty, oxlint, Semgrep, `git diff --check` | 0 errores |
| G1 | Pull request | L1 + L2 + L3 + tours P0 | 0 fallos P0; flaky permitido solo con issue y cuarentena |
| G2 | Nightly | L4 completo + carga ligera + accesibilidad | Sin regresiones; tendencia estable |
| G3 | Pre-release | L5 hardware + rehearsal de staging + revisión de invariantes | Checklist firmado |
| G4 | Go-live | Ventana fuera de servicio, backup, rollback probado | Plan de reversa y responsible |
| G5 | Post-deploy | Smoke: abrir sesión, venta mínima, comanda, corte | 0 errores de consola; totales cuadran |
| G6 | Semanal | I1, I3, I4, I7, I10, I11, I23 en SQL de solo lectura | 0 filas en cada consulta |
| G7 | Mensual | Pentest/DAST, revisión de accesos, dependencias | Sin críticos abiertos |

### 4.4 Técnicas de diseño de pruebas

- **Particiones de equivalencia:** tipos de pago (efectivo, tarjeta, mixto, cortesía),
  estados de orden, roles.
- **Valores límite:** $0.00, $0.01, $0.005 de redondeo, 100 % de descuento, propina 0 %/100 %,
  cantidad 0/1/negativa.
- **Tabla de decisión:** IVA incluido × descuento × propina × redondeo.
- **Transición de estados:** draft → paid → done; opened → closing → closed; KDS
  pending → preparing → ready → served.
- **Pairwise:** modificadores × categorías × estaciones de impresión.
- **Property-based testing (Hypothesis):** “para cualquier carrito, Σ líneas = total” y
  “Σ partes de split = total”.
- **Fuzzing:** códigos de barras, QR, notas, nombres con emojis/acentos.
- **Chaos:** latencia, corte, reset, duplicado de request.
- **Exploratorio con misión:** “cobra una mesa de 6 con 3 pagos y una propina en 3 minutos”.

### 4.5 Oráculos: cómo saber si pasó

Un POS necesita varios oráculos a la vez; uno solo miente.

1. **UI**: el total y el estado que ve el cajero.
2. **Base de datos**: I1/I3/I4/I7/I10/I11.
3. **Ticket**: texto ESC/POS o PDF, no una captura.
4. **Pago**: respuesta del terminal / estado de transacción.
5. **KDS**: ticket en la estación correcta y en el estado correcto.
6. **Auditoría**: evento con motivo, aprobador y hash.
7. **Caja**: conteo físico vs `balance_end_real`.

### 4.6 Datos de prueba

- Fixtures deterministas con `setUpClass`; un solo registro compartido, no crear de más.
- IDs únicos por corrida (`uuid`) para evitar colisiones en staging.
- Limpieza por transacción (TransactionCase) o por script idempotente (staging).
- Nunca datos personales reales; anonimizar nombres, teléfonos y correos.
- Semilla de staging: config 2, caja abierta, 6 mesas, 4 empleados con PIN distinto,
  capacidades correctas, 1 producto por categoría, 1 producto 86.

### 4.7 Política de flaky y evidencia

- Un test flaky se **cuarentena** con tag (`-standard`, `flaky`) y un issue; no se borra.
- Se repite N veces (Square usa `repeatTestCount`) para reproducir.
- Todo fallo P0 adjunta: trace de Playwright u Odoo `--screenshots --screencasts`, log,
  URL, commit, datos de entrada y consulta SQL de verificación.
- Prohibido `sleep` fijo; usar espera por condición (`isSynced`, `isShown`, `waitFor`).
- Un test que solo compara una captura no es un test de negocio.

### 4.8 Métricas que importan

| Métrica | Por qué | Umbral inicial sugerido |
|---|---|---|
| % de flujos P0 automatizados | Cobertura real de riesgo | ≥ 80 % |
| Tiempo de cobro (UI) | Afecta la fila | < 2 s por acción; < 30 s una mesa de 6 |
| Tiempo de sincronización tras reconexión | Pérdida de ventas | < 60 s para 20 órdenes |
| Tasa de fallos de impresión | Bloquea servicio | < 1 %; 0 en release |
| Diferencia de arqueo | Control interno | Registrada; investigar > $20 MXN |
| Tests flaky | Confianza en la suite | < 2 %; 0 en P0 |
| Defectos escapados a producción | Calidad real | Tendencia a 0 en P0 |

---

## 5. Checklist de casos por módulo

La columna “Inv.” mapea a `docs/pos-invariantes.md`. No pretende ser exhaustiva; es el núcleo
que un POS de restaurante debe cubrir antes de considerar una release “probada”.

### 5.1 Venta y carta

- [ ] Producto con IVA incluido, exento y 0 % → total correcto (I2).
- [ ] Producto con modificadores obligatorios/opcionales, mínimos y máximos.
- [ ] Combo, variantes, precio fijo y cantidad negativa.
- [ ] Búsqueda por nombre, categoría, código y escáner; código inválido no rompe.
- [ ] Producto archivado no aparece; producto 86 no se puede vender.
- [ ] Nota por línea y por orden; se conserva al navegar (I9).
- [ ] Descuento por línea, por orden y cupón; no se duplica.
- [ ] Precio manual requiere permiso y queda auditado.

### 5.2 Mesas, cuentas y split

- [ ] Abrir mesa, agregar comensales, ocupación derivada (I7).
- [ ] Mover líneas entre cuentas y fusionar mesas sin perder líneas (I7).
- [ ] Split igualitario y por líneas; Σ partes = total, centavos (I4).
- [ ] Pagar una parte deja la mesa ocupada; pagar todo la libera.
- [ ] “Cuenta pedida”, “por limpiar” y “bloqueada” con reglas y auditoría.
- [ ] Transferir cuenta entre meseros/mesas conserva propietario y totales.

### 5.3 Cobro y pagos

- [ ] Efectivo exacto, con cambio, con redondeo (I3).
- [ ] Tarjeta aprobada, decline, timeout, cancelación y doble tap.
- [ ] Pago mixto efectivo + tarjeta; Σ pagos = total.
- [ ] Propina antes/después del pago; no gravada (I5).
- [ ] Descuento + propina + IVA incluido en la misma orden.
- [ ] Cortesía/comp con motivo y aprobador.
- [ ] Reembolso total y parcial como orden negativa (I6).
- [ ] Cancelación de línea/orden con motivo y evento de auditoría.
- [ ] Pago duplicado por reintento no genera doble cobro (idempotencia).

### 5.4 Offline y reconexión

- [ ] Cortar red antes de abrir sesión: ¿puede operar? (definir política).
- [ ] Vender, imprimir y cobrar offline; estado visible al cajero.
- [ ] Reconectar: la cola se envía una vez, sin duplicados (T1).
- [ ] Conflicto de precio/stock al reconectar: se resuelve y se informa.
- [ ] Terminal de pago sin red: no se marca como cobrado (T2).
- [ ] KDS sin red: comanda se recupera o se marca para reimpresión.
- [ ] Apagar impresora: el cobro continúa y el ticket se reintenta (T4).

### 5.5 KDS e impresión

- [ ] Ruteo por estación (barra, cocina, expo) y por categoría.
- [ ] Delta: solo líneas nuevas/modificadas; sin duplicados (T3).
- [ ] Recall, started, ready, served; tiempos y alertas.
- [ ] Reimpresión marcada como copia, no como segunda preparación.
- [ ] Ticket con mesa, mesero, comensales, modificadores y hora.
- [ ] Impresora caída no bloquea el cobro; cola visible en consola.
- [ ] Gaveta abre solo en efectivo/permiso (H2).

### 5.6 Caja, sesión y arqueo

- [ ] Abrir sesión con caja inicial; una sola sesión abierta (I10).
- [ ] Entradas/salidas de efectivo con motivo.
- [ ] Corte X y corte Z; totales por método de pago.
- [ ] Conteo ciego; sobrante/faltante registrado (I11).
- [ ] Cerrar sesión con órdenes abiertas: bloqueo o advertencia.
- [ ] Reabrir sesión cerrada: prohibido o auditado.
- [ ] Propinas y descuentos aparecen en el corte, no mezclados con venta.

### 5.7 Inventario y 86

- [ ] Venta descuenta stock por receta/insumo.
- [ ] Ajuste por ubicación y mínimo.
- [ ] 86 automático al llegar a 0; se propaga a POS y KDS (R3).
- [ ] Reactivación al reponer; no se queda 86 pegado.
- [ ] Conteo físico y diferencia registrada.
- [ ] Costo y margen del reporte coinciden con la receta.

### 5.8 Reportes y auditoría

- [ ] Ventas por día, periodo, empleado, producto y método.
- [ ] Impuesto desglosado por dentro; propina separada (R4).
- [ ] Descuentos, cancelaciones y reembolsos visibles.
- [ ] Corte Z vs SQL vs conteo físico.
- [ ] Evento de auditoría con motivo, aprobador y hash (I23).
- [ ] Paquete de evidencia verificable y exportable.
- [ ] Un cajero no puede ver reportes de dueño.

### 5.9 Seguridad y accesibilidad

- [ ] Cajero denegado en acciones de encargado (S2).
- [ ] PIN incorrecto, bloqueo y desbloqueo.
- [ ] Sin PAN/track/PIN en logs ni DB (S1).
- [ ] Sesión expira y vuelve al PIN.
- [ ] Contraste y tamaño táctil en 1280×800 y tablet (U1).
- [ ] Navegación por teclado en consola de encargado.
- [ ] Sin `undefined`, sin errores de consola, sin callejones sin salida (U4).

### 5.10 Rendimiento y carga

- [ ] Abrir sesión con 20 000 productos (tag `pos_performance`).
- [ ] 5–10 terminales simultáneas creando y sincronizando órdenes.
- [ ] Pico de 20 órdenes en cola tras reconexión.
- [ ] Búsqueda de producto < 300 ms percibidos.
- [ ] Carga de KDS con 50 comandas abiertas.
- [ ] Corte Z con 500 órdenes del día.

---

## 6. Diagnóstico y plan para La Recaída

### 6.1 Lo que ya existe (y es una base sólida)

- **51 archivos de test, 360 métodos, 12 tours** en `extra-addons/la_recaida_*/tests/`.
- Tours propios: `test_ui_smoke_tour.py`, `test_navigation_tour.py`, `test_qa_tours.py`,
  `test_operational_options_tour.py`, entre otros; usan `TestPointOfSaleHttpCommon` y
  `start_pos_tour`, con tag opt-in cuando requieren navegador.
- Pruebas de dominio: audit, inventory/86, KDS routing, split, tips/refund, cash drawer,
  blind close, permisos, reservas, table state.
- Invariantes I1–I23 con verificación SQL/test/QA.
- Verificación estática: ruff, ty, oxlint, Semgrep (según AGENTS.md).

### 6.2 Brechas P0 (según `QA-REPORT.md` y `docs/historico/qa-final.md`)

1. **Cobro validado, propina y cambio no verificados** en el QA de 2026-12-12; se dejaron
   “para staging o fuera de horario”.
2. **Comanda impresa y su delta no verificados**; el flujo de impresión es justo el que más
   falla en producción.
3. **Reembolso, cancelación y cierre con arqueo no verificados**; son los flujos de control
   interno y auditoría.
4. **Staging no permite ejecutar** por NIP duplicados y capacidades en falso.
5. **No hay runner de Playwright en el repo** (`sin package.json`); el E2E visual depende del
   MCP y no corre en CI.
6. **No hay prueba de offline/chaos** ni de caída de impresora.
7. **No hay presupuesto de rendimiento** para apertura de sesión/carga de productos.
8. **Riesgo operativo de credenciales**: `admin/admin` y NIP compartidos (observación del QA).

### 6.3 Plan 30 / 60 / 90 días

**Días 1–30 — cerrar el dinero**

- Sembrar staging idempotente: config 2, caja abierta, 6 mesas, 4 empleados con PIN único,
  capacidades correctas, carta mínima.
- Escribir tours P0: cobro efectivo con cambio, cobro tarjeta (simulado/terminal),
  propina antes/después, pago mixto, split y reembolso.
- Añadir oráculo SQL a cada tour (I1, I3, I4, I5).
- Convertir el checklist de `docs/historico/qa-final.md` en una suite ejecutable, no en una tabla manual.
- Corregir credenciales de producción (decisión del dueño) y eliminar NIP duplicados.

**Días 31–60 — estado, hardware y offline**

- Tour de comanda delta + emulador ESC/POS con snapshot de texto.
- Tour de cierre de sesión con arqueo y sobrante/faltante (I11).
- Toxiproxy: venta offline, reconexión, duplicados, conflicto de precio.
- Prueba de impresora caída y reintento; gaveta solo en efectivo.
- Playwright runner para el shell propio: smoke visual 1280×800/tablet, axe, consola limpia.

**Días 61–90 — escala y confianza**

- Carga con k6/Locust: 10 terminales, 20 órdenes en cola, corte Z con 500 órdenes.
- `assertQueryCount` en apertura de sesión y carga de productos; tag `pos_performance`.
- Nightly con I1/I3/I4/I7/I10/I11/I23; alerta si alguna consulta devuelve filas.
- Pentest/DAST en staging, revisión de dependencias y accesos.
- Tablero de métricas (cobertura P0, flaky, tiempo de cobro, diferencia de arqueo).

### 6.4 Cómo encaja con las reglas del proyecto

- No se toca el core ni addons de terceros: los tests viven en `la_recaida_*`.
- No se escribe en producción fuera del ORM: las verificaciones son SQL de solo lectura.
- Los tours que requieren navegador se marcan opt-in (`-standard`, tag propio) para no
  romper la suite normal.
- Los cambios de código siguen pasando por ruff/ty/oxlint/diagnostics antes de cerrar.

---

### 6.5 Estado de implementación (2026-12-12)

Los primeros tres flujos P0 ya tienen test y corren en `odoo_pos_staging`:

- **Cobro con cambio:** `TestCashChange` (I1, I2, I3).
- **Propina después del pago:** `TestTipAfterPayment` (I5).
- **Split con centavos:** `TestSplitCheck.test_split_preserves_cents_across_three_checks` (I1, I4).

Evidencia, comandos y el hallazgo sobre I3 + `tip_amount` están en
`docs/historico/qa-p0-cobro-propina-split.md`.

Los otros tres flujos P0 ya tenían tests propios; el 2026-12-12 se corrieron en
`odoo_pos_staging` para confirmar que siguen verdes (11 tests, 0 fallos):

- **Comanda impresa/delta:** `TestKdsComandas.test_qty_increase_on_sent_line_prints_only_delta`.
- **Reembolso/cancelación:** `TestTipRefund.test_tip_sale_and_full_refund_nets_to_zero`,
  `TestApprovalsR15.test_refund_with_manager_pin` y `test_cancel_with_manager_pin`.
- **Cierre con arqueo:** `TestCashDrawer` (diferencia, nota obligatoria),
  `TestBlindCashClose` (4 pruebas) y
  `TestAdminServices.test_close_checklist_and_drawer_from_console`.

No se duplicaron tests. Además se agregaron tres tours opt-in
(`LrQaComandaDeltaTour`, `LrQaRefundTour`, `LrQaCashCloseTour`) para la pantalla
real del POS. Se instaló Chrome en el contenedor `odoo-dev` y se ejecutaron con
éxito en `odoo_pos_staging` (0 fallos, 0 errores de 3 tours), con el comando de
`docs/historico/qa-p0-cobro-propina-split.md`:

- **Comanda/delta (`LrQaComandaDeltaTour`):** envía comanda, sube la cantidad a 3 y confirma en el backend `qty=3`, `kds_sent_at` y evento `modified`.
- **Reembolso (`LrQaRefundTour`):** cobra $10, reembolsa 1 unidad con aprobación de gerente (motivo + PIN 9876) y verifica `10.00 Refunded` en la orden original.
- **Cierre/arqueo (`LrQaCashCloseTour`):** abre con $0, vende $10 en efectivo, declara $8, verifica el faltante `-2.00` y confirma el cierre.

Ver `docs/historico/qa-p0-cobro-propina-split.md` para comandos, evidencia completa y estado de verificación estática.

## 7. Fuentes

**Vendors e industria (consultadas 2026-12-12):**

- Square, *Instrumenting Firebase Test Lab*: <https://developer.squareup.com/blog/instrumenting-firebase-test-lab>
- Square, *Evolution of Developer Productivity, Part Four*: <https://developer.squareup.com/blog/evolution-of-developer-productivity-at-square-part-four>
- Square Developer Forums, *Test on real Square device*: <https://developer.squareup.com/forums/t/test-on-real-square-device/28105>
- Toast, *Offline mode*: <https://doc.toasttab.com/doc/platformguide/platformOfflineMode.html>
- Toast, *Offline payments overview*: <https://doc.toasttab.com/doc/platformguide/platformOfflinePaymentsOverview.html>
- Toast, *Admin offline mode overview*: <https://doc.toasttab.com/doc/platformguide/adminOfflineModeOverview.html>
- Toast, *Best practices and available operations*: <https://doc.toasttab.com/doc/platformguide/adminOfflineOperations.html>
- Toast Support, *Use Toast in Offline Mode*: <https://support.toasttab.com/en/article/Using-Toast-in-Offline-Mode>
- Stripe, *Test Stripe Terminal*: <https://docs.stripe.com/terminal/references/testing>
- Stripe, *Collect card payments while offline*: <https://docs.stripe.com/terminal/features/operate-offline/collect-card-payments>
- NCR Voyix, *Is your POS future-proof?*: <https://www.ncrvoyix.com/resources/blog/is-your-pos-future-proof-heres-how-to-tell>
- Guru99, *Testing Retail Point of Sale (POS) Systems*: <https://guru99.com/testing-for-retail-pos-point-of-sale-system.html>
- TestVox, *Point of Sale (POS) Software Testing*: <https://testvox.com/point-of-sale-pos-software-testing/>
- TestMu AI, *Point of Sale (POS) Testing: Types and Best Practices*: <https://www.testmuai.com/blog/point-of-sale-pos-testing/>
- QA Checklist, *Checkout Testing Checklist*: <https://qa-checklist.dev/qa-guides/checkout-testing-checklist>
- DeviQA, *Retail Software Testing Checklist*: <https://deviqa.com/blog/retail-software-testing-checklist/>
- QualiZeal, *The Future of PoS Testing*: <https://qualizeal.com/the-future-of-pos-testing-trends-to-watch-in-2025-and-beyond/>
- RestaurantTools.ai, *Restaurant POS Load Testing Checklist*: <https://restauranttools.ai/blog/restaurant-pos-load-testing-checklist>
- Repeato, *Android POS Terminal Testing*: <https://repeato.app/en/pos/android-pos-terminals>

**Estándares y seguridad:**

- PCI SSC, *PCI DSS*: <https://www.pcisecuritystandards.org/standards/pci-dss/>
- PCI DSS Guide, *Point-of-Sale Security Checklist: PCI DSS v4.0.1*: <https://pcidssguide.com/point-of-sale-pos-security-checklist/>
- PCI SSC, *PCI PTS POI Security Requirements*: <https://listings.pcisecuritystandards.org/documents/PCI_PTS_POI_SRs_v6-1_Final.pdf>
- OWASP, *MASVS*: <https://mas.owasp.org/MASVS/>
- OWASP, *MAS Checklist*: <https://devguide.owasp.org/en/04-design/03-mas-checklist>
- ISTQB, *Risk-based testing*: <https://glossary.istqb.org/en_US/term/risk-based-testing>
- ISO/IEC 25010 (modelo de calidad) e ISO/IEC/IEEE 29119 (proceso de pruebas): referencia conceptual.

**Odoo 20 (fuente primaria):**

- Documentación, *Testing Odoo 20*: <https://www.odoo.com/documentation/20.0/developer/reference/backend/testing.html>
- Guía de tests 20.0: <https://github.com/odoo/odoo/blob/20.0/skills/odoo-guidelines/guidelines/tests.md>
- Tests del POS: <https://github.com/odoo/odoo/tree/20.0/addons/point_of_sale/tests>
- Tours del POS: <https://github.com/odoo/odoo/tree/20.0/addons/point_of_sale/static/tests/pos/tours>
- Fuente local verificada: `reference/odoo-20.0/addons/point_of_sale/tests/` y
  `.../static/tests/pos/tours/` (incluye `test_frontend.py`, `test_performances.py`,
  `synchronization_tour.js`, `tip_after_payment_tour.js`, `payment_screen_tour.js`).

**Herramientas y repos:**

- Playwright: <https://github.com/microsoft/playwright>
- Maestro vs Appium: <https://maestro.dev/blog/maestro-vs-appium-the-benchmark>
- Appium: <https://github.com/appium/appium>
- Toxiproxy: <https://github.com/Shopify/toxiproxy>
- EscPosEmulator: <https://github.com/roydejong/EscPosEmulator>
- Virtual thermal printer: <https://github.com/FilipChalupa/virtual-thermal-printer>
- escpresso: <https://github.com/jflaflamme/escpresso>
- ISO8583Studio: <https://iso8583.studio/>
- ISO8583-Simulator: <https://github.com/bassrehab/ISO8583-Simulator>
- pos-emu: <https://pypi.org/project/pos-emu>
- FloreantPOS (archivo): <https://github.com/floreantpos/FP-Archive>

**Comunidades (radar):**

- r/POS: <https://www.reddit.com/r/POS/>
- r/restaurantowners: <https://www.reddit.com/r/restaurantowners/>
- Odoo Forum: <https://www.odoo.com/forum/help-1>

**Proyecto:**

- `QA-REPORT.md`, `docs/historico/qa-final.md`, `docs/pos-invariantes.md`.
- `extra-addons/la_recaida_*/tests/` (51 archivos, 360 métodos).
- `docs/investigacion-gestion-mesas.md` (estilo y método de investigación del proyecto).

---

## Anexo A — Plantilla de caso de prueba

```text
ID: POS-PAY-014
Título: Pago mixto efectivo + tarjeta con propina después del pago
Riesgo: P0 — descuadre de caja / propina gravada
Invariantes: I1, I3, I5
Precondiciones: config 2, sesión abierta, mesa 3 con 2 líneas ($260), cajero con permiso
Pasos:
  1. Abrir mesa 3 y agregar 2 productos.
  2. Cobrar $100 en efectivo y $160 con tarjeta aprobada.
  3. Agregar propina de $40 después del pago.
  4. Cerrar la orden e imprimir ticket.
Oráculos:
  - UI: total $260, pagado $260, propina $40.
  - SQL: Σ pagos = 260; amount_return = 0; propina sin impuesto.
  - Ticket: base + IVA desglosados; propina en línea separada.
  - Auditoría: evento de propina con empleado y hora.
Evidencia: trace/screenshot, texto ESC/POS, consulta SQL, ID de orden.
Resultado: PASS / FAIL / BLOQUEADO
```

## Anexo B — Comandos útiles

```bash
# Estático
ruff check extra-addons/la_recaida_* scripts
ty check extra-addons/la_recaida_* scripts
oxlint extra-addons/la_recaida_*/static/src/js
semgrep scan --config=auto --error extra-addons/la_recaida_* scripts

# Tests de un módulo (con Odoo detenido, según AGENTS.md)
docker compose stop odoo
docker compose run --rm --no-deps -T odoo bash -lc 'odoo -d odoo_pos \
  -u la_recaida_pos_ops --test-tags /la_recaida_pos_ops --stop-after-init --no-http'
docker compose start odoo

# Solo tours opt-in (ejemplo)
docker compose run --rm --no-deps -T odoo bash -lc 'odoo -d odoo_pos \
  --test-tags +lr_qa_tour --stop-after-init --no-http'

# Evidencia de tours
# --screenshots --screencasts  (Odoo 13+; revisar CLI 20)
```

## Anexo C — Criterios de salida sugeridos

Una release del POS no se considera lista si:

- Cualquier flujo P0 (cobro, propina, cambio, split, reembolso, cierre) está sin verificar.
- Alguna consulta I1/I3/I4/I7/I10/I11 devuelve filas.
- La comanda delta no se probó con impresora real o emulador.
- No se probó offline y reconexión al menos una vez.
- Hay un `admin/admin` o un PIN compartido en producción.
- El corte Z no cuadra con pagos y propinas, o el arqueo se “cuadró” a mano.
- No hay evidencia adjunta (trace, ticket, SQL) para los P0.

---

**Nota final:** este documento prioriza lo que evita pérdida de dinero y de confianza. La
estética y la velocidad importan, pero en un bar un ticket que no imprime o una propina mal
gravada cuestan más que un botón desalineado. La inversión con mejor retorno es convertir los
flujos P0 que hoy son manuales en tours con oráculo SQL, y hacer que esa suite corra en cada
cambio.
