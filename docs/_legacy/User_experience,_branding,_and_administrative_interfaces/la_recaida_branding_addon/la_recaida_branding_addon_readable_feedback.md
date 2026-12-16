# Readable Feedback (Avisos legibles, NIP y feedback de cobro)

Part of [`la_recaida_branding`](../la_recaida_branding_addon.md) — the brand layer of the
La Recaída POS. This sub-module turns every opaque failure of the point of sale into a
message a cashier can act on, and fixes the two places where the native Odoo 20 POS talks
to the cashier in a way that is *wrong* rather than merely plain:

1. **Notifications** — a structured, translated, three-part notice (*what happened*, *why*,
   *what to do*), where technical noise is stripped out and sent to the browser console
   instead of the screen.
2. **PIN login** — `pos_hr` leaves the PIN field inert after a reload and offers no touch
   submit on a tablet; both are repaired here.
3. **Payment / change feedback** — the change is rendered as a positive amount, and the
   confirmation screen shows cash received and change due before the ticket is opened.

It also keeps the POS booting when the browser refuses to register a service worker.

> Module metadata: `extra-addons/la_recaida_branding/__manifest__.py`
> (`name: "La Recaída Branding"`, `version 20.0.2.23.0`, depends on
> `point_of_sale`, `pos_restaurant`, `pos_hr`, `l10n_mx`, `stock`, `hr`).

---

## 1. Where the pieces live

| File | Role |
|------|------|
| `static/src/js/notify.js` | Error classifier, notice presenter, `error_handlers` registry hooks, notice-recorder hook |
| `static/src/js/utils.js` | `errorMessage`, `toInt`, `initial` helpers **plus** the service-worker guard |
| `static/src/js/login_pin.js` | `LoginScreen` patch: direct PIN, Enter submit, touch button |
| `static/src/js/payment_feedback.js` | `PaymentScreenStatus` / `FeedbackScreen` patches (positive change, received payments) |
| `static/src/xml/notify.xml` | `web.NotificationWowl` extension that prints title + full body for `lr-notice` |
| `static/src/css/notify.css` | Sizing, line-clamp removal, severity colours, light-theme overrides |
| `static/src/xml/payment_feedback.xml` | Template extension consuming `lrAmountText`, `lrReceivedLines`, `lrChangeText` |
| `__manifest__.py` | Asset bundles and load order |

All of these ship inside the single `point_of_sale._assets_pos` bundle declared in the
manifest, plus `web.assets_tests` for the tours under `static/tests/tours/*`.

---

## 2. Architecture

```mermaid
flowchart TB
    subgraph manifest["__manifest__.py — point_of_sale._assets_pos"]
        U["utils.js"]
        N["notify.js"]
        L["login_pin.js"]
        P["payment_feedback.js"]
        TX["xml/notify.xml + css/notify.css"]
        PX["xml/payment_feedback.xml"]
    end

    subgraph core["Odoo 20 POS (patched, never forked)"]
        LS["LoginScreen"]
        PSS["PaymentScreenStatus"]
        FS["FeedbackScreen"]
        EH["registry: error_handlers"]
        NOTIF["pos.notification (NotificationWowl)"]
        SW["navigator.serviceWorker.register"]
    end

    subgraph siblings["Other La Recaída addons"]
        SHELL["pos_sidebar.js / pos_shell.js"]
        OPS["la_recaida_pos_ops — notice_log.js"]
        EMP["la_recaida_employees — pos_approval.js"]
        SPL["la_recaida_pos_ops — split_screen.js"]
    end

    subgraph server["Server side"]
        MDL["lr.pos.notice.lr_log"]
    end

    U --> SHELL
    U --> EMP
    U --> SPL
    N --> SHELL
    N --> SPL
    N --> EMP
    N -->|"setNoticeRecorder()"| OPS
    OPS -->|"batched RPC"| MDL
    N --> EH
    EH -->|"lrNotifyError"| NOTIF
    TX --> NOTIF
    L --> LS
    P --> PSS
    P --> FS
    PX --> PSS
    PX --> FS
    P --> U
    N --> U
    L --> U
```

Reading the diagram: `utils.js` and `notify.js` are the *shared* libraries of the POS layer —
every other La Recaída POS addon imports `errorMessage` / `lrNotifyError` from
`@la_recaida_branding/js/...` instead of writing its own error UI. The other two files
(`login_pin.js`, `payment_feedback.js`) are narrow patches on native Odoo screens.

---

## 3. The notice contract

### 3.1 Anatomy of a notice

Every notice carries four strings, and `notify.js` enforces the shape:

