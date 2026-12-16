# La Recaída Branding — Readable Errors & Cashier Feedback

## Introduction

This module slice of `la_recaida_branding` is the **cashier-facing legibility layer** of the La Recaída POS. Its single job is: *the cashier must always understand what happened and what to do next.*

It bundles four small `point_of_sale._assets_pos` JavaScript assets (plus a service-worker guard living in `utils.js`) that:

1. **Translate server and client errors** into Spanish, bar-language messages — what happened, why, and how to fix it — instead of leaking `Traceback`, `psycopg` or `odoo.sql_db` text into the UI.
2. **Present notices** with a title, a body, an optional hint and sticky/persistent behaviour, and optionally **record** them for later review by a manager.
3. **Keep the PIN login usable** on tablets and after a page reload (`pos_hr` quirks).
4. **Report payment honestly** — change is always shown as a positive amount, and the validation screen shows the cash received and the change to hand back.
5. **Never block the sale** — even a failed service-worker registration must not raise the POS "Oops" dialog before the PIN screen.

Nothing in this slice defines Python models: the only Python file is the addon's `__init__.py` (which loads `models/`, the branding back-office), and this capability is rendered entirely **client-side** and persisted by another addon through an explicit hook.

---

## Architecture

```mermaid
flowchart TD
    subgraph MANIFEST["__manifest__.py — point_of_sale._assets_pos"]
        U["static/src/js/utils.js"]
        N["static/src/js/notify.js"]
        P["static/src/js/payment_feedback.js"]
        L["static/src/js/login_pin.js"]
    end

    subgraph ODOO["Odoo / POS runtime"]
        REG["registry.category('error_handlers')"]
        NOTIF["pos.notification.add()"]
        WOWL["web.NotificationWowl (XML patch)"]
        LOGIN["LoginScreen (pos_hr)"]
        PAY["PaymentScreenStatus"]
        FB["FeedbackScreen"]
        SW["navigator.serviceWorker"]
    end

    subgraph HOOK["Explicit integration hook"]
        REC["setNoticeRecorder(recorder)"]
        POSOPS["la_recaida_pos_ops/js/notice_log"]
        MODEL["lr.pos.notice (ORM rpc lr_log)"]
        LS["localStorage queue"]
    end

    U -->|"wraps register() before main.js"| SW
    U -->|"errorMessage()"| P
    N --> REG
    N -->|lrNotify / lrNotifyError| NOTIF
    NOTIF --> WOWL
    N -->|"recordNotice()"| REC
    REC --> POSOPS
    POSOPS --> LS
    POSOPS -->|"batch RPC"| MODEL
    N -->|"patch setup()"| LOGIN
    P -->|"patch prototype"| PAY
    P -->|"patch prototype"| FB
    L --> LOGIN
```

### File responsibilities

| File | Exported surface | Role |
| --- | --- | --- |
| `static/src/js/notify.js` | `lrNotify`, `lrNotifyError`, `lrExplainError`, `lrErrorText`, `cleanText`, `setNoticeRecorder` | Error taxonomy, message composition, error handlers, recorder hook |
| `static/src/js/utils.js` | `errorMessage`, `toInt`, `initial` | Shared helpers + service-worker registration guard |
| `static/src/js/login_pin.js` | — (patches `LoginScreen`) | PIN entry: Enter key, touch button, skip the intermediate card |
| `static/src/js/payment_feedback.js` | — (patches `PaymentScreenStatus`, `FeedbackScreen`) | Positive change display, received-payment summary |
| `__init__.py` | `__file__` | Loads `models/` (branding back-office — see the parent page) |

---

## Error explanation pipeline

`notify.js` implements a three-stage funnel: **normalise → classify → present**.

### Stage 1 — Text extraction (`lrErrorText`)

`lrErrorText(error)` accepts a string, an `RPCError`, or a chained error and reduces it to a single readable line:

* Reads `error.data.message`, then `error.cause.data.message`, `error.cause.message`, `error.message`.
* Cuts everything from `"Traceback (most recent call last)"` onwards.
* Keeps only the first non-empty line.
* Strips Odoo boilerplate prefixes: `The operation cannot be completed:`, `Odoo Server Error`, `Operación no permitida:`.
* Collapses whitespace via `cleanText()` (also exported and reused by other screens).

### Stage 2 — Classification (`lrExplainError`)

Resolution order matters; first match wins.

