#!/usr/bin/env python3
"""Traductor ePOS (Odoo POS) -> ESC/POS por /dev/usb/lp0. Prototipo Fase 2.

El POS de Odoo 20 manda el recibo como raster ePOS por HTTP/SOAP al
`printer_ip` de la impresora de caja. Este servicio escucha en loopback, acepta
la misma peticion que el emulador (`/cgi-bin/epos/service.cgi`) y la escribe en
la impresora USB en ESC/POS.

Decisiones que vienen del fuente 20.0 (`epson_printer.js`):

- El driver usa HTTP solo con `use_lna = Si`; por eso esto habla HTTP plano.
- El recibo es un `<image>` con el canvas y un `<cut type="feed">`.
- La gaveta es una peticion aparte con `<pulse>`.
- El navegador hace un POST de otro origen: hacen falta CORS y el preflight
  `OPTIONS` con `Access-Control-Allow-Private-Network`.

Uso:
    python3 scripts/epos_usb_bridge.py --dry-run --dump-dir /tmp/epos
    python3 scripts/epos_usb_bridge.py --port 9200 --device /dev/lr-pos80

En Odoo: `pos.printer` de caja con `printer_ip=127.0.0.1:9200`,
`use_lna=Si`, `paper_size=80`, `use_cashdrawer=Si`, `timeout=5000`.
Sin la regla udev de la Fase 3, usa `--device /dev/usb/lp0`.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import errno
import hashlib
import html
import json
import logging
import os
import stat
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast
from xml.etree import ElementTree

LOGGER = logging.getLogger("epos-usb-bridge")

EPOS_PATH = "/cgi-bin/epos/service.cgi"
MAX_BODY_BYTES = 8 * 1024 * 1024
MAX_RASTER_PIXELS = 16 * 1024 * 1024
WRITE_CHUNK = 4096
DEFAULT_PORT = 9200
DEFAULT_DEVICE = "/dev/lr-pos80"
MAX_JOBS_KEPT = 20
# Salida reservada para "puerto ocupado": el unit systemd no reintenta con este
# codigo (RestartPreventExitStatus=98) y el journal muestra el motivo una vez.
EXIT_PORT_BUSY = 98

ESC_INIT = b"\x1b\x40"
CP437 = b"\x1b\x74\x00"
BOLD_ON = b"\x1b\x45\x01"
BOLD_OFF = b"\x1b\x45\x00"
UNDERLINE_ON = b"\x1b\x2d\x01"
UNDERLINE_OFF = b"\x1b\x2d\x00"
DOUBLE_ON = b"\x1d\x21\x11"
DOUBLE_OFF = b"\x1d\x21\x00"

ALIGN = {
    "left": b"\x1b\x61\x00",
    "center": b"\x1b\x61\x01",
    "right": b"\x1b\x61\x02",
}

# Etiquetas del sobre SOAP y del propio epos-print: no son trabajo imprimible.
STRUCTURAL_TAGS = {
    "Envelope",
    "Body",
    "epos-print",
    "response",
    "parameter",
    "connection",
}

# Elementos ePOS que este prototipo no sabe imprimir: se registran y se
# ignoran (el POS nunca se bloquea), pero se avisa en el journal.
UNSUPPORTED_TAGS = {"logo", "barcode", "symbol", "hline", "rectangle", "page"}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _align(name: str | None) -> bytes:
    return ALIGN.get((name or "left").strip().lower(), ALIGN["left"])


def _int(value: str | None, default: int) -> int:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return default


def cut_bytes(kind: str | None) -> bytes:
    """`<cut>` de ePOS -> avance + corte.

    El driver manda `type="feed"`: el papel debe avanzar antes del corte o la
    cuchilla corta el texto. Se avanza siempre 4 lineas.
    """
    partial = (kind or "").strip().lower() == "partial"
    command = b"\x1d\x56\x42\x00" if partial else b"\x1d\x56\x41\x00"
    return b"\x1b\x64\x04" + command


def feed_bytes(element: ElementTree.Element) -> bytes:
    if element.attrib.get("line") is not None:
        lines = _int(element.attrib.get("line"), 1)
    else:
        # ePOS usa `unit` en puntos de avance; 1 linea ~ 30 puntos a 203 dpi.
        lines = max(1, round(_int(element.attrib.get("unit"), 30) / 30))
    return b"\x1b\x64" + bytes([max(0, min(lines, 255))])


def drawer_bytes(pin: int = 0) -> bytes:
    # ESC p m t1 t2: pin 2 (m=0) o pin 5 (m=1) del conector RJ11.
    return b"\x1b\x70" + bytes([1 if pin else 0, 25, 250])


def _decode_raster(width: int, height: int, encoded: str) -> bytes:
    if width < 1 or height < 1 or width * height > MAX_RASTER_PIXELS:
        raise ValueError("dimensiones de imagen ePOS no validas")
    try:
        data = base64.b64decode("".join(encoded.split()), validate=True)
    except binascii.Error as exc:
        raise ValueError("imagen ePOS base64 no valida") from exc
    expected = (width * height + 7) // 8
    if len(data) != expected:
        raise ValueError("longitud de imagen ePOS no valida")
    return data


def _row_bytes(source: bytes, width: int, y: int) -> bytes:
    """Extrae una fila del raster ePOS, byte-alineada y MSB primero.

    ePOS empaqueta los bits corridos (sin relleno por fila), asi que solo se
    puede cortar por filas cuando `width` es multiplo de 8.
    """
    if width % 8 == 0:
        size = width // 8
        return source[y * size : (y + 1) * size]
    row = bytearray((width + 7) // 8)
    for x in range(width):
        index = y * width + x
        if (source[index >> 3] >> (7 - (index & 7))) & 1:
            row[x >> 3] |= 0x80 >> (x & 7)
    return bytes(row)


def raster_bytes(
    width: int,
    height: int,
    encoded: str,
    head_dots: int = 576,
    align: str | None = "left",
) -> bytes:
    """`<image>` de ePOS -> `GS v 0` (raster bit image) de ESC/POS.

    El cabezal del POS80 tiene 576 puntos y el canvas del recibo mide 512 (80
    mm) o 360 (58 mm): la imagen se centra rellenando a la izquierda, porque el
    comando no tiene alineacion propia.
    """
    source = _decode_raster(width, height, encoded)
    target = max(head_dots, ((width + 7) // 8) * 8)
    offset = 0
    mode = (align or "left").strip().lower()
    if mode == "center":
        offset = max(0, (target - width) // 2)
    elif mode == "right":
        offset = max(0, target - width)
    lead = b"\x00" * (offset // 8)
    if offset % 8:
        LOGGER.warning("offset de %s puntos no es multiplo de 8: se redondea", offset)
    row_size = target // 8
    out = bytearray(b"\x1d\x76\x30\x00")
    out += bytes([row_size % 256, row_size // 256, height % 256, height // 256])
    filler = max(0, row_size - len(lead) - (width + 7) // 8)
    for y in range(height):
        row = lead + _row_bytes(source, width, y) + b"\x00" * filler
        out += row
    return bytes(out)


def text_bytes(element: ElementTree.Element) -> bytes:
    content = "".join(element.itertext())
    if not content:
        return b""
    out = bytearray(_align(element.attrib.get("align")))
    if element.attrib.get("em") == "1":
        out += BOLD_ON
    if element.attrib.get("ul") == "1":
        out += UNDERLINE_ON
    if element.attrib.get("dw") == "1" or element.attrib.get("dh") == "1":
        out += DOUBLE_ON
    out += content.encode("cp437", errors="replace")
    if element.attrib.get("dw") == "1" or element.attrib.get("dh") == "1":
        out += DOUBLE_OFF
    if element.attrib.get("ul") == "1":
        out += UNDERLINE_OFF
    if element.attrib.get("em") == "1":
        out += BOLD_OFF
    return bytes(out)


def translate(
    xml_bytes: bytes,
    head_dots: int = 576,
    drawer_pin: int = 0,
) -> tuple[bytes, list[str]]:
    """Convierte una peticion ePOS completa en bytes ESC/POS.

    Devuelve `(payload, etiquetas_ignoradas)`. El payload nunca queda vacio si
    la peticion trae algo imprimible.
    """
    root = ElementTree.fromstring(xml_bytes)
    out = bytearray(ESC_INIT)
    out += CP437
    ignored: list[str] = []
    for element in root.iter():
        name = _local(element.tag)
        if name == "image":
            out += raster_bytes(
                _int(element.attrib.get("width"), 0),
                _int(element.attrib.get("height"), 0),
                element.text or "",
                head_dots=head_dots,
                align=element.attrib.get("align"),
            )
        elif name == "text":
            out += text_bytes(element)
        elif name == "feed":
            out += feed_bytes(element)
        elif name == "cut":
            out += cut_bytes(element.attrib.get("type"))
        elif name == "pulse":
            out += drawer_bytes(drawer_pin)
        elif name in STRUCTURAL_TAGS:
            continue
        else:
            ignored.append(name)
    return bytes(out), sorted(set(ignored))


@dataclass
class Result:
    ok: bool
    code: str = ""
    detail: str = ""
    duplicate: bool = False
    escaped: int = 0

    def __str__(self) -> str:
        state = "ok" if self.ok else f"error {self.code}"
        extra = " duplicado" if self.duplicate else ""
        return f"{state} ({self.escaped} bytes){extra} {self.detail}".strip()


@dataclass
class Bridge:
    device: str = DEFAULT_DEVICE
    head_dots: int = 576
    drawer_pin: int = 0
    dry_run: bool = False
    dedupe_window: float = 10.0
    dump_dir: Path | None = None
    printed: int = 0
    duplicates: int = 0
    errors: int = 0
    last: bytes = b""
    rejected_tags: set[str] = field(default_factory=set)
    _seen: dict[str, float] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def handle(self, body: bytes) -> Result:
        digest = hashlib.sha256(body).hexdigest()
        with self._lock:
            if self._is_duplicate(digest):
                self.duplicates += 1
                LOGGER.info("trabajo duplicado ignorado (%s)", digest[:12])
                return Result(True, duplicate=True, detail="hash repetido")
            try:
                payload, ignored = translate(body, self.head_dots, self.drawer_pin)
            except (ElementTree.ParseError, ValueError) as exc:
                self.errors += 1
                LOGGER.warning("peticion ePOS rechazada: %s", exc)
                return Result(False, "EXTRERR", str(exc))
            if ignored:
                self.rejected_tags.update(ignored)
                LOGGER.warning("elementos ePOS sin soporte: %s", ", ".join(ignored))
            if len(payload) <= len(ESC_INIT) + len(CP437):
                self.errors += 1
                LOGGER.warning("peticion ePOS sin nada imprimible")
                return Result(False, "EXTRERR", "sin elementos imprimibles")
            error = self._write(payload)
            if error:
                self.errors += 1
                return Result(False, "EXTRERR", error, escaped=len(payload))
            self._seen[digest] = time.monotonic()
            self.printed += 1
            self.last = payload
            self._dump(body, payload, digest)
            LOGGER.info("impreso %s bytes (%s)", len(payload), digest[:12])
            return Result(True, escaped=len(payload))

    def _is_duplicate(self, digest: str) -> bool:
        if self.dedupe_window <= 0:
            return False
        now = time.monotonic()
        for key, seen in list(self._seen.items()):
            if now - seen > self.dedupe_window:
                del self._seen[key]
        return digest in self._seen

    def _write(self, payload: bytes) -> str:
        if self.dry_run:
            return ""
        if not os.path.exists(self.device):
            LOGGER.error("dispositivo ausente: %s", self.device)
            return f"dispositivo ausente: {self.device}"
        try:
            info = os.stat(self.device)
        except OSError as exc:
            return str(exc)
        if not stat.S_ISCHR(info.st_mode):
            return f"{self.device} no es un dispositivo de caracteres"
        try:
            fd = os.open(self.device, os.O_WRONLY | os.O_NOCTTY)
        except OSError as exc:
            LOGGER.error("no se pudo abrir %s: %s", self.device, exc)
            return str(exc)
        try:
            view = memoryview(payload)
            while view:
                written = os.write(fd, view[:WRITE_CHUNK])
                if written <= 0:
                    return "escritura incompleta"
                view = view[written:]
        except OSError as exc:
            LOGGER.error("fallo al escribir en %s: %s", self.device, exc)
            return str(exc)
        finally:
            os.close(fd)
        return ""

    def _dump(self, body: bytes, payload: bytes, digest: str) -> None:
        if not self.dump_dir:
            return
        try:
            self.dump_dir.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            base = f"{stamp}-{digest[:12]}"
            (self.dump_dir / f"{base}.epos.xml").write_bytes(body)
            (self.dump_dir / f"{base}.escpos.bin").write_bytes(payload)
        except OSError as exc:
            LOGGER.warning("no se pudo guardar el trabajo: %s", exc)
        jobs = sorted(self.dump_dir.glob("*.epos.xml"))
        for old in jobs[:-MAX_JOBS_KEPT]:
            for suffix in (".epos.xml", ".escpos.bin"):
                old.with_name(old.stem + suffix).unlink(missing_ok=True)

    def health(self) -> dict[str, object]:
        present = os.path.exists(self.device)
        return {
            "status": "ok",
            "device": self.device,
            "device_present": present,
            "dry_run": self.dry_run,
            "printed": self.printed,
            "duplicates": self.duplicates,
            "errors": self.errors,
            "unsupported_tags": sorted(self.rejected_tags),
        }


def soap_response(success: bool, code: str = "", status: int = 0) -> bytes:
    body = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
        "<s:Body>"
        '<response xmlns="http://www.epson-pos.com/schemas/2011/03/epos-print" '
        f'success="{"true" if success else "false"}" '
        f'code="{html.escape(code)}" status="{status}" />'
        "</s:Body></s:Envelope>"
    )
    return body.encode()


class BridgeServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], bridge: Bridge):
        self.bridge = bridge
        super().__init__(address, EposHandler)


class EposHandler(BaseHTTPRequestHandler):
    server_version = "LR-EposBridge/0.1"

    @property
    def bridge(self) -> Bridge:
        return cast(BridgeServer, self.server).bridge

    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("X-Content-Type-Options", "nosniff")

    def _send(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _epos(self, success: bool, code: str = "") -> None:
        self._send(200, "text/xml; charset=utf-8", soap_response(success, code))

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self.send_header("Content-Length", "0")
        self._cors()
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        if self.path.split("?", 1)[0] != EPOS_PATH:
            self._send(404, "text/plain; charset=utf-8", b"ruta no encontrada")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length < 1 or length > MAX_BODY_BYTES:
            self.close_connection = True
            self._epos(False, "EXTRERR")
            return
        body = self.rfile.read(length)
        result = self.bridge.handle(body)
        self._epos(result.ok, result.code)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.split("?", 1)[0] != "/health":
            self._send(404, "text/plain; charset=utf-8", b"ruta no encontrada")
            return
        body = json.dumps(self.bridge.health()).encode()
        self._send(200, "application/json", body)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        LOGGER.debug("%s - %s", self.address_string(), format % args)


def serve(bridge: Bridge, host: str, port: int) -> BridgeServer:
    if host not in ("127.0.0.1", "::1", "localhost"):
        LOGGER.warning("el bind %s expone el traductor fuera de loopback", host)
    server = BridgeServer((host, port), bridge)
    LOGGER.info("traductor escuchando en http://%s:%s%s", host, port, EPOS_PATH)
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Traductor ePOS -> ESC/POS por USB")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--device", default=DEFAULT_DEVICE)
    parser.add_argument("--head-dots", type=int, default=576, help="puntos del cabezal")
    parser.add_argument("--drawer-pin", type=int, choices=(0, 1), default=0)
    parser.add_argument("--dedupe-window", type=float, default=10.0, help="segundos")
    parser.add_argument("--dry-run", action="store_true", help="no escribe en el dispositivo")
    parser.add_argument("--dump-dir", type=Path, help="guarda los ultimos trabajos")
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(message)s",
    )
    bridge = Bridge(
        device=args.device,
        head_dots=args.head_dots,
        drawer_pin=args.drawer_pin,
        dry_run=args.dry_run,
        dedupe_window=args.dedupe_window,
        dump_dir=args.dump_dir,
    )
    try:
        server = serve(bridge, args.host, args.port)
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE:
            LOGGER.error(
                "puerto %s:%s ocupado: ya corre otro programa o otra copia del "
                "traductor. No se arranca. Revisa con: ss -ltnp 'sport = :%s'",
                args.host,
                args.port,
                args.port,
            )
            return EXIT_PORT_BUSY
        if exc.errno == errno.EACCES:
            LOGGER.error(
                "sin permiso para escuchar en %s:%s; usa un puerto mayor a 1024",
                args.host,
                args.port,
            )
            return 1
        LOGGER.error("no se pudo escuchar en %s:%s (%s)", args.host, args.port, exc)
        return 1
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        LOGGER.info("apagando")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