| Field | Meaning | Audience |
|-------|---------|----------|
| `title` | *What happened* ("Falta el tipo de pedido") | Cashier |
| `message` | *The reason*, in bar language | Cashier |
| `hint` | *What to do next* | Cashier |
| `technical` | Raw server detail, traceback, `data.debug` | Manager / support (console + persistence only) |

`title` and `message` are rendered; `hint` is joined into the body with a newline; `technical`
is **never** rendered — it goes to `console.error` and to the notice recorder.

### 3.2 Severity levels

`LEVELS` in `notify.js` maps the level to the Odoo notification options:

```mermaid
flowchart LR
    E["error"] -->|"type danger, sticky, delay 0"| R1["stays until cashier closes it"]
    W["warning"] -->|"delay 12000"| R2["long-lived toast"]
    I["info"] -->|"delay 6000"| R3["standard info toast"]
    S["success"] -->|"delay 4000"| R4["short confirmation"]
```

Errors are deliberately sticky: the cashier cannot fix what scrolled away. Warnings live
12 s — long enough to read standing at the till, which is why `notify.css` also removes
`-webkit-line-clamp` from `.o_notification_content`.

### 3.3 Rendering

`static/src/xml/notify.xml` extends `web.NotificationWowl`. When the notification's
`className` contains `lr-notice` (set by `lrNotify` as `lr-notice lr-notice--<level>`), the
content node is replaced by `<strong class="lr-notice-title">` + `<span class="lr-notice-message">`.
Any other notification keeps native rendering — the extension is inert for the rest of Odoo.

`notify.css` then handles: `min-width min(420px, 92vw)` / `max-width min(620px, 94vw)`,
severity border + bar colours, and a `.lr-theme-light` block that darkens the title colours
so the same notices stay readable when `pos.config.lr_theme === "light"` (the class is set by
`pos_shell.js`, see
[the navigation shell page](la_recaida_branding_addon_pos_navigation_shell.md)).

---

## 4. Error classification pipeline

### 4.1 Flow

```mermaid
flowchart TB
    A["Error thrown in POS UI / RPC"] --> B["lrExplainError(error)"]
    B --> C["lrErrorText(error)<br/>strip Traceback, prefixes, newlines"]
    C --> D{"matches a RULES entry?"}
    D -->|"yes"| E["rule title/message/hint"]
    D -->|"no"| F{"exceptionName in<br/>ACCESS_EXCEPTIONS?"}
    F -->|"yes"| G["Permiso insuficiente"]
    F -->|"no"| H{"exceptionName in<br/>USER_EXCEPTIONS?"}
    H -->|"yes"| I["No se pudo completar la operación<br/>with server text"]
    H -->|"no"| J["generic message<br/>+ technical if TECHNICAL_RE"]
    E --> K["lrNotify(pos, ...)"]
    G --> K
    I --> K
    J --> K
    K --> L["pos.notification.add<br/>+ recordNotice()"]
    L --> M["NOTIF: NotificationWowl"]
    L --> N["noticeRecorder (optional)"]
```

### 4.2 Text cleaning — `lrErrorText`

`lrErrorText(error)` accepts a string, an `Error`, or an Odoo RPC error and normalises it:

* picks `error.data.message`, falling back to `error.cause.data.message`, `error.cause.message`,
  `error.message`;
* cuts everything from `Traceback (most recent call last)` onwards;
* keeps only the first non-empty line;
* strips the boilerplate prefixes `The operation cannot be completed:`,
  `Odoo Server Error`, `Operación no permitida:`;
* collapses whitespace via `cleanText`.

That is what stops a raw psycopg line from ever reaching the cashier.

### 4.3 The rule table

`RULES` is an ordered list (most specific first) of `{re, title, message, hint}` or
`{re, build(match, text)}` entries. Each one encodes a failure that has **actually stopped the
bar once**. Order matters: `lr_order_type` is checked before the generic
`Falta el campo requerido`.

