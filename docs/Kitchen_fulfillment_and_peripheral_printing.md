# Kitchen Fulfillment and Peripheral Printing

This module groups the operational pieces that make bar/kitchen fulfillment visible and physical peripherals print in La Recaída: the `la_recaida_kds` Odoo addon and the `pos_hardware_printing_bridge` host-side scripts. It consumes POS data from `point_of_sale` / `pos_restaurant` (`pos.order.line`, `pos.order`, courses, `pos.config`, `pos.printer`) but does not own general POS configuration or order lifecycle.

## Purpose

- Provide live KDS boards for **Barra** and **Cocina**, plus a customer pickup TV, driven from `pos.order.line` so the board remains authoritative across reloads, syncs, split checks and refunds.
- Track comanda state through `new → preparing → ready → done`, with course firing, cancellation, partial cancellation, recall and delta printing.
- Persist comanda printing through `kds.printer` and `kds.print.job`, rendering 80 mm ESC/POS payloads and dispatching them over raw TCP after transaction commit with retry/back-off.
- Bridge cash-receipt printing: the POS browser speaks Epson ePOS over HTTP/SOAP, while `epos_usb_bridge.py` translates the request to ESC/POS for a USB printer at `/dev/lr-pos80`.
- Provide emulated printers (`virtual_printers.py`) and an idempotent registration script for QA/development without physical bar/kitchen hardware.

## Architecture

```mermaid
flowchart TB
    subgraph Clients["Client surfaces"]
        KDS["KDS tablets /kds"]
        TV["Pickup TV /lr/pickup"]
        POS["POS frontend"]
        REC["Receipt print ePOS"]
    end

    subgraph Module["Kitchen fulfillment and peripheral printing"]
        ADDON["la_recaida_kds addon"]
        BRIDGE["pos_hardware_printing_bridge scripts"]
    end

    subgraph Odoo["Odoo models and queues"]
        ORDER["pos.order.line / pos.order / courses"]
        QUEUE["kds.printer / kds.print.job"]
        POSPRN["pos.printer"]
    end

    subgraph Peripherals["Peripherals and emulators"]
        ETH["Barra / Cocina Ethernet ESC/POS"]
        USB["POS80 USB /dev/lr-pos80"]
        VIRT["virtual_printers.py :9100-:9103"]
    end

    KDS --> ADDON
    TV --> ADDON
    POS --> ORDER
    POS --> REC
    ADDON --> ORDER
    ADDON --> QUEUE
    QUEUE --> ETH
    QUEUE -.-> VIRT
    POSPRN -.->|"configuration"| REC
    REC --> BRIDGE
    BRIDGE --> USB
    BRIDGE -.-> VIRT
```

The two print paths intentionally use different transports:

```mermaid
flowchart LR
    subgraph Comandas["Comanda path"]
        C1["POS / course firing"] --> C2["la_recaida_kds"]
        C2 --> C3["kds.print.job queue"]
        C3 --> C4["Ethernet ESC/POS printer TCP 9100"]
        C3 -.-> C5["virtual printers :9101/:9102"]
    end

    subgraph Receipts["Receipt and drawer path"]
        R1["POS browser"] --> R2["ePOS HTTP / SOAP"]
        R2 --> R3["epos_usb_bridge.py :9200"]
        R3 --> R4["USB ESC/POS /dev/lr-pos80"]
        R2 -.->|"QA"| R5["virtual printers :9103"]
    end
```

## Core Components

| Component | Documentation | Responsibility |
|---|---|---|
| `la_recaida_kds` addon | [La Recaída KDS addon](<Kitchen_fulfillment_and_peripheral_printing/la_recaida_kds_addon.md>) | Odoo 20 addon providing KDS board state, HTTP screens (`/kds`, `/lr/pickup`), station routing, and the durable ESC/POS comanda printing queue. Its child pages cover board/state, screens and printing. |
| `pos_hardware_printing_bridge` | [POS hardware printing bridge](<Kitchen_fulfillment_and_peripheral_printing/pos_hardware_printing_bridge.md>) | Host-side, dependency-free Python scripts: ePOS-to-USB translator, virtual printer emulator, idempotent Odoo configuration script, and the ePOS bridge test suite. |

The KDS addon is the server-side source of truth for fulfillment state and comanda delivery. The hardware bridge is the peripheral-side complement: it makes the cash receipt printer reachable over USB and provides realistic emulated printers for local QA. Reference deployment details for the emulator compose service and the systemd ePOS bridge are documented in each child page.