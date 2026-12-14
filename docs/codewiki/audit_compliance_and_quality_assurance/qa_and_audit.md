# QA and Audit

This module owns the **two artifacts that live outside the Odoo add-on tree** and exist purely to verify and critique it:

| Artifact | Path | Role |
|---|---|---|
| Playwright E2E harness | `qa/` (`package.json`, `playwright.config.mjs`, `lib/pos.mjs`, `specs/*.spec.mjs`) | Black-box, browser-driven verification of the Owl POS, the KDS board and the money flows (charge, split, refund) against a running Odoo instance. |
| Audit findings register | `audit_findings.json` | Machine-readable list of 18 review findings raised against the KDS and split-check code paths, each with priority, confidence and exact file/line location. |

Neither item is installed in Odoo: the harness is a standalone Node package (`qa/package.json` is `"private": true`, `"type": "module"`, only devDependency `@playwright/test@1.66.0`) and `audit_findings.json` is a config-grade data file. Nothing in this module is imported by any add-on; the module is **consumed by developers and maintainers**, not by the runtime.

For the add-ons that actually implement auditing at runtime, see the sibling pages [auditlog_addon.md](auditlog_addon.md) and [la_recaida_audit_addon.md](la_recaida_audit_addon.md). This page is about *verification of the POS*, not about the audit trail the POS produces.

## Architecture

```mermaid
flowchart TD
    subgraph QA["qa/ — Playwright E2E harness (outside Odoo)"]
        PKG["package.json<br/>npm script matrix"]
        CFG["playwright.config.mjs<br/>baseURL, timeouts, reporters"]
        LIB["lib/pos.mjs<br/>login, ensurePosReady, callKw, cleanup"]
        SPECS["specs/*.spec.mjs<br/>8 spec files"]
        OUT["playwright-report/ + test-results/"]
    end

    subgraph REG["audit_findings.json — findings register"]
        F["18 findings<br/>priority / confidence / file+line"]
    end

    subgraph TARGET["Target under test"]
        STG["odoo-dev :8070<br/>db odoo_pos_staging"]
        PROD["proxy :8443<br/>db odoo_pos (read-only)"]
    end

    subgraph SUT["Add-ons exercised"]
        BRAND["la_recaida_branding<br/>POS shell, sidebar, salon"]
        OPS["la_recaida_pos_ops<br/>split check, table state"]
        KDS["la_recaida_kds<br/>/kds board, tickets, printers"]
        INV["la_recaida_inventory<br/>stock, 86"]
        EMP["la_recaida_employees<br/>caps, shifts, tips"]
        ADM["la_recaida_pos_admin<br/>admin/inventory screens"]
    end

    PKG --> CFG
    CFG --> SPECS
    SPECS --> LIB
    LIB -->|"HTTP + JSON-RPC call_kw"| STG
    LIB -.->|"npm test only, no writes"| PROD
    SPECS -->|"asserts UI and state"| SUT
    SPECS --> OUT
    F -->|"points at"| SUT
```

The two artifacts are complementary rather than connected: the harness *executes* behaviour, the register *records* defects found by manual and automated review. Both target the same add-ons and both reference concrete selectors, endpoints and model methods.

```mermaid
flowchart LR
    DEV["Maintainer"] -->|"npm run test:kds"| HARNESS["Playwright harness"]
    HARNESS -->|"console errors, screenshots, traces"| REPORT["playwright-report/index.html"]
    DEV -->|"triage"| REG["audit_findings.json"]
    REG -->|"priority 1..3"| FIX["Fix in add-on model / controller"]
    FIX -->|"re-run specs"| HARNESS
    REPORT --> DEV
```

## The Playwright E2E harness

### Entry points (`qa/package.json`)

All runs go through the script matrix in `qa/package.json`:

| Script | Command | Writes to the target DB |
|---|---|---|
| `test` | `playwright test` | No (write specs self-skip) |
| `test:screens` | `playwright test specs/screens.spec.mjs` | No |
| `test:kds` | `playwright test specs/kds.spec.mjs` | No |
| `test:inventario` | `playwright test specs/inventario.spec.mjs` | No |
| `test:personal` | `playwright test specs/personal.spec.mjs` | No |
| `test:writes` | `QA_ALLOW_WRITES=1 playwright test specs/cobro.spec.mjs specs/dividir.spec.mjs specs/reembolso.spec.mjs` | **Yes** |
| `test:dividir` | `QA_ALLOW_WRITES=1 playwright test specs/dividir.spec.mjs` | **Yes** |
| `test:reembolso` | `QA_ALLOW_WRITES=1 playwright test specs/reembolso.spec.mjs` | **Yes** |
| `report` | `playwright show-report playwright-report` | — |
| `install:browser` | `playwright install chromium` | — |

