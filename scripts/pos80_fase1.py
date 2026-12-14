#!/usr/bin/env python3
"""Prueba fisica de la impresora POS80 por /dev/usb/lp0 (Fase 1 del plan USB).

No usa Odoo, ni Docker, ni CUPS: escribe ESC/POS directo en el nodo del
kernel. Sirve para decidir si la ruta A (traductor ePOS -> ESC/POS) es viable
antes de escribir codigo.

Uso:
    python3 scripts/pos80_fase1.py --check      # solo prerrequisitos
    python3 scripts/pos80_fase1.py --dry-run    # bytes y patron, sin imprimir
    python3 scripts/pos80_fase1.py --repeat 3   # texto + raster + gaveta
    python3 scripts/pos80_fase1.py --device /dev/lr-pos80

Codigos de salida: 0 todo bien, 2 fallo de prerrequisitos, 3 fallo al escribir.
"""

from __future__ import annotations

import argparse
import os
import stat
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

DEFAULT_DEVICES = ("/dev/lr-pos80", "/dev/usb/lp0")
EXPECTED_ID = ("0416", "5011")
EXPECTED_SERIAL = "83700000000"
CHUNK = 4096

ESC_INIT = b"\x1b\x40"
CP437 = b"\x1b\x74\x00"
ALIGN_LEFT = b"\x1b\x61\x00"
ALIGN_CENTER = b"\x1b\x61\x01"
BOLD_ON = b"\x1b\x45\x01"
BOLD_OFF = b"\x1b\x45\x00"
DOUBLE_ON = b"\x1d\x21\x11"
DOUBLE_OFF = b"\x1d\x21\x00"


class Check:
    def __init__(self, level: str, label: str, detail: str = ""):
        self.level = level
        self.label = label
        self.detail = detail

    def render(self) -> str:
        return f"[{self.level:^4}] {self.label}" + (f": {self.detail}" if self.detail else "")

    @property
    def failed(self) -> bool:
        return self.level == "FAIL"


def enc(text: str) -> bytes:
    return text.encode("cp437", errors="replace")


def cut(cut_type: str) -> bytes:
    # GS V 65 0 = corte total con avance; GS V 66 0 = corte parcial con avance.
    return b"\x1d\x56\x41\x00" if cut_type == "full" else b"\x1d\x56\x42\x00"


def feed(lines: int = 4) -> bytes:
    return b"\x1b\x64" + bytes([max(0, min(lines, 255))])


def text_payload(cut_type: str) -> bytes:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "Acentos: aeiou -> \u00e1\u00e9\u00ed\u00f3\u00fa \u00f1 \u00d1 \u00bf? \u00a1!",
        "----------------------------------------",
        "1. Si lees esto y el corte sale limpio,",
        "   el nodo /dev/usb/lp0 sirve.",
        "2. Esta prueba no usa CUPS ni Odoo.",
    ]
    out = bytearray()
    out += ESC_INIT
    out += CP437
    out += ALIGN_CENTER + DOUBLE_ON + enc("LA RECAIDA BAR\n") + DOUBLE_OFF
    out += BOLD_ON + enc("PRUEBA FASE 1 - TEXTO\n") + BOLD_OFF
    out += ALIGN_LEFT
    out += enc(now + "\n")
    for line in lines:
        out += enc(line + "\n")
    out += enc("----------------------------------------\n")
    out += feed(4) + cut(cut_type)
    return bytes(out)


