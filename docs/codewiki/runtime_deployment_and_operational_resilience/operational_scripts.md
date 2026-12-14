# Operational Scripts

The `scripts/` directory holds the **procedural layer** of the La Recaída Bar POS deployment: standalone
Python programs and `odoo shell` snippets that an operator runs by hand to provision, repair, migrate or
diagnose a live database, plus the standalone services that sit *outside* Odoo but are part of the
point-of-sale runtime (the virtual printer emulators and the ePOS → ESC/POS USB bridge).

Unlike the addons documented elsewhere in this wiki, none of these files is loaded by Odoo's module
loader. They are **operated**, not imported: they are executed with `odoo shell` (for anything that
touches the ORM), with `python3` directly (for the printer services) or as a container entrypoint
(`virtual-printers` in `docker-compose.yml`).

## Purpose and Design Contract

The scripts exist to cover the gap between *"the addon is installed"* and *"the restaurant is in the
desired state"*. Three concrete gaps drive them:

1. **Upgrades do not run install hooks.** In Odoo 20 `post_init_hook` runs only on install, so data
   that a hook would seed (role capability presets, audit rules, the Tips product) must be re-applied
   after every `-u` by an idempotent, auditable script.
2. **Production data must be repaired without a developer console.** Sessions that were left open,
   draft orders, orphaned audit rules, or a `tip_product_id` pointing at a template instead of a
   variant all need a deterministic, reviewable fix path.
3. **The bar's hardware is not Odoo's hardware.** The physical POS-80 receipt printer lives on a USB
   character device, and the bar/kitchen/cash printers need to be testable without paper. Both are
   solved by processes outside Odoo that speak the same protocols Odoo already speaks.

Every operational script follows the same **safety protocol**, which is the single most important thing
to understand before running any of them:

| Env var | Effect | Used by |
| --- | --- | --- |
| `DRY_RUN=1` | Read-only audit: prints what *would* change, writes nothing. | `la_recaida_setup.py`, `la_recaida_setup_floors.py`, `backfill_employee_caps.py`, `fix_tip_product.py`, `load_product_costs.py` |
| `CONFIRM_DESTRUCTIVE=1` | The only way to enable writes. Without it (and without `DRY_RUN=1`) most scripts `SystemExit` immediately. | All ORM scripts |
| `ALLOW_OPEN_SESSION=1` | Overrides the "no open POS session" guard when touching employee presets / tip product. | `backfill_employee_caps.py`, `fix_tip_product.py` |
| `OVERWRITE=1` | Allows replacing a cost that already has a different value. | `load_product_costs.py` |

Scripts that mutate the POS refuse to run while a session is open unless explicitly overridden — the
professional criterion being that production is not touched during service hours.

```mermaid
flowchart TB
    subgraph Operator["Operator (human / deploy hook)"]
        CLI["docker compose exec odoo odoo shell -d odoo_pos --no-http < script"]
        ENV["DRY_RUN / CONFIRM_DESTRUCTIVE / ALLOW_OPEN_SESSION"]
    end

    subgraph ShellScripts["ORM scripts (run inside odoo shell)"]
        Fix["Session & data fixes"]
        Boot["Bootstrap & backfill"]
    end

    subgraph Services["Standalone services (run outside Odoo)"]
        VP["Virtual printers :9100-9103"]
        USB["ePOS to ESC/POS bridge :9200"]
        Probe["pos80_fase1 hardware probe"]
    end

    Odoo[("PostgreSQL / Odoo 20 ORM")]
    HW["/dev/lr-pos80 USB thermal printer"]
    Net["Bar / Kitchen ESC-POS TCP printers"]

    CLI --> ShellScripts
    ENV --> ShellScripts
    Fix --> Odoo
    Boot --> Odoo
    VP -.->|replaces| Net
    USB --> HW
    USB -.->|replaces in tests| VP
    Probe --> HW
    Odoo -->|"pos.printer printer_ip"| USB
    Odoo -->|"kds.printer ip:port"| Net
    Odoo -.->|"testing"| VP
```

## Sub-Module Overview

The module splits into four groups, each documented separately:

| Sub-module | Scope | Key files |
| --- | --- | --- |
| [Session & data fixes](operational_scripts/operational_scripts_pos_data_and_session_fixes.md) | Post-incident repair of POS state: closing/cancelling sessions, re-linking auditlog rules, resolving the Tips product. Includes pure unit-tested helpers. | `close_pos_session.py`, `cleanup_pos_session.py`, `fix_auditlog_rules.py`, `fix_tip_product.py`, `tip_product_utils.py`, `test_tip_product_utils.py` |
| [La Recaída bootstrap & backfill](operational_scripts/operational_scripts_recaida_bootstrap_and_backfill.md) | Turning a fresh or demo database into "La Recaída Bar": company, menu, floor plan, presets, inventory pilot, employee capability presets, product costs, and the DB-MCP DSN helper. | `la_recaida_setup.py`, `la_recaida_setup_floors.py`, `la_recaida_inventory_pilot.py`, `backfill_employee_caps.py`, `load_product_costs.py`, `mcp_dsn.py` |
| [Virtual printers](operational_scripts/operational_scripts_virtual_printers.md) | Dependency-free emulators for Barra/Cocina (ESC/POS over TCP) and Caja (Epson ePOS over HTTP), plus a web dashboard of the last 50 tickets per printer. Also the ORM script that points the POS at them. | `virtual_printers.py`, `configure_virtual_printers.py` |
| [ePOS → ESC/POS USB bridge](operational_scripts/operational_scripts_epos_usb_bridge.md) | Phase 1/2/3 of the USB receipt-printer plan: the hardware probe, the HTTP translator from ePOS/SOAP to ESC/POS written to a character device, and its test suite. | `epos_usb_bridge.py`, `pos80_fase1.py`, `test_epos_usb_bridge.py` |

## Cross-Module Dependencies

The scripts are thin: they orchestrate behaviour that lives in the addons. Knowing *which* addon
method each script calls explains most of the script bodies.

```mermaid
flowchart LR
    subgraph Scripts["operational_scripts"]
        S1["backfill_employee_caps.py"]
        S2["fix_auditlog_rules.py"]
        S3["la_recaida_inventory_pilot.py"]
        S4["close_pos_session.py"]
        S5["configure_virtual_printers.py"]
        S6["fix_tip_product.py"]
    end

    S1 -->|"_lr_backfill_role_presets()"| Emp["la_recaida_employees"]
    S2 -->|"lr_ensure_pos_audit_rules()"| Adm["la_recaida_pos_admin"]
    S3 -->|"lr.recipe / lr.recipe.version"| Inv["la_recaida_inventory"]
    S4 -->|"close_session_from_ui()"| Core["point_of_sale (Odoo 20 core)"]
    S5 -->|"kds.printer / pos.printer"| Kds["la_recaida_kds"]
    S6 -->|"tip_product_id, jsonb name"| Std["la_recaida_pos_standard"]
```

| Script calls | Defined in | Documented at |
| --- | --- | --- |
| `hr.employee._lr_backfill_role_presets()` | `la_recaida_employees` | [employee master & access](../pos_service_operations_and_workforce_controls/la_recaida_employees_addon/employee_master_and_access.md) |
| `auditlog.rule.lr_ensure_pos_audit_rules()` | `la_recaida_pos_admin` | [audit rule configuration](../pos_administration_and_configuration/la_recaida_pos_admin_addon/audit_rule_configuration.md) |
| `lr.recipe`, `lr.recipe.version.action_publish()`, `cost_estimated` | `la_recaida_inventory` | [recipes & consumption](../inventory_management_and_kitchen_fulfillment/la_recaida_inventory_addon/recipe_consumption_and_stock_integration.md) |
| `kds.printer` (station, ip, port, `lr_floor_ids`) | `la_recaida_kds` | [la_recaida_kds_addon](../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md) |
| `pos.config.tip_product_id`, `product.template.is_storable`, `pos.preset`, `restaurant.floor` | core + branding | [la_recaida_branding_addon](../web_ui_foundation_and_pos_brand_experience/la_recaida_branding_addon.md) |
| `pos.session.close_session_from_ui()`, draft order cancel | Odoo 20 core | — |

## How the Scripts Are Invoked

### Inside `odoo shell`

All ORM scripts read `env` from the shell globals (`env = cast(Any, globals().get("env"))`) and are piped
into the shell's stdin. The container mounts `./extra-addons` at `/mnt/extra-addons`, but **not**
`./scripts` — so files must be piped in via `<` from the host:

```bash
CONFIRM_DESTRUCTIVE=1 docker compose exec -e CONFIRM_DESTRUCTIVE=1 odoo \
    odoo shell -d odoo_pos --no-http < scripts/close_pos_session.py
```

The only exception is `load_product_costs.py`, which reads a CSV *from inside the container*, so the
file must first be copied: `docker compose cp scripts/costos_carta.csv odoo:/tmp/costos_carta.csv`.
Because each script owns its own transaction inside the shell, it ends with an explicit `env.cr.commit()`
(or `env.cr.rollback()` in `DRY_RUN` mode) rather than relying on the shell to commit.

### As a standalone process

`virtual_printers.py` and `epos_usb_bridge.py` are ordinary `python3` programs with `argparse` entry
points and **no third-party dependencies** (stdlib only: `http.server`, `socketserver`, `xml.etree`,
`zlib`, `struct`). `virtual_printers.py` is wired as a compose service:

```yaml
virtual-printers:
  image: odoo:20.0
  entrypoint: ["python3", "/scripts/virtual_printers.py"]
  environment: { TICKET_DIR: /data }
  ports: ["9100:9100", "9101:9101", "9102:9102", "9103:9103"]
  volumes:
    - ./scripts/virtual_printers.py:/scripts/virtual_printers.py:ro
    - virtual-printer-data:/data
```