There is no `test:cobro` alias: the charge flow is only reachable through `test:writes`. Note that `npm test` does **not** set `QA_ALLOW_WRITES`, so a plain `npm test` from a terminal never touches production data.

### Execution configuration (`qa/playwright.config.mjs`)

| Setting | Value | Reason |
|---|---|---|
| `baseURL` | `process.env.QA_BASE ?? "http://127.0.0.1:8070"` | Defaults to the `odoo-dev` service in `docker-compose.yml` (profile `dev`, `--db-filter=^odoo_pos_staging$`), never to production. |
| `testDir` | `./specs` | |
| `timeout` / `expect.timeout` | 150 s / 20 s | The POS Owl boot and each RPC round trip are slow; the specs also use explicit `waitForTimeout` steps. |
| `fullyParallel`, `workers` | `false`, `1` | Serial execution: the specs share one POS terminal, one open session and one cashier, and the write specs consume free tables. |
| `retries` | `0` | A retry on a write flow would create duplicate orders/refunds. |
| `use` | viewport 1400×900, `ignoreHTTPSErrors`, `screenshot: only-on-failure`, `trace: retain-on-failure` | Self-signed certs on the proxy plus failure evidence. |
| `reporter` | `list` + `html` into `playwright-report/` with `open: "never"` | Console log plus an HTML report with attached screenshots. |

`playwright-report/` and `test-results/` are generated per run and are git-ignored (`qa/README.md`).

### Shared lifecycle: `qa/lib/pos.mjs`

Everything stateful is centralised in the helper library, so specs only express intent:

```mermaid
flowchart TD
    START["enterPos(page)"] --> GOTO["goto /pos/ui/{QA_CONFIG}"]
    GOTO --> READY{"ensurePosReady loop<br/>(max 14 attempts)"}
    READY -->|"/web/login detected"| LOGIN["loginWeb: admin/admin on QA_DB"]
    READY -->|"Control de apertura"| OPEN{"ALLOW_WRITES?"}
    OPEN -->|"no"| ABORT["throw: sesión bloqueada,<br/>usa QA_ALLOW_WRITES=1"]
    OPEN -->|"yes"| OPENCASH["click 'Abrir caja registradora'"]
    READY -->|"cashier dialog visible"| CASHIER["select QA_CASHIER"]
    READY -->|"NIP field visible"| PIN["fill QA_PIN + Enter"]
    READY -->|"sidebar visible twice"| DONE["POS operable"]
    LOGIN --> READY
    OPENCASH --> READY
    CASHIER --> READY
    PIN --> READY
```

Key helper contracts:

- **`trackErrors(page)`** collects `console.error` texts and `pageerror` exceptions (truncated to 300 chars) and exposes `assertNone()`. Every spec ends with `errors.assertNone()`, which is the harness' main regression signal: a clean POS must not write to the browser console.
- **`openSessionIfNeeded(page)`** treats the cash-opening dialog as a *write*. In read-only mode it throws a descriptive error instead of clicking, which is exactly what protects production runs.
- **`callKw(page, model, method, args, kwargs)`** posts to `/web/dataset/call_kw` with the browser's web session, i.e. all backend escapes (watermark, cleanup) go through Odoo's ORM and access rules rather than touching PostgreSQL directly.
- **`lastOrderId(page)` + `deleteDraftOrdersSince(page, baseline)`** implement the cleanup contract for the split flow: a watermark is taken before the run and every `draft` order created after it is unlinked in a `finally` block, so each split run does not permanently consume a free table.
- **`shot(page, testInfo, name)`** writes the PNG into `testInfo.outputPath(...)` and attaches it to the HTML report, giving every step visual evidence.
- **`addTipPercent(page, percent)`** drives the native tip dialog inside the `role="dialog"` container because the payment keypad stays mounted behind the modal and intercepts clicks.

Selectors are deliberately class-based (`.lr-sidebar`, `.lr-salon-cart`, `.lr-split-lines`, `.pay-order-button`, `.lr-nav-item`, `.lr-inv-screen`, `.lr-emp-screen`) rather than text-based, because Spanish UI labels collide (e.g. the refund button and refund rows both contain «Reembolso»).

### Spec inventory