| Pattern (abridged) | Title | Hint |
|---|---|---|
| `lr_order_type` / "Tipo de pedido" | Falta el tipo de pedido | Choose Mesa / Para llevar / Domicilio in the cart and resend |
| `Falta el campo requerido 'X'` | Falta un dato obligatorio | Fill in «X» (name extracted from the match) |
| `null value in column "x"` | La cuenta llegó incompleta | Check order type and customer, resend |
| `Solo un encargado` / `permiso` / `Access Error` | Permiso insuficiente | Ask a manager to authorise |
| session closed / `no hay sesión` | La caja está cerrada | Open the cash register and retry |
| `existencias` / `sin stock` | Sin existencias suficientes | Adjust quantity or ask a manager |
| `imprim` / `printer` / `socket` / `KDS` | No se pudo imprimir | Check power and network; **payment is not blocked** |
| `dividir` / `split` / `cuenta hija` | No se pudo dividir la cuenta | Refresh and retry; do not charge before the split saves |
| `propina` / `tip amount` | No se pudo registrar la propina | Re-enter the tip before charging |
| `pago` / `payment` / `importe` / `redondeo` | No se pudo registrar el pago | Verify amount and method, charge again |
| `Failed to fetch` / `NetworkError` | Sin conexión con el servidor | Wait for the network; the order stays saved locally |

After `RULES`, two exception-name sets cover the remaining server errors:

* `ACCESS_EXCEPTIONS` (`AccessError`, `AccessDenied`) → "Permiso insuficiente".
* `USER_EXCEPTIONS` (`UserError`, `ValidationError`, `Warning`) → the server text is shown
  verbatim (it is already human-authored) under a generic title.

Anything else falls through to a generic message. If the text looks technical
(`TECHNICAL_RE`: `bad query`, `violates`, `Traceback`, `psycopg`, `odoo.sql_db`,
`relationship … does not exist`) **or** is longer than 240 characters, the cashier sees
*"La operación no se guardó y la cuenta sigue como estaba."* instead, and the raw text is
returned in `explained.technical`.

`lrExplainError` returns
`{title, message, hint, level, matched, technical?}` — `matched` is what the public API and
the registry handlers branch on.

### 4.4 Public API

```js
lrNotify(pos, { level, title, message, hint, technical, buttons })
lrNotifyError(pos, error, { title, message, hint, buttons })   // overrides are merged over the explanation
setNoticeRecorder(recorderFn)                                  // decoupled persistence hook
```

`lrNotifyError` also writes the technical detail to `console.error` before presenting, so the
server-side cause survives in the browser console for whoever is debugging the terminal.

---

## 5. Global error handlers

`notify.js` registers two handlers in the `error_handlers` registry, so *uncaught* failures go
through the same presenter:

| Registry key | Sequence | Behaviour |
|---|---|---|
| `lr-readable-server-errors` | 20 | Handles `RPCError`. If `explained.matched`; shows the readable notice and returns `true` (swallows the native dialog). If not matched; records the notice but returns `false` so the native POS dialog still appears — load/configuration failures are never hidden. |
| `lr-record-client-errors` | 90 | Non-RPC (client) failures: records them and always returns `false` — the cashier keeps the dialog they already know. |

```mermaid
sequenceDiagram
    participant Cashier
    participant Screen as POS screen
    participant Handler as lr-readable-server-errors
    participant Notify as lrNotifyError
    participant Console as Browser console
    participant Rec as noticeRecorder
    participant OPS as la_recaida_pos_ops queue
    participant DB as lr.pos.notice

    Cashier->>Screen: tap "Cobrar"
    Screen->>Screen: RPC fails
    Screen->>Handler: RPCError
    Handler->>Handler: lrExplainError(error)
    alt matched a rule
        Handler->>Notify: present notice
        Notify->>Cashier: sticky toast, title + reason + hint
        Notify->>Console: technical detail
        Notify->>Rec: record(level, title, message, hint, technical)
        Rec->>OPS: enqueue into localStorage
        OPS->>DB: orm.call lr.pos.notice.lr_log (batch of 20)
        Handler-->>Screen: true (native dialog suppressed)
    else not matched
        Handler->>Rec: record only
        Handler-->>Screen: false (native dialog shown)
    end
```

The `pos` service is resolved defensively (`env.services?.pos`, guarded by `try`) so the handler
is inert when no POS is mounted — it must never throw inside Odoo's error pipeline.

---

## 6. Notice persistence hook (dependency inversion)

`notify.js` deliberately knows nothing about storage:

```mermaid
flowchart LR
    B["la_recaida_branding<br/>notify.js — recordNotice()"] -->|"noticeRecorder(pos, detail)"| R["registrar (any addon)"]
    R --> Q["localStorage queue, max 200,<br/>retry up to 5, batch of 20"]
    Q --> M["lr.pos.notice.lr_log"]
```

* `setNoticeRecorder(fn)` stores a function; passing a non-function clears it. `noticeRecorder`
  starts as `null`, so the branding addon works standalone.
* Only `error` and `warning` levels are forwarded — successes and infos are UI-only.
* Any exception thrown by the recorder is caught and logged to the console: recording must
  never break the till.