```mermaid
flowchart TD
    A["lrExplainError(error)"] --> B["text = lrErrorText(error)"]
    B --> C{"matches a rule in RULES?"}
    C -->|yes| D["rule.title / rule.build(match, text)<br/>matched: true, level: error"]
    C -->|no| E{"exceptionName in ACCESS_EXCEPTIONS?"}
    E -->|yes| F["Permiso insuficiente<br/>matched: true"]
    E -->|no| G{"exceptionName in USER_EXCEPTIONS?"}
    G -->|yes| H["No se pudo completar la operación<br/>matched: true"]
    G -->|no| I{"matches TECHNICAL_RE?"}
    I -->|yes| J["generic message, technical kept<br/>matched: false"]
    I -->|no| K["echo short text (<=240 chars)<br/>matched: false"]
```

Every explanation returns `{ title, message, hint, level, matched, technical? }`, which is exactly the shape `lrNotify` consumes.

#### Rule catalogue

| Order | Trigger (regex) | Title | Hint (correction) |
| --- | --- | --- | --- |
| 1 | `lr_order_type` / `Tipo de pedido` | Falta el tipo de pedido | Choose Mesa / Para llevar / Domicilio in the cart, resend |
| 2 | `Falta el campo requerido 'X'` | Falta un dato obligatorio | Complete "X" and retry |
| 3 | `null value in column "X"` | La cuenta llegó incompleta | Review order type and customer, resend |
| 4 | `Solo un encargado` / `no autorizado` / `Access Error` / `permiso` | Permiso insuficiente | Ask a manager to authorise, retry |
| 5 | session closed / `no hay sesión` | La caja está cerrada | Open the register from Point of Sale |
| 6 | `existencias` / `sin stock` / `inventario` | Sin existencias suficientes | Adjust quantity or ask a manager to restock |
| 7 | `imprim` / `printer` / `socket` / `KDS` | No se pudo imprimir | Check printer power and network — *the sale is not blocked* |
| 8 | `dividir` / `split` / `cuenta hija` | No se pudo dividir la cuenta | Refresh the order and retry; do not charge until the split persists |
| 9 | `propina` / `tip amount` | No se pudo registrar la propina | Re-enter the tip before charging |
| 10 | `pago` / `payment` / `importe` / `redondeo` | No se pudo registrar el pago | Verify amount and payment method, charge again |
| 11 | `Failed to fetch` / `NetworkError` / `conexión` | Sin conexión con el servidor | Wait for the network; the order stays on the device |

Rules 2 and 3 use a `build(match, text)` function to interpolate the offending field/column name.

**Fallbacks by exception name**

* `ACCESS_EXCEPTIONS` = `AccessError`, `AccessDenied` → "Permiso insuficiente".
* `USER_EXCEPTIONS` = `UserError`, `ValidationError`, `Warning` → "No se pudo completar la operación" with the server text as the reason.
* Unmatched text that trips `TECHNICAL_RE` (`bad query|violates|Traceback|psycopg|odoo.sql_db|relationship .* does not exist`) is replaced by "La operación no se guardó y la cuenta sigue como estaba." and the raw text is carried in `technical` only.
* Otherwise a short (≤ 240 chars) server text is echoed verbatim, which keeps friendly, already-human messages intact.

### Stage 3 — Presentation (`lrNotify` / `lrNotifyError`)

`lrNotify(pos, {level, title, message, hint, technical, buttons})` builds the body as `message + "\n" + hint`, records the notice, then calls `pos.notification.add()` with a `lr-notice lr-notice--<level>` class, the title, timing flags and optional action buttons.

| Level | Odoo type | Sticky | Auto-close |
| --- | --- | --- | --- |
| `error` | `danger` | **yes** | never |
| `warning` | `warning` | no | 12 s |
| `success` | `success` | no | 4 s |
| `info` | `info` | no | 6 s |

Errors stay on screen until the cashier dismisses them; warnings last four times longer than a native toast. `static/src/xml/notify.xml` extends `web.NotificationWowl` so that only notifications carrying the `lr-notice` class render the dedicated **title + message** layout — every other Odoo notification keeps its native rendering.

`lrNotifyError(pos, error, overrides)` = explain + `console.error` the technical detail + `lrNotify`. Callers may override `title`, `message`, `hint` and pass `buttons`.

---

## Global error handlers

Two handlers are registered in `registry.category("error_handlers")`:

```mermaid
sequenceDiagram
    participant Caller as POS caller (RPC)
    participant Bus as Odoo error bus
    participant H20 as lr-readable-server-errors seq 20
    participant H90 as lr-record-client-errors seq 90
    participant N as notify.js
    participant REC as notice recorder
    participant UI as pos.notification

    Caller->>Bus: RPCError thrown
    Bus->>H20: (env, error, originalError)
    H20->>N: lrExplainError(originalError)
    alt rule matched and pos available
        H20->>UI: lrNotifyError (sticky danger toast)
        H20-->>Bus: true (native dialog suppressed)
    else unmatched
        H20->>REC: recordNotice level=error
        H20-->>Bus: false (native path continues)
    end
    Bus->>H90: non-RPC client error
    H90->>REC: recordNotice (message + stack as technical)
    H90-->>Bus: false (UI untouched)
```

* **`lr-readable-server-errors` (sequence 20).** Only handles `RPCError`. If a rule matched *and* a POS notification service is reachable, it shows the readable notice and returns `true` — suppressing the native technical dialog. Unmatched server errors are still **recorded** (for the manager) but return `false`, so Odoo's own dialog stays for loading/configuration failures that must not be hidden.
* **`lr-record-client-errors` (sequence 90).** Non-RPC client errors keep the native POS dialog the cashier already knows; they are merely recorded with the stack as technical detail, and the handler always returns `false`.

The `pos` service is resolved defensively (`posFromEnv`), so a handler never throws while the POS service is still bootstrapping.

---

## Notice persistence hook (dependency inversion)

The presenter deliberately knows **nothing** about where notices are stored:

```mermaid
flowchart LR
    A["lrNotify() / error handlers"] --> B["recordNotice()"]
    B --> C["noticeRecorder (module-level variable)"]
    C -->|"setNoticeRecorder()"| D["la_recaida_pos_ops/js/notice_log.js"]
    D --> E["localStorage queue 'lr_pos_notice_queue'"]
    E --> F["pos.data.orm.call('lr.pos.notice','lr_log',[...])"]
    F --> G["lr.pos.notice records"]
```

* `setNoticeRecorder(recorder)` stores the single recorder function; passing a non-function clears it.
* Only `error` and `warning` levels are recorded; recorder exceptions are swallowed and logged locally so that logging can never break a sale.
* The consuming addon [`la_recaida_pos_ops`](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md) registers its recorder at asset-load time and owns the `lr.pos.notice` model: batching, deduplication, hourly rate limit, retention cron and attribution to POS config / session / order.

This keeps `la_recaida_branding` free of any dependency on the operations addon (`la_recaida_pos_ops` depends on `la_recaida_branding`, never the reverse).

---

## PIN login screen (`login_pin.js`)

`pos_hr` only processes "Enter" while `pos.login` is true, and after a page reload the field is inert. `login_pin.js` patches `LoginScreen.setup()` when `config.module_pos_hr` is enabled:

1. **Direct PIN** — calls `this.openRegister()` during `setup()` (before the first render) so the intermediate "Desbloquear caja registradora" card is skipped.
2. **Enter key** — installs a `useListener(window, "keypress", ...)` fallback that calls `pos.selectCashier(pin, true)` when `pos.login` is not active.
3. **Touch submit button** — appends an amber `.lr-pin-submit` button next to the PIN field (`injectButton`), because tablets have no Enter key.

```mermaid
stateDiagram-v2
    [*] --> Mounted: onMounted()
    Mounted --> Injected: injectButton(env)
    Mounted --> Waiting: container not in DOM yet
    Waiting --> Waiting: requestAnimationFrame retry, max 30 frames
    Waiting --> Observing: container found
    Injected --> Observing: armObserver() attaches MutationObserver
    Observing --> Injected: childList mutation re-injects button
    Observing --> Disposed: onWillUnmount()
    Waiting --> Disposed: onWillUnmount()
    Disposed --> [*]
```

Deliberate guardrails:

* The `MutationObserver` watches **only** the stable `.pos .login-overlay .screen-login` container (falling back to `.login-overlay`) — never `document.body`, so no work is wasted on the rest of the POS DOM.
* A bounded retry counter (30 animation frames) prevents infinite polling if the overlay never appears.
* `disposed` is checked in every callback and the observer is disconnected on unmount, avoiding leaks across login/logout cycles.

---

## Payment feedback (`payment_feedback.js`)

Two rules of the register that the native POS does not cover:

| Patch | Hook | Behaviour |
| --- | --- | --- |
| `PaymentScreenStatus` | `lrAmountText()` | Formats `Math.abs(order.remainingDueAmount)` so change reads `$60.00` instead of `$-60.00` after receiving $200 on a $140 check |
| `FeedbackScreen` | `lrReceivedLines()` | Lists real payments only (`!is_change && amount > 0`), labelled "Efectivo recibido" for cash |
| `FeedbackScreen` | `lrChangeText()` | Positive change to hand back, empty string when there is none |