| Spec | Flows | Mode | Principal assertions |
|---|---|---|---|
| `login.spec.mjs` | Web backend login on `QA_DB` | read-only | `.o_user_menu` shows `admin`; zero console errors on boot |
| `screens.spec.mjs` | Sidebar navigation through Punto de venta, Cuentas, Carta y precios, Inventario, Personal, Configuración | read-only | URL pattern per screen, sidebar visible, no console errors |
| `kds.spec.mjs` | `/kds?station=bar` and `/kds?station=kitchen` | read-only | `.brand h1` title, `.board`, columns `#col-new|preparing|ready` with numeric counters `#n-*`, either cards or `.empty` render |
| `inventario.spec.mjs` | `/pos/ui/{id}/inventory` | read-only | `.lr-inv-screen`, search field, `.lr-inv-error` count 0, «Bajo stock» filter toggles `lr-active` |
| `personal.spec.mjs` | `/pos/ui/{id}/employees` | read-only | `.lr-emp-screen`, 4 stat cards, employee grid or empty message |
| `cobro.spec.mjs` | Free table → 2×Caguama ($140) → send comanda → charge → tip 15% ($161) → cash $200 → change $39 | **write** | total 140.00, `161.00`, positive change `39.00`, confirmation shows received/change, no `$-39.00` |
| `dividir.spec.mjs` | 2 units → split 1 unit into a labelled child check | **write** | two checks summing to 140.00, child named `QA hija` with 70.00, drafts cleaned in `finally` |
| `reembolso.spec.mjs` | Charge 1 unit → filter «Pagado» → refund → negative payment screen | **write** | row shows «Pagado» and not «Reembolso»; `-70.00` on the payment screen; plus a second case refunding a single-line check without pre-selecting the line |
| (no dedicated spec) | KDS ticket / pre-cuenta HTTP endpoints, ESC/POS bytes | — | not covered — see finding *"No test verifies actual board HTML rendering or printed ticket content"* |

### Configuration surface

All harness configuration is environment-driven (`qa/README.md`, `qa/lib/pos.mjs`):

| Variable | Default | Used for |
|---|---|---|
| `QA_BASE` | `http://127.0.0.1:8070` | Target URL (`https://127.0.0.1:8443` to smoke-test the production proxy) |
| `QA_DB` | `odoo_pos_staging` | Database for `/web/login` |
| `QA_CONFIG` | `2` | `pos.config` id used to build `/pos/ui/{id}/...` routes |
| `QA_USER` / `QA_PASSWORD` | `admin` / `admin` | Backend credentials |
| `QA_PIN` | `1111` | Employee NIP |
| `QA_CASHIER` | `Administrator` | Employee selected at the POS login |
| `QA_ALLOW_WRITES` | unset | `1` enables the three writing specs |

Prerequisites are documented in `qa/README.md`: the stack must be up (`docker compose up -d`) plus the dev instance (`docker compose --profile dev up -d odoo-dev`) serving `odoo_pos_staging` on `127.0.0.1:8070` — see [runtime_deployment_configuration.md](../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md). The tip flow additionally requires `iface_tipproduct` + `tip_product_id` on the config and a session opened *after* enabling them, the tip product must be active with `default_code = TIPS` (the standard add-on re-resolves it by that code), and the cashier needs `lr_can_take_orders` / `lr_can_pay` — backfilled with [scripts/backfill_employee_caps.py](../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_recaida_bootstrap_and_backfill.md). Refund requires `lr_can_refund`; split requires `lr_split_enabled` and 2+ units.

For the browser-automation tooling context, the repository restricts the agent MCP servers to `codegraph`, `odoo-db` and `playwright` in `.omp/config.yml`; the POS 80 USB printing plan lives in `PLAN_IMPRESORA_CAJA_USB.md` and its emulation in [operational_scripts_virtual_printers.md](../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_virtual_printers.md).

## The audit findings register (`audit_findings.json`)

`audit_findings.json` is a flat JSON array of finding objects. Each entry is self-contained so it can be consumed by a triage script or a review checklist.

### Schema

| Field | Type | Meaning |
|---|---|---|
| `title` | string | One-line defect summary |
| `body` | string | Narrative analysis: the offending code path, why it is wrong, what test (if any) masks it, and the invariant violated |
| `priority` | 1 \| 2 \| 3 | 1 = correctness/security defect in live money or kitchen paths; 2 = race, state-propagation or SSRF risk; 3 = cosmetic/edge-case/coverage gap |
| `confidence` | 0.0–1.0 | Reviewer's certainty in the finding |
| `file_path` | string | Repository-relative path of the offending file |
| `line_start` / `line_end` | integer | Inclusive line span in that file |