* The current implementation is `la_recaida_pos_ops/static/src/js/notice_log.js`, which calls
  `setNoticeRecorder(...)` at module load and flushes the queue to
  `lr.pos.notice.lr_log`. It derives `screen`, `config_id`, `session_id`, `order_id` and
  `order_uuid` from the `pos` object it receives. See
  [operation audit and notices](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_operation_audit_and_notices.md)
  for the server-side model, its dedupe/budget logic and its retention cron.

To plug a different sink, import `setNoticeRecorder` from `@la_recaida_branding/js/notify` and
register a function; nothing else in the chain needs to change.

---

## 7. PIN login (`login_pin.js`)

Three defects of `pos_hr` are patched on `LoginScreen.prototype.setup`, and only when
`this.pos.config.module_pos_hr` is truthy:

| Defect | Patch |
|---|---|
| `pos_hr` only processes **Enter** when `pos.login` is true; after a page reload the field is inert | A `window` `keypress` listener submits when `Enter` is pressed and `pos.login` is false |
| A tablet has **no Enter key** | A touch button (`btn btn-primary px-4 lr-pin-submit`, amber-styled, `oi oi-filled` check glyph) is injected next to the input |
| The intermediate "Desbloquear caja registradora" card is pointless with `pos_hr` | `this.openRegister()` is called during `setup`, before the first render, so the PIN field appears directly |

The button injection (`injectButton`) walks
`.pos .login-overlay .screen-login > .d-flex`, skips bars without an
`input.form-control` and bars that already carry `.lr-pin-submit` (idempotent), then appends
the button wired to `pos.selectCashier(state.pin, true)`.

### Observer lifecycle

```mermaid
flowchart TB
    M["onMounted"] --> I["injectButton(this)"]
    I --> A["armObserver()"]
    A --> T{"container found?"}
    T -->|"no"| RF{"tries < 30?"}
    RF -->|"yes"| RA["requestAnimationFrame(app...)"] --> A
    RF -->|"no"| STOP["give up — no global fallback"]
    T -->|"yes"| OBS["MutationObserver on<br/>.pos .login-overlay .screen-login<br/>childList + subtree"]
    OBS -->|"mutation"| I
    W["onWillUnmount"] --> D["disposed = true; disconnect observer"]
    OUT["state.pin submitted"] --> SEL["pos.selectCashier(pin, true)"]
```

The design notes baked into the code matter for maintenance:

* the observer is attached to the **stable NIP container**, never `document.body` — observing
  the whole POS DOM would be a permanent per-mutation cost on a busy till;
* the retry before the container exists is bounded to 30 animation frames, then it gives up
  silently (no global fallback by design);
* `disposed` is checked both in the `onMounted` callback and inside `armObserver` to avoid a
  leaked observer after an early unmount.

---

## 8. Payment and change feedback (`payment_feedback.js`)

Two rules of the cash register that the native POS does not cover:

1. **Change is always read as positive.** Odoo 20 exposes `order.remainingDueAmount` with the
   sign of the balance, so after taking $200 for a $140 bill the cashier saw
   *"Cambio $-60.00"*. `PaymentScreenStatus.lrAmountText()` returns
   `pos.formatCurrency(Math.abs(order.remainingDueAmount), order.orderCurrency.id)`.
2. **The confirmation shows what actually happened.** `FeedbackScreen` is extended with two
   methods consumed by `payment_feedback.xml`:

   | Method | Returns |
   |--------|---------|
   | `lrReceivedLines()` | `[{id, label, amount}]` for each payment with `!line.is_change && line.amount > 0`; cash lines are labelled *"Efectivo recibido"*, others use the payment method name or *"Pago"* |
   | `lrChangeText()` | `Math.abs(order.change)` formatted in the order currency, or `""` when there is no change |

The template extension appends the `.lr-feedback-payments` block after
`FeedbackPaymentSummary`, guarded by `t-if="!this.loading()"`, so the cashier sees the cash
received and change due **without opening the ticket**. The change row is only rendered when
`lrChangeText()` is non-empty.

---

## 9. Service-worker guard (`utils.js`)

`point_of_sale/main.js` calls `navigator.serviceWorker.register()` without catching the
rejection. On a tablet with an untrusted certificate, or on a cold start with a flaky network,
that rejection reaches Odoo's error service, which tries to format a traceback from a
`DOMException` (no `stack`) and shows the *"¡Vaya!"* dialog **before the PIN screen** — the
cashier cannot get in at all.