def raster_payload(width: int = 384, height: int = 72) -> bytes:
    """Patron que revela espejo, inversion, ancho y resolucion.

    Caja en el borde, cuadro relleno arriba a la izquierda (si sale a la
    derecha, la imagen esta espejada), diagonal, y marcas cada 48 puntos en la
    franja inferior (48 puntos ~ 6 mm a 203 dpi).
    """
    rows = (width + 7) // 8
    body = bytearray()
    for y in range(height):
        row = bytearray(rows)
        for x in range(width):
            edge = x < 2 or x >= width - 2 or y < 2 or y >= height - 2
            box = 8 <= x < 48 and 8 <= y < 48
            diagonal = abs(y - (x * (height - 1)) // (width - 1)) <= 1
            tick = y >= height - 10 and x % 48 == 0
            if edge or box or diagonal or tick:
                row[x // 8] |= 0x80 >> (x % 8)
        body += row
    header = b"\x1d\x76\x30\x00" + bytes(
        [rows % 256, rows // 256, height % 256, height // 256]
    )
    return ESC_INIT + ALIGN_CENTER + header + bytes(body) + ALIGN_LEFT + feed(4)


def drawer_payload() -> bytes:
    # ESC p 0 25 250: pulso en el conector RJ11 (pin 2).
    return ESC_INIT + b"\x1b\x70\x00\x19\xfa"


def pick_device(explicit: str | None) -> str:
    if explicit:
        return explicit
    for candidate in DEFAULT_DEVICES:
        if os.path.exists(candidate):
            return candidate
    return DEFAULT_DEVICES[-1]


def usb_identity(device: str) -> dict[str, str]:
    node = os.path.basename(device)
    found: dict[str, str] = {}
    for base in ("/sys/class/usbmisc", "/sys/class/usb"):
        class_dir = Path(base, node)
        if not class_dir.exists():
            continue
        real = Path(os.path.realpath(class_dir))
        for parent in [real, *real.parents][:5]:
            for key in ("idVendor", "idProduct", "serial"):
                if key in found:
                    continue
                try:
                    found[key] = (parent / key).read_text().strip()
                except OSError:
                    continue
        break
    return found


def device_holders(device: str) -> list[str]:
    target = os.path.realpath(device)
    holders = set()
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        fd_dir = f"/proc/{pid}/fd"
        try:
            entries = os.listdir(fd_dir)
        except OSError:
            continue
        for entry in entries:
            try:
                if os.readlink(f"{fd_dir}/{entry}") == target:
                    holders.add(pid)
                    break
            except OSError:
                continue
    return sorted(holders, key=int)


def service_state(name: str) -> str:
    try:
        result = subprocess.run(
            ["systemctl", "is-active", name],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return "desconocido"
    return result.stdout.strip() or "desconocido"


def group_names() -> list[str]:
    try:
        import grp

        return sorted(grp.getgrgid(gid).gr_name for gid in os.getgroups())
    except (KeyError, ImportError):
        return []


def run_checks(device: str) -> list[Check]:
    checks: list[Check] = []
    exists = os.path.exists(device)
    if not exists:
        checks.append(
            Check("FAIL", "nodo de dispositivo", f"{device} no existe (impresora apagada o usblp sin cargar)")
        )
        return checks
    info = os.stat(device)
    if not stat.S_ISCHR(info.st_mode):
        checks.append(Check("FAIL", "tipo de nodo", f"{device} no es un dispositivo de caracteres"))
    else:
        checks.append(
            Check(
                " OK ",
                "nodo de dispositivo",
                f"{device} char {os.major(info.st_rdev)}:{os.minor(info.st_rdev)}",
            )
        )
    groups = group_names()
    owner = f"modo {oct(stat.S_IMODE(info.st_mode))}"
    if os.access(device, os.W_OK):
        checks.append(Check(" OK ", "permiso de escritura", f"{owner}, usuario en el grupo correcto"))
    else:
        name = "lp" if "lp" not in groups else "?"
        checks.append(
            Check(
                "FAIL",
                "permiso de escritura",
                f"{owner}; falta el grupo {name}. Ejecuta: sudo usermod -aG lp $USER"
                " y vuelve a entrar (o usa sudo).",
            )
        )
    identity = usb_identity(device)
    vendor, product = identity.get("idVendor", ""), identity.get("idProduct", "")
    serial = identity.get("serial", "")
    if (vendor, product) == EXPECTED_ID:
        detail = f"{vendor}:{product} serial {serial or 'sin serial'}"
        if serial and serial != EXPECTED_SERIAL:
            checks.append(Check("WARN", "identidad USB", detail + " (serial distinto al del plan)"))
        else:
            checks.append(Check(" OK ", "identidad USB", detail))
    else:
        checks.append(
            Check(
                "WARN",
                "identidad USB",
                f"{vendor or '?'}:{product or '?'} (esperado {'%s:%s' % EXPECTED_ID})",
            )
        )
    holders = device_holders(device)
    if holders:
        checks.append(
            Check("WARN", "procesos con el nodo abierto", f"pid {', '.join(holders)} (puede ser cupsd)")
        )
    else:
        checks.append(Check(" OK ", "procesos con el nodo abierto", "ninguno"))
    for service in ("cups", "cups-browsed"):
        state = service_state(service)
        if state == "active":
            checks.append(
                Check(
                    "WARN",
                    f"servicio {service}",
                    "activo y sondea el USB; para la prueba: sudo systemctl stop cups cups-browsed",
                )
            )
        else:
            checks.append(Check(" OK ", f"servicio {service}", state))
    return checks


def send(device: str, payload: bytes) -> None:
    fd = os.open(device, os.O_WRONLY | os.O_NOCTTY)
    try:
        view = memoryview(payload)
        while view:
            written = os.write(fd, view[:CHUNK])
            if written <= 0:
                raise OSError(f"escritura incompleta en {device}")
            view = view[written:]
    finally:
        os.close(fd)


def hexdump(payload: bytes, limit: int = 48) -> str:
    head = payload[:limit].hex(" ")
    return head + (" ..." if len(payload) > limit else "")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prueba fisica POS80 por /dev/usb/lp0")
    parser.add_argument("--device", help="nodo del dispositivo (por defecto /dev/lr-pos80 o /dev/usb/lp0)")
    parser.add_argument("--check", action="store_true", help="solo revisar prerrequisitos")
    parser.add_argument("--dry-run", action="store_true", help="mostrar bytes sin imprimir")
    parser.add_argument("--repeat", type=int, default=1, help="repeticiones del set (por defecto 1)")
    parser.add_argument("--cut", choices=("full", "partial"), default="full", help="tipo de corte")
    parser.add_argument("--no-drawer", action="store_true", help="no abrir la gaveta")
    parser.add_argument("--delay", type=float, default=0.7, help="segundos entre trabajos")
    parser.add_argument("--print-bytes", action="store_true", help="volcar los primeros bytes de cada trabajo")
    args = parser.parse_args(argv)

    device = pick_device(args.device)
    print(f"Dispositivo: {device}")
    checks = run_checks(device)
    for check in checks:
        print(check.render())
    failed = [check for check in checks if check.failed]

    if args.check:
        print("Resultado: " + ("prerrequisitos OK" if not failed else "prerrequisitos con fallas"))
        return 0 if not failed else 2

    jobs: list[tuple[str, bytes]] = [
        ("texto", text_payload(args.cut)),
        ("raster 384x72", raster_payload()),
    ]
    if not args.no_drawer:
        jobs.append(("gaveta", drawer_payload()))

    if args.dry_run:
        for name, payload in jobs:
            print(f"{name}: {len(payload)} bytes")
            if args.print_bytes:
                print("  " + hexdump(payload))
        print("Dry run: no se escribio nada.")
        return 0

    if failed:
        print("Se detiene: corrige los FAIL antes de imprimir.")
        return 2

    rounds = max(1, args.repeat)
    started = time.monotonic()
    for index in range(1, rounds + 1):
        for name, payload in jobs:
            begin = time.monotonic()
            try:
                send(device, payload)
            except OSError as exc:
                print(f"[FAIL] ronda {index} {name}: {exc}")
                return 3
            elapsed = int((time.monotonic() - begin) * 1000)
            print(f"[ OK ] ronda {index}/{rounds} {name}: {len(payload)} bytes en {elapsed} ms")
            if args.print_bytes:
                print("       " + hexdump(payload))
            time.sleep(max(0.0, args.delay))
    total = time.monotonic() - started
    print(f"Listo: {rounds} ronda(s) en {total:.1f} s. Revisa el papel.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