### Distribution

| Priority | Count |
|---|---|
| 1 | 5 |
| 2 | 8 |
| 3 | 5 |
| **Total** | **18** |

| File | Findings |
|---|---|
| `extra-addons/la_recaida_kds/controllers/kds.py` | 3 |
| `extra-addons/la_recaida_kds/models/pos_order_line.py` | 4 |
| `extra-addons/la_recaida_kds/models/kds_printer.py` | 3 |
| `extra-addons/la_recaida_kds/models/restaurant_order_course.py` | 2 |
| `extra-addons/la_recaida_kds/models/pos_order.py` | 1 |
| `extra-addons/la_recaida_kds/tests/test_kds.py` | 1 |
| `extra-addons/la_recaida_pos_ops/models/split_check.py` | 4 |

Note the concentration: **14 of 18 findings sit in `la_recaida_kds`, 4 in `la_recaida_pos_ops`**, and the recurring root cause is that both add-ons mutate line/order state directly (`write` on `pos.order.line` / `pos.order`) with no central state machine, no idempotency key and no propagation of KDS metadata across split/combine/undo.

### Priority 1 — correctness and reliability defects

| # | Finding | Location | Confidence |
|---|---|---|---|
| 1 | Customer note of split child orders never reaches the printed kitchen ticket: `kds_data` only takes `general_customer_note` from the first order in the ticket group, and `_ticket_bytes` prints only per-line notes, never the order-level note | `kds.py:446-447` | 0.90 |
| 2 | `kds_cuenta` (pre-cuenta) iterates only the `order_id` from the URL, so split checks are invisible and their customer notes are lost; there is no `_kds_ticket_orders` equivalent | `kds.py:634-660` | 0.90 |
| 3 | Double send/reprint on repeated course fire: `restaurant_order_course.write` filters `to_fire` from `not course.fired` before `super().write`, a check-then-act race under concurrent requests; the test only covers sequential writes | `restaurant_order_course.py:9-16` | 0.80 |
| 4 | `pos_order_line._kds_visible` accepts `order.state != "cancel"`, so lines of `paid`/`done` orders stay on the board; the test `test_payment_does_not_mark_served` enshrines the behaviour, contradicting invariant I13 | `pos_order_line.py:67-76` | 0.95 |
| 5 | Ticket loss on printer failure: `_queue_ticket` fires `_send_many` in a `cr.postcommit` hook; the daemon thread has a 3 s timeout, logs a warning and gives up — no retry, no persisted dead-letter queue, no staff alert | `kds_printer.py:30-45` | 1.00 |

### Priority 2 — race conditions, state propagation and security

| # | Finding | Location | Confidence |
|---|---|---|---|
| 6 | `split_check.lr_split_apply` copies `kds_state`/timestamps but not `lr_kds_event`, so a split child of a `modified`/`partial_cancel` line is displayed as «Nueva» | `split_check.py:288-295` | 0.90 |
| 7 | `lr_checks_combine` moves lines to the target and then cancels the source order; `PosOrder.write(state="cancel")` stamps `lr_kds_event="cancel"` on all lines, including the ones just moved | `split_check.py:165-175` | 0.85 |
| 8 | No idempotency key for course fire: concurrent RPCs, client retries or a POS sync can re-send/re-print with `lr_kds_event="new"` | `restaurant_order_course.py:9-16` | 0.80 |
| 9 | `_kds_board_lines` filters `session_id.state = opened` and `kds_state in (new, preparing, ready)` but never excludes `order.state in (paid, done)`; combined with finding #4 paid orders clutter the board (I13) | `pos_order_line.py:78-88` | 0.95 |
| 10 | SSRF via `kds.printer`: `ip`/`port` are unvalidated, and `print_test` opens a raw TCP socket, so a `group_pos_manager` user can probe internal hosts (`169.254.169.254`, `127.0.0.1:22`, `10.0.0.1:6379`) — no allowlist, no private-range blocking, no port restriction | `kds_printer.py:54-68` | 0.90 |
| 11 | Concurrent `lr_split_apply` with the same `operation_uuid` can create duplicate child orders: the idempotency lookup happens before `create()`, and the `lr.pos.operation` log row is written only afterwards | `split_check.py:230-240` | 0.85 |
| 12 | `/kds/ticket` and `/kds/cuenta` check only `group_pos_user`; the requested `order_id` is never scoped to the caller's session or config, so any POS user can print for another POS | `kds.py:558-575` | 0.85 |
| 13 | `lr_checks_undo` moves lines back to the root and cancels the child, which stamps `lr_kds_event="cancel"` on the restored lines | `split_check.py:195-210` | 0.85 |