See `docker-compose.yml` in the repository root, and
[runtime deployment & configuration](runtime_deployment_configuration.md)
for the surrounding stack.

`epos_usb_bridge.py` is deliberately *not* containerised: it must reach the host's USB character
device. It ships with a hardened systemd unit,
`scripts/systemd/lr-epos-bridge.service`, which runs it as user `recaida` with
`SupplementaryGroups=lp` (the node is `root:lp 0660`), `StateDirectory=lr-epos-bridge` for the job
dump directory, `Restart=on-failure` and `RestartPreventExitStatus=98` — exit code 98 being the
"port already in use" signal so systemd does not loop.

## Printer Topology: Three Ways to Print

The most operationally significant elaboration in this module is that the same POS configuration can be
pointed at three different printer backends, and the scripts in this module provide two of them.

```mermaid
flowchart TB
    POS["Odoo POS (browser)"]

    subgraph Inst1["Production: real hardware"]
        KDS["kds.printer Barra / Cocina<br/>ip:9101 / ip:9102 (ESC-POS TCP)"]
        REC["pos.printer Caja<br/>printer_ip 127.0.0.1:9200 use_lna=Si"]
    end

    subgraph Inst2["Testing: virtual_printers.py in Docker"]
        V1["bar :9101 ESC/POS TCP"]
        V2["kitchen :9102 ESC/POS TCP"]
        V3["cash :9103 Epson ePOS HTTP"]
        V4["panel :9100 HTML, refresco 5s"]
    end

    subgraph Inst3["USB hardware: epos_usb_bridge.py on host"]
        B["127.0.0.1:9200 /cgi-bin/epos/service.cgi"]
        DEV["/dev/lr-pos80"]
    end

    POS -->|"comandas"| KDS
    POS -->|"recibo ePOS"| REC
    KDS -.-> V1
    KDS -.-> V2
    REC -.->|"configure_virtual_printers.py"| V3
    V1 --> V4
    V2 --> V4
    V3 --> V4
    REC -->|"diagnostic / offline"| B
    B --> DEV
```

`configure_virtual_printers.py` is the switch that flips the POS from real hardware to the emulators:
it upserts `kds.printer` records named `VIRTUAL Barra` / `VIRTUAL Cocina` (ports 9101/9102, with
`lr_floor_ids` and `lr_table_ids` cleared so they accept every floor) and a `pos.printer` record
`VIRTUAL Caja` of type `epson_epos` at `http://<HOST>:9103`, then links it as the config's receipt
printer. Because it validates `VIRTUAL_PRINTER_HOST` with `ipaddress.ip_address`, and because
`kds.printer` itself rejects loopback/link-local/public addresses, the emulator port must be reachable
on a **private LAN IP**, not `127.0.0.1`.

The `epos_usb_bridge.py` translator is the mirror image: it reproduces
`/cgi-bin/epos/service.cgi` on loopback and answers in the same SOAP envelope the emulator does, but
writes real ESC/POS bytes to a character device. The two are interchangeable at the POS configuration
level — switching between them is only a matter of `printer_ip`.

## Testing Surface

Two of the four sub-modules carry executable specifications:

- `test_tip_product_utils.py` — pure unit tests (no Odoo) for the JSONB-name matching and template
  ranking used when resolving the Tips product. Run with `python3 scripts/test_tip_product_utils.py`.
- `test_epos_usb_bridge.py` — unlocks the bridge as a module via `importlib`, then exercises raster
  translation (80 mm, 58 mm, non-byte-aligned widths), drawer pulses, dedupe-window behaviour, the
  HTTP/SOAP/CORS surface, the `/health` endpoint, and the port-busy exit code 98. Fixtures live in
  `scripts/fixtures/epos/` and reproduce the exact shape Odoo 20's `epson_printer.js` sends; they can
  be replaced by a real capture produced with the bridge's `--dump-dir` flag.

Broader end-to-end and browser testing of the POS lives in the separate QA package — see
[qa_and_audit](../audit_compliance_and_quality_assurance/qa_and_audit.md).

## Related Documentation

- [runtime_deployment_configuration](runtime_deployment_configuration.md) — compose stack, nginx, entrypoint, `setup.sh`.
- [auto_backup_addon](auto_backup_addon.md) — the database backup addon whose dumps protect the data these scripts mutate.
- [la_recaida_pos_standard_addon](../pos_administration_and_configuration/la_recaida_pos_standard_addon.md) — the Tips-product contract that `fix_tip_product.py` restores.
- [pos_audit_operational_capture](../audit_compliance_and_quality_assurance/la_recaida_audit_addon/pos_audit_operational_capture.md) — the audit trail that records the order cancellations these scripts perform.