`static/src/xml/payment_feedback.xml` wires these into the templates: it rebinds the `amount` attribute and `PriceFormatter` price of `point_of_sale.PaymentScreenStatus`, and injects a `.lr-feedback-payments` block (received lines + "Cambio" row) after `FeedbackPaymentSummary` on `point_of_sale.FeedbackScreen`, only while `!this.loading()`.

---

## Boot resilience (`utils.js`)

`point_of_sale/main.js` calls `navigator.serviceWorker.register()` without catching the rejection. When the browser distrusts the certificate or the network is down at boot, that rejection reaches Odoo's error service, which tries to format a `DOMException` without a `stack` and shows the "¡Vaya!" dialog **before** the PIN screen — locking the cashier out.

`utils.js` is loaded **before** `main.js` in `point_of_sale._assets_pos` and replaces `serviceWorker.register` with a wrapper that:

* delegates to the original implementation,
* on rejection logs a `console.warn` and resolves with an inert "idle registration" object shaped the way `main.js` expects (`installing.postMessage`, `waiting`, `active`, `scope`, `update()`, `unregister()`, `addEventListener()`/`removeEventListener()`).

Result: the POS boots without offline caching instead of failing to boot. The sale never depends on the service worker.

The same file exports the shared helpers `errorMessage(error, fallback)`, `toInt(value, fallback)` and `initial(name)` used by the other branding screens.

---

## Integration within the branding addon

```mermaid
flowchart TD
    M["la_recaida_branding/__manifest__.py<br/>point_of_sale._assets_pos"] --> U["utils.js (first)"]
    U --> N["notify.js"]
    N --> C["comanda.js / pos_sidebar.js"]
    N --> CS["catalog_screen.js / tools_screen.js"]
    N --> TS["pos_shell.js"]
    M --> PF["payment_feedback.js"]
    M --> LP["login_pin.js"]
    N -.->|"setNoticeRecorder"| OPS["la_recaida_pos_ops notice_log.js"]
```

* `utils.js` must load first (the service-worker wrapper has to be installed before `main.js`); the manifest ordering reflects this.
* This slice is consumed by every other branding screen through `lrNotify` / `lrNotifyError` / `errorMessage` — see [POS shell](la_recaida_branding_addon_pos_shell.md), [POS screens](la_recaida_branding_addon_pos_screens.md), [catalog & back-office](la_recaida_branding_addon_catalog_backoffice.md) and [order pay, role & receipts](la_recaida_branding_addon_order_pay_role_and_receipts.md).
* The "Permiso insuficiente" rule complements the manager-approval flow implemented in [`la_recaida_employees`](../../pos_service_operations_and_workforce_controls/la_recaida_employees_addon/employee_pos_frontend.md).
* End-to-end specs exercising these screens live in [QA and audit](../../audit_compliance_and_quality_assurance/qa_and_audit.md) (`qa/` Playwright suite).

---

## Design constraints worth preserving

1. **Never swallow a real failure.** Only *mapped* RPC errors suppress Odoo's native dialog; unmatched or client-side errors stay visible and are additionally recorded.
2. **Technical detail never reaches the cashier.** Tracebacks, SQL errors and stacks go to `console.error` and to `lr.pos.notice.technical`, not to the toast body.
3. **Presentation must not depend on storage.** The recorder is injected through `setNoticeRecorder`; disabling `la_recaida_pos_ops` silently disables persistence without breaking any message.
4. **No global DOM observers.** Login instrumentation is scoped to the login overlay and torn down on unmount.
5. **Nothing here may block a sale.** Printing, notice logging and service-worker registration all degrade to warnings.

---

## Related pages

* Module overview: [La Recaída Branding addon](../la_recaida_branding_addon.md)
* Architecture family: [Web UI foundation and POS brand experience](../../web_ui_foundation_and_pos_brand_experience.md)
* Sibling slices: [POS shell](la_recaida_branding_addon_pos_shell.md) · [POS screens](la_recaida_branding_addon_pos_screens.md) · [catalog & back-office](la_recaida_branding_addon_catalog_backoffice.md) · [order pay, role & receipts](la_recaida_branding_addon_order_pay_role_and_receipts.md)
* Notice persistence consumer: [La Recaída POS Ops addon](../../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md)