### Priority 3 — cosmetic, edge cases and coverage gaps

| # | Finding | Location | Confidence |
|---|---|---|---|
| 14 | Recall (`kds_set_state(state="new")`) resets timestamps but not `lr_kds_event`, leaving a stale event badge (`EVENT_RANK`, CSS `ev-partial_cancel`) on the board | `pos_order_line.py:89-102` | 0.90 |
| 15 | Delta print on quantity increase labels the ticket «BARRA - AGREGADO» but `_ticket_bytes` still iterates every line in the group; the test only asserts `AGREGADO` and `1x` appear, not that other products are excluded | `kds_printer.py:130-150` | 0.80 |
| 16 | No test validates `/kds/data` JSON, `/kds/ticket`/`/kds/cuenta` HTML, or ESC/POS bytes (CP437 encoding, 48-column wrap, bold width); KDS tests use `_kds_board_lines()` records or mock `_queue_ticket`, and `test_mesa_ticket_reprint_includes_all_checks` only greps `"2 cuentas"` and quantity spans | `tests/test_kds.py:1-200` | 1.00 |
| 17 | `_lr_flag_partial_cancel` fires on any `kds_sent_at` line with `kds_state != "done"`, even when the line was never actually printed (created in backend, or course fired but printing failed) | `pos_order_line.py:215-225` | 0.75 |
| 18 | `PosOrder.write(state="cancel")` stamps `lr_kds_event="cancel"` on every line with `kds_sent_at`, including lines already `kds_state="done"` that the kitchen confirmed | `pos_order.py:5-12` | 0.80 |

### Triage workflow

```mermaid
flowchart TD
    REG["audit_findings.json"] --> P1{"priority == 1?"}
    P1 -->|"yes"| P1FIX["Fix in add-on,<br/>add/extend test"]
    P1 -->|"no"| P2{"priority == 2?"}
    P2 -->|"yes"| REV["Decide: fix now or<br/>log as known risk"]
    P2 -->|"no"| POL["Cosmetic or coverage:<br/>batch into next KDS pass"]
    P1FIX --> E2E["qa: npm run test:kds / test:writes"]
    REV --> E2E
    POL --> E2E
    E2E -->|"console errors or failed assertion"| REGFIX["Re-open finding,<br/>raise confidence"]
    E2E -->|"green"| CLOSE["Mark finding resolved"]
```

### Reading the register with the code

The findings reference internal names that are documented elsewhere in this wiki; use the cross-references rather than duplicating the implementations:

| Finding area | Where the code is documented |
|---|---|
| `kds_data`, `_kds_ticket_html`, `kds_cuenta`, `KdsController` routes | [la_recaida_kds_addon.md](../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md) |
| `kds_printer`, `_ticket_bytes`, `KdsPrintJob`, `print_test` | [la_recaida_kds_addon.md](../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md) |
| `pos_order_line._kds_visible`, `_kds_board_lines`, `kds_set_state`, `lr_kds_event` | [la_recaida_kds_addon.md](../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md) |
| `restaurant_order_course.write` firing | [la_recaida_kds_addon.md](../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md) |
| `lr_split_apply`, `lr_checks_combine`, `lr_checks_undo`, `operation_uuid` | [la_recaida_pos_ops_addon.md](../pos_service_operations_and_workforce_controls/la_recaida_pos_ops_addon.md) |
| `/kds/ticket`, `/kds/cuenta`, `/kds/data` endpoints and station layout | [la_recaida_kds_addon.md](../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md) |
| Audit rules that record these mutations (`auditlog.rule`, `la_recaida_audit`) | [audit_rule_configuration.md](../pos_administration_and_configuration/la_recaida_pos_admin_addon/audit_rule_configuration.md), [auditlog_addon_rule_engine.md](auditlog_addon/auditlog_addon_rule_engine.md) |

Two findings also point at operational scripts maintained in the deployment module: `scripts/fix_auditlog_rules.py` ([operational_scripts_pos_data_and_session_fixes.md](../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_pos_data_and_session_fixes.md)) and the printer emulation used to reproduce ticket output ([operational_scripts_virtual_printers.md](../runtime_deployment_and_operational_resilience/operational_scripts/operational_scripts_virtual_printers.md)).