Since `utils.js` is loaded before `main.js`, it replaces `navigator.serviceWorker.register`
with a wrapper that `.catch()`es the rejection, logs a warning, and resolves to a **placeholder
registration object** with the shape `main.js` expects — crucially `installing.postMessage()`
plus `waiting`, `active`, `scope`, `update()`, `unregister()`, `addEventListener()`,
`removeEventListener()`.

```mermaid
sequenceDiagram
    participant Main as point_of_sale/main.js
    participant SW as navigator.serviceWorker.register (wrapped)
    participant Browser
    participant Log as console.warn

    Main->>SW: register(scriptURL, options)
    SW->>Browser: original register(...)
    alt accepted
        Browser-->>Main: real registration
    else rejected (bad cert, network, unsupported)
        Browser-->>SW: rejection
        SW->>Log: "el POS sigue sin caché offline"
        SW-->>Main: idleRegistration() (no-op, installing is redundant)
    end
```

The trade-off is explicit: without a service worker the POS loses only offline caching; charging
does not depend on it. If `navigator.serviceWorker` is absent or has no `register`, the guard is
a no-op.

It also exports three small helpers used across the POS addons — `errorMessage(error, fallback)`
(`error.data.message → error.message → fallback`), `toInt(value, fallback)` and `initial(name)`.
Because `la_recaida_branding` is a declared dependency of the modules that import them, these
add no new dependency edge.

---

## 10. Asset load order and its consequences

`__manifest__.py` lists the JS in `point_of_sale._assets_pos` in a deliberate order: `utils.js`
first (so the service-worker wrapper is in place before `main.js`), then `notify.js`, then the
consumers `comanda.js`, `pos_sidebar.js`, `payment_feedback.js`, `catalog_screen.js`,
`tools_screen.js`, `pos_shell.js`, `login_pin.js`.

Other consequences of the manifest:

* `point_of_sale.customer_display_assets` gets only `tokens.css`, `components.css` and
  `branding.css` — the customer-facing display must **not** inherit the cashier's dark theme.
* `web.assets_backend` gets `backend.css`; `web.assets_frontend` gets `fonts.css` and
  `login.css`.
* `web.assets_tests` gets `static/tests/tours/*` — the tours that drive the POS login and
  payment screens, runnable through the Playwright QA suite (`qa/package.json`,
  `npm run test:screens`, `npm run test:writes`).

---

## 11. Invariants to preserve

1. **Never let a technical string reach the cashier.** New failure modes must be added as a
   `RULES` entry with a hint, or be caught by the generic fallback — not surfaced raw.
2. **`matched === false` keeps the native dialog.** It signals an unmapped or configuration
   error, which must stay visible enough to be diagnosed.
3. **Notice recording must never block the sale.** The recorder is optional, wrapped in
   `try/catch`, and called before `notification.add`; a storage failure degrades to a console
   warning.
4. **Patch, never inherit.** Every file here uses `patch(...)` on native Odoo classes so the
   upgrade path stays with the core module.
5. **`title` / `message` / `hint` are translated with `_t`** — new strings must be too, since
   the POS runs in Spanish in production.
6. **Client-side mutation observers must stay scoped.** Any new DOM observer must target a
   stable container and be disconnected in `onWillUnmount`.

---

## 12. Related documentation

* [la_recaida_branding (parent)](../la_recaida_branding_addon.md) — module overview, manifest, assets
* [POS navigation shell](la_recaida_branding_addon_pos_navigation_shell.md) — `LrOrderHeader`
  is the main caller of `lrNotifyError`; it also sets the `lr-theme-light` body class that
  `notify.css` responds to
* [Order guards and bills](la_recaida_branding_addon_order_guards_and_bills.md) — server-side
  guards whose rejections are explained by `RULES`
* [Catalog console](la_recaida_branding_addon_catalog_console.md) — the other surface sharing
  `utils.js`
* [la_recaida_pos_ops — operation audit and notices](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_operation_audit_and_notices.md) —
  the `setNoticeRecorder` consumer and the `lr.pos.notice` model
* [la_recaida_pos_ops — split check](../../Restaurant_POS_configuration_and_service_operations/la_recaida_pos_ops_addon/la_recaida_pos_ops_addon_split_check.md) —
  `split_screen.js` imports `errorMessage` and `lrNotifyError` from this module
* [la_recaida_employees — POS frontend](../../Workforce_and_inventory_resource_controls/la_recaida_employees_addon/employee_pos_frontend.md) —
  approval popups and PIN authorisation built on the same utilities
* [Frontend assets of the audit addon](../../Audit_capture,_reporting,_and_compliance/la_recaida_audit_addon/audit_frontend_assets.md) —
  the other POS-side UI layer that pairs with these notices