## How this module fits the system

```mermaid
flowchart LR
    subgraph QUALITY["Quality layer (this module)"]
        QA["qa/ Playwright suite"]
        AF["audit_findings.json"]
    end
    subgraph OPS["Static gates"]
        UI["scripts/ui_check.sh"]
        RUFF["ruff.toml + ty.toml"]
    end
    subgraph RUNTIME["Deployment"]
        COMPOSE["docker-compose.yml<br/>odoo-dev :8070"]
        VP["virtual-printers"]
    end
    subgraph ADDONS["Odoo add-ons"]
        BUILD["branding / pos_admin / pos_ops /<br/>kds / inventory / employees"]
        AUDITADD["auditlog / la_recaida_audit"]
    end

    QA -->|"needs"| COMPOSE
    QA -->|"asserts UI over HTTP"| BUILD
    UI -->|"greps CSS tokens"| BUILD
    RUFF --> BUILD
    AF -->|"reviews"| BUILD
    BUILD -->|"writes audit events"| AUDITADD
    AF -->|"notes gaps in"| AUDITADD
```

- **Deployment dependency**: the harness needs the `odoo-dev` service from `docker-compose.yml` (`127.0.0.1:8070`, `--db-filter=^odoo_pos_staging$`) — documented in [runtime_deployment_configuration.md](../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md).
- **Static gates outside this module**: `scripts/ui_check.sh` fails the build on literal colours or screen-scoped `--lr-<screen>-*` variables outside `tokens.css` and reports the `!important` budget; `ruff.toml` and `ty.toml` gate Python lint and typing. All three are described in [runtime_deployment_configuration.md](../runtime_deployment_and_operational_resilience/runtime_deployment_configuration.md) and complement — not replace — the browser suite.
- **Complementary documentation**: `QA-REPORT.md`, `docs/qa-final.md`, `docs/qa-p0-cobro-propina-split.md` and `docs/revision-pos-2026-12.md` at repository root hold the narrative run reports; `audit_findings.json` is the structured, machine-readable counterpart.
- **Related modules**: [auditlog_addon.md](auditlog_addon.md) and [la_recaida_audit_addon.md](la_recaida_audit_addon.md) provide the in-Odoo audit trail that the QA suite indirectly exercises (every write spec generates audit events); the parent page [audit_compliance_and_quality_assurance.md](../audit_compliance_and_quality_assurance.md) frames how audit, compliance and QA fit together.

## Runbook

```bash
# 1. Bring up the stack and the staging instance
docker compose up -d
docker compose --profile dev up -d odoo-dev

# 2. Install the harness once
cd qa
npm install
npm run install:browser

# 3. Read-only suite (safe against production via QA_BASE)
npm test

# 4. Targeted read-only runs
npm run test:screens      # POS screens + console errors
npm run test:kds          # bar and kitchen boards
npm run test:inventario   # stock, minimums, filters
npm run test:personal     # employees, shifts, tips of the day

# 5. Writing flows — staging only, never odoo_pos
npm run test:dividir      # split check (+ draft cleanup in finally)
npm run test:reembolso    # charge + refund
QA_ALLOW_WRITES=1 npm test

# 6. Evidence
npm run report
```

Safety rules that the code enforces or documents:

1. The default target is `http://127.0.0.1:8070` (`odoo_pos_staging`); `QA_BASE=https://127.0.0.1:8443` exists only for read-only smoke tests of the production proxy.
2. Writing specs call `test.skip(!ALLOW_WRITES, ...)` and therefore cannot run unless `QA_ALLOW_WRITES=1` is exported — and `qa/README.md` requires confirming the target database is not `odoo_pos` before exporting it.
3. `openSessionIfNeeded` refuses to open a cash session in read-only mode, because opening a session *is* a write.
4. `workers: 1`, `retries: 0` and serial execution exist so a retry cannot duplicate an order, a split child or a refund.
5. Split runs delete their own `draft` orders through `deleteDraftOrdersSince`; if a run is interrupted, leftover drafts must be removed before the suite is repeated (documented as a known limitation in `qa/README.md`).

Known limitations (from `qa/README.md`): the tip flow needs a POS session opened after enabling `iface_tipproduct`/`tip_product_id`; the tip product must be active with `default_code = TIPS`; kitchen printing is verified logically, not on paper; the refund is targeted by class because «Reembolso» text is ambiguous; and each split run leaves two draft checks whose cleanup is the harness' responsibility.
